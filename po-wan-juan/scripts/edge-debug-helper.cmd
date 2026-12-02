@echo off
rem PoWanJuan v1.0.0 - Edge debug port helper (double-click entry; same params as the .ps1)
rem Usage: edge-debug-helper.cmd [-CheckOnly] [-Force] [-CreateShortcut] [-WhatIf] [-Port N]
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0edge-debug-helper.ps1" %*