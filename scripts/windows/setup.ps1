# One-time setup on Windows PowerShell. Run from the project folder (the one that contains requirements.txt):
#     powershell -ExecutionPolicy Bypass -File .\scripts\windows\setup.ps1
# It creates .venv, installs the requirements, creates .env from .env.example, and runs the tests.
$ErrorActionPreference = "Stop"
if (-not (Test-Path .\requirements.txt)) {
    Write-Host "requirements.txt not found here. cd into the project folder first (run 'dir' to check)." -ForegroundColor Red
    exit 1
}
# Prefer Python 3.13/3.12 (psycopg wheels), then whatever 'python' is.
$py = $null
foreach ($v in "3.13", "3.12", "3.11") {
    try { & py "-$v" --version *> $null; if ($LASTEXITCODE -eq 0) { $py = @("py", "-$v"); break } } catch {}
}
if (-not $py) { $py = @("python") }
Write-Host "Using:" ($py -join " ")
if (-not (Test-Path .\.venv)) { & $py[0] $py[1..($py.Length)] -m venv .venv }
$venvPy = ".\.venv\Scripts\python.exe"
& $venvPy -m pip install --upgrade pip
& $venvPy -m pip install -r requirements.txt
if ($LASTEXITCODE -ne 0) {
    Write-Host "pip install failed. If the error mentions psycopg, install Python 3.13 from python.org and delete the .venv folder, then run this again." -ForegroundColor Yellow
    exit 1
}
if (-not (Test-Path .\.env)) { Copy-Item .env.example .env; Write-Host "Created .env (edit it to change the database URL)." }
& $venvPy -m pytest -q
