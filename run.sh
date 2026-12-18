#!/usr/bin/env zsh
set -euo pipefail
ROOT="$(cd "$(dirname "$0")" && pwd)"
cd "$ROOT/backend"
exec env RM_ENV=development RM_BIND_HOST=127.0.0.1 PORT=8000 .venv/bin/python -B start.py
