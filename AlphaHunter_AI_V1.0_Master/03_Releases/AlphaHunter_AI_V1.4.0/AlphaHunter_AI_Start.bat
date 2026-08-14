@echo off
setlocal

title AlphaHunter AI
set "APP_DIR=%~dp0"
if not exist "%APP_DIR%scripts\run_web.py" set "APP_DIR=D:\workspace_LK-Jsong\AlphaHunter_AI\AlphaHunter_AI_V1.0_Master\02_Programs\AlphaHunter_AI"
set "APP_PORT=8765"
set "APP_URL=http://127.0.0.1:%APP_PORT%"

if not exist "%APP_DIR%\scripts\run_web.py" (
    echo [ERROR] AlphaHunter AI startup file was not found.
    echo         %APP_DIR%\scripts\run_web.py
    pause
    exit /b 1
)

cd /d "%APP_DIR%"

rem moomoo-api writes its Python logs below APPDATA during import. Keep the
rem development runtime self-contained so startup also works in restricted
rem environments where the user's roaming profile is not writable.
set "APP_RUNTIME_DIR=%APP_DIR%\.runtime"
if not exist "%APP_RUNTIME_DIR%" mkdir "%APP_RUNTIME_DIR%"
if errorlevel 1 goto :startup_error
set "APPDATA=%APP_RUNTIME_DIR%"

if exist ".venv\Scripts\python.exe" (
    set "PYTHON_EXE=%APP_DIR%\.venv\Scripts\python.exe"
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
    echo AlphaHunter AI startup check: OK
    exit /b 0
)

echo Starting AlphaHunter AI...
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
echo If dependencies are missing, run this command in the project directory:
echo python -m pip install -r requirements.txt
pause
exit /b 1
