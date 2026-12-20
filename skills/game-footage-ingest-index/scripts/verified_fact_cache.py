"""Reuse reviewed source observations, never approvals for a new narration."""
import hashlib,json,math,re
from pathlib import Path

def digest_file(path):
 with Path(path).open('rb') as f:return hashlib.file_digest(f,'sha256').hexdigest()

def observation_key(source_sha256, source_in, source_out, observation_scope, view_config):
 value={'schema':'source_observation_v1','source_sha256':source_sha256,'source_in':source_in,'source_out':source_out,'observation_scope':observation_scope,'view_config':view_config}
 return hashlib.sha256(json.dumps(value,sort_keys=True,separators=(',',':')).encode()).hexdigest()

def validate(row):
 if not re.fullmatch(r"[0-9a-f]{64}",row.get("source_sha256","")):raise ValueError("invalid source SHA256")
 if not all(isinstance(row.get(k),(int,float)) and math.isfinite(row[k]) for k in ["source_in","source_out"]) or not 0<=row["source_in"]<row["source_out"]:raise ValueError("invalid source range")
 if row.get('review_status')!='verified' or row.get('reviewer_kind') not in ['agent_visual_inspection','human']:raise ValueError('unreviewed/model observations are not verified facts')
 if not row.get('facts') or not row.get('reviewer') or not row.get('reviewed_at'):raise ValueError('missing observation/reviewer')
 if row.get('observation_scope') not in ['sampled_frames','dense_temporal_sequence','continuous_clip']:raise ValueError('unknown observation scope')
 if not row.get('evidence'):raise ValueError('no proof')
 for ev in row['evidence']:
  if ev.get('timestamp_basis')!='decoder_pts' or not isinstance(ev.get('decoder_pts'),int):raise ValueError('proof requires actual decoder PTS, not requested seek time')
  t=float(ev['source_seconds'])
  if not math.isfinite(t) or not row['source_in']<=t<row['source_out']:raise ValueError('proof outside source range')
  if digest_file(ev['path'])!=ev['sha256']:raise ValueError('proof changed')

def put(folder,row):
 validate(row);folder=Path(folder);folder.mkdir(parents=True,exist_ok=True)
 key=observation_key(*(row[k] for k in ['source_sha256','source_in','source_out','observation_scope','view_config']))
 path=folder/(key+'.json');payload={**row,'key':key,'approval_for_current_narration':False}
 if path.exists() and json.loads(path.read_text())!=payload:raise ValueError('conflicting observation; retain both via new version/view config')
 path.write_text(json.dumps(payload,ensure_ascii=False,indent=2));return key

def get(folder,source_sha256,source_in,source_out,observation_scope,view_config):
 key=observation_key(source_sha256,source_in,source_out,observation_scope,view_config);path=Path(folder)/(key+'.json')
 if not path.exists():return {'status':'MISS','reason':'no exact source/range/scope/config observation'}
 try:row=json.loads(path.read_text());validate(row)
 except (ValueError,KeyError,OSError):return {'status':'INVALID','reason':'missing/changed proof or invalid review'}
 actual=observation_key(*(row[k] for k in ['source_sha256','source_in','source_out','observation_scope','view_config']))
 if row['key']!=key or actual!=key:return {'status':'INVALID','reason':'cache key mismatch'}
 return {'status':'HIT','observation':row,'current_use_requires_semantic_review':True,'source_bytes_rehashed_this_lookup':False}
