#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="${1:-$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)}"
ROOT_DIR="$(cd "$ROOT_DIR" && pwd)"
TEMPLATE="$ROOT_DIR/deploy/com.jisong.tg-codex-bridge.plist.template"
PLIST_DST="$HOME/Library/LaunchAgents/com.jisong.tg-codex-bridge.plist"

if [[ ! -f "$TEMPLATE" ]]; then
  echo "template not found: $TEMPLATE"
  exit 1
fi

mkdir -p "$ROOT_DIR/logs" "$ROOT_DIR/data" "$HOME/Library/LaunchAgents"

sed "s|__WORKDIR__|$ROOT_DIR|g" "$TEMPLATE" > "$PLIST_DST"

launchctl unload "$PLIST_DST" >/dev/null 2>&1 || true
launchctl load -w "$PLIST_DST"

echo "Installed and started launchd service:"
echo "  $PLIST_DST"
echo "Use: launchctl list | rg tg-codex-bridge"

