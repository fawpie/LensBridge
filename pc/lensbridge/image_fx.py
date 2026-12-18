"""Fast vectorized real-time video color & tone adjustments (brightness, contrast, saturation, gamma, sharpness, temperature)."""

from __future__ import annotations

from dataclasses import dataclass

import cv2
import numpy as np


@dataclass(frozen=True)
class ImageAdjustments:
    brightness: int = 0        # -100 .. +100
    contrast: float = 1.0      # 0.50 .. 2.00
    saturation: float = 1.0    # 0.00 .. 2.00
    gamma: float = 1.0         # 0.40 .. 2.20
    sharpness: int = 0         # 0 .. 100
    temperature: int = 0       # -50 (cool) .. +50 (warm)

    @property
    def is_neutral(self) -> bool:
        return (
            self.brightness == 0
            and abs(self.contrast - 1.0) < 0.005
            and abs(self.saturation - 1.0) < 0.005
            and abs(self.gamma - 1.0) < 0.005
            and self.sharpness == 0
            and self.temperature == 0
        )

    def to_dict(self) -> dict:
        return {
            "brightness": self.brightness,
            "contrast": round(self.contrast, 2),
            "saturation": round(self.saturation, 2),
            "gamma": round(self.gamma, 2),
            "sharpness": self.sharpness,
            "temperature": self.temperature,
        }

    @classmethod
    def from_dict(cls, data: dict | None) -> "ImageAdjustments":
        if not isinstance(data, dict):
            return cls()
        return cls(
            brightness=max(-100, min(100, int(data.get("brightness", 0)))),
            contrast=max(0.5, min(2.0, float(data.get("contrast", 1.0)))),
            saturation=max(0.0, min(2.0, float(data.get("saturation", 1.0)))),
            gamma=max(0.4, min(2.2, float(data.get("gamma", 1.0)))),
            sharpness=max(0, min(100, int(data.get("sharpness", 0)))),
            temperature=max(-50, min(50, int(data.get("temperature", 0)))),
        )


class ImageProcessor:
    """Applies ImageAdjustments to RGB24 frames using cached 256-entry LUTs for <2ms latency."""

    def __init__(self) -> None:
        self._adj = ImageAdjustments()
        self._lut_rgb: np.ndarray | None = None

    @property
    def adjustments(self) -> ImageAdjustments:
        return self._adj

    @property
    def is_neutral(self) -> bool:
        return self._adj.is_neutral

    def update(self, adj: ImageAdjustments) -> None:
        if adj == self._adj:
            return
        self._adj = adj
        self._rebuild_lut(adj)

    def _rebuild_lut(self, adj: ImageAdjustments) -> None:
        if (
            adj.brightness == 0
            and abs(adj.contrast - 1.0) < 0.005
            and abs(adj.gamma - 1.0) < 0.005
            and adj.temperature == 0
        ):
            self._lut_rgb = None
            return

        x = np.arange(256, dtype=np.float32) / 255.0
        # Gamma curve (higher gamma = brighter midtones for intuitive exposure feel)
        inv_gamma = 1.0 / max(0.25, adj.gamma)
        base = np.power(np.clip(x, 0.0, 1.0), inv_gamma)
        # Contrast around midpoint 0.5 + brightness shift
        base = (base - 0.5) * adj.contrast + 0.5 + (adj.brightness / 255.0)

        # White-balance temperature tilt (warm = +R -B, cool = -R +B)
        temp = adj.temperature / 100.0  # -0.5 .. +0.5
        r_gain = 1.0 + temp * 0.45
        g_gain = 1.0 + temp * 0.04
        b_gain = 1.0 - temp * 0.45

        r = np.clip(base * r_gain * 255.0, 0, 255).astype(np.uint8)
        g = np.clip(base * g_gain * 255.0, 0, 255).astype(np.uint8)
        b = np.clip(base * b_gain * 255.0, 0, 255).astype(np.uint8)
        self._lut_rgb = np.stack([r, g, b], axis=-1).reshape(256, 1, 3)

    def process_rgb(self, rgb: np.ndarray) -> np.ndarray:
        adj = self._adj
        if adj.is_neutral:
            return rgb

        out = rgb

        # 1. Single-pass per-channel LUT (brightness + contrast + gamma + temperature)
        if self._lut_rgb is not None:
            out = cv2.LUT(out, self._lut_rgb)

        # 2. Fast luminance-preserving saturation blend
        if abs(adj.saturation - 1.0) >= 0.005:
            gray = cv2.cvtColor(out, cv2.COLOR_RGB2GRAY)
            gray3 = cv2.cvtColor(gray, cv2.COLOR_GRAY2RGB)
            if adj.saturation <= 0.005:
                out = gray3
            else:
                out = cv2.addWeighted(out, adj.saturation, gray3, 1.0 - adj.saturation, 0.0)

        # 3. Clean unsharp mask sharpening
        if adj.sharpness > 0:
            amount = adj.sharpness / 55.0  # 0 .. ~1.8
            blur = cv2.GaussianBlur(out, (0, 0), sigmaX=1.2)
            out = cv2.addWeighted(out, 1.0 + amount, blur, -amount, 0.0)

        return out
