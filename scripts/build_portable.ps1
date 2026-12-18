<#
.SYNOPSIS
    Packages a clean redistributable ViceClip-Studio-Portable.zip in dist/
    excluding .venv, node_modules, .next, cache, output, .env, and .git.
#>

$ErrorActionPreference = "Stop"
$Root = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
$DistDir = Join-Path $Root "dist"
$ZipPath = Join-Path $DistDir "ViceClip-Studio-Portable.zip"
$StageDir = Join-Path ([System.IO.Path]::GetTempPath()) ("viceclip_pkg_" + [Guid]::NewGuid().ToString("N"))

New-Item -ItemType Directory -Force -Path $DistDir | Out-Null
New-Item -ItemType Directory -Force -Path $StageDir | Out-Null

$ExcludeDirs = @(
    ".git", ".venv", "venv", "node_modules", ".next", "cache", "output", "dist",
    "__pycache__", "models", ".agents", ".ruff_cache", ".pytest_cache", "frontend\out"
)
$ExcludeFiles = @(
    ".env", ".env.*", "*.mp4", "*.m4a", "*.wav", "*.db", "*.db-shm", "*.db-wal",
    "*cookies*.txt", "cookies.txt", "*.onnx", "*.bin", "*.pt", "*.pth", "*.safetensors",
    "*.key", "*.pem", "*.p12", "*.log", "tsconfig.tsbuildinfo"
)

try {
    $roboArgs = @(
        $Root, $StageDir, "/E", "/NFL", "/NDL", "/NJH", "/NJS", "/NC", "/NS", "/XD"
    ) + $ExcludeDirs + @("/XF") + $ExcludeFiles

    & robocopy @roboArgs | Out-Null
    # Robocopy exit codes 0..7 are non-error success codes
    if ($LASTEXITCODE -ge 8) {
        throw "robocopy failed with exit code $LASTEXITCODE"
    }

    if (Test-Path $ZipPath) {
        Remove-Item -Force $ZipPath
    }
    Add-Type -AssemblyName System.IO.Compression.FileSystem
    [System.IO.Compression.ZipFile]::CreateFromDirectory($StageDir, $ZipPath, [System.IO.Compression.CompressionLevel]::Optimal, $false)

    $sizeMb = [Math]::Round((Get-Item $ZipPath).Length / 1MB, 2)
    Write-Host "[OK] Created portable redistributable package: $ZipPath ($sizeMb MB)" -ForegroundColor Green
} finally {
    if (Test-Path $StageDir) {
        Remove-Item -Recurse -Force $StageDir -ErrorAction SilentlyContinue
    }
}
