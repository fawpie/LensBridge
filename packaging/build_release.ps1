$ErrorActionPreference = "Stop"

$root = Split-Path -Parent (Split-Path -Parent $MyInvocation.MyCommand.Path)
$pcDir = Join-Path $root "pc"
$vendorDir = Join-Path $pcDir "vendor"
$adbVendor = Join-Path $vendorDir "adb"
$distDir = Join-Path $root "dist"
$pyiBuild = Join-Path $root "build\pyinstaller"

New-Item -ItemType Directory -Force $adbVendor, $distDir, $pyiBuild | Out-Null

# 1. Stage standalone ADB binaries into pc/vendor/adb
$platformTools = Join-Path $env:ANDROID_HOME "platform-tools"
foreach ($f in @("adb.exe", "AdbWinApi.dll", "AdbWinUsbApi.dll")) {
    $src = Join-Path $platformTools $f
    if (!(Test-Path $src)) { throw "Missing ADB file: $src" }
    Copy-Item -Force $src (Join-Path $adbVendor $f)
}
Write-Host "[1/4] Staged bundled ADB files."

# 2. Verify signed Android Release APK and stage into dist/ and pc/vendor/
$releaseApk = Join-Path $root "android\app\build\outputs\apk\release\app-release.apk"
if (!(Test-Path $releaseApk)) {
    throw "Signed release APK not found at $releaseApk — run gradlew assembleRelease first."
}
Copy-Item -Force $releaseApk (Join-Path $vendorDir "LensBridge.apk")
Copy-Item -Force $releaseApk (Join-Path $distDir "LensBridge-v1.0.0.apk")
Write-Host "[2/4] Staged LensBridge-v1.0.0.apk ($((Get-Item $releaseApk).Length) bytes)."

# 3. Build standalone Windows app via PyInstaller
$pyinstaller = Join-Path $pcDir ".venv\Scripts\pyinstaller.exe"
if (!(Test-Path $pyinstaller)) { throw "PyInstaller not found at $pyinstaller" }
$specFile = Join-Path $root "packaging\LensBridge.spec"

Write-Host "[3/4] Running PyInstaller..."
& $pyinstaller --noconfirm --clean `
    --workpath (Join-Path $pyiBuild "work") `
    --distpath (Join-Path $pyiBuild "dist") `
    $specFile
if ($LASTEXITCODE -ne 0) { throw "PyInstaller failed with exit code $LASTEXITCODE" }

# 4. Build Windows Setup Installer via Inno Setup 6
$iscc = @(
    "$env:LOCALAPPDATA\Programs\Inno Setup 6\ISCC.exe",
    "C:\Program Files (x86)\Inno Setup 6\ISCC.exe",
    "C:\Program Files\Inno Setup 6\ISCC.exe"
) | Where-Object { Test-Path $_ } | Select-Object -First 1
if (-not $iscc) { throw "Inno Setup 6 (ISCC.exe) not found." }

Write-Host "[4/4] Building Windows Installer with $iscc ..."
$issFile = Join-Path $root "packaging\LensBridgeSetup.iss"
& $iscc $issFile
if ($LASTEXITCODE -ne 0) { throw "Inno Setup failed with exit code $LASTEXITCODE" }

Write-Host "=== RELEASE ARTIFACTS READY ==="
Get-ChildItem $distDir | Select-Object Name, Length | Format-Table -AutoSize
