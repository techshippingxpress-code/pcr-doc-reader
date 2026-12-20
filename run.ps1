<#
.SYNOPSIS
  One-command local startup for OCR Document Reader (backend + frontend).

.DESCRIPTION
  - Finds a Python 3.11+ via the `py` launcher (the bare `python` command on
    Windows may be a Microsoft Store stub - this script deliberately avoids it).
  - Creates backend\.venv and installs backend\requirements.txt if needed.
  - Creates backend\.env / frontend\.env.local from examples if missing.
  - Runs Django migrations, checks Ollama, starts the API on :8000 and the
    Next.js dev server on :3000, then opens the browser.
  Safe to re-run: running servers on those ports are detected and reused.
  Stop everything with .\stop.ps1.
#>
$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $MyInvocation.MyCommand.Path
$Backend = Join-Path $Root "backend"
$Frontend = Join-Path $Root "frontend"
$Logs = Join-Path $Root "logs"
New-Item -ItemType Directory -Force -Path $Logs | Out-Null

function Test-PortFree([int]$Port) {
  return $null -eq (Get-NetTCPConnection -LocalPort $Port -State Listen -ErrorAction SilentlyContinue)
}

function Wait-Http([string]$Url, [int]$Seconds = 90) {
  $deadline = (Get-Date).AddSeconds($Seconds)
  while ((Get-Date) -lt $deadline) {
    try {
      $r = Invoke-WebRequest -Uri $Url -TimeoutSec 3 -UseBasicParsing
      if ($r.StatusCode -ge 200 -and $r.StatusCode -lt 500) { return $true }
    } catch { Start-Sleep -Seconds 2 }
  }
  return $false
}

Write-Host "== OCR Document Reader (local) ==" -ForegroundColor Cyan

# --- Python via py launcher ---------------------------------------------------
$PyArgs = $null
foreach ($v in @("3.14", "3.13", "3.12", "3.11")) {
  & py "-$v" --version *> $null
  if ($LASTEXITCODE -eq 0) { $PyArgs = @("-$v"); break }
}
if (-not $PyArgs) {
  if (Get-Command python -ErrorAction SilentlyContinue) { $PyArgs = @() }
  else { throw "No Python 3.11+ found. Install it from https://www.python.org/downloads/windows/ (tick 'py launcher'), then re-run." }
}
$PyLabel = if ($PyArgs.Count -gt 0) { (& py @PyArgs --version 2>&1 | Out-String).Trim() } else { (& python --version 2>&1 | Out-String).Trim() }
Write-Host "Python: $PyLabel"

# --- Backend venv + deps -------------------------------------------------------
$VenvPy = Join-Path $Backend ".venv\Scripts\python.exe"
if (-not (Test-Path $VenvPy)) {
  Write-Host "Creating backend\.venv ..."
  if ($PyArgs.Count -gt 0) { & py @PyArgs -m venv (Join-Path $Backend ".venv") }
  else { & python -m venv (Join-Path $Backend ".venv") }
  if ($LASTEXITCODE -ne 0) { throw "venv creation failed." }
}
Write-Host "Installing backend dependencies (no-op if current) ..."
& $VenvPy -m pip install --disable-pip-version-check -r (Join-Path $Backend "requirements.txt") | Select-Object -Last 3
if ($LASTEXITCODE -ne 0) { throw "pip install failed - see output above." }

if (-not (Test-Path (Join-Path $Backend ".env"))) {
  Copy-Item (Join-Path $Backend ".env.example") (Join-Path $Backend ".env")
  Write-Host "Created backend\.env from .env.example (local defaults, no cloud key)."
}
Write-Host "Running migrations ..."
& $VenvPy (Join-Path $Backend "manage.py") migrate --noinput | Select-Object -Last 3
if ($LASTEXITCODE -ne 0) { throw "manage.py migrate failed - see above. Working directory must allow manage.py to import config (run from repo root is fine; script passes full path)." }

# --- Ollama check (warn only; OCR works without it) ---------------------------
try {
  $tags = Invoke-RestMethod -Uri "http://127.0.0.1:11434/api/tags" -TimeoutSec 4
  $names = ($tags.models | ForEach-Object { $_.name }) -join ", "
  Write-Host "Ollama: running. Models: $names" -ForegroundColor Green
} catch {
  Write-Host "Ollama: NOT reachable at http://127.0.0.1:11434 - OCR will still work, but LLM tools and the vision fallback need it. Start the Ollama app, then optionally re-run." -ForegroundColor Yellow
}

# --- Backend -------------------------------------------------------------------
if (Test-PortFree 8000) {
  Write-Host "Starting backend on http://127.0.0.1:8000 ..."
  $out = Join-Path $Logs "backend.out.log"; $err = Join-Path $Logs "backend.err.log"
  Start-Process -FilePath $VenvPy -ArgumentList @("-m", "uvicorn", "config.asgi:application", "--host", "127.0.0.1", "--port", "8000") `
    -WorkingDirectory $Backend -RedirectStandardOutput $out -RedirectStandardError $err -NoNewWindow
  if (-not (Wait-Http "http://127.0.0.1:8000/api/health")) {
    throw "Backend did not come up within 90s. See logs\backend.err.log"
  }
  Write-Host "Backend healthy." -ForegroundColor Green
} else { Write-Host "Port 8000 already in use - assuming backend is running." -ForegroundColor Yellow }

# --- Frontend ------------------------------------------------------------------
if (-not (Test-Path (Join-Path $Frontend "node_modules"))) {
  Write-Host "Installing frontend dependencies (first run only) ..."
  Push-Location $Frontend; npm install; $code = $LASTEXITCODE; Pop-Location
  if ($code -ne 0) { throw "npm install failed." }
}
if (-not (Test-Path (Join-Path $Frontend ".env.local"))) {
  Copy-Item (Join-Path $Frontend ".env.local.example") (Join-Path $Frontend ".env.local")
}
if (Test-PortFree 3000) {
  Write-Host "Starting frontend on http://localhost:3000 ..."
  $out = Join-Path $Logs "frontend.out.log"; $err = Join-Path $Logs "frontend.err.log"
  $npm = (Get-Command npm.cmd -ErrorAction SilentlyContinue).Source
  if (-not $npm) { $npm = "npm" }
  Start-Process -FilePath $npm -ArgumentList @("run", "dev") -WorkingDirectory $Frontend `
    -RedirectStandardOutput $out -RedirectStandardError $err -NoNewWindow
  if (-not (Wait-Http "http://localhost:3000" 120)) {
    throw "Frontend did not come up within 120s. See logs\frontend.err.log"
  }
  Write-Host "Frontend ready." -ForegroundColor Green
} else { Write-Host "Port 3000 already in use - assuming frontend is running." -ForegroundColor Yellow }

Write-Host ""
Write-Host "App:      http://localhost:3000" -ForegroundColor Cyan
Write-Host "API docs: http://localhost:8000/api/docs"
Write-Host "Logs:     $Logs"
Write-Host "Stop all: .\stop.ps1"
Start-Process "http://localhost:3000"




