@echo off
REM ===============================================================================
REM  VICECLIP STUDIO — Fast Production Launcher
REM  Injects WinGet FFmpeg + Node, clears stale ports, starts FastAPI (:8000) &
REM  production Next.js (:3000), waits for /api/health, then opens browser.
REM ===============================================================================

title VICECLIP STUDIO — Launcher
cd /d "%~dp0"

echo.
echo   ================================================================
echo     VICECLIP STUDIO — STARTING WORKSTATION
echo   ================================================================
echo.

REM -- 1. Inject WinGet FFmpeg & Node if missing from current PATH --------------
where ffmpeg >nul 2>&1
if %errorlevel% neq 0 (
    for /d %%i in ("%LOCALAPPDATA%\Microsoft\WinGet\Packages\Gyan.FFmpeg*") do (
        for /d %%j in ("%%i\ffmpeg-*") do (
            if exist "%%j\bin\ffmpeg.exe" (
                set "PATH=%%j\bin;%PATH%"
                echo   [OK] Injected FFmpeg: %%j\bin
            )
        )
    )
)
where node >nul 2>&1
if %errorlevel% neq 0 (
    if exist "C:\Program Files\nodejs\node.exe" set "PATH=C:\Program Files\nodejs;%PATH%"
)

REM -- 2. Ensure .venv exists (offer 1-click setup if missing) -----------------
if not exist ".venv\Scripts\python.exe" (
    echo   [WARN] First-time setup required (.venv not found). Running setup.ps1...
    powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0setup.ps1"
    if %errorlevel% neq 0 (
        pause
        exit /b %errorlevel%
    )
)

REM -- 3. Check if ViceClip Studio is already running (never blindly kill foreign apps) --
powershell.exe -NoProfile -Command "try { $r = Invoke-RestMethod -Uri 'http://127.0.0.1:8000/api/health' -TimeoutSec 2; if ($r.app -eq 'VICECLIP STUDIO') { exit 10 } } catch {}; $conn = Get-NetTCPConnection -LocalPort 8000 -State Listen -ErrorAction SilentlyContinue; if ($conn) { exit 20 }; exit 0"
if %errorlevel% equ 10 (
    echo   [OK] ViceClip Studio is already running at http://127.0.0.1:8000
    start "" "http://127.0.0.1:8000"
    exit /b 0
)
if %errorlevel% equ 20 (
    echo   [ERROR] Port 8000 is already occupied by another application.
    echo   Close the other app on port 8000 and retry.
    pause
    exit /b 1
)

REM -- 4. Launch FastAPI Backend (safe path quoting for spaces) ----------------
echo   Starting FastAPI Backend on http://127.0.0.1:8000 ...
set "ROOT_DIR=%~dp0"
if "%ROOT_DIR:~-1%"=="\" set "ROOT_DIR=%ROOT_DIR:~0,-1%"
start "VICECLIP STUDIO — Backend (FastAPI)" cmd /k pushd "%ROOT_DIR%" ^& set PYTHONPATH=backend ^& .venv\Scripts\python.exe -m uvicorn app.main:app --app-dir backend --host 127.0.0.1 --port 8000

REM -- 5. Choose Single-Port Prebuilt UI (:8000) vs Source Frontend (:3000) ----
set "OPEN_URL=http://127.0.0.1:8000"
if exist "backend\webui\index.html" (
    echo   [OK] Prebuilt Web UI detected — single-port mode on http://127.0.0.1:8000
) else if exist "frontend\out\index.html" (
    echo   [OK] Exported Web UI detected — single-port mode on http://127.0.0.1:8000
) else if exist "frontend\package.json" (
    set "OPEN_URL=http://localhost:3000"
    if not exist "frontend\.next\BUILD_ID" (
        echo   Building Next.js production bundle (first run)...
        call npm --prefix frontend run build
    )
    if exist "frontend\.next\BUILD_ID" (
        echo   Starting Next.js Studio ^(production^) on http://127.0.0.1:3000 ...
        start "VICECLIP STUDIO — Frontend (Next.js)" cmd /k pushd "%ROOT_DIR%\frontend" ^& npm run start
    ) else (
        echo   Starting Next.js Studio ^(dev fallback^) on http://127.0.0.1:3000 ...
        start "VICECLIP STUDIO — Frontend (Next.js)" cmd /k pushd "%ROOT_DIR%\frontend" ^& npm run dev
    )
)

REM -- 6. Wait for Backend /api/health before opening browser ------------------
echo   Waiting for backend readiness...
powershell.exe -NoProfile -Command "for ($i=0; $i -lt 25; $i++) { try { $r = Invoke-WebRequest -UseBasicParsing -Uri 'http://127.0.0.1:8000/api/health' -TimeoutSec 2; if ($r.StatusCode -eq 200) { exit 0 } } catch {}; Start-Sleep -Seconds 1 }"

echo   Opening VICECLIP STUDIO at %OPEN_URL% ...
start "" "%OPEN_URL%"

echo.
echo   ================================================================
echo     VICECLIP STUDIO IS LIVE!
echo       * Web Studio : %OPEN_URL%
echo       * Backend API: http://127.0.0.1:8000
echo   ================================================================
echo.
