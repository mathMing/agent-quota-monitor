#!/usr/bin/env python3
"""Generate cross-platform app icons (SVG, PNG, ICO, ICNS) in assets/."""

from __future__ import annotations

import math
import shutil
import struct
import subprocess
import sys
import tempfile
import zlib
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
ASSETS_DIR = ROOT_DIR / "assets"

ICON_SVG = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 512 512">
  <defs>
    <linearGradient id="bg" x1="0" y1="0" x2="1" y2="1">
      <stop offset="0%" stop-color="#0f172a"/>
      <stop offset="100%" stop-color="#1e293b"/>
    </linearGradient>
    <linearGradient id="arc" x1="0" y1="1" x2="1" y2="0">
      <stop offset="0%" stop-color="#10b981"/>
      <stop offset="55%" stop-color="#38bdf8"/>
      <stop offset="100%" stop-color="#6366f1"/>
    </linearGradient>
  </defs>
  <rect x="24" y="24" width="464" height="464" rx="108" fill="url(#bg)" stroke="#334155" stroke-width="10"/>
  <path d="M 116 312 A 148 148 0 0 1 396 312" fill="none" stroke="#334155" stroke-width="34" stroke-linecap="round"/>
  <path d="M 116 312 A 148 148 0 0 1 366 196" fill="none" stroke="url(#arc)" stroke-width="34" stroke-linecap="round"/>
  <line x1="256" y1="304" x2="344" y2="206" stroke="#38bdf8" stroke-width="24" stroke-linecap="round"/>
  <circle cx="256" cy="304" r="24" fill="#e2e8f0"/>
  <rect x="148" y="368" width="216" height="22" rx="11" fill="#38bdf8" opacity="0.75"/>
</svg>
"""


def _render_rgba_pixels(size: int) -> bytes:
    """Render a crisp anti-aliased gauge app icon purely in Python (no external deps required)."""
    buf = bytearray(size * size * 4)
    cx = size / 2.0
    cy = size * 0.59
    r_outer = size * 0.305
    r_inner = size * 0.225
    corner = size * 0.21
    margin = size * 0.05

    def set_px(x: int, y: int, r: int, g: int, b: int, a: int) -> None:
        i = (y * size + x) * 4
        buf[i] = r
        buf[i + 1] = g
        buf[i + 2] = b
        buf[i + 3] = a

    for y in range(size):
        for x in range(size):
            # Rounded square mask
            dx = max(margin + corner - x, 0.0, x - (size - margin - corner))
            dy = max(margin + corner - y, 0.0, y - (size - margin - corner))
            dist_rect = math.hypot(dx, dy) - corner
            if dist_rect > 1.0:
                continue
            alpha = int(max(0.0, min(1.0, 1.0 - dist_rect)) * 255)

            # Background gradient (#0f172a -> #1e293b)
            t = (x + y) / (2.0 * size)
            r = int(15 + t * 18)
            g = int(23 + t * 22)
            b = int(42 + t * 26)

            # Subtle border
            if dist_rect > -size * 0.018:
                r, g, b = 56, 75, 102

            # Gauge arc
            vx = x - cx
            vy = y - cy
            rad = math.hypot(vx, vy)
            ang = math.atan2(vy, vx)  # -pi..pi; top is -pi/2
            if r_inner <= rad <= r_outer and (-math.pi * 0.92 <= ang <= -math.pi * 0.08):
                frac = (ang + math.pi * 0.92) / (math.pi * 0.84)
                if frac <= 0.78:
                    # Emerald -> Sky -> Indigo gradient
                    if frac < 0.5:
                        k = frac / 0.5
                        r = int(16 + k * (56 - 16))
                        g = int(185 + k * (189 - 185))
                        b = int(129 + k * (248 - 129))
                    else:
                        k = (frac - 0.5) / 0.5
                        r = int(56 + k * (99 - 56))
                        g = int(189 + k * (102 - 189))
                        b = int(248 + k * (241 - 248))
                else:
                    r, g, b = 51, 65, 85

            # Needle from (cx, cy) toward upper-right
            nx = size * 0.67 - cx
            ny = size * 0.40 - cy
            nlen2 = nx * nx + ny * ny
            proj = max(0.0, min(1.0, (vx * nx + vy * ny) / nlen2))
            perp = math.hypot(vx - proj * nx, vy - proj * ny)
            if perp <= size * 0.024:
                r, g, b = 56, 189, 248

            # Center hub
            if rad <= size * 0.048:
                r, g, b = 226, 232, 240

            # Bottom status bar
            if (size * 0.29 <= x <= size * 0.71) and (size * 0.72 <= y <= size * 0.765):
                r, g, b = 56, 189, 248

            set_px(x, y, r, g, b, alpha)
    return bytes(buf)


def _encode_png(width: int, height: int, rgba: bytes) -> bytes:
    def chunk(tag: bytes, data: bytes) -> bytes:
        return (
            struct.pack("!I", len(data))
            + tag
            + data
            + struct.pack("!I", zlib.crc32(tag + data) & 0xFFFFFFFF)
        )

    raw_rows = bytearray()
    stride = width * 4
    for y in range(height):
        raw_rows.append(0)  # filter type 0
        raw_rows.extend(rgba[y * stride : (y + 1) * stride])

    ihdr = struct.pack("!IIBBBBB", width, height, 8, 6, 0, 0, 0)
    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", ihdr)
        + chunk(b"IDAT", zlib.compress(bytes(raw_rows), 9))
        + chunk(b"IEND", b"")
    )


def _write_ico_from_pngs(png_entries: list[tuple[int, bytes]], dest: Path) -> None:
    """Write a multi-resolution Windows .ico wrapping PNG images."""
    header = struct.pack("<HHH", 0, 1, len(png_entries))
    offset = 6 + 16 * len(png_entries)
    dir_entries = bytearray()
    payload = bytearray()
    for sz, png_bytes in png_entries:
        dim = 0 if sz >= 256 else sz
        dir_entries.extend(struct.pack("<BBBBHHII", dim, dim, 0, 0, 1, 32, len(png_bytes), offset))
        payload.extend(png_bytes)
        offset += len(png_bytes)
    dest.write_bytes(header + bytes(dir_entries) + bytes(payload))


def generate_all_icons() -> dict[str, Path]:
    ASSETS_DIR.mkdir(parents=True, exist_ok=True)
    svg_path = ASSETS_DIR / "icon.svg"
    svg_path.write_text(ICON_SVG, encoding="utf-8")

    png_sizes = [16, 32, 64, 128, 256, 512]
    rendered: dict[int, bytes] = {}
    for sz in png_sizes:
        rendered[sz] = _encode_png(sz, sz, _render_rgba_pixels(sz))

    png_path = ASSETS_DIR / "icon.png"
    png_path.write_bytes(rendered[512])

    ico_path = ASSETS_DIR / "icon.ico"
    _write_ico_from_pngs([(s, rendered[s]) for s in (16, 32, 64, 128, 256)], ico_path)

    result = {"svg": svg_path, "png": png_path, "ico": ico_path}

    icns_path = ASSETS_DIR / "icon.icns"
    if sys.platform == "darwin" and shutil.which("iconutil"):
        with tempfile.TemporaryDirectory() as tmp:
            iconset = Path(tmp) / "AppIcon.iconset"
            iconset.mkdir()
            mapping = {
                "icon_16x16.png": 16,
                "icon_16x16@2x.png": 32,
                "icon_32x32.png": 32,
                "icon_32x32@2x.png": 64,
                "icon_128x128.png": 128,
                "icon_128x128@2x.png": 256,
                "icon_256x256.png": 256,
                "icon_256x256@2x.png": 512,
                "icon_512x512.png": 512,
            }
            for fname, sz in mapping.items():
                (iconset / fname).write_bytes(rendered[sz])
            proc = subprocess.run(
                ["iconutil", "-c", "icns", str(iconset), "-o", str(icns_path)],
                capture_output=True,
                text=True,
            )
            if proc.returncode == 0 and icns_path.is_file():
                result["icns"] = icns_path

    return result


if __name__ == "__main__":
    out = generate_all_icons()
    for k, p in out.items():
        print(f"Generated {k}: {p} ({p.stat().st_size} bytes)")
