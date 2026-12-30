"""Bounded, read-only continuity analysis for the library CLI and stdio tools.

The host resolves every ref through the same allowlist as preview_frames.
A short-lived, isolated vision interpreter performs the heavier decoding.
"""

from __future__ import annotations

import json
import math
import os
from pathlib import Path
import signal
import subprocess
import sys


LOOKS = ("neutral", "memory", "myth", "abyss", "archive", "political")
TIMEOUT = 75


def _python():
    # Never accept an executable path from a tool argument or a project manifest.
    import importlib.util

    configured = os.environ.get("FOXJIU_CINE_PYTHON")
    dedicated = Path.home() / ".local/share/foxjiu/cine-venv/bin/python"
    if configured:
        binary = Path(configured).expanduser()
    elif all(importlib.util.find_spec(name) is not None for name in ("numpy", "cv2")):
        binary = Path(sys.executable)
    else:
        binary = dedicated
    if (
        not binary.is_absolute()
        or not binary.is_file()
        or not os.access(binary, os.X_OK)
    ):
        raise ValueError("未找到视觉环境，请安装 requirements-cine.txt 或配置 FOXJIU_CINE_PYTHON")
    return str(binary)


def _validate(item):
    if not isinstance(item, dict) or set(item) != {"ref", "start_s", "end_s"}:
        raise ValueError("每段仅接受 ref、start_s、end_s")
    a, b = item["start_s"], item["end_s"]
    if not isinstance(item["ref"], str) or not 1 <= len(item["ref"]) <= 4096:
        raise ValueError("需要本机索引引用或工作区绝对视频路径")
    if (
        not all(
            type(s) in (float, int) and 0 <= s <= 86400 and math.isfinite(s)
            for s in (a, b)
        )
        or not 0.2 - 1e-9 <= b - a <= 30 + 1e-9
    ):
        raise ValueError("文件起止秒数须在 0–86400 内，每段时长 0.2–30 秒")


def _identity(path):
    st = path.stat()
    if not path.is_file() or getattr(st, "st_flags", 0) & 0x40000000:
        raise ValueError("文件非本地常规视频，未取回云端素材")
    return [st.st_dev, st.st_ino, st.st_size, st.st_mtime_ns]


def _run(payload):
    command = [_python(), "-I", "-B", str(Path(__file__).resolve())]
    with subprocess.Popen(
        command,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        start_new_session=True,
    ) as proc:
        try:
            data, _ = proc.communicate(
                json.dumps(payload, allow_nan=False, ensure_ascii=False).encode(),
                timeout=TIMEOUT,
            )
        except subprocess.TimeoutExpired as exc:
            try:
                os.killpg(proc.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            proc.communicate()
            raise ValueError("镜头分析超过 75 秒，已停止解码，请缩短时间范围") from exc
        if proc.returncode or not data or len(data) > 300000:
            raise ValueError("视觉环境执行失败，请检查独立解释器、OpenCV 和 FFmpeg")
    result = json.loads(data)
    if "error" in result:
        raise ValueError(result["error"])
    return result


def analyze_sequence(lib, ref, start_s, end_s, candidates=None, look="neutral"):
    """Rank semantically eligible follow-up shots on visible continuity only."""
    from fox_production import target

    if look not in LOOKS:
        raise ValueError("不支持的调色方案")
    if candidates is None:
        candidates = []
    if not isinstance(candidates, list) or len(candidates) > 4:
        raise ValueError("一次最多比较 4 个候选镜头")
    entries = [dict(ref=ref, start_s=start_s, end_s=end_s), *candidates]
    for item in entries:
        _validate(item)
    if sum(item["end_s"] - item["start_s"] for item in entries) > 50 + 1e-8:
        raise ValueError("所有区间总时长不得超过 50 秒")
    files = []
    for item in entries:
        path, _, _ = target(lib, item["ref"], "source", [item["start_s"]])
        if path.suffix.lower() not in {
            ".mp4",
            ".m4v",
            ".mov",
            ".mkv",
            ".avi",
            ".flv",
            ".webm",
            ".ts",
        }:
            raise ValueError("镜头分析仅支持本机视频")
        files.append({**item, "path": str(path), "identity": _identity(path)})
    return _run({"files": files, "look": look, "workspace": str(lib.root)})


def _worker(payload):
    from fox_cine_motion import analyze, match
    from fox_cine_grade import plan
    from fox_library import Library

    lib = Library(payload["workspace"])

    result = dict(
        schema="fox_cine_read_v1",
        ranked=[],
        warnings=[],
        sample_step_s=0.1,
        note="按上个片段末镜与各候选首镜排序，分数只反映运动、重心和色光连续性。切点为 10 fps 采样估计。仅返回边界镜头调色建议，不改动媒体，不推断角色、授权或审批。",
    )
    previous = None
    for index, item in enumerate(payload["files"]):
        path = Path(item["path"])
        if (
            lib.location(item["path"]) != "local"
            or path.resolve(strict=True) != path
            or _identity(path) != item["identity"]
        ):
            raise ValueError("原片状态已改变，请重新检索")
        d = analyze(path, item["start_s"], item["end_s"], width=384)
        shot = d["shots"][0 if index else -1]
        info = {k: item[k] for k in ("ref", "start_s", "end_s")}
        info.update(shot_count=len(d["shots"]), cuts_s=d["cuts_s"], shot=shot)
        if index:
            info.update(match(previous["shot"], shot))
            info["candidate_index"] = index
        if len(d["shots"]) > 1:
            result["warnings"].append(f"片段 {index} 存在多个镜头，请用原画面核实边界")
        if shot["confidence"] < 0.25:
            result["warnings"].append(f"片段 {index} 的全局运动不确定")
        if d["adjacent_changes_s"]:
            result["warnings"].append(
                f"片段 {index} 存在连续强变化，需复核快速转场或闪光"
            )
        try:
            info["grade"] = plan(
                path,
                shot["start_s"],
                shot["end_s"],
                look=payload["look"],
                reference=previous["grade"] if previous else None,
            )
        except ValueError as exc:
            info["grade"] = None
            result["warnings"].append(f"片段 {index} 跳过调色建议，{str(exc)[:160]}")
        if _identity(path) != item["identity"]:
            raise ValueError("分析期间素材已改变，未使用该结果")
        if index:
            result["ranked"].append(info)
        else:
            previous = info
            info["timeline"] = [
                {
                    k: s[k]
                    for k in ("start_s", "end_s", "motion", "confidence", "stability")
                }
                for s in d["shots"]
            ]
            result["reference"] = info
    result["ranked"].sort(key=lambda x: -x["score"])
    return result


if __name__ == "__main__":
    if "--help" in sys.argv or "-h" in sys.argv:
        print("Internal analysis worker. Use workflow.py library cine --help.")
        sys.exit(0)
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    try:
        out = _worker(json.loads(sys.stdin.buffer.read(200000)))
        print(json.dumps(out, allow_nan=False, ensure_ascii=False))
    except (
        ValueError,
        OSError,
        KeyError,
        ImportError,
        subprocess.SubprocessError,
    ) as exc:
        print(json.dumps({"error": str(exc)[:320]}))
