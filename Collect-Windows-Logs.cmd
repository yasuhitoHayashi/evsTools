@echo off
setlocal
chcp 65001 >nul
powershell.exe -NoLogo -NoProfile -ExecutionPolicy Bypass -File "%~dp0windows\collect-logs.ps1"
set "EVS_EXIT=%ERRORLEVEL%"
pause
exit /b %EVS_EXIT%
