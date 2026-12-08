"""Cross-platform resource, data, and log directory resolution."""

from __future__ import annotations

import os
import platform
import shutil
import sys
from pathlib import Path
from typing import Any

APP_NAME = "AgentQuotaMonitor"
APP_DISPLAY_NAME = "Agent Quota Monitor"
APP_SLUG = "agent-quota-monitor"
APP_VERSION = "1.0.0"
BUNDLE_ID = "com.agentquotamonitor.app"


def is_frozen() -> bool:
    """Return True when running inside a PyInstaller bundle."""
    return bool(getattr(sys, "frozen", False) and hasattr(sys, "_MEIPASS"))


def get_resource_path(rel_path: str) -> Path:
    """Resolve bundled assets/static paths across PyInstaller, wheel, and dev repo."""
    rel = Path(rel_path)
    if is_frozen():
        cand = Path(getattr(sys, "_MEIPASS")) / rel
        if cand.exists():
            return cand
    pkg_bundled = Path(__file__).resolve().parent / "_bundled" / rel
    if pkg_bundled.exists():
        return pkg_bundled
    repo_root = Path(__file__).resolve().parent.parent / rel
    return repo_root


def get_data_dir() -> Path:
    """Return OS-standard user data directory and ensure it exists."""
    override = os.environ.get("AGENT_QUOTA_MONITOR_DATA_DIR", "").strip()
    if override:
        data_dir = Path(os.path.expanduser(override))
    elif sys.platform == "darwin":
        data_dir = Path.home() / "Library" / "Application Support" / APP_NAME
    elif sys.platform == "win32":
        appdata = os.environ.get("APPDATA", "").strip()
        base = Path(appdata) if appdata else (Path.home() / "AppData" / "Roaming")
        data_dir = base / APP_NAME
    else:
        xdg = os.environ.get("XDG_DATA_HOME", "").strip()
        base = Path(os.path.expanduser(xdg)) if xdg else (Path.home() / ".local" / "share")
        data_dir = base / APP_SLUG

    data_dir.mkdir(parents=True, exist_ok=True)
    return data_dir


def get_log_dir() -> Path:
    """Return OS-standard log directory and ensure it exists."""
    if sys.platform == "darwin":
        log_dir = Path.home() / "Library" / "Logs" / APP_NAME
    else:
        log_dir = get_data_dir() / "logs"
    log_dir.mkdir(parents=True, exist_ok=True)
    return log_dir


def get_default_db_path() -> Path:
    """Return the default SQLite path, migrating legacy repo data/monitor.db once if needed."""
    target = get_data_dir() / "monitor.db"
    if not is_frozen() and not target.exists():
        legacy = Path(__file__).resolve().parent.parent / "data" / "monitor.db"
        if legacy.is_file():
            try:
                shutil.copy2(legacy, target)
            except OSError:
                pass
    return target


def get_runtime_info(db_path: str | Path | None = None) -> dict[str, Any]:
    """Return sanitized runtime environment info for UI and CLI."""
    return {
        "app_name": APP_DISPLAY_NAME,
        "version": APP_VERSION,
        "platform": sys.platform,
        "system": platform.system(),
        "arch": platform.machine(),
        "python": platform.python_version(),
        "frozen": is_frozen(),
        "data_dir": str(get_data_dir()),
        "log_dir": str(get_log_dir()),
        "db_path": str(db_path or get_default_db_path()),
        "executable": sys.executable,
    }
