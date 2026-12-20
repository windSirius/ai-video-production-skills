#!/usr/bin/env python3
"""Constraint-first A-track shortlist planner. Proposals only; never production approval.
Inputs are explicit reviewed observations, not model scores or OCR-as-identity.
Uses integer output frames; source times are seconds. Never edits a source/SRT.
"""
import argparse, hashlib, json, math, time
from pathlib import Path

SCHEMA='a_sequence_request_v1'

def digest(obj):
    return hashlib.sha256(json.dumps(obj,sort_keys=True,ensure_ascii=False,separators=(',',':')).encode()).hexdigest()

def finite(x):
    return isinstance(x,(int,float)) and not isinstance(x,bool) and math.isfinite(x)

def validate(req):
    if req.get('schema')!=SCHEMA: raise ValueError('unsupported schema')
    fps=req.get('fps')
    if not isinstance(fps,int) or isinstance(fps,bool) or fps<=0:raise ValueError('fps must be positive integer')
    for key, default in [('candidate_budget',3),('beam_width',128)]:
        value=req.get(key,default)
        if not isinstance(value,int) or isinstance(value,bool) or value<1:raise ValueError('invalid '+key)
    units=req.get('units',[]); shots=req.get('shots',{})
    if not units:raise ValueError('empty units')
    ids=set(); last=-1
    for u in units:
        if u['id'] in ids:raise ValueError('duplicate unit')
        ids.add(u['id'])
        a,b=u['start_frame'],u['end_frame']
        if not all(isinstance(x,int) and not isinstance(x,bool) for x in [a,b]) or a<0 or b<=a or a<last:raise ValueError('invalid/overlapping output frames')
        last=b
        if not u.get('requirements'):raise ValueError('explicit visual requirements required')
        if any(not q.get('tag') for q in u['requirements']):raise ValueError('empty visual requirement')
        cs=u['candidate_ids']
        if not cs or len(cs)!=len(set(cs)) or len(cs)>req.get('candidate_budget',3):raise ValueError('candidate budget/duplicates')
        for c in cs:
            if c not in shots:raise ValueError('missing candidate')
        anchor=u.get('anchor')
        if anchor and (not finite(anchor.get('offset_seconds')) or not 0<=anchor['offset_seconds']<=(b-a)/fps or not finite(anchor.get('tolerance_seconds',0)) or anchor.get('tolerance_seconds',0)<0):raise ValueError('invalid output anchor')
    for sid,s in shots.items():
        a,b=s['safe_in'],s['safe_out']
        if not finite(a) or not finite(b) or a<0 or b<=a:raise ValueError('invalid source range')
        if not s.get('source_sha256') or not s.get('physical_family'):raise ValueError('missing identity')
        for fact in s.get('facts',[]):
            fa,fb=fact['visible_in'],fact['visible_out']
            if not finite(fa) or not finite(fb) or fa<a or fb>b or fb<fa:raise ValueError('fact outside source range')

def eligible(u,s,fps,check_files=False):
    """Returns a feasible source start interval and typed reasons, no auto-retime."""
    why=[]; duration=(u['end_frame']-u['start_frame'])/fps
    rate=u.get('playback_rate',1.0)
    if not finite(rate) or rate<=0:return None,['invalid_rate']
    if rate!=1 and not u.get('retime_authorization'):why.append('retime_not_authorized')
    if rate!=1 and u.get('literal_clock',False):why.append('literal_clock_must_not_retime')
    need=duration*rate; lo=s['safe_in']; hi=s['safe_out']-need
    if hi<lo-1e-8:why.append('insufficient_duration')
    if s.get('source_status')!='verified':why.append('source_unverified')
    if s.get('rights')!='cleared':why.append('rights_unresolved')
    if not s.get('boundary_reviewed',False):why.append('physical_boundary_unverified')
    if s.get('watermark_status')!='reviewed_clear':why.append('watermark_unresolved')
    if u.get('claim_kind')=='hypothesis' and u.get('relation')=='direct':why.append('hypothesis_cannot_claim_direct_event')
    facts=s.get('facts',[])
    known={f['tag']:f for f in facts if f.get('status')=='verified' and f.get('basis')=='visual_inspection'}
    for tag in u.get('forbidden_tags',[]):
        if tag in known and known[tag].get('present',True):why.append('forbidden:'+tag)
    for requirement in u.get('requirements',[]):
        tag=requirement['tag']; fact=known.get(tag)
        if not fact:why.append('unverified_requirement:'+tag);continue
        if not fact.get('present',True):why.append('absent_requirement:'+tag);continue
        mode=requirement.get('coverage','throughout')
        if mode=='throughout':
            lo=max(lo,fact['visible_in']);hi=min(hi,fact['visible_out']-need)
        elif mode=='anchor':
            anchor=u.get('anchor')
            if not anchor:why.append('missing_anchor');continue
            # Strictly require the event at the anchor, optionally within tolerance.
            off=anchor['offset_seconds']*rate; tol=anchor.get('tolerance_seconds',0)*rate
            lo=max(lo,fact['visible_in']-off-tol);hi=min(hi,fact['visible_out']-off+tol)
        elif mode=='event_complete':
            lo=max(lo,fact['visible_out']-need);hi=min(hi,fact['visible_in'])
            if fact.get('observation_scope') not in ['continuous_clip','dense_temporal_sequence']:why.append('insufficient_motion_proof:'+tag)
        else:why.append('unsupported_coverage:'+mode)
    if hi<lo-1e-8 and 'insufficient_duration' not in why:why.append('no_feasible_anchor_or_visibility_window')
    if not why:
        if check_files:
            for ev in s.get('evidence',[]):
                p=Path(ev['path'])
                if not p.is_file() or hashlib.sha256(p.read_bytes()).hexdigest()!=ev['sha256']:why.append('evidence_changed');break
            if not s.get('evidence'):why.append('missing_evidence')
    if why:return None,sorted(set(why))
    start=max(s['safe_in'],lo)
    return {'source_in':round(start,9),'source_out':round(start+need,9),'playback_rate':rate,'duration_frames':u['end_frame']-u['start_frame'],'feasible_start':[lo,hi]},[]

def transition_ok(prev,u,s,choice,req):
    """Enforce reuse by physical family OR overlapping same-source interval."""
    callback=False
    for i,item in enumerate(prev):
        if item['candidate_id'] is None:continue
        old=req['shots'][item['candidate_id']]; oldunit=req['units'][i]
        same_source=old['source_sha256']==s['source_sha256']
        overlap=same_source and max(item['source_in'],choice['source_in'])<min(item['source_out'],choice['source_out'])-1e-7
        family=(old['physical_family']==s['physical_family'])
        if not (overlap or family):continue
        continuation=(i==len(prev)-1 and same_source and oldunit['end_frame']==u['start_frame'] and abs(item['source_out']-choice['source_in'])<1e-6 and u.get('continuity_authorization'))
        if continuation:continue
        auth=u.get('callback_authorization')
        if not auth:return False,'reuse_without_authorization',0
        callback=True
    # Same-event chronological ordering is explicit, not imposed on flashbacks.
    if prev and prev[-1]['candidate_id']:
        old=req['shots'][prev[-1]['candidate_id']]
        if u.get('chronology')=='forward' and old.get('event_id') and old.get('event_id')==s.get('event_id') and old['source_sha256']==s['source_sha256'] and choice['source_in']<prev[-1]['source_in']-1e-7:
            return False,'event_order_reversed',0
    return True,None,int(callback)

def plan(req,method='joint',verify_evidence=False):
    t=time.perf_counter();validate(req); options={};rejections={};proof_cache={};proof_checks=0
    for u in req['units']:
        options[u['id']]=[];rejections[u['id']]={}
        for rank,sid in enumerate(u['candidate_ids']):
            window,reasons=eligible(u,req['shots'][sid],req['fps'],False)
            if window and verify_evidence:
                # Verify once per source window in this invocation, after cheap feasibility.
                if sid not in proof_cache:
                    _,proof_cache[sid]=eligible(u,req['shots'][sid],req['fps'],True)
                    proof_checks+=len(req['shots'][sid].get('evidence',[]))
                reasons=proof_cache[sid]
                if reasons:window=None
            if reasons:rejections[u['id']][sid]=reasons
            else:options[u['id']].append({'candidate_id':sid,'rank':rank,**window})
    if method=='local':
        path=[({'unit_id':u['id'],**options[u['id']][0]} if options[u['id']] else {'unit_id':u['id'],'candidate_id':None}) for u in req['units']]
        pruned=False
    else:
        states=[([],0,0,0)];pruned=False
        for u in req['units']:
            new=[]
            for path,resolved,callbacks,cost in states:
                for base in options[u['id']]:
                    c=dict(base)
                    # A continuous same-source action may need a later feasible in-point.
                    if path and path[-1]['candidate_id'] and u.get('continuity_authorization'):
                        previous=path[-1]; old=req['shots'][previous['candidate_id']]; current=req['shots'][c['candidate_id']]
                        wanted=previous['source_out']; lo,hi=c['feasible_start']
                        if old['source_sha256']==current['source_sha256'] and lo-1e-7<=wanted<=hi+1e-7:
                            span=c['source_out']-c['source_in'];c['source_in']=wanted;c['source_out']=wanted+span
                    ok,reason,cb=transition_ok(path,u,req['shots'][c['candidate_id']],c,req)
                    if not ok:continue
                    if callbacks+cb>req.get('max_callbacks',0):continue
                    new.append((path+[{'unit_id':u['id'],**c}],resolved+1,callbacks+cb,cost+c['rank']))
                new.append((path+[{'unit_id':u['id'],'candidate_id':None}],resolved,callbacks,cost))
            new.sort(key=lambda x:(-x[1],x[2],x[3],str(x[0])))
            width=req.get('beam_width',128)
            if len(new)>width:pruned=True
            states=new[:width]
        path=states[0][0]
    violations=[];callbacks=0
    for i,item in enumerate(path):
        if not item['candidate_id']:continue
        ok,reason,cb=transition_ok(path[:i],req['units'][i],req['shots'][item['candidate_id']],item,req); callbacks+=cb
        if not ok:violations.append({'unit_id':item['unit_id'],'reason':reason})
    if callbacks>req.get('max_callbacks',0):violations.append({'reason':'callback_budget_exceeded'})
    queue={}
    hard_prefixes=('insufficient_duration','no_feasible_anchor','forbidden:','absent_requirement:','retime_not_authorized','literal_clock','hypothesis_cannot','invalid_rate')
    for u in req['units']:
        for sid,reasons in rejections[u['id']].items():
            if any(r.startswith(hard_prefixes) for r in reasons):continue
            q=queue.setdefault(sid,{'candidate_id':sid,'unit_ids':[],'reasons':set(),'priority':len(options[u['id']])})
            q['unit_ids'].append(u['id']);q['reasons'].update(reasons);q['priority']=min(q['priority'],len(options[u['id']]))
    queue=sorted([{**q,'reasons':sorted(q['reasons'])} for q in queue.values()],key=lambda q:(q['priority'],-len(q['unit_ids']),q['candidate_id']))
    return {'review_queue':queue,'evidence_files_hashed':proof_checks,'schema':'a_sequence_proposal_v1','request_sha256':digest(req),'method':method,'selection':path,'rejections':rejections,'resolved_units':sum(x['candidate_id'] is not None for x in path),'unresolved_units':[x['unit_id'] for x in path if x['candidate_id'] is None],'sequence_violations':violations,'search_pruned':pruned,'global_optimum_claimed':False,'planning_seconds':time.perf_counter()-t,'status':'awaiting_visual_sequence_review','production_approval':False,'user_approval':False}

if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('request',type=Path);p.add_argument('--out',type=Path,required=True);p.add_argument('--method',choices=['local','joint'],default='joint');p.add_argument('--verify-evidence',action='store_true');a=p.parse_args()
    request=json.loads(a.request.read_text());result=plan(request,a.method,a.verify_evidence)
    a.out.parent.mkdir(parents=True,exist_ok=True);a.out.write_text(json.dumps(result,ensure_ascii=False,indent=2)+'\n');print(json.dumps({k:v for k,v in result.items() if k not in ['selection','rejections']},ensure_ascii=False))
