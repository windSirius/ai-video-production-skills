"""Reusable, deterministic placement for native B-track evidence. XYXY, exclusive ends."""
from math import isfinite, dist


def _size(box):
    x, y, r, b = box
    if not all(map(isfinite, box)) or min(x, y) < 0 or x >= r or y >= b:
        raise ValueError(f"Invalid pixel box: {box}")
    return r - x, b - y


def _inside(inner, outer):
    _size(inner)
    _size(outer)
    if any(inner[i] < outer[i] or inner[i+2] > outer[i+2] for i in (0, 1)):
        raise ValueError("Reframe the shot: a required region is cropped")


def map_quote(quote, crop, viewport, margin=0):
    """Map source pixels through a centered contain fit. Margin is in output pixels."""
    _inside(quote, crop)
    cw, ch = _size(crop)
    vw, vh = _size(viewport)
    if not isfinite(margin) or margin < 0:
        raise ValueError("Invalid outline margin")
    s = min(vw/cw, vh/ch)
    x = viewport[0] + (vw-cw*s)/2 - crop[0]*s
    y = viewport[1] + (vh-ch*s)/2 - crop[1]*s
    result = (x+quote[0]*s-margin, y+quote[1]*s-margin,
              x+quote[2]*s+margin, y+quote[3]*s+margin)
    _inside(result, viewport)
    return result


def face_crop(size, face, viewport, fraction=.56):
    """Center on an annotated face. Reject impossible crops instead of clipping a face."""
    _inside(face, (0, 0, *size))
    vw, vh = _size(viewport)
    fw, fh = _size(face)
    if not 0 < fraction <= 1:
        raise ValueError("Invalid face scale")
    cx, cy = face[0]+fw/2, face[1]+fh/2
    scale = max(fw/vw, fh/vh)/fraction
    w, h = vw*scale/2, vh*scale/2
    result = (cx-w, cy-h, cx+w, cy+h)
    _inside(result, (0, 0, *size))
    return result


def focus_at(frame, windows):
    """Return (payload, reveal progress) or None. Gaps explicitly remove stale highlights."""
    if type(frame) is not int:
        raise ValueError("Expected integer frame")
    last, result = 0, None
    for start, end, payload in windows:
        if type(start) is not int or type(end) is not int or start < last or start >= end:
            raise ValueError("Focus windows must be ordered, disjoint integer intervals")
        if start <= frame < end:
            result = payload, (frame-start)/(end-start-1) if end-start > 1 else 1.0
        last = end
    return result


def check_connector(points, anchors, tolerance=1):
    """Compare final painted endpoints to the current transformed attachment points."""
    if len(points) < 2 or len(anchors) != 2 or not isfinite(tolerance) or tolerance < 0:
        raise ValueError("Invalid connector")
    for point, target in zip((points[0], points[-1]), anchors):
        if len(point) != 2 or len(target) != 2 or not dist(point, target) <= tolerance:
            raise ValueError("Detached connector")


def font_runs(text, coverage):
    """Choose the first declared font covering each character, keeping source offsets."""
    runs = []
    missing = set()
    for index, ch in enumerate(text):
        if ch in "\t\n\r":
            name = None  # preserve a layout control as its own run
        else:
            name = next((key for key, codepoints in coverage.items() if ord(ch) in codepoints), None)
            if not name:
                missing.add(f"U+{ord(ch):04X}")
                continue
        if runs and runs[-1][2] == name:
            runs[-1] = (runs[-1][0], index+1, name)
        else:
            runs.append((index, index+1, name))
    if missing:
        raise ValueError("Missing glyphs: " + ", ".join(sorted(missing)))
    return runs
