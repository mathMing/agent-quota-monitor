"""Google Gemini CLI & Google Gemini API (AI Studio) quota adapters."""

from __future__ import annotations

import os
import time
import urllib.parse
from pathlib import Path
from typing import Any

from backend.models import BalanceItem, FieldSpec, ProviderSpec, QuotaSnapshot, QuotaWindow
from backend.providers.base import (
    BaseProvider,
    HttpError,
    decode_jwt_payload,
    http_json,
    resolve_credential_json,
    resolve_secret_value,
    safe_float,
)


def _refresh_google_token(creds: dict[str, Any]) -> str | None:
    """Attempt OAuth refresh in-memory if refresh_token + client credentials are available."""
    refresh_token = str(creds.get("refresh_token") or "").strip()
    client_id = str(creds.get("client_id") or os.environ.get("GEMINI_OAUTH_CLIENT_ID") or "").strip()
    client_secret = str(
        creds.get("client_secret") or os.environ.get("GEMINI_OAUTH_CLIENT_SECRET") or ""
    ).strip()
    if not (refresh_token and client_id and client_secret):
        return None
    body = urllib.parse.urlencode(
        {
            "client_id": client_id,
            "client_secret": client_secret,
            "refresh_token": refresh_token,
            "grant_type": "refresh_token",
        }
    )
    _, resp = http_json(
        "POST",
        "https://oauth2.googleapis.com/token",
        headers={"Content-Type": "application/x-www-form-urlencoded"},
        body=body,
    )
    if isinstance(resp, dict) and resp.get("access_token"):
        return str(resp["access_token"]).strip()
    return None


class GeminiCliProvider(BaseProvider):
    spec = ProviderSpec(
        id="gemini_cli",
        name="Gemini CLI",
        short_name="Gemini CLI",
        category="core_agent",
        category_label="核心 Agent",
        color="#4285F4",
        badge="OAuth / 模型分桶",
        supports_auto_discover=True,
        supports_batch=True,
        doc_hint=(
            "读取 Gemini CLI 的 oauth_creds.json（默认 ~/.gemini/oauth_creds.json），"
            "通过 Cloud Code RPC 查询各模型剩余配额百分比及重置时间。"
        ),
        auth_modes=[
            {"id": "file", "label": "读取本地 oauth_creds.json"},
            {"id": "json", "label": "粘贴 oauth_creds.json"},
            {"id": "token", "label": "直接填 Access Token"},
        ],
        credential_fields=[
            FieldSpec(
                name="auth_file_path",
                label="oauth_creds.json 路径",
                field_type="file_path",
                placeholder="~/.gemini/oauth_creds.json",
                default="~/.gemini/oauth_creds.json",
                required=True,
                help_text="多 Google 账号可为每个账号分别指定不同目录的 oauth_creds.json。",
                auth_modes=["file"],
            ),
            FieldSpec(
                name="auth_json",
                label="oauth_creds.json 内容",
                field_type="textarea",
                placeholder='{"access_token":"ya29...","refresh_token":"..."}',
                required=True,
                auth_modes=["json"],
            ),
            FieldSpec(
                name="access_token",
                label="Google OAuth Access Token",
                field_type="password",
                placeholder="ya29.a0...",
                required=True,
                auth_modes=["token"],
            ),
        ],
        config_fields=[
            FieldSpec(
                name="project_id",
                label="Google Cloud Project ID（可选）",
                field_type="text",
                placeholder="留空将通过 loadCodeAssist 自动发现",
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
        creds_obj: dict[str, Any] = {}
        access_token = ""
        email = ""

        if auth_mode in ("file", "json"):
            creds_obj, err = resolve_credential_json(
                credentials,
                default_file_path="~/.gemini/oauth_creds.json" if auth_mode == "file" else None,
            )
            if err:
                return QuotaSnapshot(
                    status="error",
                    error_message=err,
                    error_hint="请先运行 `gemini` 完成 OAuth 登录，或改为粘贴 oauth_creds.json。",
                )
            access_token = str(creds_obj.get("access_token") or "").strip()
            expiry = safe_float(creds_obj.get("expiry_date"))
            now_ms = time.time() * 1000
            if (not access_token or (expiry and expiry - now_ms < 300_000)) and creds_obj.get("refresh_token"):
                try:
                    refreshed = _refresh_google_token(creds_obj)
                    if refreshed:
                        access_token = refreshed
                except Exception:
                    pass

            if creds_obj.get("id_token"):
                claims = decode_jwt_payload(str(creds_obj["id_token"]))
                if claims.get("email"):
                    email = str(claims["email"])

            # Try reading ~/.gemini/google_accounts.json adjacent to oauth_creds.json if email missing
            if not email and auth_mode == "file":
                fp = Path(os.path.expanduser(str(credentials.get("auth_file_path") or "~/.gemini/oauth_creds.json")))
                ga_file = fp.parent / "google_accounts.json"
                if ga_file.exists():
                    try:
                        import json

                        ga = json.loads(ga_file.read_text(encoding="utf-8"))
                        if isinstance(ga, dict) and ga.get("active"):
                            email = str(ga["active"])
                    except Exception:
                        pass
        else:
            access_token = str(credentials.get("access_token") or "").strip()

        if not access_token:
            return QuotaSnapshot(
                status="error",
                error_message="缺少 Gemini OAuth access_token。",
                error_hint="请确认 oauth_creds.json 有效，或重新登录 Gemini CLI。",
            )

        headers = {
            "Authorization": f"Bearer {access_token}",
            "Content-Type": "application/json",
        }

        project_id = str(config.get("project_id") or os.environ.get("GOOGLE_CLOUD_PROJECT") or "").strip()
        tier_name = None
        load_resp: dict[str, Any] = {}

        try:
            _, load_data = http_json(
                "POST",
                "https://cloudcode-pa.googleapis.com/v1internal:loadCodeAssist",
                headers=headers,
                body={"metadata": {"ideType": "GEMINI_CLI", "platform": "PLATFORM_UNSPECIFIED", "pluginType": "GEMINI"}},
            )
            if isinstance(load_data, dict):
                load_resp = load_data
                if not project_id and load_data.get("cloudaicompanionProject"):
                    project_id = str(load_data["cloudaicompanionProject"])
                cur_tier = load_data.get("currentTier")
                if isinstance(cur_tier, dict):
                    tier_name = cur_tier.get("name") or cur_tier.get("id")
        except HttpError as err:
            if err.status_code == 401 and creds_obj.get("refresh_token"):
                refreshed = _refresh_google_token(creds_obj)
                if refreshed:
                    headers["Authorization"] = f"Bearer {refreshed}"
                else:
                    raise
            elif err.status_code in (401, 403):
                raise

        quota_body = {"project": project_id} if project_id else {}
        _, quota_resp = http_json(
            "POST",
            "https://cloudcode-pa.googleapis.com/v1internal:retrieveUserQuota",
            headers=headers,
            body=quota_body,
        )

        if not isinstance(quota_resp, dict):
            return QuotaSnapshot(status="error", error_message="Gemini retrieveUserQuota 返回异常格式。")

        buckets = quota_resp.get("buckets") or []
        windows: list[QuotaWindow] = []
        seen_models: dict[str, float] = {}

        for idx, b in enumerate(buckets):
            if not isinstance(b, dict):
                continue
            model_id = str(b.get("modelId") or b.get("model") or f"model-{idx}")
            rem_frac = safe_float(b.get("remainingFraction"))
            if rem_frac is None:
                continue
            rem_pct = max(0.0, min(100.0, rem_frac * 100.0))
            used_pct = max(0.0, min(100.0, 100.0 - rem_pct))
            # Deduplicate identical modelId keeping worst (highest used)
            if model_id in seen_models and used_pct <= seen_models[model_id]:
                continue
            seen_models[model_id] = used_pct
            windows.append(
                QuotaWindow(
                    id=f"gemini_{model_id}",
                    label=model_id,
                    used_percent=used_pct,
                    remaining_percent=rem_pct,
                    reset_at=str(b.get("resetTime")) if b.get("resetTime") else None,
                    is_secondary=("flash" in model_id.lower() and len(buckets) > 2),
                )
            )

        # Ensure at least one primary window exists for status calculation
        if windows and all(w.is_secondary for w in windows):
            windows[0].is_secondary = False

        metrics: dict[str, Any] = {"buckets_count": len(windows)}
        if project_id:
            metrics["project_id"] = project_id
        if email:
            metrics["email"] = email

        return QuotaSnapshot(
            status="unknown",
            plan=str(tier_name) if tier_name else "Gemini CLI OAuth",
            account_identity=email or project_id or None,
            windows=windows,
            metrics=metrics,
            raw_redacted={"loadCodeAssist": load_resp, "retrieveUserQuota": quota_resp},
        )


class GeminiApiProvider(BaseProvider):
    spec = ProviderSpec(
        id="gemini_api",
        name="Google Gemini API",
        short_name="Gemini API",
        category="api_wallet",
        category_label="API 余额",
        color="#1a73e8",
        badge="AI Studio Key",
        supports_auto_discover=True,
        supports_batch=True,
        supports_manual_update=True,
        doc_hint="使用 Google AI Studio API Key 检测连通性与可用模型数量，并支持记录本地自设每日/月度预算。",
        auth_modes=[
            {"id": "token", "label": "API Key"},
            {"id": "env", "label": "环境变量"},
        ],
        credential_fields=[
            FieldSpec(
                name="api_key",
                label="GEMINI_API_KEY",
                field_type="password",
                placeholder="AIzaSy...",
                required=True,
                auth_modes=["token"],
            ),
            FieldSpec(
                name="env_var",
                label="环境变量名",
                field_type="text",
                default="GEMINI_API_KEY",
                required=True,
                auth_modes=["env"],
            ),
        ],
        config_fields=[
            FieldSpec(
                name="monthly_budget_usd",
                label="月度自设预算 (USD，可选)",
                field_type="number",
                placeholder="50",
            ),
            FieldSpec(
                name="manual_used_usd",
                label="当前已用金额 (USD，可选)",
                field_type="number",
                default="0",
            ),
        ],
    )

    def fetch(
        self,
        account: dict[str, Any],
        credentials: dict[str, Any],
        config: dict[str, Any],
    ) -> QuotaSnapshot:
        api_key = resolve_secret_value(credentials, "api_key")
        if not api_key:
            return QuotaSnapshot(status="error", error_message="缺少 Gemini API Key。")

        url = f"https://generativelanguage.googleapis.com/v1beta/models?key={urllib.parse.quote(api_key)}&pageSize=50"
        _, resp = http_json("GET", url)
        models = resp.get("models", []) if isinstance(resp, dict) else []

        windows: list[QuotaWindow] = []
        balances: list[BalanceItem] = []
        budget = safe_float(config.get("monthly_budget_usd"))
        used = safe_float(config.get("manual_used_usd"), 0.0) or 0.0
        if budget and budget > 0:
            pct = min(100.0, (used / budget) * 100.0)
            windows.append(
                QuotaWindow(
                    id="budget",
                    label=f"月度预算 (${used:.2f} / ${budget:.2f})",
                    used_percent=pct,
                    used_amount=used,
                    limit_amount=budget,
                    unit="USD",
                )
            )
            balances.append(
                BalanceItem(
                    currency="USD",
                    total_balance=max(0.0, round(budget - used, 4)),
                    used_balance=used,
                    limit_balance=budget,
                    label="预算剩余",
                    is_available=used < budget,
                )
            )

        return QuotaSnapshot(
            status="healthy",
            plan="AI Studio Key",
            windows=windows,
            balances=balances,
            metrics={
                "key_valid": True,
                "available_models": len(models),
                "sample_models": [m.get("name", "").replace("models/", "") for m in models[:5]],
            },
            raw_redacted={"models_count": len(models)},
        )
