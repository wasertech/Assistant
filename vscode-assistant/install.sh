#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
EXT_DIR="$ROOT_DIR/vscode-assistant"

cd "$EXT_DIR"
npx --yes @vscode/vsce package --allow-missing-repository
VSIX_FILE="$(ls -t assistant-vscode-*.vsix | head -n 1)"
code --install-extension "$EXT_DIR/$VSIX_FILE" --force
echo "Installé : $VSIX_FILE"