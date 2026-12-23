#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"

if [ -d "$HOME/.blood/bin" ]; then
    export PATH="$HOME/.blood/bin:$PATH"
fi

PY="${PYTHON:-.venv/bin/python}"
if [ ! -x "$PY" ]; then
    PY="$(command -v python3)"
fi

"$PY" -m pip install --no-build-isolation --editable .
