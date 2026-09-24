#!/usr/bin/env bash
# Запуск приёмника в консоли для разработки (LOG_LEVEL=DEBUG переопределяет .env).
set -euo pipefail
cd "$(dirname "$0")/.."
PY=.venv/bin/python
[ -x "$PY" ] || PY=python3
export PYTHONPATH=src
export LOG_LEVEL="${LOG_LEVEL:-DEBUG}"
exec "$PY" -m navtelecom.main
