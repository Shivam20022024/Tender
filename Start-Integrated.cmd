@echo off
setlocal
cd /d "%~dp0"
if not exist ".local\settings.json" (
  echo Missing .local\settings.json. See FINAL_INTEGRATION_README.md.
  exit /b 1
)
for /f "delims=" %%V in ('powershell -NoProfile -Command "(Get-Content -Raw .local/settings.json | ConvertFrom-Json).nodeFolder"') do set "NODE_FOLDER=%%V"
for /f "delims=" %%V in ('powershell -NoProfile -Command "(Get-Content -Raw .local/settings.json | ConvertFrom-Json).companyPython"') do set "COMPANY_PYTHON=%%V"
for /f "delims=" %%V in ('powershell -NoProfile -Command "(Get-Content -Raw .local/settings.json | ConvertFrom-Json).appPython"') do set "TENDERCRAWL_PYTHON=%%V"
for /f "delims=" %%V in ('powershell -NoProfile -Command "(Get-Content -Raw .local/settings.json | ConvertFrom-Json).gailPython"') do set "TENDERCRAWL_GAIL_PYTHON=%%V"
for /f "delims=" %%V in ('powershell -NoProfile -Command "(Get-Content -Raw .local/settings.json | ConvertFrom-Json).envFile"') do set "COMPANY_ENV_FILE=%%V"
for /f "delims=" %%V in ('powershell -NoProfile -Command "(Get-Content -Raw .local/settings.json | ConvertFrom-Json).tessdata"') do set "TESSDATA_PREFIX=%%V"
set "COMPANY_TESSDATA=%TESSDATA_PREFIX%"
set "PATH=%NODE_FOLDER%;%PATH%"
set "TENDERCRAWL_ROOT=%~dp0runtime\integration\app"
set "TENDERCRAWL_GAIL_ROOT=%~dp0Gail_crawler\Gail_crawler2"
set "TENDERCRAWL_MODE=live"
set "PYTHONUTF8=1"
set "PYTHONDONTWRITEBYTECODE=1"
set "HF_HUB_OFFLINE=1"
set "TRANSFORMERS_OFFLINE=1"
set "PLAYWRIGHT_BROWSERS_PATH=E:\NOVALINTIS\Integration\CompanyOnboarding\runtime\browsers"
if not defined PORT set "PORT=8792"
powershell -NoProfile -Command "if (Get-NetTCPConnection -State Listen -LocalPort %PORT% -ErrorAction SilentlyContinue) { exit 1 }"
if errorlevel 1 (
  echo Port %PORT% is already occupied. No service was stopped.
  exit /b 1
)
"%COMPANY_PYTHON%" -B prepare-integrated-runtime.py
if errorlevel 1 exit /b 1
cd frontend
if not exist node_modules call npm ci --no-audit --no-fund
if errorlevel 1 exit /b 1
call npm run build
if errorlevel 1 exit /b 1
echo Open http://127.0.0.1:%PORT%/profile
call npm start
