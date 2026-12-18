"""Virtual Camera Hub: Native Windows 11 LensBridge Virtual Camera + optional OBS mirror."""

from __future__ import annotations

import ctypes
import os
import threading
import time
import winreg
from ctypes import wintypes

import numpy as np

from . import VCAM_FRIENDLY_NAME

VIDEO_NAME = "OBSVirtualCamVideo"
OBS_VCAM_CLSID = "{A3FCE0F5-3493-419F-958A-ABA1250EC20B}"

SHARED_QUEUE_STATE_STARTING = 1
SHARED_QUEUE_STATE_READY = 2
SHARED_QUEUE_STATE_STOPPING = 3
SHARED_QUEUE_TYPE_VIDEO = 0
FRAME_HEADER_SIZE = 32

INVALID_HANDLE_VALUE = ctypes.c_void_p(-1).value
PAGE_READWRITE = 0x04
FILE_MAP_ALL_ACCESS = 0x000F001F
FILE_MAP_READ = 0x0004


def _align32(size: int) -> int:
    return (size + 31) & ~31


class QueueHeader(ctypes.Structure):
    _fields_ = [
        ("write_idx", ctypes.c_uint32),
        ("read_idx", ctypes.c_uint32),
        ("state", ctypes.c_uint32),
        ("offsets", ctypes.c_uint32 * 3),
        ("type", ctypes.c_uint32),
        ("cx", ctypes.c_uint32),
        ("cy", ctypes.c_uint32),
        ("interval", ctypes.c_uint64),
        ("reserved", ctypes.c_uint32 * 8),
    ]


_kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
_kernel32.OpenFileMappingW.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.LPCWSTR]
_kernel32.OpenFileMappingW.restype = wintypes.HANDLE
_kernel32.CreateFileMappingW.argtypes = [
    wintypes.HANDLE, ctypes.c_void_p, wintypes.DWORD, wintypes.DWORD, wintypes.DWORD, wintypes.LPCWSTR,
]
_kernel32.CreateFileMappingW.restype = wintypes.HANDLE
_kernel32.MapViewOfFile.argtypes = [
    wintypes.HANDLE, wintypes.DWORD, wintypes.DWORD, wintypes.DWORD, ctypes.c_size_t,
]
_kernel32.MapViewOfFile.restype = ctypes.c_void_p
_kernel32.UnmapViewOfFile.argtypes = [ctypes.c_void_p]
_kernel32.UnmapViewOfFile.restype = wintypes.BOOL
_kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
_kernel32.CloseHandle.restype = wintypes.BOOL


def is_obs_vcam_registered() -> bool:
    key_path = rf"SOFTWARE\Classes\CLSID\{OBS_VCAM_CLSID}"
    try:
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, key_path):
            return True
    except OSError:
        return False


def _write_obs_vcam_hint(width: int, height: int, interval_100ns: int) -> None:
    appdata = os.environ.get("APPDATA")
    if not appdata:
        return
    try:
        with open(os.path.join(appdata, "obs-virtualcam.txt"), "w", encoding="ascii") as fh:
            fh.write(f"{width}x{height}x{interval_100ns}")
    except OSError:
        pass


class ObsVirtualCamera:
    """Optional DirectShow mirror into Windows OBS Virtual Camera shared memory."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._handle: int | None = None
        self._base_addr: int | None = None
        self._header: QueueHeader | None = None
        self._offsets: list[int] = [0, 0, 0]
        self._width: int = 0
        self._height: int = 0
        self._fps: int = 30
        self._active: bool = False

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

    def start(self, width: int, height: int, fps: int = 30) -> None:
        width = max(2, int(width) & ~1)
        height = max(2, int(height) & ~1)
        fps = max(1, int(fps))

        with self._lock:
            self._close_locked()
            if not is_obs_vcam_registered():
                raise RuntimeError("OBS Virtual Camera sürücüsü kayıtlı değil.")

            existing = _kernel32.OpenFileMappingW(FILE_MAP_READ, False, VIDEO_NAME)
            if existing:
                _kernel32.CloseHandle(existing)
                raise RuntimeError("OBS Virtual Camera başka bir uygulama tarafından kullanılıyor.")

            interval = 10_000_000 // fps
            frame_size = width * height * 3 // 2
            size = _align32(ctypes.sizeof(QueueHeader))
            offsets = [0, 0, 0]
            for i in range(3):
                offsets[i] = size
                size = _align32(size + frame_size + FRAME_HEADER_SIZE)

            handle = _kernel32.CreateFileMappingW(
                INVALID_HANDLE_VALUE, None, PAGE_READWRITE, 0, size, VIDEO_NAME
            )
            if not handle:
                raise RuntimeError(f"OBS paylaşımlı bellek hatası ({ctypes.get_last_error()}).")

            base_addr = _kernel32.MapViewOfFile(handle, FILE_MAP_ALL_ACCESS, 0, 0, 0)
            if not base_addr:
                _kernel32.CloseHandle(handle)
                raise RuntimeError(f"OBS bellek eşleme hatası ({ctypes.get_last_error()}).")

            ctypes.memset(base_addr, 0, ctypes.sizeof(QueueHeader))
            header = QueueHeader.from_address(base_addr)
            header.state = SHARED_QUEUE_STATE_STARTING
            header.offsets[0], header.offsets[1], header.offsets[2] = offsets
            header.type = SHARED_QUEUE_TYPE_VIDEO
            header.cx = width
            header.cy = height
            header.interval = interval
            _write_obs_vcam_hint(width, height, interval)

            self._handle = handle
            self._base_addr = base_addr
            self._header = header
            self._offsets = offsets
            self._width = width
            self._height = height
            self._fps = fps
            self._active = True

    def ensure_format(self, width: int, height: int, fps: int = 30) -> None:
        width = max(2, int(width) & ~1)
        height = max(2, int(height) & ~1)
        fps = max(1, int(fps))
        if self._active and self._width == width and self._height == height and self._fps == fps:
            return
        self.start(width, height, fps)

    def write_nv12(self, y_bytes: bytes | bytearray, uv_bytes: bytes | bytearray) -> None:
        with self._lock:
            if not self._active or self._header is None or self._base_addr is None:
                return
            y_size = self._width * self._height
            uv_size = y_size // 2
            if len(y_bytes) < y_size or len(uv_bytes) < uv_size:
                return
            qh = self._header
            inc = (qh.write_idx + 1) & 0xFFFFFFFF
            qh.write_idx = inc
            slot_off = self._offsets[inc % 3]
            ts_addr = self._base_addr + slot_off
            ctypes.c_uint64.from_address(ts_addr).value = time.perf_counter_ns()
            frame_addr = ts_addr + FRAME_HEADER_SIZE
            y_dst = (ctypes.c_char * y_size).from_address(frame_addr)
            uv_dst = (ctypes.c_char * uv_size).from_address(frame_addr + y_size)
            ctypes.memmove(y_dst, y_bytes, y_size)
            ctypes.memmove(uv_dst, uv_bytes, uv_size)
            qh.read_idx = inc
            qh.state = SHARED_QUEUE_STATE_READY

    def write_rgb24(self, rgb: np.ndarray) -> None:
        h, w = rgb.shape[:2]
        even_w, even_h = w & ~1, h & ~1
        if even_w < 2 or even_h < 2:
            return
        if even_w != w or even_h != h:
            rgb = rgb[:even_h, :even_w]
        import cv2
        i420 = cv2.cvtColor(rgb, cv2.COLOR_RGB2YUV_I420)
        y_size = even_w * even_h
        uv_q = y_size // 4
        flat = i420.reshape(-1)
        uv = np.empty(uv_q * 2, dtype=np.uint8)
        uv[0::2] = flat[y_size : y_size + uv_q]
        uv[1::2] = flat[y_size + uv_q : y_size + 2 * uv_q]
        self.write_nv12(flat[:y_size].tobytes(), uv.tobytes())

    def stop(self) -> None:
        with self._lock:
            self._close_locked()

    def _close_locked(self) -> None:
        self._active = False
        if self._header is not None:
            try:
                self._header.state = SHARED_QUEUE_STATE_STOPPING
            except Exception:
                pass
            self._header = None
        if self._base_addr is not None:
            try:
                _kernel32.UnmapViewOfFile(self._base_addr)
            except Exception:
                pass
            self._base_addr = None
        if self._handle is not None:
            try:
                _kernel32.CloseHandle(self._handle)
            except Exception:
                pass
            self._handle = None
        self._width = 0
        self._height = 0


class VirtualCameraHub:
    """Unified Virtual Camera output: primary Native Windows 11 Camera + optional OBS mirror."""

    def __init__(self, friendly_name: str = VCAM_FRIENDLY_NAME) -> None:
        from .vcam_mf import NativeWindowsVirtualCamera, is_native_vcam_registered

        self._native_available = is_native_vcam_registered()
        self._obs_available = is_obs_vcam_registered()
        self._native = NativeWindowsVirtualCamera(friendly_name) if self._native_available else None
        self._obs = ObsVirtualCamera() if self._obs_available else None
        self._use_obs_mirror: bool = False
        self._active: bool = False

    @property
    def native_available(self) -> bool:
        return self._native_available

    @property
    def obs_available(self) -> bool:
        return self._obs_available

    @property
    def any_available(self) -> bool:
        return self._native_available or self._obs_available

    @property
    def primary_name(self) -> str:
        if self._native_available:
            return VCAM_FRIENDLY_NAME
        if self._obs_available:
            return "OBS Virtual Camera"
        return ""

    @property
    def is_active(self) -> bool:
        return self._active

    @property
    def width(self) -> int:
        if self._native and self._native.is_active:
            return self._native.width
        if self._obs and self._obs.is_active:
            return self._obs.width
        return 0

    @property
    def height(self) -> int:
        if self._native and self._native.is_active:
            return self._native.height
        if self._obs and self._obs.is_active:
            return self._obs.height
        return 0

    @property
    def fps(self) -> int:
        if self._native and self._native.is_active:
            return self._native.fps
        if self._obs and self._obs.is_active:
            return self._obs.fps
        return 30

    def set_obs_mirror(self, enabled: bool) -> None:
        self._use_obs_mirror = bool(enabled) and self._obs_available
        if not self._use_obs_mirror and self._obs is not None:
            self._obs.stop()

    def start(self, width: int = 1920, height: int = 1080, fps: int = 30) -> None:
        if self._native is not None:
            self._native.start(width, height, fps)
            if self._use_obs_mirror and self._obs is not None:
                try:
                    self._obs.start(width, height, fps)
                except Exception:
                    pass
            self._active = True
            return

        if self._obs is not None:
            self._obs.start(width, height, fps)
            self._active = True
            return

        raise RuntimeError("Kullanılabilir sanal kamera sürücüsü bulunamadı.")

    def ensure_format(self, width: int, height: int, fps: int = 30) -> None:
        if not self._active:
            self.start(width, height, fps)
            return
        if self._native is not None:
            self._native.ensure_format(width, height, fps)
            if self._use_obs_mirror and self._obs is not None:
                try:
                    self._obs.ensure_format(width, height, fps)
                except Exception:
                    pass
        elif self._obs is not None:
            self._obs.ensure_format(width, height, fps)

    def write_nv12(self, y_bytes: bytes | bytearray, uv_bytes: bytes | bytearray) -> None:
        if not self._active:
            return
        if self._native is not None and self._native.is_active:
            self._native.write_nv12(y_bytes, uv_bytes)
        if (self._use_obs_mirror or self._native is None) and self._obs is not None and self._obs.is_active:
            self._obs.write_nv12(y_bytes, uv_bytes)

    def write_rgb24(self, rgb: np.ndarray) -> None:
        if not self._active:
            return
        if self._native is not None and self._native.is_active:
            self._native.write_rgb24(rgb)
        if (self._use_obs_mirror or self._native is None) and self._obs is not None and self._obs.is_active:
            self._obs.write_rgb24(rgb)

    def set_idle(self) -> None:
        if self._native is not None:
            self._native.set_idle()
        if self._obs is not None:
            self._obs.stop()

    def stop(self) -> None:
        self._active = False
        if self._native is not None:
            self._native.stop()
        if self._obs is not None:
            self._obs.stop()
