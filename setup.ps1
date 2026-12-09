<#
.SYNOPSIS
    VICECLIP STUDIO — Zero-Prereq 1-Click Universal Windows 10/11 Setup

.DESCRIPTION
    1. Auto-installs Python 3.12, Node.js LTS, and Gyan FFmpeg via winget if missing
    2. Creates isolated .venv virtual environment
    3. Auto-detects NVIDIA GPU -> PyTorch CUDA 12.4, or installs PyTorch CPU fallback
    4. Installs backend Python requirements & generates default SFX/music assets
    5. Builds production Next.js frontend bundle (fast startup via start.bat)
    6. Configures .env (setting Whisper CPU mode automatically on non-NVIDIA laptops)
    7. Creates a Desktop shortcut ("ViceClip Studio.lnk") for 1-click launch
#>

$ErrorActionPreference = "Stop"

$ProjectRoot = $PSScriptRoot
if (-not $ProjectRoot) { $ProjectRoot = (Get-Location).Path }
Set-Location $ProjectRoot

function Write-Step {
    param([string]$Message)
    Write-Host ""
    Write-Host "====================================================================" -ForegroundColor DarkCyan
    Write-Host "  $Message" -ForegroundColor Cyan
    Write-Host "====================================================================" -ForegroundColor DarkCyan
}

function Write-Ok   { param([string]$Message) Write-Host "  [OK] $Message" -ForegroundColor Green }
function Write-Warn { param([string]$Message) Write-Host "  [WARN] $Message" -ForegroundColor Yellow }
function Write-Fail { param([string]$Message) Write-Host "  [FAIL] $Message" -ForegroundColor Red }

function Refresh-SessionPath {
    $machinePath = [Environment]::GetEnvironmentVariable("PATH", "Machine")
    $userPath = [Environment]::GetEnvironmentVariable("PATH", "User")
    $combined = @($machinePath, $userPath) -join ";"
    if ($combined) {
        $env:PATH = $combined
    }
}

function Install-WingetPackage {
    param([string]$PackageId, [string]$DisplayName)
    $winget = Get-Command winget -ErrorAction SilentlyContinue
    if (-not $winget) {
        return $false
    }
    Write-Host "  Installing $DisplayName automatically via Windows winget..." -ForegroundColor Yellow
    & winget install -e --id $PackageId --accept-package-agreements --accept-source-agreements --silent
    Refresh-SessionPath
    return ($LASTEXITCODE -eq 0)
}

Write-Host ""
Write-Host "  VICECLIP STUDIO — Universal Windows 10/11 1-Click Setup" -ForegroundColor Magenta
Write-Host ""

# -- 1. PYTHON CHECK & AUTO-INSTALL ------------------------------------------
Write-Step "1/8  Checking / Installing Python 3.11+"

function Find-PythonCmd {
    $candidates = @(
        (Join-Path $env:LOCALAPPDATA "Programs\Python\Python312\python.exe"),
        (Join-Path $env:LOCALAPPDATA "Programs\Python\Python311\python.exe"),
        "C:\Program Files\Python312\python.exe",
        "C:\Program Files\Python311\python.exe",
        "python",
        "python3",
        "py -3"
    )
    foreach ($candidate in $candidates) {
        try {
            $parts = $candidate.Split(" ")
            $cmdName = $parts[0]
            if ($cmdName.Contains("\") -and -not (Test-Path $cmdName)) { continue }
            $resolved = Get-Command $cmdName -ErrorAction SilentlyContinue
            if ($resolved -and $resolved.Source -like "*WindowsApps*") { continue }
            $cmdArgs = if ($parts.Length -gt 1) { $parts[1..($parts.Length - 1)] } else { @() }
            $ver = & $cmdName @cmdArgs --version 2>&1
            if ($LASTEXITCODE -eq 0 -and $ver -match "Python 3\.(\d+)" -and [int]$Matches[1] -ge 11) {
                return @{ Cmd = $candidate; Version = $ver }
            }
        } catch { }
    }
    return $null
}

$pyInfo = Find-PythonCmd
if (-not $pyInfo) {
    [void](Install-WingetPackage -PackageId "Python.Python.3.12" -DisplayName "Python 3.12")
    $pyInfo = Find-PythonCmd
    if (-not $pyInfo) {
        $py312 = Join-Path $env:LOCALAPPDATA "Programs\Python\Python312\python.exe"
        if (Test-Path $py312) {
            $pyInfo = @{ Cmd = $py312; Version = (& $py312 --version 2>&1) }
        }
    }
}

if (-not $pyInfo) {
    Write-Fail "Python 3.11+ could not be installed automatically. Install from https://www.python.org/downloads/ (check 'Add to PATH')."
    exit 1
}
$PythonCmd = $pyInfo.Cmd
Write-Ok "Using Python: $($pyInfo.Version) ($PythonCmd)"

# -- 2. NODE.JS CHECK & AUTO-INSTALL -----------------------------------------
Write-Step "2/8  Checking / Installing Node.js LTS"

$nodeCmd = Get-Command node -ErrorAction SilentlyContinue
if (-not $nodeCmd) {
    [void](Install-WingetPackage -PackageId "OpenJS.NodeJS.LTS" -DisplayName "Node.js LTS")
    $nodeCmd = Get-Command node -ErrorAction SilentlyContinue
    if (-not $nodeCmd -and (Test-Path "C:\Program Files\nodejs\node.exe")) {
        $env:PATH = "C:\Program Files\nodejs;" + $env:PATH
        $nodeCmd = Get-Command node -ErrorAction SilentlyContinue
    }
}
if (-not $nodeCmd) {
    Write-Fail "Node.js v18+ is required (also powers yt-dlp YouTube JS extraction). Install from https://nodejs.org/"
    exit 1
}
Write-Ok "Node.js detected: $(& node --version)"

# -- 3. VIRTUAL ENVIRONMENT ---------------------------------------------------
Write-Step "3/8  Configuring Python Virtual Environment (.venv)"

$VenvDir = Join-Path $ProjectRoot ".venv"
$VenvPython = Join-Path $VenvDir "Scripts\python.exe"
$VenvPip = Join-Path $VenvDir "Scripts\pip.exe"

if (Test-Path $VenvPython) {
    Write-Ok "Existing .venv detected at $VenvDir"
} else {
    Write-Host "  Creating isolated virtual environment..." -ForegroundColor Gray
    if ($PythonCmd.Contains(" ") -and -not (Test-Path $PythonCmd)) {
        $parts = $PythonCmd.Split(" ")
        & $parts[0] @($parts[1..($parts.Length - 1)]) -m venv $VenvDir
    } else {
        & $PythonCmd -m venv $VenvDir
    }
    if (-not (Test-Path $VenvPython)) {
        Write-Fail "Failed to initialize .venv"
        exit 1
    }
    Write-Ok "Created .venv"
}

& $VenvPython -m pip install --upgrade pip setuptools wheel --quiet

# -- 4. PYTORCH CUDA / CPU DETECTION ------------------------------------------
Write-Step "4/8  Hardware Detection & PyTorch Installation"

$hasNvidia = $false
try {
    $gpuCheck = & nvidia-smi --query-gpu=name,memory.total --format=csv,noheader 2>&1
    if ($LASTEXITCODE -eq 0 -and $gpuCheck) {
        $hasNvidia = $true
        Write-Ok "NVIDIA GPU Detected: $gpuCheck"
    }
} catch { }

$torchReady = $false
try {
    $tCheck = & $VenvPython -c "import torch; print(torch.__version__, torch.cuda.is_available())" 2>&1
    if ($LASTEXITCODE -eq 0 -and ($tCheck -match "True" -or -not $hasNvidia)) {
        $torchReady = $true
        Write-Ok "PyTorch ready ($tCheck)"
    }
} catch { }

if (-not $torchReady) {
    if ($hasNvidia) {
        Write-Host "  Installing PyTorch with CUDA 12.4..." -ForegroundColor Gray
        & $VenvPip install torch torchvision torchaudio --index-url https://download.pytorch.org/whl/cu124
    } else {
        Write-Warn "No NVIDIA GPU detected — installing PyTorch CPU runtime (libx264 + Whisper CPU)."
        & $VenvPip install torch torchvision torchaudio
    }
    if ($LASTEXITCODE -ne 0) {
        Write-Fail "PyTorch installation failed (exit $LASTEXITCODE)."
        exit $LASTEXITCODE
    }
}

# -- 5. BACKEND REQUIREMENTS --------------------------------------------------
Write-Step "5/8  Installing Backend Python Dependencies"

$reqFile = Join-Path $ProjectRoot "backend\requirements.txt"
if (-not (Test-Path $reqFile)) {
    Write-Fail "backend\requirements.txt not found!"
    exit 1
}
& $VenvPip install -r $reqFile
if ($LASTEXITCODE -ne 0) {
    Write-Fail "Backend Python package installation failed (exit $LASTEXITCODE)."
    exit $LASTEXITCODE
}
Write-Ok "Backend dependencies installed"

# -- 6. FFMPEG CHECK & AUTO-INSTALL -------------------------------------------
Write-Step "6/8  Checking / Installing FFmpeg"

function Find-FFmpegBin {
    $ff = Get-Command ffmpeg -ErrorAction SilentlyContinue
    if ($ff) { return $ff.Source }
    $wingetDir = Join-Path $env:LOCALAPPDATA "Microsoft\WinGet\Packages"
    if (Test-Path $wingetDir) {
        $cand = Get-ChildItem -Path $wingetDir -Filter "ffmpeg.exe" -Recurse -ErrorAction SilentlyContinue | Select-Object -First 1
        if ($cand) { return $cand.FullName }
    }
    return $null
}

$ffPath = Find-FFmpegBin
if (-not $ffPath) {
    [void](Install-WingetPackage -PackageId "Gyan.FFmpeg" -DisplayName "FFmpeg (Gyan build)")
    $ffPath = Find-FFmpegBin
}
if ($ffPath) {
    Write-Ok "FFmpeg ready: $ffPath"
} else {
    Write-Warn "FFmpeg auto-install skipped. Install anytime with: winget install Gyan.FFmpeg"
}

# -- 7. AUDIO ASSETS & .ENV CONFIGURATION -------------------------------------
Write-Step "7/8  Generating Assets & Environment Config"

$assetScript = Join-Path $ProjectRoot "backend\scripts\generate_default_assets.py"
if (Test-Path $assetScript) {
    $env:PYTHONPATH = "backend"
    & $VenvPython $assetScript
    Write-Ok "Default audio assets ready in assets/"
}

$envFile = Join-Path $ProjectRoot ".env"
$envExample = Join-Path $ProjectRoot ".env.example"
if (-not (Test-Path $envFile) -and (Test-Path $envExample)) {
    $envText = Get-Content -Path $envExample -Raw -Encoding UTF8
    if (-not $hasNvidia) {
        $envText = $envText -replace "WHISPER_DEVICE=cuda", "WHISPER_DEVICE=cpu"
        $envText = $envText -replace "WHISPER_COMPUTE_TYPE=int8_float16", "WHISPER_COMPUTE_TYPE=int8"
        Write-Ok "Configured .env for CPU-only laptop compatibility"
    }
    [System.IO.File]::WriteAllText($envFile, $envText, (New-Object System.Text.UTF8Encoding($false)))
    Write-Ok "Initialized .env from .env.example"
}

# -- 8. FRONTEND INSTALL, PRODUCTION BUILD & DESKTOP SHORTCUT -----------------
Write-Step "8/8  Building Production UI & Creating Desktop Shortcut"

$frontendDir = Join-Path $ProjectRoot "frontend"
if (Test-Path (Join-Path $frontendDir "package.json")) {
    Push-Location $frontendDir
    try {
        if (Test-Path "package-lock.json") {
            npm ci
        } else {
            npm install
        }
        if ($LASTEXITCODE -ne 0) {
            Write-Fail "Frontend npm install failed (exit $LASTEXITCODE)."
            exit $LASTEXITCODE
        }
        npm run build
        if ($LASTEXITCODE -ne 0) {
            Write-Fail "Frontend production build failed (exit $LASTEXITCODE)."
            exit $LASTEXITCODE
        }
    } finally {
        Pop-Location
    }
    Write-Ok "Production Next.js UI built successfully"
}

try {
    $desktop = [Environment]::GetFolderPath("Desktop")
    if ($desktop -and (Test-Path $desktop)) {
        $launcherExe = Join-Path $ProjectRoot "ViceClipStudio.exe"
        $targetLnk = if (Test-Path $launcherExe) { $launcherExe } else { Join-Path $ProjectRoot "start.bat" }
        $icoPath = Join-Path $ProjectRoot "installer\viceclip.ico"
        $wsh = New-Object -ComObject WScript.Shell
        $lnk = $wsh.CreateShortcut((Join-Path $desktop "ViceClip Studio.lnk"))
        $lnk.TargetPath = $targetLnk
        $lnk.WorkingDirectory = $ProjectRoot
        $lnk.Description = "Launch ViceClip Studio AI Shorts Workstation"
        if (Test-Path $icoPath) { $lnk.IconLocation = "$icoPath,0" }
        $lnk.Save()
        Write-Ok "Created Desktop shortcut: ViceClip Studio.lnk"
    }
} catch {
    Write-Warn "Could not create Desktop shortcut (launch anytime using start.bat)."
}

Write-Host ""
Write-Host "====================================================================" -ForegroundColor Green
Write-Host "  [OK] VICECLIP STUDIO READY! Double-click 'start.bat' to launch." -ForegroundColor Green
Write-Host "====================================================================" -ForegroundColor Green
