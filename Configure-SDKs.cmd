@echo off
setlocal
chcp 65001 >nul
pushd "%~dp0"
powershell.exe -NoLogo -NoProfile -ExecutionPolicy Bypass -File "%~dp0windows\evstools.ps1" -Action Configure
set "EVS_EXIT=%ERRORLEVEL%"
popd
if not "%EVS_EXIT%"=="0" echo Setup or startup did not complete. See README-Windows.html.
pause
exit /b %EVS_EXIT%
