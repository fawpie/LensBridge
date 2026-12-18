"""Native Windows 11 Media Foundation Virtual Camera ("LensBridge Virtual Camera").

Uses registered COM Media Source DLL (C:\\ProgramData\\LensBridge\\LensBridgeMFSource.dll)
via MFCreateVirtualCamera + file-backed shared memory (C:\\ProgramData\\LensBridge\\frame.shm).
"""

from __future__ import annotations

import ctypes
import mmap
import os
import threading
import time
import winreg
from pathlib import Path

import numpy as np

from . import VCAM_FRIENDLY_NAME

LENSBRIDGE_CLSID = "{8F4B91C2-5E1A-4D73-B906-2C8E4F1A37D5}"
LENSBRIDGE_DATA_DIR = Path(r"C:\ProgramData\LensBridge")
LENSBRIDGE_DLL_PATH = LENSBRIDGE_DATA_DIR / "LensBridgeMFSource.dll"
LENSBRIDGE_SHM_PATH = LENSBRIDGE_DATA_DIR / "frame.shm"

SHM_MAGIC = 0x4C42434D  # "LBCM"
SHM_HEADER_BYTES = 4096
SHM_SLOT_HEADER_BYTES = 32
SHM_SLOT_STRIDE = 12_600_000
SHM_NUM_SLOTS = 3
SHM_TOTAL_BYTES = SHM_HEADER_BYTES + SHM_SLOT_STRIDE * SHM_NUM_SLOTS


class ShmHeader(ctypes.Structure):
    _pack_ = 1
    _fields_ = [
        ("magic", ctypes.c_uint32),
        ("version", ctypes.c_uint32),
        ("write_seq", ctypes.c_uint32),
        ("state", ctypes.c_uint32),
        ("width", ctypes.c_uint32),
        ("height", ctypes.c_uint32),
        ("fps", ctypes.c_uint32),
        ("reserved", ctypes.c_uint32),
        ("timestamp_ns", ctypes.c_uint64),
        ("slot_stride", ctypes.c_uint32),
        ("num_slots", ctypes.c_uint32),
        ("reserved2", ctypes.c_uint32 * 6),
    ]


class SlotHeader(ctypes.Structure):
    _pack_ = 1
    _fields_ = [
        ("width", ctypes.c_uint32),
        ("height", ctypes.c_uint32),
        ("seq", ctypes.c_uint32),
        ("reserved", ctypes.c_uint32),
        ("timestamp_ns", ctypes.c_uint64),
        ("reserved2", ctypes.c_uint64),
    ]


def is_native_vcam_registered() -> bool:
    if not LENSBRIDGE_DLL_PATH.is_file():
        return False
    key_path = rf"SOFTWARE\Classes\CLSID\{LENSBRIDGE_CLSID}\InprocServer32"
    try:
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, key_path):
            return True
    except OSError:
        return False


class NativeWindowsVirtualCamera:
    """Thread-safe Windows 11 Media Foundation Virtual Camera controller + NV12 frame writer."""

    def __init__(self, friendly_name: str = VCAM_FRIENDLY_NAME) -> None:
        self._friendly_name = friendly_name
        self._lock = threading.Lock()
        self._dll: ctypes.WinDLL | None = None
        self._file = None
        self._mm: mmap.mmap | None = None
        self._header: ShmHeader | None = None
        self._active: bool = False
        self._vcam_started: bool = False
        self._width: int = 0
        self._height: int = 0
        self._fps: int = 30

    @property
    def is_active(self) -> bool:
        return self._active

    @property
    def width(self) -> int:
        return self._width

    @property
    def height(self) -> int:
        return self._height

    @property
    def fps(self) -> int:
        return self._fps

    @property
    def friendly_name(self) -> str:
        return self._friendly_name

    def _ensure_dll(self) -> ctypes.WinDLL:
        if self._dll is None:
            if not is_native_vcam_registered():
                raise RuntimeError(
                    "LensBridge sanal kamera sürücüsü Windows'ta kayıtlı değil. "
                    "Lütfen kurulumu yönetici haklarıyla tekrar çalıştırın."
                )
            dll = ctypes.WinDLL(str(LENSBRIDGE_DLL_PATH))
            dll.LensBridge_StartVirtualCamera.argtypes = [ctypes.c_wchar_p]
            dll.LensBridge_StartVirtualCamera.restype = ctypes.c_long
            dll.LensBridge_StopVirtualCamera.argtypes = []
            dll.LensBridge_StopVirtualCamera.restype = ctypes.c_long
            self._dll = dll
        return self._dll

    def _ensure_shm_mapped_locked(self, width: int, height: int, fps: int) -> None:
        if self._mm is not None and self._header is not None:
            self._header.width = width
            self._header.height = height
            self._header.fps = fps
            return

        LENSBRIDGE_DATA_DIR.mkdir(parents=True, exist_ok=True)
        mode = "r+b" if LENSBRIDGE_SHM_PATH.exists() else "w+b"
        fh = open(LENSBRIDGE_SHM_PATH, mode)
        fh.seek(0, os.SEEK_END)
        if fh.tell() < SHM_TOTAL_BYTES:
            fh.seek(SHM_TOTAL_BYTES - 1)
            fh.write(b"\x00")
            fh.flush()

        mm = mmap.mmap(fh.fileno(), SHM_TOTAL_BYTES, access=mmap.ACCESS_WRITE)
        hdr = ShmHeader.from_buffer(mm, 0)
        hdr.magic = SHM_MAGIC
        hdr.version = 1
        hdr.write_seq = 0
        hdr.state = 0
        hdr.width = width
        hdr.height = height
        hdr.fps = fps
        hdr.slot_stride = SHM_SLOT_STRIDE
        hdr.num_slots = SHM_NUM_SLOTS

        self._file = fh
        self._mm = mm
        self._header = hdr

    def start(self, width: int = 1920, height: int = 1080, fps: int = 30) -> None:
        width = max(2, min(3840, int(width) & ~1))
        height = max(2, min(2160, int(height) & ~1))
        fps = max(1, min(120, int(fps)))

        with self._lock:
            dll = self._ensure_dll()
            self._ensure_shm_mapped_locked(width, height, fps)
            self._width = width
            self._height = height
            self._fps = fps

            if not self._vcam_started:
                hr = dll.LensBridge_StartVirtualCamera(self._friendly_name)
                if hr < 0:
                    raise RuntimeError(
                        f"Windows Sanal Kamera başlatılamadı (HRESULT 0x{hr & 0xFFFFFFFF:08X})."
                    )
                self._vcam_started = True

            self._active = True

    def ensure_format(self, width: int, height: int, fps: int = 30) -> None:
        width = max(2, min(3840, int(width) & ~1))
        height = max(2, min(2160, int(height) & ~1))
        fps = max(1, min(120, int(fps)))

        if not self._active:
            self.start(width, height, fps)
            return

        with self._lock:
            self._width = width
            self._height = height
            self._fps = fps
            if self._header is not None:
                self._header.width = width
                self._header.height = height
                self._header.fps = fps

    def write_nv12(self, y_bytes: bytes | bytearray, uv_bytes: bytes | bytearray) -> None:
        with self._lock:
            if not self._active or self._mm is None or self._header is None:
                return

            w, h = self._width, self._height
            y_size = w * h
            uv_size = y_size // 2
            if y_size == 0 or len(y_bytes) < y_size or len(uv_bytes) < uv_size:
                return
            if SHM_SLOT_HEADER_BYTES + y_size + uv_size > SHM_SLOT_STRIDE:
                return

            hdr = self._header
            next_seq = (hdr.write_seq + 1) & 0xFFFFFFFF
            if next_seq == 0:
                next_seq = 1
            slot = next_seq % SHM_NUM_SLOTS
            slot_off = SHM_HEADER_BYTES + slot * SHM_SLOT_STRIDE
            ts_ns = time.perf_counter_ns()

            sh = SlotHeader.from_buffer(self._mm, slot_off)
            sh.width = w
            sh.height = h
            sh.seq = next_seq
            sh.timestamp_ns = ts_ns

            data_off = slot_off + SHM_SLOT_HEADER_BYTES
            self._mm[data_off : data_off + y_size] = y_bytes[:y_size]
            self._mm[data_off + y_size : data_off + y_size + uv_size] = uv_bytes[:uv_size]

            hdr.width = w
            hdr.height = h
            hdr.fps = self._fps
            hdr.timestamp_ns = ts_ns
            hdr.state = 1
            hdr.write_seq = next_seq

    def write_rgb24(self, rgb: np.ndarray) -> None:
        h, w = rgb.shape[:2]
        even_w = min(3840, w & ~1)
        even_h = min(2160, h & ~1)
        if even_w < 2 or even_h < 2:
            return
        if even_w != w or even_h != h:
            rgb = rgb[:even_h, :even_w]

        import cv2

        i420 = cv2.cvtColor(rgb, cv2.COLOR_RGB2YUV_I420)
        y_size = even_w * even_h
        uv_quarter = y_size // 4
        flat = i420.reshape(-1)
        y_plane = flat[:y_size].tobytes()
        u_plane = flat[y_size : y_size + uv_quarter]
        v_plane = flat[y_size + uv_quarter : y_size + 2 * uv_quarter]
        uv = np.empty(uv_quarter * 2, dtype=np.uint8)
        uv[0::2] = u_plane
        uv[1::2] = v_plane
        self.write_nv12(y_plane, uv.tobytes())

    def set_idle(self) -> None:
        with self._lock:
            if self._header is not None:
                try:
                    self._header.state = 0
                except Exception:
                    pass

    def stop(self) -> None:
        with self._lock:
            self._active = False
            if self._header is not None:
                try:
                    self._header.state = 0
                except Exception:
                    pass
            if self._vcam_started and self._dll is not None:
                try:
                    self._dll.LensBridge_StopVirtualCamera()
                except Exception:
                    pass
                self._vcam_started = False
            self._header = None
            if self._mm is not None:
                try:
                    self._mm.close()
                except Exception:
                    pass
                self._mm = None
            if self._file is not None:
                try:
                    self._file.close()
                except Exception:
                    pass
                self._file = None
