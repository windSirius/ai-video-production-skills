#!/usr/bin/env python3
"""Prepare a private, independent creator profile outside this checkout.

The WAV stays in place. This only prepares configuration, never a voice model,
a project, a generation receipt or an approval.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import re
import wave

ROOT = Path(__file__).resolve().parents[1]
HOUSE = ROOT / "skills/zhangyanfa-video-production/assets/house_style.v2.json"
PROFILE = ROOT / "skills/voxcpm-batch-dubbing/references/foxjiu-generation-profile.json"


def digest(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def write_private(path: Path, data: dict) -> None:
    with path.open("x", encoding="utf-8") as handle:
        path.chmod(0o600)
        json.dump(data, handle, indent=2, ensure_ascii=False)
        handle.write("\n")


def create(args: argparse.Namespace) -> Path:
    output = args.output_dir.expanduser().resolve()
    if output.is_relative_to(ROOT):
        raise ValueError("Use a private directory outside this checkout")
    if output.exists() or args.output_dir.expanduser().is_symlink():
        raise ValueError("Choose a new output directory")
    if not re.fullmatch(r"[a-zA-Z][a-zA-Z0-9_-]{0,47}", args.name) or "foxjiu" in args.name.lower():
        raise ValueError("Use an independent ASCII identifier, e.g. my_channel")
    if not args.signoff.strip() or not args.font.strip():
        raise ValueError("Specify your own signoff and font")
    audio = args.audio.expanduser().resolve(strict=True)
    script = args.transcript_file.expanduser().resolve(strict=True)
    if not args.confirm_rights or not audio.is_file() or not script.is_file():
        raise ValueError("An authorized WAV and an accurate transcript are required")
    with wave.open(str(audio), "rb") as wav:
        count = wav.getnframes()
        if count <= 0:
            raise ValueError("Empty reference WAV")
        wav.setpos(count - 1)
        if len(wav.readframes(1)) != wav.getnchannels() * wav.getsampwidth():
            raise ValueError("Truncated reference WAV")
    transcript = script.read_text(encoding="utf-8-sig").removesuffix("\n")
    if not transcript.strip():
        raise ValueError("Empty transcript")
    sha = digest(audio)
    house = json.loads(HOUSE.read_text(encoding="utf-8"))
    house["profile_id"] = args.name + "_house_v2"
    house["delivery_defaults"].update(voice_reference_sha256=sha, fixed_signoff=args.signoff)
    if args.transparent_subtitles:
        house["delivery_defaults"]["deliver_transparent_subtitles"] = True
    house["captions"]["font_family"] = args.font
    house["cover"].update(default_style_variant="creator_custom", font_family=args.font,
                          visual_surface="creator_custom", typography_profile="creator_custom")
    template = json.loads(PROFILE.read_text(encoding="utf-8"))
    profile = {key: template[key] for key in (
        "schema", "generation_config", "seed_policy", "expected_output_sample_rate",
        "generation_block_preferred_spoken_chars")}
    profile.update(profile_id=args.name + "_ane_v1", fixed_voice_reference_sha256=sha)
    rule = {"schema": "creator_fixed_voice_reference_v1", "profile_id": args.name,
            "original_path": str(audio), "sha256": sha, "transcript": transcript}
    # Exclusive creation keeps existing profiles, media and project state untouched.
    output.mkdir(mode=0o700, parents=True, exist_ok=False)
    rule_path = output / "voice_reference.json"
    profile_path = output / "generation_profile.json"
    write_private(rule_path, rule)
    write_private(profile_path, profile)
    write_private(output / "house_style.json", house)
    write_private(output / "source_manifest.json", {
        "reference_audio": str(audio), "reference_audio_sha256": sha,
        "reference_transcript": transcript, "reference_rule_sha256": digest(rule_path),
        "generation_profile": {"path": str(profile_path), "sha256": digest(profile_path)},
        "generation_config": dict(profile["generation_config"], prompt_text=transcript,
                                  prompt_wav_path=str(audio), reference_wav_path=str(audio)),
        "seed_policy": profile["seed_policy"], "texts": [],
    })
    return output


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--name", required=True, help="Independent profile identifier")
    parser.add_argument("--audio", type=Path, required=True, help="Authorized PCM WAV")
    parser.add_argument("--transcript-file", type=Path, required=True, help="Exact UTF-8 transcript")
    parser.add_argument("--signoff", required=True, help="Your own closing line")
    parser.add_argument("--font", required=True, help="Local, licensed font family")
    parser.add_argument("--output-dir", type=Path, required=True, help="New private directory")
    parser.add_argument("--transparent-subtitles", action="store_true",
                        help="Require an additional transparent subtitle master for split delivery")
    parser.add_argument("--confirm-rights", action="store_true", required=True,
                        help="I have permission to use this voice for synthesis")
    args = parser.parse_args()
    try:
        path = create(args)
    except (OSError, EOFError, ValueError, wave.Error) as error:
        parser.error(str(error) or "Invalid reference WAV")
    print(f"Created {path}. Keep it private. Verify with --rule before use.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
