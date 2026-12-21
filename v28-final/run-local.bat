@echo off
title Wi-Fi Check ^& Fix - Local Server
cd /d "%~dp0"
echo ============================================================
echo   Wi-Fi Check ^& Fix - Local Edition
echo   Starting a small local web server on this PC...
echo ============================================================
echo.

set "PYCMD="
python --version >nul 2>nul
if %ERRORLEVEL%==0 set "PYCMD=python"
if not defined PYCMD (
  py --version >nul 2>nul
  if %ERRORLEVEL%==0 set "PYCMD=py"
)

if not defined PYCMD (
  echo   Python was not found on this PC.
  echo.
  echo   Fix it in 2 minutes:
  echo     1. Open https://www.python.org/downloads/
  echo     2. Download and install Python 3.
  echo        IMPORTANT: tick "Add python.exe to PATH" during install.
  echo     3. Double-click this file again.
  echo.
  echo   Alternative: any static server works - for example, if you
  echo   have Node.js, run:  npx serve -l 8080
  echo   then open http://localhost:8080 in your browser.
  echo.
  pause
  exit /b 1
)

echo   Using %PYCMD% - server starting at http://localhost:8080
echo   Your browser will open in a moment.
echo.
echo   IMPORTANT: use the http://localhost:8080 page that opens.
echo   Do NOT double-click index.html - opening the file directly
echo   can stop the hero video from playing.
echo.
echo   Keep this window open while you use the site.
echo   Press Ctrl+C here (or close this window) to stop the server.
echo.

start "" http://localhost:8080
if exist "%~dp0server.py" (
  %PYCMD% "%~dp0server.py" 8080
) else (
  %PYCMD% -m http.server 8080
)

echo.
echo   Server stopped. You can close this window.
pause
