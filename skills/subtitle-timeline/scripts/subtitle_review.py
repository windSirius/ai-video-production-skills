#!/usr/bin/env python3
"""Build a local read-only SRT review page. No server, model or network needed."""
from __future__ import annotations

import argparse
import base64
from html import escape
import os
from pathlib import Path
from urllib.parse import quote

from srt_utils import from_ms, parse_srt, sha256
from user_timing_lock import bound_check, timing_rows


AUDIO = {".mp3": "audio/mpeg", ".wav": "audio/wav", ".m4a": "audio/mp4",
         ".ogg": "audio/ogg", ".flac": "audio/flac", ".webm": "audio/webm"}
HEAD = """<!doctype html>
<html lang="zh-Hans">
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'; script-src 'unsafe-inline'; media-src 'self' file: data:; base-uri 'none'; form-action 'none'">
<title>字幕复核</title>
<style>
*{box-sizing:border-box}
body{margin:0;color:#17334b;background:#f5f9fc;font:16px/1.55 system-ui,sans-serif}
header{background:linear-gradient(115deg,#112c46,#375777);color:white}
section,main{max-width:1024px;margin:auto;padding:16px 24px}
h1{font-size:24px;margin:0;overflow-wrap:anywhere}
small{color:#c7deea}
body{height:100vh;height:100dvh;display:grid;grid-template-rows:auto auto 1fr}
nav{background:white;border-bottom:1px solid #cfdee5}
nav section{display:flex;align-items:center;flex-wrap:wrap;gap:9px;padding-block:12px}
button,input{color:inherit;font:inherit;background:white;border:1px solid #bfced9;border-radius:7px;padding:6px 11px}
button{cursor:pointer}
button:hover{background:#e3f0fa}
button:disabled{opacity:.45;cursor:default}
button:focus-visible,input:focus-visible{outline:3px solid #cd901e;outline-offset:1px}
#search{flex:1;min-width:120px}
#num{width:90px}
#replay{background:#156963;color:white}
#notice{color:#95440e}
#notice:empty{display:none}
audio{width:100%;height:40px}
main{width:100%;overflow-y:auto;min-height:0}
.cue{display:grid;grid-template-columns:80px 1fr;align-items:center;gap:16px;
width:100%;text-align:left;border:0;border-bottom:1px solid #d3e1eb;padding:14px;background:transparent}
.cue b{font:600 15px/1.55 monospace;text-align:center;color:#456781}
.cue time{display:block;font-size:12px;font-weight:400}
.cue span{white-space:pre-wrap;overflow-wrap:anywhere;font-size:18px}
.cue[aria-current]{background:#d9efe9;box-shadow:inset 4px 0 #156963}
.cue[hidden]{display:none}
#count{font-size:14px;color:#486781}
@media(max-width:620px){section,main{padding:8px 12px}h1{font-size:19px}
nav section{gap:6px}button,input{font-size:14px;padding:6px}#count{width:100%}
.cue{grid-template-columns:70px 1fr;gap:8px;padding:10px 3px}.cue span{font-size:16px}}
</style>
"""
TAIL = r"""
</main>
<script>
"use strict";
const byId = id => document.getElementById(id);
const player = byId('audio'), list = [...document.querySelectorAll('.cue')];
const start = i => Number(list[i].dataset.start);
const end = i => Number(list[i].dataset.end);
const search = byId('search'), num = byId('num'), notice = byId('notice');
let current = -1, selected = 0, stop = null, held = false, frame;
function show(i, scroll) {
  if (i !== current) {
    if (current >= 0) list[current].removeAttribute('aria-current');
    current = i;
    if (i >= 0) list[i].setAttribute('aria-current', 'true');
  }
  if (i < 0) return;
  selected = i;
  if (document.activeElement !== num) num.value = i+1;
  byId('prev').disabled = i === 0;
  byId('next').disabled = i === list.length - 1;
  byId('replay').textContent = '复听 ' + String(i+1).padStart(3,'0');
  if (scroll && !list[i].hidden) list[i].scrollIntoView({block:'center'});
}
function filter() {
  const q = search.value.trim().toLowerCase();
  let count = 0;
  list.forEach((row,i) => {
    row.hidden = !!q && !row.querySelector('span').textContent.toLowerCase().includes(q)
      && !(Number(q) === i+1);
    if (!row.hidden) count++;
  });
  byId('count').textContent = q ? '找到 ' + count + ' 条' : '共 ' + list.length + ' 条';
}
function jump(i, once) {
  if (!Number.isInteger(i) || i < 0 || i >= list.length) {
    notice.textContent = '请填写有效的字幕编号';
    return;
  }
  if (player.error) return fail();
  if (list[i].hidden) { search.value = ''; filter(); }
  held = false;
  stop = once ? i : null;
  num.value = i+1;
  show(i, true);
  player.currentTime = start(i)/1000;
  if (once) player.play().catch(e => {
    if (e.name !== 'AbortError') notice.textContent = '请检查音频格式或点击播放器开始播放';
  });
}
function sync() {
  if (held) return;
  const t = player.currentTime * 1000;
  if (stop !== null && t >= end(stop)) {
    const last = stop;
    stop = null;
    held = true;
    player.pause();
    show(last, false);
    return;
  }
  let a = 0, b = list.length;
  while (a < b) {
    const mid = Math.floor((a+b)/2);
    if (start(mid) <= t) a = mid+1;
    else b = mid;
  }
  const i = a > 0 && t < end(a-1) ? a-1 : -1;
  if (i !== current) show(i, byId('follow').checked);
}
function tick() {
  sync();
  if (!player.paused) frame = requestAnimationFrame(tick);
}
function fail() { notice.textContent = '音频无法加载，请检查相对路径和浏览器格式支持'; }
function ready() {
  if (player.duration * 1000 + 50 < end(list.length-1)) {
    notice.textContent = '音频短于最后一条字幕，请检查版本';
  }
  const cue = new URLSearchParams(location.search).get('cue');
  if (cue !== null) jump(Number(cue)-1, false);
  else sync();
}
list.forEach((row,i) => row.onclick = () => jump(i, true));
byId('prev').onclick = () => jump(selected-1, true);
byId('next').onclick = () => jump(selected+1, true);
byId('replay').onclick = () => jump(selected, true);
byId('go').onclick = () => jump(Number(num.value)-1, true);
byId('continuous').onclick = () => { jump(selected, false); player.play().catch(fail); };
num.onkeydown = e => { if (e.key === 'Enter') byId('go').click(); };
search.oninput = filter;
search.onkeydown = e => {
  if (e.key === 'Enter' && !e.isComposing) {
    const i = list.findIndex(row => !row.hidden);
    if (i >= 0) jump(i, true);
  }
};
player.addEventListener('play', () => {held = false; cancelAnimationFrame(frame); tick();});
player.addEventListener('pause', () => {cancelAnimationFrame(frame); stop = null;});
player.addEventListener('timeupdate', sync);
player.addEventListener('seeking', () => {
  held = false;
  if (stop !== null && Math.abs(player.currentTime*1000-start(stop)) > 20) stop = null;
  sync();
});
player.addEventListener('error', fail);
filter();
show(0,false);
if (player.error) fail();
else if (player.readyState >= 1) ready();
else player.addEventListener('loadedmetadata', ready, {once:true});
</script>
</html>
"""


def build(srt: Path, audio: Path, output: Path, *, title="字幕复核", embed=False,
          timing_lock: Path | None = None) -> None:
    if output.suffix.lower() != ".html":
        raise ValueError("output must be a new .html file")
    mime = AUDIO.get(audio.suffix.lower())
    if not mime or not audio.is_file() or not audio.stat().st_size:
        raise ValueError("expected nonempty WAV, MP3, M4A, OGG, FLAC or WebM audio")
    if output.exists() or output.is_symlink():
        raise FileExistsError("review already exists, choose a new output path")
    lock = bound_check(srt, timing_lock)
    if lock and lock['status'] != 'pass':
        raise ValueError("SRT differs from the user timing lock")
    cues = parse_srt(srt)
    rows = timing_rows(srt)
    body = []
    for i, cue in enumerate(cues):
        if (rows[i]['index'] != i + 1 or not cue.text or cue.start_ms >= cue.end_ms
                or (i and cue.start_ms < cues[i-1].end_ms)):
            raise ValueError(f"invalid index, text or timing at cue {i+1}")
        stamp = from_ms(cue.start_ms).replace(',', '.')
        if stamp.startswith('00:'):
            stamp = stamp[3:]
        body.append(f'<button class="cue" data-start="{cue.start_ms}" data-end="{cue.end_ms}">'
                    f'<b>{i+1:03d}<time>{stamp}</time></b><span>{escape(cue.text)}</span></button>')
    relative = quote(os.path.relpath(audio.absolute(), output.parent.absolute()).replace(os.sep, '/'), safe='/') if not embed else ''
    head = HEAD + f"""<body>
<header><section><h1>{escape(title)}</h1><small>点击字幕只听这一条，连播可听上下文</small></section></header>
<nav><section>
<input id="search" type="search" placeholder="搜索字幕或编号" aria-label="搜索字幕或编号">
<span id="count" aria-live="polite"></span>
<input id="num" type="number" min="1" max="{len(cues)}" value="1" aria-label="字幕编号">
<button id="go">跳转</button>
<button id="prev">上一条</button><button id="replay">复听</button><button id="next">下一条</button>
<button id="continuous">从此连播</button><label><input id="follow" type="checkbox" checked>跟随</label>
<div id="notice" role="alert"></div>
<audio controls preload="metadata" id="audio" src=\""""
    output.parent.mkdir(parents=True, exist_ok=True)
    with output.open("x", encoding="utf-8") as page:
        page.write(head)
        if embed:
            page.write(f"data:{mime};base64,")
            with audio.open("rb") as f:
                for chunk in iter(lambda: f.read(3 * 65536), b''):
                    page.write(base64.b64encode(chunk).decode('ascii'))
        else:
            page.write(escape(relative))
        page.write('"></audio></section></nav><main>')
        page.write('\n'.join(body))
        page.write(TAIL)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--audio', required=True, type=Path)
    parser.add_argument('--srt', required=True, type=Path)
    parser.add_argument('--output', required=True, type=Path)
    parser.add_argument('--title', default='字幕复核')
    parser.add_argument('--timing-lock', type=Path)
    parser.add_argument('--embed-audio', action='store_true', help='Embed audio for a single offline HTML; increases size')
    args = parser.parse_args()
    try:
        build(args.srt, args.audio, args.output, title=args.title,
              embed=args.embed_audio, timing_lock=args.timing_lock)
    except (OSError, ValueError, KeyError, TypeError) as exc:
        parser.error(str(exc))
    print(f"Created {args.output} SHA-256 {sha256(args.output)}")


if __name__ == '__main__':
    main()
