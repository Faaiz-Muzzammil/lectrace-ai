# Starts the Lectrace API and web app in two windows.
# First run:  .\run.ps1 -Setup     (creates the Python environment and installs everything)
# After that: .\run.ps1

param([switch]$Setup)

$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $MyInvocation.MyCommand.Path
$backend = Join-Path $root "backend"
$frontend = Join-Path $root "frontend"
$python = Join-Path $backend ".venv\Scripts\python.exe"

if ($Setup -or -not (Test-Path $python)) {
    Write-Host "Setting up the Python environment..."
    Push-Location $backend
    if (-not (Test-Path ".venv")) { py -3.12 -m venv .venv }
    & $python -m pip install --upgrade pip --quiet
    & $python -m pip install -r requirements.txt
    Pop-Location
}
if ($Setup -or -not (Test-Path (Join-Path $frontend "node_modules"))) {
    Write-Host "Installing the web app's packages..."
    Push-Location $frontend
    npm install --no-audit --no-fund
    Pop-Location
}
if (-not (Test-Path (Join-Path $backend ".env"))) {
    Copy-Item (Join-Path $backend ".env.example") (Join-Path $backend ".env")
    Write-Host "Created backend\.env. Add your GEMINI_API_KEY there, then restart." -ForegroundColor Yellow
}

Start-Process powershell -WorkingDirectory $backend -ArgumentList "-NoExit", "-Command", "& '$python' -m lectrace"
Start-Process powershell -WorkingDirectory $frontend -ArgumentList "-NoExit", "-Command", "npm run dev"

Write-Host ""
Write-Host "API:     http://127.0.0.1:8000"
Write-Host "Web app: http://localhost:3000"
