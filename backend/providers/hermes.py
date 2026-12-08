"""Hermes Agent / Nous Portal quota & local state.db telemetry adapter."""

from __future__ import annotations

import os
import sqlite3
from pathlib import Path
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
)


def _read_hermes_state_db(db_path_str: str) -> dict[str, Any]:
    """Safely inspect ~/.hermes/state.db in read-only mode without assuming rigid schema."""
    expanded = Path(os.path.expanduser(db_path_str))
    if not expanded.exists() or not expanded.is_file():
        return {}
    uri = f"file:{expanded}?mode=ro"
    info: dict[str, Any] = {"state_db_found": True}
    try:
        conn = sqlite3.connect(uri, uri=True, timeout=3)
        conn.row_factory = sqlite3.Row
        tables = [
            r["name"]
            for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
        ]
        info["tables_count"] = len(tables)
        for tbl in ("sessions", "conversations", "runs", "messages", "usage_events"):
            if tbl in tables:
                cnt = conn.execute(f'SELECT COUNT(*) AS c FROM "{tbl}"').fetchone()["c"]
                info[f"{tbl}_count"] = cnt
                # Try summing token columns if present
                cols = [r["name"] for r in conn.execute(f'PRAGMA table_info("{tbl}")').fetchall()]
                for col in ("total_tokens", "input_tokens", "output_tokens", "cost_usd"):
                    if col in cols:
                        val = conn.execute(f'SELECT COALESCE(SUM("{col}"), 0) AS s FROM "{tbl}"').fetchone()["s"]
                        info[f"{tbl}_{col}_sum"] = round(float(val), 4)
        conn.close()
    except Exception as exc:
        info["state_db_error"] = str(exc)
    return info


class HermesProvider(BaseProvider):
    spec = ProviderSpec(
        id="hermes",
        name="Hermes Agent (Nous Portal)",
        short_name="Hermes",
        category="core_agent",
        category_label="核心 Agent",
        color="#a855f7",
        badge="Nous Portal + state.db",
        supports_auto_discover=True,
        supports_batch=True,
        doc_hint=(
            "支持读取 Hermes Agent 的 ~/.hermes/auth.json（Nous Portal OAuth 会话）及只读扫描 "
            "~/.hermes/state.db 本地会话统计；也支持多套 ~/.hermes* 配置目录。"
        ),
        auth_modes=[
            {"id": "file", "label": "读取本地 auth.json"},
            {"id": "json", "label": "粘贴 auth.json 内容"},
            {"id": "token", "label": "Bearer Token / Portal Key"},
        ],
        credential_fields=[
            FieldSpec(
                name="auth_file_path",
                label="auth.json 路径",
                field_type="file_path",
                placeholder="~/.hermes/auth.json",
                default="~/.hermes/auth.json",
                required=True,
                auth_modes=["file"],
            ),
            FieldSpec(
                name="auth_json",
                label="auth.json 内容",
                field_type="textarea",
                placeholder='{"access_token":"..."}',
                required=True,
                auth_modes=["json"],
            ),
            FieldSpec(
                name="access_token",
                label="Nous Portal OAuth Token / Key",
                field_type="password",
                placeholder="Bearer token...",
                required=True,
                auth_modes=["token"],
            ),
        ],
        config_fields=[
            FieldSpec(
                name="portal_base_url",
                label="Nous Portal Base URL",
                field_type="text",
                default="https://portal.nousresearch.com",
            ),
            FieldSpec(
                name="state_db_path",
                label="本地 state.db 路径（可选）",
                field_type="file_path",
                default="~/.hermes/state.db",
                help_text="若存在则只读统计本地会话与 Token 用量，作为远端额度补充。",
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
        token = ""
        email = ""
        portal_data: dict[str, Any] = {}

        if auth_mode in ("file", "json"):
            data, err = resolve_credential_json(
                credentials,
                default_file_path="~/.hermes/auth.json" if auth_mode == "file" else None,
            )
            if err:
                # If file missing, still check state.db before failing completely
                state_info = _read_hermes_state_db(str(config.get("state_db_path") or "~/.hermes/state.db"))
                if state_info.get("state_db_found"):
                    return QuotaSnapshot(
                        status="warning",
                        plan="Hermes (仅本地 state.db)",
                        metrics=state_info,
                        error_message=err,
                        error_hint="未找到 auth.json，当前仅展示本地 state.db 统计。请运行 `hermes` 登录 Nous Portal。",
                    )
                return QuotaSnapshot(
                    status="error",
                    error_message=err,
                    error_hint="请检查 ~/.hermes/auth.json 是否存在，或改用粘贴 Token 模式。",
                )
            portal_data = data
            for candidate in (
                data.get("access_token"),
                data.get("token"),
                (data.get("nous") or {}).get("access_token") if isinstance(data.get("nous"), dict) else None,
                (data.get("portal") or {}).get("access_token") if isinstance(data.get("portal"), dict) else None,
            ):
                if candidate and str(candidate).strip():
                    token = str(candidate).strip()
                    break
        else:
            token = str(credentials.get("access_token") or "").strip()

        if token:
            claims = decode_jwt_payload(token)
            if claims.get("email"):
                email = str(claims["email"])

        state_info = _read_hermes_state_db(str(config.get("state_db_path") or "~/.hermes/state.db"))
        base_url = str(config.get("portal_base_url") or "https://portal.nousresearch.com").strip().rstrip("/")

        if not token:
            if state_info.get("state_db_found"):
                return QuotaSnapshot(
                    status="warning",
                    plan="Hermes (本地记录)",
                    metrics=state_info,
                    error_message="auth.json 中未检测到 access_token（可能仅存 refresh_token）。",
                    error_hint="建议运行一次 `hermes` 刷新会话令牌。",
                )
            return QuotaSnapshot(status="error", error_message="缺少 Hermes / Nous Portal Token。")

        headers = {"Authorization": f"Bearer {token}"}
        billing_resp: dict[str, Any] = {}
        account_resp: dict[str, Any] = {}
        portal_error: str | None = None

        try:
            _, br = http_json("GET", f"{base_url}/api/billing/state", headers=headers)
            if isinstance(br, dict):
                billing_resp = br
        except HttpError as err:
            portal_error = f"Billing API HTTP {err.status_code}"

        try:
            _, ar = http_json("GET", f"{base_url}/api/oauth/account", headers=headers)
            if isinstance(ar, dict):
                account_resp = ar
        except HttpError as err:
            if not portal_error:
                portal_error = f"Account API HTTP {err.status_code}"

        windows: list[QuotaWindow] = []
        balances: list[BalanceItem] = []
        metrics = dict(state_info)

        # Parse flexible billing/usage fields from Nous Portal
        plan = (
            billing_resp.get("plan")
            or billing_resp.get("tier")
            or billing_resp.get("subscription_tier")
            or account_resp.get("plan")
            or account_resp.get("tier")
            or "Nous Portal"
        )
        if not email and account_resp.get("email"):
            email = str(account_resp["email"])

        # Included subscription windows (daily/weekly/monthly)
        for key, label, sec in (
            ("daily", "每日订阅额度", 86400),
            ("weekly", "每周订阅额度", 604800),
            ("monthly", "每月订阅额度", 2592000),
        ):
            w_obj = billing_resp.get(key) or (billing_resp.get("windows") or {}).get(key)
            if isinstance(w_obj, dict):
                pct = safe_float(w_obj.get("used_percent") or w_obj.get("utilization") or w_obj.get("percent"))
                if pct is not None:
                    windows.append(
                        QuotaWindow(
                            id=f"hermes_{key}",
                            label=label,
                            used_percent=pct,
                            reset_at=epoch_to_iso(w_obj.get("resets_at") or w_obj.get("reset_at")),
                            window_seconds=sec,
                        )
                    )

        # Credit balance
        for bal_key in ("balance_usd", "credits_usd", "credit_balance", "balance", "remaining_credits"):
            bval = safe_float(billing_resp.get(bal_key))
            if bval is not None:
                balances.append(
                    BalanceItem(
                        currency="USD",
                        total_balance=round(bval, 4),
                        label="Portal 余额",
                        is_available=bval > 0,
                    )
                )
                break

        if portal_error and not windows and not balances:
            if state_info.get("state_db_found"):
                return QuotaSnapshot(
                    status="warning",
                    plan="Hermes (Portal 受限 · 本地可用)",
                    account_identity=email or None,
                    metrics=metrics,
                    error_message=f"{portal_error}（静态推理 Key 无法访问 Portal 账单接口）",
                    error_hint="Nous Portal 仅 OAuth 会话令牌可查询 /api/billing/state，目前展示本地 state.db 统计。",
                    raw_redacted={"portal_keys": list(portal_data.keys()), "state": state_info},
                )
            return QuotaSnapshot(
                status="error",
                account_identity=email or None,
                error_message=portal_error,
                error_hint="请确认使用的是 hermes CLI 的 OAuth 会话令牌，而非静态 API Key。",
            )

        return QuotaSnapshot(
            status="unknown",
            plan=str(plan),
            account_identity=email or None,
            windows=windows,
            balances=balances,
            metrics=metrics,
            raw_redacted={"billing": billing_resp, "account": account_resp, "state": state_info},
        )
