@echo off
rem The daily scheduled task (docs/production.md, "The weekly run").
rem Task Scheduler runs this file once a day. The supervisor reads the newest
rem snapshot date from prod and runs the week only when it is due, so on six
rem days in seven this reads two dates and exits without spending anything.
rem Exit code 0 is all well; 1 means an alert was written to run_ledger.
setlocal
cd /d "%~dp0.."
set RISK_DB_TARGET=prod
set PYTHONUNBUFFERED=1
set PYTHONIOENCODING=utf-8
if not exist "backend\data\logs" mkdir "backend\data\logs"
for /f %%i in ('powershell -NoProfile -Command "Get-Date -Format yyyy-MM-dd"') do set TODAY=%%i
echo ===== %DATE% %TIME% run --once ===== >> "backend\data\logs\run-%TODAY%.log"
".venv\Scripts\python.exe" -m backend.main run --once >> "backend\data\logs\run-%TODAY%.log" 2>&1
set RC=%ERRORLEVEL%
echo ===== exit %RC% ===== >> "backend\data\logs\run-%TODAY%.log"
exit /b %RC%
