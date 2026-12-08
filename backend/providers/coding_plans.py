"""Subscription Coding Plan adapters: Z.ai GLM, GitHub Copilot, MiniMax, OpenCode."""

from __future__ import annotations

from typing import Any

from backend.models import BalanceItem, FieldSpec, ProviderSpec, QuotaSnapshot, QuotaWindow
from backend.providers.base import (
    BaseProvider,
    epoch_to_iso,
    http_json,
    resolve_credential_json,
    resolve_secret_value,
    safe_float,
)


class ZaiGlmProvider(BaseProvider):
    spec = ProviderSpec(
        id="zai_glm",
        name="智谱 GLM / Z.ai Coding Plan",
        short_name="Z.ai GLM",
        category="coding_plan",
        category_label="Coding 套餐",
        color="#2563eb",
        badge="5h + 7d + MCP",
        supports_auto_discover=True,
        supports_batch=True,
        doc_hint="支持智谱 BigModel 国内版（open.bigmodel.cn）与 Z.ai 国际版（api.z.ai）Coding Plan，查询 5h Token 窗口、7d 周额度与月度工具额度。",
        auth_modes=[
            {"id": "token", "label": "API Key"},
            {"id": "env", "label": "环境变量"},
        ],
        credential_fields=[
            FieldSpec(
                name="api_key",
                label="Z.ai / 智谱 API Key",
                field_type="password",
                required=True,
                auth_modes=["token"],
            ),
            FieldSpec(
                name="env_var",
                label="环境变量名",
                field_type="text",
                default="ZAI_API_KEY",
                required=True,
                auth_modes=["env"],
            ),
        ],
        config_fields=[
            FieldSpec(
                name="region",
                label="接口区域",
                field_type="select",
                default="global",
                options=[
                    {"value": "global", "label": "Z.ai 国际版 (api.z.ai)"},
                    {"value": "cn", "label": "智谱国内版 (open.bigmodel.cn)"},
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
            return QuotaSnapshot(status="error", error_message="缺少 Z.ai / 智谱 API Key。")

        region = str(config.get("region") or "global")
        host = "https://open.bigmodel.cn" if region == "cn" else "https://api.z.ai"

        _, resp = http_json(
            "GET",
            f"{host}/api/monitor/usage/quota/limit",
            headers={"Authorization": f"Bearer {api_key}"},
        )
        if not isinstance(resp, dict):
            return QuotaSnapshot(status="error", error_message="Z.ai 返回非 JSON 数据。")

        data = resp.get("data") if isinstance(resp.get("data"), dict) else resp
        limits = data.get("limits") or []
        windows: list[QuotaWindow] = []

        for idx, lim in enumerate(limits):
            if not isinstance(lim, dict):
                continue
            pct = safe_float(lim.get("percentage"))
            if pct is None:
                continue
            ltype = str(lim.get("type") or "")
            unit = lim.get("unit")
            if ltype == "TIME_LIMIT" or unit == 5:
                label = "月度 MCP/工具额度"
                is_sec = True
                sec = 2592000
            elif unit == 3:
                label = "5h Token 窗口"
                is_sec = False
                sec = 18000
            elif unit == 6:
                label = "7d 周额度"
                is_sec = False
                sec = 604800
            else:
                label = f"{ltype or '配额窗口'} #{idx + 1}"
                is_sec = False
                sec = None

            windows.append(
                QuotaWindow(
                    id=f"zai_{idx}_{unit}",
                    label=label,
                    used_percent=pct,
                    reset_at=epoch_to_iso(lim.get("nextResetTime")),
                    window_seconds=sec,
                    is_secondary=is_sec,
                )
            )

        level = data.get("level") or "Coding Plan"
        return QuotaSnapshot(
            status="unknown",
            plan=f"GLM {str(level).title()}",
            windows=windows,
            raw_redacted=resp,
        )


class GitHubCopilotProvider(BaseProvider):
    spec = ProviderSpec(
        id="github_copilot",
        name="GitHub Copilot",
        short_name="Copilot",
        category="coding_plan",
        category_label="Coding 套餐",
        color="#24292f",
        badge="月度高级请求",
        supports_auto_discover=True,
        supports_batch=True,
        doc_hint="使用 GitHub Token（带 Copilot 权限或本地 gh token）请求 api.github.com/copilot_internal/user 获取月度 Premium 请求、Chat 与补全配额。",
        auth_modes=[
            {"id": "token", "label": "GitHub Token"},
            {"id": "env", "label": "环境变量"},
        ],
        credential_fields=[
            FieldSpec(
                name="api_key",
                label="GitHub OAuth / PAT Token",
                field_type="password",
                placeholder="ghu_... / gho_... / github_pat_...",
                required=True,
                auth_modes=["token"],
            ),
            FieldSpec(
                name="env_var",
                label="环境变量名",
                field_type="text",
                default="GITHUB_TOKEN",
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
        token = resolve_secret_value(credentials, "api_key")
        if not token:
            return QuotaSnapshot(status="error", error_message="缺少 GitHub Token。")

        _, resp = http_json(
            "GET",
            "https://api.github.com/copilot_internal/user",
            headers={
                "Authorization": f"Bearer {token}",
                "Accept": "application/json",
                "X-GitHub-Api-Version": "2022-11-28",
            },
        )
        if not isinstance(resp, dict):
            return QuotaSnapshot(status="error", error_message="GitHub Copilot 返回非 JSON 数据。")

        plan = resp.get("copilot_plan") or resp.get("access_type_sku") or "Copilot"
        reset_date = resp.get("quota_reset_date") or resp.get("quota_reset_date_utc")
        snaps = resp.get("quota_snapshots") or {}
        windows: list[QuotaWindow] = []

        label_map = [
            ("premium_interactions", "Premium 高级请求", False),
            ("chat", "Copilot Chat", True),
            ("completions", "代码补全", True),
        ]
        for key, label, is_sec in label_map:
            item = snaps.get(key)
            if not isinstance(item, dict):
                continue
            if item.get("unlimited"):
                windows.append(
                    QuotaWindow(
                        id=key,
                        label=f"{label} (无限制)",
                        used_percent=0.0,
                        remaining_percent=100.0,
                        reset_at=reset_date,
                        is_secondary=is_sec,
                    )
                )
                continue
            pct_rem = safe_float(item.get("percent_remaining"))
            ent = safe_float(item.get("entitlement"))
            rem = safe_float(item.get("remaining"))
            used_pct = None
            if pct_rem is not None:
                used_pct = max(0.0, min(100.0, 100.0 - pct_rem))
            elif ent and ent > 0 and rem is not None:
                used_pct = max(0.0, min(100.0, ((ent - rem) / ent) * 100.0))
            if used_pct is not None:
                used_amt = (ent - rem) if (ent is not None and rem is not None) else None
                windows.append(
                    QuotaWindow(
                        id=key,
                        label=label,
                        used_percent=used_pct,
                        reset_at=reset_date,
                        used_amount=used_amt,
                        limit_amount=ent,
                        unit="次",
                        is_secondary=is_sec,
                    )
                )

        if windows and all(w.is_secondary for w in windows):
            windows[0].is_secondary = False

        return QuotaSnapshot(
            status="unknown",
            plan=f"Copilot {str(plan).replace('_', ' ').title()}",
            windows=windows,
            raw_redacted=resp,
        )


class MiniMaxCodingProvider(BaseProvider):
    spec = ProviderSpec(
        id="minimax_coding",
        name="MiniMax Coding Plan",
        short_name="MiniMax",
        category="coding_plan",
        category_label="Coding 套餐",
        color="#f43f5e",
        badge="模型剩余次数",
        supports_auto_discover=True,
        supports_batch=True,
        doc_hint="查询 MiniMax Coding Plan 各个模型当前窗口剩余调用次数与重置时间。",
        auth_modes=[
            {"id": "token", "label": "API Key"},
            {"id": "env", "label": "环境变量"},
        ],
        credential_fields=[
            FieldSpec(
                name="api_key",
                label="MiniMax API Key",
                field_type="password",
                required=True,
                auth_modes=["token"],
            ),
            FieldSpec(
                name="env_var",
                label="环境变量名",
                field_type="text",
                default="MINIMAX_API_KEY",
                required=True,
                auth_modes=["env"],
            ),
        ],
        config_fields=[
            FieldSpec(
                name="region",
                label="接口区域",
                field_type="select",
                default="cn",
                options=[
                    {"value": "cn", "label": "国内版 (minimaxi.com)"},
                    {"value": "global", "label": "国际版 (api.minimax.io)"},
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
            return QuotaSnapshot(status="error", error_message="缺少 MiniMax API Key。")

        region = str(config.get("region") or "cn")
        host = "https://api.minimax.io" if region == "global" else "https://www.minimaxi.com"

        _, resp = http_json(
            "GET",
            f"{host}/v1/api/openplatform/coding_plan/remains",
            headers={"Authorization": f"Bearer {api_key}"},
        )
        if not isinstance(resp, dict):
            return QuotaSnapshot(status="error", error_message="MiniMax 返回非 JSON。")

        remains = resp.get("model_remains") or (resp.get("data") or {}).get("model_remains") or []
        windows: list[QuotaWindow] = []
        for idx, item in enumerate(remains):
            if not isinstance(item, dict):
                continue
            model = str(item.get("model_name") or f"Model {idx + 1}")
            total = safe_float(item.get("current_interval_total_count"))
            used = safe_float(item.get("current_interval_usage_count"))
            if total and total > 0 and used is not None:
                # Note: in some responses usage_count represents used or remaining depending on version
                pct = max(0.0, min(100.0, (used / total) * 100.0))
                windows.append(
                    QuotaWindow(
                        id=f"mm_{idx}",
                        label=f"{model} ({int(used)}/{int(total)})",
                        used_percent=pct,
                        reset_at=epoch_to_iso(item.get("end_time") or item.get("remains_time")),
                        used_amount=used,
                        limit_amount=total,
                        unit="次",
                        is_secondary=idx > 0,
                    )
                )

        return QuotaSnapshot(
            status="unknown",
            plan="MiniMax Coding Plan",
            windows=windows,
            raw_redacted=resp,
        )


class OpenCodeProvider(BaseProvider):
    spec = ProviderSpec(
        id="opencode",
        name="OpenCode (Zen / Go)",
        short_name="OpenCode",
        category="coding_plan",
        category_label="Coding 套餐",
        color="#14b8a6",
        badge="5h / 7d / 30d",
        supports_auto_discover=True,
        supports_batch=True,
        doc_hint="支持读取 ~/.local/share/opencode/auth.json 或直接输入 OpenCode API Key，查询 5h / 7d / 30d 滚动额度。",
        auth_modes=[
            {"id": "file", "label": "读取本地 auth.json"},
            {"id": "token", "label": "OpenCode API Key"},
        ],
        credential_fields=[
            FieldSpec(
                name="auth_file_path",
                label="auth.json 路径",
                field_type="file_path",
                default="~/.local/share/opencode/auth.json",
                required=True,
                auth_modes=["file"],
            ),
            FieldSpec(
                name="api_key",
                label="OpenCode / Zen API Key",
                field_type="password",
                required=True,
                auth_modes=["token"],
            ),
        ],
        config_fields=[
            FieldSpec(
                name="usage_url",
                label="Usage Endpoint URL",
                field_type="text",
                default="https://opencode.ai/zen/go/v1/usage",
            ),
        ],
    )

    def fetch(
        self,
        account: dict[str, Any],
        credentials: dict[str, Any],
        config: dict[str, Any],
    ) -> QuotaSnapshot:
        auth_mode = account.get("auth_mode") or "token"
        token = ""
        if auth_mode == "file":
            data, err = resolve_credential_json(
                credentials, default_file_path="~/.local/share/opencode/auth.json"
            )
            if err:
                return QuotaSnapshot(status="error", error_message=err)
            for k in ("opencode", "opencode-go", "zen", "api_key"):
                v = data.get(k)
                if isinstance(v, dict) and (v.get("key") or v.get("access")):
                    token = str(v.get("key") or v.get("access")).strip()
                    break
                if isinstance(v, str) and v.strip():
                    token = v.strip()
                    break
        else:
            token = resolve_secret_value(credentials, "api_key")

        if not token:
            return QuotaSnapshot(status="error", error_message="未找到 OpenCode API Key。")

        url = str(config.get("usage_url") or "https://opencode.ai/zen/go/v1/usage").strip()
        _, resp = http_json("GET", url, headers={"Authorization": f"Bearer {token}"})
        if not isinstance(resp, dict):
            return QuotaSnapshot(status="error", error_message="OpenCode 返回非 JSON。")

        windows: list[QuotaWindow] = []
        balances: list[BalanceItem] = []

        for key, label, sec in (
            ("fiveHour", "5h 窗口", 18000),
            ("five_hour", "5h 窗口", 18000),
            ("weekly", "7d 周额度", 604800),
            ("seven_day", "7d 周额度", 604800),
            ("monthly", "30d 月额度", 2592000),
        ):
            w = resp.get(key)
            if isinstance(w, dict):
                pct = safe_float(w.get("usedPercent") or w.get("used_percent") or w.get("percentage"))
                if pct is None and w.get("limit") and w.get("used") is not None:
                    pct = (float(w["used"]) / float(w["limit"])) * 100.0
                if pct is not None:
                    windows.append(
                        QuotaWindow(
                            id=key,
                            label=label,
                            used_percent=pct,
                            reset_at=epoch_to_iso(w.get("resetsAt") or w.get("reset_at")),
                            window_seconds=sec,
                        )
                    )

        bal = safe_float(resp.get("balance"))
        if bal is not None:
            balances.append(
                BalanceItem(currency="USD", total_balance=round(bal, 4), label="可用余额", is_available=bal > 0)
            )

        return QuotaSnapshot(
            status="unknown",
            plan=str(resp.get("plan") or "OpenCode Go"),
            windows=windows,
            balances=balances,
            raw_redacted=resp,
        )
