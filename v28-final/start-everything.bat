@echo off
title Wi-Fi Check ^& Fix - Start Everything
cd /d "%~dp0"
echo ============================================================
echo   Wi-Fi Check ^& Fix - starting agent + website
echo ============================================================
echo.
echo [1/2] Starting the Auto-Fix Agent (router fixes)...
start "Wi-Fi Auto-Fix Agent" cmd /k "cd /d "%~dp0agent" && run-agent.bat"
echo       Agent window opened. If Windows asks, allow it.
echo       For router fixes the agent needs administrator rights:
echo       if a fix asks for it, close that window and run
echo       agent\run-agent.bat with "Run as administrator".
echo.
echo [2/2] Starting the website...
start "Wi-Fi Website" cmd /k "cd /d "%~dp0" && run-local.bat"
echo.
echo Both are starting. Your browser will open at:
echo     http://localhost:8080
echo.
echo First time? Do this once:
echo   1. Nothing to set up - the website connects to the agent
echo      directly and Auto-Fix unlocks by itself.
echo   2. Save your router login in the agent dashboard
echo      (http://127.0.0.1:8765 -^> Router login -^> Save on this PC)
echo   3. Scan ^& build plan -^> approve fixes one by one
echo.
echo Deploying the website on Netlify instead?
echo   Deploy this v28 folder, copy your site address, then in the
echo   agent dashboard -^> Allowed websites -^> add that address.
echo   Open your site - functions run directly, no codes.
echo.
echo Keep both black windows open while you use the site.
echo Close them to stop everything.
echo.
pause
