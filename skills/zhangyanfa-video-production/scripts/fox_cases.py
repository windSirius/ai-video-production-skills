"""Read historical B-track design cases. No rendering, approval edits, or remote reads."""

from __future__ import annotations

import csv
import hashlib
import io
import json
import math
from pathlib import Path
import re
import stat
from typing import Iterator

_MAX = 32 * 1024 * 1024
_DATALESS = getattr(stat, "SF_DATALESS", 0x40000000)
_ID = re.compile(r"[A-Z]\d{1,5}(?:[._-]\w+)?\Z")
_TYPES = {
    "quote": "对白对读",
    "say": "人物对白",
    "game": "游戏原文",
    "excerpt": "原典摘录",
    "chain": "因果关系",
    "mirror": "镜像对照",
    "diagram": "关系图",
    "evidence": "原文对读",
    "poll": "投票 百分比加载",
    "native_character_relation": "人物对白对读",
    "editorial_narrative_relation": "叙事关系图",
    "identity": "身份对照",
    "native_page_and_original_excerpt": "原文对读 页面定位 原句放大",
    "orbit": "轨道",
    "dial": "表盘",
    "hearts": "神之心",
    "opening": "开场",
}


def _local(file: Path, root: Path) -> bool:
    try:
        if not file.is_relative_to(root):
            return False
        info = file.stat()
        if (
            not stat.S_ISREG(info.st_mode)
            or getattr(info, "st_flags", 0) & _DATALESS
            or not 0 < info.st_size <= _MAX
        ):
            return False
        target = file.resolve()
        if not target.is_relative_to(root):
            return False
        parts = target.relative_to(root).parts
        if any(
            "quarantine" in s.casefold() or s in {"99_兼容入口", "99_历史", "隔离区", ".git"} for s in parts
        ):
            return False
        if file.is_symlink() and "08_配画与BGM" not in parts:
            return False
        return True
    except (OSError, ValueError, RuntimeError):
        return False


def _read(file: Path, root: Path):
    if _local(file, root):
        try:
            data = file.read_bytes()
            s = data.decode("utf-8-sig")
            if file.suffix == ".tsv":
                parsed = list(csv.DictReader(io.StringIO(s), delimiter="\t"))
            else:
                parsed = json.loads(s)
            return parsed, hashlib.sha256(data).hexdigest()
        except (OSError, ValueError, csv.Error, RecursionError):
            pass
    return {}, ""


def _map(obj):
    return obj if isinstance(obj, dict) else {}


def _strings(*values, limit=400):
    return " ".join(dict.fromkeys(x.strip() for x in values if isinstance(x, str) and x.strip()))[:limit]


def _number(x):
    try:
        v = float(x)
        if math.isfinite(v) and 0 <= v <= 1e10 and not isinstance(x, bool):
            return v
    except (TypeError, ValueError, OverflowError):
        pass


def _rows(data):
    if isinstance(data, dict):
        group = _map(data.get("aux", data))
        data = next(
            (
                group[k]
                for k in ("B", "segments", "groups", "items", "events", "cards")
                if isinstance(group.get(k), list)
            ),
            [],
        )
    if isinstance(data, list):
        for row in data:
            key = _map(row).get("id") or _map(row).get("编号")
            if isinstance(key, str) and _ID.fullmatch(key):
                yield key, row


def _stages(row):
    result = []
    for key in ("steps", "phases", "focus", "motion_states"):
        sequence = row.get(key)
        if isinstance(sequence, str):
            result.append(sequence)
        if not isinstance(sequence, list):
            continue
        for item in sequence[:32]:
            if isinstance(item, list) and len(item) >= 2:
                result.append(item[1])
            elif isinstance(item, str):
                result.append(item)
            elif isinstance(item, dict):
                focus = item.get("focus_text")
                phrase = _strings(
                    item.get("phrase"),
                    item.get("focus"),
                    item.get("quote"),
                    *(focus if isinstance(focus, list) else [focus]),
                    limit=100,
                )
                result.append(phrase or item.get("title"))
                if isinstance(item.get("layers"), list):
                    for layer in item["layers"][:6]:
                        result.append(_strings(_map(layer).get("speaker"), _map(layer).get("quote")))
    return " → ".join(dict.fromkeys(x.strip() for x in result if isinstance(x, str) and x.strip()))[:640]


def _table(file, root):
    data, _ = _read(file, root)
    return dict(_rows(data))


def _fallback(folder, root):
    """Fold one-row-per-highlight exports when their parent layout is unavailable."""
    file = folder / "B/逐句聚焦.tsv"
    data, _ = _read(file, root)
    groups = {}
    for key, item in _rows(data):
        cue = item.get("cue") or item.get("字幕")
        row = groups.setdefault(
            key,
            {
                "id": key,
                "steps": [],
                "cue_first": cue,
                "mode": item.get("类型"),
                "start_frame": item.get("start_frame")
                or item.get("start")
                or item.get("enter")
                or item.get("起帧"),
                "title": item.get("title") or item.get("标题") or item.get("scene"),
            },
        )
        row["cue_last"] = cue
        row["end_frame"] = (
            item.get("end_frame") or item.get("end") or item.get("exit") or item.get("止帧不含")
        )
        row["steps"].append({"phrase": item.get("phrase") or item.get("强调") or item.get("focus")})
    return file, groups


def _verified(document, file, root, digest):
    return (
        digest
        and document.get("state") == "current"
        and document.get("role") == "b_review"
        and isinstance(document.get("approval_id"), str)
        and document["approval_id"]
        and isinstance(document.get("approved_at"), str)
        and document["approved_at"]
        and document.get("path") == file.relative_to(root).as_posix()
        and document.get("sha256") == digest
    )


def _version(folder, root, approval):
    """Prefer the sealed plan. Resolve a manifest's timeline only through a digest-bound reference."""
    bound = {}
    details = {}
    for relative in (
        "B/review_manifest.json",
        "B/review_package.json",
        "b_review.json",
        "B/plan.json",
        "B/evidence_plan.json",
        "B/events.json",
        "B/timing.json",
        "B/plan.tsv",
        "tracks/review/data.json",
        "review/data.json",
        "B/data.json",
    ):
        file = folder / relative
        data, digest = _read(file, root)
        if not digest:
            continue
        direct = _verified(approval, file, root, digest)
        if direct:
            for obj in _map(data).values():
                for ref in obj if isinstance(obj, list) else [obj]:
                    if isinstance(_map(ref).get("path"), str) and ref["path"]:
                        bound[root / ref["path"]] = ref.get("sha256")
        verified = direct or bound.get(file) == digest
        if relative == "B/plan.json":
            details = _map(data)
        groups = dict(_rows(data))
        if groups:
            fps = _number(_map(data).get("fps")) or _number(details.get("fps"))
            return file, groups, details, bool(verified), fps
    file, groups = _fallback(folder, root)
    return file, groups, details, False, _number(details.get("fps"))


def _proof(row, key, details, revision, root, folder, cache):
    options = [
        _map(revision.get("inspection")).get("path"),
        _map(_map(details.get("contact_frames")).get(key)).get("path"),
        _map(row.get("alpha")).get("path"),
        row.get("alpha_path"),
    ]
    if cache:
        options.append(str(cache / "review" / folder.name / "b" / (key + ".png")))
    for value in options:
        if not isinstance(value, str) or not value or "\x00" in value:
            continue
        path = root / value
        if path.suffix.lower() not in {".jpg", ".jpeg", ".webp", ".png"}:
            continue
        if _local(path, root) or (cache and _local(path, cache)):
            return str(path.resolve())


def _describe(row, diagram):
    modes = [row.get(k) for k in ("mode", "kind", "type", "variant", "类型")]
    modes.extend((diagram.get("mode"), diagram.get("motion")))
    motion = _map(row.get("motion"))
    focus = _map(row.get("focus_effect"))
    modes.extend((focus.get("type"), row.get("evidence_type")))
    return _strings(
        row.get("evidence_kind"),
        row.get("presentation_type"),
        *(_TYPES.get(m, m) for m in modes if isinstance(m, str)),
        diagram.get("动效说明"),
        diagram.get("actions"),
        "红框" if focus.get("red_outline_once") or row.get("highlight_source_xyxy") else "",
        "逐句聚焦" if row.get("steps") and row.get("mode") in ("say", "evidence") else "",
        "分步演示" if row.get("motion_states") else "",
        "画面衔接" if motion else "",
        motion.get("mode"),
        motion.get("layer"),
    )


def records(project: Path, episode: str) -> Iterator[dict]:
    """Prefer verified historical designs. All times refer to the episode timeline."""
    root = Path(project).resolve()
    workspace = _map(_read(root / "workspace_paths.json", root)[0])
    base = root / "08_配画与BGM"
    if not base.is_dir() or base.is_symlink():
        return
    cache = None
    where = workspace.get("cache_root")
    if (
        isinstance(where, str)
        and where
        and "\x00" not in where
        and Path(where).is_absolute()
        and Path(where).name == episode
        and workspace.get("episode_key") == episode
    ):
        cache = Path(where).resolve()
    deliverables = _map(_read(root / "deliverables.json", root)[0])
    items = _map(deliverables.get("items"))
    approval = _map(items.get("b_review"))
    rates = {
        _number(_map(_map(items.get(role)).get("meta")).get("fps"))
        for role in ("b_master", "integrated_proxy_720", "timing_contract")
        if _map(items.get(role)).get("state") == "current"
    }
    rates.discard(None)
    episode_fps = rates.pop() if len(rates) == 1 else None
    folders = sorted(
        (p for p in base.iterdir() if re.fullmatch(r"v\d{3,}", p.name) and not p.is_symlink() and p.is_dir()),
        key=lambda p: int(p.name[1:]),
    )
    latest = {}
    for folder in folders:
        file, rows, details, verified, fps = _version(folder, root, approval)
        fps = fps or episode_fps
        if not rows:
            continue
        diagrams = _table(folder / "B/图解动效.tsv", root)
        changes = _table(folder / "B/改动.tsv", root)
        runtimes = (folder / "tracks/review/overlay.js", folder / "B/overlay.js")
        runtime = next((str(p) for p in runtimes if _local(p, root)), None)
        for key, row in rows.items():
            revision_file = folder / "B" / (key + "修订.json")
            revision = _map(_read(revision_file, root)[0])
            edit = _strings(changes.get(key, {}).get("reason"), revision.get("change"))
            technique = _describe(row, diagrams.get(key, {}))
            title = _strings(
                row.get("title") or row.get("内容") or row.get("why") or row.get("section"), limit=168
            )
            phases = _stages(row)
            text = _strings(
                root.name,
                key,
                title,
                row.get("section"),
                technique,
                edit,
                row.get("why"),
                row.get("text"),
                row.get("quote"),
                row.get("跟读"),
                phases,
                limit=1800,
            )
            record = dict(
                episode=episode,
                track="B",
                cue=key,
                version=folder.name,
                path=str(file),
                title=title,
                technique=technique,
                text=text,
                steps=phases,
                changes=edit,
                review_status="verified_approval" if verified else "unverified",
            )
            if fps:
                record["fps"] = fps
            if verified:
                record["approval_sha256"] = approval["sha256"]
                record["approval_id"] = approval["approval_id"]
                record["approved_artifact"] = str(root / approval["path"])
            if runtime:
                record["runtime"] = runtime
            proof = _proof(row, key, details, revision, root, folder, cache)
            if proof:
                record["proof"] = proof
            if edit:
                record["revision_path"] = str(
                    revision_file if revision.get("change") else folder / "B/改动.tsv"
                )
            if diagrams.get(key):
                record["technique_path"] = str(folder / "B/图解动效.tsv")
            for target, first, alternate in [
                ("cue_first", "cue_first", "i"),
                ("cue_last", "cue_last", "j"),
                ("start_frame", "start_frame", "s"),
                ("end_frame", "end_frame", "e"),
            ]:
                n = _number(row.get(first, row.get(alternate)))
                if n is not None:
                    record[target] = int(n)
                    if target.endswith("_frame") and fps:
                        record[target.removesuffix("_frame") + "_s"] = round(n / fps, 4)
            earlier = latest.get(key)
            if earlier and earlier["review_status"] == "verified_approval" and not verified:
                earlier["newer_unverified_version"] = folder.name
                continue
            if earlier and (
                (title and earlier["title"] == title)
                or (
                    record.get("cue_first")
                    and record["cue_first"] == earlier.get("cue_first")
                    and record.get("cue_last") == earlier.get("cue_last")
                )
            ):
                record["previous_version"] = earlier["version"]
                record["previous_path"] = earlier["path"]
                if earlier.get("proof"):
                    record["previous_proof"] = earlier["proof"]
                if earlier["technique"] and earlier["technique"] != technique:
                    record["previous_technique"] = earlier["technique"]
            latest[key] = record
    yield from latest.values()
