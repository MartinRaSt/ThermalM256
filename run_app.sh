#!/usr/bin/env sh
# Start M256 Thermal Studio (Linux: venv/bin/python; Windows venv: venv/Scripts/python.exe).
cd "$(dirname "$0")" || exit 1
PY=venv/bin/python; [ -x "$PY" ] || PY=venv/Scripts/python.exe
PYTHONPATH=src exec "$PY" -m m256app "$@"
