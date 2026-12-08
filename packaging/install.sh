#!/usr/bin/env bash
set -euo pipefail

# One-step installer for macOS & Linux (installs CLI + Desktop deps into an isolated venv)
SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
PROJECT_DIR="$(cd "$SCRIPT_DIR/.." && pwd)"
INSTALL_HOME="${XDG_DATA_HOME:-$HOME/.local/share}/agent-quota-monitor"
BIN_DIR="$HOME/.local/bin"

mkdir -p "$INSTALL_HOME" "$BIN_DIR"

echo "[1/3] Installing Agent Quota Monitor from $PROJECT_DIR ..."

if command -v uv >/dev/null 2>&1; then
  uv venv --clear "$INSTALL_HOME/venv"
  uv pip install --python "$INSTALL_HOME/venv/bin/python" "${PROJECT_DIR}[desktop]" || \
    uv pip install --python "$INSTALL_HOME/venv/bin/python" "$PROJECT_DIR"
else
  PY_BIN="$(command -v python3 || true)"
  if [ -z "$PY_BIN" ]; then
    echo "Error: python3 (>=3.10) or uv is required." >&2
    exit 1
  fi
  "$PY_BIN" -m venv --clear "$INSTALL_HOME/venv"
  "$INSTALL_HOME/venv/bin/pip" install --upgrade pip
  "$INSTALL_HOME/venv/bin/pip" install "${PROJECT_DIR}[desktop]" || \
    "$INSTALL_HOME/venv/bin/pip" install "$PROJECT_DIR"
fi

echo "[2/3] Linking global commands into $BIN_DIR ..."
ln -sf "$INSTALL_HOME/venv/bin/agent-quota-monitor" "$BIN_DIR/agent-quota-monitor"
ln -sf "$INSTALL_HOME/venv/bin/aqm" "$BIN_DIR/aqm"
if [ -f "$INSTALL_HOME/venv/bin/agent-quota-monitor-desktop" ]; then
  ln -sf "$INSTALL_HOME/venv/bin/agent-quota-monitor-desktop" "$BIN_DIR/agent-quota-monitor-desktop"
fi

echo "[3/3] Done!"
echo "Run: agent-quota-monitor   (or: aqm --browser)"
if [[ ":$PATH:" != *":$BIN_DIR:"* ]]; then
  echo "Note: Add $BIN_DIR to your PATH (e.g. export PATH=\"\$HOME/.local/bin:\$PATH\")"
fi
