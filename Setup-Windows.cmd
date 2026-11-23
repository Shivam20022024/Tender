@echo off
cd /d "%~dp0"
py -3.12 -B scripts\bootstrap.py %*
if errorlevel 1 (
  echo Setup failed. Read the error above. Python 3.12 x64 is required.
  exit /b 1
)
