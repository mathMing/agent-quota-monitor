#!/usr/bin/env bash
set -euo pipefail

VERSION="${1:-1.0.0}"
RAW_ARCH="${2:-amd64}"
DEB_ARCH="$RAW_ARCH"
if [ "$RAW_ARCH" = "x64" ] || [ "$RAW_ARCH" = "x86_64" ]; then
  DEB_ARCH="amd64"
elif [ "$RAW_ARCH" = "arm64" ] || [ "$RAW_ARCH" = "aarch64" ]; then
  DEB_ARCH="arm64"
fi

ROOT_DIR="$(cd "$(dirname "$0")/../.." && pwd)"
DIST_DIR="$ROOT_DIR/dist"
PKG_ROOT="$(mktemp -d)"
trap 'rm -rf "$PKG_ROOT"' EXIT

mkdir -p \
  "$PKG_ROOT/DEBIAN" \
  "$PKG_ROOT/opt/agent-quota-monitor" \
  "$PKG_ROOT/usr/bin" \
  "$PKG_ROOT/usr/share/applications" \
  "$PKG_ROOT/usr/share/icons/hicolor/256x256/apps"

cp -R "$DIST_DIR/AgentQuotaMonitor/"* "$PKG_ROOT/opt/agent-quota-monitor/"
cp "$ROOT_DIR/assets/icon.png" "$PKG_ROOT/usr/share/icons/hicolor/256x256/apps/agent-quota-monitor.png"

cat > "$PKG_ROOT/usr/bin/agent-quota-monitor" <<'EOF'
#!/usr/bin/env bash
exec /opt/agent-quota-monitor/AgentQuotaMonitor "$@"
EOF
chmod 0755 "$PKG_ROOT/usr/bin/agent-quota-monitor"

cat > "$PKG_ROOT/usr/share/applications/agent-quota-monitor.desktop" <<'EOF'
[Desktop Entry]
Type=Application
Name=Agent Quota Monitor
Comment=Multi-Agent & Multi-Account Quota Monitor
Exec=/opt/agent-quota-monitor/AgentQuotaMonitor
Icon=agent-quota-monitor
Terminal=false
Categories=Development;Utility;
EOF

cat > "$PKG_ROOT/DEBIAN/control" <<EOF
Package: agent-quota-monitor
Version: ${VERSION}
Section: utils
Priority: optional
Architecture: ${DEB_ARCH}
Maintainer: Agent Quota Monitor Contributors
Depends: libc6, libgtk-3-0 | libwebkit2gtk-4.1-0 | libwebkit2gtk-4.0-37
Description: Local-first AI Agent & multi-account quota monitor
 Monitor Codex, Gemini CLI, DeepSeek, DeepSeek Harness, Hermes, Claude Code,
 OpenRouter, Z.ai GLM, GitHub Copilot and custom endpoints from one dashboard.
EOF

OUT_DEB="$DIST_DIR/agent-quota-monitor_${VERSION}_${DEB_ARCH}.deb"
dpkg-deb --build "$PKG_ROOT" "$OUT_DEB"
echo "Created Debian package: $OUT_DEB"
