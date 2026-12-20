#!/usr/bin/env python3
"""Freeze user SRT timing separately from text approval; reject later drift."""
from __future__ import annotations

import argparse
import hashlib
import json
import re
from datetime import datetime, timezone
from pathlib import Path

from srt_utils import TIMING_RE, sha256, to_ms


def timing_rows(path: Path) -> list[dict]:
    return parse_timing(path.read_bytes())


def parse_timing(content: bytes) -> list[dict]:
    raw = content.decode("utf-8-sig").strip()
    if not raw:
        raise ValueError("empty SRT")
    rows = []
    for position, block in enumerate(re.split(r"\r?\n\s*\r?\n+", raw), 1):
        lines = block.splitlines()
        if len(lines) < 3 or not lines[0].strip().isdigit():
            raise ValueError(f"invalid indexed SRT entry {position}")
        match = TIMING_RE.fullmatch(lines[1].strip())
        if not match:
            raise ValueError(f"invalid timing line at entry {position}")
        rows.append({"position": position, "index": int(lines[0].strip()),
                     "start_ms": to_ms(match[1]), "end_ms": to_ms(match[2])})
    return rows


def fingerprint(rows: list[dict]) -> str:
    payload = json.dumps(rows, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(payload.encode()).hexdigest()


def load_lock(path: Path) -> dict:
    data = json.loads(path.read_text(encoding="utf-8"))
    if data.get("schema_version") != "user_srt_timing_lock_v1":
        raise ValueError("invalid user timing lock schema")
    snapshot = Path(data["snapshot"]["path"])
    if sha256(snapshot) != data["snapshot"]["sha256"]:
        raise ValueError("timing source snapshot changed")
    rows = timing_rows(snapshot)
    if rows != data["cues"] or fingerprint(rows) != data["timing_sha256"]:
        raise ValueError("timing lock does not match source snapshot")
    return data


def check_lock(lock_path: Path, srt: Path) -> dict:
    data = load_lock(lock_path)
    expected, actual = data["cues"], timing_rows(srt)
    diffs = [{"position": i + 1, "expected": expected[i] if i < len(expected) else None,
              "actual": actual[i] if i < len(actual) else None}
             for i in range(max(len(expected), len(actual)))
             if i >= len(expected) or i >= len(actual) or expected[i] != actual[i]]
    return {"status": "pass" if not diffs else "fail",
            "timing_lock_path": str(lock_path.resolve()), "timing_lock_sha256": sha256(lock_path),
            "baseline_timing_sha256": data["timing_sha256"],
            "candidate_timing_sha256": fingerprint(actual),
            "srt_path": str(srt.resolve()), "srt_sha256": sha256(srt),
            "cue_count": len(actual), "changed_cues": diffs,
            "text_approval_inferred": False, "audio_release_inferred": False}


def bound_check(srt: Path, explicit: Path | None = None) -> dict | None:
    """Explicit binding or adjacent lock. Do not search unrelated episodes."""
    path = explicit or srt.parent / "user_timing_lock.json"
    if explicit or path.exists():
        return check_lock(path, srt)
    return None


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    lock = sub.add_parser("lock")
    lock.add_argument("--srt", type=Path, required=True)
    lock.add_argument("--snapshot", type=Path, required=True)
    lock.add_argument("--output", type=Path, required=True)
    lock.add_argument("--user-quote", required=True)
    lock.add_argument("--supersedes", type=Path)
    check = sub.add_parser("check")
    check.add_argument("--lock", type=Path, required=True)
    check.add_argument("--srt", type=Path, required=True)
    check.add_argument("--output", type=Path)
    args = parser.parse_args()
    try:
        if args.command == "lock":
            if not args.user_quote.strip():
                raise ValueError("an actual user timing decision is required")
            if args.output.exists() or args.snapshot.exists():
                raise ValueError("immutable lock/snapshot exists; allocate a new version")
            if args.srt.resolve() in {args.snapshot.resolve(), args.output.resolve()}:
                raise ValueError("never overwrite the user source")
            if args.snapshot.resolve() == args.output.resolve():
                raise ValueError("snapshot and lock need separate paths")
            content = args.srt.read_bytes()
            rows = parse_timing(content)
            previous = None
            if args.supersedes:
                load_lock(args.supersedes)
                previous = {"path": str(args.supersedes.resolve()), "sha256": sha256(args.supersedes)}
            args.snapshot.parent.mkdir(parents=True, exist_ok=True)
            with args.snapshot.open("xb") as handle:
                handle.write(content)
            issues = [r["position"] for i, r in enumerate(rows)
                      if r["end_ms"] <= r["start_ms"]
                      or (i and r["start_ms"] < rows[i - 1]["end_ms"])
                      or r["index"] != i + 1]
            result = {"schema_version": "user_srt_timing_lock_v1", "status": "timing_only_frozen",
                      "created_at": datetime.now(timezone.utc).isoformat(),
                      "user_quote": args.user_quote, "source_role": "user_designated_initial_srt",
                      "original": {"path": str(args.srt.resolve()), "sha256": hashlib.sha256(content).hexdigest()},
                      "snapshot": {"path": str(args.snapshot.resolve()), "sha256": sha256(args.snapshot)},
                      "cue_count": len(rows), "last_end_ms": rows[-1]["end_ms"],
                      "timing_sha256": fingerprint(rows), "cues": rows,
                      "timing_issue_positions": issues, "supersedes": previous,
                      "text_approved": False, "production_release_inferred": False}
        else:
            result = check_lock(args.lock, args.srt)
        if args.output:
            args.output.parent.mkdir(parents=True, exist_ok=True)
            with args.output.open("x", encoding="utf-8") as handle:
                json.dump(result, handle, ensure_ascii=False, indent=2)
                handle.write("\n")
        print(json.dumps({k: v for k, v in result.items() if k != "cues"}, ensure_ascii=False, indent=2))
        return 1 if result.get("status") == "fail" else 0
    except (OSError, ValueError, KeyError, TypeError) as exc:
        print(json.dumps({"status": "fail", "error": str(exc)}, ensure_ascii=False))
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
