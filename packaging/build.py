#!/usr/bin/env python3
"""Cross-platform build & installer packager for Agent Quota Monitor."""

from __future__ import annotations

import argparse
import os
import platform
import shutil
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DIST = ROOT / "dist"
BUILD = ROOT / "build"
SPEC = ROOT / "packaging" / "agent_quota_monitor.spec"

sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from backend.paths import APP_NAME, APP_SLUG, APP_VERSION  # noqa: E402
from generate_icons import generate_all_icons  # noqa: E402


def _norm_arch() -> str:
    m = platform.machine().lower()
    if m in ("x86_64", "amd64"):
        return "x64"
    if m in ("aarch64", "arm64"):
        return "arm64"
    return m


def _run(cmd: list[str], cwd: Path | None = None) -> None:
    print("+", " ".join(cmd))
    subprocess.run(cmd, cwd=cwd or ROOT, check=True)


def build_pyinstaller(clean: bool = True) -> None:
    generate_all_icons()
    if clean:
        for d in (DIST, BUILD):
            if d.exists():
                shutil.rmtree(d)
    _run([sys.executable, "-m", "PyInstaller", "--noconfirm", str(SPEC)])


def package_macos(arch: str) -> Path | None:
    app_path = DIST / "AgentQuotaMonitor.app"
    if not app_path.exists():
        raise FileNotFoundError(f"Missing {app_path}")
    dmg_path = DIST / f"{APP_NAME}-macOS-{arch}.dmg"
    if dmg_path.exists():
        dmg_path.unlink()

    with tempfile.TemporaryDirectory() as tmp:
        stage = Path(tmp) / "dmg-stage"
        stage.mkdir()
        shutil.copytree(app_path, stage / "AgentQuotaMonitor.app", symlinks=True)
        os.symlink("/Applications", stage / "Applications")
        _run(
            [
                "hdiutil",
                "create",
                "-volname",
                "Agent Quota Monitor",
                "-srcfolder",
                str(stage),
                "-ov",
                "-format",
                "UDZO",
                str(dmg_path),
            ]
        )
    print(f"Created macOS DMG: {dmg_path}")
    return dmg_path


def package_windows(arch: str) -> list[Path]:
    bundle_dir = DIST / APP_NAME
    if not bundle_dir.exists():
        raise FileNotFoundError(f"Missing {bundle_dir}")

    outputs: list[Path] = []
    zip_path = DIST / f"{APP_NAME}-Windows-{arch}.zip"
    if zip_path.exists():
        zip_path.unlink()
    with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as zf:
        for file_p in bundle_dir.rglob("*"):
            if file_p.is_file():
                zf.write(file_p, file_p.relative_to(DIST))
    print(f"Created Windows portable ZIP: {zip_path}")
    outputs.append(zip_path)

    iscc = shutil.which("iscc") or shutil.which("ISCC.exe")
    if not iscc:
        for candidate in (
            r"C:\Program Files (x86)\Inno Setup 6\ISCC.exe",
            r"C:\Program Files\Inno Setup 6\ISCC.exe",
        ):
            if Path(candidate).is_file():
                iscc = candidate
                break
    iss = ROOT / "packaging" / "windows" / "installer.iss"
    if iscc and iss.is_file():
        _run([iscc, f"/DMyAppVersion={APP_VERSION}", f"/DMyArch={arch}", str(iss)])
        exe_setup = DIST / f"{APP_NAME}-Setup-{arch}.exe"
        if exe_setup.is_file():
            outputs.append(exe_setup)
    else:
        print("Note: Inno Setup (iscc) not found; skipped .exe installer compilation.")
    return outputs


def package_linux(arch: str) -> list[Path]:
    bundle_dir = DIST / APP_NAME
    if not bundle_dir.exists():
        raise FileNotFoundError(f"Missing {bundle_dir}")

    outputs: list[Path] = []
    tar_path = DIST / f"{APP_NAME}-Linux-{arch}.tar.gz"
    if tar_path.exists():
        tar_path.unlink()

    with tempfile.TemporaryDirectory() as tmp:
        stage_root = Path(tmp) / f"{APP_SLUG}-{APP_VERSION}-linux-{arch}"
        stage_root.mkdir()
        shutil.copytree(bundle_dir, stage_root / APP_NAME, symlinks=True)
        shutil.copy2(ROOT / "assets" / "icon.png", stage_root / "icon.png")
        install_desktop = stage_root / "install-desktop.sh"
        install_desktop.write_text(
            f"""#!/usr/bin/env bash
set -euo pipefail
SRC_DIR="$(cd "$(dirname "$0")" && pwd)"
TARGET_DIR="$HOME/.local/share/{APP_SLUG}"
BIN_DIR="$HOME/.local/bin"
APP_DIR="$HOME/.local/share/applications"
ICON_DIR="$HOME/.local/share/icons/hicolor/256x256/apps"
mkdir -p "$TARGET_DIR" "$BIN_DIR" "$APP_DIR" "$ICON_DIR"
rm -rf "$TARGET_DIR/{APP_NAME}"
cp -R "$SRC_DIR/{APP_NAME}" "$TARGET_DIR/"
cp "$SRC_DIR/icon.png" "$ICON_DIR/{APP_SLUG}.png"
ln -sf "$TARGET_DIR/{APP_NAME}/{APP_NAME}" "$BIN_DIR/{APP_SLUG}"
cat > "$APP_DIR/{APP_SLUG}.desktop" <<EOF
[Desktop Entry]
Type=Application
Name=Agent Quota Monitor
Comment=Multi-Agent & Multi-Account Quota Monitor
Exec=$TARGET_DIR/{APP_NAME}/{APP_NAME}
Icon={APP_SLUG}
Terminal=false
Categories=Development;Utility;
EOF
echo "Installed to $TARGET_DIR and linked $BIN_DIR/{APP_SLUG}"
""",
            encoding="utf-8",
        )
        install_desktop.chmod(0o755)
        _run(["tar", "-czf", str(tar_path), "-C", tmp, stage_root.name])
    print(f"Created Linux tarball: {tar_path}")
    outputs.append(tar_path)

    if shutil.which("dpkg-deb"):
        deb_script = ROOT / "packaging" / "linux" / "build_deb.sh"
        if deb_script.is_file():
            _run(["bash", str(deb_script), APP_VERSION, arch])
            for deb in DIST.glob("*.deb"):
                outputs.append(deb)
    return outputs


def main() -> int:
    parser = argparse.ArgumentParser(description="Build Agent Quota Monitor installers")
    parser.add_argument("--no-clean", action="store_true")
    args = parser.parse_args()

    build_pyinstaller(clean=not args.no_clean)
    arch = _norm_arch()

    if sys.platform == "darwin":
        package_macos(arch)
    elif sys.platform == "win32":
        package_windows(arch)
    else:
        package_linux(arch)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
