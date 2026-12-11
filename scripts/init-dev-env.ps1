$ErrorActionPreference = 'Stop'
$taskProjectRoot = Split-Path -Parent $PSScriptRoot
$taskEnvPath = Join-Path $taskProjectRoot '.env'
$taskExamplePath = Join-Path $taskProjectRoot '.env.example'

if (Test-Path -LiteralPath $taskEnvPath) {
    Write-Output '.env already exists. Its contents and database password were not changed.'
    exit 0
}

if (-not (Test-Path -LiteralPath $taskExamplePath)) {
    throw '.env.example is missing. Run this script from the project scripts directory.'
}

$taskRandomBytes = New-Object byte[] 24
$taskRng = [Security.Cryptography.RandomNumberGenerator]::Create()
try {
    $taskRng.GetBytes($taskRandomBytes)
} finally {
    $taskRng.Dispose()
}
$taskPassword = ([BitConverter]::ToString($taskRandomBytes)).Replace('-', '').ToLowerInvariant()
$taskEnvText = [IO.File]::ReadAllText($taskExamplePath).Replace(
    'GENERATE_WITH_INIT_DEV_ENV_SCRIPT', $taskPassword
)
$taskUtf8 = New-Object Text.UTF8Encoding($false)
$taskEnvBytes = $taskUtf8.GetBytes($taskEnvText)

# CreateNew avoids replacing an existing configuration, even if two terminals
# try to initialize the project at the same time.
$taskStream = $null
try {
    $taskStream = [IO.File]::Open($taskEnvPath, [IO.FileMode]::CreateNew, [IO.FileAccess]::Write)
    $taskStream.Write($taskEnvBytes, 0, $taskEnvBytes.Length)
} finally {
    if ($null -ne $taskStream) { $taskStream.Dispose() }
    [Array]::Clear($taskRandomBytes, 0, $taskRandomBytes.Length)
}

Write-Output 'Created .env with a random local database password.'
Write-Output 'Database: knowops; bootstrap user: knowops_admin; local port: 15432.'
Write-Output 'The password was not printed. Keep .env out of Git.'

