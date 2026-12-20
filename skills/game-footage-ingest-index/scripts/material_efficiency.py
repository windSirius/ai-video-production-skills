#!/usr/bin/env python3
"""Small work queue and measured timings; never grants media or semantic clearance."""
import argparse
import collections
import csv
import datetime as dt
import fcntl
import hashlib
import json
import math
from pathlib import Path
import subprocess
import sys
import time
import uuid

CATEGORIES = {'retrieval', 'download', 'decode', 'index', 'visual_review', 'repair', 'packaging', 'waiting'}
LANES = {'native_evidence', 'direct_shot', 'context_shot'}
PRIORITIES = {'opening': 0, 'key': 1, 'normal': 2}
STATUSES = {'search', 'review', 'resolved', 'blocked'}


def now():
    return dt.datetime.now(dt.timezone.utc).isoformat()


def write_json(path, data):
    path = Path(path)
    if not path.parent.is_dir():
        raise ValueError('Allocate the output directory with the workspace resolver first')
    tmp = path.with_name(path.name + '.' + uuid.uuid4().hex + '.tmp')
    try:
        tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2) + '\n')
        tmp.replace(path)
    finally:
        tmp.unlink(missing_ok=True)


def append_event(path, event):
    path = Path(path)
    if not path.parent.is_dir():
        raise ValueError('Timing directory does not exist; allocate it first')
    with path.open('a') as f:
        fcntl.flock(f, fcntl.LOCK_EX)
        f.write(json.dumps(event, ensure_ascii=False) + '\n')
        f.flush()


def read_events(path):
    return [json.loads(line) for line in Path(path).read_text().splitlines() if line.strip()]


def check_ref(ref):
    # Only small proofs/manifests belong here, not full iCloud originals.
    if not isinstance(ref, dict) or not ref.get('path') or not ref.get('sha256'):
        return 'missing reference path/hash'
    p = Path(ref['path'])
    if not p.is_absolute():
        return 'reference path must be absolute'
    try:
        # A File Provider hydration can replace inode/metadata while returning the
        # correct bytes. Retry once from a fresh stat, still requiring a stable read
        # and the originally expected digest. Never bless a changed-content hash.
        for attempt in range(2):
            before = p.stat()
            if before.st_size > 32 * 1024 * 1024:
                return 'reference exceeds 32 MiB; use a small proof/receipt, verify media separately'
            digest = hashlib.sha256(p.read_bytes()).hexdigest()
            after = p.stat()
            if (before.st_size, before.st_mtime_ns, before.st_ino) != (after.st_size, after.st_mtime_ns, after.st_ino):
                if attempt == 0:
                    continue
                return 'reference changed during both reads'
            if digest != ref['sha256']:
                return 'reference hash mismatch'
            return None
    except OSError as e:
        return 'unreadable reference: ' + str(e)



def queue(data, rounds=2, seconds=900):
    if rounds < 1 or not math.isfinite(seconds) or seconds <= 0:
        raise ValueError('Reassessment thresholds must be positive')
    result = {'schema': 'material_work_queue_v1', 'production_clearance': False,
              'limits': {'no_gain_rounds': rounds, 'active_search_seconds': seconds},
              'selection_ref': data.get('selection_ref'), 'selection_ref_error': None,
              'queue': [], 'covered': [], 'warnings': []}
    if data.get('selection_ref'):
        result['selection_ref_error'] = check_ref(data['selection_ref'])
    items = data['items']
    if not isinstance(items, list):
        raise ValueError('items must be a list')
    seen = set()
    refs = {}
    def cached_check(ref):
        key = json.dumps(ref, sort_keys=True)
        if key not in refs:
            refs[key] = check_ref(ref)
        return refs[key]
    for task in items:
        ident = task.get('id')
        if not isinstance(ident, str) or not ident or ident in seen:
            raise ValueError('Every task requires a unique nonempty id')
        seen.add(ident)
        if task.get('lane') not in LANES or task.get('priority') not in PRIORITIES or task.get('status') not in STATUSES:
            raise ValueError(ident + ': invalid lane/priority/status')
        cues = task.get('cue_ids')
        if not isinstance(cues, list) or not cues or any(type(c) is not int or c <= 0 for c in cues) or len(cues) != len(set(cues)):
            raise ValueError(ident + ': cue_ids must be unique positive integers')
        if not isinstance(task.get('requirement'), str) or not task['requirement'].strip():
            raise ValueError(ident + ': actual visible requirement is required')
        elapsed = task.get('active_search_seconds', 0)
        no_gain = task.get('search_rounds_without_gain', 0)
        if type(no_gain) is not int or no_gain < 0 or type(elapsed) not in (int, float) or not math.isfinite(elapsed) or elapsed < 0:
            raise ValueError(ident + ': invalid search measurements')
        row = dict(task)
        errors = []
        if row['status'] == 'resolved':
            resolution = row.get('resolution')
            allowed = {'native', 'transcript'} if row['lane'] == 'native_evidence' else {'shot'}
            if resolution not in allowed:
                errors.append('resolution does not satisfy this lane; move evidence responsibility explicitly')
            assets = row.get('asset_refs', [])
            if not assets:
                errors.append('no presentation asset/proof reference')
            for asset in assets:
                e = cached_check(asset)
                if e:
                    errors.append(e)
            if resolution == 'transcript':
                if row.get('text_verified') is not True:
                    errors.append('transcript text is not verified')
                e = cached_check(row.get('fallback_record'))
                if e:
                    errors.append('fallback record: ' + e)
            if not errors:
                row['action'] = 'leave_search_queue; retain final semantic and source checks'
                result['covered'].append(row)
                continue
            row['status'] = 'review'
            row['reference_errors'] = errors
        if row['status'] == 'blocked':
            row['action'] = 'keep_blocked; record actual dependency, do other ready work'
        elif row['status'] == 'review':
            row['action'] = 'review_selected_or_fallback; do not broaden inventory first'
        elif no_gain >= rounds or elapsed >= seconds:
            row['action'] = 'reassess_route; do not auto_close_or_auto_fallback'
        else:
            row['action'] = 'retrieve_for_this_requirement'
        row['retrieval_route'] = 'text_and_source_location' if row['lane'] == 'native_evidence' else 'verified_visual_facts_or_visual_search; text_only_locates_context'
        result['queue'].append(row)
    result['queue'].sort(key=lambda r: (r['status'] == 'blocked', PRIORITIES[r['priority']], r['lane'] == 'context_shot', r['id']))
    result['counts'] = {'total': len(items), 'covered_by_supplied_records': len(result['covered']),
                        'remaining': len(result['queue']), 'blocked': sum(r['status'] == 'blocked' for r in result['queue'])}
    if result['selection_ref_error']:
        result['warnings'].append('Selection lineage invalid; do not resume its decisions until checked')
    return result


def handoff(path):
    path=Path(path).resolve()
    raw=path.read_bytes()
    if path.suffix.lower()=='.tsv':
        rows=list(csv.DictReader(raw.decode('utf-8-sig').splitlines(),delimiter='\t'))
    else:
        data=json.loads(raw)
        rows=data.get('rows') if isinstance(data,dict) else data
    if not isinstance(rows,list) or not rows:
        raise ValueError('Selection must be a nonempty JSON array, {rows:[...]}, or TSV')
    issues=[]
    for i,row in enumerate(rows):
        if not isinstance(row,dict):
            issues.append({'row':i+1,'errors':['selection row must be an object']});continue
        errors=[]
        requirement=row.get('requirement') or row.get('visual_requirement')
        if not isinstance(requirement,str) or not requirement.strip():errors.append('missing actual visible requirement')
        for field in ['source_id','source_sha256','physical_group_id','cue_id']:
            if row.get(field) in (None,''):errors.append('missing '+field)
        try:
            a,b=float(row['source_in']),float(row['source_out'])
            if not math.isfinite(a) or not math.isfinite(b) or a<0 or b<=a:raise ValueError()
        except (ValueError,TypeError,KeyError):errors.append('invalid source interval')
        if errors:issues.append({'row':i+1,'cue_id':row.get('cue_id'),'errors':errors})
    return {'schema':'material_selection_handoff_v1','selection_ref':{'path':str(path),'sha256':hashlib.sha256(raw).hexdigest()},
            'row_count':len(rows),'needs_enrichment':issues,'ready_to_continue_same_draft':not issues,
            'production_clearance':False,'copies_selection':False,
            'limits':['Checks structure and lineage only; does not validate semantic truth, media, timing or approvals.',
                      'Retain parent hash on downstream revision; do not create an independently solved capacity table.']}


def epoch(value):
    t = dt.datetime.fromisoformat(value)
    if t.tzinfo is None:
        raise ValueError('timestamps must include timezone')
    return t.timestamp()


def summarize(events):
    starts, ends, errors = {}, {}, []
    for e in events:
        ident = e['id']
        target = starts if e['event'] == 'begin' else ends if e['event'] == 'end' else None
        if target is None or ident in target:
            errors.append('invalid/duplicate event: ' + ident)
            continue
        target[ident] = e
    sums = collections.defaultdict(float)
    intervals, completed, failed = [], [], []
    for ident, end in ends.items():
        begin = starts.get(ident)
        if begin is None:
            errors.append('end without begin: ' + ident)
            continue
        try:
            a, b = epoch(begin['at']), epoch(end['at'])
            elapsed = end.get('elapsed_seconds', b-a)
            if b < a or not math.isfinite(elapsed) or elapsed < 0 or begin['category'] not in CATEGORIES:
                raise ValueError('invalid interval')
        except (ValueError, TypeError, KeyError):
            errors.append('invalid interval: ' + ident)
            continue
        sums[begin['category']] += elapsed
        intervals.append((a,b))
        completed.append(ident)
        if end.get('exit_code', 0) != 0:
            failed.append(ident)
    merged = []
    for a,b in sorted(intervals):
        if merged and a <= merged[-1][1]:
            merged[-1][1] = max(b, merged[-1][1])
        else:
            merged.append([a,b])
    observed_span = max((b for _,b in intervals), default=0) - min((a for a,_ in intervals), default=0)
    union = sum(b-a for a,b in merged)
    return {'schema':'material_timing_summary_v1', 'completed_sessions':len(completed),
            'category_accumulated_seconds':dict(sums), 'recorded_interval_union_seconds':union,
            'completed_observation_span_seconds':observed_span,
            'unrecorded_gaps_seconds':observed_span-union,
            'open_sessions':[i for i in starts if i not in ends], 'failed_sessions':failed, 'errors':errors,
            'limitations':['Category sums may overlap; do not sum them as total wall time.',
                          'Open sessions and unrecorded gaps are not assumed work or user waiting.',
                          'No speedup or semantic accuracy claim is derived from these timings.']}


def main():
    p = argparse.ArgumentParser(description=__doc__)
    subs = p.add_subparsers(dest='op', required=True)
    q = subs.add_parser('queue');q.add_argument('--input',required=True);q.add_argument('--out',required=True)
    q.add_argument('--no-gain-rounds',type=int,default=2);q.add_argument('--search-seconds',type=float,default=900)
    for op in ['begin','run']:
        s=subs.add_parser(op);s.add_argument('--log',required=True);s.add_argument('--category',choices=sorted(CATEGORIES),required=True);s.add_argument('--label',required=True)
        if op=='run':s.add_argument('command',nargs=argparse.REMAINDER)
    h=subs.add_parser('handoff');h.add_argument('--selection',required=True);h.add_argument('--out',required=True)
    e=subs.add_parser('end');e.add_argument('--log',required=True);e.add_argument('--id',required=True)
    s=subs.add_parser('summary');s.add_argument('--log',required=True);s.add_argument('--out',required=True)
    args=p.parse_args()
    if args.op=='handoff':
        result=handoff(args.selection);write_json(args.out,result);print(json.dumps({'row_count':result['row_count'],'needs_enrichment':len(result['needs_enrichment']),'ready_to_continue_same_draft':result['ready_to_continue_same_draft']}));return 0 if result['ready_to_continue_same_draft'] else 1
    if args.op=='queue':
        result=queue(json.loads(Path(args.input).read_text()),args.no_gain_rounds,args.search_seconds);write_json(args.out,result);print(json.dumps(result['counts']));return 0
    if args.op=='summary':
        result=summarize(read_events(args.log));write_json(args.out,result);print(json.dumps(result));return 1 if result['errors'] else 0
    if args.op=='end':
        events=read_events(args.log)
        begins=[e for e in events if e.get('id')==args.id and e.get('event')=='begin']
        if len(begins)!=1 or any(e.get('id')==args.id and e.get('event')=='end' for e in events):
            raise ValueError('id missing, duplicated or already closed')
        append_event(args.log,{'event':'end','id':args.id,'at':now(),'exit_code':0});print(args.id);return 0
    command = args.command if args.op=='run' else []
    if command[:1]==['--']:command=command[1:]
    if args.op=='run' and not command:raise ValueError('run requires a command after --')
    ident=uuid.uuid4().hex
    append_event(args.log,{'event':'begin','id':ident,'at':now(),'category':args.category,'label':args.label})
    if args.op=='begin':print(ident);return 0
    start=time.monotonic();code=1
    try:
        code=subprocess.run(command,check=False).returncode
    except KeyboardInterrupt:
        code=130
    except OSError as ex:
        print(str(ex),file=sys.stderr);code=127
    finally:
        append_event(args.log,{'event':'end','id':ident,'at':now(),'elapsed_seconds':time.monotonic()-start,'exit_code':code})
    return code if code>=0 else 128-code

if __name__=='__main__':
    try:
        sys.exit(main())
    except (ValueError, KeyError, OSError, json.JSONDecodeError) as ex:
        print('ERROR: '+str(ex),file=sys.stderr);sys.exit(2)
