$ErrorActionPreference = "Stop"
Set-Location (Split-Path -Parent $PSScriptRoot)
Write-Host "Setting up RELIANCE Edge Intelligence..." -ForegroundColor Cyan
$python = Get-Command py -ErrorAction SilentlyContinue
if (-not $python) { throw "Python Launcher 'py' not found. Install Python 3.12 x64 from python.org and enable Add Python to PATH." }
py -3.12 --version | Out-Null
if ($LASTEXITCODE -ne 0) { throw "Python 3.12 was not found. Install Python 3.12 x64; this project is tested for Python 3.12." }
if (-not (Test-Path ".venv\Scripts\python.exe")) {
  py -3.12 -m venv .venv
  if ($LASTEXITCODE -ne 0) { throw "Could not create the Python virtual environment." }
}
& ".venv\Scripts\python.exe" -m pip install --upgrade pip
if ($LASTEXITCODE -ne 0) { throw "Could not upgrade pip. Check your internet connection." }
& ".venv\Scripts\python.exe" -m pip install -r requirements.txt
if ($LASTEXITCODE -ne 0) { throw "Dependency installation failed. Read the pip error above and rerun setup_windows.bat." }
if (-not (Test-Path ".env")) { Copy-Item ".env.example" ".env" }
New-Item -ItemType Directory -Force -Path "data" | Out-Null
& ".venv\Scripts\python.exe" "scripts\run_tests.py"
if ($LASTEXITCODE -ne 0) { throw "Automated tests failed. Do not connect live data until the error is resolved." }
Write-Host "Setup complete. Next: run connect_upstox.bat" -ForegroundColor Green
