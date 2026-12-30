"""Seekable narrative flows for a transparent B track. All times are frame numbers.

An edge begins drawing at start, reaches its target at end and remains active
until an optional cut. Use FOX_CINE_FONT or font_path for a custom CJK face.
No episode art, disk cache, display server or external services required.
"""

import math
import os
from pathlib import Path
import re

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFont


def _ease(t):
    t = max(0.0, min(1.0, t))
    return t * t * (3 - 2 * t)


def _frame(i):
    if type(i) is not int or i < 0:
        raise ValueError("时间须为非负整数帧")
    return i


def _ink(rgb, opacity=1.0):
    # OpenCV renders four independent channels. Keep premultiplied until the
    # last pass so blurring a glow cannot deposit a black edge on light footage.
    return (*[int(round(x * opacity)) for x in rgb], int(round(255 * opacity)))


# Prefer the Simplified Chinese face in the standard font collections.
_FONTS = (
    ("/System/Library/Fonts/STHeiti Medium.ttc", 1),
    ("/System/Library/Fonts/PingFang.ttc", 0),
    ("/System/Library/Fonts/Supplemental/Songti.ttc", 6),
    ("/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc", 2),
    ("/usr/share/fonts/opentype/noto/NotoSansCJKsc-Regular.otf", 0),
    ("/usr/share/fonts/truetype/wqy/wqy-zenhei.ttc", 0),
    ("C:/Windows/Fonts/msyh.ttc", 0),
)


def _covers(font, text):
    # Test each actual glyph against the font's missing-glyph box (or blank).
    missing = bytes(font.getmask("\U0010ffff"))
    for char in set(text):
        if not char.isspace():
            mask = font.getmask(char)
            if mask.getbbox() is None or bytes(mask) == missing:
                return False
    return True


def _font(font_path, size, text):
    custom = font_path or os.getenv("FOX_CINE_FONT")
    paths = [(custom, 0)] if custom else _FONTS
    for path, index in paths:
        if not Path(path).is_file():
            continue
        try:
            font = ImageFont.truetype(str(path), size, index=index)
        except OSError:
            continue
        if _covers(font, text):
            return font
    if not custom:
        font = ImageFont.load_default(size=size)
        if _covers(font, text):
            return font
    raise ValueError(
        "找不到覆盖标签文字的字体。请设置 FOX_CINE_FONT 指向包含所需字形的字体文件，"
        "或在 Ubuntu 安装 fonts-noto-cjk。"
    )


class Flow:
    def __init__(self, width, height, nodes, edges, fps=60, *, font_path=None):
        if (
            type(width) is not int
            or type(height) is not int
            or min(width, height) < 96
            or not (0 < fps <= 240)
        ):
            raise ValueError("请检查画布和帧率")
        self.w, self.h, self.fps = width, height, fps
        self.scale = min(height, width * 9 / 16) / 720
        self.r = max(5, round(25 * self.scale))
        self.nodes = {}
        self.routes = []
        for n in nodes:
            k = n["id"]
            if not k or k in self.nodes or not all(0 <= n[t] <= 1 for t in ("x", "y")):
                raise ValueError("节点 ID 重复或坐标越界")
            x = round(n["x"] * (width - 1))
            y = round(n["y"] * (height - 1))
            if min(x, y, width - x, height - y) < self.r or any(
                np.linalg.norm(np.array([x, y]) - v["xy"]) < 2.4 * self.r
                for v in self.nodes.values()
            ):
                raise ValueError("节点过近或超出画面安全区")
            color = n.get("color", "#E9C87A")
            if not re.fullmatch("#[a-fA-F0-9]{6}", color):
                raise ValueError("颜色应为 #RRGGBB")
            rgb = np.array(list(bytes.fromhex(color[1:])), float)
            self.nodes[k] = dict(
                xy=np.array([x, y]),
                rgb=rgb,
                start=_frame(n.get("start", 0)),
                label=n.get("label", ""),
            )
        for j, e in enumerate(edges):
            a, b = e["a"], e["b"]
            start, end = _frame(e["start"]), _frame(e["end"])
            cut = e.get("cut")
            if a not in self.nodes or b not in self.nodes or a == b or end <= start:
                raise ValueError("请检查边的端点及时间")
            if cut is not None and _frame(cut) < start:
                raise ValueError("切断不能早于开始")
            src, dst = self.nodes[a], self.nodes[b]
            v = dst["xy"] - src["xy"]
            d = np.linalg.norm(v)
            perp = np.array([-v[1], v[0]]) / d
            t = np.linspace(0, 1, 129)[:, None]
            bend = float(
                e.get("bend", 0.13 if (src["xy"][1] + dst["xy"][1]) > height else -0.13)
            )
            if not math.isfinite(bend) or abs(bend) > 0.75:
                raise ValueError("弧度超出范围")
            # Limit the quadratic Bezier handle so diagonals stay in frame.
            mid = (src["xy"] + dst["xy"]) / 2
            ctrl = np.clip(
                mid + 2 * d * bend * perp, self.r, [width - self.r, height - self.r]
            )
            path = (1 - t) ** 2 * src["xy"] + 2 * t * (1 - t) * ctrl + t**2 * dst["xy"]
            hues = src["rgb"] * (1 - t) + dst["rgb"] * t
            self.routes.append((a, b, start, end, cut, path, hues, perp, j))
        self.labels = {}
        self._labels(font_path)

    def _labels(self, font_path):
        busy = []
        for n in self.nodes.values():
            x, y = n["xy"]
            r = self.r + 3
            busy.append((x - r, y - r, x + r, y + r))
        for k, n in self.nodes.items():
            s = n["label"]
            if not isinstance(s, str) or not s.isprintable():
                raise ValueError("标签应为单行可打印文本")
            if not s:
                continue
            x, y = n["xy"]
            options = []
            # At small canvas sizes, a four-way fork can occupy all immediate
            # label positions. Try one more ring before reporting a collision.
            for scale, spacing in (
                (1.0, 1.65),
                (0.88, 1.65),
                (0.75, 1.65),
                (0.75, 2.5),
            ):
                font = _font(font_path, max(11, round(self.scale * 35 * scale)), s)
                line = max(1, round(2 * self.scale))
                left, t, r, b = font.getbbox(s, stroke_width=line)
                w, h = r - left + 6, b - t + 6
                gap = self.r * spacing
                for order, (mx, my) in enumerate(
                    (
                        (x, y + gap + h / 2),
                        (x, y - gap - h / 2),
                        (x - gap - w / 2, y),
                        (x + gap + w / 2, y),
                    )
                ):
                    x0, y0 = round(mx - w / 2), round(my - h / 2)
                    x1, y1 = x0 + w, y0 + h
                    if min(x0, y0, self.w - x1, self.h - y1) < 4:
                        continue
                    if any(
                        x0 < d + 4 and x1 > a - 4 and y0 < e + 4 and y1 > b0 - 4
                        for a, b0, d, e in busy
                    ):
                        continue
                    pad = max(3, self.r * 0.42)
                    if any(
                        np.any(
                            (p[:, 0] >= x0 - pad)
                            & (p[:, 0] <= x1 + pad)
                            & (p[:, 1] >= y0 - pad)
                            & (p[:, 1] <= y1 + pad)
                        )
                        for p in (route[5] for route in self.routes)
                    ):
                        continue
                    options.append((order, (x0, y0, x1, y1)))
                if options:
                    break
            if not options:
                raise ValueError(f"标签 {s} 无安全位置，请移动节点或缩短文字")
            _, box = min(options)
            busy.append(box)
            img = Image.new("RGBA", (w, h))
            ImageDraw.Draw(img).text(
                (3 - left, 3 - t),
                s,
                font=font,
                fill=(255, 247, 222, 255),
                stroke_width=line,
                stroke_fill=(8, 12, 21, 245),
            )
            self.labels[k] = (box, np.asarray(img).astype(np.float32))

    def render(self, frame):
        f = _frame(frame)
        base = np.zeros((self.h, self.w, 4), np.uint8)
        hot = np.zeros_like(base)
        s = self.scale
        activation = {
            k: _ease((f - n["start"] + 1) / (self.fps * 0.22))
            if f >= n["start"]
            else 0.0
            for k, n in self.nodes.items()
        }

        def dot(xy, rgb, r, a, layer=hot):
            cv2.circle(
                layer,
                tuple(np.rint(xy * 16).astype(int)),
                max(8, round(r * 16)),
                _ink(rgb, a),
                -1,
                cv2.LINE_AA,
                4,
            )

        pulse = dict.fromkeys(self.nodes, 0.0)
        for a, b, start, end, cut, path, hues, normal, j in self.routes:
            if f < start:
                continue
            released = 0 if cut is None else _ease((f - cut + 1) / (0.44 * self.fps))
            if released >= 1:
                continue
            opacity = (1 - released) * activation[a]
            age = (f - start) / self.fps
            pos = _ease(
                (min(f, cut if cut is not None else f) - start + 1) / (end - start + 1)
            )
            tip = round(pos * 128)
            if tip < 1:
                continue
            t = np.arange(tip + 1) / 128
            gap = np.abs(t - pos * 0.51) >= released * 0.54
            ids = np.flatnonzero(gap)
            for strand in (1, -1, 0):
                disp = (
                    strand
                    * s
                    * (6 + released * 10)
                    * np.sin(t * np.pi)
                    * np.sin(t * np.pi * 3 - age * 1.8 + j)
                )
                xy = np.rint((path[: tip + 1] + disp[:, None] * normal) * 16).astype(
                    np.int32
                )
                intensity = 0.37 if strand else 0.84
                rgb = hues if strand else hues * 0.76 + 255 * 0.24
                colors = np.rint(rgb * (opacity * intensity)).astype(np.uint8).tolist()
                alpha = round(255 * opacity * intensity)
                for i in ids[ids < tip]:
                    if not gap[i + 1]:
                        continue
                    cv2.line(
                        base,
                        tuple(xy[i]),
                        tuple(xy[i + 1]),
                        (*colors[i], alpha),
                        max(1, round(s * (1 if strand else 2))),
                        cv2.LINE_AA,
                        4,
                    )
            for q in range(14):
                v = (q * 0.61803398875 + age * 0.44 + j * 0.13) % 1
                m = round(v * 128)
                if m >= tip or not gap[m]:
                    continue
                swing = (
                    math.sin(age * 1.8 + q * 7)
                    * s
                    * (4 + 7 * (q % 3) / 2 + released * 17)
                )
                dot(
                    path[m] + normal * swing,
                    hues[m] * 0.55 + 255 * 0.45,
                    s * (1.25 + 0.45 * (q % 3)),
                    opacity * (0.44 + 0.52 * math.sin(v * math.pi)),
                )
            if pos < 1 and gap[-1]:
                dot(path[tip], hues[tip] * 0.4 + 255 * 0.6, 4.3 * s, opacity)
            pulse[b] = max(
                pulse[b], opacity * max(0.0, 1 - abs(f - end) / (0.31 * self.fps))
            )
        for k, n in self.nodes.items():
            a = activation[k]
            if not a:
                continue
            xy = tuple(n["xy"])
            c = n["rgb"]
            hotness = pulse[k]
            r = round(self.r * (0.76 + 0.24 * a + 0.14 * hotness))
            cv2.circle(base, xy, r, _ink((9, 18, 28), a * 0.94), -1, cv2.LINE_AA)
            cv2.circle(
                base, xy, r, _ink(c, a * 0.74), max(1, round(1.5 * s)), cv2.LINE_AA
            )
            start = (f / self.fps * 24 + n["xy"][1]) % 360
            for angle in (start, start + 180):
                cv2.ellipse(
                    base,
                    xy,
                    (r + 3, r + 3),
                    0,
                    angle,
                    angle + 68,
                    _ink(c, a * 0.71),
                    1,
                    cv2.LINE_AA,
                )
            for scale, mix in ((0.59, 0), (0.47, 0.19), (0.32, 0.42), (0.17, 0.91)):
                dot(
                    n["xy"] + np.array([-0.09, -0.11]) * r * mix,
                    c * (1 - mix) + 255 * mix,
                    r * scale,
                    a,
                    base,
                )
        # Soft halo uses a quarter-resolution buffer. External alpha stays zero.
        buf = cv2.add(base, hot)
        low = cv2.resize(
            cv2.addWeighted(base, 0.38, hot, 1.0, 0),
            (self.w // 4, self.h // 4),
            interpolation=cv2.INTER_AREA,
        )
        glow = cv2.GaussianBlur(low, (0, 0), max(1, 3.7 * s))
        buf = cv2.addWeighted(buf, 1, cv2.resize(glow, (self.w, self.h)), 0.88, 0)
        for k, (box, img) in self.labels.items():
            if activation[k] <= 0:
                continue
            x, y, x1, y1 = box
            patch = buf[y:y1, x:x1]
            alpha = img[:, :, 3:4] * (activation[k] / 255)
            patch[:, :, :3] = np.rint(
                img[:, :, :3] * alpha + patch[:, :, :3] * (1 - alpha)
            )
            patch[:, :, 3:4] = np.rint(255 * alpha + patch[:, :, 3:4] * (1 - alpha))
        # Unpremultiply only inside the footprint. All channel math is RGB.
        index = buf[:, :, 3] > 0
        active = buf[index].astype(np.float32)
        active[:, :3] = np.minimum(255, np.rint(active[:, :3] * 255 / active[:, 3:4]))
        buf[index] = active.astype(np.uint8)
        return buf
