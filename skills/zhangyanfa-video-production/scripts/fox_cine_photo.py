"""A still-photo rostrum camera, local workflow asset in, BGR video frames out.

x, y are the normalized point under the lens centre. span = visible width /
photograph width. angle = optical roll in degrees. Outgoing ease controls the
motion from this keyframe. For a proposed shot, plan on the clean original
image, keep a margin for subtitles and composite the C track afterwards.
"""

from __future__ import annotations
from bisect import bisect_right
import math
import cv2
import numpy as np


class PhotoCamera:
    """Procedural photo camera. Frames are requested individually (seekable)."""

    def __init__(self, source_bgr, width, height, keyframes, background="defocus"):
        if (
            source_bgr is None
            or source_bgr.ndim != 3
            or source_bgr.shape[2] != 3
            or source_bgr.dtype != np.uint8
        ):
            raise ValueError("source_bgr must be an 8-bit BGR photo")
        if int(width) <= 0 or int(height) <= 0:
            raise ValueError("invalid output size")
        if background not in ("defocus", "black"):
            raise ValueError("background must be defocus or black")
        self.w, self.h = int(width), int(height)
        self.keys = []
        self.times = []
        for k in keyframes:
            t = int(k["frame"])
            if (self.times and self.times[-1] >= t) or t < 0 or t != k["frame"]:
                raise ValueError(
                    "frame indices must be nonnegative strictly increasing integers"
                )
            values = [
                float(k.get(p, v))
                for p, v in zip(("x", "y", "span", "angle"), (0.5, 0.5, 1.0, 0.0))
            ]
            mode = k.get("ease", "smooth")
            if (
                not all(math.isfinite(a) for a in values)
                or values[2] <= 0
                or mode not in ("linear", "smooth", "out", "in")
            ):
                raise ValueError("invalid keyframe")
            self.times.append(t)
            self.keys.append((values, mode))
        if not self.keys:
            raise ValueError("provide at least one keyframe")
        self.ph, self.pw = source_bgr.shape[:2]
        if background == "black":
            self.bg = np.zeros((self.h, self.w, 3), np.uint8)
        else:
            # Low-frequency colour in the photographic surround; never duplicate
            # subjects or visible text behind the foreground.
            low = cv2.resize(source_bgr, (96, 54), interpolation=cv2.INTER_AREA)
            low = cv2.GaussianBlur(low, (0, 0), 10)
            y, x = np.mgrid[:54, :96]
            tone = (
                0.16
                + 0.56 * np.exp(-((x - 39.0) ** 2 + (y - 5.0) ** 2 * 1.7) / 770.0)
                + 0.16 * np.exp(-((x - 94.0) ** 2 + (y - 45.0) ** 2) / 320.0)
            )
            matte = np.clip(
                (low.astype(np.float32) * 0.7 + np.array([41, 27, 12]))
                * tone[..., None],
                0,
                255,
            ).astype(np.uint8)
            self.bg = cv2.resize(matte, (self.w, self.h), interpolation=cv2.INTER_CUBIC)
        # Pre-filter at the source, oversample once. This avoids interpolating
        # directly across very coarse pixels when tracking into a small print.
        factor = max(
            1,
            min(
                3,
                round(
                    min(
                        self.w / self.pw / min(k[0][2] for k in self.keys),
                        3000 / self.pw,
                        3000 / self.ph,
                    )
                ),
            ),
        )
        self.src = (
            cv2.resize(
                source_bgr,
                (self.pw * factor, self.ph * factor),
                interpolation=cv2.INTER_LANCZOS4,
            )
            if factor > 1
            else source_bgr.copy()
        )
        self.ph, self.pw = self.src.shape[:2]

    def pose(self, frame):
        i = bisect_right(self.times, frame) - 1
        if i < 0:
            return tuple(self.keys[0][0])
        a, ease = self.keys[i]
        if i + 1 == len(self.keys):
            return tuple(a)
        b = self.keys[i + 1][0]
        u = (frame - self.times[i]) / (self.times[i + 1] - self.times[i])
        if ease == "smooth":
            u = u * u * (3 - 2 * u)
        elif ease == "out":
            u = 1 - (1 - u) ** 3
        elif ease == "in":
            u = u**3
        v = [v + (w - v) * u for v, w in zip(a, b)]
        v[2] = math.exp(math.log(a[2]) * (1 - u) + math.log(b[2]) * u)
        return tuple(v)

    def render(self, frame):
        x, y, span, ang = self.pose(frame)
        scale = self.w / (self.pw * span)
        M = cv2.getRotationMatrix2D((0, 0), ang, scale)
        M[:, 2] = np.array([(self.w - 1) / 2, (self.h - 1) / 2]) - M[:, :2] @ np.array(
            [x * self.pw - 0.5, y * self.ph - 0.5]
        )
        canvas = self.bg.copy()
        # Soft contact shadow follows the same projected print as the camera.
        pts = (
            np.array([[0, 0], [self.pw, 0], [self.pw, self.ph], [0, self.ph]])
            @ M[:, :2].T
            + M[:, 2]
        )
        s = 8
        sw, sh = max(1, self.w // s), max(1, self.h // s)
        mask = np.zeros((sh, sw), np.uint8)
        shape = np.rint(((pts + [0, self.h * 0.024]) / s) * 16).astype(np.int32)
        cv2.fillConvexPoly(mask, shape, 149, cv2.LINE_AA, shift=4)
        mask = cv2.GaussianBlur(mask, (0, 0), max(0.5, self.h * 0.022 / s))
        shade = cv2.resize(255 - mask, (self.w, self.h))
        cv2.multiply(
            canvas, cv2.cvtColor(shade, cv2.COLOR_GRAY2BGR), canvas, scale=1 / 255
        )
        return cv2.warpAffine(
            self.src,
            M,
            (self.w, self.h),
            dst=canvas,
            flags=cv2.INTER_LINEAR,
            borderMode=cv2.BORDER_TRANSPARENT,
        )


def reveal_light(frame, duration, source, destination, center=(0.5, 0.32)):
    """Small 480x270 exposure mask. Bloom out from the previous point of interest.
    Parameters use luma codes 0–255 from the endpoint comparison. Apply before titles."""
    if duration <= 0 or not (0 <= source <= 255 and 0 <= destination <= 255):
        raise ValueError("invalid reveal parameters")
    u = np.clip(float(frame) / duration, 0.0, 1.0)
    g = u * u * (3.0 - 2.0 * u)
    y, x = np.ogrid[0:1:270j, 0:1:480j]
    r = (x - center[0]) ** 2 + (0.65 * (y - center[1])) ** 2
    gain = min(1.0, max(0.24, (source + 12.0) / max(destination, 1.0)))
    m = g + (1.0 - g) * (gain + (1.0 - gain) * 0.83 * np.exp(-r / (0.023 + g * 0.28)))
    return np.rint(255 * m).astype(np.uint8)
