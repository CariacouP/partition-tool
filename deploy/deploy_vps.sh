#!/usr/bin/env bash
set -euo pipefail

# Idempotent setup script for a headless Ubuntu/Debian Linux VPS (x86_64 or ARM64)
# Usage: run inside your cloned partition-tool directory

REPO_DIR="${PARTITION_TOOL_DIR:-$HOME/projects/partition-tool}"
SCANNER_DIR="${OMR_SCANNER_DIR:-$HOME/projects/musescore-pdf-scanner}"
HERMES_SKILL_DIR="${HERMES_SKILL_DIR:-$HOME/.hermes/skills/creative/partition-converter}"

echo "[1/5] Installing system packages (lilypond, musescore3, xvfb)..."
sudo apt-get update -qq
sudo apt-get install -y -qq lilypond musescore3 xvfb python3-venv

echo "[2/5] Ensuring uv is installed..."
if ! command -v uv >/dev/null 2>&1; then
  curl -LsSf https://astral.sh/uv/install.sh | sh
  export PATH="$HOME/.local/bin:$PATH"
fi

echo "[3/5] Setting up partition-tool Python venv..."
cd "$REPO_DIR"
uv venv --python 3.12 .venv
uv pip install --python .venv/bin/python -e .

echo "[4/5] Setting up musescore-pdf-scanner Python venv (if present)..."
if [ -d "$SCANNER_DIR" ] && [ -f "$SCANNER_DIR/requirements.txt" ]; then
  cd "$SCANNER_DIR"
  if [ ! -d ".venv" ]; then
    uv venv --python 3.11 .venv
  fi
  uv pip install --python .venv/bin/python -r requirements.txt
else
  echo "WARNING: $SCANNER_DIR not found. Clone musescore-omr-importer there."
fi

echo "[5/5] Installing Hermes skill into $HERMES_SKILL_DIR..."
mkdir -p "$HERMES_SKILL_DIR"
cp "$REPO_DIR/hermes_skill/SKILL.md" "$HERMES_SKILL_DIR/SKILL.md"

echo "Done! Register partition-tool under mcp_servers in your Hermes config.yaml and restart hermes-gateway.service."
