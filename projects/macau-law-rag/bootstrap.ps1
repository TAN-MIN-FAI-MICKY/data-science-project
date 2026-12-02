$ErrorActionPreference = "Stop"
Push-Location $PSScriptRoot
try {
    python -m venv .venv
    if ($LASTEXITCODE -ne 0) { throw "Python environment creation failed" }
    .\.venv\Scripts\python.exe -m pip install -e ".[dev,semantic]"
    if ($LASTEXITCODE -ne 0) { throw "Dependency installation failed" }
    .\.venv\Scripts\python.exe scripts\prepare_semantic.py
    if ($LASTEXITCODE -ne 0) { throw "Local semantic setup failed" }
    Write-Host "Environment and local semantic retrieval ready."
} finally {
    Pop-Location
}
