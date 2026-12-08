#!/usr/bin/env python3
"""Unified CLI entrypoint for Agent Quota Monitor (`agent-quota-monitor` / `aqm`)."""

from __future__ import annotations

import argparse
import json
import sys

from backend.autostart import disable_autostart, enable_autostart, get_autostart_status
from backend.paths import APP_DISPLAY_NAME, APP_VERSION, get_runtime_info


def main(argv: list[str] | None = None) -> int:
    args_list = list(sys.argv[1:] if argv is None else argv)

    # Allow direct invocation like `aqm --browser` or `aqm` without subcommand
    if not args_list or args_list[0].startswith("-"):
        from desktop_app import main as desktop_main

        return desktop_main(args_list)

    parser = argparse.ArgumentParser(
        prog="agent-quota-monitor",
        description=f"{APP_DISPLAY_NAME} v{APP_VERSION} — 跨平台多 Agent 账号额度监控软件",
    )
    sub = parser.add_subparsers(dest="command")

    # start
    p_start = sub.add_parser("start", help="启动监控面板（桌面窗口 / 浏览器 / 托盘 / 无头服务）")
    p_start.add_argument("--window", action="store_true", help="打开原生桌面窗口（默认）")
    p_start.add_argument("--browser", action="store_true", help="在默认浏览器中打开")
    p_start.add_argument("--tray", action="store_true", help="仅系统托盘后台运行")
    p_start.add_argument("--headless", action="store_true", help="仅运行 HTTP 服务")
    p_start.add_argument("--host", default="127.0.0.1")
    p_start.add_argument("--port", type=int, default=8787)
    p_start.add_argument("--strict-port", action="store_true")
    p_start.add_argument("--db", default="")
    p_start.add_argument("--demo", action="store_true")

    # service
    p_svc = sub.add_parser("service", help="管理开机自启后台服务")
    p_svc.add_argument("action", choices=["install", "uninstall", "status"])
    p_svc.add_argument("--browser", action="store_true", help="自启时使用浏览器模式而非托盘模式")

    # info & version
    sub.add_parser("info", help="显示软件版本、系统路径与自启状态")
    sub.add_parser("version", help="显示版本号")

    ns, unknown = parser.parse_known_args(args_list)

    if ns.command == "version":
        print(f"{APP_DISPLAY_NAME} v{APP_VERSION}")
        return 0

    if ns.command == "info":
        info = get_runtime_info()
        info["autostart"] = get_autostart_status()
        print(json.dumps(info, ensure_ascii=False, indent=2))
        return 0

    if ns.command == "service":
        if ns.action == "install":
            res = enable_autostart(tray_mode=not ns.browser)
        elif ns.action == "uninstall":
            res = disable_autostart()
        else:
            res = get_autostart_status()
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return 0

    if ns.command == "start":
        from desktop_app import main as desktop_main

        fwd: list[str] = []
        if ns.window:
            fwd.append("--window")
        elif ns.browser:
            fwd.append("--browser")
        elif ns.tray:
            fwd.append("--tray")
        elif ns.headless:
            fwd.append("--headless")
        fwd.extend(["--host", ns.host, "--port", str(ns.port)])
        if ns.strict_port:
            fwd.append("--strict-port")
        if ns.db:
            fwd.extend(["--db", ns.db])
        if ns.demo:
            fwd.append("--demo")
        fwd.extend(unknown)
        return desktop_main(fwd)

    parser.print_help()
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
