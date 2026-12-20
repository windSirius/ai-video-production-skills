#!/usr/bin/env python3
"""Check decoded alpha and optionally the dark outline around a reference glyph mask."""
import argparse
import json
from PIL import Image, ImageChops, ImageFilter


def audit(frame, state, fill=None, radius=1, dark=90, min_alpha=160):
    """Use a matching L mask (all glyph fills, no outline) at full opacity."""
    if frame.mode != "RGBA" or state not in ("hidden", "active"):
        raise ValueError("Require decoded RGBA frame and known state")
    if not 1 <= radius <= 32 or not 0 <= dark < 255 or not 1 <= min_alpha <= 255:
        raise ValueError("Invalid outline settings")
    alpha = frame.getchannel("A")
    low, high = alpha.getextrema()
    errors = []
    if state == "hidden" and high:
        errors.append("unexpected_visible_pixels")
    if state == "active" and (not high or low):
        errors.append("missing_content_or_no_clear_background")
    result = {"alpha_range": [low, high], "errors": errors, "outline_checked": fill is not None}
    if fill is not None:
        if state != "active" or fill.size != frame.size or fill.mode != "L":
            raise ValueError("Require active frame with same-size L fill mask")
        core = fill.point(lambda p: 255 if p >= 128 else 0)
        box = core.getbbox()
        if not box:
            raise ValueError("Empty reference mask")
        if min(*box[:2], frame.width-box[2], frame.height-box[3]) < radius:
            errors.append("clipped_outline")
        halo = ImageChops.subtract(core.filter(ImageFilter.MaxFilter(radius*2+1)), core)
        opaque = alpha.point(lambda p: 255 if p >= min_alpha else 0)
        rgb = frame.convert("RGB")
        channels = rgb.split()
        bright = ImageChops.lighter(channels[0], ImageChops.lighter(*channels[1:]))
        ink = bright.point(lambda p: 255 if p <= dark else 0)
        missing = ImageChops.subtract(halo, ImageChops.multiply(opaque, ink))
        absent = ImageChops.subtract(core, opaque)
        result.update(missing_outline_pixels=missing.histogram()[255],
                      missing_outline_bounds=missing.getbbox(), missing_fill_bounds=absent.getbbox())
        if result["missing_outline_pixels"]:
            errors.append("incomplete_dark_outline")
        if result["missing_fill_bounds"]:
            errors.append("missing_text_alpha")
    result["status"] = "fail" if errors else "pass"
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("frame")
    parser.add_argument("--state", required=True, choices=("active", "hidden"))
    parser.add_argument("--fill-mask")
    parser.add_argument("--radius", type=int, default=1)
    parser.add_argument("--dark", type=int, default=90)
    parser.add_argument("--min-alpha", type=int, default=160)
    args = parser.parse_args()
    try:
        with Image.open(args.frame) as frame:
            if args.fill_mask:
                with Image.open(args.fill_mask) as fill:
                    report = audit(frame, args.state, fill, args.radius, args.dark, args.min_alpha)
            else:
                report = audit(frame, args.state)
    except (ValueError, OSError) as e:
        parser.error(str(e))
    print(json.dumps(report))
    return int(bool(report["errors"]))


if __name__ == "__main__":
    raise SystemExit(main())
