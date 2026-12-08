"""Tests for cross-platform paths, autostart generators, system API, and port discovery."""

from __future__ import annotations

import json
import os
import plistlib
import socket
import tempfile
import threading
import unittest
import urllib.request
from pathlib import Path
from unittest.mock import patch

from backend.autostart import disable_autostart, enable_autostart, get_autostart_status
from backend.paths import get_data_dir, get_resource_path, get_runtime_info
from server import create_server, find_free_port


class PackagingSupportTest(unittest.TestCase):
    def test_resource_and_data_dirs(self):
        static_dir = get_resource_path("static")
        self.assertTrue((static_dir / "index.html").is_file())
        with tempfile.TemporaryDirectory() as tmp:
            with patch.dict(os.environ, {"AGENT_QUOTA_MONITOR_DATA_DIR": tmp}):
                dd = get_data_dir()
                self.assertEqual(dd, Path(tmp))
                info = get_runtime_info()
                self.assertEqual(info["data_dir"], tmp)
                self.assertEqual(info["version"], "1.0.0")

    def test_autostart_generation_across_all_three_os(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            # macOS plist
            st_mac = enable_autostart(platform_override="darwin", home_override=home, run_system_ctl=False)
            self.assertTrue(st_mac["enabled"])
            plist_path = Path(st_mac["target"])
            self.assertTrue(plist_path.is_file())
            with open(plist_path, "rb") as f:
                pl = plistlib.load(f)
            self.assertEqual(pl["Label"], "com.agentquotamonitor.app")
            self.assertTrue(pl["RunAtLoad"])
            st_mac_off = disable_autostart(platform_override="darwin", home_override=home, run_system_ctl=False)
            self.assertFalse(st_mac_off["enabled"])

            # Linux XDG + systemd
            st_lin = enable_autostart(platform_override="linux", home_override=home, run_system_ctl=False)
            self.assertTrue(st_lin["enabled"])
            self.assertTrue((home / ".config" / "autostart" / "agent-quota-monitor.desktop").is_file())
            self.assertTrue((home / ".config" / "systemd" / "user" / "agent-quota-monitor.service").is_file())
            st_lin_off = disable_autostart(platform_override="linux", home_override=home, run_system_ctl=False)
            self.assertFalse(st_lin_off["enabled"])

            # Windows Startup fallback script
            st_win = enable_autostart(platform_override="win32", home_override=home, run_system_ctl=False)
            self.assertTrue(st_win["enabled"])
            st_win_off = disable_autostart(platform_override="win32", home_override=home, run_system_ctl=False)
            self.assertFalse(st_win_off["enabled"])

    def test_find_free_port_and_system_info_endpoint(self):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            s.bind(("127.0.0.1", 0))
            busy_port = s.getsockname()[1]
            picked = find_free_port(busy_port)
            self.assertNotEqual(picked, busy_port)
            self.assertGreater(picked, 0)

        with tempfile.TemporaryDirectory() as tmp:
            srv, _ = create_server("127.0.0.1", 0, Path(tmp) / "sys.db", start_poller=False)
            port = srv.server_address[1]
            t = threading.Thread(target=srv.serve_forever, daemon=True)
            t.start()
            try:
                opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
                with opener.open(f"http://127.0.0.1:{port}/api/system/info", timeout=5) as r:
                    self.assertEqual(r.status, 200)
                    data = json.loads(r.read().decode())
                    self.assertEqual(data["version"], "1.0.0")
                    self.assertIn("autostart", data)
            finally:
                srv.shutdown()
                srv.server_close()


if __name__ == "__main__":
    unittest.main()
