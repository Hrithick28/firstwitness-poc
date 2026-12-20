@echo off
setlocal
cd /d "%~dp0"
title FirstWitness PoC Server

echo ============================================================
echo  FirstWitness PoC - Post-Crash Intelligence ^& Coverage Map
echo ============================================================
echo.

REM Check Python availability
python --version >nul 2>&1
if errorlevel 1 (
    echo [ERROR] Python was not found in PATH. Please install Python 3.10+.
    pause
    exit /b 1
)

REM Seed demo incidents if database does not exist yet
if not exist "app\firstwitness_poc.db" (
    echo Seeding initial demo incidents...
    python -m scripts.seed_demo
)

REM Check if server is already running on port 8000
powershell -NoProfile -Command "try { $r = Invoke-WebRequest -UseBasicParsing -Uri 'http://127.0.0.1:8000/api/v1/health' -TimeoutSec 1; exit 0 } catch { exit 1 }"
if %errorlevel%==0 (
    echo Server is already running on http://127.0.0.1:8000
    start "" "http://127.0.0.1:8000"
    exit /b 0
)

echo Starting FirstWitness server on http://127.0.0.1:8000 ...
echo Keep this window open while using the UI. Press Ctrl+C to stop.
echo.

REM Open browser once health endpoint responds
start "" /b powershell -NoProfile -Command "for ($i=0; $i -lt 30; $i++) { try { $r = Invoke-WebRequest -UseBasicParsing -Uri 'http://127.0.0.1:8000/api/v1/health' -TimeoutSec 1; if ($r.StatusCode -eq 200) { Start-Process 'http://127.0.0.1:8000'; break } } catch {}; Start-Sleep -Milliseconds 400 }"

python -m uvicorn app.main:app --host 127.0.0.1 --port 8000 --reload
if errorlevel 1 (
    echo.
    echo [ERROR] Server failed to start. Check that dependencies are installed:
    echo         pip install -r requirements.txt
    pause
)
