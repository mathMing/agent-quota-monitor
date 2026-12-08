"""API Wallet & Balance adapters: OpenRouter, Moonshot, Kimi Coding, SiliconFlow, OpenAI API."""

from __future__ import annotations

import datetime as dt
from typing import Any

from backend.models import BalanceItem, FieldSpec, ProviderSpec, QuotaSnapshot, QuotaWindow
from backend.providers.base import (
    BaseProvider,
    HttpError,
    epoch_to_iso,
    http_json,
    resolve_secret_value,
    safe_float,
)


class OpenRouterProvider(BaseProvider):
    spec = ProviderSpec(
        id="openrouter",
        name="OpenRouter",
        short_name="OpenRouter",
        category="api_wallet",
        category_label="API 余额",
        color="#6366f1",
        badge="Credits + Key 限额",
        supports_auto_discover=True,
        supports_batch=True,
        doc_hint="调用 /api/v1/key 查看单 Key 预算、日/周/月消耗及免费模型日限额；若填管理 Key 还可调用 /api/v1/credits 获取账户总充值与余额。",
        auth_modes=[
            {"id": "token", "label": "API Key / Management Key"},
            {"id": "env", "label": "环境变量"},
        ],
        credential_fields=[
            FieldSpec(
                name="api_key",
                label="OpenRouter Key",
                field_type="password",
                placeholder="sk-or-v1-...",
                required=True,
                auth_modes=["token"],
            ),
            FieldSpec(
                name="env_var",
                label="环境变量名",
                field_type="text",
                default="OPENROUTER_API_KEY",
                required=True,
                auth_modes=["env"],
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
        api_key = resolve_secret_value(credentials, "api_key")
        if not api_key:
            return QuotaSnapshot(status="error", error_message="缺少 OpenRouter Key。")

        headers = {"Authorization": f"Bearer {api_key}"}
        key_data: dict[str, Any] = {}
        credits_data: dict[str, Any] = {}

        try:
            _, kresp = http_json("GET", "https://openrouter.ai/api/v1/key", headers=headers)
            if isinstance(kresp, dict):
                key_data = kresp.get("data") if isinstance(kresp.get("data"), dict) else kresp
        except HttpError as err:
            if err.status_code in (401, 403):
                raise

        try:
            _, cresp = http_json("GET", "https://openrouter.ai/api/v1/credits", headers=headers)
            if isinstance(cresp, dict):
                credits_data = cresp.get("data") if isinstance(cresp.get("data"), dict) else cresp
        except HttpError:
            # Non-management keys return 403 on /credits; that's expected
            pass

        balances: list[BalanceItem] = []
        windows: list[QuotaWindow] = []
        metrics: dict[str, Any] = {}

        total_credits = safe_float(credits_data.get("total_credits"))
        total_usage = safe_float(credits_data.get("total_usage"))
        if total_credits is not None and total_usage is not None:
            rem = max(0.0, round(total_credits - total_usage, 4))
            balances.append(
                BalanceItem(
                    currency="USD",
                    total_balance=rem,
                    used_balance=round(total_usage, 4),
                    limit_balance=round(total_credits, 4),
                    label="账户总余额",
                    is_available=rem > 0,
                )
            )

        limit = safe_float(key_data.get("limit"))
        limit_rem = safe_float(key_data.get("limit_remaining"))
        key_usage = safe_float(key_data.get("usage"))
        if limit is not None and limit > 0 and limit_rem is not None:
            used_val = max(0.0, limit - limit_rem)
            windows.append(
                QuotaWindow(
                    id="key_limit",
                    label=f"Key 消费限额 (${used_val:.2f}/${limit:.2f})",
                    used_percent=(used_val / limit) * 100.0,
                    used_amount=used_val,
                    limit_amount=limit,
                    unit="USD",
                )
            )
            if not balances:
                balances.append(
                    BalanceItem(
                        currency="USD",
                        total_balance=round(limit_rem, 4),
                        used_balance=round(used_val, 4),
                        limit_balance=round(limit, 4),
                        label="Key 剩余额度",
                        is_available=limit_rem > 0,
                    )
                )

        # Free model daily requests if reported
        free_req = key_data.get("free_model_daily_requests")
        if isinstance(free_req, dict) and free_req.get("limit"):
            f_lim = float(free_req["limit"])
            f_used = float(free_req.get("used") or 0)
            windows.append(
                QuotaWindow(
                    id="free_daily",
                    label=f"免费模型日请求 ({int(f_used)}/{int(f_lim)})",
                    used_percent=(f_used / f_lim) * 100.0 if f_lim > 0 else 0.0,
                    used_amount=f_used,
                    limit_amount=f_lim,
                    window_seconds=86400,
                    unit="次",
                    is_secondary=True,
                )
            )

        for k in ("usage_daily", "usage_weekly", "usage_monthly", "is_free_tier", "label"):
            if k in key_data:
                metrics[k] = key_data[k]
        if key_usage is not None:
            metrics["key_total_usage_usd"] = round(key_usage, 4)

        return QuotaSnapshot(
            status="unknown",
            plan="Free Tier" if key_data.get("is_free_tier") else "OpenRouter",
            account_identity=str(key_data.get("label") or "") or None,
            windows=windows,
            balances=balances,
            metrics=metrics,
            raw_redacted={"key": key_data, "credits": credits_data},
        )


class MoonshotProvider(BaseProvider):
    spec = ProviderSpec(
        id="moonshot",
        name="Moonshot / Kimi API",
        short_name="Moonshot",
        category="api_wallet",
        category_label="API 余额",
        color="#0ea5e9",
        badge="CN / Global 余额",
        supports_auto_discover=True,
        supports_batch=True,
        doc_hint="调用 Moonshot /v1/users/me/balance 接口查询现金余额与代金券余额（支持国内 moonshot.cn CNY 与国际 moonshot.ai USD）。",
        auth_modes=[
            {"id": "token", "label": "API Key"},
            {"id": "env", "label": "环境变量"},
        ],
        credential_fields=[
            FieldSpec(
                name="api_key",
                label="Moonshot API Key",
                field_type="password",
                placeholder="sk-...",
                required=True,
                auth_modes=["token"],
            ),
            FieldSpec(
                name="env_var",
                label="环境变量名",
                field_type="text",
                default="MOONSHOT_API_KEY",
                required=True,
                auth_modes=["env"],
            ),
        ],
        config_fields=[
            FieldSpec(
                name="region",
                label="服务区域",
                field_type="select",
                default="cn",
                options=[
                    {"value": "cn", "label": "国内版 (api.moonshot.cn · CNY)"},
                    {"value": "global", "label": "国际版 (api.moonshot.ai · USD)"},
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
        api_key = resolve_secret_value(credentials, "api_key")
        if not api_key:
            return QuotaSnapshot(status="error", error_message="缺少 Moonshot API Key。")

        region = str(config.get("region") or "cn")
        host = "https://api.moonshot.ai" if region == "global" else "https://api.moonshot.cn"
        currency = "USD" if region == "global" else "CNY"

        _, resp = http_json(
            "GET",
            f"{host}/v1/users/me/balance",
            headers={"Authorization": f"Bearer {api_key}"},
        )
        data = resp.get("data") if isinstance(resp, dict) and isinstance(resp.get("data"), dict) else resp
        if not isinstance(data, dict):
            return QuotaSnapshot(status="error", error_message="Moonshot 返回非预期格式。")

        avail = safe_float(data.get("available_balance"), 0.0) or 0.0
        cash = safe_float(data.get("cash_balance"))
        voucher = safe_float(data.get("voucher_balance"))

        return QuotaSnapshot(
            status="unknown",
            plan=f"Moonshot ({region.upper()})",
            balances=[
                BalanceItem(
                    currency=currency,
                    total_balance=round(avail, 4),
                    topped_up_balance=round(cash, 4) if cash is not None else None,
                    granted_balance=round(voucher, 4) if voucher is not None else None,
                    label="可用余额",
                    is_available=avail > 0,
                )
            ],
            raw_redacted=resp if isinstance(resp, dict) else {"data": resp},
        )


class KimiCodingProvider(BaseProvider):
    spec = ProviderSpec(
        id="kimi_coding",
        name="Kimi for Coding",
        short_name="Kimi Coding",
        category="coding_plan",
        category_label="Coding 套餐",
        color="#06b6d4",
        badge="5h + 7d 套餐",
        supports_auto_discover=True,
        supports_batch=True,
        doc_hint="查询 Kimi for Coding 订阅套餐（api.kimi.com/coding/v1/usages）的 5 小时滚动窗口、每周上限与重置倒计时。",
        auth_modes=[
            {"id": "token", "label": "Kimi Coding API Key"},
            {"id": "env", "label": "环境变量"},
        ],
        credential_fields=[
            FieldSpec(
                name="api_key",
                label="KIMI_API_KEY",
                field_type="password",
                placeholder="sk-kimi-...",
                required=True,
                auth_modes=["token"],
            ),
            FieldSpec(
                name="env_var",
                label="环境变量名",
                field_type="text",
                default="KIMI_API_KEY",
                required=True,
                auth_modes=["env"],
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
            return QuotaSnapshot(status="error", error_message="缺少 Kimi Coding API Key。")

        _, resp = http_json(
            "GET",
            "https://api.kimi.com/coding/v1/usages",
            headers={"Authorization": f"Bearer {api_key}"},
        )
        if not isinstance(resp, dict):
            return QuotaSnapshot(status="error", error_message="Kimi Coding 返回异常。")

        windows: list[QuotaWindow] = []
        # Handle common structures: {"usage": {...}, "limits": [...]} or {"data": ...}
        root = resp.get("data") if isinstance(resp.get("data"), dict) else resp
        usage_block = root.get("usage")
        if isinstance(usage_block, dict):
            limit_v = safe_float(usage_block.get("limit"))
            used_v = safe_float(usage_block.get("used"))
            rem_v = safe_float(usage_block.get("remaining"))
            if limit_v and limit_v > 0:
                if used_v is None and rem_v is not None:
                    used_v = limit_v - rem_v
                pct = ((used_v or 0.0) / limit_v) * 100.0
                windows.append(
                    QuotaWindow(
                        id="weekly",
                        label=f"每周限额 ({int(used_v or 0)}/{int(limit_v)})",
                        used_percent=pct,
                        reset_at=epoch_to_iso(usage_block.get("resetTime") or usage_block.get("reset_at")),
                        window_seconds=604800,
                    )
                )

        limits = root.get("limits")
        if isinstance(limits, list):
            for idx, lim in enumerate(limits):
                if not isinstance(lim, dict):
                    continue
                detail = lim.get("detail") if isinstance(lim.get("detail"), dict) else lim
                win = lim.get("window") if isinstance(lim.get("window"), dict) else {}
                l_val = safe_float(detail.get("limit"))
                u_val = safe_float(detail.get("used"))
                r_val = safe_float(detail.get("remaining"))
                pct = safe_float(detail.get("usedPercent") or detail.get("percentage"))
                if pct is None and l_val and l_val > 0:
                    if u_val is None and r_val is not None:
                        u_val = l_val - r_val
                    pct = ((u_val or 0.0) / l_val) * 100.0
                if pct is not None:
                    dur = win.get("duration")
                    unit = str(win.get("timeUnit") or "")
                    lbl = f"{dur}{unit.lower()} 窗口" if dur else f"限额窗口 {idx + 1}"
                    windows.append(
                        QuotaWindow(
                            id=f"kimi_lim_{idx}",
                            label=lbl,
                            used_percent=pct,
                            reset_at=epoch_to_iso(detail.get("resetTime") or detail.get("reset_at")),
                        )
                    )

        user_info = root.get("user") if isinstance(root.get("user"), dict) else {}
        membership = user_info.get("membership") if isinstance(user_info.get("membership"), dict) else {}
        plan = membership.get("level") or root.get("plan") or "Kimi for Coding"

        return QuotaSnapshot(
            status="unknown",
            plan=str(plan),
            windows=windows,
            raw_redacted=resp,
        )


class SiliconFlowProvider(BaseProvider):
    spec = ProviderSpec(
        id="siliconflow",
        name="SiliconFlow (硅基流动)",
        short_name="SiliconFlow",
        category="api_wallet",
        category_label="API 余额",
        color="#7c3aed",
        badge="账户余额",
        supports_auto_discover=True,
        supports_batch=True,
        doc_hint="调用 /v1/user/info 查询硅基流动总余额、充值余额与赠送余额。",
        auth_modes=[
            {"id": "token", "label": "API Key"},
            {"id": "env", "label": "环境变量"},
        ],
        credential_fields=[
            FieldSpec(
                name="api_key",
                label="SiliconFlow API Key",
                field_type="password",
                placeholder="sk-...",
                required=True,
                auth_modes=["token"],
            ),
            FieldSpec(
                name="env_var",
                label="环境变量名",
                field_type="text",
                default="SILICONFLOW_API_KEY",
                required=True,
                auth_modes=["env"],
            ),
        ],
        config_fields=[
            FieldSpec(
                name="region",
                label="服务区域",
                field_type="select",
                default="cn",
                options=[
                    {"value": "cn", "label": "国内站 (api.siliconflow.cn · CNY)"},
                    {"value": "global", "label": "国际站 (api.siliconflow.com · USD)"},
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
        api_key = resolve_secret_value(credentials, "api_key")
        if not api_key:
            return QuotaSnapshot(status="error", error_message="缺少 SiliconFlow API Key。")

        region = str(config.get("region") or "cn")
        host = "https://api.siliconflow.com" if region == "global" else "https://api.siliconflow.cn"
        currency = "USD" if region == "global" else "CNY"

        _, resp = http_json(
            "GET",
            f"{host}/v1/user/info",
            headers={"Authorization": f"Bearer {api_key}"},
        )
        data = resp.get("data") if isinstance(resp, dict) and isinstance(resp.get("data"), dict) else resp
        if not isinstance(data, dict):
            return QuotaSnapshot(status="error", error_message="SiliconFlow 返回格式异常。")

        total = safe_float(data.get("totalBalance"), 0.0) or 0.0
        charge = safe_float(data.get("chargeBalance"))
        gift = safe_float(data.get("balance"))

        return QuotaSnapshot(
            status="unknown",
            plan=str(data.get("role") or "SiliconFlow"),
            account_identity=str(data.get("email") or data.get("name") or "") or None,
            balances=[
                BalanceItem(
                    currency=currency,
                    total_balance=round(total, 4),
                    topped_up_balance=round(charge, 4) if charge is not None else None,
                    granted_balance=round(gift, 4) if gift is not None else None,
                    label="总可用余额",
                    is_available=total > 0,
                )
            ],
            raw_redacted=resp if isinstance(resp, dict) else {"data": resp},
        )


class OpenAIApiProvider(BaseProvider):
    spec = ProviderSpec(
        id="openai_api",
        name="OpenAI Platform API",
        short_name="OpenAI API",
        category="api_wallet",
        category_label="API 余额",
        color="#10b981",
        badge="Org Costs / 预算",
        supports_auto_discover=True,
        supports_batch=True,
        supports_manual_update=True,
        doc_hint=(
            "使用 OpenAI Admin Key（sk-admin-...）可自动拉取本月 /v1/organization/costs 实际消费金额；"
            "普通项目 Key（sk-proj-...）则验证连通性并配合月度预算追踪。"
        ),
        auth_modes=[
            {"id": "token", "label": "API / Admin Key"},
            {"id": "env", "label": "环境变量"},
        ],
        credential_fields=[
            FieldSpec(
                name="api_key",
                label="OpenAI Key (推荐 Admin Key)",
                field_type="password",
                placeholder="sk-admin-... 或 sk-proj-...",
                required=True,
                auth_modes=["token"],
            ),
            FieldSpec(
                name="env_var",
                label="环境变量名",
                field_type="text",
                default="OPENAI_API_KEY",
                required=True,
                auth_modes=["env"],
            ),
        ],
        config_fields=[
            FieldSpec(
                name="monthly_budget_usd",
                label="月度预算上限 (USD，可选)",
                field_type="number",
                default="100",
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
            return QuotaSnapshot(status="error", error_message="缺少 OpenAI API Key。")

        headers = {"Authorization": f"Bearer {api_key}"}
        budget = safe_float(config.get("monthly_budget_usd"))

        # Check if Admin key or try organization/costs
        now = dt.datetime.now(dt.timezone.utc)
        month_start = int(now.replace(day=1, hour=0, minute=0, second=0, microsecond=0).timestamp())
        mtd_spend: float | None = None
        raw: dict[str, Any] = {}

        if api_key.startswith("sk-admin-"):
            _, resp = http_json(
                "GET",
                f"https://api.openai.com/v1/organization/costs?start_time={month_start}&limit=31",
                headers=headers,
            )
            if isinstance(resp, dict):
                raw = resp
                total = 0.0
                for bucket in resp.get("data", []):
                    for res in bucket.get("results", []):
                        amt = (res.get("amount") or {}).get("value")
                        if amt is not None:
                            total += float(amt)
                mtd_spend = round(total, 4)
        else:
            _, resp = http_json("GET", "https://api.openai.com/v1/models", headers=headers)
            models = resp.get("data", []) if isinstance(resp, dict) else []
            raw = {"models_count": len(models)}

        windows: list[QuotaWindow] = []
        balances: list[BalanceItem] = []
        metrics: dict[str, Any] = {"key_valid": True}

        if mtd_spend is not None:
            metrics["mtd_spend_usd"] = mtd_spend
            if budget and budget > 0:
                rem = max(0.0, round(budget - mtd_spend, 4))
                windows.append(
                    QuotaWindow(
                        id="mtd_budget",
                        label=f"本月预算 (${mtd_spend:.2f} / ${budget:.2f})",
                        used_percent=(mtd_spend / budget) * 100.0,
                        used_amount=mtd_spend,
                        limit_amount=budget,
                        unit="USD",
                    )
                )
                balances.append(
                    BalanceItem(
                        currency="USD",
                        total_balance=rem,
                        used_balance=mtd_spend,
                        limit_balance=budget,
                        label="本月剩余预算",
                        is_available=rem > 0,
                    )
                )
            else:
                balances.append(
                    BalanceItem(
                        currency="USD",
                        total_balance=mtd_spend,
                        label="本月已产生费用",
                        is_available=True,
                    )
                )

        return QuotaSnapshot(
            status="healthy" if not windows and not balances else "unknown",
            plan="OpenAI Admin" if api_key.startswith("sk-admin-") else "OpenAI API Key",
            windows=windows,
            balances=balances,
            metrics=metrics,
            raw_redacted=raw,
        )
