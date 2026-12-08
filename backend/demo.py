"""Realistic multi-account demo seed and snapshot simulator."""

from __future__ import annotations

import datetime as dt
import random
from typing import Any

from backend.db import Database
from backend.models import BalanceItem, QuotaSnapshot, QuotaWindow


def _future_iso(seconds_from_now: int) -> str:
    return (
        dt.datetime.now(dt.timezone.utc) + dt.timedelta(seconds=seconds_from_now)
    ).replace(microsecond=0).isoformat()


def _past_iso(minutes_ago: int) -> str:
    return (
        dt.datetime.now(dt.timezone.utc) - dt.timedelta(minutes=minutes_ago)
    ).replace(microsecond=0).isoformat()


DEMO_PROFILES: list[dict[str, Any]] = [
    # 3 Codex accounts (demonstrating multi-account switching!)
    {
        "id": "demo_codex_1",
        "provider": "codex",
        "label": "Codex 主力号 · Pro",
        "group_tag": "主力开发",
        "auth_mode": "file",
        "credentials": {"auth_file_path": "~/.codex/auth.json"},
        "config": {"demo_key": "codex_1"},
        "notes": "日常高强度编码主力账号",
    },
    {
        "id": "demo_codex_2",
        "provider": "codex",
        "label": "Codex 备用号 A · Plus",
        "group_tag": "备用号池",
        "auth_mode": "file",
        "credentials": {"auth_file_path": "~/.codex-work/auth.json"},
        "config": {"demo_key": "codex_2"},
        "notes": "主力号触达 5h 限流时自动切换至此号",
    },
    {
        "id": "demo_codex_3",
        "provider": "codex",
        "label": "Codex 团队号 B · Team",
        "group_tag": "团队号池",
        "auth_mode": "json",
        "credentials": {"auth_json": '{"tokens":{"access_token":"demo-redacted"}}'},
        "config": {"demo_key": "codex_3"},
        "notes": "已触发 5h 窗口限流，等待重置",
    },
    # 2 Gemini CLI accounts
    {
        "id": "demo_gemini_1",
        "provider": "gemini_cli",
        "label": "Gemini CLI · 个人主力",
        "group_tag": "主力开发",
        "auth_mode": "file",
        "credentials": {"auth_file_path": "~/.gemini/oauth_creds.json"},
        "config": {"demo_key": "gemini_1"},
    },
    {
        "id": "demo_gemini_2",
        "provider": "gemini_cli",
        "label": "Gemini CLI · 备用号",
        "group_tag": "备用号池",
        "auth_mode": "file",
        "credentials": {"auth_file_path": "~/.gemini-alt/oauth_creds.json"},
        "config": {"demo_key": "gemini_2"},
    },
    # 2 DeepSeek accounts
    {
        "id": "demo_deepseek_1",
        "provider": "deepseek",
        "label": "DeepSeek 官方 · 生产 Key",
        "group_tag": "主力开发",
        "auth_mode": "token",
        "credentials": {"api_key": "sk-demo-deepseek-prod-1111"},
        "config": {"demo_key": "deepseek_1"},
    },
    {
        "id": "demo_deepseek_2",
        "provider": "deepseek",
        "label": "DeepSeek 官方 · 测试 Key",
        "group_tag": "测试环境",
        "auth_mode": "token",
        "credentials": {"api_key": "sk-demo-deepseek-test-2222"},
        "config": {"demo_key": "deepseek_2"},
        "notes": "低余额告警演示",
    },
    # DeepSeek Harness (DSH)
    {
        "id": "demo_dsh_1",
        "provider": "deepseek_harness",
        "label": "DSH 混合路由 · 工作台",
        "group_tag": "主力开发",
        "auth_mode": "token",
        "credentials": {"api_key": "sk-demo-dsh-3333"},
        "config": {
            "demo_key": "dsh_1",
            "dsh_mode": "deepseek_api",
            "window_5h_limit": 120,
            "window_5h_used": 42,
            "window_7d_limit": 1000,
            "window_7d_used": 215,
        },
    },
    # 2 Hermes Agent accounts
    {
        "id": "demo_hermes_1",
        "provider": "hermes",
        "label": "Hermes · Nous Portal Pro",
        "group_tag": "主力开发",
        "auth_mode": "file",
        "credentials": {"auth_file_path": "~/.hermes/auth.json"},
        "config": {"demo_key": "hermes_1"},
    },
    {
        "id": "demo_hermes_2",
        "provider": "hermes",
        "label": "Hermes · 备用节点",
        "group_tag": "备用号池",
        "auth_mode": "file",
        "credentials": {"auth_file_path": "~/.hermes-alt/auth.json"},
        "config": {"demo_key": "hermes_2"},
    },
    # 2 Claude Code accounts
    {
        "id": "demo_claude_1",
        "provider": "claude_code",
        "label": "Claude Code · Max 20x",
        "group_tag": "主力开发",
        "auth_mode": "file",
        "credentials": {"auth_file_path": "~/.claude/.credentials.json"},
        "config": {"demo_key": "claude_1"},
    },
    {
        "id": "demo_claude_2",
        "provider": "claude_code",
        "label": "Claude Code · Pro 备用",
        "group_tag": "备用号池",
        "auth_mode": "file",
        "credentials": {"auth_file_path": "~/.claude-pro/.credentials.json"},
        "config": {"demo_key": "claude_2"},
    },
    # OpenRouter, Z.ai GLM, GitHub Copilot
    {
        "id": "demo_openrouter_1",
        "provider": "openrouter",
        "label": "OpenRouter · 多模型聚合",
        "group_tag": "API 聚合",
        "auth_mode": "token",
        "credentials": {"api_key": "sk-or-v1-demo-4444"},
        "config": {"demo_key": "openrouter_1"},
    },
    {
        "id": "demo_zai_1",
        "provider": "zai_glm",
        "label": "智谱 GLM · Coding Plan",
        "group_tag": "Coding 套餐",
        "auth_mode": "token",
        "credentials": {"api_key": "demo-zai-5555"},
        "config": {"demo_key": "zai_1", "region": "cn"},
    },
    {
        "id": "demo_copilot_1",
        "provider": "github_copilot",
        "label": "GitHub Copilot · Pro",
        "group_tag": "Coding 套餐",
        "auth_mode": "token",
        "credentials": {"api_key": "ghu_demo_6666"},
        "config": {"demo_key": "copilot_1"},
    },
]


def simulate_demo_snapshot(account: dict[str, Any]) -> QuotaSnapshot:
    key = str((account.get("config") or {}).get("demo_key") or account["id"])
    jitter = random.uniform(-1.5, 1.5)

    def clamp_pct(v: float) -> float:
        return round(max(0.0, min(100.0, v + jitter)), 1)

    if key == "codex_1":
        return QuotaSnapshot(
            status="healthy",
            plan="PRO",
            account_identity="dev-main@example.com",
            windows=[
                QuotaWindow(id="five_hour", label="5h 窗口", used_percent=clamp_pct(24), reset_at=_future_iso(11400), window_seconds=18000),
                QuotaWindow(id="weekly", label="7d 周额度", used_percent=clamp_pct(18), reset_at=_future_iso(412000), window_seconds=604800),
                QuotaWindow(id="spark", label="GPT-5.3-Codex-Spark · 5h", used_percent=clamp_pct(9), reset_at=_future_iso(11400), window_seconds=18000, is_secondary=True),
            ],
            metrics={"allowed": True, "limit_reached": False, "reset_credits_available": 3, "demo": True},
            raw_redacted={"plan_type": "pro", "demo": True},
        )

    if key == "codex_2":
        return QuotaSnapshot(
            status="warning",
            plan="PLUS",
            account_identity="work-codex@example.com",
            windows=[
                QuotaWindow(id="five_hour", label="5h 窗口", used_percent=clamp_pct(81), reset_at=_future_iso(4200), window_seconds=18000),
                QuotaWindow(id="weekly", label="7d 周额度", used_percent=clamp_pct(52), reset_at=_future_iso(295000), window_seconds=604800),
            ],
            metrics={"allowed": True, "limit_reached": False, "reset_credits_available": 1, "demo": True},
            raw_redacted={"plan_type": "plus", "demo": True},
        )

    if key == "codex_3":
        return QuotaSnapshot(
            status="rate_limited",
            plan="TEAM",
            account_identity="team-pool@example.com",
            windows=[
                QuotaWindow(id="five_hour", label="5h 窗口", used_percent=100.0, reset_at=_future_iso(2340), window_seconds=18000),
                QuotaWindow(id="weekly", label="7d 周额度", used_percent=88.0, reset_at=_future_iso(172800), window_seconds=604800),
            ],
            metrics={"allowed": False, "limit_reached": True, "reset_credits_available": 0, "demo": True},
            error_hint="当前账号已达 5h 限流上限，建议切换至「Codex 主力号 · Pro」。",
            raw_redacted={"plan_type": "team", "rate_limit": {"allowed": False, "limit_reached": True}, "demo": True},
        )

    if key == "gemini_1":
        return QuotaSnapshot(
            status="healthy",
            plan="Gemini Code Assist Standard",
            account_identity="alex.dev@gmail.com",
            windows=[
                QuotaWindow(id="gemini_pro", label="gemini-2.5-pro", used_percent=clamp_pct(31), reset_at=_future_iso(51000)),
                QuotaWindow(id="gemini_flash", label="gemini-2.5-flash", used_percent=clamp_pct(14), reset_at=_future_iso(51000), is_secondary=True),
            ],
            metrics={"project_id": "gen-lang-client-04821", "buckets_count": 2, "demo": True},
            raw_redacted={"tier": "standard", "demo": True},
        )

    if key == "gemini_2":
        return QuotaSnapshot(
            status="healthy",
            plan="Gemini CLI Free",
            account_identity="backup.ai@gmail.com",
            windows=[
                QuotaWindow(id="gemini_pro", label="gemini-2.5-pro", used_percent=clamp_pct(6), reset_at=_future_iso(68000)),
                QuotaWindow(id="gemini_flash", label="gemini-2.5-flash", used_percent=clamp_pct(3), reset_at=_future_iso(68000), is_secondary=True),
            ],
            metrics={"project_id": "gen-lang-client-09312", "buckets_count": 2, "demo": True},
            raw_redacted={"tier": "free", "demo": True},
        )

    if key == "deepseek_1":
        return QuotaSnapshot(
            status="healthy",
            plan="DeepSeek Pay-as-you-go",
            account_identity="prod-key",
            balances=[
                BalanceItem(currency="CNY", total_balance=148.62, topped_up_balance=140.0, granted_balance=8.62, label="账户总余额", is_available=True)
            ],
            metrics={"is_available": True, "demo": True},
            raw_redacted={"is_available": True, "currency": "CNY", "demo": True},
        )

    if key == "deepseek_2":
        return QuotaSnapshot(
            status="warning",
            plan="DeepSeek Pay-as-you-go",
            account_identity="test-key",
            balances=[
                BalanceItem(currency="CNY", total_balance=6.40, topped_up_balance=6.40, granted_balance=0.0, label="账户总余额", is_available=True)
            ],
            metrics={"is_available": True, "demo": True},
            error_hint="余额低于 ¥10.00 告警阈值，请注意充值。",
            raw_redacted={"is_available": True, "currency": "CNY", "demo": True},
        )

    if key == "dsh_1":
        cfg = account.get("config") or {}
        u5 = float(cfg.get("window_5h_used", 42))
        l5 = float(cfg.get("window_5h_limit", 120))
        u7 = float(cfg.get("window_7d_used", 215))
        l7 = float(cfg.get("window_7d_limit", 1000))
        return QuotaSnapshot(
            status="healthy",
            plan="DSH · 官方余额 + 窗口",
            account_identity="dsh-workspace",
            windows=[
                QuotaWindow(id="dsh_5h", label=f"5h 窗口 ({int(u5)}/{int(l5)})", used_percent=(u5 / l5) * 100.0, used_amount=u5, limit_amount=l5, window_seconds=18000, unit="次"),
                QuotaWindow(id="dsh_7d", label=f"7d 周窗口 ({int(u7)}/{int(l7)})", used_percent=(u7 / l7) * 100.0, used_amount=u7, limit_amount=l7, window_seconds=604800, unit="次", is_secondary=True),
            ],
            balances=[
                BalanceItem(currency="CNY", total_balance=84.35, topped_up_balance=80.0, granted_balance=4.35, label="DSH 绑定余额", is_available=True)
            ],
            metrics={"dsh_mode": "deepseek_api", "is_available": True, "demo": True},
            raw_redacted={"dsh_mode": "deepseek_api", "demo": True},
        )

    if key == "hermes_1":
        return QuotaSnapshot(
            status="healthy",
            plan="Nous Portal Pro",
            account_identity="hermes-main@example.com",
            windows=[
                QuotaWindow(id="hermes_daily", label="每日订阅额度", used_percent=clamp_pct(37), reset_at=_future_iso(36000), window_seconds=86400),
                QuotaWindow(id="hermes_weekly", label="每周订阅额度", used_percent=clamp_pct(29), reset_at=_future_iso(380000), window_seconds=604800),
            ],
            balances=[BalanceItem(currency="USD", total_balance=18.50, label="Portal 额外积分", is_available=True)],
            metrics={"state_db_found": True, "sessions_count": 46, "demo": True},
            raw_redacted={"tier": "pro", "demo": True},
        )

    if key == "hermes_2":
        return QuotaSnapshot(
            status="warning",
            plan="Hermes (Portal 受限 · 本地可用)",
            account_identity="hermes-node-2",
            windows=[
                QuotaWindow(id="hermes_daily", label="每日订阅额度", used_percent=clamp_pct(78), reset_at=_future_iso(19200), window_seconds=86400),
            ],
            metrics={"state_db_found": True, "sessions_count": 19, "demo": True},
            raw_redacted={"tier": "plus", "demo": True},
        )

    if key == "claude_1":
        return QuotaSnapshot(
            status="healthy",
            plan="Max 20x",
            account_identity="claude-max",
            windows=[
                QuotaWindow(id="five_hour", label="5h 会话窗口", used_percent=clamp_pct(41), reset_at=_future_iso(9800), window_seconds=18000),
                QuotaWindow(id="seven_day", label="7d 周总额度", used_percent=clamp_pct(27), reset_at=_future_iso(350000), window_seconds=604800),
                QuotaWindow(id="seven_day_sonnet", label="7d Sonnet 额度", used_percent=clamp_pct(15), reset_at=_future_iso(350000), window_seconds=604800, is_secondary=True),
            ],
            metrics={"demo": True},
            raw_redacted={"plan": "max", "demo": True},
        )

    if key == "claude_2":
        return QuotaSnapshot(
            status="warning",
            plan="Pro",
            account_identity="claude-pro",
            windows=[
                QuotaWindow(id="five_hour", label="5h 会话窗口", used_percent=clamp_pct(86), reset_at=_future_iso(3100), window_seconds=18000),
                QuotaWindow(id="seven_day", label="7d 周总额度", used_percent=clamp_pct(64), reset_at=_future_iso(240000), window_seconds=604800),
            ],
            metrics={"demo": True},
            raw_redacted={"plan": "pro", "demo": True},
        )

    if key == "openrouter_1":
        return QuotaSnapshot(
            status="healthy",
            plan="OpenRouter",
            account_identity="or-prod-key",
            windows=[
                QuotaWindow(id="key_limit", label="Key 消费限额 ($18.40/$50.00)", used_percent=36.8, used_amount=18.4, limit_amount=50.0, unit="USD"),
                QuotaWindow(id="free_daily", label="免费模型日请求 (12/200)", used_percent=6.0, used_amount=12, limit_amount=200, unit="次", is_secondary=True),
            ],
            balances=[
                BalanceItem(currency="USD", total_balance=42.75, used_balance=57.25, limit_balance=100.0, label="账户总余额", is_available=True)
            ],
            metrics={"usage_daily": 2.35, "usage_weekly": 11.8, "demo": True},
            raw_redacted={"demo": True},
        )

    if key == "zai_1":
        return QuotaSnapshot(
            status="healthy",
            plan="GLM Pro",
            windows=[
                QuotaWindow(id="zai_5h", label="5h Token 窗口", used_percent=clamp_pct(22), reset_at=_future_iso(13500), window_seconds=18000),
                QuotaWindow(id="zai_7d", label="7d 周额度", used_percent=clamp_pct(35), reset_at=_future_iso(402000), window_seconds=604800),
                QuotaWindow(id="zai_mcp", label="月度 MCP/工具额度", used_percent=clamp_pct(12), reset_at=_future_iso(1500000), window_seconds=2592000, is_secondary=True),
            ],
            metrics={"demo": True},
            raw_redacted={"demo": True},
        )

    # copilot_1
    return QuotaSnapshot(
        status="healthy",
        plan="Copilot Pro",
        windows=[
            QuotaWindow(id="premium_interactions", label="Premium 高级请求", used_percent=clamp_pct(44), reset_at=_future_iso(1200000), used_amount=132, limit_amount=300, unit="次"),
            QuotaWindow(id="chat", label="Copilot Chat (无限制)", used_percent=0.0, remaining_percent=100.0, is_secondary=True),
        ],
        metrics={"demo": True},
        raw_redacted={"demo": True},
    )


def load_demo_data(db: Database) -> list[dict[str, Any]]:
    """Insert demo accounts and seed initial history points for trend charts."""
    db.delete_demo_accounts()
    created: list[dict[str, Any]] = []
    for prof in DEMO_PROFILES:
        acc = db.create_account(
            {
                "id": prof["id"],
                "provider": prof["provider"],
                "label": prof["label"],
                "group_tag": prof.get("group_tag", ""),
                "auth_mode": prof["auth_mode"],
                "credentials": prof.get("credentials", {}),
                "config": prof.get("config", {}),
                "enabled": True,
                "warning_threshold": 75.0,
                "poll_interval_sec": 120,
                "notes": prof.get("notes", ""),
                "is_demo": True,
            }
        )
        snap = simulate_demo_snapshot(
            {**acc, "config": prof.get("config", {})}
        )
        # Seed 8 historical points so charts look informative immediately
        base_pct = snap.windows[0].used_percent if snap.windows else None
        base_bal = snap.balances[0].total_balance if snap.balances else None
        for step in range(8, 0, -1):
            hist_snap = QuotaSnapshot(
                status=snap.status,
                plan=snap.plan,
                windows=[
                    QuotaWindow(
                        id=w.id,
                        label=w.label,
                        used_percent=max(0.0, min(100.0, (w.used_percent - step * 3.2) if w.used_percent > 15 else w.used_percent)),
                    )
                    for w in snap.windows[:1]
                ] if base_pct is not None else [],
                balances=[
                    BalanceItem(
                        currency=snap.balances[0].currency,
                        total_balance=round(base_bal + step * 1.4, 2),
                    )
                ] if base_bal is not None else [],
                fetched_at=_past_iso(step * 25),
            )
            db.save_snapshot(acc["id"], hist_snap, record_history=True)
        snap.fetched_at = _past_iso(0)
        snap.latency_ms = random.randint(45, 220)
        db.save_snapshot(acc["id"], snap, record_history=True)
        created.append(acc)
    return created
