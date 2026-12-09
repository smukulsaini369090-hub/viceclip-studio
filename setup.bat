@echo off
REM ===============================================================================
REM  VICECLIP STUDIO — Zero-Prereq 1-Click Windows Installer
REM  Automatically installs missing Python 3.12, Node.js LTS & FFmpeg via winget,
REM  initializes .venv (CUDA or CPU), builds production UI & creates Desktop shortcut.
REM ===============================================================================

title VICECLIP STUDIO — 1-Click Installer
cd /d "%~dp0"

echo.
echo   ================================================================
echo     VICECLIP STUDIO — UNIVERSAL 1-CLICK WINDOWS INSTALLER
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
echo       * Studio opens at http://localhost:3000
echo   ================================================================
echo.
pause
