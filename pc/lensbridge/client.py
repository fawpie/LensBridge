"""Threaded TCP framed binary client + low-latency PyAV H.264 decoder + real-time image FX."""

from __future__ import annotations

import json
import socket
import struct
import threading
import time
from dataclasses import dataclass
from typing import Callable

import av
import cv2
import numpy as np

from .image_fx import ImageAdjustments, ImageProcessor
from .vcam import VirtualCameraHub

TYPE_CONTROL = 0x01
TYPE_VIDEO = 0x02
TYPE_PING = 0x03
TYPE_PONG = 0x04
MAX_PACKET_SIZE = 8 * 1024 * 1024


@dataclass
class StreamStats:
    fps: float = 0.0
    mbps: float = 0.0
    width: int = 0
    height: int = 0
    rtt_ms: float = 0.0
    vcam_active: bool = False


class LensBridgeClient:
    """Connects to the Android LensBridge server, decodes H.264, applies FX, feeds Preview + VCam."""

    def __init__(
        self,
        vcam: VirtualCameraHub,
        on_connected: Callable[[], None],
        on_disconnected: Callable[[str], None],
        on_event: Callable[[dict], None],
        on_frame: Callable[[np.ndarray], None],
        on_stats: Callable[[StreamStats], None],
    ) -> None:
        self._vcam = vcam
        self._on_connected = on_connected
        self._on_disconnected = on_disconnected
        self._on_event = on_event
        self._on_frame = on_frame
        self._on_stats = on_stats

        self._sock: socket.socket | None = None
        self._send_lock = threading.Lock()
        self._stop_event = threading.Event()
        self._recv_thread: threading.Thread | None = None
        self._ping_thread: threading.Thread | None = None

        self._rotation_deg: int = 0
        self._mirror: bool = False
        self._vcam_enabled: bool = False
        self._preview_active: bool = True
        self._target_fps: int = 30

        self._fx_lock = threading.Lock()
        self._fx = ImageProcessor()

        self._decoder: av.CodecContext | None = None
        self._decoder_lock = threading.Lock()
        self._sps_pps: bytes = b""
        self._need_sps: bool = True

        self._rtt_ms: float = 0.0
        self._last_preview_emit: float = 0.0

    @property
    def is_connected(self) -> bool:
        return self._sock is not None and not self._stop_event.is_set()

    def set_rotation(self, degrees: int) -> None:
        self._rotation_deg = degrees % 360

    def set_mirror(self, enabled: bool) -> None:
        self._mirror = bool(enabled)

    def set_preview_active(self, active: bool) -> None:
        """Pause RGB preview emission when minimized to tray to save CPU."""
        self._preview_active = bool(active)

    def set_adjustments(self, adj: ImageAdjustments) -> None:
        with self._fx_lock:
            self._fx.update(adj)

    def set_vcam_enabled(
        self, enabled: bool, width: int = 1920, height: int = 1080, fps: int = 30
    ) -> tuple[bool, str]:
        if not enabled:
            self._vcam_enabled = False
            self._vcam.stop()
            return True, ""

        try:
            self._vcam.ensure_format(width, height, fps)
        except Exception as exc:
            self._vcam_enabled = False
            self._vcam.stop()
            return False, str(exc)

        self._vcam_enabled = True
        return True, ""

    def connect(self, host: str, port: int = 19847, timeout: float = 5.0) -> None:
        self.disconnect(notify=False)
        self._stop_event.clear()

        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        sock.settimeout(timeout)
        try:
            sock.connect((host, port))
            sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 512 * 1024)
            sock.settimeout(3.0)
        except Exception:
            sock.close()
            raise

        self._sock = sock
        self._reset_decoder()
        self._on_connected()

        self._recv_thread = threading.Thread(target=self._recv_loop, name="LensBridge-Recv", daemon=True)
        self._recv_thread.start()

        self._ping_thread = threading.Thread(target=self._ping_loop, name="LensBridge-Ping", daemon=True)
        self._ping_thread.start()

    def disconnect(self, notify: bool = True, reason: str = "", keep_vcam: bool = False) -> None:
        self._stop_event.set()
        sock = self._sock
        self._sock = None
        if sock is not None:
            try:
                sock.shutdown(socket.SHUT_RDWR)
            except Exception:
                pass
            try:
                sock.close()
            except Exception:
                pass

        if keep_vcam:
            self._vcam.set_idle()
        else:
            self._vcam_enabled = False
            self._vcam.stop()
        if notify:
            self._on_disconnected(reason)

    # --- Control Commands ---

    def send_command(self, payload: dict) -> None:
        data = json.dumps(payload, separators=(",", ":")).encode("utf-8")
        self._send_frame(TYPE_CONTROL, data)

    def request_capabilities(self) -> None:
        self.send_command({"cmd": "get_capabilities"})

    def start_stream(self, camera_id: str, width: int, height: int, fps: int, bitrate: int) -> None:
        self._target_fps = max(1, int(fps))
        self.send_command(
            {
                "cmd": "start_stream",
                "cameraId": camera_id,
                "width": int(width),
                "height": int(height),
                "fps": int(fps),
                "bitrate": int(bitrate),
            }
        )

    def stop_stream(self) -> None:
        self.send_command({"cmd": "stop_stream"})

    def set_zoom(self, zoom: float) -> None:
        self.send_command({"cmd": "set_zoom", "zoom": round(float(zoom), 2)})

    def set_torch(self, enabled: bool) -> None:
        self.send_command({"cmd": "set_torch", "enabled": bool(enabled)})

    def set_bitrate(self, bitrate: int) -> None:
        self.send_command({"cmd": "set_bitrate", "bitrate": int(bitrate)})

    def trigger_af(self) -> None:
        self.send_command({"cmd": "trigger_af"})

    def request_keyframe(self) -> None:
        self.send_command({"cmd": "request_keyframe"})

    # --- Internal Networking & Decoding ---

    def _send_frame(self, pkt_type: int, payload: bytes) -> None:
        sock = self._sock
        if sock is None:
            return
        header = struct.pack(">BI", pkt_type, len(payload))
        with self._send_lock:
            try:
                sock.sendall(header + payload)
            except Exception:
                pass

    def _recv_exact(self, sock: socket.socket, n: int) -> bytes:
        buf = bytearray(n)
        view = memoryview(buf)
        received = 0
        while received < n:
            if self._stop_event.is_set():
                raise ConnectionAbortedError("Client stopped")
            try:
                chunk = sock.recv_into(view[received:], n - received)
            except socket.timeout:
                continue
            if chunk == 0:
                raise ConnectionResetError("Sunucu bağlantıyı kapattı")
            received += chunk
        return bytes(buf)

    def _reset_decoder(self) -> None:
        with self._decoder_lock:
            ctx = av.CodecContext.create("h264", "r")
            ctx.thread_type = "SLICE"
            low_delay = getattr(av.codec.context.Flags, "low_delay", 0)
            if low_delay:
                ctx.flags |= low_delay
            self._decoder = ctx
            self._sps_pps = b""
            self._need_sps = True

    def _ping_loop(self) -> None:
        while not self._stop_event.is_set():
            if self._sock is None:
                break
            ts_ms = int(time.monotonic() * 1000)
            self._send_frame(TYPE_PING, struct.pack(">Q", ts_ms))
            self._stop_event.wait(2.0)

    def _recv_loop(self) -> None:
        reason = ""
        frame_count = 0
        byte_count = 0
        last_stats_t = time.monotonic()
        last_w = 0
        last_h = 0

        try:
            while not self._stop_event.is_set():
                sock = self._sock
                if sock is None:
                    break
                hdr = self._recv_exact(sock, 5)
                pkt_type, length = struct.unpack(">BI", hdr)
                if length > MAX_PACKET_SIZE:
                    raise ValueError(f"Geçersiz paket boyutu: {length}")
                payload = self._recv_exact(sock, length) if length > 0 else b""

                if pkt_type == TYPE_CONTROL:
                    try:
                        event = json.loads(payload.decode("utf-8"))
                    except Exception:
                        continue
                    if event.get("event") == "stream_started":
                        self._target_fps = int(event.get("fps", 30))
                        self._reset_decoder()
                    elif event.get("event") == "stream_stopped":
                        self._vcam.set_idle()
                    self._on_event(event)

                elif pkt_type == TYPE_PONG and len(payload) == 8:
                    sent_ms = struct.unpack(">Q", payload)[0]
                    now_ms = int(time.monotonic() * 1000)
                    self._rtt_ms = max(0.0, float(now_ms - sent_ms))

                elif pkt_type == TYPE_VIDEO and len(payload) > 12:
                    byte_count += len(payload) - 12
                    _pts_us, flags = struct.unpack(">QI", payload[:12])
                    h264_bytes = payload[12:]
                    decoded = self._decode_h264(h264_bytes, flags)
                    for frame in decoded:
                        frame_count += 1
                        out_w, out_h = self._process_frame(frame)
                        last_w, last_h = out_w, out_h

                    now = time.monotonic()
                    dt = now - last_stats_t
                    if dt >= 0.8:
                        fps = frame_count / dt
                        mbps = (byte_count * 8.0) / (dt * 1_000_000.0)
                        frame_count = 0
                        byte_count = 0
                        last_stats_t = now
                        self._on_stats(
                            StreamStats(
                                fps=fps,
                                mbps=mbps,
                                width=last_w,
                                height=last_h,
                                rtt_ms=self._rtt_ms,
                                vcam_active=self._vcam.is_active,
                            )
                        )
        except Exception as exc:
            if not self._stop_event.is_set():
                reason = str(exc)
        finally:
            if not self._stop_event.is_set():
                self.disconnect(notify=True, reason=reason, keep_vcam=self._vcam_enabled)

    def _decode_h264(self, nal_bytes: bytes, flags: int) -> list[av.VideoFrame]:
        with self._decoder_lock:
            dec = self._decoder
            if dec is None or not nal_bytes:
                return []
            if flags & 0x02:
                self._sps_pps = nal_bytes
                self._need_sps = True
                return []

            data = nal_bytes
            if self._sps_pps and (self._need_sps or (flags & 0x01)):
                if not nal_bytes.startswith(self._sps_pps):
                    data = self._sps_pps + nal_bytes
                self._need_sps = False

            try:
                return list(dec.decode(av.Packet(data)))
            except Exception:
                return []

    def _process_frame(self, frame: av.VideoFrame) -> tuple[int, int]:
        rot = self._rotation_deg
        mirror = self._mirror
        with self._fx_lock:
            fx_neutral = self._fx.is_neutral

        # Zero-overhead fast NV12 path when unrotated, unmirrored, and no color FX active
        if rot == 0 and not mirror and fx_neutral:
            out_w = frame.width & ~1
            out_h = frame.height & ~1

            if self._vcam_enabled:
                try:
                    self._vcam.ensure_format(out_w, out_h, self._target_fps)
                    nv12 = frame.reformat(width=out_w, height=out_h, format="nv12")
                    y_bytes = self._extract_tight_plane(nv12.planes[0], out_w, out_h)
                    uv_bytes = self._extract_tight_plane(nv12.planes[1], out_w, out_h // 2)
                    self._vcam.write_nv12(y_bytes, uv_bytes)
                except Exception as exc:
                    self._vcam_enabled = False
                    self._vcam.stop()
                    self._on_event({"event": "vcam_error", "message": str(exc)})

            if self._preview_active:
                now = time.monotonic()
                if now - self._last_preview_emit >= 0.016:
                    self._last_preview_emit = now
                    rgb = frame.to_ndarray(format="rgb24")
                    self._on_frame(rgb)
            return out_w, out_h

        # RGB processing path (rotation, mirror, and/or color/tone FX)
        rgb = frame.to_ndarray(format="rgb24")
        if rot == 90:
            rgb = cv2.rotate(rgb, cv2.ROTATE_90_CLOCKWISE)
        elif rot == 180:
            rgb = cv2.rotate(rgb, cv2.ROTATE_180)
        elif rot == 270:
            rgb = cv2.rotate(rgb, cv2.ROTATE_90_COUNTERCLOCKWISE)

        if mirror:
            rgb = cv2.flip(rgb, 1)

        if not fx_neutral:
            with self._fx_lock:
                rgb = self._fx.process_rgb(rgb)

        out_h, out_w = rgb.shape[:2]
        out_w &= ~1
        out_h &= ~1

        if self._vcam_enabled:
            try:
                self._vcam.ensure_format(out_w, out_h, self._target_fps)
                self._vcam.write_rgb24(rgb)
            except Exception as exc:
                self._vcam_enabled = False
                self._vcam.stop()
                self._on_event({"event": "vcam_error", "message": str(exc)})

        if self._preview_active:
            now = time.monotonic()
            if now - self._last_preview_emit >= 0.016:
                self._last_preview_emit = now
                self._on_frame(rgb)
        return out_w, out_h

    @staticmethod
    def _extract_tight_plane(plane: av.Plane, width: int, height: int) -> bytes:
        if plane.line_size == width:
            return bytes(plane)
        arr = np.frombuffer(plane, dtype=np.uint8).reshape(height, plane.line_size)
        return np.ascontiguousarray(arr[:, :width]).tobytes()
