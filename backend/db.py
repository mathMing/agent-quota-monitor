"""SQLite storage layer for Agent Quota Monitor."""

from __future__ import annotations

import datetime as dt
import json
import os
import sqlite3
import threading
import uuid
from pathlib import Path
from typing import Any

from backend.models import QuotaSnapshot

DEFAULT_SETTINGS: dict[str, Any] = {
    "global_poll_interval_sec": 120,
    "warning_used_percent": 75,
    "critical_used_percent": 90,
    "low_balance_cny": 10.0,
    "low_balance_usd": 2.0,
    "privacy_mode_default": False,
    "auto_refresh_ui_sec": 30,
    "webhook_url": "",
}


def utc_now_iso() -> str:
    return dt.datetime.now(dt.timezone.utc).replace(microsecond=0).isoformat()


def _safe_json_loads(raw: str | None, default: Any) -> Any:
    if not raw:
        return default
    try:
        return json.loads(raw)
    except Exception:
        return default


def mask_secret(value: str) -> str:
    if not value:
        return ""
    s = str(value).strip()
    if len(s) <= 8:
        return "*" * len(s)
    return f"{s[:4]}...{s[-4:]}"


def mask_credentials_for_ui(credentials: dict[str, Any]) -> dict[str, Any]:
    """Return a masked summary of credentials safe to send to the browser."""
    masked: dict[str, Any] = {}
    for k, v in (credentials or {}).items():
        lk = k.lower()
        if any(s in lk for s in ("file", "path", "env_var")):
            masked[k] = v
        elif isinstance(v, str) and v.strip():
            if lk == "auth_json":
                masked[k] = f"[已保存 JSON 配置，{len(v)} 字符]"
            else:
                masked[k] = mask_secret(v)
        else:
            masked[k] = ""
    return masked


class Database:
    """Thread-safe SQLite database wrapper."""

    def __init__(self, db_path: str | Path):
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._init_schema()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.db_path), timeout=15, check_same_thread=False)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL;")
        conn.execute("PRAGMA foreign_keys=ON;")
        return conn

    def _init_schema(self) -> None:
        with self._lock:
            conn = self._connect()
            try:
                conn.executescript(
                    """
                    CREATE TABLE IF NOT EXISTS accounts (
                        id TEXT PRIMARY KEY,
                        provider TEXT NOT NULL,
                        label TEXT NOT NULL,
                        group_tag TEXT NOT NULL DEFAULT '',
                        auth_mode TEXT NOT NULL DEFAULT 'token',
                        credentials_json TEXT NOT NULL DEFAULT '{}',
                        config_json TEXT NOT NULL DEFAULT '{}',
                        enabled INTEGER NOT NULL DEFAULT 1,
                        warning_threshold REAL NOT NULL DEFAULT 80.0,
                        poll_interval_sec INTEGER NOT NULL DEFAULT 120,
                        notes TEXT NOT NULL DEFAULT '',
                        is_demo INTEGER NOT NULL DEFAULT 0,
                        created_at TEXT NOT NULL,
                        updated_at TEXT NOT NULL
                    );

                    CREATE TABLE IF NOT EXISTS snapshots (
                        account_id TEXT PRIMARY KEY REFERENCES accounts(id) ON DELETE CASCADE,
                        status TEXT NOT NULL DEFAULT 'unknown',
                        plan TEXT,
                        account_identity TEXT,
                        windows_json TEXT NOT NULL DEFAULT '[]',
                        balances_json TEXT NOT NULL DEFAULT '[]',
                        metrics_json TEXT NOT NULL DEFAULT '{}',
                        raw_redacted_json TEXT NOT NULL DEFAULT '{}',
                        error_message TEXT,
                        error_hint TEXT,
                        fetched_at TEXT,
                        latency_ms INTEGER
                    );

                    CREATE TABLE IF NOT EXISTS poll_history (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        account_id TEXT NOT NULL REFERENCES accounts(id) ON DELETE CASCADE,
                        status TEXT NOT NULL,
                        primary_used_percent REAL,
                        primary_balance REAL,
                        currency TEXT,
                        summary_json TEXT NOT NULL DEFAULT '{}',
                        fetched_at TEXT NOT NULL
                    );

                    CREATE INDEX IF NOT EXISTS idx_poll_history_account_time
                        ON poll_history(account_id, fetched_at DESC);

                    CREATE TABLE IF NOT EXISTS settings (
                        key TEXT PRIMARY KEY,
                        value_json TEXT NOT NULL
                    );
                    """
                )
                for k, v in DEFAULT_SETTINGS.items():
                    conn.execute(
                        "INSERT OR IGNORE INTO settings(key, value_json) VALUES (?, ?)",
                        (k, json.dumps(v, ensure_ascii=False)),
                    )
                conn.commit()
            finally:
                conn.close()
            if os.name != "nt":
                try:
                    os.chmod(self.db_path, 0o600)
                except OSError:
                    pass

    # --- Settings ---

    def get_settings(self) -> dict[str, Any]:
        with self._lock:
            conn = self._connect()
            try:
                rows = conn.execute("SELECT key, value_json FROM settings").fetchall()
                result = dict(DEFAULT_SETTINGS)
                for row in rows:
                    result[row["key"]] = _safe_json_loads(row["value_json"], result.get(row["key"]))
                return result
            finally:
                conn.close()

    def update_settings(self, patch: dict[str, Any]) -> dict[str, Any]:
        with self._lock:
            conn = self._connect()
            try:
                for k, v in patch.items():
                    if k in DEFAULT_SETTINGS:
                        conn.execute(
                            "INSERT INTO settings(key, value_json) VALUES (?, ?) "
                            "ON CONFLICT(key) DO UPDATE SET value_json=excluded.value_json",
                            (k, json.dumps(v, ensure_ascii=False)),
                        )
                conn.commit()
            finally:
                conn.close()
            return self.get_settings()

    # --- Accounts CRUD ---

    def _row_to_account(self, row: sqlite3.Row, include_raw_credentials: bool = False) -> dict[str, Any]:
        creds = _safe_json_loads(row["credentials_json"], {})
        cfg = _safe_json_loads(row["config_json"], {})
        item: dict[str, Any] = {
            "id": row["id"],
            "provider": row["provider"],
            "label": row["label"],
            "group_tag": row["group_tag"],
            "auth_mode": row["auth_mode"],
            "credentials_masked": mask_credentials_for_ui(creds),
            "config": cfg,
            "enabled": bool(row["enabled"]),
            "warning_threshold": float(row["warning_threshold"]),
            "poll_interval_sec": int(row["poll_interval_sec"]),
            "notes": row["notes"],
            "is_demo": bool(row["is_demo"]),
            "created_at": row["created_at"],
            "updated_at": row["updated_at"],
        }
        if include_raw_credentials:
            item["credentials"] = creds
        return item

    def list_accounts(self, include_raw_credentials: bool = False) -> list[dict[str, Any]]:
        with self._lock:
            conn = self._connect()
            try:
                rows = conn.execute(
                    "SELECT * FROM accounts ORDER BY is_demo ASC, provider ASC, created_at ASC"
                ).fetchall()
                return [self._row_to_account(r, include_raw_credentials=include_raw_credentials) for r in rows]
            finally:
                conn.close()

    def get_account(self, account_id: str, include_raw_credentials: bool = False) -> dict[str, Any] | None:
        with self._lock:
            conn = self._connect()
            try:
                row = conn.execute("SELECT * FROM accounts WHERE id = ?", (account_id,)).fetchone()
                if not row:
                    return None
                return self._row_to_account(row, include_raw_credentials=include_raw_credentials)
            finally:
                conn.close()

    def create_account(self, payload: dict[str, Any]) -> dict[str, Any]:
        now = utc_now_iso()
        account_id = payload.get("id") or f"acc_{uuid.uuid4().hex[:12]}"
        credentials = payload.get("credentials") or {}
        config = payload.get("config") or {}
        with self._lock:
            conn = self._connect()
            try:
                conn.execute(
                    """
                    INSERT INTO accounts (
                        id, provider, label, group_tag, auth_mode,
                        credentials_json, config_json, enabled,
                        warning_threshold, poll_interval_sec, notes, is_demo,
                        created_at, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        account_id,
                        str(payload["provider"]).strip(),
                        str(payload["label"]).strip(),
                        str(payload.get("group_tag", "")).strip(),
                        str(payload.get("auth_mode", "token")).strip(),
                        json.dumps(credentials, ensure_ascii=False),
                        json.dumps(config, ensure_ascii=False),
                        1 if payload.get("enabled", True) else 0,
                        float(payload.get("warning_threshold", 80.0)),
                        max(15, int(payload.get("poll_interval_sec", 120))),
                        str(payload.get("notes", "")).strip(),
                        1 if payload.get("is_demo", False) else 0,
                        now,
                        now,
                    ),
                )
                conn.commit()
            finally:
                conn.close()
        created = self.get_account(account_id)
        assert created is not None
        return created

    def update_account(self, account_id: str, patch: dict[str, Any]) -> dict[str, Any] | None:
        existing = self.get_account(account_id, include_raw_credentials=True)
        if not existing:
            return None

        now = utc_now_iso()
        new_creds = dict(existing.get("credentials") or {})
        if isinstance(patch.get("credentials"), dict):
            for k, v in patch["credentials"].items():
                # Keep existing secret if UI sent empty string or unchanged mask
                if v is None:
                    continue
                if isinstance(v, str) and (v == "" or v.startswith("[已保存 JSON") or "..." in v and v == existing["credentials_masked"].get(k)):
                    continue
                new_creds[k] = v

        new_cfg = dict(existing.get("config") or {})
        if isinstance(patch.get("config"), dict):
            new_cfg.update(patch["config"])

        with self._lock:
            conn = self._connect()
            try:
                conn.execute(
                    """
                    UPDATE accounts SET
                        provider = ?,
                        label = ?,
                        group_tag = ?,
                        auth_mode = ?,
                        credentials_json = ?,
                        config_json = ?,
                        enabled = ?,
                        warning_threshold = ?,
                        poll_interval_sec = ?,
                        notes = ?,
                        updated_at = ?
                    WHERE id = ?
                    """,
                    (
                        str(patch.get("provider", existing["provider"])).strip(),
                        str(patch.get("label", existing["label"])).strip(),
                        str(patch.get("group_tag", existing["group_tag"])).strip(),
                        str(patch.get("auth_mode", existing["auth_mode"])).strip(),
                        json.dumps(new_creds, ensure_ascii=False),
                        json.dumps(new_cfg, ensure_ascii=False),
                        1 if patch.get("enabled", existing["enabled"]) else 0,
                        float(patch.get("warning_threshold", existing["warning_threshold"])),
                        max(15, int(patch.get("poll_interval_sec", existing["poll_interval_sec"]))),
                        str(patch.get("notes", existing["notes"])).strip(),
                        now,
                        account_id,
                    ),
                )
                conn.commit()
            finally:
                conn.close()
        return self.get_account(account_id)

    def delete_account(self, account_id: str) -> bool:
        with self._lock:
            conn = self._connect()
            try:
                cur = conn.execute("DELETE FROM accounts WHERE id = ?", (account_id,))
                conn.commit()
                return cur.rowcount > 0
            finally:
                conn.close()

    def delete_demo_accounts(self) -> int:
        with self._lock:
            conn = self._connect()
            try:
                cur = conn.execute("DELETE FROM accounts WHERE is_demo = 1")
                conn.commit()
                return cur.rowcount
            finally:
                conn.close()

    # --- Snapshots & History ---

    def save_snapshot(self, account_id: str, snapshot: QuotaSnapshot, record_history: bool = True) -> None:
        fetched_at = snapshot.fetched_at or utc_now_iso()
        with self._lock:
            conn = self._connect()
            try:
                conn.execute(
                    """
                    INSERT INTO snapshots (
                        account_id, status, plan, account_identity,
                        windows_json, balances_json, metrics_json, raw_redacted_json,
                        error_message, error_hint, fetched_at, latency_ms
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(account_id) DO UPDATE SET
                        status = excluded.status,
                        plan = excluded.plan,
                        account_identity = excluded.account_identity,
                        windows_json = excluded.windows_json,
                        balances_json = excluded.balances_json,
                        metrics_json = excluded.metrics_json,
                        raw_redacted_json = excluded.raw_redacted_json,
                        error_message = excluded.error_message,
                        error_hint = excluded.error_hint,
                        fetched_at = excluded.fetched_at,
                        latency_ms = excluded.latency_ms
                    """,
                    (
                        account_id,
                        snapshot.status,
                        snapshot.plan,
                        snapshot.account_identity,
                        json.dumps([w.to_dict() for w in snapshot.windows], ensure_ascii=False),
                        json.dumps([b.to_dict() for b in snapshot.balances], ensure_ascii=False),
                        json.dumps(snapshot.metrics, ensure_ascii=False),
                        json.dumps(snapshot.raw_redacted, ensure_ascii=False),
                        snapshot.error_message,
                        snapshot.error_hint,
                        fetched_at,
                        snapshot.latency_ms,
                    ),
                )

                if record_history:
                    primary_used = None
                    if snapshot.windows:
                        primary_used = max(w.used_percent for w in snapshot.windows if not w.is_secondary) if any(
                            not w.is_secondary for w in snapshot.windows
                        ) else snapshot.windows[0].used_percent
                    primary_bal = snapshot.balances[0].total_balance if snapshot.balances else None
                    currency = snapshot.balances[0].currency if snapshot.balances else None
                    summary = {
                        "windows": [
                            {"id": w.id, "label": w.label, "used_percent": w.used_percent}
                            for w in snapshot.windows[:4]
                        ],
                        "balances": [
                            {"currency": b.currency, "total": b.total_balance}
                            for b in snapshot.balances[:2]
                        ],
                    }
                    conn.execute(
                        """
                        INSERT INTO poll_history (
                            account_id, status, primary_used_percent,
                            primary_balance, currency, summary_json, fetched_at
                        ) VALUES (?, ?, ?, ?, ?, ?, ?)
                        """,
                        (
                            account_id,
                            snapshot.status,
                            primary_used,
                            primary_bal,
                            currency,
                            json.dumps(summary, ensure_ascii=False),
                            fetched_at,
                        ),
                    )
                    # Keep at most 500 history entries per account
                    conn.execute(
                        """
                        DELETE FROM poll_history
                        WHERE account_id = ?
                          AND id NOT IN (
                              SELECT id FROM poll_history
                              WHERE account_id = ?
                              ORDER BY id DESC LIMIT 500
                          )
                        """,
                        (account_id, account_id),
                    )
                conn.commit()
            finally:
                conn.close()

    def get_snapshot(self, account_id: str) -> dict[str, Any] | None:
        with self._lock:
            conn = self._connect()
            try:
                row = conn.execute("SELECT * FROM snapshots WHERE account_id = ?", (account_id,)).fetchone()
                if not row:
                    return None
                return self._row_to_snapshot(row)
            finally:
                conn.close()

    def _row_to_snapshot(self, row: sqlite3.Row) -> dict[str, Any]:
        return {
            "account_id": row["account_id"],
            "status": row["status"],
            "plan": row["plan"],
            "account_identity": row["account_identity"],
            "windows": _safe_json_loads(row["windows_json"], []),
            "balances": _safe_json_loads(row["balances_json"], []),
            "metrics": _safe_json_loads(row["metrics_json"], {}),
            "raw_redacted": _safe_json_loads(row["raw_redacted_json"], {}),
            "error_message": row["error_message"],
            "error_hint": row["error_hint"],
            "fetched_at": row["fetched_at"],
            "latency_ms": row["latency_ms"],
        }

    def list_accounts_with_snapshots(self) -> list[dict[str, Any]]:
        with self._lock:
            conn = self._connect()
            try:
                rows = conn.execute(
                    """
                    SELECT a.*,
                           s.status AS snap_status,
                           s.plan AS snap_plan,
                           s.account_identity AS snap_identity,
                           s.windows_json AS snap_windows,
                           s.balances_json AS snap_balances,
                           s.metrics_json AS snap_metrics,
                           s.raw_redacted_json AS snap_raw,
                           s.error_message AS snap_error,
                           s.error_hint AS snap_hint,
                           s.fetched_at AS snap_fetched_at,
                           s.latency_ms AS snap_latency_ms
                    FROM accounts a
                    LEFT JOIN snapshots s ON a.id = s.account_id
                    ORDER BY a.is_demo ASC, a.provider ASC, a.created_at ASC
                    """
                ).fetchall()
                results: list[dict[str, Any]] = []
                for r in rows:
                    acc = self._row_to_account(r, include_raw_credentials=False)
                    if r["snap_status"] is not None:
                        snap = {
                            "status": r["snap_status"],
                            "plan": r["snap_plan"],
                            "account_identity": r["snap_identity"],
                            "windows": _safe_json_loads(r["snap_windows"], []),
                            "balances": _safe_json_loads(r["snap_balances"], []),
                            "metrics": _safe_json_loads(r["snap_metrics"], {}),
                            "raw_redacted": _safe_json_loads(r["snap_raw"], {}),
                            "error_message": r["snap_error"],
                            "error_hint": r["snap_hint"],
                            "fetched_at": r["snap_fetched_at"],
                            "latency_ms": r["snap_latency_ms"],
                        }
                    else:
                        snap = QuotaSnapshot(
                            status="disabled" if not acc["enabled"] else "unknown"
                        ).to_dict()
                    acc["snapshot"] = snap
                    results.append(acc)
                return results
            finally:
                conn.close()

    def get_history(self, account_id: str, limit: int = 60) -> list[dict[str, Any]]:
        with self._lock:
            conn = self._connect()
            try:
                rows = conn.execute(
                    """
                    SELECT id, account_id, status, primary_used_percent,
                           primary_balance, currency, summary_json, fetched_at
                    FROM poll_history
                    WHERE account_id = ?
                    ORDER BY id DESC
                    LIMIT ?
                    """,
                    (account_id, max(1, min(500, int(limit)))),
                ).fetchall()
                items = [
                    {
                        "id": r["id"],
                        "status": r["status"],
                        "primary_used_percent": r["primary_used_percent"],
                        "primary_balance": r["primary_balance"],
                        "currency": r["currency"],
                        "summary": _safe_json_loads(r["summary_json"], {}),
                        "fetched_at": r["fetched_at"],
                    }
                    for r in reversed(rows)
                ]
                return items
            finally:
                conn.close()
