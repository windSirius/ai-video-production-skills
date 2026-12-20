"""Batch macOS proof extraction. Unknown codecs, wrong PTS or decode errors fall back.
No source deletion or implicit download. SHA checks are scoped to one run, not permanent mtime trust.
"""
import argparse,bisect,hashlib,json,subprocess,time,re,os
from pathlib import Path
VERSION='native-hybrid-v2'
def sha(p):
 with Path(p).open('rb') as f:return hashlib.file_digest(f,'sha256').hexdigest()
def state(p):
 s=Path(p).stat();return [s.st_dev,s.st_ino,s.st_size,s.st_mtime_ns,s.st_ctime_ns]
def run(jobs,native,out,cache):
 if not jobs or len({j['id'] for j in jobs})!=len(jobs):raise ValueError('empty jobs or duplicate IDs')
 for j in jobs:
  if not (0<=j['safe_in_s']<=j['time']<j['safe_out_s']) or j['width']<=0:raise ValueError('invalid frame request bounds')
 out=Path(out);out.mkdir(parents=True,exist_ok=False);cache=Path(cache);cache.mkdir(parents=True,exist_ok=True);start=time.perf_counter();snap={j['source']:state(j['source']) for j in jobs}
 source_hash={s:sha(s) for s in snap};hashseconds=time.perf_counter()-start
 if not all(source_hash[j['source']]==j['source_sha256'] for j in jobs):raise ValueError('source hash mismatch')
 pending=[];result=[];probe_seconds=0.;timelines={};nativejobs=[]
 for s,h in source_hash.items():
  f=cache/(h+'_packets_v1.json');t=time.perf_counter()
  if f.exists():p=json.loads(f.read_text())
  else:
   cmd=['ffprobe','-v','error','-select_streams','v:0','-show_packets','-show_entries','packet=pts_time:stream=codec_name,time_base','-of','json',s]
   p=json.loads(subprocess.run(cmd,capture_output=True,text=True,check=True,timeout=120).stdout);f.write_text(json.dumps(p))
  timelines[s]=(sorted({float(x['pts_time']) for x in p['packets'] if 'pts_time' in x}),p['streams'][0]['codec_name']);probe_seconds+=time.perf_counter()-t
 for j in jobs:
  pts,codec=timelines[j['source']];idx=bisect.bisect_left(pts,j['time']-1e-6)
  if idx==len(pts):raise ValueError('no packet at/after target')
  target=pts[idx];key=hashlib.sha256(json.dumps([VERSION,j['source_sha256'],target,j['width'],sha(native)],sort_keys=True).encode()).hexdigest();cf=cache/(key+'.json')
  if cf.exists():
   r=json.loads(cf.read_text())
   if r.get('source_sha256')==j['source_sha256'] and r.get('extractor_version')==VERSION and Path(r['path']).exists() and sha(r['path'])==r['sha256'] and abs(r['source_seconds']-target)<2e-6:
    if not j['safe_in_s']<=r['source_seconds']<j['safe_out_s']:raise ValueError('cached frame outside selected shot')
    result.append(dict(r,id=j['id'],requested_seconds=j['time'],cache_hit=True));continue
  p=dict(j,target=target,cache_record=str(cf),codec=codec);pending.append(p)
  if codec in ('h264','hevc','av1'):nativejobs.append(dict(j,time=target+0.000005))
 # Conservative codec allowlist based on this local trial; not all Apple hardware capabilities.
 native_map={}
 if nativejobs:
  infile=out/'native_jobs.json';infile.write_text(json.dumps(nativejobs));nr=out/'native.json'
  proc=subprocess.run(['/usr/bin/time','-l',str(native),str(infile),str(out/'native'),str(nr)],capture_output=True,text=True,timeout=180)
  (out/'native_metrics.txt').write_text(proc.stderr)
  if proc.returncode==0 and nr.exists():native_map={r['id']:r for r in json.loads(nr.read_text())['frames']}
 for j in pending:
  row=native_map.get(j['id']);reason=None
  if not row or 'error' in row:reason='unsupported_codec_or_native_decode_failure'
  elif abs(row['source_seconds']-j['target'])>=2e-6:reason='native_PTS_mismatch'
  if reason:
   dest=out/(j['id']+'.jpg');args=['ffmpeg','-nostdin','-v','info','-copyts','-ss',str(j['time']),'-i',j['source'],'-an','-frames:v','1','-vf',f"scale={j['width']}:-2,showinfo",'-fps_mode','passthrough','-q:v','2',str(dest)]
   p=subprocess.run(args,capture_output=True,text=True,check=True,timeout=120);(out/(j['id']+'.log')).write_text(p.stderr);pts,actual=re.findall(r'\bn:\s*\d+\s+pts:\s*(-?\d+)\s+pts_time:([\d.eE+-]+)',p.stderr)[0]
   row={'id':j['id'],'path':str(dest),'source_seconds':float(actual),'decoder_pts':int(pts),'backend':'ffmpeg','fallback_reason':reason}
  else:row=dict(row,backend='AVFoundation')
  if not j['safe_in_s']<=row['source_seconds']<j['safe_out_s']:raise ValueError('frame outside selected shot')
  row.update(source=j['source'],source_sha256=j['source_sha256'],requested_seconds=j['time'],expected_packet_seconds=j['target'],sha256=sha(row['path']),cache_hit=False,extractor_version=VERSION)
  # A fallback's actual decoder PTS remains authoritative even if packet/frame mapping differs.
  if abs(row['source_seconds']-j['target'])>=2e-6:row['packet_prediction_mismatch']=True
  Path(j['cache_record']).write_text(json.dumps(row));result.append(row)
 if not all(state(s)==v for s,v in snap.items()):raise ValueError('source changed during run')
 payload={'frames':result,'seconds':time.perf_counter()-start,'source_hash_seconds':hashseconds,'packet_index_seconds':probe_seconds,'source_states':snap,'hardware_decode_verified':False,'semantic_approval':False}
 (out/'receipt.json').write_text(json.dumps(payload,ensure_ascii=False,indent=2));return payload
if __name__=='__main__':
 p=argparse.ArgumentParser();p.add_argument('--jobs',required=True);p.add_argument('--native',required=True);p.add_argument('--out',required=True);p.add_argument('--cache',required=True);a=p.parse_args();r=run(json.loads(Path(a.jobs).read_text()),a.native,a.out,a.cache);print(json.dumps({k:v for k,v in r.items() if k!='frames'},indent=2))
