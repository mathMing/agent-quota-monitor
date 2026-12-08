"""Claude Code (Anthropic OAuth) quota adapter."""

from __future__ import annotations

from typing import Any

from backend.models import BalanceItem, FieldSpec, ProviderSpec, QuotaSnapshot, QuotaWindow
from backend.providers.base import (
    BaseProvider,
    HttpError,
    http_json,
    resolve_credential_json,
    safe_float,
)


class ClaudeCodeProvider(BaseProvider):
    spec = ProviderSpec(
        id="claude_code",
        name="Claude Code",
        short_name="Claude",
        category="core_agent",
        category_label="核心 Agent",
        color="#d97757",
        badge="5h + 7d OAuth",
        supports_auto_discover=True,
        supports_batch=True,
        doc_hint=(
            "读取 Claude Code 的 .credentials.json（默认 ~/.claude/.credentials.json），"
            "请求 Anthropic OAuth Usage API 获取 5 小时滚动窗口、7 天周额度、Sonnet/Opus 分项与 Extra Usage。"
        ),
        auth_modes=[
            {"id": "file", "label": "读取本地 .credentials.json"},
            {"id": "json", "label": "粘贴 .credentials.json"},
            {"id": "token", "label": "直接填 OAuth Token"},
        ],
        credential_fields=[
            FieldSpec(
                name="auth_file_path",
                label=".credentials.json 路径",
                field_type="file_path",
                placeholder="~/.claude/.credentials.json",
                default="~/.claude/.credentials.json",
                required=True,
                auth_modes=["file"],
            ),
            FieldSpec(
                name="auth_json",
                label=".credentials.json 内容",
                field_type="textarea",
                placeholder='{"claudeAiOauth":{"accessToken":"sk-ant-oat01-..."}}',
                required=True,
                auth_modes=["json"],
            ),
            FieldSpec(
                name="access_token",
                label="Claude OAuth Access Token",
                field_type="password",
                placeholder="sk-ant-oat01-...",
                required=True,
                auth_modes=["token"],
            ),
        ],
        config_fields=[],
    )

    def fetch(
        self,
        account: dict[str, Any],
        credentials: dict[str, Any],
        config: dict[str, Any],
    ) -> QuotaSnapshot:
        auth_mode = account.get("auth_mode") or "file"
        token = ""
        sub_type = ""

        if auth_mode in ("file", "json"):
            data, err = resolve_credential_json(
                credentials,
                default_file_path="~/.claude/.credentials.json" if auth_mode == "file" else None,
            )
            if err:
                return QuotaSnapshot(
                    status="error",
                    error_message=err,
                    error_hint="请先运行 `claude` 登录或粘贴 .credentials.json 内容。",
                )
            oauth = data.get("claudeAiOauth") if isinstance(data.get("claudeAiOauth"), dict) else data
            token = str(oauth.get("accessToken") or oauth.get("access_token") or "").strip()
            sub_type = str(oauth.get("subscriptionType") or oauth.get("rateLimitTier") or "").strip()
        else:
            token = str(credentials.get("access_token") or "").strip()

        if not token:
            return QuotaSnapshot(
                status="error",
                error_message="缺少 Claude Code OAuth accessToken。",
                error_hint="请确认凭证内存在 claudeAiOauth.accessToken。",
            )

        headers = {
            "Authorization": f"Bearer {token}",
            "anthropic-beta": "oauth-2025-04-20",
            "User-Agent": "claude-code/2.1.76",
            "Accept": "application/json",
        }
        try:
            _, resp = http_json("GET", "https://api.anthropic.com/api/oauth/usage", headers=headers)
        except HttpError as err:
            if err.status_code == 429:
                raise HttpError(
                    429,
                    "Anthropic Usage API 限流 (429)",
                    "建议将此 Claude 账号的轮询间隔调大至 300~600 秒。",
                ) from err
            raise

        if not isinstance(resp, dict):
            return QuotaSnapshot(status="error", error_message="Anthropic 返回非 JSON 数据。")

        windows: list[QuotaWindow] = []
        mapping = [
            ("five_hour", "5h 会话窗口", 18000, False),
            ("seven_day", "7d 周总额度", 604800, False),
            ("seven_day_sonnet", "7d Sonnet 额度", 604800, True),
            ("seven_day_opus", "7d Opus 额度", 604800, True),
            ("seven_day_cowork", "7d Cowork 额度", 604800, True),
        ]
        for key, label, sec, is_sec in mapping:
            block = resp.get(key)
            if isinstance(block, dict) and block.get("utilization") is not None:
                util = float(block["utilization"])
                # Handle APIs returning 0..1 fraction vs 0..100 percent
                if 0 < util <= 1.0 and key in ("five_hour", "seven_day") and str(block["utilization"]).startswith("0."):
                    pass  # Keep exact if <1%, real API returns 0..100 float like 39.0 or 8.0
                windows.append(
                    QuotaWindow(
                        id=key,
                        label=label,
                        used_percent=util,
                        reset_at=block.get("resets_at"),
                        window_seconds=sec,
                        is_secondary=is_sec,
                    )
                )

        balances: list[BalanceItem] = []
        extra = resp.get("extra_usage")
        if isinstance(extra, dict) and extra.get("is_enabled"):
            limit_c = safe_float(extra.get("monthly_limit"))
            used_c = safe_float(extra.get("used_credits"), 0.0) or 0.0
            if limit_c is not None:
                balances.append(
                    BalanceItem(
                        currency="USD",
                        total_balance=max(0.0, round(limit_c - used_c, 4)),
                        used_balance=used_c,
                        limit_balance=limit_c,
                        label="Extra Usage 剩余",
                        is_available=used_c < limit_c,
                    )
                )

        return QuotaSnapshot(
            status="unknown",
            plan=sub_type or "Claude Pro/Max",
            windows=windows,
            balances=balances,
            raw_redacted=resp,
        )
