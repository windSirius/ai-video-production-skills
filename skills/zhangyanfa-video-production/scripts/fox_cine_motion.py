"""Read-only shot descriptors and continuity ranking, in absolute video seconds.

dx_s/dy_s measure apparent image translation (right/down positive) per second
in frame widths/heights. Positive log scale is a push in. A shared transform
is evidence of global motion, not knowledge of lens, face, gaze or identity.
Use semantic search first; this score ranks continuity for eligible candidates.
"""

from __future__ import annotations

import json
import math
from pathlib import Path
import subprocess
from threading import Timer

import cv2
import numpy as np


_INPUT = [
    "-v",
    "error",
    "-protocol_whitelist",
    "file",
    "-format_whitelist",
    "mov,matroska,avi,mpegts,flv",
]
_VEC = ("dx_s", "dy_s", "zoom_s", "roll_deg_s")


def _probe(path):
    if not path.is_file() or getattr(path.stat(), "st_flags", 0) & 0x40000000:
        raise ValueError("原片未在本机，跳过云端占位文件")
    try:
        data = json.loads(
            subprocess.check_output(
                [
                    "ffprobe",
                    *_INPUT,
                    "-select_streams",
                    "v:0",
                    "-show_entries",
                    "format=duration:stream=width,height,duration:stream_side_data=rotation",
                    "-of",
                    "json",
                    "-i",
                    str(path),
                ],
                timeout=15,
                stderr=subprocess.DEVNULL,
            )
        )
        v = data["streams"][0]
        w, h = int(v["width"]), int(v["height"])
        if any(int(s.get("rotation", 0)) % 180 for s in v.get("side_data_list", [])):
            w, h = h, w
        d = float(v.get("duration") or data["format"]["duration"])
        if (
            min(w, h) < 12
            or max(w, h) > 16384
            or not 0.125 <= w / h <= 8
            or not math.isfinite(d)
        ):
            raise ValueError()
        return d, w, h
    except (
        OSError,
        ValueError,
        KeyError,
        IndexError,
        subprocess.SubprocessError,
    ) as exc:
        raise ValueError("无法读取本地素材的画幅或时长") from exc


def _frames(path, start, end, fps, w, h):
    count = math.ceil((end - start) * fps - 1e-8)
    cmd = [
        "ffmpeg",
        "-nostdin",
        *_INPUT,
        "-threads",
        "3",
        "-ss",
        str(start),
        "-i",
        str(path),
        "-map",
        "0:v:0",
        "-an",
        "-sn",
        "-dn",
        "-vf",
        f"fps={fps}:start_time=0:round=up,scale={w}:{h}:flags=area",
        "-frames:v",
        str(count),
        "-pix_fmt",
        "bgr24",
        "-f",
        "rawvideo",
        "-",
    ]
    with subprocess.Popen(
        cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL
    ) as proc:
        timer = Timer(30 + (end - start) * 3, proc.kill)
        timer.daemon = True
        timer.start()
        try:
            for idx in range(count):
                raw = proc.stdout.read(w * h * 3)
                if len(raw) != w * h * 3:
                    raise ValueError("原片解码不完整，不能生成镜头表")
                yield start + idx / fps, np.frombuffer(raw, np.uint8).reshape(h, w, 3)
            if proc.wait(timeout=10):
                raise ValueError("原片解码失败")
        finally:
            timer.cancel()
            if proc.poll() is None:
                proc.kill()


def _appearance(bgr):
    # Downweight the common bottom subtitle strip. Local contrast relative to
    # neighbours, not an object detector; homogeneous images have no focus.
    small = cv2.resize(bgr, (80, 48), interpolation=cv2.INTER_AREA)
    y = cv2.cvtColor(small, cv2.COLOR_BGR2GRAY)
    contrast = cv2.absdiff(small, cv2.GaussianBlur(small, (0, 0), 4)).mean(axis=2)
    contrast[:2] *= 0.15
    contrast[39:] *= 0.15
    weights = np.maximum(contrast - 4, 0) ** 1.4
    mass = weights.sum()
    xy = (
        [0.5, 0.5]
        if mass < 50
        else [
            round(float(np.dot(weights.sum(axis=i), np.arange(n) + 0.5) / mass / n), 4)
            for i, n in enumerate((80, 48))
        ]
    )
    return {
        "luma": round(float(y.mean()), 2),
        "rgb": [round(float(x), 2) for x in small.mean(axis=(0, 1))[::-1]],
        "focus_xy": xy,
        "focus_confidence": round(min(1.0, float(mass) / 26000), 3),
    }, small


def _flow(a, b, fps):
    # Equalise feature density per spatial cell before RANSAC. This prevents
    # UI edges or one highly detailed moving character dominating the model.
    h, w = a.shape
    pts = cv2.goodFeaturesToTrack(a, 620, 0.008, max(4, w // 70), blockSize=5)
    if pts is None:
        return None
    pts = pts.reshape(-1, 2)
    pts = pts[(pts[:, 1] < 0.84 * h) & (pts[:, 1] > 0.04 * h)]
    cells = (pts[:, 0] * 6 / w).astype(int) + 6 * (pts[:, 1] * 4 / h).astype(int)
    pts = pts[np.concatenate([np.flatnonzero(cells == i)[:10] for i in range(24)])]
    if len(pts) < 10:
        return None
    kw = dict(
        winSize=(21, 21),
        maxLevel=3,
        criteria=(cv2.TERM_CRITERIA_COUNT | cv2.TERM_CRITERIA_EPS, 20, 0.03),
    )
    q, ok, err = cv2.calcOpticalFlowPyrLK(a, b, pts, None, **kw)
    r, rev, _ = cv2.calcOpticalFlowPyrLK(b, a, q, None, **kw)
    good = (
        (ok.ravel() > 0)
        & (rev.ravel() > 0)
        & (err.ravel() < 25)
        & (np.linalg.norm(r - pts, axis=1) < 1.5)
    )
    if good.sum() < 9:
        return None
    X, Y = pts[good], q[good]
    mat, mask = cv2.estimateAffinePartial2D(
        X,
        Y,
        method=cv2.RANSAC,
        ransacReprojThreshold=max(1.25, w * 0.004),
        maxIters=1500,
    )
    if mat is None or mask.sum() < 8:
        return None
    keep = mask.ravel().astype(bool)
    inlier = X[keep] / [w, h]
    grid = np.unique(
        (inlier[:, 0] * 4).astype(int) + 4 * (inlier[:, 1] * 3).astype(int)
    )
    coverage = len(grid) / 12
    border = np.mean(np.any((inlier < 0.25) | (inlier > 0.75), axis=1))
    confidence = (
        keep.mean()
        * min(1.0, keep.sum() / len(pts) * 1.5)
        * min(1.0, coverage / 0.65)
        * min(1.0, border / 0.35)
        * min(1.0, keep.sum() / 24)
    )
    center = np.array([w * 0.5, h * 0.5])
    dx, dy = (mat[:, :2] @ center + mat[:, 2] - center) / [w, h] * fps
    zoom = math.log(max(1e-6, math.hypot(mat[0, 0], mat[1, 0]))) * fps
    angle = math.degrees(math.atan2(mat[1, 0], mat[0, 0])) * fps
    return np.array([dx, dy, zoom, angle, confidence], dtype=float)


def _cut_score(a, b, flow):
    # Accommodate cuts between two compositions of the same palette. Retain
    # fast pans with reliable spatial flow. Time resolution is one sample.
    d = cv2.absdiff(a[2:40], b[2:40]).mean(axis=2)
    if flow is not None and flow[4] >= 0.23:
        return 0.0
    if (d.mean() > 24 and (d > 21).mean() > 0.36) or (
        d.mean() > 15 and (d > 10).mean() > 0.82
    ):
        return float(d.mean())
    return 0.0


def _cut_peaks(candidates):
    # A flash, a whip pan or a moving door can exceed the threshold on
    # several successive samples. Keep the strongest peak, flag the rest.
    peaks = []
    groups = []
    for i, score in candidates:
        if not groups or groups[-1][-1][0] + 1 < i:
            groups.append([])
        groups[-1].append((i, score))
    for group in groups:
        peaks.append(max(group, key=lambda t: t[1])[0])
    return peaks


def _stats(flows):
    if not flows:
        return np.zeros(4), 0.0, 0.0
    arr = np.array(flows)
    valid = arr[arr[:, 4] > 0.13]
    if not len(valid):
        return np.zeros(4), 0.0, 0.0
    vec = np.median(valid[:, :4], axis=0)
    spread = np.linalg.norm((valid[:, :4] - vec) * [1, 1, 0.42, 0.004], axis=1)
    return (
        vec,
        round(float(arr[:, 4].mean()), 3),
        round(float(1 / (1 + np.mean(spread) * 20)), 3),
    )


def _label(vec, conf):
    if conf < 0.15:
        return "全局运动不确定"
    dx, dy, z, a = vec
    moves = []
    if abs(z) > 0.026:
        moves.append("推进" if z > 0 else "拉远")
    if abs(dx) > 0.013 and abs(dx) > 0.45 * abs(dy):
        moves.append("背景右移" if dx > 0 else "背景左移")
    if abs(dy) > 0.017 and abs(dy) > 0.45 * abs(dx):
        moves.append("背景下移" if dy > 0 else "背景上移")
    if abs(a) > 2.0:
        moves.append("顺时针旋转" if a > 0 else "逆时针旋转")
    return " · ".join(moves) or "近静止"


def _summary(flows):
    vec, confidence, stability = _stats(flows)
    return dict(
        zip(_VEC, [round(float(x), 5) for x in vec]),
        confidence=confidence,
        motion=_label(vec, confidence),
        stability=stability,
    )


def _shot(times, looks, flows, end, fps):
    n = max(1, round(0.32 * fps))
    return dict(
        start_s=round(times[0], 6),
        end_s=round(end, 6),
        samples=len(times),
        head={**looks[0], **_summary(flows[:n])},
        tail={**looks[-1], **_summary(flows[-n:])},
        **_summary(flows),
    )


def analyze(path, start_s, end_s, *, fps=10, width=480):
    """Analyze a resident video range [start_s,end_s), split at likely cuts."""
    path = Path(path).expanduser().resolve(strict=True)
    if not all(
        type(x) in (int, float) and math.isfinite(x) for x in [start_s, end_s, fps]
    ) or not (
        0 <= start_s < end_s
        and 0.001 <= end_s - start_s <= 1800
        and 2 <= fps <= 60
        and type(width) is int
        and 160 <= width <= 1280
    ):
        raise ValueError("需要有效的 0–1800 秒片段、2–60 fps 和 160–1280 分析宽度")
    dur, sw, sh = _probe(path)
    if start_s >= dur or end_s > dur + 0.002:
        raise ValueError("片段超出原片时间")
    end_s = min(end_s, dur)
    h = min(1280, max(32, round(width * sh / sw)))
    w = max(32, round(h * sw / sh)) if h == 1280 else width
    shots, times, looks, flows, candidates = [], [], [], [], []
    prev = last = None
    for ts, bgr in _frames(path, start_s, end_s, fps, w, h):
        gray = cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY)
        look, small = _appearance(bgr)
        if prev is not None:
            flow = _flow(prev, gray, fps)
            cut = _cut_score(last, small, flow)
            if cut:
                candidates.append((len(times), cut))
            flows.append(flow if flow is not None else np.zeros(5))
        times.append(ts)
        looks.append(look)
        prev, last = gray, small
    peaks = _cut_peaks(candidates)
    bounds = [0, *peaks, len(times)]
    for a, b in zip(bounds, bounds[1:]):
        end = times[b] if b < len(times) else end_s
        shots.append(_shot(times[a:b], looks[a:b], flows[a : b - 1], end, fps))
    chosen = set(peaks)
    ambiguous = [round(times[i], 6) for i, _ in candidates if i not in chosen]
    return dict(
        schema="fox_cine_motion_v1",
        start_s=start_s,
        end_s=end_s,
        fps=fps,
        width=w,
        height=h,
        sample_step_s=round(1 / fps, 6),
        shots=shots,
        cuts_s=[s["start_s"] for s in shots[1:]],
        adjacent_changes_s=ambiguous,
        note="采样窗口估算全局运动和对比度重心，不判定镜头焦距、角色身份或眼神。切点为候选，精度约一个采样间隔。相邻变化已取最大峰，快速转场与强闪光需复核。",
    )


def match(left, right):
    """Continuity score between a shot's tail and another shot's head."""
    a, b = left["tail"], right["head"]
    av, bv = [np.asarray([p[k] for k in _VEC]) * [1, 1, 0.42, 0.004] for p in (a, b)]
    sa, sb = map(float, map(np.linalg.norm, (av, bv)))
    conf = min(a["confidence"], b["confidence"])
    reasons = []
    if min(sa, sb) > 0.012:
        cosine = float(np.clip(av @ bv / (sa * sb), -1, 1))
        motion = 0.75 * (0.5 + 0.5 * cosine) + 0.25 * min(sa, sb) / max(sa, sb)
        phrase = (
            "运动同向" if cosine > 0.7 else "运动反向" if cosine < -0.4 else "运动转向"
        )
    else:
        motion = 1 / (1 + 8 * abs(sa - sb))
        phrase = "两端接近静止" if max(sa, sb) <= 0.012 else "动静切换"
    reasons.append(phrase if conf >= 0.25 else "全局运动置信度偏低，需看原片")
    motion = 0.5 + (motion - 0.5) * min(1.0, conf / 0.6)
    delta = math.dist(a["focus_xy"], b["focus_xy"])
    focus = 1 - min(1.0, delta / 0.45)
    certainty = min(a["focus_confidence"], b["focus_confidence"])
    focus = 0.5 + (focus - 0.5) * certainty
    reasons.append(
        ("重心接近" if delta < 0.145 else "重心位移明显")
        if certainty > 0.25
        else "纹理不足，重心不确定"
    )
    luma = abs(a["luma"] - b["luma"])
    chroma = math.dist(
        np.asarray(a["rgb"]) - a["luma"], np.asarray(b["rgb"]) - b["luma"]
    )
    reasons.append(
        f"亮度差 {luma:.0f}/255，" + ("色差明显" if chroma > 50 else "色调相近")
    )
    parts = dict(
        motion=motion,
        focus=focus,
        luma=1 - min(1.0, luma / 100),
        color=1 - min(1.0, chroma / 110),
    )
    score = sum(
        parts[k] * w for k, w in dict(motion=42, focus=27, luma=18, color=13).items()
    )
    return dict(
        score=round(float(score), 1),
        reasons=reasons,
        components={k: round(float(v) * 100, 1) for k, v in parts.items()},
        motion_confidence=conf,
        focus_delta=round(delta, 4),
        luma_delta=round(luma, 2),
    )
