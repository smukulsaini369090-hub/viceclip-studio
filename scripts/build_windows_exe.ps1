<#
.SYNOPSIS
    Compiles prebuilt static WebUI (backend/webui/) if needed, then generates
    ViceClipStudio.exe and ViceClip-Studio-Setup.exe into dist/ using built-in
    Windows .NET Framework 4.x csc.exe.
#>

$ErrorActionPreference = "Stop"
$Root = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
$DistDir = Join-Path $Root "dist"
$InstallerDir = Join-Path $Root "installer"
$WebUiDir = Join-Path $Root "backend\webui"
$FrontendDir = Join-Path $Root "frontend"

New-Item -ItemType Directory -Force -Path $DistDir | Out-Null

# 0. Pre-export single-port static WebUI into backend/webui/ so end users need zero Node.js builds
$prevExport = $env:NEXT_EXPORT
try {
    if (Test-Path (Join-Path $FrontendDir "package.json")) {
        Write-Host "Exporting static Studio UI for single-port bundle..." -ForegroundColor Cyan
        $env:NEXT_EXPORT = "1"
        Push-Location $FrontendDir
        try {
            if (-not (Test-Path "node_modules")) {
                if (Test-Path "package-lock.json") { npm ci } else { npm install }
                if ($LASTEXITCODE -ne 0) { throw "npm install failed in frontend/" }
            }
            npm run build
            if ($LASTEXITCODE -ne 0) { throw "Static UI export (NEXT_EXPORT=1 npm run build) failed" }
        } finally {
            Pop-Location
        }
        $outDir = Join-Path $FrontendDir "out"
        if (-not (Test-Path (Join-Path $outDir "index.html"))) {
            throw "Static export did not produce frontend\out\index.html"
        }
        if (Test-Path $WebUiDir) { Remove-Item -Recurse -Force $WebUiDir }
        New-Item -ItemType Directory -Force -Path $WebUiDir | Out-Null
        Copy-Item -Recurse -Force (Join-Path $outDir "*") $WebUiDir
        Write-Host "[OK] Copied prebuilt static WebUI -> backend\webui\" -ForegroundColor Green
    }
} finally {
    $env:NEXT_EXPORT = $prevExport
}

# 1. Generate crisp multi-size .ico badge
$pyExe = Join-Path $Root ".venv\Scripts\python.exe"
if (-not (Test-Path $pyExe)) {
    $pyCmd = Get-Command python -ErrorAction SilentlyContinue
    if (-not $pyCmd) { throw "Python is required to generate installer\viceclip.ico" }
    $pyExe = $pyCmd.Source
}
& $pyExe (Join-Path $InstallerDir "generate_icon.py")
if ($LASTEXITCODE -ne 0) { throw "generate_icon.py failed" }

# 2. Build clean source archive + prebuilt backend\webui (dist\ViceClip-Studio-Portable.zip)
& powershell.exe -NoProfile -ExecutionPolicy Bypass -File (Join-Path $Root "scripts\build_portable.ps1")
if ($LASTEXITCODE -ne 0) { throw "build_portable.ps1 failed" }

$ZipPath = Join-Path $DistDir "ViceClip-Studio-Portable.zip"
$IconPath = Join-Path $InstallerDir "viceclip.ico"
if (-not (Test-Path $ZipPath)) { throw "Missing $ZipPath" }
if (-not (Test-Path $IconPath)) { throw "Missing $IconPath" }

# 3. Locate .NET Framework 4.x C# compiler
$fwDir = @("C:\Windows\Microsoft.NET\Framework64\v4.0.30319", "C:\Windows\Microsoft.NET\Framework\v4.0.30319") |
    Where-Object { Test-Path (Join-Path $_ "csc.exe") } | Select-Object -First 1
if (-not $fwDir) { throw ".NET Framework 4.x csc.exe not found on this machine." }
$csc = Join-Path $fwDir "csc.exe"

# 4. Compile ViceClipStudio.exe (native desktop launcher + uninstaller)
$LauncherExe = Join-Path $DistDir "ViceClipStudio.exe"
$LauncherSrc = Join-Path $InstallerDir "ViceClipLauncher.cs"
& $csc /nologo /target:winexe /platform:anycpu /optimize+ `
    "/out:$LauncherExe" `
    "/win32icon:$IconPath" `
    /r:System.dll `
    /r:System.Drawing.dll `
    /r:System.Windows.Forms.dll `
    "$LauncherSrc"
if ($LASTEXITCODE -ne 0) { throw "csc compilation of ViceClipStudio.exe failed" }

# 5. Compile ViceClip-Studio-Setup.exe (embeds payload zip + native launcher)
$SetupExe = Join-Path $DistDir "ViceClip-Studio-Setup.exe"
$SetupSrc = Join-Path $InstallerDir "ViceClipSetup.cs"
$ZipDll = Join-Path $fwDir "System.IO.Compression.dll"
$ZipFsDll = Join-Path $fwDir "System.IO.Compression.FileSystem.dll"
& $csc /nologo /target:winexe /platform:anycpu /optimize+ `
    "/out:$SetupExe" `
    "/win32icon:$IconPath" `
    "/resource:$ZipPath,ViceClipPayload.zip" `
    "/resource:$LauncherExe,ViceClipLauncher.exe" `
    /r:System.dll `
    /r:System.Drawing.dll `
    /r:System.Windows.Forms.dll `
    "/r:$ZipDll" `
    "/r:$ZipFsDll" `
    "$SetupSrc"
if ($LASTEXITCODE -ne 0) { throw "csc compilation of ViceClip-Studio-Setup.exe failed" }

$launcherMb = [Math]::Round((Get-Item $LauncherExe).Length / 1MB, 2)
$setupMb = [Math]::Round((Get-Item $SetupExe).Length / 1MB, 2)
Write-Host "[OK] Built $LauncherExe ($launcherMb MB)" -ForegroundColor Green
Write-Host "[OK] Built $SetupExe ($setupMb MB)" -ForegroundColor Green
exit 0