# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller spec for Agent Quota Monitor (macOS / Windows / Linux)."""

from __future__ import annotations

import sys
from pathlib import Path
from PyInstaller.utils.hooks import collect_submodules

ROOT = Path(SPECPATH).resolve().parent

datas = [
    (str(ROOT / "static"), "static"),
    (str(ROOT / "assets"), "assets"),
]

hiddenimports = (
    collect_submodules("backend")
    + collect_submodules("webview")
    + collect_submodules("pystray")
    + ["PIL._tkinter_finder", "server", "cli", "desktop_app"]
)

if sys.platform == "darwin":
    icon_file = str(ROOT / "assets" / "icon.icns")
elif sys.platform == "win32":
    icon_file = str(ROOT / "assets" / "icon.ico")
else:
    icon_file = str(ROOT / "assets" / "icon.png")

a = Analysis(
    [str(ROOT / "desktop_app.py")],
    pathex=[str(ROOT)],
    binaries=[],
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=["tkinter", "matplotlib", "numpy", "scipy", "pandas"],
    noarchive=False,
)

pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="AgentQuotaMonitor",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,
    icon=icon_file,
)

coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    upx_exclude=[],
    name="AgentQuotaMonitor",
)

if sys.platform == "darwin":
    app = BUNDLE(
        coll,
        name="AgentQuotaMonitor.app",
        icon=icon_file,
        bundle_identifier="com.agentquotamonitor.app",
        info_plist={
            "CFBundleDisplayName": "Agent Quota Monitor",
            "CFBundleName": "AgentQuotaMonitor",
            "CFBundleShortVersionString": "1.0.0",
            "CFBundleVersion": "1.0.0",
            "LSMinimumSystemVersion": "12.0",
            "NSHighResolutionCapable": True,
        },
    )
