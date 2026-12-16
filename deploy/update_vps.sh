#!/usr/bin/env bash
set -euo pipefail

# Clean auto-update script for cron on a Linux VPS.
# Pulls latest git commits for partition-tool and musescore-pdf-scanner,
# refreshes venvs only when dependency manifests change, and syncs Hermes skills.

export PATH="$HOME/.local/bin:/usr/local/bin:/usr/bin:/bin:$PATH"

PROJECTS_DIR="${PROJECTS_DIR:-$HOME/projects}"
PT_DIR="$PROJECTS_DIR/partition-tool"
SCANNER_DIR="$PROJECTS_DIR/musescore-pdf-scanner"
LIB_REPO_DIR="$PROJECTS_DIR/plugin-numerical-notes"

update_repo() {
  local dir="$1"
  if [ ! -d "$dir/.git" ]; then
    return 1
  fi
  cd "$dir"
  local before after
  before="$(git rev-parse HEAD)"
  git fetch --quiet origin
  git pull --ff-only --quiet origin "$(git rev-parse --abbrev-ref HEAD)"
  after="$(git rev-parse HEAD)"
  [ "$before" != "$after" ]
}

changed_pt=0
if update_repo "$PT_DIR"; then
  changed_pt=1
  echo "[$(date -Is)] partition-tool updated to $(git -C "$PT_DIR" rev-parse --short HEAD)"
  cd "$PT_DIR"
  uv pip install --quiet --python .venv/bin/python -e .
fi

if update_repo "$SCANNER_DIR"; then
  echo "[$(date -Is)] musescore-pdf-scanner updated to $(git -C "$SCANNER_DIR" rev-parse --short HEAD)"
  cd "$SCANNER_DIR"
  uv pip install --quiet --python .venv/bin/python -r requirements.txt
fi

if update_repo "$LIB_REPO_DIR"; then
  if [ -f "$LIB_REPO_DIR/notangka_lib.ily" ]; then
    cp "$LIB_REPO_DIR/notangka_lib.ily" "$PT_DIR/src/partition_tool/assets/notangka_lib.ily"
    echo "[$(date -Is)] Synced notangka_lib.ily from plugin-numerical-notes"
  fi
fi

# Keep Hermes skill synced across default and any named profiles that have it
if [ "$changed_pt" -eq 1 ] && [ -f "$PT_DIR/hermes_skill/SKILL.md" ]; then
  for skill_dir in "$HOME/.hermes/skills/creative/partition-converter" "$HOME"/.hermes/profiles/*/skills/creative/partition-converter; do
    if [ -d "$skill_dir" ]; then
      cp "$PT_DIR/hermes_skill/SKILL.md" "$skill_dir/SKILL.md"
    fi
  done
fi
