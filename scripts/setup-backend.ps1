$ErrorActionPreference = 'Stop'
$taskProjectRoot = Split-Path -Parent $PSScriptRoot
$taskPythonPath = Join-Path $taskProjectRoot '.venv\Scripts\python.exe'
$taskTempDir = Join-Path $taskProjectRoot '.local-tmp'
$taskOldTemp = $env:TEMP
$taskOldTmp = $env:TMP

New-Item -ItemType Directory -Path $taskTempDir -Force | Out-Null
try {
    $env:TEMP = $taskTempDir
    $env:TMP = $taskTempDir
    if (-not (Test-Path -LiteralPath $taskPythonPath)) {
        if (-not (Get-Command py -ErrorAction SilentlyContinue)) {
            throw 'Python launcher was not found. Install Python 3.12 first.'
        }
        & py -3.12 -m venv (Join-Path $taskProjectRoot '.venv')
        if ($LASTEXITCODE -ne 0) { throw 'Creating the Python 3.12 virtual environment failed.' }
    }

    & $taskPythonPath -c 'import sys; raise SystemExit(0 if sys.version_info[:2] == (3, 12) else 1)'
    if ($LASTEXITCODE -ne 0) { throw 'The project virtual environment must use Python 3.12.' }

    # Also repairs a virtual environment interrupted during its initial creation.
    & $taskPythonPath -m ensurepip --upgrade
    if ($LASTEXITCODE -ne 0) { throw 'Preparing pip inside the virtual environment failed.' }

    $taskRequirementsPath = Join-Path $taskProjectRoot 'backend\requirements-dev.lock'
    if (-not (Test-Path -LiteralPath $taskRequirementsPath)) {
        throw 'The backend dependency lock file is missing.'
    }
    & $taskPythonPath -m pip install -r $taskRequirementsPath --disable-pip-version-check
    if ($LASTEXITCODE -ne 0) { throw 'Installing project dependencies failed.' }
} finally {
    $env:TEMP = $taskOldTemp
    $env:TMP = $taskOldTmp
}

Write-Output 'Python 3.12 project environment is ready. Global packages were not changed.'

