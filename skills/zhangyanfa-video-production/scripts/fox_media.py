"""Read locally resident production metadata only. Results are leads, never approvals.

start_s/end_s refer to the named local file (end exclusive). original_start_s
and original_end_s refer to the upstream recording only when documented.
Caption is the editor's narration, separate from observed visuals and dialogue.
"""

import csv
import hashlib
import json
import math
import re
import stat
from pathlib import Path

_LIMIT = 48 * 1024 * 1024
_IMAGE = {".png", ".webp", ".jpg", ".jpeg", ".avif", ".heic"}
_BLOCKED = {
    "quarantine",
    "quarantined",
    "rejected",
    "invalidated",
    "superseded",
    "excluded",
    "隔离",
    "已废弃",
}


def _local(path, root):
    """Don't follow manifest links outside the supplied project or hydrate placeholders."""
    try:
        if not path.is_file():
            return False
        file = path.resolve()
        if not file.is_relative_to(root) or any(x.casefold() in _BLOCKED for x in file.parts):
            return False
        status = file.stat()
        return (
            stat.S_ISREG(status.st_mode)
            and 0 < status.st_size <= _LIMIT
            and not getattr(status, "st_flags", 0) & 0x40000000
        )
    except (OSError, ValueError, RuntimeError):
        return False


def _rows(file, root):
    if not _local(file, root):
        return
    try:
        with file.open(encoding="utf-8-sig", newline="") as f:
            if file.suffix == ".tsv":
                yield from csv.DictReader(f, delimiter="\t")
            elif file.suffix == ".jsonl":
                for line in f:
                    try:
                        value = json.loads(line)
                    except ValueError:
                        continue
                    if isinstance(value, dict):
                        yield value
            else:
                value = json.load(f)
                ctx = {}
                if isinstance(value, dict):
                    ctx = {k: value[k] for k in ("source_id", "contact_sheet") if k in value}
                    value = next(
                        (
                            value[key]
                            for key in (
                                "rows",
                                "segments",
                                "A",
                                "shots",
                                "proofs",
                                "media",
                                "observations",
                                "items",
                            )
                            if isinstance(value.get(key), (dict, list))
                        ),
                        [],
                    )
                    if isinstance(value, dict):
                        value = value.values()
                for r in value or ():
                    if isinstance(r, dict):
                        yield {**ctx, **r}
    except (OSError, ValueError, TypeError, csv.Error, RecursionError):
        return


def _pick(row, *keys):
    for key in keys:
        v = row.get(key)
        if isinstance(v, (str, float, int)) and not isinstance(v, bool) and str(v).strip():
            return str(v).strip()
    return ""


def _str(text):
    return re.sub(r"(?i)UID\s*[:：]?\s*[0-9 ]{6,}", "", text)[:1200].strip()


def _join(*fields):
    return " ".join(dict.fromkeys(v for v in fields if isinstance(v, str) and v)).strip()


def _sec(text):
    try:
        parts = str(text).strip().replace(",", ".").split(":")
        if len(parts) > 3:
            return None
        secs = sum(float(x) * 60**i for i, x in enumerate(reversed(parts)))
        if math.isfinite(secs) and secs >= 0:
            return round(secs, 8)
    except (OverflowError, ValueError):
        pass
    return None


def _dimensions(row):
    probe = row.get("probe")
    size = row.get("dimensions") or row.get("size")
    if not isinstance(size, (tuple, list)) or len(size) != 2:
        size = re.split(r"[×xX*]", _pick(row, "resolution", "尺寸", "分辨率"))
    probe = probe if isinstance(probe, dict) else {}
    streams = probe.get("streams") or row.get("streams")
    if isinstance(streams, list):
        probe = next((v for v in streams if isinstance(v, dict) and v.get("codec_type") == "video"), probe)
    wh = []
    for i, k in enumerate(("width", "height")):
        val = _pick(row, "source_" + k, k) or probe.get(k) or (size[i] if len(size) == 2 else "")
        if i and not val:
            val = _pick(row, "原高", "片高")
        wh.append(int(val) if re.fullmatch(r"[1-9]\d{0,5}", str(val)) else None)
    return wh


def _abs(value, project):
    # Media references are only returned as metadata. A caller opening a preview
    # must apply its own allowlist before reading the image or video.
    if not value or "://" in value or "\x00" in value or len(value) > 3000:
        return ""
    p = Path(value)
    if ".." in p.parts or any(x.casefold() in _BLOCKED for x in p.parts):
        return ""
    if p.is_absolute():
        return str(p)
    return str(project / p) if p.suffix else ""


def _times(row):
    start = _pick(
        row,
        "source_in",
        "start_s",
        "clip_seconds",
        "source_seconds",
        "time",
        "文件秒数",
        "文件入点",
        "节选入",
        "本地时码",
        "入点",
        "原片入秒",
    )
    end = _pick(row, "source_out", "end_s", "文件出点", "节选出", "出点", "原片出秒")
    parent = _pick(
        row,
        "parent_in",
        "original_in",
        "original_seconds",
        "original_time_s",
        "原片入点",
        "原片入",
        "原片时间码",
        "原片时码或图号",
        "时间",
    )
    parent_end = _pick(row, "parent_out", "original_out", "原片出点", "原片出")
    span = row.get("range_s")
    if isinstance(span, list) and len(span) == 2 and not start:
        start, end = span
    # "原片入" is also used for full, untrimmed files in older tables.
    start_s = _sec(start or _pick(row, "原片入", "timecode", "原片时间或位置"))
    end_s = _sec(end or _pick(row, "原片出"))
    return start_s, end_s, _sec(parent), _sec(parent_end)


def _proof(row):
    image = _pick(
        row,
        "proof_frame",
        "proof",
        "frame_path",
        "contact_sheet",
        "原帧",
        "中帧",
        "图片",
        "核对图",
        "证据帧",
        "证明帧",
        "evidence_frames",
    )
    sha = _pick(row, "proof_sha256", "帧SHA256", "证明SHA256")
    if not image:
        for name in ("frame", "proof", "proof_frames", "proofs", "evidence"):
            value = row.get(name)
            if isinstance(value, list) and value:
                value = value[len(value) // 2]
            if isinstance(value, dict) and value.get("path"):
                image, sha = _pick(value, "path"), _pick(value, "sha256")
                break
            if isinstance(value, str) and Path(value).suffix.lower() in _IMAGE:
                image = value
                break
    return image, sha


def _record(row, kind, file, project, episode, sources):
    if (
        row.get("reject_reason")
        or row.get("舍弃原因")
        or row.get("exclude")
        or row.get("quarantined")
        or any(_pick(row, k).lower() in _BLOCKED for k in ("status", "review_status", "state"))
    ):
        return
    proof, proof_sha = _proof(row)
    ref = row.get("source_ref")
    if isinstance(ref, dict):
        row = dict(source_path=ref.get("path"), source_sha256=ref.get("sha256")) | row
    if isinstance(row.get("proof"), dict):
        row = {**row["proof"], **row}
    path = _pick(
        row,
        "source_path",
        "original_path",
        "source_file",
        "render_path",
        "原件",
        "原片路径",
        "原始文件",
        "源文件",
        "本地",
        "原片位置",
    )
    src = _pick(row, "source", "原片")
    if not path and (src.startswith("/") or Path(src).suffix.lower() in _IMAGE):
        path = src
    if kind == "proof":
        proof = proof or _pick(row, "path")
        proof_sha = proof_sha or _pick(row, "sha256")
        if not path and not row.get("source_seconds") and "screenshot" in _pick(row, "kind"):
            path = proof
    else:
        path = path or _pick(row, "path", "artifact")
    sid = _pick(row, "source_id", "code", "source_key") or (_pick(row, "来源") if kind != "proof" else "")
    sha = _pick(row, "source_sha256", "original_sha", "原片SHA256") or (
        _pick(row, "sha256") if kind == "source" else ""
    )
    if kind == "source":
        sid = sid or _pick(row, "id", "bvid") or Path(path).stem
    if any(c.casefold() in _BLOCKED for f in (proof, path) for c in Path(f).parts):
        return
    path = _abs(path, project)
    source = sources.get(sha) or sources.get(path) or sources.get(sid) or {}
    if (sha and source.get("source_sha256") and sha != source["source_sha256"]) or (
        path and source.get("path") and path != source["path"] and not sha
    ):
        source = {}
    path = path or source.get("path", "")
    sid = sid or source.get("source_id", "")
    sha = sha or source.get("source_sha256", "")
    if not proof and Path(path).suffix.lower() in _IMAGE:
        proof, proof_sha = path, sha
    if not path and proof and _pick(row, "时间") == "原图":
        path, sha = _abs(proof, project), proof_sha
    start, end, parent_start, parent_end = _times(row)
    if start is not None and end is not None and end <= start:
        return
    width, height = _dimensions(row)
    width = width or source.get("width")
    height = height or source.get("height")
    url = _pick(row, "source_url", "url", "原片链接", "原片定位", "出处", "链接", "来源", "原件")
    if not url.startswith(("https://", "http://")):
        url = source.get("source_url", "")
    author = _pick(row, "author", "publisher", "uploader", "作者") or source.get("author", "")
    if not author and row.get("角色与位置"):
        author = _pick(row, "来源")
    title = _pick(row, "title", "label", "题目", "角色与位置", "篇目", "章节")
    if kind != "source" and title.count("|") >= 2:
        title = ""  # Concatenated labels for an entire source cannot describe a shot.
    action = _str(
        _pick(
            row,
            "visible_facts",
            "visible",
            "action",
            "observation",
            "description",
            "verified_content",
            "desc",
            "定位内容",
            "叙事画面",
            "内容",
            "画面",
        )
    )
    dialogue = _str(_pick(row, "quote", "dialogue", "原句", "原文", "可核对白"))
    ocr = _str(_join(_pick(row, "ocr", "ocr_text", "visible_text"), _pick(row, "asr_text")))
    unit = row.get("semantic_unit")
    unit = unit if isinstance(unit, dict) else {}
    cues = unit.get("cues") or []
    cues = [v for v in cues if isinstance(v, dict)] if isinstance(cues, list) else []
    caption = _str(
        _pick(row, "caption", "narration", "narrative_text", "口播", "正文")
        or _pick(unit, "text")
        or _join(*(_pick(c, "text") for c in cues))
    )
    cue_ids = row.get("cue_ids") or row.get("cues") or unit.get("cue_ids") or [c.get("id") for c in cues]
    cue_span = (
        ",".join(str(c) for c in cue_ids if isinstance(c, (int, str))) if isinstance(cue_ids, list) else ""
    )
    if not cue_span:
        first = _pick(row, "cue_first", "first_cue", "cue_start", "cue_id", "首字幕", "字幕始", "字幕")
        last = _pick(row, "cue_last", "last_cue", "cue_end", "cue_through", "末字幕", "字幕止")
        cue_span = first + ("–" + last if first and last and first != last else "")
    hint = _pick(
        row,
        "purpose",
        "matching_reason",
        "requirement",
        "narrative_purpose",
        "semantic",
        "短引或检索词",
        "叙事用途",
        "选镜要求",
        "用途",
    )
    if kind == "shot" and not (
        dialogue
        or ocr
        or hint
        or row.get("proof_keys")
        or row.get("characters")
        or (action and row.get("confidence") != "coarse_only")
    ):
        return
    text = _str(
        _join(
            action,
            dialogue,
            title,
            _pick(row, "subject", "characters", "canonical_identity"),
            _pick(row, "location", "scene"),
            hint,
            caption,
            ocr,
            author,
            sid,
        )
    )
    if not text:
        return
    if kind == "index":
        # Search labels have no independent authority to assign episode rights.
        row = {
            k: v for k, v in row.items() if k not in ("rights_status", "rights", "本期许可", "本期使用范围")
        }
    return dict(
        text=text,
        episode=episode,
        kind=kind,
        path=path,
        proof=_abs(proof, project),
        start_s=start,
        end_s=end,
        original_start_s=parent_start,
        original_end_s=parent_end,
        source_id=sid,
        source_sha256=sha,
        source_url=url,
        proof_sha256=proof_sha,
        author=author,
        width=width,
        height=height,
        resolution=f"{width}×{height}" if width and height else "",
        evidence_file=str(file),
        title=title,
        action=action,
        dialogue=dialogue,
        ocr=ocr,
        caption=caption,
        cue_ids=cue_span,
        group_id=_pick(row, "physical_group_id", "visual_family_id", "镜头组"),
        segment_id=_pick(row, "segment_id", "id", "key", "shot_id", "编号", "片段", "镜号", "文本键", "定位"),
        confidence=_pick(row, "observation_scope", "confidence", "review_status", "transcript_status"),
        limits=_str(
            _pick(row, "limits", "boundary", "note", "说明", "反证或边界", "使用说明", "核验说明", "对读注意")
        ),
        rights_episode=episode,
        rights=_pick(row, "rights_status", "rights", "本期许可", "本期使用范围")
        or source.get("rights")
        or "unknown",
    )


def _versions(project, names):
    for name in names:
        base = project / name
        if base.is_symlink() or not base.is_dir():
            continue
        for version in sorted(base.glob("v[0-9]*"), reverse=True):
            if re.fullmatch(r"v\d+", version.name) and not version.is_symlink() and version.is_dir():
                yield version
        yield base


def _pick_file(locations, names, root):
    return next((d / name for d in locations for name in names if _local(d / name, root)), None)


def _selected(project):
    tracks = [d / "A" for d in _versions(project, ("08_配画与BGM", "tracks"))]
    file = _pick_file(
        tracks,
        (
            "semantic_receipts.json",
            "selected_segments.json",
            "selected.json",
            "shots.json",
            "selected_segments_review.json",
            "track_plan.json",
            "plan.json",
            "73正式剧情选镜.tsv",
            "proposed_plan.json",
        ),
        project,
    )
    if not file:
        return
    # A receipt is reusable only for precisely the same source and interval.
    details = {}
    if file.name == "semantic_receipts.json":
        detail = _pick_file([file.parent], ("selected_segments.json", "selected.json"), project)
        if detail:
            for r in _rows(detail, project):
                key = (_pick(r, "segment_id", "id"), _pick(r, "source_sha256"), _times(r)[:2])
                if all(key[:2]) and None not in key[2]:
                    details[key] = r
    for r in _rows(file, project):
        key = (_pick(r, "segment_id", "id"), _pick(r, "source_sha256"), _times(r)[:2])
        yield {**details.get(key, {}), **r}, file


def _shots(folder, project):
    times = folder / "shot_index.tsv"
    words = folder / "ocr_asr_index.tsv"
    dialogue = {}
    for row in _rows(words, project):
        if _pick(row, "ocr_text", "asr_text", "可核对白", "定位内容", "visible_text"):
            dialogue[(_pick(row, "source_id"), _pick(row, "shot_id"))] = row
    for row in _rows(times, project):
        key = (_pick(row, "source_id"), _pick(row, "shot_id"))
        supplement = dialogue.pop(key, {}) if all(key) else {}
        yield {**supplement, **row}, times
    for row in dialogue.values():
        yield row, words


def _active(file, project):
    # Explicit, SHA-bound active search index only. Never glob archived corpora.
    try:
        m = json.loads(file.read_text(encoding="utf-8"))
        index = file.parent / m["index_path"]
        if not _local(index, project):
            return
        data = index.read_bytes()
        if hashlib.sha256(data).hexdigest() != m["index_sha256"]:
            return
        fields = m["search_fields"]
        if not isinstance(fields, list) or not all(isinstance(k, str) for k in fields):
            return
        for row in json.loads(data):
            if isinstance(row, dict):
                yield {**row, "title": _join(*(_pick(row, key) for key in fields))}
    except (KeyError, TypeError, ValueError, OSError):
        return


def records(project: Path, episode: str):
    """Yield candidate metadata. Never mutate projects, consume a proxy or grant rights."""
    project = Path(project).resolve()
    versions = list(_versions(project, ("07_素材", "sources")))
    folders = [d / suffix for d in versions for suffix in ("", "sources", "sources/video", "video")]
    sources = {}
    seen = set()
    for folder in folders:
        for name in ("source_manifest.jsonl", "sources.jsonl", "rights_ledger.tsv", "星阳希分集.json"):
            file = folder / name
            for row in _rows(file, project):
                item = _record(row, "source", file, project, episode, {})
                if not item:
                    continue
                key = item["source_sha256"] or item["path"] or item["source_id"]
                if key and key not in seen:
                    seen.add(key)
                    yield item
                for field in ("source_id", "source_sha256", "path"):
                    if item[field]:
                        sources.setdefault(item[field], item)

    available = False
    for row, file in _selected(project):
        kind = "plan" if "plan" in file.name else "selected"
        item = _record(row, kind, file, project, episode, sources)
        if item:
            available = True
            yield item
    if not available:
        file = _pick_file(
            versions, ("全片选镜.json", "实际选镜.json", "全片选镜.tsv", "全片选镜与原片时间码.tsv"), project
        )
        if file:
            for row in _rows(file, project):
                item = _record(row, "plan", file, project, episode, sources)
                if item:
                    yield item

    proof_keys = set()
    for name in (
        "证据索引.json",
        "native_evidence.json",
        "native_evidence_index.json",
        "cg_observations.json",
        "实录证据定位.tsv",
        "证据回查_172项.tsv",
        "原文定位.tsv",
        "证据原文与原片定位.tsv",
        "原片与原文定位.tsv",
    ):
        file = _pick_file(versions, (name,), project)
        if not file:
            continue
        for row in _rows(file, project):
            item = _record(row, "proof", file, project, episode, sources)
            if not item:
                continue
            key = (item["proof"], item["start_s"], item["dialogue"])
            if item["proof"] and key in proof_keys:
                continue
            proof_keys.add(key)
            yield item

    table = _pick_file(folders, ("shot_index.tsv", "ocr_asr_index.tsv"), project)
    if table:
        for row, file in _shots(table.parent, project):
            item = _record(row, "shot", file, project, episode, sources)
            if item:
                yield item
    manifest = _pick_file(folders, ("active_manifest.json", "active_index.json"), project)
    if manifest:
        for row in _active(manifest, project):
            item = _record(row, "index", manifest, project, episode, sources)
            if item:
                yield item
