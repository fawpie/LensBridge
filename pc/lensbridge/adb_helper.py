"""Self-contained ADB utilities using bundled adb.exe (no external Android SDK required)."""

from __future__ import annotations

import os
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path

from . import paths

APP_PACKAGE = "com.lensbridge.app"
APP_ACTIVITY = "com.lensbridge.app/.MainActivity"
DEFAULT_PORT = 19847

CREATE_NO_WINDOW = 0x08000000 if os.name == "nt" else 0


@dataclass
class AdbDevice:
    serial: str
    state: str
    model: str
    product: str

    @property
    def display_name(self) -> str:
        if self.model:
            return f"{self.model} ({self.serial})"
        return self.serial


def find_adb() -> str | None:
    """Locate bundled adb.exe first, then fall back to PATH / Android SDK."""
    bundled = paths.bundled_adb_path()
    if bundled is not None:
        return str(bundled)

    found = shutil.which("adb")
    if found:
        return found

    candidates = [
        os.path.join(os.environ.get("ANDROID_HOME", ""), "platform-tools", "adb.exe"),
        os.path.join(os.environ.get("ANDROID_SDK_ROOT", ""), "platform-tools", "adb.exe"),
        os.path.join(os.environ.get("LOCALAPPDATA", ""), "Android", "Sdk", "platform-tools", "adb.exe"),
    ]
    for path in candidates:
        if path and os.path.isfile(path):
            return path
    return None


def is_using_bundled_adb() -> bool:
    return paths.bundled_adb_path() is not None


def _run_adb(args: list[str], timeout: float = 10.0) -> tuple[int, str, str]:
    adb = find_adb()
    if not adb:
        raise FileNotFoundError("Dahili adb.exe bulunamadı.")

    proc = subprocess.run(
        [adb, *args],
        capture_output=True,
        text=True,
        timeout=timeout,
        creationflags=CREATE_NO_WINDOW,
    )
    return proc.returncode, proc.stdout.strip(), proc.stderr.strip()


def list_devices() -> list[AdbDevice]:
    code, out, _ = _run_adb(["devices", "-l"])
    if code != 0:
        return []

    devices: list[AdbDevice] = []
    for line in out.splitlines()[1:]:
        line = line.strip()
        if not line:
            continue
        parts = line.split()
        if len(parts) < 2:
            continue
        serial, state = parts[0], parts[1]
        if state != "device":
            continue

        model = ""
        product = ""
        for token in parts[2:]:
            if token.startswith("model:"):
                model = token.split(":", 1)[1].replace("_", " ")
            elif token.startswith("product:"):
                product = token.split(":", 1)[1]

        try:
            rc, mkt, _ = _run_adb(["-s", serial, "shell", "getprop", "ro.product.marketname"], timeout=2.5)
            if rc == 0 and mkt:
                model = mkt
        except Exception:
            pass

        devices.append(AdbDevice(serial=serial, state=state, model=model, product=product))
    return devices


def setup_forward(serial: str, local_port: int = DEFAULT_PORT, remote_port: int = DEFAULT_PORT) -> None:
    code, out, err = _run_adb(["-s", serial, "forward", f"tcp:{local_port}", f"tcp:{remote_port}"])
    if code != 0:
        raise RuntimeError(f"ADB port yönlendirme başarısız: {err or out}")


def launch_phone_app(serial: str) -> None:
    _run_adb(["-s", serial, "shell", "am", "start", "-n", APP_ACTIVITY], timeout=6.0)


def install_apk(serial: str, apk_path: Path | str) -> None:
    code, out, err = _run_adb(["-s", serial, "install", "-r", str(apk_path)], timeout=60.0)
    if code != 0:
        raise RuntimeError(f"APK kurulumu başarısız: {err or out}")
    launch_phone_app(serial)
