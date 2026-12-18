"""Frozen-EXE-safe resource, configuration, logging, and Windows startup helpers."""

from __future__ import annotations

import os
import sys
import winreg
from pathlib import Path

from . import APP_NAME

RUN_REG_PATH = r"Software\Microsoft\Windows\CurrentVersion\Run"


def is_frozen() -> bool:
    return bool(getattr(sys, "frozen", False))


def app_dir() -> Path:
    """Base directory containing bundled tools and assets."""
    if is_frozen():
        return Path(sys.executable).resolve().parent
    # Dev layout: <repo>/pc/lensbridge/paths.py -> <repo>
    return Path(__file__).resolve().parent.parent.parent


def bundle_internal_dir() -> Path:
    """PyInstaller _MEIPASS internal data dir (or repo root in dev)."""
    if is_frozen() and hasattr(sys, "_MEIPASS"):
        return Path(sys._MEIPASS)
    return app_dir()


def asset_path(filename: str) -> Path:
    """Locate an icon or image asset in either frozen bundle or dev tree."""
    candidates = [
        app_dir() / "assets" / filename,
        bundle_internal_dir() / "assets" / filename,
        Path(__file__).resolve().parent.parent.parent / "assets" / filename,
    ]
    for path in candidates:
        if path.is_file():
            return path
    return candidates[0]


def bundled_adb_path() -> Path | None:
    """Return bundled adb.exe path if shipped alongside LensBridge."""
    candidates = [
        app_dir() / "tools" / "adb" / "adb.exe",
        bundle_internal_dir() / "tools" / "adb" / "adb.exe",
        Path(__file__).resolve().parent.parent / "vendor" / "adb" / "adb.exe",
    ]
    for path in candidates:
        if path.is_file():
            return path
    return None


def bundled_apk_path() -> Path | None:
    """Return bundled Android APK path if shipped alongside LensBridge."""
    candidates = [
        app_dir() / "tools" / "LensBridge.apk",
        bundle_internal_dir() / "tools" / "LensBridge.apk",
        Path(__file__).resolve().parent.parent / "vendor" / "LensBridge.apk",
        app_dir() / "dist" / "LensBridge-v1.0.0.apk",
    ]
    for path in candidates:
        if path.is_file():
            return path
    return None


def config_dir() -> Path:
    base = os.environ.get("APPDATA") or str(Path.home())
    d = Path(base) / APP_NAME
    d.mkdir(parents=True, exist_ok=True)
    return d


def settings_path() -> Path:
    return config_dir() / "settings.json"


def log_dir() -> Path:
    base = os.environ.get("LOCALAPPDATA") or str(Path.home())
    d = Path(base) / APP_NAME
    d.mkdir(parents=True, exist_ok=True)
    return d


def is_autostart_enabled() -> bool:
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_REG_PATH, 0, winreg.KEY_READ) as key:
            val, _ = winreg.QueryValueEx(key, APP_NAME)
            return bool(val)
    except OSError:
        return False


def set_autostart_enabled(enabled: bool) -> bool:
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_REG_PATH, 0, winreg.KEY_SET_VALUE) as key:
            if enabled:
                if is_frozen():
                    cmd = f'"{sys.executable}" --minimized'
                else:
                    main_py = Path(__file__).resolve().parent.parent / "main.py"
                    pyw = Path(sys.executable).with_name("pythonw.exe")
                    exe = pyw if pyw.is_file() else Path(sys.executable)
                    cmd = f'"{exe}" "{main_py}" --minimized'
                winreg.SetValueEx(key, APP_NAME, 0, winreg.REG_SZ, cmd)
            else:
                try:
                    winreg.DeleteValue(key, APP_NAME)
                except FileNotFoundError:
                    pass
        return True
    except OSError:
        return False
