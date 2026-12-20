"""Validate inherited full-master approval plus an actually approved local clip.

Never assert that the newly assembled file received a contiguous full audition.
All retained PCM and the entire approved review clip must match byte for byte.
"""
from pathlib import Path
import hashlib
import json
import re
import wave
import struct


def digest(path):
    with Path(path).open('rb') as f:
        return hashlib.file_digest(f, 'sha256').hexdigest()


def file_ref(ref):
    p = Path(ref.get('path', ''))
    if not p.is_file() or digest(p) != ref.get('sha256'):
        raise ValueError('approved patch reference path/SHA mismatch')
    return p


def validate(approval, receipt, master, canonical_sha, validate_base):
    if approval.get('schema') != 'approved_local_patch_v1':
        raise ValueError('invalid local-patch schema')
    if receipt.get('full_speed_1x_audition') is not False or receipt.get('complete_master_audition') is not False:
        raise ValueError('local-patch approval must not claim a new full audition')
    if receipt.get('approval_basis') != 'approved_components_pcm_exact':
        raise ValueError('local-patch approval basis missing')
    if file_ref(approval['assembled_master']).resolve() != master.resolve():
        raise ValueError('local-patch assembled master mismatch')
    canonical = file_ref(approval['canonical'])
    if digest(canonical) != canonical_sha:
        raise ValueError('local-patch canonical mismatch')
    base = file_ref(approval['base_master'])
    old_text = file_ref(approval['base_canonical'])
    base_receipt = file_ref(approval['base_audition'])
    base_data = json.loads(base_receipt.read_text())
    if base_data.get('approval_basis') == 'approved_components_pcm_exact':
        raise ValueError('local-patch base must have its own complete audition')
    validate_base(base_receipt, base, digest(old_text))
    capture = json.loads(file_ref(approval['conversation_capture']).read_text())
    messages = {x['message_id']: x for x in capture['messages']}
    if len(messages) != len(capture['messages']):
        raise ValueError('duplicate conversation message id')
    correction = approval['correction_authorization']
    msg = messages.get(correction['message_id'], {})
    if msg.get('role') != 'user' or correction['quote'] not in msg.get('text', ''):
        raise ValueError('canonical correction lacks exact user evidence')
    changed = old_text.read_text()
    for change in approval['text_changes']:
        old, new = change['old'], change['new']
        if not old or changed.count(old) != 1 or old not in correction['quote'] or new not in correction['quote']:
            raise ValueError('canonical correction does not match authorized text')
        changed = changed.replace(old, new, 1)
    if changed != canonical.read_text():
        raise ValueError('canonical contains an unapproved edit')
    clip = file_ref(approval['review_clip'])
    shown = messages.get(approval['clip_presentation']['message_id'], {})
    from urllib.parse import unquote
    if shown.get('role') != 'assistant' or str(clip) not in unquote(shown.get('text', '')):
        raise ValueError('local review clip was not presented')
    accepted = approval['patch_approval']
    msg = messages.get(accepted['message_id'], {})
    quote = accepted['quote']
    if msg.get('role') != 'user' or quote != msg.get('text', '').strip().rstrip('。！!') or not re.fullmatch(r'局部修订通过|局部试听通过|这段通过|这个音频通过', quote):
        raise ValueError('local review lacks explicit patch approval')
    from datetime import datetime
    if datetime.fromisoformat(shown['timestamp'].replace('Z', '+00:00')) >= datetime.fromisoformat(msg['timestamp'].replace('Z', '+00:00')):
        raise ValueError('patch approval predates presentation')
    start = approval['review_origin_sample']
    if type(start) is not int or start < 0:
        raise ValueError('invalid review origin')
    with PcmWave(base) as src, PcmWave(clip) as part, PcmWave(master) as dst:
        fmt = lambda f: f.format
        if fmt(src) != fmt(dst) or fmt(part) != fmt(dst) or src.getnframes() != dst.getnframes():
            raise ValueError('local patch changes PCM format or clock')
        end = start + part.getnframes()
        if not start < end <= dst.getnframes():
            raise ValueError('review clip exceeds master')
        for a, b, source, offset in ((0, start, src, 0), (start, end, part, 0), (end, dst.getnframes(), src, end)):
            dst.setpos(a); source.setpos(offset); remaining = b-a
            while remaining:
                n = min(remaining, 65536)
                if dst.readframes(n) != source.readframes(n):
                    raise ValueError('PCM differs from approved base or reviewed clip')
                remaining -= n


class PcmWave:
    """Read exact RIFF PCM bytes, including IEEE float used by current masters."""
    def __init__(self, path):
        self.f = Path(path).open('rb')
        try:
            head = self.f.read(12)
            if head[:4] != b'RIFF' or head[8:] != b'WAVE':
                raise ValueError('unsupported PCM container')
            fmt = None
            data = None
            while chunk := self.f.read(8):
                if len(chunk) != 8:
                    raise ValueError('truncated WAV chunk')
                tag, size = struct.unpack('<4sI', chunk)
                offset = self.f.tell()
                if tag == b'fmt ':
                    fmt = self.f.read(size)
                elif tag == b'data':
                    data = (offset, size)
                self.f.seek(offset + size + size % 2)
            if fmt is None or len(fmt) < 16 or data is None:
                raise ValueError('WAV lacks format/data')
            code, channels, rate, byte_rate, align, bits = struct.unpack('<HHIIHH', fmt[:16])
            if code not in (1, 3) or not channels or not rate or align != channels * ((bits + 7)//8) or byte_rate != rate * align:
                raise ValueError('unsupported or invalid PCM format')
            if code == 3 and bits not in (32, 64):
                raise ValueError('unsupported float width')
            self.format = (code, channels, rate, bits, align)
            self.offset, self.size = data
            if self.size % align or self.offset + self.size > Path(path).stat().st_size:
                raise ValueError('truncated PCM data')
            self.align = align
        except Exception:
            self.f.close()
            raise
    def getnframes(self): return self.size // self.align
    def setpos(self, frame): self.f.seek(self.offset + frame * self.align)
    def readframes(self, count):
        data = self.f.read(count * self.align)
        if len(data) != count * self.align: raise ValueError('truncated PCM read')
        return data
    def __enter__(self): return self
    def __exit__(self, *args): self.f.close()
