"""Relay (New API / One API), Custom HTTP, and Manual Self-Tracked adapters."""

from __future__ import annotations

import json
from typing import Any

from backend.models import BalanceItem, FieldSpec, ProviderSpec, QuotaSnapshot, QuotaWindow
from backend.providers.base import (
    BaseProvider,
    epoch_to_iso,
    extract_dot_path,
    http_json,
    resolve_secret_value,
    safe_float,
)


class NewApiProvider(BaseProvider):
    spec = ProviderSpec(
        id="new_api",
        name="New API / One API / 中转站",
        short_name="New API",
        category="custom",
        category_label="中转/自定义",
        color="#f59e0b",
        badge="通用中转站",
        supports_auto_discover=False,
        supports_batch=True,
        doc_hint=(
            "适配 New API / One API / Veloera / Sub2API 等中转平台：支持通过普通 API Key 查询 "
            "/v1/dashboard/billing/subscription，或使用 System Access Token + User ID 查询 /api/user/self。"
        ),
        auth_modes=[
            {"id": "token", "label": "API Key (Billing 接口)"},
            {"id": "system", "label": "System Token (/api/user/self)"},
        ],
        credential_fields=[
            FieldSpec(
                name="api_key",
                label="API Key / Access Token",
                field_type="password",
                placeholder="sk-... 或系统访问令牌",
                required=True,
            ),
            FieldSpec(
                name="user_id",
                label="New-Api-User (User ID)",
                field_type="text",
                placeholder="例如: 1（仅 System Token 模式必填）",
                auth_modes=["system"],
            ),
        ],
        config_fields=[
            FieldSpec(
                name="base_url",
                label="中转站 Base URL",
                field_type="text",
                placeholder="https://your-relay.example.com",
                required=True,
            ),
            FieldSpec(
                name="quota_divisor",
                label="Quota 换算除数（默认 500000 = $1）",
                field_type="number",
                default="500000",
            ),
            FieldSpec(
                name="currency",
                label="显示币种",
                field_type="select",
                default="USD",
                options=[
                    {"value": "USD", "label": "USD ($)"},
                    {"value": "CNY", "label": "CNY (¥)"},
                ],
            ),
        ],
    )

    def fetch(
        self,
        account: dict[str, Any],
        credentials: dict[str, Any],
        config: dict[str, Any],
    ) -> QuotaSnapshot:
        token = resolve_secret_value(credentials, "api_key")
        base_url = str(config.get("base_url") or "").strip().rstrip("/")
        if not token or not base_url:
            return QuotaSnapshot(status="error", error_message="请填写中转站 Base URL 与 Key。")

        auth_mode = account.get("auth_mode") or "token"
        currency = str(config.get("currency") or "USD").upper()
        divisor = safe_float(config.get("quota_divisor"), 500000.0) or 500000.0

        if auth_mode == "system":
            headers = {"Authorization": token}
            uid = str(credentials.get("user_id") or "").strip()
            if uid:
                headers["New-Api-User"] = uid
            _, resp = http_json("GET", f"{base_url}/api/user/self", headers=headers)
            data = resp.get("data") if isinstance(resp, dict) and isinstance(resp.get("data"), dict) else resp
            if not isinstance(data, dict):
                return QuotaSnapshot(status="error", error_message="中转站 /api/user/self 返回异常。")
            quota_raw = safe_float(data.get("quota"), 0.0) or 0.0
            used_raw = safe_float(data.get("used_quota"), 0.0) or 0.0
            rem = round(quota_raw / divisor, 4)
            used = round(used_raw / divisor, 4)
            total = rem + used
            windows = []
            if total > 0:
                windows.append(
                    QuotaWindow(
                        id="relay_quota",
                        label=f"累计额度 ({used:.2f}/{total:.2f} {currency})",
                        used_percent=(used / total) * 100.0,
                        used_amount=used,
                        limit_amount=total,
                        unit=currency,
                    )
                )
            return QuotaSnapshot(
                status="unknown",
                plan=str(data.get("group") or "New API"),
                account_identity=str(data.get("username") or data.get("display_name") or "") or None,
                windows=windows,
                balances=[
                    BalanceItem(
                        currency=currency,
                        total_balance=rem,
                        used_balance=used,
                        limit_balance=total,
                        label="剩余额度",
                        is_available=rem > 0,
                    )
                ],
                raw_redacted=resp if isinstance(resp, dict) else {"data": resp},
            )

        # Standard API Key billing endpoints
        headers = {"Authorization": f"Bearer {token}"}
        _, sub = http_json("GET", f"{base_url}/v1/dashboard/billing/subscription", headers=headers)
        hard_limit = safe_float((sub or {}).get("hard_limit_usd")) if isinstance(sub, dict) else None
        used_usd = 0.0
        try:
            _, usage = http_json("GET", f"{base_url}/v1/dashboard/billing/usage", headers=headers)
            if isinstance(usage, dict) and usage.get("total_usage") is not None:
                # OpenAI billing usage returns cents
                used_usd = round(float(usage["total_usage"]) / 100.0, 4)
        except Exception:
            pass

        balances = []
        windows = []
        if hard_limit is not None:
            rem = max(0.0, round(hard_limit - used_usd, 4))
            balances.append(
                BalanceItem(
                    currency=currency,
                    total_balance=rem,
                    used_balance=used_usd,
                    limit_balance=hard_limit,
                    label="剩余额度",
                    is_available=rem > 0,
                )
            )
            if hard_limit > 0:
                windows.append(
                    QuotaWindow(
                        id="billing_sub",
                        label=f"总额度 ({used_usd:.2f}/{hard_limit:.2f})",
                        used_percent=(used_usd / hard_limit) * 100.0,
                        used_amount=used_usd,
                        limit_amount=hard_limit,
                        unit=currency,
                    )
                )

        return QuotaSnapshot(
            status="unknown",
            plan="One API / Relay",
            windows=windows,
            balances=balances,
            raw_redacted=sub if isinstance(sub, dict) else {"sub": sub},
        )


class CustomHttpProvider(BaseProvider):
    spec = ProviderSpec(
        id="custom_http",
        name="自定义 HTTP 接口",
        short_name="Custom API",
        category="custom",
        category_label="中转/自定义",
        color="#ec4899",
        badge="JSON 路径提取",
        supports_auto_discover=False,
        supports_batch=False,
        doc_hint="为任意其他 Agent 平台配置 HTTP 接口与 JSON 点号路径（如 data.balance_infos.0.total_balance），零代码扩展。",
        auth_modes=[
            {"id": "token", "label": "自定义鉴权头"},
        ],
        credential_fields=[
            FieldSpec(
                name="api_key",
                label="Token / API Key（可选）",
                field_type="password",
            ),
        ],
        config_fields=[
            FieldSpec(name="url", label="请求 URL", field_type="text", placeholder="https://api.example.com/usage", required=True),
            FieldSpec(
                name="method",
                label="请求方法",
                field_type="select",
                default="GET",
                options=[{"value": "GET", "label": "GET"}, {"value": "POST", "label": "POST"}],
            ),
            FieldSpec(
                name="auth_scheme",
                label="鉴权方式",
                field_type="select",
                default="bearer",
                options=[
                    {"value": "bearer", "label": "Authorization: Bearer <token>"},
                    {"value": "raw", "label": "Authorization: <token>"},
                    {"value": "x-api-key", "label": "x-api-key: <token>"},
                    {"value": "none", "label": "无鉴权头"},
                ],
            ),
            FieldSpec(name="extra_headers_json", label="附加请求头 JSON（可选）", field_type="text", placeholder='{"X-Custom":"1"}'),
            FieldSpec(name="balance_path", label="余额字段路径（如 data.balance）", field_type="text"),
            FieldSpec(name="used_percent_path", label="已用百分比路径（如 data.used_percent）", field_type="text"),
            FieldSpec(name="reset_at_path", label="重置时间路径（可选）", field_type="text"),
            FieldSpec(name="plan_path", label="套餐名称路径（可选）", field_type="text"),
            FieldSpec(name="divisor", label="数值除数（默认 1）", field_type="number", default="1"),
            FieldSpec(
                name="currency",
                label="币种",
                field_type="select",
                default="USD",
                options=[{"value": "USD", "label": "USD"}, {"value": "CNY", "label": "CNY"}],
            ),
        ],
    )

    def fetch(
        self,
        account: dict[str, Any],
        credentials: dict[str, Any],
        config: dict[str, Any],
    ) -> QuotaSnapshot:
        url = str(config.get("url") or "").strip()
        if not url:
            return QuotaSnapshot(status="error", error_message="缺少请求 URL。")

        method = str(config.get("method") or "GET").upper()
        scheme = str(config.get("auth_scheme") or "bearer")
        token = resolve_secret_value(credentials, "api_key")
        headers: dict[str, str] = {}

        if token and scheme != "none":
            if scheme == "bearer":
                headers["Authorization"] = f"Bearer {token}"
            elif scheme == "raw":
                headers["Authorization"] = token
            elif scheme == "x-api-key":
                headers["x-api-key"] = token

        extra_raw = str(config.get("extra_headers_json") or "").strip()
        if extra_raw:
            try:
                parsed_h = json.loads(extra_raw)
                if isinstance(parsed_h, dict):
                    headers.update({str(k): str(v) for k, v in parsed_h.items()})
            except Exception:
                pass

        _, resp = http_json(method, url, headers=headers, body={} if method == "POST" else None)
        divisor = safe_float(config.get("divisor"), 1.0) or 1.0
        currency = str(config.get("currency") or "USD").upper()

        balances: list[BalanceItem] = []
        windows: list[QuotaWindow] = []

        bal_raw = safe_float(extract_dot_path(resp, config.get("balance_path")))
        if bal_raw is not None:
            bal = round(bal_raw / divisor, 4)
            balances.append(
                BalanceItem(currency=currency, total_balance=bal, label="提取余额", is_available=bal > 0)
            )

        pct_raw = safe_float(extract_dot_path(resp, config.get("used_percent_path")))
        if pct_raw is not None:
            if 0 < pct_raw <= 1.0 and str(config.get("percent_is_fraction", "")).lower() == "true":
                pct_raw *= 100.0
            reset_raw = extract_dot_path(resp, config.get("reset_at_path"))
            windows.append(
                QuotaWindow(
                    id="custom_window",
                    label="主配额窗口",
                    used_percent=pct_raw,
                    reset_at=epoch_to_iso(reset_raw) if reset_raw is not None else None,
                )
            )

        plan_raw = extract_dot_path(resp, config.get("plan_path"))
        return QuotaSnapshot(
            status="unknown",
            plan=str(plan_raw) if plan_raw else "Custom HTTP",
            windows=windows,
            balances=balances,
            raw_redacted=resp if isinstance(resp, dict) else {"response": resp},
        )


class ManualTrackerProvider(BaseProvider):
    spec = ProviderSpec(
        id="manual",
        name="手动/自计配额 (Cursor / Windsurf / Antigravity / 通用)",
        short_name="自计配额",
        category="custom",
        category_label="中转/自定义",
        color="#64748b",
        badge="手动步进 / 重置",
        supports_auto_discover=False,
        supports_batch=False,
        supports_manual_update=True,
        doc_hint="适用于暂未开放公开查询接口的订阅工具（如 Cursor、Windsurf、Trae 等），可在详情页一键 +1/+10 计次或更新剩余余额。",
        auth_modes=[
            {"id": "manual", "label": "本地自计账本"},
        ],
        credential_fields=[],
        config_fields=[
            FieldSpec(name="plan_name", label="套餐名", field_type="text", default="Pro Plan"),
            FieldSpec(name="window_label", label="主配额名称", field_type="text", default="月度快速请求"),
            FieldSpec(name="limit_amount", label="配额上限", field_type="number", default="500"),
            FieldSpec(name="used_amount", label="当前已用", field_type="number", default="0"),
            FieldSpec(name="unit", label="单位", field_type="text", default="次"),
            FieldSpec(name="balance_amount", label="可用余额（可选）", field_type="number", placeholder="留空则不显示余额"),
            FieldSpec(
                name="currency",
                label="余额币种",
                field_type="select",
                default="USD",
                options=[{"value": "USD", "label": "USD"}, {"value": "CNY", "label": "CNY"}],
            ),
        ],
    )

    def fetch(
        self,
        account: dict[str, Any],
        credentials: dict[str, Any],
        config: dict[str, Any],
    ) -> QuotaSnapshot:
        limit = safe_float(config.get("limit_amount"), 500.0) or 500.0
        used = safe_float(config.get("used_amount"), 0.0) or 0.0
        unit = str(config.get("unit") or "次")
        label = str(config.get("window_label") or "主配额")
        plan = str(config.get("plan_name") or "Manual")

        windows: list[QuotaWindow] = []
        if limit > 0:
            windows.append(
                QuotaWindow(
                    id="manual_primary",
                    label=f"{label} ({int(used) if used.is_integer() else used}/{int(limit) if limit.is_integer() else limit} {unit})",
                    used_percent=(used / limit) * 100.0,
                    used_amount=used,
                    limit_amount=limit,
                    unit=unit,
                )
            )

        balances: list[BalanceItem] = []
        bal = safe_float(config.get("balance_amount"))
        if bal is not None:
            balances.append(
                BalanceItem(
                    currency=str(config.get("currency") or "USD").upper(),
                    total_balance=round(bal, 4),
                    label="手动记录余额",
                    is_available=bal > 0,
                )
            )

        return QuotaSnapshot(
            status="unknown",
            plan=plan,
            windows=windows,
            balances=balances,
            raw_redacted={"manual_config": config},
        )
