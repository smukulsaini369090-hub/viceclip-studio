<#
.SYNOPSIS
    VICECLIP STUDIO - Simple 1-Click Windows 10/11 Setup

.DESCRIPTION
    1. Ensures Python 3.11+ & .venv virtual environment (auto-installs via winget if missing)
    2. Detects NVIDIA GPU -> CUDA 12.4 PyTorch, or lightweight CPU runtime fallback
    3. Installs FFmpeg & lightweight Deno JS helper for YouTube extraction
    4. Uses prebuilt single-port Studio UI when bundled (zero Node.js build on user PC)
       or builds frontend/ if run from a raw source clone, then creates Desktop shortcut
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
Write-Host "  VICECLIP STUDIO - Universal Windows 10/11 1-Click Setup" -ForegroundColor Magenta
Write-Host ""

# -- 1. PYTHON & VIRTUAL ENVIRONMENT ------------------------------------------
Write-Step "1/4  Checking Python 3.11+ & Virtual Environment"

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
            if ($candidate.Contains("\")) {
                if (-not (Test-Path $candidate)) { continue }
                $cmdName = $candidate
                $cmdArgs = @()
            } else {
                $parts = $candidate.Split(" ")
                $cmdName = $parts[0]
                $resolved = Get-Command $cmdName -ErrorAction SilentlyContinue
                if (-not $resolved) { continue }
                if ($resolved.Source -like "*WindowsApps*") { continue }
                $cmdArgs = if ($parts.Length -gt 1) { $parts[1..($parts.Length - 1)] } else { @() }
            }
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

$hasPrebuiltUi = (Test-Path (Join-Path $ProjectRoot "backend\webui\index.html")) -or (Test-Path (Join-Path $ProjectRoot "frontend\out\index.html"))
if (-not $hasPrebuiltUi) {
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
        Write-Fail "Node.js v18+ is required to build UI from source. Install from https://nodejs.org/"
        exit 1
    }
    Write-Ok "Node.js detected: $(& node --version)"
}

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

# -- 2. HARDWARE DETECTION & AI ENGINE PACKAGES -------------------------------
Write-Step "2/4  Detecting GPU / VRAM & Installing Optimal AI Engine"

$hasNvidia = $false
$nvidiaVramMb = 0
$useCudaTorch = $false
try {
    $gpuCheck = & nvidia-smi --query-gpu=name,memory.total --format=csv,noheader,nounits 2>&1
    if ($LASTEXITCODE -eq 0 -and $gpuCheck) {
        $firstGpu = ($gpuCheck | Select-Object -First 1).ToString()
        $gpuParts = $firstGpu.Split(",")
        $gpuName = $gpuParts[0].Trim()
        if ($gpuParts.Length -ge 2) {
            [void][int]::TryParse($gpuParts[1].Trim(), [ref]$nvidiaVramMb)
        }
        $hasNvidia = $true
        if ($nvidiaVramMb -ge 4096) {
            $useCudaTorch = $true
            Write-Ok "NVIDIA GPU Detected ($gpuName, $nvidiaVramMb MB VRAM) -> CUDA 12.4 PyTorch"
        } else {
            Write-Warn "Compact NVIDIA GPU Detected ($gpuName, $nvidiaVramMb MB VRAM < 4 GB) -> lightweight CPU PyTorch (hardware video encoding stays active if supported)"
        }
    }
} catch { }

$torchReady = $false
try {
    $tCheck = & $VenvPython -c "import torch; print(torch.__version__, torch.cuda.is_available())" 2>&1
    if ($LASTEXITCODE -eq 0 -and ($tCheck -match "True" -or -not $useCudaTorch)) {
        $torchReady = $true
        Write-Ok "PyTorch ready ($tCheck)"
    }
} catch { }

if (-not $torchReady) {
    if ($useCudaTorch) {
        Write-Host "  Installing PyTorch with CUDA 12.4..." -ForegroundColor Gray
        & $VenvPip install torch torchvision torchaudio --index-url https://download.pytorch.org/whl/cu124
    } else {
        Write-Warn "Installing lightweight CPU-only PyTorch wheel (saves ~2.5 GB on Intel / AMD / 2GB GPU / CPU laptops)..."
        & $VenvPip install torch torchvision torchaudio --index-url https://download.pytorch.org/whl/cpu
    }
    if ($LASTEXITCODE -ne 0) {
        Write-Fail "PyTorch installation failed (exit $LASTEXITCODE)."
        exit $LASTEXITCODE
    }
}

Write-Host "  Installing backend Python packages (first install downloads ~1-2 GB)..." -ForegroundColor Gray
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

# -- 3. FFMPEG, YOUTUBE JS HELPER & CONFIG ------------------------------------
Write-Step "3/4  Checking FFmpeg & Generating Audio Assets"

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

$jsOk = (Get-Command node -ErrorAction SilentlyContinue) -or (Get-Command deno -ErrorAction SilentlyContinue)
if (-not $jsOk) {
    [void](Install-WingetPackage -PackageId "DenoLand.Deno" -DisplayName "Deno JS runtime (for yt-dlp)")
}

$aria2Ok = Get-Command aria2c -ErrorAction SilentlyContinue
if (-not $aria2Ok) {
    if (Install-WingetPackage -PackageId "aria2.aria2" -DisplayName "aria2 Multi-Connection Downloader (optional)") {
        Write-Ok "aria2 multi-connection downloader ready (16x parallel streams)"
    } else {
        Write-Warn "aria2 not installed (yt-dlp built-in 8x concurrent fragments remains active)."
    }
}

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
    if (-not $useCudaTorch) {
        $envText = $envText -replace "WHISPER_DEVICE=cuda", "WHISPER_DEVICE=cpu"
        $envText = $envText -replace "WHISPER_COMPUTE_TYPE=int8_float16", "WHISPER_COMPUTE_TYPE=int8"
        Write-Ok "Configured .env for CPU-safe Whisper compatibility"
    }
    [System.IO.File]::WriteAllText($envFile, $envText, (New-Object System.Text.UTF8Encoding($false)))
    Write-Ok "Initialized .env from .env.example"
}

# -- 4. STUDIO UI & DESKTOP SHORTCUT ------------------------------------------
Write-Step "4/4  Preparing Web Studio UI & Desktop Shortcut"

if ($hasPrebuiltUi) {
    Write-Ok "Prebuilt single-port Studio UI ready (skipping Node.js build)"
} else {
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
