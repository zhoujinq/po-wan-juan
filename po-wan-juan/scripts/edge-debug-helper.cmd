@echo off
rem PoWanJuan v1.0.0 - Edge debug port helper (double-click entry; same params as the .ps1)
rem Usage: edge-debug-helper.cmd [-CheckOnly] [-Force] [-NoPause] [-CreateShortcut] [-WhatIf] [-Port N]
rem Round 4: wait for a key before exit so the window never flashes away.
rem Full log: %LOCALAPPDATA%\PoWanJuan\edge-debug-helper.log
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0edge-debug-helper.ps1" %*
set "RC=%ERRORLEVEL%"
echo.
echo Exit code %RC%. Full log: %LOCALAPPDATA%\PoWanJuan\edge-debug-helper.log
echo %* | findstr /I /C:"-NoPause" >nul
if errorlevel 1 pause
exit /b %RC%