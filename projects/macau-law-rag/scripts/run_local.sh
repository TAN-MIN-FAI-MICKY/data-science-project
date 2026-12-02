#!/usr/bin/env bash
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"
if [[ ! -x ".venv/bin/python" ]]; then echo "Virtual environment not found. Run ./scripts/bootstrap.sh first." >&2; exit 1; fi
export MACAUGOV_RAG_ENV=development
export MACAUGOV_RAG_ALLOW_LOCAL_FALLBACK=true
export MACAUGOV_RAG_API_URL=
export MACAUGOV_RAG_API_KEY=
export MACAUGOV_RAG_RETRIEVER=hybrid
export MACAUGOV_RAG_REQUIRE_LOGIN=false
exec .venv/bin/python -m streamlit run app.py --server.address=127.0.0.1 --server.headless=true --server.port=8501 --browser.gatherUsageStats=false
