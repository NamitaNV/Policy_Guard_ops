# PolicyGuard Ops automated verification pipeline.
# Usage: .\HELP.ps1   (or type "HELP" in the agent session and it will run + explain this)
$ErrorActionPreference = 'Continue'

function Step($name, [scriptblock]$action, [bool]$critical = $false) {
    Write-Host "`n=== $name ===" -ForegroundColor Cyan
    try {
        $global:LASTEXITCODE = 0
        & $action
        if ($critical -and $global:LASTEXITCODE -ne 0) {
            throw "exit code $($global:LASTEXITCODE)"
        }
    }
    catch {
        Write-Host "FAILED: $name -> $_" -ForegroundColor Red
        if ($critical) { exit 1 }
    }
}

if (-not (Get-Command docker -ErrorAction SilentlyContinue)) {
    Write-Host "Docker is not on PATH. Install Docker Desktop, then reopen PowerShell." -ForegroundColor Red
    Write-Host "See README.md 'Docker installation' for exact steps." -ForegroundColor Red
    exit 1
}

function Resolve-Python {
    foreach ($candidate in 'python3', 'python') {
        $cmd = Get-Command $candidate -ErrorAction SilentlyContinue
        if (-not $cmd) { continue }
        try {
            & $cmd.Source --version *> $null
            if ($LASTEXITCODE -eq 0) { return $cmd.Source }
        } catch { }
    }
    throw 'No working Python found. Install Python 3.11+ and ensure `python --version` works.'
}
$py = Resolve-Python
Write-Host "Using Python: $py"

Step 'Docker engine preflight' {
    docker info *> $null
    if ($LASTEXITCODE -ne 0) {
        throw 'Docker daemon is not running. Start Docker Desktop, wait for the whale icon to become steady, then reopen PowerShell and rerun HELP.'
    }
    Write-Host 'Docker engine is running'
} -critical $true

Step 'Build and start db, kit, api, worker' { docker compose up -d --build } -critical $true

Step 'Wait for API health' {
    $ok = $false
    for ($i = 0; $i -lt 60; $i++) {
        try {
            $r = Invoke-RestMethod -Uri 'http://localhost:8090/healthz' -TimeoutSec 2
            if ($r.ready -eq $true) { $ok = $true; break }
        } catch { Start-Sleep -Seconds 1 }
    }
    if (-not $ok) { throw 'API did not become healthy in 60s' }
    Write-Host 'API healthy'
}

Step 'Seed fixture data (idempotent)' { docker compose run --rm seed }

Step 'Application tests in containers' { docker compose run --rm test }

Step 'Public API/auth/approval smoke checks' { & $py kit/check_core.py } -critical $true

$envLine = Get-Content .env -ErrorAction SilentlyContinue | Where-Object { $_ -match '^LLM_MODEL=' }
$fixture = -not $envLine -or $envLine -match 'fixture'
if ($fixture) {
    Write-Host "`nFixture mode detected: running evaluation as FIXTURE systems test only (not AI credit)." -ForegroundColor Yellow
    Step 'Fixture evaluation' { & $py kit/evaluate.py --out results/dev-fixture.jsonl } -critical $true
} else {
    Step 'Real-model development evaluation' { & $py kit/evaluate.py --out results/dev.jsonl } -critical $true
}

Write-Host "`nSee EVAL.md for how to freeze config and run the public audit once." -ForegroundColor Green
