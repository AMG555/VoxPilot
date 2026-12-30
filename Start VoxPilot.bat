@echo off
setlocal
cd /d "%~dp0"
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0scripts\start.ps1" %*
if errorlevel 1 (
  echo.
  echo [VoxPilot] VoxPilot could not start. Run "Install VoxPilot.bat" first, or read the error above.
  pause
  exit /b 1
)
