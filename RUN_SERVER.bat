
@echo off
setlocal
cd /d "%~dp0"

title Knockout Tournament Manager

if not exist ".venv\Scripts\waitress-serve.exe" (
    echo ERROR: Waitress not found. Run INSTALL.bat first.
    pause
    exit /b 1
)

echo Starting Knockout Tournament Manager...
echo.
echo http://127.0.0.1:5053
echo.

start "" http://127.0.0.1:5053

".venv\Scripts\waitress-serve.exe" --listen=127.0.0.1:5053 app:app

echo.
echo Server stopped.
pause
