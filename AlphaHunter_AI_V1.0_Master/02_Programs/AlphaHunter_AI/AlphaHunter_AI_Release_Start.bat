@echo off
setlocal

title AlphaHunter AI V1.4.0
set "APP_DIR=%~dp0"
set "APP_PORT=8766"
set "APP_URL=http://127.0.0.1:%APP_PORT%"

if not exist "%APP_DIR%scripts\run_web.py" (
    echo [ERROR] This launcher must remain in the AlphaHunter AI release folder.
    echo         Missing: %APP_DIR%scripts\run_web.py
    pause
    exit /b 1
)

cd /d "%APP_DIR%"

if exist ".venv\Scripts\python.exe" (
    set "PYTHON_EXE=%APP_DIR%.venv\Scripts\python.exe"
) else (
    where python.exe >nul 2>&1
    if errorlevel 1 (
        echo [ERROR] Python was not found. Install Python 3.11 or later.
        pause
        exit /b 1
    )
    set "PYTHON_EXE=python.exe"
)

if not exist "data\alphahunter.db" (
    echo Initializing the database...
    "%PYTHON_EXE%" scripts\init_db.py
    if errorlevel 1 goto :startup_error
)

if /I "%~1"=="--check" (
    echo AlphaHunter AI V1.4.0 release startup check: OK
    exit /b 0
)

echo Starting AlphaHunter AI V1.4.0...
echo URL: %APP_URL%
echo To stop the system, press Ctrl+C in this window.
echo.

start "" powershell.exe -NoProfile -WindowStyle Hidden -Command "Start-Sleep -Seconds 2; Start-Process '%APP_URL%'"
"%PYTHON_EXE%" scripts\run_web.py --port %APP_PORT%

if errorlevel 1 goto :startup_error
exit /b 0

:startup_error
echo.
echo [ERROR] AlphaHunter AI could not be started.
echo If dependencies are missing, run this command in the release folder:
echo python -m pip install -r requirements.txt
pause
exit /b 1
