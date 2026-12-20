#!/usr/bin/env python3
"""Create and validate the narration release state machine."""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import shutil
import subprocess
import tempfile
from copy import deepcopy
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


ALLOWED_TRANSITIONS = {
    "machine_verified": "awaiting_human_audition",
    "awaiting_human_audition": "released",
}
LEGAL_STATES = {
    "generating",
    "machine_verified",
    "awaiting_human_audition",
    "released",
    "repair_required",
}
REQUIRED_MACHINE_CHECKS = ("lexical", "signal", "joins", "pronunciation", "full_decode")


def checked_json_ref(value: Any) -> tuple[Path, dict[str, Any]]:
    if not isinstance(value, dict):
        raise ValueError("bound JSON reference is required")
    path = Path(str(value.get("path", ""))).expanduser()
    if not path.is_file() or value.get("sha256") != sha256(path):
        raise ValueError("bound JSON reference path/SHA does not match")
    return path, read_json(path)


def validate_contextual_audition(receipt: dict[str, Any], master: Path, canonical_sha: str) -> None:
    """A continuing 1x audition need not repeat the speed in its final reply."""
    _, context = checked_json_ref(receipt.get("audition_context"))
    if context.get("schema") != "contextual_full_audition_v1":
        raise ValueError("contextual audition schema is invalid")
    if context.get("master_sha256") != sha256(master) or context.get("canonical_sha256") != canonical_sha:
        raise ValueError("contextual audition does not bind the current master/canonical")
    _, capture = checked_json_ref(context.get("conversation_capture"))
    messages = capture.get("messages", [])
    selected = []
    for key, role in (("speed_request", "assistant"), ("master_presentation", "assistant"), ("full_approval", "user")):
        locator = context.get(key, {})
        matches = [m for m in messages if m.get("message_id") == locator.get("message_id")
                   and m.get("timestamp") == locator.get("timestamp") and m.get("role") == role]
        if len(matches) != 1 or not locator.get("quote") or locator["quote"] not in matches[0].get("text", ""):
            raise ValueError(f"contextual audition lacks exact {key} evidence")
        selected.append(matches[0])
    request, presentation, approval = selected
    if not re.search(r"1\s*[×xX倍]|一倍", context["speed_request"]["quote"]):
        raise ValueError("contextual audition lacks a 1x speed request")
    if not re.search(r"完整|整篇|全篇|整条|全长", context["speed_request"]["quote"]):
        raise ValueError("contextual audition request must cover the complete master")
    shown_path = Path(str(receipt.get("master_path", ""))).expanduser()
    from urllib.parse import unquote
    presentation_text = unquote(presentation.get("text", ""))
    master_identified = any(value in presentation_text for value in (str(shown_path), str(master.resolve())))
    if not master_identified and context.get("review_page"):
        # A displayed review page may identify the exact audio via its player.
        # Require the actual linked page, its immutable hash, and a unique local
        # audio source resolving to this master; never infer from page titles.
        from html.parser import HTMLParser
        page_ref = context["review_page"]
        page = Path(str(page_ref.get("path", ""))).expanduser()
        page_identified = any(value in presentation_text for value in (str(page), str(page.resolve())))
        if not page_identified and page_ref.get("display_url"):
            # Local review servers are commonly presented as HTTP links. Verify
            # the actual linked bytes; a title or asserted URL mapping is not
            # sufficient evidence of the displayed artifact.
            from urllib.parse import urlparse, quote
            from urllib.request import urlopen
            display_url = str(page_ref["display_url"])
            parsed = urlparse(display_url)
            if parsed.scheme == "http" and parsed.hostname in {"127.0.0.1", "localhost", "::1"} and unquote(display_url) in presentation_text:
                with urlopen(quote(display_url, safe=":/?=&%[]"), timeout=10) as response:
                    page_identified = hashlib.sha256(response.read()).hexdigest() == page_ref.get("sha256")
        if not page.is_file() or page_ref.get("sha256") != sha256(page) or not page_identified:
            raise ValueError("contextual audition review page binding is invalid")
        class AudioSources(HTMLParser):
            def __init__(self):
                super().__init__()
                self.sources = []
            def handle_starttag(self, tag, attrs):
                attrs = dict(attrs)
                if tag == "audio" and attrs.get("src"):
                    self.sources.append({"src": attrs["src"], "id": attrs.get("id")})
        parser = AudioSources()
        parser.feed(page.read_text(encoding="utf-8"))
        # A review may include repair comparisons as well as its main player.
        # An explicit ID must identify exactly one audio element in the bound page.
        player_id = context.get("review_audio_element_id")
        sources = [item["src"] for item in parser.sources
                   if not player_id or item["id"] == player_id]
        master_identified = len(sources) == 1 and ":" not in sources[0] and (page.parent / unquote(sources[0])).resolve() == master.resolve()
        # A lossless source can be auditioned through an explicitly supported reproducible derivative.
        # Verify the exact displayed player and reproduce its bytes from the
        # current source. A claimed provenance receipt alone is insufficient.
        if not master_identified and context.get("review_proxy"):
            proxy = context["review_proxy"]
            proxy_path = Path(str(proxy.get("path", ""))).expanduser()
            source_ref = proxy.get("source_master", {})
            proxy_profile = (proxy.get("schema"), proxy.get("encoding"))
            profiles = {
                ("reproducible_mp3_audition_v1", "libmp3lame_192k_default"): (["-codec:a", "libmp3lame", "-b:a", "192k"], ".mp3"),
                ("reproducible_aac_audition_v1", "aac_192k_volume_minus1db"): (["-af", "volume=-1dB", "-c:a", "aac", "-b:a", "192k"], ".m4a"),
            }
            if (proxy_profile not in profiles
                    or len(sources) != 1 or ":" in sources[0]
                    or not proxy_path.is_file()
                    or (page.parent / unquote(sources[0])).resolve() != proxy_path.resolve()
                    or proxy.get("sha256") != sha256(proxy_path)
                    or Path(str(source_ref.get("path", ""))).expanduser().resolve() != master.resolve()
                    or source_ref.get("sha256") != sha256(master)):
                raise ValueError("audition proxy binding/profile is invalid")
            scratch = Path(str(proxy.get("verification_cache_dir", ""))).expanduser()
            if not scratch.is_dir():
                raise ValueError("audition proxy needs an existing verification cache directory")
            with tempfile.TemporaryDirectory(prefix="audition_proxy_", dir=scratch) as tmp:
                codec_args, suffix = profiles[proxy_profile]
                reproduced = Path(tmp) / ("review" + suffix)
                subprocess.run(["ffmpeg", "-v", "error", "-i", str(master),
                                *codec_args, str(reproduced)],
                               check=True, capture_output=True)
                if sha256(reproduced) != proxy["sha256"]:
                    raise ValueError("displayed audition proxy is not reproducible from the current master")
            master_identified = True
    if shown_path.resolve() != master.resolve() or not master_identified:
        raise ValueError("contextual audition presentation does not identify the current master path")
    quote = context["full_approval"]["quote"]
    # A direct affirmative continuation can approve the full master that was
    # explicitly presented above; it must not be a bare request to continue.
    contextual_affirmative = re.fullmatch(
        r"\s*(?:没问题|审核通过|审批通过|通过)[，,。\s]*(?:进入下一步|继续下一步)[。！!\s]*", quote
    )
    # A version-bound affirmative is also valid in the same complete-audition
    # context. Reject limitations in the entire captured reply, even when the
    # selected evidence quote is only its affirmative clause.
    version_affirmative = re.fullmatch(
        r"\s*(?:非常好[，,。\s]*)?(?:这一版|这版)(?:审核通过|审批通过)[。！!\s]*", quote
    )
    # Explicit acceptance plus subtitle handoff in the bound full-master
    # audition context is not a bare request to continue.
    subtitle_handoff_affirmative = re.fullmatch(
        r"\s*(?:音频|配音)没问题[，,。\s]+这是字幕[，,。\s]+开始修字幕吧[。！!\s]*", quote
    )
    # Preserve an explicit approval followed by a request to align subtitles.
    # The surrounding full-master request, presentation, hashes and negative
    # scope checks below remain mandatory.
    subtitle_alignment_handoff = re.fullmatch(
        r"\s*(?:审核通过|审批通过)[，,。\s]+[^\n]*(?:匹配字幕|对齐字幕)[^\n]*\s*", quote
    )
    all_approved_subtitle_handoff = re.fullmatch(r"\s*(?:OK[，,\s]*)?审核全部通过[，,\s]+[^\n]*生成\s*srt字幕[^\n]*", quote, re.I)
    full_affirmative = re.search(
        r"(?:听完|完整|整篇|全篇|全长).*(?:通过|没问题|确认无误|可以用|可以了)", quote
    )
    reply = approval.get("text", "").strip()
    if (quote.strip() != reply
            or not (full_affirmative or contextual_affirmative or version_affirmative
                    or subtitle_handoff_affirmative or subtitle_alignment_handoff
                    or all_approved_subtitle_handoff)
            or re.search(r"没听|未听|还没|不通过|未通过|没有通过|未审核|不批准|未批准|有问题|两段|两句|这段|局部|但[是，,]|除了|仅.*通过|只听|开头.{0,3}通过|重配|返修|[？?]", reply)):
        raise ValueError("contextual audition reply is not complete-master approval")
    if context.get("complete_master_scope_reviewed") is not True or not context.get("scope_review_notes"):
        raise ValueError("contextual audition requires an explicit scope review")
    times = [datetime.fromisoformat(m["timestamp"].replace("Z", "+00:00")) for m in selected]
    if not times[0] <= times[1] < times[2]:
        raise ValueError("contextual audition messages are not in request/presentation/approval order")


def machine_check_errors(qa: dict[str, Any], canonical: Path, master: Path) -> list[str]:
    checks = qa.get("machine_checks", {})
    if not isinstance(checks, dict):
        return ["machine_checks must be an object"]
    missing = [name for name in REQUIRED_MACHINE_CHECKS if name not in checks]
    if missing:
        return ["machine QA is missing required checks: " + ", ".join(missing)]
    failed = [name for name in REQUIRED_MACHINE_CHECKS if str(checks.get(name, "")).lower() != "pass"
              and not (name in {"lexical", "pronunciation"} and checks.get(name) == "human_adjudicated")]
    if failed:
        return ["required machine checks must pass: " + ", ".join(failed)]
    if any(checks.get(name) == "human_adjudicated" for name in ("lexical", "pronunciation")):
        try:
            receipt_path, _ = checked_json_ref(qa.get("human_adjudication"))
            validate_audition_receipt(receipt_path, master, sha256(canonical))
            _, review = checked_json_ref(qa.get("recognition_review"))
            if review.get("master_sha256") != sha256(master) or review.get("canonical_sha256") != sha256(canonical):
                raise ValueError("recognition review binding is invalid")
            if review.get("status") != "human_accepted_recognition_ambiguities" or not review.get("raw_asr_evidence"):
                raise ValueError("recognition review must preserve raw ASR evidence and human decision")
            for evidence in review["raw_asr_evidence"]:
                _, raw = checked_json_ref(evidence)
                if raw.get("master", {}).get("sha256") != sha256(master) or raw.get("canonical", {}).get("sha256") != sha256(canonical):
                    raise ValueError("raw ASR evidence does not bind the current master/canonical")
            if not review.get("notes") or review.get("machine_zero_error_claimed") is not False:
                raise ValueError("recognition review must distinguish human acceptance from machine zero errors")
        except (ValueError, OSError, json.JSONDecodeError) as exc:
            return [str(exc)]
    return []


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def read_json(path: Path) -> dict[str, Any]:
    value = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(value, dict):
        raise ValueError(f"{path} must contain a JSON object")
    return value


def write_json(path: Path, value: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def require_current_master(manifest: dict[str, Any], override: Path | None = None) -> Path:
    master = override or Path(str(manifest.get("master_path", ""))).expanduser()
    if not master.is_file():
        raise ValueError(f"master does not exist: {master}")
    expected = str(manifest.get("master_sha256", "")).lower()
    actual = sha256(master)
    if not expected or actual != expected:
        raise ValueError("current master SHA does not match the machine-verified manifest")
    return master.resolve()


def probe_audio(master: Path) -> dict[str, Any]:
    missing = [name for name in ("ffprobe", "ffmpeg") if not shutil.which(name)]
    if missing:
        raise ValueError("required audio probe tools are missing: " + ", ".join(missing))
    try:
        probe = subprocess.run(
            [
                "ffprobe",
                "-v",
                "error",
                "-select_streams",
                "a:0",
                "-show_entries",
                "stream=codec_name,sample_rate,channels:format=duration",
                "-of",
                "json",
                str(master),
            ],
            check=True,
            capture_output=True,
            text=True,
        )
        metadata = json.loads(probe.stdout)
        streams = metadata.get("streams") or []
        duration = float((metadata.get("format") or {}).get("duration", 0) or 0)
        if not streams or duration <= 0:
            raise ValueError("audio probe found no decodable stream or non-positive duration")
        decoded = subprocess.run(
            ["ffmpeg", "-v", "error", "-i", str(master), "-map", "0:a:0", "-f", "null", "-"],
            check=True,
            capture_output=True,
            text=True,
        )
    except (subprocess.CalledProcessError, json.JSONDecodeError, ValueError) as exc:
        detail = exc.stderr.strip() if isinstance(exc, subprocess.CalledProcessError) else str(exc)
        raise ValueError(f"actual narration master failed audio probe/decode: {detail}") from exc
    stream = streams[0]
    return {
        "status": "pass",
        "master_sha256": sha256(master),
        "duration_seconds": duration,
        "codec": stream.get("codec_name"),
        "sample_rate": int(stream.get("sample_rate", 0) or 0),
        "channels": int(stream.get("channels", 0) or 0),
        "full_decode_exit_code": decoded.returncode,
    }


def validate_machine_qa(canonical: Path, master: Path, machine_qa: Path) -> tuple[dict[str, Any], dict[str, Any]]:
    qa = read_json(machine_qa)
    if str(qa.get("status", "")).lower() != "pass":
        raise ValueError("machine QA must have status=pass")
    checks = qa.get("machine_checks", {})
    check_errors = machine_check_errors(qa, canonical, master)
    if check_errors:
        raise ValueError("; ".join(check_errors))
    if str(qa.get("canonical_sha256", "")).lower() != sha256(canonical):
        raise ValueError("machine QA does not bind the current canonical text SHA")
    if str(qa.get("master_sha256", "")).lower() != sha256(master):
        raise ValueError("machine QA does not bind the actual narration master SHA")
    return qa, checks


def validate_compound_audition(receipt, master, canonical_sha):
    """Carry approval only across exact PCM ranges explicitly approved by the user.

    This does not assert a fresh contiguous audition of the assembled master.
    """
    import wave
    _, approval = checked_json_ref(receipt.get("compound_approval"))
    if approval.get("schema") == "approved_local_patch_v1":
        import importlib.util
        spec = importlib.util.spec_from_file_location('approved_patch_validation', Path(__file__).with_name('approved_patch_validation.py'))
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module.validate(approval, receipt, master, canonical_sha, validate_audition_receipt)
    if approval.get("schema") != "compound_source_audio_approval_v1":
        raise ValueError("invalid compound approval schema")
    if approval.get("assembled_master", {}).get("sha256") != sha256(master) or approval.get("canonical", {}).get("sha256") != canonical_sha:
        raise ValueError("compound approval master/canonical mismatch")
    if receipt.get("complete_master_audition") is not False or receipt.get("full_speed_1x_audition") is not False:
        raise ValueError("compound approval must not claim new full-master audition")
    if receipt.get("approval_basis") != "approved_components_pcm_exact":
        raise ValueError("compound approval basis is missing")
    _, opening = checked_json_ref(approval.get("opening_approval"))
    if opening.get("decision") != "approved" or not opening.get("user_quote") or opening.get("canonical", {}).get("sha256") != canonical_sha:
        raise ValueError("opening lacks a bound explicit approval")
    reply = approval.get("user_reply", "")
    if (not re.search(r"(?:整篇|全篇).*听完.*通过", reply)
            or re.search(r"没听|未听|还没|不通过|未通过|没有通过|未审核|不批准|未批准|有问题|重配|返修|[？?]", reply)):
        raise ValueError("remaining master lacks explicit complete approval")
    if approval.get("new_merged_file_contiguous_replay_claimed") is not False:
        raise ValueError("compound receipt must preserve actual audition scope")
    rows = approval.get("coverage", [])
    if len(rows) != 2:
        raise ValueError("compound repair requires opening and unchanged remainder")
    with wave.open(str(master), "rb") as dst:
        cursor = 0
        for i, row in enumerate(rows):
            span = row.get("current_samples", [])
            if len(span) != 2 or any(type(x) is not int for x in span) or span[0] != cursor or not cursor < span[1] <= dst.getnframes():
                raise ValueError("approval coverage must be contiguous and nonoverlapping")
            ref = row.get("reviewed_audio", {})
            src = Path(str(ref.get("path", "")))
            if not src.is_file() or sha256(src) != ref.get("sha256"):
                raise ValueError("approved source path/SHA mismatch")
            if i == 0 and (ref["sha256"] != opening.get("presented_audio", {}).get("sha256") or row.get("approval") != opening.get("user_quote")):
                raise ValueError("opening approval does not match source")
            if i == 1 and row.get("approval") != approval["user_reply"]:
                raise ValueError("remaining source approval mismatch")
            with wave.open(str(src), "rb") as original:
                if (original.getnchannels(), original.getsampwidth(), original.getframerate()) != (dst.getnchannels(), dst.getsampwidth(), dst.getframerate()):
                    raise ValueError("approved PCM format differs")
                source_start = 0 if i == 0 else span[0]
                if source_start + span[1] - span[0] > original.getnframes():
                    raise ValueError("approved source range exceeds file")
                original.setpos(source_start); dst.setpos(span[0]); remaining = span[1] - span[0]
                while remaining:
                    n = min(remaining, 65536)
                    if dst.readframes(n) != original.readframes(n):
                        raise ValueError("current PCM differs from explicitly approved source")
                    remaining -= n
            cursor = span[1]
        if cursor != dst.getnframes():
            raise ValueError("approval coverage does not reach actual tail")


def validate_audition_receipt(
    receipt_path: Path,
    master: Path,
    canonical_sha256: str,
) -> dict[str, Any]:
    receipt = read_json(receipt_path)
    if receipt.get("schema_version") != "human_audition_v1":
        raise ValueError("human audition receipt schema_version must be human_audition_v1")
    if receipt.get("status") != "approved":
        raise ValueError("human audition receipt must have status=approved")
    compound = receipt.get("approval_basis") == "approved_components_pcm_exact"
    if compound:
        validate_compound_audition(receipt, master, canonical_sha256)
    if not compound and receipt.get("full_speed_1x_audition") is not True:
        raise ValueError("human audition receipt must confirm full_speed_1x_audition=true")
    if receipt.get("speed_confirmation_basis") == "contextual_requested_1x":
        validate_contextual_audition(receipt, master, canonical_sha256)
    if not compound and receipt.get("complete_master_audition") is not True:
        raise ValueError("human audition receipt must confirm complete_master_audition=true")
    master_sha = sha256(master)
    if str(receipt.get("master_sha256", "")).lower() != master_sha:
        raise ValueError("human audition receipt does not bind the current master SHA")
    if str(receipt.get("canonical_sha256", "")).lower() != canonical_sha256:
        raise ValueError("human audition receipt does not bind the canonical SHA")
    receipt_master = Path(str(receipt.get("master_path", ""))).expanduser()
    if not receipt_master.is_file() or receipt_master.resolve() != master.resolve():
        raise ValueError("human audition receipt does not bind the current master path")
    for field in ("reviewer", "approval_ref", "approved_at"):
        if not str(receipt.get(field, "")).strip():
            raise ValueError(f"human audition receipt requires {field}")
    return receipt


def machine_verified(canonical: Path, master: Path, machine_qa: Path) -> dict[str, Any]:
    qa, checks = validate_machine_qa(canonical, master, machine_qa)
    audio_probe = probe_audio(master)
    timestamp = now_iso()
    return {
        "schema_version": "audio_release_v2",
        "state": "machine_verified",
        "release_ready": False,
        "canonical_path": str(canonical.resolve()),
        "canonical_sha256": sha256(canonical),
        "master_path": str(master.resolve()),
        "master_sha256": sha256(master),
        "machine_qa_path": str(machine_qa.resolve()),
        "machine_qa_sha256": sha256(machine_qa),
        "machine_checks": checks,
        "audio_probe": audio_probe,
        "human_audition": {
            "status": "not_started",
            "reviewer": None,
            "approval_ref": None,
            "approved_master_sha256": None,
        },
        "history": [{"state": "machine_verified", "at": timestamp}],
    }


def transition_to_audition(manifest: dict[str, Any]) -> dict[str, Any]:
    if manifest.get("state") != "machine_verified":
        raise ValueError("only machine_verified may enter awaiting_human_audition")
    validation = validate(manifest)
    if validation["status"] != "pass":
        raise ValueError("machine-verified manifest is invalid: " + "; ".join(validation["errors"]))
    result = deepcopy(manifest)
    result["state"] = "awaiting_human_audition"
    result["release_ready"] = False
    result["human_audition"] = {
        "status": "pending",
        "reviewer": None,
        "approval_ref": None,
        "approved_master_sha256": None,
    }
    result.setdefault("history", []).append({"state": "awaiting_human_audition", "at": now_iso()})
    return result


def release(
    manifest: dict[str, Any],
    master: Path,
    audition_receipt: Path,
) -> tuple[dict[str, Any], dict[str, Any]]:
    if manifest.get("state") != "awaiting_human_audition":
        raise ValueError("only awaiting_human_audition may be released")
    validation = validate(manifest)
    if validation["status"] != "pass":
        raise ValueError("awaiting-audition manifest is invalid: " + "; ".join(validation["errors"]))
    current = require_current_master(manifest, master)
    source_receipt = validate_audition_receipt(
        audition_receipt,
        current,
        str(manifest.get("canonical_sha256", "")),
    )
    reviewer = str(source_receipt["reviewer"]).strip()
    approval_ref = str(source_receipt["approval_ref"]).strip()
    timestamp = str(source_receipt["approved_at"]).strip()
    master_sha = sha256(current)
    audition = {
        "status": "approved",
        "reviewer": reviewer,
        "approval_ref": approval_ref,
        "approved_at": timestamp,
        "approved_master_sha256": master_sha,
        "full_speed_1x_audition": source_receipt["full_speed_1x_audition"],
        "complete_master_audition": source_receipt["complete_master_audition"],
        "approval_basis": source_receipt.get("approval_basis", "full_master_audition"),
        "receipt_path": str(audition_receipt.resolve()),
        "receipt_sha256": sha256(audition_receipt),
    }
    result = deepcopy(manifest)
    result["state"] = "released"
    result["release_ready"] = True
    result["human_audition"] = audition
    result.setdefault("history", []).append({"state": "released", "at": now_iso(), "approved_at": timestamp})
    receipt = {
        "schema_version": "voice_release_v2",
        "status": "approved",
        "release_ready": True,
        "master_path": str(current),
        "master_sha256": master_sha,
        "canonical_sha256": result["canonical_sha256"],
        "reviewer": reviewer,
        "approval_ref": approval_ref,
        "approved_at": timestamp,
        "full_speed_1x_audition": source_receipt["full_speed_1x_audition"],
        "complete_master_audition": source_receipt["complete_master_audition"],
        "approval_basis": source_receipt.get("approval_basis", "full_master_audition"),
        "audition_receipt_path": str(audition_receipt.resolve()),
        "audition_receipt_sha256": sha256(audition_receipt),
    }
    return result, receipt


def validate(manifest: dict[str, Any]) -> dict[str, Any]:
    state = str(manifest.get("state", ""))
    ready = bool(manifest.get("release_ready"))
    audition = manifest.get("human_audition") or {}
    errors: list[str] = []
    if state not in LEGAL_STATES:
        errors.append(f"unknown audio release state: {state}")
    try:
        master = require_current_master(manifest)
    except ValueError as exc:
        master = None
        errors.append(str(exc))
    canonical = Path(str(manifest.get("canonical_path", ""))).expanduser()
    if not canonical.is_file() or str(manifest.get("canonical_sha256", "")).lower() != sha256(canonical):
        errors.append("canonical path/SHA binding is invalid")
    machine_qa = Path(str(manifest.get("machine_qa_path", ""))).expanduser()
    if not machine_qa.is_file() or str(manifest.get("machine_qa_sha256", "")).lower() != sha256(machine_qa):
        errors.append("machine QA path/SHA binding is invalid")
    elif canonical.is_file() and master is not None:
        try:
            validated_qa, _ = validate_machine_qa(canonical, master, machine_qa)
            if manifest.get("machine_checks") != validated_qa.get("machine_checks"):
                errors.append("audio manifest machine checks differ from the bound QA")
        except ValueError as exc:
            errors.append(str(exc))
    checks = manifest.get("machine_checks")
    if not isinstance(checks, dict):
        errors.append("machine_checks must be an object")
    else:
        for name in REQUIRED_MACHINE_CHECKS:
            if str(checks.get(name, "")).lower() != "pass" and not (name in {"lexical", "pronunciation"} and checks.get(name) == "human_adjudicated"):
                errors.append(f"required machine check is not pass: {name}")
    if state == "released":
        if not ready:
            errors.append("released manifest must set release_ready=true")
        if audition.get("status") != "approved":
            errors.append("released manifest must have approved human audition")
        if master is None or audition.get("approved_master_sha256") != sha256(master):
            errors.append("human approval is not bound to the current master SHA")
        receipt_path = Path(str(audition.get("receipt_path", ""))).expanduser()
        if not receipt_path.is_file() or str(audition.get("receipt_sha256", "")).lower() != sha256(receipt_path):
            errors.append("human audition receipt path/SHA binding is invalid")
        elif master is not None:
            try:
                validate_audition_receipt(
                    receipt_path,
                    master,
                    str(manifest.get("canonical_sha256", "")),
                )
            except ValueError as exc:
                errors.append(str(exc))
    elif ready:
        errors.append("non-released manifest cannot set release_ready=true")
    history = manifest.get("history")
    if not isinstance(history, list) or not history:
        errors.append("audio release history is missing")
    else:
        bad_history = [row for row in history if not isinstance(row, dict) or row.get("state") not in LEGAL_STATES]
        if bad_history:
            errors.append("audio release history contains an illegal state")
    return {"status": "pass" if not errors else "fail", "state": state, "errors": errors}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)

    machine = sub.add_parser("machine-verify")
    machine.add_argument("--canonical", type=Path, required=True)
    machine.add_argument("--master", type=Path, required=True)
    machine.add_argument("--machine-qa", type=Path, required=True)
    machine.add_argument("--output", type=Path, required=True)

    audition = sub.add_parser("await-audition")
    audition.add_argument("--manifest", type=Path, required=True)
    audition.add_argument("--output", type=Path, required=True)

    approve = sub.add_parser("release")
    approve.add_argument("--manifest", type=Path, required=True)
    approve.add_argument("--master", type=Path, required=True)
    approve.add_argument("--audition-receipt", type=Path, required=True)
    approve.add_argument("--output", type=Path, required=True)
    approve.add_argument("--release-output", type=Path, required=True)

    check = sub.add_parser("validate")
    check.add_argument("--manifest", type=Path, required=True)

    args = parser.parse_args()
    try:
        if args.command == "machine-verify":
            result = machine_verified(args.canonical, args.master, args.machine_qa)
            write_json(args.output, result)
        elif args.command == "await-audition":
            result = transition_to_audition(read_json(args.manifest))
            write_json(args.output, result)
        elif args.command == "release":
            result, receipt = release(
                read_json(args.manifest),
                args.master,
                args.audition_receipt,
            )
            write_json(args.output, result)
            write_json(args.release_output, receipt)
        else:
            result = validate(read_json(args.manifest))
            print(json.dumps(result, ensure_ascii=False, indent=2))
            return 0 if result["status"] == "pass" else 1
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        print(json.dumps({"status": "fail", "error": str(exc)}, ensure_ascii=False, indent=2))
        return 1
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
