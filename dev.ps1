<#
.SYNOPSIS
    One-command local test stack for uncommitted changes.

.DESCRIPTION
    Thin wrapper around tests/e2e_browser/harness/stack.py:
    builds the web apps, starts an isolated server (fresh temporary SQLite database,
    mock models by default), waits for /health, and opens the page in the browser.
    Run it again after code changes: the old stack is stopped first.

.EXAMPLE
    .\dev.ps1                 # build web, start with mock models, open co-creation
    .\dev.ps1 -NoBuild        # backend-only change: skip the web build
    .\dev.ps1 -Live           # real models from .env (paid calls, asks to confirm)
    .\dev.ps1 -Page dashboard # open another page (game, cocreation, dashboard, survey, tutorial)
    .\dev.ps1 -Status
    .\dev.ps1 -Stop
#>
[CmdletBinding()]
param(
    [switch]$Live,
    [switch]$NoBuild,
    [switch]$NoOpen,
    [switch]$Stop,
    [switch]$Status,
    [ValidateSet("game", "cocreation", "dashboard", "survey", "tutorial")]
    [string]$Page = "cocreation"
)

$ErrorActionPreference = "Stop"
$repo = $PSScriptRoot
$python = Join-Path $repo ".venv\Scripts\python.exe"
$runsDir = Join-Path $repo "tests\e2e_browser\runs"
$stackModule = "tests.e2e_browser.harness.stack"

function Fail([string]$message) {
    Write-Host "dev: $message" -ForegroundColor Red
    exit 1
}

function Show-LogTail {
    if (-not (Test-Path $runsDir)) { return }
    $latest = Get-ChildItem $runsDir -Directory |
        Where-Object { Test-Path (Join-Path $_.FullName "server.log") } |
        Sort-Object LastWriteTime -Descending |
        Select-Object -First 1
    if ($null -eq $latest) { return }
    $log = Join-Path $latest.FullName "server.log"
    Write-Host "---- last lines of $log ----" -ForegroundColor Yellow
    Get-Content $log -Tail 40
}

if (-not (Test-Path $python)) {
    Fail "missing .venv\Scripts\python.exe (see README, local setup)."
}

Push-Location $repo
try {
    if ($Status) {
        & $python -m $stackModule status
        exit $LASTEXITCODE
    }

    # Always stop a previous stack first; a no-op when nothing is running.
    & $python -m $stackModule down | Out-Null
    if ($Stop) {
        Write-Host "dev: stopped." -ForegroundColor Green
        exit 0
    }

    if ($Live) {
        Write-Host "dev: -Live uses the real models configured in .env (paid calls)." -ForegroundColor Yellow
        $answer = Read-Host "Type 'yes' to continue"
        if ($answer -ne "yes") { Fail "cancelled." }
    }

    if (-not $NoBuild) {
        if (-not (Test-Path (Join-Path $repo "web\node_modules"))) {
            Fail "missing web\node_modules: run 'npm --prefix web install' once."
        }
        Write-Host "dev: building web apps..." -ForegroundColor Cyan
        & npm --prefix web run build
        if ($LASTEXITCODE -ne 0) { Fail "web build failed (see output above)." }
    }

    $llm = "mock"
    if ($Live) { $llm = "live" }
    Write-Host "dev: starting server ($llm models)..." -ForegroundColor Cyan
    $output = & $python -m $stackModule up --llm $llm
    if ($LASTEXITCODE -ne 0) {
        Show-LogTail
        Fail "server did not start (see messages above). With -NoBuild, a stale web build is the usual cause: run without -NoBuild."
    }

    $run = ($output -join "`n") | ConvertFrom-Json
    $url = $run.urls.$Page

    Write-Host ""
    Write-Host "dev: running ($llm models, temporary database)." -ForegroundColor Green
    Write-Host "  co-creation : $($run.urls.cocreation)"
    Write-Host "  dashboard   : $($run.urls.dashboard)"
    Write-Host "  survey      : $($run.urls.survey)"
    Write-Host "  tutorial    : $($run.urls.tutorial)"
    Write-Host "  game (stub) : $($run.urls.game)"
    Write-Host "  server log  : $(Join-Path $run.runDir 'server.log')"
    Write-Host "  stop        : .\dev.ps1 -Stop"
    Write-Host ""

    if (-not $NoOpen) {
        Start-Process $url
    }
}
finally {
    Pop-Location
}
