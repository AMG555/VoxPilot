@echo off
setlocal
set "VPX_ROOT=%~dp0"
if "%VPX_ROOT:~-1%"=="\" set "VPX_ROOT=%VPX_ROOT:~0,-1%"
if not exist "%VPX_ROOT%\scripts\uninstall.ps1" (
  echo [VoxPilot] scripts\uninstall.ps1 was not found next to this launcher.
  pause
  exit /b 1
)
set "VPX_TMP_SCRIPT=%TEMP%\voxpilot-uninstall-%RANDOM%%RANDOM%.ps1"
set "VPX_TMP_BAT=%TEMP%\voxpilot-uninstall-%RANDOM%%RANDOM%.bat"
copy /y "%VPX_ROOT%\scripts\uninstall.ps1" "%VPX_TMP_SCRIPT%" >nul
(
  echo @echo off
  echo powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%VPX_TMP_SCRIPT%" -SourceRoot "%VPX_ROOT%" %%*
  echo set "CODE=%%ERRORLEVEL%%"
  echo del "%VPX_TMP_SCRIPT%" ^>nul 2^>nul
  echo echo.
  echo if not defined VOXPILOT_UNINSTALL_NO_PAUSE pause
  echo ^(goto^) 2^>nul ^& del "%%~f0" ^& exit /b %%CODE%%
) > "%VPX_TMP_BAT%"
start "" cmd /c ""%VPX_TMP_BAT%" %*"
exit /b 0
