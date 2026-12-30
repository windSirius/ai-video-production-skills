"""A-shot SDR grade. Sample once per edit, reuse that plan for every frame.

Inputs/outputs are full-range uint8 BGR after decoding; leave limited-range
YUV conversion to the encoder. Apply before B/C overlays. A protection matte
of 255 preserves original pixels, 0 applies the complete look.
"""

from functools import lru_cache
import json
import math
from pathlib import Path
import stat
import subprocess

import cv2
import numpy as np


# Midtone offset, contrast, BGR shadow and highlight biases, chroma retention.
LOOKS = {
    "neutral": (0, 0, (0, 0, 0), (0, 0, 0), 1.00),
    "myth": (1, 9, (5, 0, -4), (-8, 2, 9), 0.98),
    "memory": (6, -6, (3, 2, 5), (-10, 3, 9), 0.96),
    "archive": (2, -3, (-4, 0, 4), (-10, 1, 9), 0.88),
    "abyss": (-3, 8, (10, -3, 4), (5, 2, -3), 0.99),
    "political": (-1, 5, (7, 2, -5), (2, 0, -1), 0.90),
}
SCHEMA = "fox_cine_grade_v1"


def _run(*args):
    p = subprocess.run(args, stdin=subprocess.DEVNULL, capture_output=True, timeout=90)
    if p.returncode:
        raise ValueError(p.stderr.decode("utf-8", "replace")[-600:] or "素材解码失败")
    return p.stdout


def _sample(path, start, end):
    file = Path(path).expanduser().resolve(strict=True)
    st = file.stat()
    if not stat.S_ISREG(st.st_mode) or getattr(st, "st_flags", 0) & 0x40000000:
        raise ValueError("仅支持本机已下载的素材")
    args = ["-v", "error", "-protocol_whitelist", "file,pipe"]
    probe = json.loads(
        _run(
            "ffprobe",
            *args,
            "-select_streams",
            "v:0",
            "-show_entries",
            "stream=duration,color_transfer,color_space,color_primaries,color_range",
            "-of",
            "json",
            str(file),
        )
    )
    if not probe.get("streams"):
        raise ValueError("未找到视频流")
    source = probe["streams"][0]
    if source.get("color_transfer") in ("smpte2084", "arib-std-b67") or any(
        v.startswith("bt2020")
        for v in (source.get("color_primaries", ""), source.get("color_space", ""))
    ):
        raise ValueError("仅支持 SDR，HDR 或广色域片源须先通过色彩转换复核")
    if "duration" in source and end > float(source["duration"]) + 0.05:
        raise ValueError("调色区间超出视频时长")
    step = max((end - start) / 12, 1 / 24)
    filters = (
        f"select=isnan(prev_selected_t)+gte(t-prev_selected_t\\,{step:.8f}),"
        "scale=256:144:flags=area,format=bgr24"
    )
    raw = _run(
        "ffmpeg",
        "-nostdin",
        *args,
        "-ss",
        str(start),
        "-t",
        str(end - start),
        "-i",
        str(file),
        "-map",
        "0:v:0",
        "-an",
        "-sn",
        "-dn",
        "-vf",
        filters,
        "-fps_mode",
        "passthrough",
        "-frames:v",
        "12",
        "-f",
        "rawvideo",
        "-",
    )
    if not raw:
        raise ValueError("调色区间没有可读画面")
    return np.frombuffer(raw, np.uint8).reshape(-1, 144, 256, 3), source


def _stats(frames):
    # Ignore likely border UI, letterboxing and subtitles. Median over samples
    # reduces the effect of single-frame sword flashes and black transitions.
    rgb = frames[:, 8:117, 10:246, :].astype(np.float32)
    y = rgb @ np.array([0.0722, 0.7152, 0.2126], np.float32)
    pct = np.percentile(y, [2, 10, 50, 90, 98], axis=(1, 2))
    lo, p10, mid, p90, hi = np.median(pct, axis=1)
    # Use low-chroma light grays only. A strongly colored scene shouldn't be
    # forced toward neutral gray if we have no evidence of a white reference.
    gray = (np.ptp(rgb, axis=-1) <= 19) & (y > 108) & (y < 235)
    reliable = float(gray.mean()) >= 0.015
    cast = np.median((rgb - y[..., None])[gray], axis=0) if reliable else np.zeros(3)
    out = dict(
        p02=lo,
        median=mid,
        spread=p90 - p10,
        p98=hi,
        black_pct=(y <= 1).mean() * 100,
        white_pct=(y >= 254).mean() * 100,
        gray_pct=gray.mean() * 100,
        median_swing=np.ptp(pct[2]),
    )
    return {
        **{k: round(float(v), 3) for k, v in out.items()},
        "frames": int(len(frames)),
        "cast_bgr": [round(float(x), 3) for x in cast],
        "wb_reliable": bool(reliable),
    }


def _adjust(stats, look, reference):
    offset, contrast, shadows, lights, saturation = LOOKS[look]
    notes = []
    target = reference["stats"] if reference else None
    if target:
        # Match to the reference's source, then give both the same look.
        # Never stack a reference's creative grade onto a candidate.
        delta = target["median"] - stats["median"]
        exposure = float(np.clip(0.35 * delta, -10, 10))
        slope = float(np.clip((target["spread"] - stats["spread"]) * 0.15, -6, 6))
        if abs(delta) > 50:
            notes.append("参考镜头亮度差异大，已限制修正量，检查昼夜与场景意图")
    else:
        exposure = float(np.clip((114 - stats["median"]) * 0.11, -6, 6))
        slope = 0.0
    if stats["median_swing"] > 65:
        notes.append("片内亮度变化明显，请检查切点与闪光，沿用固定曲线")
    if stats["black_pct"] >= 5 or stats["white_pct"] >= 3:
        notes.append("大片纯黑或纯白，原片已丢失的细节无法靠调色恢复")
    if not stats["wb_reliable"] or (target and not target["wb_reliable"]):
        balance = np.zeros(3)
        notes.append("缺少可信中性灰，保留场景原色偏")
    else:
        base = np.array(target["cast_bgr"]) if target else np.zeros(3)
        balance = np.clip((base - np.array(stats["cast_bgr"])) * 0.32, -3, 3)
    # Fade and near-solid shots are intentional. No auto correction on them.
    if stats["spread"] < 18 or stats["median"] < 14 or stats["median"] > 242:
        exposure = slope = 0.0
        balance[:] = 0
        notes.append("近纯色或极端明暗，已停用自动校正")
    return {
        "exposure_code": round(exposure + offset, 3),
        "contrast": round(contrast + slope, 3),
        "balance_bgr": [round(float(x), 3) for x in balance],
        "shadows_bgr": list(shadows),
        "lights_bgr": list(lights),
        "saturation": saturation,
    }, notes


def plan(path, start_s, end_s, *, look="neutral", reference=None):
    """Return a JSON-safe shot plan. Times in source seconds, end exclusive."""
    if look not in LOOKS:
        raise ValueError("未知调色风格 " + str(look))
    start, end = float(start_s), float(end_s)
    if not (math.isfinite(start) and math.isfinite(end) and 0 <= start < end):
        raise ValueError("调色起止时间无效")
    if reference is not None and (
        not isinstance(reference, dict)
        or reference.get("schema") != SCHEMA
        or "stats" not in reference
    ):
        raise ValueError("调色参考须为已生成的镜头方案")
    frames, source = _sample(path, start, end)
    stats = _stats(frames)
    adj, notes = _adjust(stats, look, reference)
    return {
        "schema": SCHEMA,
        "look": look,
        "start_s": start,
        "end_s": end,
        "source_color": source,
        "stats": stats,
        "adjustments": adj,
        "matched": reference is not None,
        "warnings": notes,
    }


@lru_cache(maxsize=256)
def _curve(offset, contrast, balance, shadows, lights, saturation):
    x = np.arange(256, dtype=np.float64)[:, None] / 255.0
    bias = (1 - x) * np.array(shadows) + x * np.array(lights) + np.array(balance)
    adjustment = 4 * x * (1 - x) * (offset + (2 * x - 1) * contrast + bias)
    # Smooth fixed endpoints; all presets are monotone and map black & white
    # exactly to themselves, including when exposure matching reaches its cap.
    table = np.rint(x * 255 + adjustment)
    if (
        table.shape != (256, 3)
        or not np.all(np.diff(table, axis=0) >= 0)
        or not (0 < saturation <= 1)
    ):
        raise ValueError("调色曲线无效")
    matrix = np.eye(3) * saturation + (1 - saturation) * np.array(
        [0.0722, 0.7152, 0.2126]
    )
    return table.astype(np.uint8)[None, :, :], matrix.astype(np.float32)


def apply(frame_bgr, plan, mask=None):
    """Grade a single BGR frame, never mutate the input. Mask is HxW uint8."""
    if plan.get("schema") != SCHEMA:
        raise ValueError("调色方案版本不匹配")
    if frame_bgr.ndim != 3 or frame_bgr.shape[2] != 3 or frame_bgr.dtype != np.uint8:
        raise ValueError("需要 H×W×3 的 uint8 BGR 帧")
    a = plan["adjustments"]
    lut, matrix = _curve(
        a["exposure_code"],
        a["contrast"],
        tuple(a["balance_bgr"]),
        tuple(a["shadows_bgr"]),
        tuple(a["lights_bgr"]),
        a["saturation"],
    )
    out = cv2.LUT(frame_bgr, lut)
    if a["saturation"] != 1:
        out = cv2.transform(out, matrix)
    if mask is not None:
        if mask.shape != frame_bgr.shape[:2] or mask.dtype != np.uint8:
            raise ValueError("保护遮罩应为 H×W 的 uint8 单通道图")
        if cv2.countNonZero(cv2.inRange(mask, 1, 254)):
            alpha = mask.astype(np.float32) / 255
            out = cv2.blendLinear(frame_bgr, out, alpha, 1 - alpha)
        else:
            cv2.copyTo(frame_bgr, mask, out)
    return out
