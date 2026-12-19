$ErrorActionPreference = 'Stop'
$oldTemp = $env:TEMP
$oldTmp = $env:TMP
$temporaryRoot = Join-Path $env:LOCALAPPDATA 'databridge-tmp'
$temporaryPath = Join-Path $temporaryRoot ((Get-Date).ToString('yyyyMMdd-HHmmss-fff') + '-' + [guid]::NewGuid().ToString('N'))
New-Item -ItemType Directory -Path $temporaryPath -Force -ErrorAction Stop | Out-Null
$env:TEMP = $temporaryPath
$env:TMP = $temporaryPath
try {
$repoRoot = Split-Path -Parent $PSScriptRoot
$envPath = Join-Path $repoRoot '.env'
$python = Join-Path $repoRoot '.venv\Scripts\python.exe'

if (-not (Test-Path -LiteralPath $envPath)) {
    throw 'Repository .env file was not found.'
}

$values = @{}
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
if (-not (Test-Path -LiteralPath $python)) {
    throw 'Project virtual environment Python was not found at .venv\Scripts\python.exe.'
}

$port = $values['POSTGRES_PORT']
$database = [uri]::EscapeDataString($values['POSTGRES_DB'])
$runtimeUser = [uri]::EscapeDataString($values['DATABRIDGE_DB_USER'])
$runtimePassword = [uri]::EscapeDataString($values['DATABRIDGE_DB_PASSWORD'])
$adminUser = [uri]::EscapeDataString($values['POSTGRES_ADMIN_USER'])
$adminPassword = [uri]::EscapeDataString($values['POSTGRES_ADMIN_PASSWORD'])

try {
    $env:DATABRIDGE_TEST_DATABASE_URL = "postgresql+psycopg://${runtimeUser}:${runtimePassword}@127.0.0.1:${port}/${database}"
    $env:DATABRIDGE_TEST_ADMIN_DATABASE_URL = "postgresql+psycopg://${adminUser}:${adminPassword}@127.0.0.1:${port}/${database}"
    Push-Location $repoRoot
    try {
        & $python -m pytest -m integration -v
        exit $LASTEXITCODE
    }
    finally {
        Pop-Location
    }
}
finally {
    Remove-Item Env:DATABRIDGE_TEST_DATABASE_URL -ErrorAction SilentlyContinue
    Remove-Item Env:DATABRIDGE_TEST_ADMIN_DATABASE_URL -ErrorAction SilentlyContinue
    $runtimePassword = $null
    $adminPassword = $null
    $values['DATABRIDGE_DB_PASSWORD'] = $null
    $values['POSTGRES_ADMIN_PASSWORD'] = $null
}
}
finally {
    if ($null -ne $oldTemp) { $env:TEMP = $oldTemp }
    if ($null -ne $oldTmp) { $env:TMP = $oldTmp }
    Remove-Item -LiteralPath $temporaryPath -Recurse -Force -ErrorAction SilentlyContinue
}
