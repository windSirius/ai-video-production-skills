#!/usr/bin/env python3
"""用合成画面试跑运镜、镜头匹配、调色和透明动画，不读取个人素材。"""

import argparse
import importlib.util
import json
import os
from pathlib import Path
import random
import shutil
import subprocess
import sys
import tempfile

SCRIPTS = Path(__file__).resolve().parents[1] / "skills/zhangyanfa-video-production/scripts"


def paint_sky(path):
    """Static landmarks across the whole frame make either pan measurable."""
    from PIL import Image, ImageDraw

    rng = random.Random(2026)
    image = Image.new("RGB", (960, 360), "#10192e")
    pen = ImageDraw.Draw(image)
    for _ in range(420):
        x, y = rng.randrange(960), rng.randrange(360)
        radius = rng.choice([1, 1, 2, 3])
        pen.ellipse((x, y, x + radius, y + radius), fill=rng.choice(["#e4faff", "#7ba0be", "#daa573"]))
    pen.ellipse((297, 117, 423, 243), fill="#ffc676")
    pen.ellipse((367, 125, 417, 174), fill="#ffde99")
    pen.ellipse((580, 151, 638, 209), fill="#52c9cd")
    pen.line((555, 197, 660, 164), fill="#b7ffff", width=4)
    image.save(path)


def demo(home, output):
    workspace = home / "Documents/视频工作区"
    project = workspace / "01_项目/CINE_DEMO"
    env = dict(os.environ, HOME=str(home), FOXJIU_WORKSPACE=str(workspace), FOXJIU_CINE_PYTHON=sys.executable)
    env.pop("FFREPORT", None)
    env.pop("PYTHONPATH", None)
    env["XDG_CACHE_HOME"] = str(home / ".cache")

    def run(*cmd):
        result = subprocess.run(cmd, env=env, cwd=home, capture_output=True, timeout=120)
        if result.returncode:
            raise RuntimeError((result.stderr or result.stdout).decode(errors="replace").strip() or str(cmd[0]))
        return result.stdout

    def workflow(*args):
        return json.loads(run(sys.executable, "-B", SCRIPTS / "workflow.py", *args))

    layout = json.loads(run(sys.executable, "-B", SCRIPTS / "workspace_layout.py",
                            "init", "--root", project, "--episode-key", "CINE_DEMO"))
    media = Path(layout["media_root"])
    if not media.is_relative_to(home) or not Path(layout["cache_base"]).is_relative_to(home):
        raise RuntimeError("测试目录没有隔离")
    media.mkdir(parents=True, exist_ok=True)
    still, movie = media / "sky.png", media / "pan.mp4"
    paint_sky(still)
    # Two seconds moving right, then one second in reverse.
    run("ffmpeg", "-nostdin", "-v", "error", "-loop", "1", "-framerate", "24", "-i", still,
        "-vf", "crop=640:360:'192-abs(n-48)*4':0", "-frames:v", "72",
        "-c:v", "libx264", "-pix_fmt", "yuv420p", movie)
    refs = [dict(ref=str(movie), start_s=t, end_s=t + 1) for t in [2, 1]]
    analysis = workflow("library", "cine", movie, "--start-s", "0", "--end-s", "1",
                        "--candidates", json.dumps(refs), "--look", "myth")
    shot = analysis["reference"]["shot"]
    best, reverse = analysis["ranked"]
    if shot["dx_s"] >= 0 or best["start_s"] != 1 or best["score"] <= reverse["score"]:
        raise RuntimeError("没有识别出同向横移")
    print(f"运镜与匹配通过 · {shot['motion']} · 同向 {best['score']} 分，反向 {reverse['score']} 分")

    scenes = [
        dict(kind="grade", ref=str(movie), start_s=0, frames=24, look="myth"),
        dict(kind="grade", ref=str(movie), start_s=1, frames=24, look="myth", match_previous=True),
        dict(kind="photo", ref=str(still), frames=48,
             keys=[dict(frame=0, x=0.375, span=0.40), dict(frame=47, x=0.635, span=0.48)]),
        dict(kind="hanoi", layers=3, frames=84),
        dict(kind="flow", frames=60,
             nodes=[dict(id="a", x=0.2, y=0.24), dict(id="b", x=0.2, y=0.76, color="#55C6CB"),
                    dict(id="c", x=0.52, y=0.5), dict(id="d", x=0.82, y=0.5)],
             edges=[dict(a="a", b="c", start=1, end=18), dict(a="b", b="c", start=4, end=18),
                    dict(a="c", b="d", start=18, end=36, cut=44)]),
    ]
    plan = home / "demo.json"
    plan.write_text(json.dumps(dict(width=640, fps=24, scenes=scenes)), encoding="utf-8")
    args = ("cine", "--root", project, "--plan", plan)
    if not workflow(*args, "--check")["checked"]:
        raise RuntimeError("分镜检查失败")
    report = Path(workflow(*args)["candidate"])
    rows = json.loads(report.read_text(encoding="utf-8"))["outputs"]
    if not rows[1]["grade"]["matched"]:
        raise RuntimeError("第二段未匹配前一镜头的调色")
    samples = [movie]
    for row, scene in zip(rows, scenes, strict=True):
        path = Path(row["file"])
        if not path.resolve().is_relative_to(home):
            raise RuntimeError("输出不在测试目录内")
        stream = json.loads(run("ffprobe", "-v", "error", "-select_streams", "v:0", "-count_frames",
                                "-show_streams", "-of", "json", path))["streams"][0]
        if int(stream["nb_read_frames"]) != scene["frames"] or stream["r_frame_rate"] != "24/1":
            raise RuntimeError(f"{scene['kind']} 帧数或帧率异常")
        if scene["kind"] in ("hanoi", "flow"):
            # Decode the actual matte to catch blank or opaque ProRes exports.
            matte = run("ffmpeg", "-nostdin", "-v", "error", "-ss", "1", "-i", path, "-vf", "alphaextract",
                        "-frames:v", "1", "-pix_fmt", "gray", "-f", "rawvideo", "-")
            if not matte or min(matte) > 10 or max(matte) < 200:
                raise RuntimeError(f"{scene['kind']} 透明通道异常")
        samples.append(path)
    if output:
        output.mkdir(parents=True, exist_ok=False)
        for path, name in zip(samples, ["source", "grade", "match", "photo", "hanoi", "flow"], strict=True):
            shutil.copyfile(path, output / (name + path.suffix))
        print(f"合成测试片段已保存在 {output}")
    print("PASS · 逐镜调色、照片运镜、三维汉诺塔和透明关系图均通过解码检查")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, help="新建目录保留测试片段，默认自动清理")
    args = parser.parse_args()
    if args.output and (args.output.exists() or args.output.is_symlink()):
        parser.error("输出目录已存在，请指定一个新目录")
    if not all(shutil.which(binary) for binary in ("ffmpeg", "ffprobe")):
        parser.error("请先安装 FFmpeg 和 ffprobe")
    if not all(importlib.util.find_spec(m) for m in ("numpy", "PIL", "cv2", "moderngl")):
        parser.error("请在仓库根目录运行 python -m pip install -r requirements-cine.txt 后重试")
    try:
        with tempfile.TemporaryDirectory(prefix="cine-demo-") as tmp:
            demo(Path(tmp).resolve(), args.output)
    except (RuntimeError, ValueError, OSError, subprocess.TimeoutExpired) as exc:
        print(f"FAIL · {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
