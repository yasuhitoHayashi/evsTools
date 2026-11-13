@echo off
setlocal
chcp 65001 >nul
pushd "%~dp0"
powershell.exe -NoLogo -NoProfile -STA -ExecutionPolicy Bypass -File "%~dp0windows\evstools.ps1" -Action Setup
set "EVS_EXIT=%ERRORLEVEL%"
popd
if "%EVS_EXIT%"=="3010" echo Restart Windows, then open Setup-Windows.cmd again.
if "%EVS_EXIT%"=="2" echo Camera software needs attention. See the setup window or logs.
if "%EVS_EXIT%"=="1" echo Setup did not complete. See .windows-local\logs\setup-latest.txt.
pause
exit /b %EVS_EXIT%
