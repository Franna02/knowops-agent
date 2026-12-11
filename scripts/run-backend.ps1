param(
    [ValidateRange(1, 65535)]
    [int]$Port = 8000,
    [switch]$Reload
)

$ErrorActionPreference = 'Stop'
$taskProjectRoot = Split-Path -Parent $PSScriptRoot
$taskPythonPath = Join-Path $taskProjectRoot '.venv\Scripts\python.exe'
if (-not (Test-Path -LiteralPath $taskPythonPath)) {
    throw 'Run scripts/setup-backend.ps1 before starting the API.'
}
$taskBackendPath = Join-Path $taskProjectRoot 'backend'
$taskArgs = @(
    '-m', 'uvicorn', 'app.main:create_app', '--factory',
    '--app-dir', $taskBackendPath, '--host', '127.0.0.1', '--port', "$Port"
)
if ($Reload) { $taskArgs += @('--reload', '--reload-dir', (Join-Path $taskBackendPath 'app')) }

& $taskPythonPath @taskArgs
if ($LASTEXITCODE -ne 0) { throw 'The API did not exit successfully. Check the output above.' }

