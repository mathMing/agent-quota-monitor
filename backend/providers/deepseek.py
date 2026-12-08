"""DeepSeek API & DeepSeek Harness (DSH) quota adapters."""

from __future__ import annotations

import json
from typing import Any

from backend.models import BalanceItem, FieldSpec, ProviderSpec, QuotaSnapshot, QuotaWindow
from backend.providers.base import (
    BaseProvider,
    extract_dot_path,
    http_json,
    resolve_secret_value,
    safe_float,
)


def _parse_deepseek_balance_payload(resp: dict[str, Any]) -> tuple[list[BalanceItem], dict[str, Any]]:
    is_available = bool(resp.get("is_available", True))
    infos = resp.get("balance_infos") or []
    balances: list[BalanceItem] = []
    for info in infos:
        if not isinstance(info, dict):
            continue
        currency = str(info.get("currency") or "CNY").upper()
        total = safe_float(info.get("total_balance"), 0.0) or 0.0
        granted = safe_float(info.get("granted_balance"))
        topped = safe_float(info.get("topped_up_balance"))
        balances.append(
            BalanceItem(
                currency=currency,
                total_balance=round(total, 4),
                granted_balance=round(granted, 4) if granted is not None else None,
                topped_up_balance=round(topped, 4) if topped is not None else None,
                label="账户总余额",
                is_available=is_available and total > 0,
            )
        )
    return balances, {"is_available": is_available}


class DeepSeekProvider(BaseProvider):
    spec = ProviderSpec(
        id="deepseek",
        name="DeepSeek API",
        short_name="DeepSeek",
        category="core_agent",
        category_label="核心 Agent",
        color="#4d6bfe",
        badge="官方余额 API",
        supports_auto_discover=True,
        supports_batch=True,
        doc_hint="调用官方 GET /user/balance，实时返回人民币/美元总余额、赠金余额与充值余额明细，支持添加多个 API Key。",
        auth_modes=[
            {"id": "token", "label": "API Key"},
            {"id": "env", "label": "环境变量"},
        ],
        credential_fields=[
            FieldSpec(
                name="api_key",
                label="DeepSeek API Key",
                field_type="password",
                placeholder="sk-...",
                required=True,
                auth_modes=["token"],
            ),
            FieldSpec(
                name="env_var",
                label="环境变量名",
                field_type="text",
                default="DEEPSEEK_API_KEY",
                required=True,
                auth_modes=["env"],
            ),
        ],
        config_fields=[
            FieldSpec(
                name="base_url",
                label="API Base URL",
                field_type="text",
                default="https://api.deepseek.com",
                placeholder="https://api.deepseek.com",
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
            return QuotaSnapshot(status="error", error_message="缺少 DeepSeek API Key。")

        base_url = str(config.get("base_url") or "https://api.deepseek.com").strip().rstrip("/")
        _, resp = http_json(
            "GET",
            f"{base_url}/user/balance",
            headers={"Authorization": f"Bearer {api_key}"},
        )
        if not isinstance(resp, dict):
            return QuotaSnapshot(status="error", error_message="DeepSeek 返回非 JSON 数据。")

        balances, metrics = _parse_deepseek_balance_payload(resp)
        return QuotaSnapshot(
            status="unknown",
            plan="DeepSeek Pay-as-you-go",
            balances=balances,
            metrics=metrics,
            raw_redacted=resp,
        )


class DeepSeekHarnessProvider(BaseProvider):
    spec = ProviderSpec(
        id="deepseek_harness",
        name="DeepSeek Harness (DSH)",
        short_name="DSH",
        category="core_agent",
        category_label="核心 Agent",
        color="#6366f1",
        badge="DSH 多后端/窗口",
        supports_auto_discover=False,
        supports_batch=True,
        supports_manual_update=True,
        doc_hint=(
            "专为 DeepSeek Harness (DSH) 设计：支持 ① 直连 DeepSeek 官方余额 + 本地预算追踪；"
            "② 接入 DSH 自定义网关/插件余额接口；③ 纯本地滚动窗口（如 5h/每日请求数上限）计量。"
        ),
        auth_modes=[
            {"id": "token", "label": "API Key / 网关令牌"},
            {"id": "manual", "label": "仅本地窗口计量"},
        ],
        credential_fields=[
            FieldSpec(
                name="api_key",
                label="API Key / 网关 Token",
                field_type="password",
                placeholder="sk-...（仅本地窗口模式可留空）",
                auth_modes=["token"],
            ),
        ],
        config_fields=[
            FieldSpec(
                name="dsh_mode",
                label="DSH 接入模式",
                field_type="select",
                default="deepseek_api",
                options=[
                    {"value": "deepseek_api", "label": "DeepSeek 官方余额 + 本地预算"},
                    {"value": "dsh_gateway", "label": "DSH 第三方网关余额端点"},
                    {"value": "local_windows", "label": "本地滚动窗口自计（5h/7d）"},
                ],
            ),
            FieldSpec(
                name="gateway_url",
                label="网关余额 URL（dsh_gateway 模式）",
                field_type="text",
                placeholder="https://your-dsh-gateway/api/balance",
            ),
            FieldSpec(
                name="auth_scheme",
                label="鉴权头格式",
                field_type="select",
                default="bearer",
                options=[
                    {"value": "bearer", "label": "Authorization: Bearer <key>"},
                    {"value": "raw", "label": "Authorization: <key>"},
                ],
            ),
            FieldSpec(
                name="currency",
                label="币种",
                field_type="select",
                default="CNY",
                options=[
                    {"value": "CNY", "label": "CNY (¥)"},
                    {"value": "USD", "label": "USD ($)"},
                ],
            ),
            FieldSpec(
                name="window_5h_limit",
                label="5h 请求/次数上限（本地窗口）",
                field_type="number",
                default="120",
            ),
            FieldSpec(
                name="window_5h_used",
                label="当前 5h 已用次数",
                field_type="number",
                default="0",
            ),
            FieldSpec(
                name="window_7d_limit",
                label="7d 请求/次数上限（可选）",
                field_type="number",
                default="1000",
            ),
            FieldSpec(
                name="window_7d_used",
                label="当前 7d 已用次数",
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
        mode = str(config.get("dsh_mode") or "deepseek_api").strip()
        if account.get("auth_mode") == "manual":
            mode = "local_windows"

        windows: list[QuotaWindow] = []
        balances: list[BalanceItem] = []
        metrics: dict[str, Any] = {"dsh_mode": mode}
        raw: dict[str, Any] = {}

        if mode == "deepseek_api":
            api_key = resolve_secret_value(credentials, "api_key")
            if not api_key:
                return QuotaSnapshot(status="error", error_message="DSH (DeepSeek 官方模式) 缺少 API Key。")
            _, resp = http_json(
                "GET",
                "https://api.deepseek.com/user/balance",
                headers={"Authorization": f"Bearer {api_key}"},
            )
            if isinstance(resp, dict):
                balances, m = _parse_deepseek_balance_payload(resp)
                metrics.update(m)
                raw = resp
        elif mode == "dsh_gateway":
            gw_url = str(config.get("gateway_url") or "").strip()
            if not gw_url:
                return QuotaSnapshot(status="error", error_message="请配置 DSH 网关余额 URL。")
            api_key = resolve_secret_value(credentials, "api_key")
            headers: dict[str, str] = {}
            if api_key:
                scheme = str(config.get("auth_scheme") or "bearer")
                headers["Authorization"] = f"Bearer {api_key}" if scheme == "bearer" else api_key
            _, resp = http_json("GET", gw_url, headers=headers)
            raw = resp if isinstance(resp, dict) else {"body": resp}
            if isinstance(resp, dict):
                if isinstance(resp.get("balance_infos"), list):
                    balances, m = _parse_deepseek_balance_payload(resp)
                    metrics.update(m)
                else:
                    bal = None
                    for path in (
                        "total_balance",
                        "available_balance",
                        "balance",
                        "data.total_balance",
                        "data.available_balance",
                        "data.balance",
                        "data.totalBalance",
                    ):
                        v = safe_float(extract_dot_path(resp, path))
                        if v is not None:
                            bal = v
                            break
                    currency = str(config.get("currency") or resp.get("currency") or "CNY").upper()
                    if bal is not None:
                        balances.append(
                            BalanceItem(
                                currency=currency,
                                total_balance=round(bal, 4),
                                label="网关可用余额",
                                is_available=bal > 0,
                            )
                        )

        # Attach local window meters if configured (always for local_windows, optional for others)
        w5_lim = safe_float(config.get("window_5h_limit"))
        w5_used = safe_float(config.get("window_5h_used"), 0.0) or 0.0
        w7_lim = safe_float(config.get("window_7d_limit"))
        w7_used = safe_float(config.get("window_7d_used"), 0.0) or 0.0

        if mode == "local_windows" or (w5_lim and w5_used > 0):
            if w5_lim and w5_lim > 0:
                windows.append(
                    QuotaWindow(
                        id="dsh_5h",
                        label=f"5h 窗口 ({int(w5_used)}/{int(w5_lim)})",
                        used_percent=(w5_used / w5_lim) * 100.0,
                        used_amount=w5_used,
                        limit_amount=w5_lim,
                        window_seconds=18000,
                        unit="次",
                    )
                )
            if w7_lim and w7_lim > 0:
                windows.append(
                    QuotaWindow(
                        id="dsh_7d",
                        label=f"7d 周窗口 ({int(w7_used)}/{int(w7_lim)})",
                        used_percent=(w7_used / w7_lim) * 100.0,
                        used_amount=w7_used,
                        limit_amount=w7_lim,
                        window_seconds=604800,
                        unit="次",
                    )
                )

        if not balances and not windows:
            return QuotaSnapshot(
                status="error",
                error_message="未解析到余额或本地窗口数据，请检查接口响应或窗口上限设置。",
                raw_redacted=raw,
            )

        plan_label = {
            "deepseek_api": "DSH · 官方余额",
            "dsh_gateway": "DSH · 网关接入",
            "local_windows": "DSH · 本地计量",
        }.get(mode, "DSH")

        return QuotaSnapshot(
            status="unknown",
            plan=plan_label,
            windows=windows,
            balances=balances,
            metrics=metrics,
            raw_redacted=raw,
        )
