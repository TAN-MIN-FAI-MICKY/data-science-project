$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $PSScriptRoot
Set-Location -LiteralPath $Root
if (-not (Test-Path -LiteralPath ".venv\Scripts\python.exe")) {
    throw "Virtual environment not found. Run .\scripts\bootstrap.ps1 first."
}
$env:MACAUGOV_RAG_ENV = "development"
$env:MACAUGOV_RAG_ALLOW_LOCAL_FALLBACK = "true"
$env:MACAUGOV_RAG_API_URL = ""
$env:MACAUGOV_RAG_API_KEY = ""
$env:MACAUGOV_RAG_RETRIEVER = "hybrid"
$env:MACAUGOV_RAG_REQUIRE_LOGIN = "false"
& ".venv\Scripts\python.exe" -m streamlit run app.py --server.address=127.0.0.1 --server.headless=true --server.port=8501 --browser.gatherUsageStats=false
