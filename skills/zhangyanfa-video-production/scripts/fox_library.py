"""Local footage and historical design lookup. The SQLite snapshot is disposable.

Ingestion is explicit and atomic. Queries never traverse old media folders, write
project files, acquire cloud originals or infer current editorial permission.
"""

from __future__ import annotations

from collections import Counter
from contextlib import closing, contextmanager
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import sqlite3
import tempfile
import unicodedata

DEFAULT = Path.home() / "Documents/视频工作区"
SCHEMA = 1
KEY = re.compile(r"[A-Za-z0-9_-]{1,96}")
DATALESS = 0x40000000  # macOS SF_DATALESS
DENIED = {"quarantine", "99_兼容入口", "99_历史", "隔离区", ".git"}
STAGES = ("07_素材", "08_配画与BGM", "09_审片", "10_正式输出", "11_交付", "12_封面")
NOTICE = "历史候选和机器观察仅用于查证。原始授权只对应原期，使用前复核本期许可、原帧、人物和时间码。"
TABLES = """
CREATE TABLE IF NOT EXISTS records(
 id TEXT UNIQUE NOT NULL, domain TEXT, episode TEXT, cue TEXT, height INTEGER,
 label TEXT, data TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS scope ON records(episode, domain, cue);
CREATE INDEX IF NOT EXISTS bysha ON records(json_extract(data,'$.source_sha256'))
 WHERE domain='media';
CREATE TABLE IF NOT EXISTS builds(episode TEXT PRIMARY KEY, title TEXT, updated TEXT, report TEXT);
CREATE VIRTUAL TABLE IF NOT EXISTS lookup USING fts5(words,detail=none,columnsize=0);
"""


def compact(obj):
    return json.dumps(obj, ensure_ascii=False, separators=(",", ":"), allow_nan=False)


def normalized(s):
    return re.sub(r"[\W_]", "", unicodedata.normalize("NFKC", str(s or "")).casefold())


def words(s):
    """CJK singles plus overlapping pairs. No remote embedding or per-query model load."""
    s = normalized(s)
    return [s[i : i + 2] for i in range(len(s) - 1)] if len(s) > 1 else list(s)


def resident(path):
    try:
        return path.is_file() and not getattr(path.stat(), "st_flags", 0) & DATALESS
    except OSError:
        return False


def read(path, limit=16_000_000):
    if not resident(path) or path.stat().st_size > limit:
        raise ValueError(f"需要驻留本机的轻量索引文件 {path}")
    return json.loads(path.read_text(encoding="utf-8-sig"))


def blocked(path):
    return any(part.casefold() in DENIED or "quarantine" in part.casefold() for part in path.parts)


@contextmanager
def _atomic_db(db):
    """A crash before replace leaves the previous, read-only snapshot usable."""
    import fcntl

    db.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    # Lock the directory itself so no permanent lock/sidecar is synced to iCloud.
    fd = os.open(db.parent, os.O_RDONLY)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        with tempfile.NamedTemporaryFile(dir=db.parent, suffix=".building", delete=False) as tmp:
            pending = Path(tmp.name)
        try:
            with closing(sqlite3.connect(pending)) as con:
                con.execute("PRAGMA journal_mode=MEMORY")
                con.execute("PRAGMA temp_store=MEMORY")
                yield con
                con.commit()
                if con.execute("PRAGMA quick_check").fetchone() != ("ok",):
                    raise ValueError("索引完整性校验失败，保留上次快照")
            os.replace(pending, db)
        finally:
            pending.unlink(missing_ok=True)
    finally:
        os.close(fd)


class Library:
    def __init__(self, workspace=None):
        self.root = Path(workspace or os.getenv("FOXJIU_WORKSPACE") or DEFAULT).expanduser().resolve()
        self.admin = self.root / "00_管理"
        self.folder = self.admin / "制作检索"
        self.db = self.folder / "library.sqlite3"
        self.media = self.root / "02_素材库"
        self.cache = self.root / "03_制作缓存"
        self.catalog = self.root.parent / "00_制作管理/项目索引.json"
        self.storage = self.admin / "storage_roots.json"
        if self.storage.exists():
            conf = read(self.storage)
            if Path(conf["workspace_root"]).expanduser().resolve() != self.root:
                raise ValueError("管理清单与实际工作区不符")
            self.catalog = Path(conf.get("project_catalog", self.catalog)).expanduser().resolve()
            if conf.get("project_catalog") and not self.catalog.is_file():
                raise ValueError("工作区指定的项目索引缺失，保留旧库")
        if not self.catalog.resolve().is_relative_to(
            self.root.parent
        ) or not self.folder.resolve().is_relative_to(self.root):
            raise ValueError("管理文件必须位于视频工作区内")
        if any(p.is_symlink() for p in (self.folder, self.db, self.admin)):
            raise ValueError("请使用工作区实际管理目录")
        self.projects = {}
        self.titles = {}
        # Independent installations have no shared navigation catalog. Never
        # scan for more projects or modify a navigation / approval manifest.
        self.registered = self.folder / "projects"
        if self.registered.is_symlink():
            raise ValueError("请使用真实的检索登记目录")
        entries = read(self.catalog)["projects"] if self.catalog.exists() else []
        for item in sorted(self.registered.glob("*.json")):
            if item.is_symlink():
                raise ValueError("检索登记文件不能是符号链接")
            record = read(item)
            project = Path(record["original_root"])
            if (record["episode_key"] != item.stem or not project.is_absolute()
                    or not project.is_relative_to(self.root / "01_项目") or project.resolve() != project):
                raise ValueError(f"检索登记路径不一致 {item.name}")
            entries.append(record)
        for entry in entries:
            key = entry["episode_key"]
            p = Path(entry["original_root"]).expanduser().resolve()
            if (
                not KEY.fullmatch(key)
                or blocked(p)
                or not p.is_relative_to(self.root.parent)
                or p in (self.root, self.root.parent)
                or p.is_relative_to(self.admin)
            ):
                continue
            if key in self.projects and self.projects[key] != p:
                raise ValueError(f"期号重复 {key}")
            self.projects[key] = p
            self.titles[key] = str(entry.get("title") or p.name)[:160]
        self.allowed = [p for p in (self.media, self.cache) if p.resolve() == p]
        self.allowed += [p / stage for p in self.projects.values() for stage in STAGES]
        self._corrections = None
        external = self.folder / "external_files.json"
        self.files = read(external) if resident(external) and not external.is_symlink() else {}

    def register(self, project):
        """Explicit CLI opt-in for a standard independent workspace."""
        p = Path(project).expanduser().resolve(strict=True)
        base = self.root / "01_项目"
        if not p.is_relative_to(base) or p == base or blocked(p):
            raise ValueError("请指定本工作区 01_项目 下由总控初始化的项目目录")
        layout = p / "workspace_paths.json"
        if layout.is_symlink():
            raise ValueError("请使用原项目的工作区记录")
        info = read(layout)
        key = info["episode_key"]
        if (not KEY.fullmatch(key) or key == "_registry"
                or info.get("schema") != "episode_workspace_paths_v1"
                or Path(info["project_root"]).resolve() != p
                or Path(info["media_root"]).resolve() != self.media / "00_原始素材库"):
            raise ValueError("请检查期号、项目路径和素材根是否与当前工作区一致")
        if key in self.projects:
            if self.projects[key] != p:
                raise ValueError(f"期号重复 {key}")
            return {"registered": key, "created": False}
        self.registered.mkdir(mode=0o700, parents=True, exist_ok=True)
        record = dict(episode_key=key, original_root=str(p))
        with tempfile.NamedTemporaryFile(dir=self.registered, delete=False) as tmp:
            tmp_path = Path(tmp.name)
        try:
            tmp_path.write_text(compact(record), encoding="utf-8")
            os.link(tmp_path, self.registered / f"{key}.json")  # never replace a concurrent registration
        finally:
            tmp_path.unlink(missing_ok=True)
        return {"registered": key, "created": True}

    def location(self, value):
        if not value or not isinstance(value, str) or not Path(value).is_absolute():
            return "unknown"
        try:
            path = Path(value).resolve()
            if str(path) in self.files and not blocked(path):
                entry = self.files[str(path)]
                info = path.stat()
                if info.st_size != entry["bytes"] or info.st_mtime_ns != entry["mtime_ns"]:
                    return "changed"
            elif blocked(path) or not any(path.is_relative_to(p) for p in self.allowed):
                return "outside"
            if not path.is_file():
                return "missing"
            return "local" if resident(path) else "cloud"
        except (OSError, RuntimeError, ValueError):
            return "unavailable"

    def _connect(self):
        if not resident(self.db):
            raise ValueError("制作索引未在本机就绪，请先运行 workflow.py library build")
        con = sqlite3.connect(self.db.as_uri() + "?mode=ro&immutable=1", uri=True)
        con.execute("PRAGMA query_only=ON")
        if con.execute("PRAGMA user_version").fetchone()[0] != SCHEMA:
            con.close()
            raise ValueError("制作索引版本不匹配，请重新构建")
        return con

    def _rules(self):
        if self._corrections is None:
            f = self.admin / "素材标签纠错索引.json"
            self._corrections = read(f).get("entries", []) if f.exists() else []
        return self._corrections

    def _excluded(self, row):
        # Never return a previously rejected identity, even after index construction.
        for rule in self._rules():
            if rule.get("physical_shot_id") and rule["physical_shot_id"] in (
                row.get("group_id"),
                row.get("shot_id"),
                row.get("segment_id"),
            ):
                return True
            if rule.get("source_sha256") and rule["source_sha256"] == row.get("source_sha256"):
                a, b = row.get("start_s"), row.get("end_s")
                if (
                    a is None
                    or b is None
                    or (a < rule.get("safe_out_s", float("inf")) and b > rule.get("safe_in_s", -1))
                ):
                    return True
        return False

    def _register(self, db, key, domain, row):
        if self._excluded(row) or any(
            blocked(Path(str(row.get(k, "")))) for k in ("path", "proof", "evidence_file")
        ):
            return False
        cue = str(row.get("cue") or row.get("segment_id") or "").upper()
        label = str(row.get("text") or "")[:2500]
        if not normalized(label):
            return False
        row = {**row, "episode": key, "text": label}
        if domain == "media":
            row["rights_episode"] = key if key != "_registry" else None
        height = row.get("height")
        height = int(height) if str(height).isdigit() else 0
        data = compact(row)
        uid = hashlib.sha256((domain + data).encode()).hexdigest()[:20]
        cur = db.execute(
            "INSERT OR IGNORE INTO records VALUES(?,?,?,?,?,?,?)",
            (uid, domain, key, cue, height, label, data),
        )
        if not cur.rowcount:
            return False
        # Unique tokens reduce index size and avoid boosting repetitive labels.
        terms = sorted(set(normalized(label)) | set(words(label)))
        db.execute("INSERT INTO lookup(rowid,words) VALUES(?,?)", (cur.lastrowid, " ".join(terms)))
        return True

    def _registry(self, path):
        for sha, asset in read(path, 96_000_000)["assets"].items():
            name = asset.get("primary_path", "")
            aliases = [str(a.get("source_id", "")) for a in asset.get("aliases", [])]
            yield {
                "kind": "registry",
                "source_sha256": sha,
                "source_id": asset.get("asset_id"),
                "text": " ".join([asset.get("title") or "", Path(name).stem, *aliases]),
                "path": name,
                "rights": "not_assessed",
                "evidence_file": str(path),
            }

    def build(self, episode=None):
        import fox_cases
        import fox_media

        if episode is not None and episode not in self.projects:
            raise ValueError("项目索引中没有这个期号")
        registry = self.media / "00_原始素材库/registry.json"
        if not self.projects and not resident(registry):
            raise ValueError("请先用 library register 登记项目，或准备本地原片总表")
        if episode and not self.db.exists():
            raise ValueError("首次建库请不指定期号")
        self._rules()
        notes_path = self.folder / "case_notes.json"
        notes = read(notes_path) if notes_path.exists() else []
        now = datetime.now(timezone.utc).isoformat(timespec="seconds")
        reports, problems = {}, []
        with _atomic_db(self.db) as db:
            if episode:
                with closing(self._connect()) as prev:
                    prev.backup(db)
            db.executescript(TABLES)
            db.execute(f"PRAGMA user_version={SCHEMA}")
            keys = [episode] if episode else list(self.projects)
            if resident(registry):
                keys.append("_registry")
            elif registry.exists() and not episode:
                problems.append("registry.json 未在本机，跳过原片总表")
            for key in keys:
                title = self.titles.get(key, "原片总表")
                p = self.projects.get(key)
                counts = Counter()
                if p and not p.is_dir():
                    problems.append(f"{key} 项目目录缺失")
                    if episode:
                        raise ValueError(problems[-1])
                    continue
                if episode:
                    db.execute(
                        "DELETE FROM lookup WHERE rowid IN (SELECT rowid FROM records WHERE episode=?)",
                        (key,),
                    )
                    db.execute("DELETE FROM records WHERE episode=?", (key,))
                if key == "_registry":
                    sources = [("media", self._registry(registry))]
                else:
                    sources = [("media", fox_media.records(p, key)), ("case", fox_cases.records(p, key))]
                feedback = {
                    note["cue"]: note for note in notes if note.get("episode") == key and note.get("cue")
                }
                for kind, rows in sources:
                    for row in rows:
                        if kind == "case" and row.get("cue") in feedback:
                            note = feedback.pop(row["cue"])
                            row["feedback"] = note["text"]
                            row["feedback_basis"] = "historical_feedback_only"
                            row["text"] = " ".join([row["text"], note.get("technique", ""), note["text"]])
                            counts["note"] += 1
                        counts[kind] += self._register(db, key, kind, row)
                for note in notes:
                    if (
                        note.get("episode") != key
                        or not note.get("text")
                        or (note.get("cue") and note["cue"] not in feedback)
                    ):
                        continue
                    row = {
                        "text": note["text"],
                        "cue": note.get("cue"),
                        "kind": "editorial_note",
                        "technique": note.get("technique"),
                        "path": str(notes_path),
                        "review_status": "historical_feedback_only",
                    }
                    counts["note"] += self._register(db, key, "case", row)
                if episode and key != "_registry" and not (counts["case"] or counts["media"]):
                    raise ValueError("本期未发现可读取的索引，保留原快照")
                reports[key] = dict(counts)
                db.execute(
                    "INSERT OR REPLACE INTO builds VALUES(?,?,?,?)", (key, title, now, compact(counts))
                )
            if not db.execute("SELECT 1 FROM records LIMIT 1").fetchone():
                raise ValueError("没有本地可索引的媒体清单或案例，保留旧库")
            db.execute("INSERT INTO lookup(lookup) VALUES('optimize')")
        return {"updated": now, "db": str(self.db), "counts": reports, "warnings": problems}

    def status(self, episode=None):
        with closing(self._connect()) as db:
            scope, args = (" WHERE episode=?", (episode,)) if episode else ("", ())
            builds = db.execute(
                "SELECT episode,title,updated,report FROM builds" + scope + " ORDER BY episode", args
            )
            projects = [
                dict(episode=k, title=title, updated=ts, **json.loads(info)) for k, title, ts, info in builds
            ]
            counts = Counter()
            for p in projects:
                counts.update({k: p.get(k, 0) for k in ("media", "case", "note")})
            return {
                "counts": dict(counts),
                "projects_with_records": [p for p in projects if any(p.get(k) for k in counts)],
                "without_records": [p["episode"] for p in projects if not any(p.get(k) for k in counts)],
                "scope": "本机清单索引。历史设计各版可并存，数量不代表独立镜头数。",
                "notice": NOTICE,
            }

    def get(self, ref):
        with closing(self._connect()) as db:
            hit = db.execute("SELECT data FROM records WHERE id=?", (ref,)).fetchone()
        if not hit or self._excluded(json.loads(hit[0])):
            raise ValueError("记录不存在或已失效，请重新检索")
        return json.loads(hit[0])

    def history(self, row):
        sha, start, end = (row.get(k) for k in ("source_sha256", "start_s", "end_s"))
        if not sha or start is None or end is None:
            return None
        sql = """SELECT episode,cue,json_extract(data,'$.kind'),json_extract(data,'$.group_id')
                 FROM records WHERE domain='media' AND json_extract(data,'$.source_sha256')=?
                 AND json_extract(data,'$.kind') IN ('plan','selected')
                 AND json_extract(data,'$.start_s')<? AND json_extract(data,'$.end_s')>?
                 ORDER BY episode,cue LIMIT 16"""
        with closing(self._connect()) as db:
            return [
                dict(episode=k, cue=c, kind=kind, group_id=group)
                for k, c, kind, group in db.execute(sql, (sha, end, start))
            ]

    def search(
        self,
        domain,
        query="",
        episode=None,
        cue=None,
        limit=5,
        local_only=False,
        min_height=0,
        mode="all",
        verified_only=False,
    ):
        if (
            domain not in ("media", "case")
            or mode not in ("all", "action", "dialogue")
            or not 1 <= limit <= 20
            or not 0 <= min_height <= 16000
            or len(query) > 180
        ):
            raise ValueError("查询长度上限 180，返回 1 至 20 条，检索范围 all/action/dialogue")
        if domain == "case" and mode != "all":
            raise ValueError("案例只支持 all")
        clauses = ["r.domain=?"]
        args = [domain]
        if episode:
            clauses.append("r.episode=?")
            args.append(episode)
        if cue:
            clauses.append("r.cue=?")
            args.append(cue.upper())
        if min_height:
            clauses.append("r.height>=?")
            args.append(min_height)

        if not normalized(query) and not (episode or cue):
            raise ValueError("请提供关键词、期号或镜头编号")
        if query.strip() and not normalized(query):
            raise ValueError("无可搜索字符")
        phrasing = re.sub(r"(劈开|斩开|斩断|斩碎|劈中|击中|劈砍)", lambda match: " " + match[0] + " ", query)
        chunks = [normalized(q) for q in phrasing.split() if normalized(q)]
        # Explicit spaces separate required concepts. Multiple phrasings can retrieve
        # the same action. The original observation remains visible in every hit.
        chunks = [variants(q) for q in chunks]
        if len(chunks) > 12:
            raise ValueError("最多 12 组关键词")
        sql = "SELECT r.id,r.data FROM records r"
        if chunks:
            sql += " JOIN lookup ON lookup.rowid=r.rowid"
            clauses.append("lookup MATCH ?")
            token_lists = [sorted({token for phrase in group for token in words(phrase)}) for group in chunks]
            args.append(
                " AND ".join("(" + " OR ".join(f'"{w}"' for w in tokens) + ")" for tokens in token_lists)
            )
        sql += " WHERE " + " AND ".join(clauses)
        ranked = []
        with closing(self._connect()) as db:
            for uid, data in db.execute(sql, args):
                row = json.loads(data)
                if self._excluded(row) or (verified_only and row.get("review_status") != "verified_approval"):
                    continue
                key = {"action": "action", "dialogue": "dialogue", "all": "text"}[mode]
                body = normalized(row.get(key))
                if mode == "dialogue":
                    body += normalized(row.get("ocr"))
                if not body:
                    continue
                observed = normalized(row.get("action"))
                hits = [
                    max(
                        ((similarity(q, body) - (0.04 if i else 0), q) for i, q in enumerate(group)),
                        key=lambda v: (v[0], v[1] in observed),
                    )
                    for group in chunks
                ]
                if hits and min(score for score, q in hits) < 0.44:
                    continue
                score = sum(s for s, q in hits) / max(1, len(hits))
                primary = normalized(row.get("action") or row.get("title"))
                if any(q in primary for _, q in hits):
                    score += 0.08
                if row.get("review_status") == "verified_approval":
                    score += 0.06
                if domain == "media":
                    action = observed
                    if mode != "dialogue" and action and len(chunks) > 1:
                        # A source title may list several different actions in the same
                        # long recording. A neighboring shot is not a match for the hit.
                        if any(
                            re.search(requested, query) and not re.search(pattern, action)
                            for requested, pattern in ACTION_GROUPS
                        ):
                            continue
                    if row.get("kind") == "plan" and not action:
                        score -= 0.22
                    if action and any(q in action for _, q in hits):
                        score += 0.16
                    for requested, observed in ACTION_GROUPS:
                        if re.search(requested, query) and re.search(observed, action):
                            score += 0.35
                if row.get("kind") == "selected":
                    score += 0.03
                if row.get("kind") == "registry":
                    score -= 0.09
                if row.get("kind") == "editorial_note":
                    score -= 0.035
                ranked.append((score, uid, row, hits))

        results = []
        seen = set()
        for score, uid, row, hits in sorted(
            ranked, key=lambda x: (-x[0], x[2]["episode"], x[2].get("cue") or "", x[1])
        ):
            media_status = self.location(row.get("path"))
            proof_status = self.location(row.get("proof"))
            if local_only and (media_status if domain == "media" else proof_status) != "local":
                continue
            dedup = (
                row.get("source_sha256") or row.get("path"),
                row.get("start_s"),
                row.get("end_s"),
                row["episode"],
            )
            if domain == "media" and dedup[0] and dedup[1] is not None:
                if dedup in seen:
                    continue
                seen.add(dedup)
            result = {
                "ref": uid,
                "project": self.titles.get(row["episode"], "原片总表"),
                "path_status": media_status,
                "proof_status": proof_status,
                **row,
            }
            if hits:
                result["matching_terms"] = [q for _, q in hits]
                result["match"] = "literal" if all(s == 1 for s, _ in hits) else "related"
            if domain == "media":
                result["usage"] = "candidate_only"
                result["overlapping_plans"] = self.history(row)
                result["hit_fields"] = [
                    k
                    for k in ("action", "dialogue", "ocr", "caption", "title", "author", "source_id")
                    if any(q in normalized(row.get(k)) for _, q in hits)
                ]
                if row.get("start_s") is not None:
                    result["file_timecode"] = clock(row["start_s"])
                if row.get("original_start_s") is not None:
                    result["parent_timecode"] = clock(row["original_start_s"])
            results.append(result)
            if len(results) == limit:
                break
        return {
            "query": query,
            "domain": domain,
            "returned": len(results),
            "results": results,
            "notice": NOTICE,
        }


def clock(t):
    ms = round(float(t) * 1000)
    return f"{ms // 3600000:02}:{(ms // 60000) % 60:02}:{(ms // 1000) % 60:02}.{ms % 1000:03}"


ACTION_GROUPS = (
    ("劈开|斩开|击中|劈砍|斩碎|劈中|斩断", "劈中|劈开|击中|斩开|斩断|斩碎|劈砍"),
    ("消散|破碎|碎裂", "消散|破碎|碎裂|迸裂"),
    ("拔刀|出鞘", "拔刀|出鞘|抽刀"),
    ("仰望|抬头", "仰望|抬头|仰头"),
)


def variants(phrase):
    # Limited, explainable query expansion. Never substitute facts in a source.
    alts = [phrase] + (["影"] if phrase == "雷电影" else [])
    for equivalents in (
        ("雷电影", "雷神"),
        ("冰之女皇", "女皇"),
        ("普契涅拉", "公鸡"),
        ("劈开", "斩开", "斩碎", "劈砍", "斩断", "劈中", "击中"),
        ("对读", "对照"),
        ("连线", "连接线"),
        ("进度条", "百分比加载"),
        ("特写", "近景"),
    ):
        for name in equivalents:
            if name in phrase:
                alts.extend(phrase.replace(name, alt) for alt in equivalents if alt != name)
                break
    return list(dict.fromkeys(alts))


def similarity(q, body):
    if q in body:
        return 1.0
    if len(q) < 4:
        return 0.0
    parts = set(words(q))
    overlap = sum(w in body for w in parts)
    return 0.88 * overlap / len(parts) if overlap > 1 else 0.0


def refresh_after_stage(project, stage):
    """Only refresh an opted-in library. Never alter or hold an editorial gate."""
    if stage not in ("07_source_freeze", "08_track_design", "09_integrated_720_review", "13_seal"):
        return None
    try:
        layout = project / "workspace_paths.json"
        if not resident(layout):
            return None
        info = read(layout)
        if not info.get("media_root") or not info.get("episode_key"):
            return None
        workspace = Path(info["media_root"]).expanduser().resolve().parent.parent
        snapshot = workspace / "00_管理/制作检索/library.sqlite3"
        if not snapshot.exists():
            return None
        lib = Library(workspace)
        key = info["episode_key"]
        if lib.projects.get(key) != project.resolve():
            raise ValueError("工作区期号与目录不一致")
        return {"updated": key, "counts": lib.build(key)["counts"][key]}
    except Exception as exc:
        return {"refresh_warning": str(exc)[:350]}
