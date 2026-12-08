"""Comprehensive unit and integration tests for Agent Quota Monitor."""

from __future__ import annotations

import base64
import json
import sqlite3
import tempfile
import threading
import unittest
import urllib.request
from pathlib import Path
from unittest.mock import patch

from backend.db import Database
from backend.demo import load_demo_data
from backend.discovery import import_discovered_candidates, scan_local_credentials
from backend.providers import get_provider, list_provider_specs
from backend.providers.base import redact_secrets
from server import create_server


def _make_jwt(payload: dict) -> str:
    hdr = base64.urlsafe_b64encode(b'{"alg":"RS256"}').decode().rstrip("=")
    body = base64.urlsafe_b64encode(json.dumps(payload).encode()).decode().rstrip("=")
    return f"{hdr}.{body}.sig"


class ProviderAdaptersTest(unittest.TestCase):
    def test_registry_has_expected_platforms(self):
        ids = {p["id"] for p in list_provider_specs()}
        for expected in (
            "codex",
            "gemini_cli",
            "gemini_api",
            "deepseek",
            "deepseek_harness",
            "hermes",
            "claude_code",
            "openrouter",
            "moonshot",
            "kimi_coding",
            "siliconflow",
            "openai_api",
            "zai_glm",
            "github_copilot",
            "minimax_coding",
            "opencode",
            "new_api",
            "custom_http",
            "manual",
        ):
            self.assertIn(expected, ids)

    def test_codex_plus_and_additional_windows(self):
        jwt_tok = _make_jwt(
            {
                "email": "coder@example.com",
                "https://api.openai.com/auth": {"chatgpt_account_id": "acct_1234567890"},
            }
        )
        payload = {
            "plan_type": "plus",
            "rate_limit": {
                "allowed": True,
                "limit_reached": False,
                "primary_window": {"used_percent": 27, "limit_window_seconds": 18000, "reset_at": 1800000000},
                "secondary_window": {"used_percent": 4, "limit_window_seconds": 604800, "reset_at": 1800500000},
            },
            "additional_rate_limits": [
                {
                    "limit_name": "GPT-5.3-Codex-Spark",
                    "rate_limit": {
                        "primary_window": {"used_percent": 11, "limit_window_seconds": 18000, "reset_at": 1800000000}
                    },
                }
            ],
            "credits": {"has_credits": True, "unlimited": False, "balance": "12.50"},
            "rate_limit_reset_credits": {"available_count": 2},
        }
        adapter = get_provider("codex")
        with patch("backend.providers.codex.http_json", return_value=(200, payload)):
            snap = adapter.safe_fetch(
                {"auth_mode": "token"},
                {"access_token": jwt_tok},
                {},
            )
        self.assertEqual(snap.status, "healthy")
        self.assertEqual(snap.plan, "PLUS")
        self.assertEqual(snap.account_identity, "coder@example.com")
        self.assertEqual(len(snap.windows), 3)
        self.assertEqual(snap.windows[0].label, "5h 窗口")
        self.assertEqual(snap.windows[1].label, "7d 周额度")
        self.assertTrue(snap.windows[2].is_secondary)
        self.assertEqual(snap.balances[0].total_balance, 12.5)
        self.assertEqual(snap.metrics["reset_credits_available"], 2)

    def test_codex_weekly_only_free_plan_and_limit_reached(self):
        payload = {
            "plan_type": "team",
            "rate_limit": {
                "allowed": False,
                "limit_reached": True,
                "primary_window": {"used_percent": 100, "limit_window_seconds": 604800, "reset_at": 1800500000},
                "secondary_window": None,
            },
        }
        adapter = get_provider("codex")
        with patch("backend.providers.codex.http_json", return_value=(200, payload)):
            snap = adapter.safe_fetch({"auth_mode": "token"}, {"access_token": "tok-abc"}, {})
        self.assertEqual(snap.status, "rate_limited")
        self.assertEqual(snap.windows[0].label, "7d 周额度")

    def test_gemini_cli_load_and_quota(self):
        adapter = get_provider("gemini_cli")
        responses = [
            (200, {"cloudaicompanionProject": "proj-1", "currentTier": {"name": "Standard"}}),
            (
                200,
                {
                    "buckets": [
                        {"modelId": "gemini-2.5-pro", "remainingFraction": 0.72, "resetTime": "2026-12-10T00:00:00Z"},
                        {"modelId": "gemini-2.5-flash", "remainingFraction": 0.95, "resetTime": "2026-12-10T00:00:00Z"},
                    ]
                },
            ),
        ]
        with patch("backend.providers.gemini.http_json", side_effect=responses):
            snap = adapter.safe_fetch({"auth_mode": "token"}, {"access_token": "ya29.test"}, {})
        self.assertEqual(snap.status, "healthy")
        self.assertEqual(snap.plan, "Standard")
        self.assertEqual(len(snap.windows), 2)
        self.assertAlmostEqual(snap.windows[0].used_percent, 28.0)

    def test_deepseek_and_deepseek_harness_modes(self):
        ds = get_provider("deepseek")
        ds_payload = {
            "is_available": True,
            "balance_infos": [
                {"currency": "CNY", "total_balance": "110.00", "granted_balance": "10.00", "topped_up_balance": "100.00"}
            ],
        }
        with patch("backend.providers.deepseek.http_json", return_value=(200, ds_payload)):
            snap = ds.safe_fetch({"auth_mode": "token"}, {"api_key": "sk-ds-123"}, {})
        self.assertEqual(snap.status, "healthy")
        self.assertEqual(snap.balances[0].total_balance, 110.0)
        self.assertEqual(snap.balances[0].currency, "CNY")

        dsh = get_provider("deepseek_harness")
        # Local windows mode
        snap_local = dsh.safe_fetch(
            {"auth_mode": "manual"},
            {},
            {"dsh_mode": "local_windows", "window_5h_limit": 100, "window_5h_used": 80},
        )
        self.assertEqual(snap_local.status, "warning")
        self.assertEqual(snap_local.windows[0].used_percent, 80.0)

        # Gateway mode
        with patch("backend.providers.deepseek.http_json", return_value=(200, {"data": {"available_balance": 45.5}})):
            snap_gw = dsh.safe_fetch(
                {"auth_mode": "token"},
                {"api_key": "sk-gw"},
                {"dsh_mode": "dsh_gateway", "gateway_url": "https://dsh.local/bal", "currency": "CNY"},
            )
        self.assertEqual(snap_gw.status, "healthy")
        self.assertEqual(snap_gw.balances[0].total_balance, 45.5)

    def test_hermes_portal_and_state_db_fallback(self):
        with tempfile.TemporaryDirectory() as tmp:
            db_file = Path(tmp) / "state.db"
            conn = sqlite3.connect(db_file)
            conn.execute("CREATE TABLE sessions (id INTEGER PRIMARY KEY, total_tokens INTEGER)")
            conn.execute("INSERT INTO sessions(total_tokens) VALUES (12000), (8000)")
            conn.commit()
            conn.close()

            hermes = get_provider("hermes")
            responses = [
                (200, {"plan": "Nous Pro", "balance_usd": 19.5, "daily": {"used_percent": 32, "resets_at": "2026-12-10T00:00:00Z"}}),
                (200, {"email": "hermes@example.com"}),
            ]
            with patch("backend.providers.hermes.http_json", side_effect=responses):
                snap = hermes.safe_fetch(
                    {"auth_mode": "token"},
                    {"access_token": "tok-hermes"},
                    {"state_db_path": str(db_file)},
                )
            self.assertEqual(snap.status, "healthy")
            self.assertEqual(snap.plan, "Nous Pro")
            self.assertEqual(snap.metrics["sessions_count"], 2)
            self.assertEqual(snap.metrics["sessions_total_tokens_sum"], 20000.0)
            self.assertEqual(snap.balances[0].total_balance, 19.5)

    def test_claude_openrouter_zai_copilot_custom(self):
        claude = get_provider("claude_code")
        c_payload = {
            "five_hour": {"utilization": 39.0, "resets_at": "2026-12-09T12:00:00Z"},
            "seven_day": {"utilization": 10.0, "resets_at": "2026-12-15T00:00:00Z"},
            "extra_usage": {"is_enabled": True, "monthly_limit": 50.0, "used_credits": 12.0},
        }
        with patch("backend.providers.claude.http_json", return_value=(200, c_payload)):
            csnap = claude.safe_fetch({"auth_mode": "token"}, {"access_token": "sk-ant-oat01-xyz"}, {})
        self.assertEqual(csnap.status, "healthy")
        self.assertEqual(csnap.windows[0].used_percent, 39.0)
        self.assertEqual(csnap.balances[0].total_balance, 38.0)

        or_prov = get_provider("openrouter")
        with patch(
            "backend.providers.api_wallets.http_json",
            side_effect=[
                (200, {"data": {"limit": 50, "limit_remaining": 30, "usage": 20}}),
                (200, {"data": {"total_credits": 100, "total_usage": 25}}),
            ],
        ):
            osnap = or_prov.safe_fetch({"auth_mode": "token"}, {"api_key": "sk-or-1"}, {})
        self.assertEqual(osnap.balances[0].total_balance, 75.0)
        self.assertAlmostEqual(osnap.windows[0].used_percent, 40.0)

        zai = get_provider("zai_glm")
        with patch(
            "backend.providers.coding_plans.http_json",
            return_value=(200, {"data": {"level": "pro", "limits": [{"type": "TOKENS_LIMIT", "unit": 3, "percentage": 16, "nextResetTime": 1800000000000}]}}),
        ):
            zsnap = zai.safe_fetch({"auth_mode": "token"}, {"api_key": "z-1"}, {})
        self.assertEqual(zsnap.windows[0].label, "5h Token 窗口")
        self.assertEqual(zsnap.windows[0].used_percent, 16.0)

        cop = get_provider("github_copilot")
        with patch(
            "backend.providers.coding_plans.http_json",
            return_value=(200, {"copilot_plan": "pro", "quota_snapshots": {"premium_interactions": {"percent_remaining": 62.5, "entitlement": 300, "remaining": 187}}}),
        ):
            psnap = cop.safe_fetch({"auth_mode": "token"}, {"api_key": "ghu_abc"}, {})
        self.assertAlmostEqual(psnap.windows[0].used_percent, 37.5)

        cust = get_provider("custom_http")
        with patch("backend.providers.custom.http_json", return_value=(200, {"wallet": {"remain": 2500}, "quota": {"pct": 45}})):
            cusnap = cust.safe_fetch(
                {"auth_mode": "token"},
                {"api_key": "abc"},
                {"url": "https://example.com/u", "balance_path": "wallet.remain", "used_percent_path": "quota.pct", "divisor": 100, "currency": "USD"},
            )
        self.assertEqual(cusnap.balances[0].total_balance, 25.0)
        self.assertEqual(cusnap.windows[0].used_percent, 45.0)

    def test_secret_redaction(self):
        raw = {
            "access_token": "eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxIn0.sig",
            "nested": {"api_key": "sk-secret-1234567890", "safe": "ok"},
            "msg": "Bearer sk-ant-oat01-abcdef123456 failed",
        }
        cleaned = redact_secrets(raw)
        self.assertEqual(cleaned["access_token"], "[REDACTED]")
        self.assertEqual(cleaned["nested"]["api_key"], "[REDACTED]")
        self.assertEqual(cleaned["nested"]["safe"], "ok")
        self.assertNotIn("sk-ant-oat01", cleaned["msg"])


class DiscoveryAndServerTest(unittest.TestCase):
    def test_discovery_and_import(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            (home / ".codex").mkdir()
            (home / ".codex" / "auth.json").write_text(
                json.dumps({"tokens": {"access_token": _make_jwt({"email": "u1@test.com"}), "account_id": "acc1"}}),
                encoding="utf-8",
            )
            (home / ".codex-work").mkdir()
            (home / ".codex-work" / "auth.json").write_text(
                json.dumps({"tokens": {"access_token": _make_jwt({"email": "u2@test.com"}), "account_id": "acc2"}}),
                encoding="utf-8",
            )
            (home / ".gemini").mkdir()
            (home / ".gemini" / "oauth_creds.json").write_text(
                json.dumps({"access_token": "ya29.geminitest"}),
                encoding="utf-8",
            )
            (home / ".hermes").mkdir()
            (home / ".hermes" / "auth.json").write_text(
                json.dumps({"access_token": "hermes-tok"}),
                encoding="utf-8",
            )
            (home / ".claude").mkdir()
            (home / ".claude" / ".credentials.json").write_text(
                json.dumps({"claudeAiOauth": {"accessToken": "sk-ant-oat01-123456"}}),
                encoding="utf-8",
            )

            db = Database(Path(tmp) / "test.db")
            cands = scan_local_credentials(db, home_dir=home)
            providers_found = [c["provider"] for c in cands]
            self.assertEqual(providers_found.count("codex"), 2)
            self.assertIn("gemini_cli", providers_found)
            self.assertIn("hermes", providers_found)
            self.assertIn("claude_code", providers_found)

            imported = import_discovered_candidates(db, [c["candidate_id"] for c in cands], home_dir=home)
            self.assertGreaterEqual(len(imported), 5)

    def test_http_server_e2e(self):
        with tempfile.TemporaryDirectory() as tmp:
            db_path = Path(tmp) / "e2e.db"
            server, ctx = create_server(host="127.0.0.1", port=0, db_path=db_path, start_poller=False)
            port = server.server_address[1]
            t = threading.Thread(target=server.serve_forever, daemon=True)
            t.start()
            try:
                opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
                base = f"http://127.0.0.1:{port}"
                # 1. Load demo data
                req = urllib.request.Request(f"{base}/api/demo/load", data=b"{}", method="POST")
                with opener.open(req, timeout=5) as r:
                    self.assertEqual(r.status, 200)
                    loaded = json.loads(r.read().decode())
                    self.assertGreaterEqual(loaded["loaded"], 10)

                # 2. Fetch dashboard & ensure no raw secret leaks
                with opener.open(f"{base}/api/dashboard", timeout=5) as r:
                    dash = json.loads(r.read().decode())
                    raw_text = json.dumps(dash)
                    self.assertNotIn("sk-demo-deepseek-prod-1111", raw_text)
                    self.assertTrue(dash["has_demo"])
                    codex_group = next(g for g in dash["groups"] if g["provider"] == "codex")
                    self.assertEqual(codex_group["total"], 3)
                    self.assertEqual(codex_group["recommended_account_id"], "demo_codex_1")

                # 3. Check history endpoint
                with opener.open(f"{base}/api/accounts/demo_codex_1/history?limit=10", timeout=5) as r:
                    hist = json.loads(r.read().decode())
                    self.assertGreaterEqual(len(hist["history"]), 2)

                # 4. Clear demo
                req_clr = urllib.request.Request(f"{base}/api/demo/clear", data=b"{}", method="POST")
                with opener.open(req_clr, timeout=5) as r:
                    clr = json.loads(r.read().decode())
                    self.assertGreaterEqual(clr["deleted"], 10)
            finally:
                server.shutdown()
                server.server_close()


if __name__ == "__main__":
    unittest.main()
