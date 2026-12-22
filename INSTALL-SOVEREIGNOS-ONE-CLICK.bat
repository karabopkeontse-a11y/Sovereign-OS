@echo off
setlocal
set "SO_ROOT=%~dp0"
powershell.exe -NoLogo -NoProfile -ExecutionPolicy Bypass -File "%SO_ROOT%scripts\Install-SovereignOS-OneClick.ps1"
if errorlevel 1 (
  echo.
  echo SovereignOS setup did not complete. Review the log path shown above.
  pause
)
exit /b %ERRORLEVEL%
