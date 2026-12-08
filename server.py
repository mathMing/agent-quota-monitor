#!/usr/bin/env python3
"""Multi-Agent & Multi-Account Quota Monitor HTTP Server."""

from __future__ import annotations

import argparse
import json
import mimetypes
import signal
import socket
import sys
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, unquote, urlparse

from backend.autostart import disable_autostart, enable_autostart, get_autostart_status
from backend.db import Database, utc_now_iso
from backend.demo import load_demo_data
from backend.discovery import import_discovered_candidates, scan_local_credentials
from backend.paths import get_default_db_path, get_resource_path, get_runtime_info
from backend.poller import PollingEngine
from backend.providers import get_provider, list_provider_specs

STATIC_DIR = get_resource_path("static")
DEFAULT_DB_PATH = get_default_db_path()


def find_free_port(preferred: int = 8787, host: str = "127.0.0.1") -> int:
    """Return `preferred` if bindable, otherwise pick an ephemeral free port."""
    for port in (preferred, 0):
        try:
            with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
                s.bind((host, port))
                return int(s.getsockname()[1])
        except OSError:
            continue
    return preferred


def _account_headroom_score(acc: dict[str, Any]) -> tuple[int, float, float]:
    """
    Rank accounts within the same provider to identify the best available ("推荐切换") account.
    Higher tuple = better account.
    """
    if not acc.get("enabled"):
        return (-10, 0.0, 0.0)
    snap = acc.get("snapshot") or {}
    status = snap.get("status", "unknown")
    rank = {
        "healthy": 4,
        "warning": 3,
        "unknown": 2,
        "error": 1,
        "rate_limited": 0,
        "exhausted": 0,
        "disabled": -10,
    }.get(status, 1)

    windows = snap.get("windows") or []
    primary_wins = [w for w in windows if not w.get("is_secondary")] or windows
    min_rem_pct = 0.0
    if primary_wins:
        min_rem_pct = min(float(w.get("remaining_percent", 100.0 - float(w.get("used_percent", 0)))) for w in primary_wins)

    balances = snap.get("balances") or []
    total_bal = float(balances[0].get("total_balance", 0.0)) if balances else 0.0
    return (rank, min_rem_pct, total_bal)


def build_dashboard_payload(db: Database) -> dict[str, Any]:
    accounts = db.list_accounts_with_snapshots()
    settings = db.get_settings()
    specs = {s["id"]: s for s in list_provider_specs()}

    # Compute KPI summary
    status_counts = {
        "total": len(accounts),
        "healthy": 0,
        "warning": 0,
        "rate_limited": 0,
        "exhausted": 0,
        "error": 0,
        "disabled": 0,
        "unknown": 0,
    }
    balance_totals: dict[str, float] = {}
    all_window_remaining: list[float] = []
    next_reset_at: str | None = None
    active_providers: set[str] = set()

    by_provider: dict[str, list[dict[str, Any]]] = {}
    for acc in accounts:
        prov = acc["provider"]
        active_providers.add(prov)
        by_provider.setdefault(prov, []).append(acc)
        snap = acc.get("snapshot") or {}
        st = snap.get("status") or ("disabled" if not acc.get("enabled") else "unknown")
        status_counts[st] = status_counts.get(st, 0) + 1

        for b in snap.get("balances") or []:
            cur = str(b.get("currency") or "USD").upper()
            balance_totals[cur] = round(balance_totals.get(cur, 0.0) + float(b.get("total_balance") or 0.0), 2)

        for w in snap.get("windows") or []:
            if not w.get("is_secondary"):
                rem = w.get("remaining_percent")
                if rem is None and w.get("used_percent") is not None:
                    rem = max(0.0, 100.0 - float(w["used_percent"]))
                if rem is not None:
                    all_window_remaining.append(float(rem))
            ra = w.get("reset_at")
            if ra and (next_reset_at is None or ra < next_reset_at):
                next_reset_at = ra

    # Per-provider group summary + recommended account
    groups: list[dict[str, Any]] = []
    for prov_id, items in by_provider.items():
        spec = specs.get(prov_id, {})
        best = max(items, key=_account_headroom_score)
        best_score = _account_headroom_score(best)
        rec_id = best["id"] if best_score[0] >= 2 else None
        groups.append(
            {
                "provider": prov_id,
                "name": spec.get("name", prov_id),
                "short_name": spec.get("short_name", prov_id),
                "category": spec.get("category", "custom"),
                "color": spec.get("color", "#64748b"),
                "total": len(items),
                "healthy": sum(1 for a in items if (a.get("snapshot") or {}).get("status") == "healthy"),
                "warning": sum(1 for a in items if (a.get("snapshot") or {}).get("status") == "warning"),
                "limited": sum(
                    1
                    for a in items
                    if (a.get("snapshot") or {}).get("status") in ("rate_limited", "exhausted", "error")
                ),
                "recommended_account_id": rec_id,
                "recommended_label": best["label"] if rec_id else None,
            }
        )

    avg_remaining = (
        round(sum(all_window_remaining) / len(all_window_remaining), 1)
        if all_window_remaining
        else None
    )

    return {
        "generated_at": utc_now_iso(),
        "has_demo": any(a.get("is_demo") for a in accounts),
        "kpis": {
            "status_counts": status_counts,
            "balance_totals": balance_totals,
            "avg_remaining_percent": avg_remaining,
            "next_reset_at": next_reset_at,
            "active_providers_count": len(active_providers),
            "supported_providers_count": len(specs),
        },
        "groups": groups,
        "accounts": accounts,
        "settings": settings,
    }


class AppContext:
    def __init__(self, db: Database, poller: PollingEngine):
        self.db = db
        self.poller = poller


def make_handler(ctx: AppContext):
    class QuotaRequestHandler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, format: str, *args: Any) -> None:
            # Quiet clean stdout logging
            pass

        def _send_json(self, status: int, data: Any) -> None:
            body = json.dumps(data, ensure_ascii=False).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def _send_error(self, status: int, message: str) -> None:
            self._send_json(status, {"error": message})

        def _read_json_body(self) -> dict[str, Any]:
            length = int(self.headers.get("Content-Length") or 0)
            if length <= 0:
                return {}
            if length > 4 * 1024 * 1024:
                raise ValueError("请求体过大 (>4MB)")
            raw = self.rfile.read(length).decode("utf-8", errors="replace")
            if not raw.strip():
                return {}
            parsed = json.loads(raw)
            if not isinstance(parsed, dict):
                raise ValueError("JSON 请求体必须为对象")
            return parsed

        def _serve_static(self, rel_path: str) -> None:
            clean = unquote(rel_path).lstrip("/") or "index.html"
            if ".." in clean.split("/"):
                self._send_error(HTTPStatus.FORBIDDEN, "Forbidden")
                return
            target = (STATIC_DIR / clean).resolve()
            if not str(target).startswith(str(STATIC_DIR.resolve())) or not target.is_file():
                # Fallback to SPA index
                target = STATIC_DIR / "index.html"
            if not target.is_file():
                self._send_error(HTTPStatus.NOT_FOUND, "Static asset not found")
                return
            mime, _ = mimetypes.guess_type(str(target))
            data = target.read_bytes()
            self.send_response(HTTPStatus.OK)
            self.send_header("Content-Type", f"{mime or 'application/octet-stream'}; charset=utf-8")
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-cache")
            self.end_headers()
            self.wfile.write(data)

        def do_GET(self) -> None:
            parsed = urlparse(self.path)
            path = parsed.path
            qs = parse_qs(parsed.query)

            if not path.startswith("/api/"):
                self._serve_static(path)
                return

            if path == "/api/health":
                self._send_json(HTTPStatus.OK, {"ok": True, "time": utc_now_iso()})
                return

            if path == "/api/providers":
                self._send_json(HTTPStatus.OK, {"providers": list_provider_specs()})
                return

            if path == "/api/dashboard":
                self._send_json(HTTPStatus.OK, build_dashboard_payload(ctx.db))
                return

            if path == "/api/accounts":
                self._send_json(HTTPStatus.OK, {"accounts": ctx.db.list_accounts_with_snapshots()})
                return

            if path == "/api/settings":
                self._send_json(HTTPStatus.OK, {"settings": ctx.db.get_settings()})
                return

            if path == "/api/system/info":
                info = get_runtime_info(ctx.db.db_path)
                info["autostart"] = get_autostart_status()
                self._send_json(HTTPStatus.OK, info)
                return

            if path == "/api/discover":
                extra = [x for x in (qs.get("extra_paths") or [""])[0].split(",") if x.strip()]
                cands = scan_local_credentials(ctx.db, extra_paths=extra)
                self._send_json(HTTPStatus.OK, {"candidates": cands})
                return

            if path == "/api/export":
                accounts = ctx.db.list_accounts(include_raw_credentials=False)
                self._send_json(
                    HTTPStatus.OK,
                    {
                        "exported_at": utc_now_iso(),
                        "note": "出于安全考虑，导出的配置已隐藏 API Key 与 Token 原文，仅保留非敏感配置与文件路径。",
                        "accounts": accounts,
                        "settings": ctx.db.get_settings(),
                    },
                )
                return

            parts = [p for p in path.split("/") if p]
            # /api/accounts/<id> or /api/accounts/<id>/history
            if len(parts) >= 3 and parts[0] == "api" and parts[1] == "accounts":
                acc_id = parts[2]
                if len(parts) == 3:
                    acc = ctx.db.get_account(acc_id, include_raw_credentials=False)
                    if not acc:
                        self._send_error(HTTPStatus.NOT_FOUND, "账号不存在")
                        return
                    acc["snapshot"] = ctx.db.get_snapshot(acc_id)
                    self._send_json(HTTPStatus.OK, {"account": acc})
                    return
                if len(parts) == 4 and parts[3] == "history":
                    limit = int((qs.get("limit") or ["60"])[0])
                    self._send_json(HTTPStatus.OK, {"history": ctx.db.get_history(acc_id, limit=limit)})
                    return

            self._send_error(HTTPStatus.NOT_FOUND, "Not Found")

        def do_POST(self) -> None:
            parsed = urlparse(self.path)
            path = parsed.path
            try:
                body = self._read_json_body()
            except Exception as exc:
                self._send_error(HTTPStatus.BAD_REQUEST, f"无效请求体: {exc}")
                return

            if path == "/api/accounts":
                provider = str(body.get("provider") or "").strip()
                label = str(body.get("label") or "").strip()
                if not provider or not get_provider(provider):
                    self._send_error(HTTPStatus.BAD_REQUEST, f"不支持的平台类型: {provider}")
                    return
                if not label:
                    self._send_error(HTTPStatus.BAD_REQUEST, "请填写账号名称")
                    return
                acc = ctx.db.create_account(body)
                snap = None
                if body.get("test_now", True):
                    snap = ctx.poller.refresh_account(acc["id"])
                acc["snapshot"] = snap or ctx.db.get_snapshot(acc["id"])
                self._send_json(HTTPStatus.CREATED, {"account": acc})
                return

            if path == "/api/accounts/batch":
                provider = str(body.get("provider") or "").strip()
                if not provider or not get_provider(provider):
                    self._send_error(HTTPStatus.BAD_REQUEST, f"不支持的平台类型: {provider}")
                    return
                items = body.get("items") or []
                if not isinstance(items, list) or not items:
                    self._send_error(HTTPStatus.BAD_REQUEST, "items 必须为非空数组")
                    return
                created = []
                for idx, item in enumerate(items):
                    if not isinstance(item, dict):
                        continue
                    payload = {
                        "provider": provider,
                        "label": str(item.get("label") or f"{provider} #{idx + 1}").strip(),
                        "group_tag": str(item.get("group_tag") or body.get("group_tag") or "批量导入").strip(),
                        "auth_mode": str(item.get("auth_mode") or body.get("auth_mode") or "token").strip(),
                        "credentials": item.get("credentials") or {},
                        "config": {**(body.get("config") or {}), **(item.get("config") or {})},
                        "enabled": True,
                    }
                    created.append(ctx.db.create_account(payload))
                if body.get("test_now", True) and created:
                    ctx.poller.refresh_accounts([a["id"] for a in created])
                self._send_json(HTTPStatus.CREATED, {"created_count": len(created), "accounts": created})
                return

            if path == "/api/refresh-all":
                results = ctx.poller.refresh_accounts()
                self._send_json(HTTPStatus.OK, {"refreshed": len(results), "results": results})
                return

            if path == "/api/discover/import":
                cids = body.get("candidate_ids") or []
                extra = body.get("extra_paths") or []
                if isinstance(extra, str):
                    extra = [x for x in extra.split(",") if x.strip()]
                created = import_discovered_candidates(ctx.db, cids, extra_paths=extra)
                if body.get("test_now", True) and created:
                    ctx.poller.refresh_accounts([a["id"] for a in created])
                self._send_json(HTTPStatus.OK, {"imported_count": len(created), "accounts": created})
                return

            if path == "/api/demo/load":
                created = load_demo_data(ctx.db)
                self._send_json(HTTPStatus.OK, {"loaded": len(created)})
                return

            if path == "/api/demo/clear":
                deleted = ctx.db.delete_demo_accounts()
                self._send_json(HTTPStatus.OK, {"deleted": deleted})
                return

            if path == "/api/system/autostart":
                enabled = bool(body.get("enabled", True))
                tray_mode = bool(body.get("tray_mode", True))
                status = enable_autostart(tray_mode=tray_mode) if enabled else disable_autostart()
                self._send_json(HTTPStatus.OK, {"autostart": status})
                return

            parts = [p for p in path.split("/") if p]
            if len(parts) == 4 and parts[0] == "api" and parts[1] == "accounts":
                acc_id = parts[2]
                action = parts[3]
                if action == "refresh":
                    snap = ctx.poller.refresh_account(acc_id)
                    if snap is None:
                        self._send_error(HTTPStatus.NOT_FOUND, "账号不存在")
                        return
                    self._send_json(HTTPStatus.OK, {"snapshot": snap})
                    return

                if action == "manual-update":
                    acc = ctx.db.get_account(acc_id, include_raw_credentials=True)
                    if not acc:
                        self._send_error(HTTPStatus.NOT_FOUND, "账号不存在")
                        return
                    cfg = dict(acc.get("config") or {})
                    if acc["provider"] == "deepseek_harness":
                        delta = float(body.get("delta", 0))
                        if body.get("reset"):
                            cfg["window_5h_used"] = 0
                        else:
                            cfg["window_5h_used"] = max(0.0, float(cfg.get("window_5h_used", 0)) + delta)
                            cfg["window_7d_used"] = max(0.0, float(cfg.get("window_7d_used", 0)) + delta)
                    else:
                        if body.get("reset"):
                            cfg["used_amount"] = 0
                        elif "delta" in body:
                            cfg["used_amount"] = max(0.0, float(cfg.get("used_amount", 0)) + float(body["delta"]))
                        if "used_amount" in body:
                            cfg["used_amount"] = max(0.0, float(body["used_amount"]))
                        if "balance_amount" in body:
                            cfg["balance_amount"] = float(body["balance_amount"])
                        if "manual_used_usd" in body:
                            cfg["manual_used_usd"] = max(0.0, float(body["manual_used_usd"]))
                    ctx.db.update_account(acc_id, {"config": cfg})
                    snap = ctx.poller.refresh_account(acc_id)
                    self._send_json(HTTPStatus.OK, {"snapshot": snap, "config": cfg})
                    return

            self._send_error(HTTPStatus.NOT_FOUND, "Not Found")

        def do_PUT(self) -> None:
            parsed = urlparse(self.path)
            path = parsed.path
            try:
                body = self._read_json_body()
            except Exception as exc:
                self._send_error(HTTPStatus.BAD_REQUEST, f"无效请求体: {exc}")
                return

            if path == "/api/settings":
                updated = ctx.db.update_settings(body)
                self._send_json(HTTPStatus.OK, {"settings": updated})
                return

            parts = [p for p in path.split("/") if p]
            if len(parts) == 3 and parts[0] == "api" and parts[1] == "accounts":
                acc_id = parts[2]
                updated = ctx.db.update_account(acc_id, body)
                if not updated:
                    self._send_error(HTTPStatus.NOT_FOUND, "账号不存在")
                    return
                if body.get("test_now"):
                    updated["snapshot"] = ctx.poller.refresh_account(acc_id)
                else:
                    updated["snapshot"] = ctx.db.get_snapshot(acc_id)
                self._send_json(HTTPStatus.OK, {"account": updated})
                return

            self._send_error(HTTPStatus.NOT_FOUND, "Not Found")

        def do_DELETE(self) -> None:
            parsed = urlparse(self.path)
            parts = [p for p in parsed.path.split("/") if p]
            if len(parts) == 3 and parts[0] == "api" and parts[1] == "accounts":
                ok = ctx.db.delete_account(parts[2])
                if not ok:
                    self._send_error(HTTPStatus.NOT_FOUND, "账号不存在")
                    return
                self._send_json(HTTPStatus.OK, {"deleted": True})
                return
            self._send_error(HTTPStatus.NOT_FOUND, "Not Found")

    return QuotaRequestHandler


def create_server(
    host: str = "127.0.0.1",
    port: int = 8787,
    db_path: str | Path = DEFAULT_DB_PATH,
    start_poller: bool = True,
) -> tuple[ThreadingHTTPServer, AppContext]:
    db = Database(db_path)
    poller = PollingEngine(db)
    if start_poller:
        poller.start()
    ctx = AppContext(db=db, poller=poller)
    server = ThreadingHTTPServer((host, port), make_handler(ctx))
    return server, ctx


def main() -> None:
    parser = argparse.ArgumentParser(description="Multi-Agent Quota Monitor Dashboard Server")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8787)
    parser.add_argument("--db", default=str(DEFAULT_DB_PATH))
    parser.add_argument("--demo", action="store_true", help="Load demo dataset on startup if DB is empty")
    args = parser.parse_args()

    server, ctx = create_server(host=args.host, port=args.port, db_path=args.db, start_poller=True)
    if args.demo and not ctx.db.list_accounts():
        load_demo_data(ctx.db)

    def _shutdown(signum: int, frame: Any) -> None:
        ctx.poller.stop()
        server.shutdown()
        sys.exit(0)

    signal.signal(signal.SIGINT, _shutdown)
    signal.signal(signal.SIGTERM, _shutdown)

    print(f"Agent Quota Monitor running at http://{args.host}:{args.port}")
    try:
        server.serve_forever()
    finally:
        ctx.poller.stop()
        server.server_close()


if __name__ == "__main__":
    main()
