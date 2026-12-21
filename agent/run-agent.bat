@echo off
title Wi-Fi Auto-Fix Agent
cd /d "%~dp0"
echo ============================================================
echo  Wi-Fi Auto-Fix Agent - fixes Wi-Fi on YOUR router only
echo ============================================================
echo.

rem --- Is an agent already running on port 8765? -------------------
rem Exit codes from the PowerShell probe: 10 = our agent answers,
rem 20 = port busy but not our agent, 0 = port free.
powershell -NoProfile -ExecutionPolicy Bypass -Command ^
  "try { $r = Invoke-RestMethod -Uri 'http://127.0.0.1:8765/status' -TimeoutSec 3; if ($r.agent -eq 'wifi-autofix-agent') { Write-Host ('Already running: agent v' + $r.version); exit 10 } else { exit 20 } } catch { try { $c = New-Object Net.Sockets.TcpClient; $c.Connect('127.0.0.1',8765); $c.Close(); exit 20 } catch { exit 0 } }"
if %errorlevel%==10 goto :already_running
if %errorlevel%==20 goto :port_busy
goto :find_python

:already_running
echo.
echo The agent is already running. Opening its dashboard...
echo To update to a newer version: close the OLD agent console
echo window first, then run this file again.
echo.
start "" "http://127.0.0.1:8765/"
pause
exit /b 0

:port_busy
echo.
echo Port 8765 is busy, but whatever is using it is not this agent
echo ^(or an old agent console is stuck^).
echo.
echo Please close any old agent console windows, then run this
echo file again. If it stays busy, restart the PC and try again.
echo.
pause
exit /b 1

:find_python
where python >nul 2>nul
if %errorlevel%==0 goto :have_python
where py >nul 2>nul
if %errorlevel%==0 goto :have_py

echo Python 3 was not found on this PC.
echo.
echo Please install it once (free, 2 minutes):
echo   1. Open https://www.python.org/downloads/
echo   2. Download Python 3 and run the installer
echo   3. IMPORTANT: tick "Add python.exe to PATH" on the first screen
echo   4. Then double-click this file again
echo.
pause
exit /b 1

:have_py
set "PYCMD=py -3"
goto :run

:have_python
set "PYCMD=python"

:run
%PYCMD% --version
echo Starting the agent... your browser will open the dashboard.
echo Keep this window open while you use it. Press Ctrl+C to stop.
echo.
%PYCMD% agent.py %*
echo.
echo Agent stopped.
pause
