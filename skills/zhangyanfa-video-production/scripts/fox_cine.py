"""Offline candidate renderer. Never registers, approves or replaces a production track."""

from __future__ import annotations
import argparse
import os
import contextlib
import hashlib
import json
import math
from pathlib import Path
import shutil
import subprocess as sp
import sys

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parent))


def add_parser(sub):
    c = sub.add_parser("cine", help="依分镜生成调色 A 轨候选、运镜或透明的设定演示")
    c.add_argument("--root", required=True, help="本期项目路径")
    c.add_argument("--plan", required=True, help="分镜 JSON，不接受命令和输出路径")
    c.add_argument("--check", action="store_true", help="只检查分镜、素材和环境")
    c.set_defaults(func=dispatch)


def owned_lock():
    """Forward only the workflow scheduler's shared lock when run as its child."""
    from heavy_job import DEFAULT_LOCK
    import fcntl

    try:
        st = DEFAULT_LOCK.stat()
    except FileNotFoundError:
        return None
    try:
        opened = tuple(int(i) for i in os.listdir("/dev/fd") if i.isdecimal())
    except OSError:
        opened = range(3, 256)
    for fd in opened:
        if fd < 3:
            continue
        try:
            matched = os.path.samestat(os.fstat(fd), st)
        except OSError:
            continue
        if matched:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            return fd
    return None


def dispatch(args):
    from fox_cine_read import _python

    try:
        cmd = [
            _python(),
            "-I",
            "-B",
            str(Path(__file__).resolve()),
            "cine",
            "--root",
            args.root,
            "--plan",
            args.plan,
        ]
        if args.check:
            cmd.append("--check")
        fd = None if args.check else owned_lock()
        return sp.call(cmd, pass_fds=() if fd is None else (fd,))
    except (OSError, ValueError) as err:
        print(str(err), file=sys.stderr)
        return 2


def number(v, lo, hi, integer=False):
    if (
        type(v) not in (int, float)
        or not lo <= v <= hi
        or not math.isfinite(v)
        or (integer and type(v) is not int)
    ):
        raise ValueError(f"数值须在 {lo} 至 {hi} 内" + ("，取整数" if integer else ""))
    return v


def media(lib, ref, picture=False):
    from fox_production import target

    f = target(lib, ref, "source", [0])[0]
    extensions = (
        (".png", ".jpg", ".jpeg", ".webp")
        if picture
        else (".mov", ".mp4", ".m4v", ".mkv", ".avi", ".webm", ".ts")
    )
    if f.suffix.lower() not in extensions:
        raise ValueError("媒体类型错误")
    return f


def prepare(args):
    from fox_library import Library, read, resident
    import workspace_layout as wl
    import numpy

    lib = Library()
    root = Path(args.root).expanduser().resolve()
    config = read(root / "workspace_paths.json")
    key = config["episode_key"]
    base = wl.resolve(root, "cache:review")
    if (
        not base.resolve().is_relative_to(lib.cache)
        or base.resolve() != lib.cache / key / "review"
        or base.is_symlink()
        or root != Path(config["project_root"])
        or wl.doctor(root)["errors"]
    ):
        raise ValueError("请先检查项目和缓存归属")
    file = Path(args.plan).expanduser().resolve()
    if not resident(file) or file.stat().st_size > 2**20:
        raise ValueError("分镜文件应为本机小型 JSON")
    req = read(file)
    w = number(req.get("width", 1920), 640, 2560, True)
    if w % 32:
        raise ValueError("宽度须为 32 的整数倍，输出 16:9")
    h = w * 9 // 16
    fps = number(req.get("fps", 60), 1, 60, True)
    scenes = req["scenes"]
    if not isinstance(scenes, list) or not 1 <= len(scenes) <= 500:
        raise ValueError("需要 1–500 个片段")
    validated = []
    estimate = 0
    for r in scenes:
        kind = r["kind"]
        n = number(r["frames"], 1, fps * 120, True)
        item = {
            "kind": kind,
            "frames": n,
            "timeline_in": number(r.get("timeline_in", 0), 0, 99999999, True),
        }
        if kind in ("grade", "photo"):
            p = media(lib, r["ref"], kind == "photo")
            item.update(
                source=str(p), size=p.stat().st_size, mtime_ns=p.stat().st_mtime_ns
            )
        if kind == "grade":
            from fox_cine_grade import LOOKS
            from fox_cine_motion import _probe

            dur, sw, sh = _probe(p)
            if abs(sw / sh - w / h) > 0.01:
                raise ValueError("请先完成 16:9 主体构图，禁止调色时拉伸")
            a = number(r["start_s"], 0, dur)
            b = a + n / fps
            if (
                b > dur + 0.002
                or n / fps < 0.2
                or r.get("look", "neutral") not in LOOKS
            ):
                raise ValueError("调色范围或风格无效")
            if "match_previous" in r and not isinstance(r["match_previous"], bool):
                raise ValueError("match_previous 必须为布尔值")
            if r.get("match_previous") and (
                not validated or validated[-1]["kind"] != "grade"
            ):
                raise ValueError("缺少相邻调色参照")
            for x, y, rw, rh in r.get("protect", []):
                if not (0 <= x < x + rw <= 1 and 0 <= y < y + rh <= 1):
                    raise ValueError("保护区需为归一化 xywh")
            if "mask" in r:
                from PIL import Image

                mask = media(lib, r["mask"], True)
                stat = mask.stat()
                with Image.open(mask) as img:
                    if abs(img.width / img.height - w / h) > 0.01:
                        raise ValueError("保护遮罩与画面宽高比不一致")
                item.update(
                    mask_path=str(mask),
                    mask_size=stat.st_size,
                    mask_mtime_ns=stat.st_mtime_ns,
                )
        elif kind == "photo":
            from fox_cine_photo import PhotoCamera

            PhotoCamera(numpy.zeros((4, 4, 3), "uint8"), 64, 36, r["keys"])
            if "reveal" in r:
                from fox_cine_photo import reveal_light

                reveal_light(0, **r["reveal"])
            if r["keys"][-1]["frame"] >= n:
                raise ValueError("取景关键帧越界")
        elif kind == "hanoi":
            from fox_cine_demo import minimum
            from importlib.util import find_spec

            if not find_spec("moderngl"):
                raise ValueError("三维演示缺少 ModernGL")
            minimum(r["layers"])
            if not r.get("stack", False):
                if r["layers"] > 8:
                    raise ValueError("超过八层请用 stack 静态堆叠")
                if n <= minimum(r["layers"]):
                    raise ValueError("帧数不足以展示每次移动")
                moves = r.get("moves")
                if moves is not None:
                    last = -1
                    if len(moves) != minimum(r["layers"]):
                        raise ValueError("每一步须指定起止帧")
                    for start, end in moves:
                        if not last <= start < end < n or start < 0:
                            raise ValueError("移动区间应有序且互不重叠")
                        last = end
        elif kind == "flow":
            from fox_cine_flow import Flow

            validate_flow_timing(r, n)
            Flow(w, h, r["nodes"], r["edges"], fps=fps)
        else:
            raise ValueError("kind 应为 grade、photo、hanoi 或 flow")
        estimate += n * w * h * (0.34 if kind in ("flow", "hanoi") else 0.045)
        validated.append(item)
    if not shutil.which("ffmpeg") or not shutil.which("ffprobe"):
        raise ValueError("需要 FFmpeg")
    return root, req, (w, h, fps), validated, int(estimate)


def validate_flow_timing(r, n):
    if not r["nodes"] or any(node.get("start", 0) >= n for node in r["nodes"]):
        raise ValueError("关系图至少需要一个节点，节点必须在镜头内出现")
    if any(
        edge.get(t) is not None and edge[t] >= n
        for edge in r["edges"]
        for t in ("start", "end", "cut")
    ):
        raise ValueError("连线或切断时刻超出片段")


def verify_local(item):
    from fox_library import resident

    for key, prefix in (("source", ""), ("mask_path", "mask_")):
        if key not in item:
            continue
        path = Path(item[key])
        if path.is_symlink() or not resident(path):
            raise ValueError("原文件或遮罩不在本机，暂停分镜渲染")
        st = path.stat()
        if (st.st_size, st.st_mtime_ns) != (
            item[prefix + "size"],
            item[prefix + "mtime_ns"],
        ):
            raise ValueError("原文件或遮罩已变更，需重新核对")


def frames(r, item, w, h, fps, prev):
    import cv2
    import numpy as np

    count = r["frames"]
    if r["kind"] == "photo":
        from fox_cine_photo import PhotoCamera, reveal_light

        cam = PhotoCamera(cv2.imread(item["source"]), w, h, r["keys"])
        for i in range(count):
            f = cam.render(i)
            if "reveal" in r and i < r["reveal"]["duration"]:
                light = cv2.resize(reveal_light(i, **r["reveal"]), (w, h))
                cv2.multiply(
                    f, cv2.cvtColor(light, cv2.COLOR_GRAY2BGR), f, scale=1 / 255
                )
            yield f
    elif r["kind"] == "flow":
        from fox_cine_flow import Flow

        d = Flow(w, h, r["nodes"], r["edges"], fps=fps)
        for i in range(count):
            yield d.render(i)
    elif r["kind"] == "hanoi":
        from fox_cine_demo import HanoiStage, minimum, smooth

        # One context per export, every frame is addressable.
        stage = HanoiStage(w, h)
        try:
            for i in range(count):
                x = i / max(1, count - 1)
                n = r["layers"]
                stack = r.get("stack", False)
                if stack:
                    mv = 0
                elif "moves" in r:
                    mv = sum(smooth((i - a) / (b - a)) for a, b in r["moves"])
                else:
                    mv = minimum(n) * x
                yield stage.render(
                    n,
                    mv,
                    stack=stack,
                    time=i / fps,
                    angle=0.1 * math.cos(x * 3.14),
                    zoom=1.01 if stack else (0.65 if n == 1 else 0.9),
                    offset=(0, 0.145 if stack else 0.055),
                    appear=smooth(4 * x) if stack else 1.0,
                )
        finally:
            stage.close()
    else:
        from fox_cine_grade import plan, apply
        from fox_cine_motion import _frames

        p = item["source"]
        t = r["start_s"]
        end = t + count / fps
        settings = plan(
            p,
            t,
            end,
            look=r.get("look", "neutral"),
            reference=prev["grade"] if r.get("match_previous") else None,
        )
        item["grade"] = settings
        mask = None
        if "mask_path" in item:
            mask = cv2.imread(item["mask_path"], cv2.IMREAD_GRAYSCALE)
            if mask is None:
                raise ValueError("无法读取保护遮罩")
            mask = cv2.resize(mask, (w, h))
        for x, y, rw, rh in r.get("protect", []):
            if mask is None:
                mask = np.zeros((h, w), "uint8")
            mask[
                int(h * y) : math.ceil((y + rh) * h),
                int(w * x) : math.ceil((x + rw) * w),
            ] = 255
        for _, frame in _frames(p, t, end, fps, w, h):
            yield apply(frame, settings, mask)


def encode(dst, r, item, dims, prev, lock_fd):
    verify_local(item)
    w, h, fps = dims
    alpha = r["kind"] in ("hanoi", "flow")
    name = "B.mov" if alpha else "A.mp4"
    tmp = dst / ("pending_" + name)
    codec = (
        [
            "-c:v",
            "prores_ks",
            "-profile:v",
            "4",
            "-pix_fmt",
            "yuva444p10le",
            "-alpha_bits",
            "16",
        ]
        if alpha
        else ["-c:v", "libx264", "-preset", "fast", "-crf", "14", "-pix_fmt", "yuv420p"]
    )
    cmd = [
        "ffmpeg",
        "-nostdin",
        "-v",
        "error",
        "-f",
        "rawvideo",
        "-s",
        f"{w}x{h}",
        "-pix_fmt",
        "rgba" if alpha else "bgr24",
        "-r",
        str(fps),
        "-i",
        "-",
        "-an",
        "-vf",
        "scale=in_range=pc:out_range=tv:out_color_matrix=bt709",
        *codec,
        "-threads",
        "4",
        "-color_primaries",
        "bt709",
        "-colorspace",
        "bt709",
        "-color_trc",
        "bt709",
        str(tmp),
    ]
    with sp.Popen(cmd, stdin=sp.PIPE, pass_fds=(lock_fd,)) as enc:
        n = 0
        for f in frames(r, item, w, h, fps, prev):
            if f.shape != (h, w, 4 if alpha else 3) or str(f.dtype) != "uint8":
                raise ValueError("输出通道或尺寸错误")
            enc.stdin.write(f.tobytes())
            n += 1
        enc.stdin.close()
        if enc.wait() or n != r["frames"]:
            raise ValueError("编码失败或帧数不符")
    probe = json.loads(
        sp.check_output(
            [
                "ffprobe",
                "-v",
                "error",
                "-select_streams",
                "v:0",
                "-show_entries",
                "stream=nb_frames,width,height,pix_fmt,r_frame_rate",
                "-of",
                "json",
                str(tmp),
            ]
        )
    )["streams"][0]
    if (
        int(probe["nb_frames"]) != n
        or probe["r_frame_rate"] != str(fps) + "/1"
        or (probe["width"], probe["height"]) != (w, h)
        or alpha
        and "a" not in probe["pix_fmt"]
    ):
        raise ValueError("文件验证失败")
    verify_local(item)
    tmp.rename(dst / name)
    with (dst / name).open("rb") as media_file:
        sha = hashlib.file_digest(media_file, "sha256").hexdigest()
    item.update(file=str(dst / name), sha256=sha, probe=probe)


def main(args):
    if args.check:
        return run(args, None)
    import heavy_job

    prior = owned_lock()
    with (
        heavy_job.heavy_lock() if prior is None else contextlib.nullcontext(prior)
    ) as fd:
        return run(args, fd)


def run(args, lock_fd):
    import workspace_layout as wl
    import cv2

    cv2.setNumThreads(3)
    root, req, dims, items, est = prepare(args)
    if args.check:
        print(
            json.dumps({"checked": True, "scenes": len(items), "estimated_bytes": est})
        )
        return
    if shutil.disk_usage(root).free < est + 1024**3:
        raise ValueError("预计缓存空间不足，缩短这批片段")
    folder = wl.new_version(root, "cache:review")
    meta = {
        "schema": "fox_cine_review_v1",
        "stage": "candidate",
        "project": str(root),
        "request": req,
        "outputs": [],
    }
    wl.write_json(folder / "cine_pending.json", meta)
    for i, (r, item) in enumerate(zip(req["scenes"], items)):
        required = (
            item["frames"]
            * dims[0]
            * dims[1]
            * (0.34 if item["kind"] in ("flow", "hanoi") else 0.045)
        )
        if shutil.disk_usage(folder).free < required + 1024**3:
            raise ValueError("缓存可用空间不足，已暂停后续分镜")
        dst = folder / f"{i + 1:03d}"
        dst.mkdir()
        encode(dst, r, item, dims, items[i - 1] if i else None, lock_fd)
        meta["outputs"].append(item)
        wl.write_json(folder / "cine_pending.json", meta)
    (folder / "cine_pending.json").rename(folder / "cine.json")
    print(
        json.dumps(
            {"candidate": str(folder / "cine.json"), "scenes": len(items)},
            ensure_ascii=False,
        )
    )


if __name__ == "__main__":
    a = argparse.ArgumentParser()
    add_parser(a.add_subparsers(required=True))
    try:
        main(a.parse_args())
    except (
        ValueError,
        TypeError,
        OSError,
        RuntimeError,
        ImportError,
        KeyError,
        IndexError,
        sp.SubprocessError,
    ) as exc:
        print(json.dumps({"error": str(exc)}, ensure_ascii=False), file=sys.stderr)
        sys.exit(2)
