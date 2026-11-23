@echo off
setlocal
set "LIVE_NODE=node"
where node >nul 2>nul
if errorlevel 1 set "LIVE_NODE=E:\NOVALINTIS\Integration\CompanyOnboarding\tools\node-v22.23.5-win-x64\node.exe"
if defined TENDERCRAWL_NODE set "LIVE_NODE=%TENDERCRAWL_NODE%\node.exe"
if not defined TENDERCRAWL_PYTHON (
  if exist "%~dp0.venv\Scripts\python.exe" (
    set "TENDERCRAWL_PYTHON=%~dp0.venv\Scripts\python.exe"
  ) else if exist "E:\NOVALINTIS\Integration\CompanyOnboarding\TenderCrawl\.venv\Scripts\python.exe" (
    set "TENDERCRAWL_PYTHON=E:\NOVALINTIS\Integration\CompanyOnboarding\TenderCrawl\.venv\Scripts\python.exe"
  ) else (
    set "TENDERCRAWL_PYTHON=python"
  )
)
if not defined TENDERCRAWL_GAIL_PYTHON (
  if exist "%~dp0runtime\gail-env\Scripts\python.exe" (
    set "TENDERCRAWL_GAIL_PYTHON=%~dp0runtime\gail-env\Scripts\python.exe"
  ) else if exist "E:\NOVALINTIS\TenderCrawl-PDF-Reports-20261121\runtime\gail-env\Scripts\python.exe" (
    set "TENDERCRAWL_GAIL_PYTHON=E:\NOVALINTIS\TenderCrawl-PDF-Reports-20261121\runtime\gail-env\Scripts\python.exe"
  ) else (
    set "TENDERCRAWL_GAIL_PYTHON=%TENDERCRAWL_PYTHON%"
  )
)
if not defined PLAYWRIGHT_BROWSERS_PATH set "PLAYWRIGHT_BROWSERS_PATH=E:\NOVALINTIS\Integration\CompanyOnboarding\runtime\browsers"
set "PYTHONIOENCODING=utf-8"
set "PYTHONDONTWRITEBYTECODE=1"
"%TENDERCRAWL_PYTHON%" -B -c "import playwright.sync_api"
if errorlevel 1 (
  echo GeM Python is missing Playwright. Set TENDERCRAWL_PYTHON to a compatible local environment.
  exit /b 1
)
"%TENDERCRAWL_GAIL_PYTHON%" -B -c "import requests, bs4, lxml, fitz, pytesseract"
if errorlevel 1 (
  echo GAIL Python is unavailable or missing dependencies. Install runtime\gail-requirements.txt into runtime\gail-env, or set TENDERCRAWL_GAIL_PYTHON.
  exit /b 1
)
set "TENDERCRAWL_ROOT=%~dp0"
set "TENDERCRAWL_GAIL_ROOT=%~dp0external\Gail_crawler2"
rem Clear any inherited smoke-test caps before bootstrapping or launching.
set "TENDERCRAWL_GAIL_MAX_PAGES="
set "TENDERCRAWL_GAIL_MAX_TENDERS="
set "TENDERCRAWL_GAIL_MAX_PDFS="
set "TENDERCRAWL_MODE=live"
"%TENDERCRAWL_PYTHON%" -B "%~dp0runtime\prepare_live.py"
if errorlevel 1 exit /b 1
if not defined PORT set "PORT=8798"
echo Live local application: http://127.0.0.1:%PORT%
echo GeM limits are in scheduler_config.json. GAIL uses original uncapped defaults.
echo Inherited TENDERCRAWL_GAIL_MAX_* test overrides are cleared in this launcher.
echo No recurring scheduler is started. Press Ctrl+C to stop the website.
if not exist "%~dp0frontend\node_modules\tsx\dist\cli.mjs" (
  echo Missing frontend npm dependencies. Run npm ci inside frontend first.
  exit /b 1
)
if not exist "%~dp0frontend\dist\index.html" (
  echo Frontend build missing. Run npm run build inside frontend first.
  exit /b 1
)
pushd "%~dp0frontend"
"%LIVE_NODE%" node_modules\tsx\dist\cli.mjs server/index.ts --static
set "LIVE_EXIT=%ERRORLEVEL%"
popd
exit /b %LIVE_EXIT%
