#!/usr/bin/env python3
"""Extract proof frames with decoder PTS, not requested/fps-filter timestamps."""
import argparse,hashlib,json,re,subprocess
from pathlib import Path

def extract(source,times,out,width=640):
 source=Path(source).resolve();out=Path(out);out.mkdir(parents=True,exist_ok=True)
 with source.open('rb') as f:sha=hashlib.file_digest(f,'sha256').hexdigest()
 rows=[]
 for i,t in enumerate(times):
  dest=out/f'{i:03d}.jpg'
  if dest.exists():raise ValueError('Use a fresh output directory; never silently reuse proof frames')
  args=['ffmpeg','-nostdin','-v','info','-copyts','-ss',str(t),'-i',str(source),'-an','-frames:v','1','-vf',f'scale={width}:-2,showinfo','-fps_mode','passthrough','-q:v','2',str(dest)]
  proc=subprocess.run(args,capture_output=True,text=True,check=True,timeout=120)
  (out/f'{i:03d}_decoder.log').write_text(proc.stderr)
  entries=re.findall(r'\bn:\s*\d+\s+pts:\s*(-?\d+)\s+pts_time:([\d.eE+-]+)',proc.stderr)
  if not entries or not dest.is_file():raise ValueError('No decoder timestamp or image')
  pts,actual=entries[0];actual=float(actual)
  rows.append({'path':str(dest.resolve()),'sha256':hashlib.sha256(dest.read_bytes()).hexdigest(),'source_seconds':actual,'decoder_pts':int(pts),'requested_seconds':t,'requested_time_is_not_proof_time':True})
 payload={'source':str(source),'source_sha256':sha,'timestamp_basis':'ffmpeg -copyts showinfo of the first emitted frame; PTS time is source clock','frames':rows}
 (out/'receipt.json').write_text(json.dumps(payload,ensure_ascii=False,indent=2));return payload
if __name__=='__main__':
 p=argparse.ArgumentParser();p.add_argument('--source',required=True);p.add_argument('--time',type=float,action='append',required=True);p.add_argument('--out',required=True);a=p.parse_args();print(json.dumps(extract(a.source,a.time,a.out),ensure_ascii=False,indent=2))
