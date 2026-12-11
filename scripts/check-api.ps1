param(
    [ValidateRange(1, 65535)]
    [int]$Port = 8000
)

$ErrorActionPreference = 'Stop'
$taskBaseUrl = "http://127.0.0.1:$Port"
foreach ($taskEndpoint in @('live', 'ready')) {
    $taskResponse = Invoke-WebRequest -Uri "$taskBaseUrl/health/$taskEndpoint" -UseBasicParsing -TimeoutSec 5
    Write-Output ("GET /health/" + $taskEndpoint + " -> " + [int]$taskResponse.StatusCode)
    Write-Output $taskResponse.Content
    $taskBody = $taskResponse.Content | ConvertFrom-Json
    if ($taskEndpoint -eq 'live' -and $taskBody.status -ne 'alive') { throw 'Unexpected liveness response.' }
    if ($taskEndpoint -eq 'ready' -and ($taskBody.status -ne 'ready' -or $taskBody.checks.database -ne 'up')) {
        throw 'Unexpected database readiness response.'
    }
}
Write-Output 'API liveness and database readiness checks passed.'

