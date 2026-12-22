@echo off
setlocal
set "SO_ROOT=%~dp0"
powershell.exe -NoLogo -NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File "%SO_ROOT%scripts\Start-SovereignOS.ps1"
exit /b %ERRORLEVEL%
