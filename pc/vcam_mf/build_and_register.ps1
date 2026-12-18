$ErrorActionPreference = "Stop"

$scriptDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$gpp = (Get-ChildItem "$env:LOCALAPPDATA\Microsoft\WinGet\Packages\BrechtSanders.WinLibs*" -Recurse -Filter "g++.exe" -ErrorAction SilentlyContinue | Select-Object -First 1).FullName
if (-not $gpp) {
    $cmd = Get-Command g++ -ErrorAction SilentlyContinue
    if ($cmd) { $gpp = $cmd.Source }
}
if (-not $gpp) {
    throw "g++.exe bulunamadi! WinLibs MinGW-w64 kurulu olmalidir."
}

$binDir = Split-Path -Parent $gpp
$gcc = Join-Path $binDir "gcc.exe"
$objdump = Join-Path $binDir "objdump.exe"
$outObj = Join-Path $scriptDir "LensBridgeMFSource.o"
$outDll = Join-Path $scriptDir "LensBridgeMFSource.dll"
$srcCpp = Join-Path $scriptDir "LensBridgeMFSource.cpp"
$defFile = Join-Path $scriptDir "LensBridgeMFSource.def"

Write-Host "Compiling LensBridgeMFSource.dll ..."
& $gpp -c -O2 -std=c++17 -fno-exceptions -fno-rtti -fno-threadsafe-statics `
    -DUNICODE -D_UNICODE -DWINVER=0x0A00 -D_WIN32_WINNT=0x0A00 `
    -o $outObj $srcCpp
if ($LASTEXITCODE -ne 0) { throw "Compile failed ($LASTEXITCODE)" }

& $gcc -shared -static-libgcc `
    -o $outDll $outObj $defFile `
    -lmfplat -lmfuuid -lole32 -ladvapi32 -luuid
Remove-Item -Force -ErrorAction SilentlyContinue $outObj
if ($LASTEXITCODE -ne 0) { throw "Link failed ($LASTEXITCODE)" }

Write-Host "DLL Imports:"
& $objdump -p $outDll | Select-String "DLL Name:"

$installDir = "C:\ProgramData\LensBridge"
New-Item -ItemType Directory -Force $installDir | Out-Null
$installedDll = Join-Path $installDir "LensBridgeMFSource.dll"

icacls $installDir /grant "*S-1-5-32-545:(OI)(CI)M" /grant "*S-1-5-19:(OI)(CI)RX" /T /Q | Out-Null
Copy-Item -Force $outDll $installedDll
icacls $installedDll /grant "*S-1-5-32-545:RX" /grant "*S-1-5-19:RX" /Q | Out-Null

$regProc = Start-Process -FilePath "regsvr32.exe" -ArgumentList "/s", "`"$installedDll`"" -Wait -PassThru
if ($regProc.ExitCode -ne 0) { throw "regsvr32 failed ($($regProc.ExitCode))" }

Write-Host "LensBridgeMFSource.dll registered!"
Get-ItemProperty "HKLM:\SOFTWARE\Classes\CLSID\{8F4B91C2-5E1A-4D73-B906-2C8E4F1A37D5}\InprocServer32"
