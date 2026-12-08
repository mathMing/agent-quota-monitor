#!/usr/bin/env python3
"""Desktop GUI + System Tray launcher for Agent Quota Monitor."""

from __future__ import annotations

import argparse
import os
import signal
import sys
import threading
import time
import urllib.request
import webbrowser
from pathlib import Path
from typing import Any

from backend.autostart import disable_autostart, enable_autostart, get_autostart_status
from backend.demo import load_demo_data
from backend.paths import APP_DISPLAY_NAME, get_default_db_path, get_log_dir, get_resource_path
from server import create_server, find_free_port


def _wait_for_server(url: str, timeout: float = 10.0) -> bool:
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            with opener.open(f"{url}/api/health", timeout=1.5) as resp:
                if resp.status == 200:
                    return True
        except Exception:
            time.sleep(0.15)
    return False


def _load_tray_image() -> Any:
    from PIL import Image, ImageDraw

    icon_path = get_resource_path("assets/icon.png")
    if icon_path.is_file():
        return Image.open(icon_path).convert("RGBA")

    img = Image.new("RGBA", (64, 64), (15, 23, 42, 255))
    draw = ImageDraw.Draw(img)
    draw.arc([8, 12, 56, 60], 190, 350, fill=(56, 189, 248, 255), width=6)
    draw.line([32, 38, 46, 20], fill=(16, 185, 129, 255), width=4)
    return img


class DesktopRunner:
    """Coordinates local HTTP server, native pywebview window, and pystray icon."""

    def __init__(
        self,
        host: str = "127.0.0.1",
        port: int = 8787,
        strict_port: bool = False,
        db_path: str | Path | None = None,
        demo: bool = False,
        mode: str = "window",  # window | browser | tray | headless
    ):
        self.host = host
        self.port = port if strict_port else find_free_port(port, host=host)
        self.db_path = Path(db_path) if db_path else get_default_db_path()
        self.demo = demo
        self.mode = mode
        self.url = f"http://{self.host}:{self.port}"
        self.server = None
        self.ctx = None
        self.server_thread: threading.Thread | None = None
        self.window = None
        self.tray_icon = None
        self.exiting = False

    def start_backend(self) -> None:
        self.server, self.ctx = create_server(
            host=self.host,
            port=self.port,
            db_path=self.db_path,
            start_poller=True,
        )
        if self.demo and not self.ctx.db.list_accounts():
            load_demo_data(self.ctx.db)
        self.server_thread = threading.Thread(
            target=self.server.serve_forever,
            name="aqm-http",
            daemon=True,
        )
        self.server_thread.start()
        _wait_for_server(self.url)

    def stop_backend(self) -> None:
        self.exiting = True
        if self.tray_icon is not None:
            try:
                self.tray_icon.stop()
            except Exception:
                pass
        if self.ctx is not None:
            try:
                self.ctx.poller.stop()
            except Exception:
                pass
        if self.server is not None:
            try:
                self.server.shutdown()
                self.server.server_close()
            except Exception:
                pass

    def _create_tray_icon(self, has_window: bool) -> Any:
        import pystray

        def on_open_window(icon: Any, item: Any) -> None:
            if self.window is not None:
                try:
                    self.window.show()
                    self.window.restore()
                except Exception:
                    webbrowser.open(self.url)
            else:
                webbrowser.open(self.url)

        def on_open_browser(icon: Any, item: Any) -> None:
            webbrowser.open(self.url)

        def on_refresh_all(icon: Any, item: Any) -> None:
            if self.ctx is not None:
                threading.Thread(target=self.ctx.poller.refresh_accounts, daemon=True).start()

        def on_toggle_autostart(icon: Any, item: Any) -> None:
            st = get_autostart_status()
            if st.get("enabled"):
                disable_autostart()
            else:
                enable_autostart(tray_mode=True)

        def on_quit(icon: Any, item: Any) -> None:
            self.exiting = True
            if self.window is not None:
                try:
                    self.window.destroy()
                except Exception:
                    pass
            self.stop_backend()

        items = []
        if has_window:
            items.append(pystray.MenuItem("显示主窗口", on_open_window, default=True))
        items.append(pystray.MenuItem("在浏览器中打开", on_open_browser, default=not has_window))
        items.append(pystray.MenuItem("立即刷新全部账号", on_refresh_all))
        items.append(pystray.Menu.SEPARATOR)
        items.append(
            pystray.MenuItem(
                "开机自启",
                on_toggle_autostart,
                checked=lambda item: bool(get_autostart_status().get("enabled")),
            )
        )
        items.append(pystray.MenuItem("退出", on_quit))

        return pystray.Icon(
            "agent-quota-monitor",
            _load_tray_image(),
            APP_DISPLAY_NAME,
            menu=pystray.Menu(*items),
        )

    def run(self) -> int:
        self.start_backend()

        def _handle_signal(signum: int, frame: Any) -> None:
            self.stop_backend()
            sys.exit(0)

        try:
            signal.signal(signal.SIGINT, _handle_signal)
            signal.signal(signal.SIGTERM, _handle_signal)
        except Exception:
            pass

        if self.mode == "headless":
            print(f"{APP_DISPLAY_NAME} headless server running at {self.url}")
            try:
                while not self.exiting:
                    time.sleep(0.5)
            except KeyboardInterrupt:
                pass
            finally:
                self.stop_backend()
            return 0

        if self.mode == "tray":
            try:
                self.tray_icon = self._create_tray_icon(has_window=False)
                self.tray_icon.run()
                return 0
            except Exception as exc:
                print(f"Tray unavailable ({exc}), falling back to browser mode at {self.url}")
                self.mode = "browser"

        if self.mode == "browser":
            print(f"{APP_DISPLAY_NAME} running at {self.url}")
            webbrowser.open(self.url)
            try:
                self.tray_icon = self._create_tray_icon(has_window=False)
                self.tray_icon.run()
            except Exception:
                try:
                    while not self.exiting:
                        time.sleep(0.5)
                except KeyboardInterrupt:
                    pass
            finally:
                self.stop_backend()
            return 0

        # Default: native pywebview window (+ optional detached tray)
        try:
            import webview
        except ImportError:
            print(f"pywebview not installed; opening browser at {self.url}")
            webbrowser.open(self.url)
            try:
                while not self.exiting:
                    time.sleep(0.5)
            except KeyboardInterrupt:
                pass
            finally:
                self.stop_backend()
            return 0

        self.window = webview.create_window(
            APP_DISPLAY_NAME,
            self.url,
            width=1360,
            height=860,
            min_size=(960, 640),
            text_select=True,
        )

        # Attach tray via run_detached when supported; otherwise skip tray cleanly
        tray_started = False
        try:
            self.tray_icon = self._create_tray_icon(has_window=True)
            if hasattr(self.tray_icon, "run_detached"):
                self.tray_icon.run_detached()
                tray_started = True
            elif sys.platform != "darwin":
                threading.Thread(target=self.tray_icon.run, daemon=True).start()
                tray_started = True
        except Exception:
            self.tray_icon = None
            tray_started = False

        if tray_started:
            def on_closing() -> bool:
                if self.exiting:
                    return True
                try:
                    self.window.hide()
                    return False
                except Exception:
                    return True

            self.window.events.closing += on_closing

        icon_file = get_resource_path("assets/icon.png")
        start_kwargs: dict[str, Any] = {}
        if icon_file.is_file() and sys.platform.startswith("linux"):
            start_kwargs["icon"] = str(icon_file)

        try:
            webview.start(**start_kwargs)
        finally:
            self.stop_backend()
        return 0


def build_arg_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Agent Quota Monitor Desktop App")
    mode_grp = parser.add_mutually_exclusive_group()
    mode_grp.add_argument("--window", action="store_true", help="打开原生桌面窗口（默认）")
    mode_grp.add_argument("--browser", action="store_true", help="后台运行并在默认浏览器中打开")
    mode_grp.add_argument("--tray", action="store_true", help="仅以系统托盘图标常驻后台")
    mode_grp.add_argument("--headless", "--server", dest="headless", action="store_true", help="仅启动无界面 HTTP 服务")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8787)
    parser.add_argument("--strict-port", action="store_true", help="端口被占用时不自动切换端口")
    parser.add_argument("--db", default="", help="自定义 SQLite 数据库路径")
    parser.add_argument("--demo", action="store_true", help="若数据库为空则自动载入演示数据")
    return parser


def main(argv: list[str] | None = None) -> int:
    # Ensure frozen GUI bundles have a safe stdio/log path on Windows pythonw or macOS .app
    if sys.stdout is None or sys.stderr is None:
        log_file = get_log_dir() / "desktop.log"
        fh = open(log_file, "a", encoding="utf-8")
        if sys.stdout is None:
            sys.stdout = fh
        if sys.stderr is None:
            sys.stderr = fh

    parser = build_arg_parser()
    args = parser.parse_args(argv)
    mode = "window"
    if args.headless:
        mode = "headless"
    elif args.tray:
        mode = "tray"
    elif args.browser:
        mode = "browser"

    runner = DesktopRunner(
        host=args.host,
        port=args.port,
        strict_port=args.strict_port,
        db_path=args.db or None,
        demo=args.demo,
        mode=mode,
    )
    return runner.run()


if __name__ == "__main__":
    raise SystemExit(main())
