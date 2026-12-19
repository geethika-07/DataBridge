$ErrorActionPreference = 'Stop'
$oldTemp = $env:TEMP
$oldTmp = $env:TMP
$temporaryRoot = Join-Path $env:LOCALAPPDATA 'databridge-tmp'
$temporaryPath = Join-Path $temporaryRoot ((Get-Date).ToString('yyyyMMdd-HHmmss-fff') + '-' + [guid]::NewGuid().ToString('N'))
New-Item -ItemType Directory -Path $temporaryPath -Force -ErrorAction Stop | Out-Null
$env:TEMP = $temporaryPath
$env:TMP = $temporaryPath
$repoRoot = Split-Path -Parent $PSScriptRoot
$envPath = Join-Path $repoRoot '.env'
$python = Join-Path $repoRoot '.venv\Scripts\python.exe'
$oldCoverageProcessStart = $env:COVERAGE_PROCESS_START
$previousTestUrl = $env:DATABRIDGE_TEST_DATABASE_URL
$previousAdminUrl = $env:DATABRIDGE_TEST_ADMIN_DATABASE_URL
$values = @{}
$scriptExitCode = 1

try {
    if (-not (Test-Path -LiteralPath $envPath)) {
        throw 'Repository .env file was not found.'
    }
    if (-not (Test-Path -LiteralPath $python)) {
        throw 'Project virtual environment Python was not found at .venv\Scripts\python.exe.'
    }

    foreach ($line in Get-Content -LiteralPath $envPath) {
        if ($line -match '^\s*([A-Za-z_][A-Za-z0-9_]*)=(.*)$') {
            $values[$Matches[1]] = $Matches[2].Trim()
        }
    }

    $required = @(
        'POSTGRES_PORT', 'POSTGRES_DB', 'DATABRIDGE_DB_USER',
        'DATABRIDGE_DB_PASSWORD', 'POSTGRES_ADMIN_USER', 'POSTGRES_ADMIN_PASSWORD'
    )
    foreach ($key in $required) {
        if (-not $values.ContainsKey($key) -or [string]::IsNullOrWhiteSpace($values[$key])) {
            throw "Required .env setting is missing: $key"
        }
    }

    $port = $values['POSTGRES_PORT']
    $database = [uri]::EscapeDataString($values['POSTGRES_DB'])
    $runtimeUser = [uri]::EscapeDataString($values['DATABRIDGE_DB_USER'])
    $runtimePassword = [uri]::EscapeDataString($values['DATABRIDGE_DB_PASSWORD'])
    $adminUser = [uri]::EscapeDataString($values['POSTGRES_ADMIN_USER'])
    $adminPassword = [uri]::EscapeDataString($values['POSTGRES_ADMIN_PASSWORD'])

    $env:DATABRIDGE_TEST_DATABASE_URL = "postgresql+psycopg://${runtimeUser}:${runtimePassword}@127.0.0.1:${port}/${database}"
    $env:DATABRIDGE_TEST_ADMIN_DATABASE_URL = "postgresql+psycopg://${adminUser}:${adminPassword}@127.0.0.1:${port}/${database}"
    $env:COVERAGE_PROCESS_START = Join-Path $repoRoot 'pyproject.toml'

    Push-Location $repoRoot
    try {
        Write-Host '> .venv\Scripts\python.exe -m pytest --cov=databridge --cov-branch --cov-report=term-missing'
        & $python -m pytest --cov=databridge --cov-branch --cov-report=term-missing
        $scriptExitCode = $LASTEXITCODE

        if ($scriptExitCode -eq 0) {
            Write-Host '> .venv\Scripts\python.exe -m coverage report --include=*/databridge/security/* --show-missing --precision=2'
            & $python -m coverage report --include='*/databridge/security/*' --show-missing --precision=2
            $scriptExitCode = $LASTEXITCODE
        }
    }
    finally {
        Pop-Location
    }
}
finally {
    Remove-Item Env:DATABRIDGE_TEST_DATABASE_URL -ErrorAction SilentlyContinue
    Remove-Item Env:DATABRIDGE_TEST_ADMIN_DATABASE_URL -ErrorAction SilentlyContinue
    Remove-Item Env:COVERAGE_PROCESS_START -ErrorAction SilentlyContinue
    if ($null -ne $previousTestUrl) { $env:DATABRIDGE_TEST_DATABASE_URL = $previousTestUrl }
    if ($null -ne $previousAdminUrl) { $env:DATABRIDGE_TEST_ADMIN_DATABASE_URL = $previousAdminUrl }
    if ($null -ne $oldCoverageProcessStart) { $env:COVERAGE_PROCESS_START = $oldCoverageProcessStart }
    if ($null -ne $oldTemp) { $env:TEMP = $oldTemp }
    if ($null -ne $oldTmp) { $env:TMP = $oldTmp }
    foreach ($key in @('DATABRIDGE_DB_PASSWORD', 'POSTGRES_ADMIN_PASSWORD')) {
        $values[$key] = $null
    }
    $runtimePassword = $null
    $adminPassword = $null
    Remove-Item -LiteralPath $temporaryPath -Recurse -Force -ErrorAction SilentlyContinue
}

exit $scriptExitCode
