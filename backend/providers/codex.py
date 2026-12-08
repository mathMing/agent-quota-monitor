"""OpenAI Codex (ChatGPT OAuth) quota adapter."""

from __future__ import annotations

from typing import Any

from backend.models import BalanceItem, FieldSpec, ProviderSpec, QuotaSnapshot, QuotaWindow
from backend.providers.base import (
    BaseProvider,
    HttpError,
    decode_jwt_payload,
    epoch_to_iso,
    http_json,
    resolve_credential_json,
    safe_float,
    seconds_to_human,
)


def _classify_codex_window(window_seconds: int | None, fallback_label: str) -> tuple[str, str]:
    if window_seconds is None:
        return ("window", fallback_label)
    if window_seconds <= 21600:
        return ("five_hour", "5h 窗口")
    if window_seconds <= 90000:
        return ("daily", "24h 窗口")
    if window_seconds >= 500000:
        return ("weekly", "7d 周额度")
    return (f"w_{window_seconds}", seconds_to_human(window_seconds))


class CodexProvider(BaseProvider):
    spec = ProviderSpec(
        id="codex",
        name="OpenAI Codex",
        short_name="Codex",
        category="core_agent",
        category_label="核心 Agent",
        color="#10a37f",
        badge="OAuth / 多账号",
        supports_auto_discover=True,
        supports_batch=True,
        doc_hint=(
            "支持添加多个 Codex 账号：可为每个账号分别指定不同的 auth.json 路径（如 ~/.codex/auth.json、"
            "~/.codex-work/auth.json），或直接粘贴各账号的 auth.json 内容 / OAuth access_token。"
        ),
        auth_modes=[
            {"id": "file", "label": "读取本地 auth.json"},
            {"id": "json", "label": "粘贴 auth.json 内容"},
            {"id": "token", "label": "直接填 Access Token"},
        ],
        credential_fields=[
            FieldSpec(
                name="auth_file_path",
                label="auth.json 文件路径",
                field_type="file_path",
                placeholder="~/.codex/auth.json",
                default="~/.codex/auth.json",
                required=True,
                help_text="每次刷新实时读取文件，codex login 刷新 token 后自动生效。多账号可填不同路径。",
                auth_modes=["file"],
            ),
            FieldSpec(
                name="auth_json",
                label="auth.json 内容",
                field_type="textarea",
                placeholder='{"tokens":{"access_token":"...","account_id":"..."}}',
                required=True,
                help_text="支持粘贴 ~/.codex/auth.json 完整 JSON，也可直接拖入文件。",
                auth_modes=["json"],
            ),
            FieldSpec(
                name="access_token",
                label="ChatGPT OAuth Access Token",
                field_type="password",
                placeholder="eyJ...",
                required=True,
                auth_modes=["token"],
            ),
            FieldSpec(
                name="account_id",
                label="ChatGPT Account ID（可选）",
                field_type="text",
                placeholder="不填将尝试从 JWT 自动解析",
                auth_modes=["token"],
            ),
        ],
        config_fields=[
            FieldSpec(
                name="chatgpt_base_url",
                label="Base URL（可选）",
                field_type="text",
                placeholder="https://chatgpt.com/backend-api",
                default="https://chatgpt.com/backend-api",
                help_text="默认 https://chatgpt.com/backend-api（请求 /wham/usage）。",
            ),
        ],
    )

    def fetch(
        self,
        account: dict[str, Any],
        credentials: dict[str, Any],
        config: dict[str, Any],
    ) -> QuotaSnapshot:
        auth_mode = account.get("auth_mode") or "file"
        access_token = ""
        account_id = ""
        id_token = ""
        email = ""

        if auth_mode in ("file", "json"):
            data, err = resolve_credential_json(
                credentials,
                default_file_path="~/.codex/auth.json" if auth_mode == "file" else None,
            )
            if err:
                return QuotaSnapshot(
                    status="error",
                    error_message=err,
                    error_hint="请在终端执行 `codex login` 或切换为粘贴 auth.json 模式。",
                )
            tokens = data.get("tokens") if isinstance(data.get("tokens"), dict) else data
            access_token = str(tokens.get("access_token") or data.get("access_token") or "").strip()
            account_id = str(tokens.get("account_id") or data.get("account_id") or "").strip()
            id_token = str(tokens.get("id_token") or data.get("id_token") or "").strip()
            if not access_token and data.get("OPENAI_API_KEY"):
                return QuotaSnapshot(
                    status="error",
                    error_message="该 auth.json 仅包含 OPENAI_API_KEY，不包含 ChatGPT OAuth Token。",
                    error_hint="Codex 订阅额度接口仅支持 ChatGPT OAuth 登录态（`codex login`）。API Key 请使用 OpenAI API 平台。",
                )
        else:
            access_token = str(credentials.get("access_token") or "").strip()
            account_id = str(credentials.get("account_id") or "").strip()

        if not access_token:
            return QuotaSnapshot(
                status="error",
                error_message="缺少 Codex OAuth access_token。",
                error_hint="请检查 auth.json 是否包含 tokens.access_token，或重新登录 `codex login`。",
            )

        # Decode JWT metadata for account_id and email
        for tok in (id_token, access_token):
            claims = decode_jwt_payload(tok)
            if not email and claims.get("email"):
                email = str(claims["email"])
            auth_claim = claims.get("https://api.openai.com/auth")
            if isinstance(auth_claim, dict):
                if not account_id and auth_claim.get("chatgpt_account_id"):
                    account_id = str(auth_claim["chatgpt_account_id"])

        base_url = str(config.get("chatgpt_base_url") or "https://chatgpt.com/backend-api").strip().rstrip("/")
        if "chatgpt.com/backend-api" in base_url:
            usage_url = f"{base_url}/wham/usage"
        else:
            usage_url = f"{base_url}/api/codex/usage"

        headers = {
            "Authorization": f"Bearer {access_token}",
            "Accept": "application/json",
        }
        if account_id:
            headers["ChatGPT-Account-Id"] = account_id

        try:
            _, resp = http_json("GET", usage_url, headers=headers)
        except HttpError as err:
            hint = self._default_http_hint(err.status_code)
            if err.status_code in (401, 403):
                hint = "Codex OAuth Token 已过期或无权限，请在终端重新运行 `codex login`（多账号可用 CODEX_HOME 隔离）并刷新。"
            raise HttpError(err.status_code, err.message, err.body) from err

        if not isinstance(resp, dict):
            return QuotaSnapshot(status="error", error_message="Codex 返回非 JSON 响应。")

        plan_type = resp.get("plan_type")
        plan_display = str(plan_type).upper() if plan_type else "Codex"
        windows: list[QuotaWindow] = []

        rl = resp.get("rate_limit") or {}
        if isinstance(rl, dict):
            for key, fallback_label in (("primary_window", "主窗口"), ("secondary_window", "次窗口")):
                w = rl.get(key)
                if isinstance(w, dict) and w.get("used_percent") is not None:
                    win_sec = w.get("limit_window_seconds")
                    win_id, label = _classify_codex_window(
                        int(win_sec) if win_sec is not None else None, fallback_label
                    )
                    reset_iso = epoch_to_iso(w.get("reset_at"))
                    if not reset_iso and w.get("reset_after_seconds"):
                        reset_iso = epoch_to_iso(
                            __import__("time").time() + float(w["reset_after_seconds"])
                        )
                    windows.append(
                        QuotaWindow(
                            id=win_id,
                            label=label,
                            used_percent=float(w["used_percent"]),
                            reset_at=reset_iso,
                            window_seconds=int(win_sec) if win_sec is not None else None,
                            is_secondary=False,
                        )
                    )

        # Code review window if present
        cr_rl = resp.get("code_review_rate_limit")
        if isinstance(cr_rl, dict):
            for key in ("primary_window", "secondary_window"):
                w = cr_rl.get(key)
                if isinstance(w, dict) and w.get("used_percent") is not None:
                    win_sec = w.get("limit_window_seconds")
                    _, base_label = _classify_codex_window(
                        int(win_sec) if win_sec is not None else None, "代码审查"
                    )
                    windows.append(
                        QuotaWindow(
                            id=f"cr_{key}",
                            label=f"Code Review ({base_label})",
                            used_percent=float(w["used_percent"]),
                            reset_at=epoch_to_iso(w.get("reset_at")),
                            window_seconds=int(win_sec) if win_sec is not None else None,
                            is_secondary=True,
                        )
                    )

        # Additional model-specific windows (e.g. GPT-5.x-Codex-Spark)
        add_limits = resp.get("additional_rate_limits")
        if isinstance(add_limits, list):
            for idx, item in enumerate(add_limits):
                if not isinstance(item, dict):
                    continue
                model_name = item.get("limit_name") or item.get("model") or f"附加模型 {idx + 1}"
                sub_rl = item.get("rate_limit") or {}
                for key in ("primary_window", "secondary_window"):
                    w = sub_rl.get(key) if isinstance(sub_rl, dict) else None
                    if isinstance(w, dict) and w.get("used_percent") is not None:
                        win_sec = w.get("limit_window_seconds")
                        _, base_label = _classify_codex_window(
                            int(win_sec) if win_sec is not None else None, "附加窗口"
                        )
                        windows.append(
                            QuotaWindow(
                                id=f"add_{idx}_{key}",
                                label=f"{model_name} · {base_label}",
                                used_percent=float(w["used_percent"]),
                                reset_at=epoch_to_iso(w.get("reset_at")),
                                window_seconds=int(win_sec) if win_sec is not None else None,
                                is_secondary=True,
                            )
                        )

        # Credits & reset credits
        balances: list[BalanceItem] = []
        credits = resp.get("credits")
        if isinstance(credits, dict):
            bal_num = safe_float(credits.get("balance"), 0.0) or 0.0
            if credits.get("has_credits") or bal_num > 0 or credits.get("unlimited"):
                balances.append(
                    BalanceItem(
                        currency="USD",
                        total_balance=bal_num,
                        label="Codex Credits" + (" (无限)" if credits.get("unlimited") else ""),
                        is_available=bool(credits.get("has_credits") or credits.get("unlimited")),
                    )
                )

        reset_credits = resp.get("rate_limit_reset_credits")
        metrics: dict[str, Any] = {
            "allowed": rl.get("allowed", True) if isinstance(rl, dict) else True,
            "limit_reached": rl.get("limit_reached", False) if isinstance(rl, dict) else False,
        }
        if isinstance(reset_credits, dict) and reset_credits.get("available_count") is not None:
            metrics["reset_credits_available"] = reset_credits["available_count"]
        if email:
            metrics["email"] = email
        if account_id:
            metrics["account_id_short"] = f"{account_id[:8]}..." if len(account_id) > 8 else account_id

        status = "unknown"
        if isinstance(rl, dict) and (rl.get("allowed") is False or rl.get("limit_reached") is True):
            status = "rate_limited"

        identity = email or (f"acct:{account_id[:8]}" if account_id else None)
        return QuotaSnapshot(
            status=status,
            plan=plan_display,
            account_identity=identity,
            windows=windows,
            balances=balances,
            metrics=metrics,
            raw_redacted=resp,
        )
