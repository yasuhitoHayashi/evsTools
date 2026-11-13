@echo off
setlocal
chcp 65001 >nul
powershell.exe -NoLogo -NoProfile -STA -ExecutionPolicy Bypass -File "%~dp0windows\install-vimba.ps1"
set "EVS_EXIT=%ERRORLEVEL%"
if "%EVS_EXIT%"=="3010" echo Restart Windows, then open Install-Vimba-Windows.cmd again.
pause
exit /b %EVS_EXIT%
