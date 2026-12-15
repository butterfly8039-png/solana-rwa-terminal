@echo off
rem One-click demo recording for Windows: double-click this file.
rem Optional: drag your Phantom screen recording onto this file to splice it in.
cd /d "%~dp0..\.."
if "%~1"=="" (
  powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0record_demo.ps1"
) else (
  powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0record_demo.ps1" -WalletClip "%~1"
)
echo.
pause
