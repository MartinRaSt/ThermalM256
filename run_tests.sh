#!/usr/bin/env sh
# Run the full test suite (GUI tests run offscreen).
cd "$(dirname "$0")" || exit 1
PY=venv/bin/python; [ -x "$PY" ] || PY=venv/Scripts/python.exe
PYTHONPATH=src QT_QPA_PLATFORM=offscreen exec "$PY" -m pytest -q "$@"
