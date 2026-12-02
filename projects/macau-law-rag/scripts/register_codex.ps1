$ErrorActionPreference = "Stop"
$projectRoot = Split-Path -Parent $PSScriptRoot
$python = Join-Path $projectRoot ".venv\Scripts\python.exe"
$serverName = "law-gazette"
$serverScript = Join-Path $projectRoot "scripts\mcp_server.py"
$corpusPath = Join-Path $projectRoot "data\processed\corpus.jsonl"

if (-not (Test-Path $python)) { throw "Run .\bootstrap.ps1 first." }
if (-not (Test-Path $serverScript)) { throw "MCP server script not found: $serverScript" }
if (-not (Test-Path $corpusPath)) { throw "Corpus not found: $corpusPath" }

$codexHome = if ($env:CODEX_HOME) { $env:CODEX_HOME } else { Join-Path $env:USERPROFILE ".codex" }
$configPath = Join-Path $codexHome "config.toml"
$backupPath = $null
if (Test-Path $configPath) {
    $stamp = [DateTime]::UtcNow.ToString("yyyyMMddTHHmmssfffZ")
    $backupPath = Join-Path $codexHome "config.toml.law-gazette-$stamp.bak"
    Copy-Item -LiteralPath $configPath -Destination $backupPath
    Write-Host "Saved Codex config backup: $backupPath"
}

# An empty profile is normal. Listing succeeds without an expected stderr error
# that Windows PowerShell would treat as terminating under Stop.
$listJson = & codex mcp list --json
if ($LASTEXITCODE -ne 0) { throw "Could not read the existing Codex MCP list." }
$servers = $listJson | ConvertFrom-Json
if (@($servers | Where-Object { $_.name -eq $serverName }).Count -gt 0) {
    & codex mcp remove $serverName
    if ($LASTEXITCODE -ne 0) { throw "Could not remove the existing $serverName MCP registration." }
}

& codex mcp add $serverName `
    --env "MACAUGOV_RAG_DATA=$corpusPath" `
    --env "MACAUGOV_RAG_PROJECT_ID=law-gazette" `
    -- $python $serverScript
if ($LASTEXITCODE -ne 0) {
    if ($backupPath) { Write-Host "Restore the saved config from: $backupPath" }
    throw "Could not register $serverName MCP."
}

$registrationJson = & codex mcp get $serverName --json
if ($LASTEXITCODE -ne 0) { throw "Could not verify the $serverName MCP registration." }
$registration = $registrationJson | ConvertFrom-Json
if ($registration.transport.command -ne $python -or
    $registration.transport.args -notcontains $serverScript -or
    $registration.transport.env.MACAUGOV_RAG_DATA -ne $corpusPath) {
    throw "The $serverName MCP registration does not point to this project's corpus."
}
Write-Host "Registered $serverName with this project's corpus: $corpusPath"
