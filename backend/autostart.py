"""Cross-platform OS autostart (LaunchAgent / XDG + systemd / Windows Run)."""

from __future__ import annotations

import os
import plistlib
import shlex
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

from backend.paths import APP_NAME, APP_SLUG, BUNDLE_ID, get_log_dir, is_frozen


def _resolve_launch_command(tray_mode: bool = True) -> list[str]:
    """Build the command array to invoke Agent Quota Monitor on login."""
    mode_flag = "--tray" if tray_mode else "--browser"

    if is_frozen():
        exe = Path(sys.executable).resolve()
        return [str(exe), mode_flag]

    # Prefer installed console/gui binary next to current python if available
    exe_dir = Path(sys.executable).resolve().parent
    for name in ("agent-quota-monitor-desktop", "agent-quota-monitor", "agent-quota-monitor.exe"):
        cand = exe_dir / name
        if cand.is_file():
            return [str(cand), mode_flag]

    which_cli = shutil.which("agent-quota-monitor")
    if which_cli:
        return [which_cli, mode_flag]

    # Fallback to running desktop_app.py from repo
    repo_entry = Path(__file__).resolve().parent.parent / "desktop_app.py"
    if repo_entry.is_file():
        return [sys.executable, str(repo_entry), mode_flag]

    return [sys.executable, "-m", "cli", mode_flag]


def _macos_plist_path(home: Path | None = None) -> Path:
    base = home or Path.home()
    return base / "Library" / "LaunchAgents" / f"{BUNDLE_ID}.plist"


def _linux_desktop_path(home: Path | None = None) -> Path:
    base = home or Path.home()
    return base / ".config" / "autostart" / f"{APP_SLUG}.desktop"


def _linux_systemd_path(home: Path | None = None) -> Path:
    base = home or Path.home()
    return base / ".config" / "systemd" / "user" / f"{APP_SLUG}.service"


def _windows_startup_vbs_path(home: Path | None = None) -> Path:
    appdata = os.environ.get("APPDATA", "").strip()
    base = Path(appdata) if (appdata and home is None) else ((home or Path.home()) / "AppData" / "Roaming")
    return base / "Microsoft" / "Windows" / "Start Menu" / "Programs" / "Startup" / f"{APP_NAME}.vbs"


def get_autostart_status(platform_override: str | None = None, home_override: Path | None = None) -> dict[str, Any]:
    plat = platform_override or sys.platform
    if plat == "darwin":
        plist_p = _macos_plist_path(home_override)
        return {
            "supported": True,
            "platform": "macOS LaunchAgent",
            "enabled": plist_p.is_file(),
            "target": str(plist_p),
        }
    if plat.startswith("linux"):
        desk_p = _linux_desktop_path(home_override)
        unit_p = _linux_systemd_path(home_override)
        return {
            "supported": True,
            "platform": "Linux XDG Autostart / systemd",
            "enabled": desk_p.is_file() or unit_p.is_file(),
            "target": str(desk_p),
        }
    if plat == "win32":
        enabled = False
        target = r"HKCU\Software\Microsoft\Windows\CurrentVersion\Run"
        if platform_override is None and home_override is None:
            try:
                import winreg  # type: ignore

                with winreg.OpenKey(
                    winreg.HKEY_CURRENT_USER,
                    r"Software\Microsoft\Windows\CurrentVersion\Run",
                    0,
                    winreg.KEY_READ,
                ) as key:
                    winreg.QueryValueEx(key, APP_NAME)
                    enabled = True
            except Exception:
                enabled = _windows_startup_vbs_path(home_override).is_file()
        else:
            enabled = _windows_startup_vbs_path(home_override).is_file()
        return {
            "supported": True,
            "platform": "Windows Startup",
            "enabled": enabled,
            "target": target,
        }
    return {"supported": False, "platform": plat, "enabled": False, "target": ""}


def enable_autostart(
    tray_mode: bool = True,
    platform_override: str | None = None,
    home_override: Path | None = None,
    run_system_ctl: bool = True,
) -> dict[str, Any]:
    plat = platform_override or sys.platform
    cmd = _resolve_launch_command(tray_mode=tray_mode)

    if plat == "darwin":
        plist_p = _macos_plist_path(home_override)
        plist_p.parent.mkdir(parents=True, exist_ok=True)
        log_dir = get_log_dir()
        plist_obj = {
            "Label": BUNDLE_ID,
            "ProgramArguments": cmd,
            "RunAtLoad": True,
            "KeepAlive": False,
            "ProcessType": "Interactive",
            "StandardOutPath": str(log_dir / "autostart-stdout.log"),
            "StandardErrorPath": str(log_dir / "autostart-stderr.log"),
        }
        with open(plist_p, "wb") as f:
            plistlib.dump(plist_obj, f)

        if run_system_ctl and platform_override is None and home_override is None:
            uid = os.getuid()
            subprocess.run(["launchctl", "bootout", f"gui/{uid}/{BUNDLE_ID}"], capture_output=True)
            subprocess.run(["launchctl", "bootstrap", f"gui/{uid}", str(plist_p)], capture_output=True)
        return get_autostart_status(platform_override, home_override)

    if plat.startswith("linux"):
        cmd_str = " ".join(shlex.quote(c) for c in cmd)
        desk_p = _linux_desktop_path(home_override)
        desk_p.parent.mkdir(parents=True, exist_ok=True)
        desk_p.write_text(
            "\n".join(
                [
                    "[Desktop Entry]",
                    "Type=Application",
                    "Name=Agent Quota Monitor",
                    "Comment=Multi-Agent & Multi-Account Quota Monitor",
                    f"Exec={cmd_str}",
                    f"Icon={APP_SLUG}",
                    "Terminal=false",
                    "Categories=Development;Utility;",
                    "X-GNOME-Autostart-enabled=true",
                    "",
                ]
            ),
            encoding="utf-8",
        )
        # Also write user systemd unit for headless/server Linux users
        unit_p = _linux_systemd_path(home_override)
        unit_p.parent.mkdir(parents=True, exist_ok=True)
        headless_cmd = " ".join(shlex.quote(c) for c in ([cmd[0], "--headless"]))
        unit_p.write_text(
            "\n".join(
                [
                    "[Unit]",
                    "Description=Agent Quota Monitor Service",
                    "After=network-online.target",
                    "",
                    "[Service]",
                    f"ExecStart={headless_cmd}",
                    "Restart=on-failure",
                    "RestartSec=5",
                    "",
                    "[Install]",
                    "WantedBy=default.target",
                    "",
                ]
            ),
            encoding="utf-8",
        )
        if run_system_ctl and platform_override is None and home_override is None:
            subprocess.run(["systemctl", "--user", "daemon-reload"], capture_output=True)
        return get_autostart_status(platform_override, home_override)

    if plat == "win32":
        cmd_line = subprocess.list2cmdline(cmd)
        if platform_override is None and home_override is None:
            try:
                import winreg  # type: ignore

                with winreg.CreateKey(
                    winreg.HKEY_CURRENT_USER,
                    r"Software\Microsoft\Windows\CurrentVersion\Run",
                ) as key:
                    winreg.SetValueEx(key, APP_NAME, 0, winreg.REG_SZ, cmd_line)
                return get_autostart_status(platform_override, home_override)
            except Exception:
                pass
        vbs_p = _windows_startup_vbs_path(home_override)
        vbs_p.parent.mkdir(parents=True, exist_ok=True)
        escaped = cmd_line.replace('"', '""')
        vbs_p.write_text(
            f'Set WshShell = CreateObject("WScript.Shell")\nWshShell.Run "{escaped}", 0, False\n',
            encoding="utf-8",
        )
        return get_autostart_status(platform_override, home_override)

    return get_autostart_status(platform_override, home_override)


def disable_autostart(
    platform_override: str | None = None,
    home_override: Path | None = None,
    run_system_ctl: bool = True,
) -> dict[str, Any]:
    plat = platform_override or sys.platform

    if plat == "darwin":
        plist_p = _macos_plist_path(home_override)
        if run_system_ctl and platform_override is None and home_override is None and plist_p.is_file():
            uid = os.getuid()
            subprocess.run(["launchctl", "bootout", f"gui/{uid}/{BUNDLE_ID}"], capture_output=True)
        if plist_p.is_file():
            plist_p.unlink()
        return get_autostart_status(platform_override, home_override)

    if plat.startswith("linux"):
        for p in (_linux_desktop_path(home_override), _linux_systemd_path(home_override)):
            if p.is_file():
                p.unlink()
        if run_system_ctl and platform_override is None and home_override is None:
            subprocess.run(["systemctl", "--user", "daemon-reload"], capture_output=True)
        return get_autostart_status(platform_override, home_override)

    if plat == "win32":
        if platform_override is None and home_override is None:
            try:
                import winreg  # type: ignore

                with winreg.OpenKey(
                    winreg.HKEY_CURRENT_USER,
                    r"Software\Microsoft\Windows\CurrentVersion\Run",
                    0,
                    winreg.KEY_SET_VALUE,
                ) as key:
                    winreg.DeleteValue(key, APP_NAME)
            except Exception:
                pass
        vbs_p = _windows_startup_vbs_path(home_override)
        if vbs_p.is_file():
            vbs_p.unlink()
        return get_autostart_status(platform_override, home_override)

    return get_autostart_status(platform_override, home_override)
