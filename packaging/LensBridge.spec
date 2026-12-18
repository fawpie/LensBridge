# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller specification for LensBridge Studio standalone Windows bundle."""

from pathlib import Path

ROOT = Path(SPECPATH).resolve().parent
PC_DIR = ROOT / "pc"
ASSETS_DIR = ROOT / "assets"
VENDOR_DIR = PC_DIR / "vendor"

datas = [
    (str(ASSETS_DIR / "lensbridge.ico"), "assets"),
    (str(ASSETS_DIR / "lensbridge.png"), "assets"),
    (str(ASSETS_DIR / "tray_live.png"), "assets"),
    (str(ASSETS_DIR / "tray_idle.png"), "assets"),
]

# Bundle standalone ADB (adb.exe + required WinUSB DLLs)
adb_dir = VENDOR_DIR / "adb"
for fname in ("adb.exe", "AdbWinApi.dll", "AdbWinUsbApi.dll"):
    fp = adb_dir / fname
    if fp.is_file():
        datas.append((str(fp), "tools/adb"))

# Bundle signed Android APK for 1-click USB phone installation from the PC app
apk_fp = VENDOR_DIR / "LensBridge.apk"
if apk_fp.is_file():
    datas.append((str(apk_fp), "tools"))

a = Analysis(
    [str(PC_DIR / "main.py")],
    pathex=[str(PC_DIR)],
    binaries=[],
    datas=datas,
    hiddenimports=[
        "lensbridge",
        "lensbridge.paths",
        "lensbridge.image_fx",
        "lensbridge.adb_helper",
        "lensbridge.vcam",
        "lensbridge.vcam_mf",
        "lensbridge.client",
        "lensbridge.ui",
        "PySide6.QtNetwork",
    ],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[
        "tkinter",
        "unittest",
        "pydoc",
        "doctest",
        "PySide6.QtWebEngineCore",
        "PySide6.QtWebEngineWidgets",
        "PySide6.QtPdf",
        "PySide6.QtQml",
        "PySide6.QtQuick",
        "PySide6.Qt3DCore",
        "PySide6.QtMultimedia",
    ],
    noarchive=False,
)

pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="LensBridge",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,
    disable_windowed_traceback=False,
    icon=str(ASSETS_DIR / "lensbridge.ico"),
)

coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    name="LensBridge",
)
