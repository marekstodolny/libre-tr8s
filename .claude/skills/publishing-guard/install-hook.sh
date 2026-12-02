#!/bin/sh
# Install the publishing-guard pre-commit hook into this repo's .git/hooks.
set -e
root="$(git rev-parse --show-toplevel)"
src="$root/.claude/skills/publishing-guard/pre-commit"
dst="$root/.git/hooks/pre-commit"
mkdir -p "$root/.git/hooks"
if [ -e "$dst" ] && ! grep -q publishing-guard "$dst" 2>/dev/null; then
  echo "A pre-commit hook already exists at $dst — move it aside or chain it manually."; exit 1
fi
cp "$src" "$dst"; chmod +x "$dst"
echo "publishing-guard: pre-commit hook installed at .git/hooks/pre-commit"
