$ErrorActionPreference = 'Continue'
$repoRoot = Split-Path -Parent $PSScriptRoot
$python = Join-Path $repoRoot '.venv\Scripts\python.exe'
$checksFailed = $false

function Invoke-RecordedCommand {
    param(
        [Parameter(Mandatory = $true)][string]$Name,
        [Parameter(Mandatory = $true)][scriptblock]$Command
    )

    Write-Host "`n> $Name"
    & $Command
    $commandExitCode = $LASTEXITCODE
    Write-Host "Exit code: $commandExitCode"
    if ($commandExitCode -ne 0) {
        $script:checksFailed = $true
    }
}

Push-Location $repoRoot
try {
    Invoke-RecordedCommand '.venv\Scripts\python.exe -m ruff check .' {
        & $python -m ruff check .
    }
    Invoke-RecordedCommand '.venv\Scripts\python.exe -m ruff format --check .' {
        & $python -m ruff format --check .
    }
    Invoke-RecordedCommand '.venv\Scripts\python.exe -m mypy src tests' {
        & $python -m mypy src tests
    }
    Invoke-RecordedCommand '.venv\Scripts\python.exe -m pytest -q -m "not integration"' {
        & $python -m pytest -q -m 'not integration'
    }
    Invoke-RecordedCommand 'git status --short' {
        git status --short
    }
}
finally {
    Pop-Location
}

if ($checksFailed) {
    exit 1
}
exit 0
