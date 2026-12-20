#!/usr/bin/env python3
"""Summarize actual selected-range reviews. Never infer semantic approval from QA flags."""
import argparse,hashlib,json,math,re
from collections import Counter
from pathlib import Path

def sha(path):
    with Path(path).open('rb') as f:return hashlib.file_digest(f,'sha256').hexdigest()

def binding(row):
    return {k:row.get(k) for k in ['source_sha256','source_in','source_out','start_frame','end_frame','semantic_unit_sha256']}

def audit(selected, receipts, verify_media=False):
    errors=[];counts=Counter();checks=[];seen=set();byid={};hashed={}
    for rec in receipts:
        key=rec.get('segment_id')
        if not key or key in byid:errors.append('missing/duplicate receipt segment_id: '+str(key))
        byid[key]=rec
    for row in selected:
        key=row.get('segment_id');reasons=[]
        try:
            lo=float(row['source_in']);hi=float(row['source_out'])
            if not all(map(math.isfinite,[lo,hi])) or not 0<=lo<hi:reasons.append('invalid source range')
            a=row['start_frame'];b=row['end_frame']
            if type(a) is not int or type(b) is not int or not 0<=a<b:reasons.append('invalid output frame range')
        except (KeyError,ValueError,TypeError):reasons.append('missing/invalid source or output range')
        if not re.fullmatch('[a-f0-9]{64}',str(row.get('source_sha256',''))):reasons.append('invalid source hash')
        if not key or key in seen:reasons.append('missing/duplicate selected segment_id')
        seen.add(key);rec=byid.get(key)
        if row.get('review_status') not in ['pass','approved']:reasons.append('selected range is not reviewed')
        if not rec:reasons.append('no bound semantic receipt')
        else:
            if binding(rec)!=binding(row):reasons.append('selection or narration binding changed')
            if not re.fullmatch('[a-f0-9]{64}',str(row.get('semantic_unit_sha256',''))):reasons.append('missing/invalid semantic unit hash')
            if rec.get('review_status')!='pass':reasons.append('semantic receipt not pass')
            if rec.get('reviewer_kind') not in ['human','agent_visual_inspection']:reasons.append('model proposal is not a reviewed receipt')
            if not rec.get('reviewer') or not rec.get('reviewed_at'):reasons.append('reviewer/time missing')
            if rec.get('relation') not in ['direct','context','symbolic']:reasons.append('match relation not declared')
            if rec.get('claim_type') not in ['concrete_event','visible_state','text_evidence','abstract_context']:reasons.append('claim type not declared')
            if rec.get('observation_scope') not in ['center_frame','sampled_frames','continuous_clip','dense_temporal_sequence']:reasons.append('observation scope not declared')
            if not rec.get('visible_facts') or not rec.get('editorial_reason'):reasons.append('facts/reason missing')
            if rec.get('claim_type')=='concrete_event' and rec.get('relation')=='direct' and rec.get('observation_scope') not in ['continuous_clip','dense_temporal_sequence']:reasons.append('single-frame/three-frame inspection cannot confirm a complete event')
            ev=rec.get('evidence',[])
            if not ev:reasons.append('no evidence')
            for frame in ev:
                if frame.get('timestamp_basis')!='decoder_pts' or not isinstance(frame.get('decoder_pts'),int):reasons.append('proof time lacks actual decoder PTS')
                try:
                    t=float(frame['source_seconds']);lo=float(row['source_in']);hi=float(row['source_out'])
                    if not all(map(math.isfinite,[t,lo,hi])) or not(lo<=t<hi):reasons.append('evidence time outside selected range')
                    p=Path(frame['path'])
                    if not p.is_file() or sha(p)!=frame['sha256']:reasons.append('evidence file missing/changed')
                except (ValueError,TypeError,KeyError,OSError):reasons.append('invalid evidence binding')
        if verify_media:
            try:
                p=row['source_path']
                if p not in hashed:hashed[p]=sha(p)
                if hashed[p]!=row['source_sha256']:reasons.append('source content changed')
            except (KeyError,OSError):reasons.append('source missing')
        status='verified' if not reasons else 'unverified';counts[status]+=1
        checks.append({'segment_id':key,'status':status,'reasons':sorted(set(reasons))})
    extra=set(byid)-seen
    if extra:errors.append('receipts not in current selection: '+','.join(sorted(extra)))
    return {'schema':'semantic_receipt_audit_v1','status':'PASS' if selected and counts['unverified']==0 and not errors else 'INCOMPLETE','selected_count':len(selected),'verified_count':counts['verified'],'unverified_count':counts['unverified'],'errors':errors,'checks':checks,'media_hash_checked':verify_media,'semantic_truth_machine_verified':False,'user_approval_granted':False}

def main():
    p=argparse.ArgumentParser();p.add_argument('--selected',type=Path,required=True);p.add_argument('--receipts',type=Path);p.add_argument('--out',type=Path,required=True);p.add_argument('--verify-media',action='store_true');a=p.parse_args()
    selected=json.loads(a.selected.read_text());receipts=json.loads(a.receipts.read_text()) if a.receipts else []
    result=audit(selected,receipts,a.verify_media);result['selected_file_sha256']=sha(a.selected)
    result['receipts_file_sha256']=sha(a.receipts) if a.receipts else None
    a.out.parent.mkdir(parents=True,exist_ok=True);a.out.write_text(json.dumps(result,ensure_ascii=False,indent=2)+'\n');print(json.dumps({k:v for k,v in result.items() if k!='checks'},ensure_ascii=False));return 0 if result['status']=='PASS' else 1
if __name__=='__main__':raise SystemExit(main())
