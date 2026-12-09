@echo off
REM ===============================================================================
REM  VICECLIP STUDIO — Simple 1-Click Windows Installer
REM  Automatically checks/installs Python 3.12 & FFmpeg via winget, sets up
REM  .venv (NVIDIA CUDA or CPU fallback), prepares UI & creates Desktop shortcut.
REM ===============================================================================

title VICECLIP STUDIO — 1-Click Installer
cd /d "%~dp0"

echo.
echo   ================================================================
echo     VICECLIP STUDIO — 1-CLICK WINDOWS INSTALLER
echo   ================================================================
echo.
echo   Starting automated setup (will auto-install missing tools)...
echo.

powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0setup.ps1"
if %errorlevel% neq 0 (
    echo.
    echo   [ERROR] Setup encountered an issue. Review the message above.
    pause
    exit /b %errorlevel%
)

echo.
echo   ================================================================
echo     SETUP COMPLETE! Launching is now 1 click:
echo       * Double-click "ViceClip Studio" on your Desktop (or start.bat)
echo       * Studio opens automatically in your browser
echo   ================================================================
echo.
pause
