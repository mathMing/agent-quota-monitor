"""Concurrent background polling engine for all configured accounts."""

from __future__ import annotations

import datetime as dt
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from typing import Any

from backend.db import Database
from backend.demo import simulate_demo_snapshot
from backend.models import QuotaSnapshot
from backend.providers import get_provider


def _parse_iso(iso_str: str | None) -> float:
    if not iso_str:
        return 0.0
    try:
        return dt.datetime.fromisoformat(iso_str.replace("Z", "+00:00")).timestamp()
    except Exception:
        return 0.0


class PollingEngine:
    """Manages manual and scheduled concurrent account quota refreshes."""

    def __init__(self, db: Database, max_workers: int = 8):
        self.db = db
        self.max_workers = max_workers
        self._stop_event = threading.Event()
        self._thread: threading.Thread | None = None
        self._refresh_lock = threading.Lock()
        self._in_flight: set[str] = set()

    def start(self) -> None:
        if self._thread and self._thread.is_alive():
            return
        self._stop_event.clear()
        self._thread = threading.Thread(target=self._loop, name="quota-poller", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop_event.set()
        if self._thread and self._thread.is_alive():
            self._thread.join(timeout=3)

    def _loop(self) -> None:
        # Initial quick tick after startup
        time.sleep(1.5)
        while not self._stop_event.is_set():
            try:
                self.poll_due_accounts()
            except Exception:
                pass
            self._stop_event.wait(10)

    def poll_due_accounts(self) -> int:
        settings = self.db.get_settings()
        global_interval = int(settings.get("global_poll_interval_sec", 120))
        accounts = self.db.list_accounts_with_snapshots()
        now = time.time()
        due_ids: list[str] = []
        for acc in accounts:
            if not acc.get("enabled"):
                continue
            interval = max(15, int(acc.get("poll_interval_sec") or global_interval))
            last_ts = _parse_iso((acc.get("snapshot") or {}).get("fetched_at"))
            if now - last_ts >= interval:
                due_ids.append(acc["id"])
        if not due_ids:
            return 0
        self.refresh_accounts(due_ids)
        return len(due_ids)

    def refresh_account(self, account_id: str) -> dict[str, Any] | None:
        acc = self.db.get_account(account_id, include_raw_credentials=True)
        if not acc:
            return None

        if not acc.get("enabled"):
            snap = QuotaSnapshot(status="disabled", error_message="账号已暂停监控")
            self.db.save_snapshot(account_id, snap, record_history=False)
            return snap.to_dict()

        with self._refresh_lock:
            if account_id in self._in_flight:
                return self.db.get_snapshot(account_id)
            self._in_flight.add(account_id)

        try:
            settings = self.db.get_settings()
            if acc.get("is_demo"):
                snap = simulate_demo_snapshot(acc)
                snap.latency_ms = 65
            else:
                adapter = get_provider(acc["provider"])
                if not adapter:
                    snap = QuotaSnapshot(
                        status="error",
                        error_message=f"未知平台适配器: {acc['provider']}",
                    )
                else:
                    snap = adapter.safe_fetch(
                        acc,
                        acc.get("credentials") or {},
                        acc.get("config") or {},
                        settings=settings,
                    )

            # Preserve previous windows/balances on transient 429 rate-limit error if new snapshot has none
            if snap.status == "rate_limited" and not snap.windows and not snap.balances:
                prev = self.db.get_snapshot(account_id)
                if prev and (prev.get("windows") or prev.get("balances")):
                    from backend.models import BalanceItem, QuotaWindow

                    snap.windows = [QuotaWindow(**w) for w in prev.get("windows", [])]
                    snap.balances = [BalanceItem(**b) for b in prev.get("balances", [])]
                    snap.plan = snap.plan or prev.get("plan")
                    snap.account_identity = snap.account_identity or prev.get("account_identity")

            self.db.save_snapshot(account_id, snap, record_history=True)
            return snap.to_dict()
        finally:
            with self._refresh_lock:
                self._in_flight.discard(account_id)

    def refresh_accounts(self, account_ids: list[str] | None = None) -> list[dict[str, Any]]:
        if account_ids is None:
            account_ids = [a["id"] for a in self.db.list_accounts() if a.get("enabled")]
        if not account_ids:
            return []

        results: list[dict[str, Any]] = []
        workers = min(self.max_workers, max(1, len(account_ids)))
        with ThreadPoolExecutor(max_workers=workers) as pool:
            fut_map = {pool.submit(self.refresh_account, aid): aid for aid in account_ids}
            for fut in as_completed(fut_map):
                aid = fut_map[fut]
                try:
                    snap = fut.result()
                    results.append({"account_id": aid, "snapshot": snap})
                except Exception as exc:
                    results.append({"account_id": aid, "error": str(exc)})
        return results
