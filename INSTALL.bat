@echo off
setlocal
cd /d "%~dp0"
echo ==========================================
echo  Knockout Tournament Manager - Installer
echo ==========================================
where py >nul 2>nul
if errorlevel 1 (
  echo Python 3.11 or newer was not found.
  echo Install it from https://www.python.org/downloads/
  echo Tick "Add Python to PATH" during installation.
  pause
  exit /b 1
)
if not exist ".venv\Scripts\python.exe" (
  py -3 -m venv .venv
  if errorlevel 1 (echo Could not create Python environment.& pause & exit /b 1)
)
".venv\Scripts\python.exe" -m pip install --upgrade pip
".venv\Scripts\python.exe" -m pip install -r requirements.txt
if errorlevel 1 (echo Package installation failed. Check your internet connection.& pause & exit /b 1)
if not exist ".env" (
  echo.
  for /f %%A in ('".venv\Scripts\python.exe" -c "import secrets; print(secrets.token_urlsafe(48))"') do set "APP_SECRET=%%A"
  >.env echo SECRET_KEY=%APP_SECRET%
  >>.env echo TOURNAMENT_NAME=Knockout Tournament Manager
)
echo.
echo Installation complete. Double-click RUN_SERVER.bat.
echo On a fresh database, the first server start prints the generated admin login once.
pause
