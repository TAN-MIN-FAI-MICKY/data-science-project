#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
python3 -m venv .venv
.venv/bin/python -m pip install --upgrade pip
.venv/bin/python -m pip install -e ".[dev,semantic]"
.venv/bin/python scripts/prepare_semantic.py
echo "Environment and local semantic retrieval ready."
