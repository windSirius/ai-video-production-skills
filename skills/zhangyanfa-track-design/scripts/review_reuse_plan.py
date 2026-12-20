"""Plan incremental semantic review; never grant production or user approval."""
from __future__ import annotations
import argparse
from collections import Counter
import hashlib
import importlib.util
import json
import math
from pathlib import Path
import re

SCOPES = {'sampled_frames': 1, 'dense_temporal_sequence': 2, 'continuous_clip': 3}
BINDING_FIELDS = {'project_id', 'text', 'cue_ids', 'start_frame', 'end_frame', 'relation',
                  'claim_type', 'requirements', 'context_before', 'context_after', 'treatment', 'checks'}
SOURCE_FIELDS = ('source_sha256', 'source_in', 'source_out', 'view_config')
SHA = re.compile(r'[0-9a-f]{64}')


def digest(value):
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True,
                                    separators=(',', ':'), allow_nan=False).encode()).hexdigest()


def file_sha(path):
    with Path(path).open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def validator():
    # Installed skills and repository packages have the same sibling layout.
    path = Path(__file__).resolve().parents[2] / 'game-footage-ingest-index/scripts/verified_fact_cache.py'
    spec = importlib.util.spec_from_file_location('_review_fact_validator', path)
    if not spec or not spec.loader:
        raise ValueError('source fact validator unavailable')
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def validate_request(row):
    required = {'request_id', 'fact_path', 'fact_sha256', 'correction_revision',
                'required_scope', 'binding', *SOURCE_FIELDS}
    if required - row.keys():
        raise ValueError('missing request fields: ' + ','.join(sorted(required - row.keys())))
    for key in ('source_sha256', 'fact_sha256', 'correction_revision'):
        if not isinstance(row[key], str) or not SHA.fullmatch(row[key]):
            raise ValueError('invalid ' + key)
    if not isinstance(row['request_id'], str) or not row['request_id']:
        raise ValueError('missing request id')
    if row['required_scope'] not in SCOPES or not isinstance(row['view_config'], dict):
        raise ValueError('invalid scope/view')
    a, b = row['source_in'], row['source_out']
    if any(isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v) for v in (a, b)) or not 0 <= a < b:
        raise ValueError('invalid source range')
    use = row['binding']
    if not isinstance(use, dict) or BINDING_FIELDS - use.keys():
        raise ValueError('incomplete narration/context binding')
    for key in ('project_id', 'text', 'requirements'):
        if not isinstance(use[key], str) or not use[key].strip():
            raise ValueError('missing ' + key)
    for key in ('context_before', 'context_after'):
        if not isinstance(use[key], str):
            raise ValueError('invalid context')
    if not isinstance(use['treatment'], dict) or not use['treatment']:
        raise ValueError('missing crop/speed/overlay treatment')
    if not isinstance(use['cue_ids'], list) or not use['cue_ids']:
        raise ValueError('missing cue ids')
    if any(type(use[k]) is not int for k in ('start_frame', 'end_frame')) or not 0 <= use['start_frame'] < use['end_frame']:
        raise ValueError('invalid timeline range')
    if use['relation'] not in ('direct', 'context', 'symbolic') or use['claim_type'] not in ('concrete_event', 'visible_state', 'text_evidence', 'abstract_context'):
        raise ValueError('invalid claim/relation')
    if not isinstance(use['checks'], list) or not use['checks'] or not set(use['checks']) <= {'identity', 'visible_state', 'quote', 'complete_action', 'watermark_clearance'}:
        raise ValueError('explicit supported review checks required')
    digest(row)  # Reject NaN, non-serializable or ambiguous input early.


def use_key(row):
    return digest({k: row[k] for k in ('fact_sha256', 'correction_revision', 'required_scope', 'binding', *SOURCE_FIELDS)})


def make_receipt(row, verdict, reason, reviewer, reviewer_kind, reviewed_at):
    """Serialize an actual editorial decision. This does not perform that review."""
    validate_request(row)
    if verdict not in ('match', 'mismatch', 'uncertain') or reviewer_kind not in ('human', 'agent_visual_inspection'):
        raise ValueError('invalid decision/reviewer')
    if not all(isinstance(x, str) and x.strip() for x in (reason, reviewer, reviewed_at)):
        raise ValueError('missing review justification')
    return {'schema': 'internal_use_review_v1', 'use_key': use_key(row), 'binding_snapshot': row,
            'verdict': verdict, 'reason': reason, 'reviewer': reviewer, 'reviewer_kind': reviewer_kind,
            'reviewed_at': reviewed_at, 'user_approval': False, 'production_clearance': False}


def valid_prior(prior, row):
    try:
        if prior['schema'] != 'internal_use_review_v1' or prior['user_approval'] is not False or prior['production_clearance'] is not False:
            return False
        validate_request(prior['binding_snapshot'])
        return (prior['use_key'] == use_key(row) == use_key(prior['binding_snapshot'])
                and prior['verdict'] in ('match', 'mismatch', 'uncertain')
                and prior['reviewer_kind'] in ('human', 'agent_visual_inspection')
                and all(isinstance(prior.get(k), str) and prior[k].strip()
                        for k in ('reason', 'reviewer', 'reviewed_at')))
    except (KeyError, ValueError, TypeError):
        return False


def correction_revision(entries, source_sha256, source_in, source_out):
    """Hash only effective corrections overlapping this physical source range."""
    effective = []
    for entry in entries:
        if entry['source_sha256'] == source_sha256 and entry['safe_in_s'] < source_out and entry['safe_out_s'] > source_in:
            effective.append({k: entry[k] for k in ('source_sha256', 'safe_in_s', 'safe_out_s', 'subject', 'identity_review_receipt_sha256')})
    return digest(sorted(effective, key=digest))


def plan(requests, previous=(), *, corrections):
    fact_validator = validator()
    cache, results, ids = {}, [], set()
    for row in requests:
        result = {'request_id': row.get('request_id'), 'user_approval': False, 'production_clearance': False}
        try:
            validate_request(row)
            if row['request_id'] in ids:
                raise ValueError('duplicate request id')
            ids.add(row['request_id'])
        except (ValueError, TypeError, KeyError) as exc:
            results.append({**result, 'route': 'invalid_request', 'reason': str(exc)})
            continue
        key = use_key(row)
        result['use_key'] = key
        ref = (str(Path(row['fact_path']).resolve()), row['fact_sha256'])
        if ref not in cache:
            try:
                if file_sha(ref[0]) != ref[1]:
                    raise ValueError('fact file hash changed')
                fact = json.loads(Path(ref[0]).read_text())
                fact_validator.validate(fact)
                cache[ref] = (fact, None)
            except (OSError, ValueError, KeyError, TypeError) as exc:
                cache[ref] = (None, str(exc))
        fact, error = cache[ref]
        current_revision = correction_revision(corrections, row['source_sha256'], row['source_in'], row['source_out'])
        if row['correction_revision'] != current_revision:
            route, reason = 'source_review_and_use', 'request correction binding does not match current supplied ledger'
        elif error:
            route, reason = 'source_review_and_use', error
        elif any(row[k] != fact.get(k) for k in SOURCE_FIELDS):
            route, reason = 'source_review_and_use', 'source/range/view differs; no subset extrapolation'
        elif row['correction_revision'] != fact.get('correction_revision'):
            route, reason = 'source_review_and_use', 'source-specific identity/correction revision differs or absent'
        elif max(SCOPES[row['required_scope']], 3 if set(row['binding']['checks']) & {'complete_action', 'watermark_clearance'} else 1) > SCOPES[fact['observation_scope']]:
            route, reason = 'deepen_source_and_use', 'requested evidence scope exceeds observed scope'
        else:
            matches = [r for r in previous if valid_prior(r, row)]
            decisions = {(r['verdict'], r['reason']) for r in matches}
            if len(decisions) == 1 and matches[0]['verdict'] != 'uncertain':
                route, reason = 'resume_same_internal_decision', 'all bindings unchanged; not a new approval'
                result['previous_verdict'] = matches[0]['verdict']
            else:
                route, reason = 'current_use_review', 'facts available; new, uncertain or conflicting editorial use must be reviewed'
        results.append({**result, 'fact_sha256': row['fact_sha256'], 'route': route, 'reason': reason})
    groups = {}
    for row, result in zip(requests, results):
        group = row.get('fact_sha256', 'invalid')
        groups.setdefault(group, []).append(result['request_id'])
    return {'schema': 'incremental_review_plan_v1', 'items': results, 'source_groups': groups,
            'counts': dict(Counter(r['route'] for r in results)), 'production_clearance': False,
            'user_approval': False, 'source_media_rehashed': False, 'correction_ledger_sha256': digest(corrections),
            'note': 'Routing and record integrity only; not semantic truth, full-motion QA or rendered-output approval.'}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--requests', type=Path, required=True)
    parser.add_argument('--previous', type=Path)
    parser.add_argument('--out', type=Path, required=True)
    parser.add_argument('--corrections', type=Path, required=True, help='Current authoritative correction ledger; explicit empty entries allowed only after checking none exist')
    args = parser.parse_args()
    requests = json.loads(args.requests.read_text())
    previous = json.loads(args.previous.read_text()) if args.previous else []
    ledger = json.loads(args.corrections.read_text())
    corrections = ledger['entries'] if isinstance(ledger, dict) else ledger
    report = plan(requests, previous, corrections=corrections)
    # Caller allocates version directory; never silently overwrite a past report.
    with args.out.open('x') as stream:
        json.dump(report, stream, ensure_ascii=False, indent=2)
    print(json.dumps(report['counts']))
    return int(bool(report['counts'].get('invalid_request')))


if __name__ == '__main__':
    raise SystemExit(main())
