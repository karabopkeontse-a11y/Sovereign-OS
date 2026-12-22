@echo off
setlocal
set "SO_ROOT=%~dp0"
powershell.exe -NoLogo -NoProfile -ExecutionPolicy Bypass -File "%SO_ROOT%scripts\Install-SOVEREIGNOS-Desktop.ps1"
if errorlevel 1 (
  echo.
  echo SovereignOS desktop setup did not complete. See the error above.
  pause
)
exit /b %ERRORLEVEL%
