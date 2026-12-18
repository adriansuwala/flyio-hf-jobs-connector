#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"
BIN_DIR="${HOME}/.local/bin"
mkdir -p "$BIN_DIR"
install -m 755 "$REPO_ROOT/bin/hf-jobs" "$BIN_DIR/hf-jobs"

for skills_dir in \
  "${HOME}/.claude/skills" \
  "${HOME}/.codex/skills" \
  "${HOME}/.gemini/skills" \
  "${HOME}/.cursor/skills" \
  "${HOME}/.agents/skills" \
  "${HOME}/.pi/agent/skills"; do
  mkdir -p "$skills_dir/hf-jobs"
  install -m 644 "$REPO_ROOT/skills/hf-jobs/SKILL.md" "$skills_dir/hf-jobs/SKILL.md"
done

echo "Installed $BIN_DIR/hf-jobs and the hf-jobs skill for local coding agents."
