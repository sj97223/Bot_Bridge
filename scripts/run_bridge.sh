#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT_DIR"

if [[ -f .env ]]; then
  set -a
  # shellcheck source=/dev/null
  source .env
  set +a
fi

# Avoid PTB/httpx SOCKS import failures when shell proxy vars are set globally.
unset ALL_PROXY all_proxy
unset HTTP_PROXY http_proxy
unset HTTPS_PROXY https_proxy

mkdir -p "$ROOT_DIR/logs" "$ROOT_DIR/data"

if command -v uv >/dev/null 2>&1; then
  exec uv run python -m tg_codex_bridge.main
fi

if [[ -x "$HOME/.local/bin/uv" ]]; then
  exec "$HOME/.local/bin/uv" run python -m tg_codex_bridge.main
fi

exec /usr/bin/env python3 -m tg_codex_bridge.main
