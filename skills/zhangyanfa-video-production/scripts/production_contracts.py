"""Versioned submission checks shared by the production controller.

These checks verify actual bindings, measured reuse and completed review evidence.
They cannot certify that prose is persuasive or that a reviewer really watched.
No approval or production file is written by this module.
"""
from __future__ import annotations

import hashlib
import importlib.util
import json
import runpy
from fractions import Fraction
import subprocess
import sys
from pathlib import Path


def digest(path):
    with Path(path).open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def json_digest(value):
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':')).encode()).hexdigest()


def enabled(authority):
    return authority.get('delivery_spec', {}).get('production_contract_version') == 2


def checked_ref(root, ref):
    if not isinstance(ref, dict) or not ref.get('path') or not ref.get('sha256'):
        raise ValueError('a file path and SHA-256 binding are required')
    path = (Path(root) / ref['path']).resolve()
    if not path.is_file() or digest(path) != ref['sha256']:
        raise ValueError(f'missing or changed bound file: {path}')
    return path


def read_ref(root, ref):
    return json.loads(checked_ref(root, ref).read_text())


def bind_item(root, ref, item, label):
    path = checked_ref(root, ref)
    if not item or ref['sha256'] != item.get('sha256') or path != (Path(root)/item['path']).resolve():
        raise ValueError(f'{label} does not bind the current artifact')


def review(root, value, label, proof=True):
    if not isinstance(value, dict) or str(value.get('status', '')).lower() != 'pass':
        raise ValueError(f'{label}: actual review is incomplete')
    if not str(value.get('reviewer', '')).strip() or not str(value.get('notes', '')).strip():
        raise ValueError(f'{label}: reviewer and substantive review notes are required')
    if proof:
        refs = value.get('evidence', [])
        if not isinstance(refs, list) or not refs:
            raise ValueError(f'{label}: bound review evidence is required')
        for ref in refs:
            checked_ref(root, ref)


def check_frozen_timing(root, item, authority, items):
    """Revalidate subtitle-timeline output without reinterpreting legacy clocks."""
    path = checked_ref(root, item)
    if path.suffix.lower() != '.json':
        return
    clock = json.loads(path.read_text())
    if clock.get('schema_version') != 'timing_contract_v1':
        return
    caption = items.get('subtitle') or authority.get('subtitle')
    narration = items.get('narration') or authority.get('narration')
    if not caption or not narration:
        raise ValueError('register narration and subtitles before the frozen timing contract')
    srt = checked_ref(root, caption)
    spec = authority['delivery_spec']
    if (clock.get('status') != 'frozen'
            or clock.get('audio_master_sha256') != narration['sha256']
            or clock.get('final_srt_sha256') != caption['sha256']
            or clock.get('cue_count') != caption['meta']['cue_count']
            or clock.get('total_frames') != caption['meta']['target_frame_count']
            or clock.get('fps_num') != spec['fps'] * clock['fps_den']):
        raise ValueError('the frozen clock must match the narration, SRT, cue count, frame count and fps')
    lock = clock.get('user_timing_check')
    if lock is None:
        return
    lock_path = checked_ref(root, {'path':lock['timing_lock_path'], 'sha256':lock['timing_lock_sha256']})
    checker = Path(__file__).resolve().parents[2]/'subtitle-timeline/scripts/user_timing_lock.py'
    result = subprocess.run([sys.executable, str(checker), 'check', '--lock', str(lock_path), '--srt', str(srt)],
                            capture_output=True, text=True)
    if result.returncode:
        raise ValueError('user timing lock no longer matches the source snapshot or subtitle cues')
    fresh = json.loads(result.stdout)
    for field in ('status', 'baseline_timing_sha256', 'candidate_timing_sha256', 'srt_sha256', 'cue_count'):
        if fresh[field] != lock.get(field):
            raise ValueError('timing check changed: ' + field)


def check_submission(root, role, item, authority, items):
    """Return actionable errors; v1 projects keep their frozen contract."""
    if not enabled(authority):
        return []
    if role == 'timing_contract':
        try:
            check_frozen_timing(root, item, authority, items)
        except (ValueError, KeyError, TypeError, AttributeError, OSError) as exc:
            return [f'{role} submission gate: {exc}']
        return []
    report_role = {
        'script_qa': ('editorial_submission_v2', ['script']),
        'voice_release': ('voice_submission_v2', ['script', 'narration']),
        'source_freeze': ('source_capacity_v2', ['subtitle']),
        'a_review': ('a_submission_v2', ['track_plan', 'narration', 'subtitle', 'timing_contract']),
    }.get(role)
    if not report_role:
        return []
    try:
        report = read_ref(root, item.get('meta', {}).get('submission_review'))
        if report.get('schema') != report_role[0] or report.get('status') != 'PASS':
            raise ValueError(f'{role}: a PASS {report_role[0]} report is required')
        bindings = report.get('bindings', {})
        for key in report_role[1]:
            target = items.get(key) or authority.get(key)
            bind_item(root, bindings.get(key), target, key)
        if role == 'script_qa':
            for key in ('thesis_and_evidence', 'character_motivation', 'counterexplanation_and_falsifier',
                        'full_referent_and_readaloud_review', 'opening_promise', 'ending_payoff'):
                review(root, report.get(key), key)
            canonical = checked_ref(root, bindings.get('canonical_text')).read_text()
            ending = authority['delivery_spec'].get('fixed_signoff')
            if ending and not canonical.rstrip().endswith(ending):
                raise ValueError('canonical text does not end with the fixed Foxjiu signoff')
        elif role == 'voice_release':
            for key in ('fixed_reference_preflight', 'opening_prosody', 'pronunciation_hotspots', 'joins_and_tail'):
                review(root, report.get(key), key)
            if report.get('voice_mode') == 'cast_dialogue':
                from cast_voice_contract import verify_cast
                verify_cast(root, report, checked_ref(root, item))
                return []
            preflight = read_ref(root, report.get('reference_preflight'))
            if preflight.get('passed') is not True or preflight.get('phase') != 'bulk':
                raise ValueError('bulk voice-reference and opening-smoke preflight must pass')
            for key in ('source_manifest_binding', 'rule_binding', 'smoke_review_binding'):
                checked_ref(root, preflight.get(key))
            if preflight.get('reference_sha256') != authority['delivery_spec'].get('voice_reference_sha256'):
                raise ValueError('voice preflight does not use the frozen series reference')
            verifier_path = Path(__file__).resolve().parents[2]/'voxcpm-batch-dubbing/scripts/verify_voice_reference.py'
            loader = importlib.util.spec_from_file_location('voice_contract_preflight', verifier_path)
            verifier = importlib.util.module_from_spec(loader)
            loader.loader.exec_module(verifier)
            fresh = verifier.verify(checked_ref(root, preflight['source_manifest_binding']),
                                    checked_ref(root, preflight['rule_binding']), 'bulk',
                                    checked_ref(root, preflight['smoke_review_binding']))
            if not fresh['passed']:
                raise ValueError('voice inputs or actual opening sample changed: ' + '; '.join(fresh['failures']))
        elif role == 'source_freeze':
            bind_item(root, bindings.get('source_freeze'), item, 'source_freeze')
            rows = report.get('capacities', [])
            if not rows or report.get('unresolved_capacity_gaps') != 0:
                raise ValueError('source capacity assessment is missing or has unresolved gaps')
            for row in rows:
                need = row.get('required_slots')
                groups = row.get('eligible_physical_groups', [])
                callbacks = row.get('planned_callbacks', 0)
                if not row.get('subject') or type(need) is not int or need < 1 or type(callbacks) is not int or callbacks < 0:
                    raise ValueError('capacity rows require a subject, positive demand and explicit callbacks')
                if len(set(groups)) != len(groups) or len(groups)+callbacks < need:
                    raise ValueError(f'not enough distinct physical shots for {row["subject"]}')
            callbacks = sum(x.get('planned_callbacks', 0) for x in rows)
            if callbacks > authority['delivery_spec'].get('max_reuse_groups', 4):
                if not report.get('reuse_exception') or callbacks > reuse_exception(root, report)['max_repeated_groups']:
                    raise ValueError('capacity plan exceeds the episode callback allowance without a bound user exception')
            review(root, report.get('capacity_review'), 'capacity_review')
        elif role == 'a_review':
            check_a_submission(root, report, authority, item)
    except (ValueError, KeyError, TypeError, AttributeError, OSError) as exc:
        return [f'{role} submission gate: {exc}']
    return []


def reuse_exception(root, report):
    """Keep the exception scoped to the same reviewed plan and selected bytes."""
    bindings = report['bindings']
    exception = read_ref(root, report['reuse_exception'])
    decision = read_ref(root, exception.get('user_decision'))
    if (exception.get('schema') != 'artifact_bound_reuse_exception_v1'
            or decision.get('decision') != 'approved'
            or decision.get('user_quote') != '保留已通过画面，登记本期例外'
            or decision.get('track_plan') != bindings.get('track_plan')
            or exception.get('selected_segments') != bindings.get('selected_segments')
            or type(exception.get('max_repeated_groups')) is not int
            or exception['max_repeated_groups'] < 0):
        raise ValueError('reuse exception must bind the explicit user decision and unchanged reviewed plan')
    checked_ref(root, decision['track_plan'])
    checked_ref(root, exception['selected_segments'])
    return exception


def check_a_submission(root, report, authority, item):
    spec = authority['delivery_spec']
    bindings = report['bindings']
    selected = read_ref(root, bindings.get('selected_segments'))
    segments = selected.get('segments') if isinstance(selected, dict) else selected
    if not isinstance(segments, list) or not segments:
        raise ValueError('selected A segments are missing')
    ids = [s.get('segment_id') for s in segments]
    if not all(ids) or len(set(ids)) != len(ids):
        raise ValueError('each selected A segment must have a unique nonempty ID')
    for segment in segments:
        start, end = segment['start_frame'], segment['end_frame']
        if type(start) is not int or type(end) is not int or end <= start:
            raise ValueError('selected A segments require positive integer frame intervals')
    origins = read_ref(root, report['source_origins']) if report.get('source_origins') else {}
    aliases = read_ref(root, report['family_aliases']) if report.get('family_aliases') else {}
    module_path = Path(__file__).resolve().parents[2]/'zhangyanfa-track-design/scripts/audit_global_reuse.py'
    loader = importlib.util.spec_from_file_location('physical_reuse_contract', module_path)
    module = importlib.util.module_from_spec(loader)
    loader.loader.exec_module(module)
    result = module.audit(segments, origins, aliases, spec.get('max_reuse_groups', 4), spec.get('max_group_occurrences', 2),
                          allow_contiguous_holds=spec.get('cut_policy') == 'semantic_hold')
    reuse_waived = False
    if result['status'] != 'pass' and report.get('reuse_exception'):
        # A user may retain an already reviewed cut despite the default reuse
        # budget. This exception never waives clock gaps or source identity.
        exception = reuse_exception(root, report)
        reuse_waived = (
            result['repeated_group_count'] <= exception['max_repeated_groups']
            and type(exception.get('max_group_occurrences')) is int
            and result['max_group_occurrences'] <= exception.get('max_group_occurrences', -1)
            and all(x['type'] == 'same_physical_shot' for x in result['adjacent_violations'])
            and (not result['adjacent_violations'] or exception.get('retain_adjacent_continuous_shot_edits') is True)
        )
    if result['status'] != 'pass' and not reuse_waived:
        raise ValueError(f'global physical-shot audit failed: {result["repeated_group_count"]} groups, '
                         f'maximum {result["max_group_occurrences"]} occurrences; {len(result["adjacent_violations"])} boundary issues')
    if segments[0]['start_frame'] != 0 or segments[-1]['end_frame'] != spec['target_frame_count']:
        raise ValueError('A must cover the full frozen clock including the audio tail')
    allowed = set(spec.get('a_visual_types', ['gameplay', 'official_cg', 'official_pv', 'story_cutscene']))
    # An explicit request to compare an original film/anime with a game Easter
    # egg overrides the game-only default for those exact selected assets.
    # Keep the real media type; never relabel reference footage as gameplay.
    reference_ids = set()
    if report.get('reference_footage_authorization'):
        permission = read_ref(root, report['reference_footage_authorization'])
        if (permission.get('schema') != 'bound_reference_footage_authorization_v1'
                or permission.get('decision') != 'approved'
                or not str(permission.get('user_quote', '')).strip()
                or permission.get('selected_segments') != bindings.get('selected_segments')
                or permission.get('track_plan') != bindings.get('track_plan')):
            raise ValueError('reference footage authorization must bind the actual user request and selection')
        checked_ref(root, permission['selected_segments'])
        checked_ref(root, permission['track_plan'])
        approved_sources = permission.get('sources', [])
        for source in approved_sources:
            checked_ref(root, source['artifact'])
            matches = [s for s in segments if s['source_id'] == source.get('source_id')]
            if not matches or any(s.get('source_sha256') != source['artifact']['sha256'] for s in matches):
                raise ValueError('reference footage permission does not match selected source identity')
            reference_ids.add(source['source_id'])
    for segment in segments:
        if (segment.get('visual_type') not in allowed
                and not (segment.get('visual_type') == 'original_reference_clip'
                         and segment['source_id'] in reference_ids)):
            raise ValueError(f'A contains missing/forbidden visual type: {segment.get("segment_id")}')
        if not segment.get('source_sha256') and not origins.get(segment['source_id'], {}).get('parent_sha256'):
            raise ValueError('physical source identity must include an original-file SHA')
        if segment.get('production_caption_baked') is not False or segment.get('production_card_baked') is not False:
            raise ValueError('A segment must explicitly exclude added narration captions and text cards')
    hook_end = min(spec['target_frame_count'], spec.get('hook_seconds', 10)*spec['fps'])
    hook = [s for s in segments if s['start_frame'] < hook_end]
    if any(s['visual_type'] not in {'official_cg', 'official_pv', 'story_cutscene'}
           and not (s['visual_type'] == 'original_reference_clip' and s['source_id'] in reference_ids)
           for s in hook):
        raise ValueError('the opening must use CG/PV/story cutscenes throughout')
    if hook_end >= spec['fps']*3 and module.audit(hook, origins, aliases)['unique_physical_groups'] < 2:
        raise ValueError('the opening requires distinct physical shots, not a single standing shot')
    for key in ('near_visual_review', 'whole_episode_review', 'opening_review', 'auxiliary_overlay_review'):
        review(root, report.get(key), key)
    opening = report['opening_review']
    if opening.get('watched_with_frozen_narration') is not True:
        raise ValueError('the opening must be reviewed together with frozen narration')
    roles = opening.get('shot_purposes', [])
    if {x.get('segment_id') for x in roles} != {s['segment_id'] for s in hook}:
        raise ValueError('every actual opening shot needs a narrative purpose')
    if any(not str(x.get('purpose', '')).strip() or not str(x.get('new_information', '')).strip() for x in roles):
        raise ValueError('opening shot purposes must explain the information each cut adds')
    ui = report.get('review_ui', {})
    if ui.get('framework_id') != 'foxjiu-review-ui-v1' or not ui.get('version_namespace'):
        raise ValueError('the fixed review UI and a version namespace are required')
    if ui.get('previous_version_namespace') == ui['version_namespace']:
        raise ValueError('a revised plan cannot inherit the old review draft namespace')
    framework = read_ref(root, ui.get('framework_manifest'))
    expected_sha = spec.get('review_ui_manifest_sha256')
    if expected_sha and ui['framework_manifest']['sha256'] != expected_sha:
        raise ValueError('review UI manifest differs from the frozen framework')
    for name, sha in framework.get('sha256', {}).items():
        ref = ui.get('framework_files', {}).get(name)
        checked_ref(root, ref)
        if ref['sha256'] != sha:
            raise ValueError(f'review UI framework was changed: {name}')
    if item.get('meta', {}).get('selected_segments_sha256') != bindings['selected_segments']['sha256']:
        raise ValueError('registered A review must bind the actually reviewed selected segments')


def check_bgm_derivation(root, authority, items, approvals, approval_for):
    errors = []
    try:
        candidate = items.get('bgm_review')
        master = items.get('bgm_master')
        if not candidate or not approval_for(approvals, candidate, 'bgm_review'):
            raise ValueError('the exact BGM audition must be selected first')
        if not master:
            raise ValueError('full-length BGM master is missing')
        derivation = read_ref(root, master.get('meta', {}).get('derivation'))
        if derivation.get('schema') != 'bgm_derivation_v2' or derivation.get('status') != 'PASS':
            raise ValueError('a bound full-length BGM derivation report is required')
        for role in ('bgm_review', 'bgm_master', 'narration', 'subtitle', 'timing_contract'):
            bind_item(root, derivation.get('bindings', {}).get(role), items.get(role) or authority.get(role), role)
        if derivation.get('candidate_id') != candidate.get('meta', {}).get('candidate_id'):
            raise ValueError('full-length BGM was derived from a different candidate')
        if derivation.get('target_frame_count') != authority['delivery_spec']['target_frame_count']:
            raise ValueError('BGM derivation uses the wrong clock')
        if derivation.get('chapter_coverage_pass') is not True or derivation.get('narration_intelligibility_pass') is not True:
            raise ValueError('BGM chapters or narration intelligibility did not pass')
    except (ValueError, KeyError, TypeError, AttributeError, OSError) as exc:
        errors.append(f'BGM derivation: {exc}')
    return errors


def check_subtitle_movie(path, spec, sample_frame):
    """Check a real MOV and decode a caption's alpha plane, not just codec tags."""
    if path.suffix.lower() != '.mov':
        raise ValueError('transparent subtitles require a separate MOV')
    probe = subprocess.run([
        'ffprobe', '-v', 'error', '-show_entries',
        'stream=codec_type,nb_frames,avg_frame_rate,width,height,start_pts:format=format_name',
        '-of', 'json', str(path),
    ], capture_output=True)
    if probe.returncode:
        raise ValueError('cannot probe transparent subtitle MOV')
    data = json.loads(probe.stdout)
    video = [stream for stream in data['streams'] if stream['codec_type'] == 'video']
    if ('mov' not in data['format']['format_name'].split(',') or len(video) != 1
            or any(stream['codec_type'] == 'audio' for stream in data['streams'])):
        raise ValueError('subtitle MOV must have one video stream and no audio stream')
    track = video[0]
    if (track['width'] != spec['width'] or track['height'] != spec['height']
            or int(track['nb_frames']) != spec['target_frame_count'] or track['start_pts'] != 0
            or Fraction(track['avg_frame_rate']) != spec['fps']):
        raise ValueError('subtitle MOV dimensions, start, fps or frame count differ from frozen delivery')
    # Seek slightly before the desired frame to avoid rounding up fractional PTS.
    seek = max(0, sample_frame - 0.25) / spec['fps']
    decoded = subprocess.run([
        'ffmpeg', '-v', 'error', '-nostdin', '-ss', str(seek), '-i', str(path), '-map', '0:v:0',
        '-frames:v', '1', '-vf', 'alphaextract,format=gray', '-f', 'rawvideo', '-',
    ], capture_output=True)
    pixels = decoded.stdout
    if (decoded.returncode or len(pixels) != spec['width'] * spec['height']
            or not pixels or min(pixels) > 8 or max(pixels) <= 8):
        raise ValueError('subtitle MOV must contain transparent and visible pixels during a caption')


def check_transparent_subtitles(root, spec, assets, qa, items):
    """Additional delivery within the subtitle package. C stays independent."""
    check = qa.get('transparent_subtitles', {})
    for role in ('subtitle', 'timing_contract', 'subtitle_style', 'subtitle_video'):
        if role not in assets or check.get('bindings', {}).get(role) != assets[role]:
            raise ValueError(f'transparent subtitle QA must bind the delivered {role}')
    if any(check.get(key) is not True for key in ('alpha_pass', 'no_audio_pass', 'outline_pass')):
        raise ValueError('transparent subtitle alpha, audio or outline QA incomplete')
    if any(assets['subtitle_video']['sha256'] == assets.get(role, {}).get('sha256')
           for role in ('a_master', 'b_master', 'c_master')):
        raise ValueError('subtitle MOV cannot substitute an A/B/C master')
    movie = checked_ref(root, assets['subtitle_video'])
    style = read_ref(root, assets['subtitle_style'])
    clock = read_ref(root, assets['timing_contract'])
    if (style.get('srt_sha256') != assets['subtitle']['sha256']
            or style.get('timing_contract_sha256') != assets['timing_contract']['sha256']):
        raise ValueError('subtitle style belongs to a different SRT or timing contract')
    if (clock.get('final_srt_sha256') != assets['subtitle']['sha256']
            or clock.get('total_frames') != spec['target_frame_count']
            or clock.get('frame_rounding_policy') not in ('nearest', 'cover')):
        raise ValueError('subtitle timing contract must bind the final SRT, frames and rounding policy')
    srt = Path(root) / assets['subtitle']['path']
    if srt.suffix.lower() != '.srt':
        raise ValueError('transparent subtitle delivery must retain the frozen SRT')
    utils = Path(__file__).resolve().parents[2]/'subtitle-timeline/scripts/srt_utils.py'
    captions = runpy.run_path(str(utils))['parse_srt'](srt)
    cues = style.get('cues')
    count = len(captions)
    if (not count or not isinstance(cues, list) or len(cues) != count
            or items['subtitle']['meta']['cue_count'] != count or clock.get('cue_count') != count
            or type(check.get('checked_cues')) is not int or check['checked_cues'] != count):
        raise ValueError('subtitle style and outline QA must cover every cue')
    # Match freeze_timing.frame_at for integer project fps and nonnegative SRT times.
    nearest = clock['frame_rounding_policy'] == 'nearest'
    for n, (caption, cue) in enumerate(zip(captions, cues), 1):
        start = (caption.start_ms * spec['fps'] + (500 if nearest else 0)) // 1000
        end = max(start + 1, (caption.end_ms * spec['fps'] + (500 if nearest else 999)) // 1000)
        if (cue.get('text') != caption.text or cue.get('start_frame') != start
                or cue.get('end_frame') != end or end > spec['target_frame_count']):
            raise ValueError(f'subtitle style text or timing differs at cue {n}')
    sample = max(cues, key=lambda row: row['end_frame'] - row['start_frame'])
    check_subtitle_movie(movie, spec, (sample['start_frame'] + sample['end_frame']) // 2)


def check_split_delivery(root, authority, items):
    try:
        bundle_item = items.get('split_delivery')
        qa_item = items.get('split_delivery_qa')
        if not bundle_item or not qa_item:
            raise ValueError('independent delivery manifest and QA are required')
        bundle = json.loads((Path(root)/bundle_item['path']).read_text())
        qa = json.loads((Path(root)/qa_item['path']).read_text())
        if bundle.get('schema') != 'independent_delivery_v2' or bundle.get('status') != 'ready' or qa.get('status') != 'PASS':
            raise ValueError('independent delivery is incomplete')
        bind_item(root, qa.get('delivery'), bundle_item, 'split_delivery')
        spec = authority['delivery_spec']
        required = ['narration','subtitle','timing_contract','bgm_master','render_qa']
        required += [t.lower()+'_master' for t in spec['active_tracks'] if t in 'ABC']
        for role in required:
            bind_item(root, bundle.get('assets', {}).get(role), items.get(role), role)
        for key in ('width','height','fps','target_frame_count'):
            if bundle.get(key) != spec.get(key):
                raise ValueError(f'independent delivery {key} differs from the frozen clock')
        if bundle.get('a_subtitle_baked') != spec.get('a_subtitle_baked', False):
            raise ValueError('A caption output disagrees with the delivery contract')
        if bundle.get('a_audio_baked') is not False or bundle.get('a_auxiliary_overlays_baked') is not False:
            raise ValueError('independent A must not bake narration, BGM, or B/C overlays')
        if not qa.get('audio_tail_pass') or not qa.get('asset_clock_pass'):
            raise ValueError('independent assets have not passed clock/tail QA')
        if spec.get('deliver_transparent_subtitles') is True:
            checked_ref(root, qa_item)
            check_transparent_subtitles(root, spec, bundle['assets'], qa, items)
    except (ValueError, KeyError, TypeError, AttributeError, OSError, ZeroDivisionError) as exc:
        return [f'independent delivery: {exc}']
    return []
