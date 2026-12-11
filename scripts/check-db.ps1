$ErrorActionPreference = 'Stop'
$taskProjectRoot = Split-Path -Parent $PSScriptRoot
$taskEnvPath = Join-Path $taskProjectRoot '.env'
$taskComposePath = Join-Path $taskProjectRoot 'compose.yaml'
$taskSqlPath = Join-Path $PSScriptRoot 'check-db.sql'

if (-not (Get-Command docker -ErrorAction SilentlyContinue)) {
    throw 'Docker CLI was not found. Install Docker Desktop before continuing.'
}
if (-not (Test-Path -LiteralPath $taskEnvPath)) {
    throw 'Missing .env. Run scripts/init-dev-env.ps1 first.'
}

$taskEnvText = [IO.File]::ReadAllText($taskEnvPath)
if ($taskEnvText.Contains('GENERATE_WITH_INIT_DEV_ENV_SCRIPT')) {
    throw '.env still contains the example password marker. Complete local configuration first.'
}

$taskComposeArgs = @('compose', '--env-file', $taskEnvPath, '-f', $taskComposePath)
& docker @taskComposeArgs config --quiet
if ($LASTEXITCODE -ne 0) { throw 'Compose configuration validation failed.' }

# The password is expanded only inside the container. It is not passed as a
# plaintext argument from the host or printed by this script.
$taskSql = [IO.File]::ReadAllText($taskSqlPath)
$taskDbCommand = 'export PGPASSWORD="$POSTGRES_PASSWORD"; exec psql -h 127.0.0.1 -U "$POSTGRES_USER" -d "$POSTGRES_DB" -v ON_ERROR_STOP=1 -f -'
$taskSql | & docker @taskComposeArgs exec -T db sh -c $taskDbCommand
if ($LASTEXITCODE -ne 0) {
    throw 'Database SQL verification failed. Check Docker Desktop and docker compose ps.'
}

Write-Output 'SQL verification completed over TCP inside the database container.'
Write-Output 'The host-to-database API connection will be verified in step 2.2.'

