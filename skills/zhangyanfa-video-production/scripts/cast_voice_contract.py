"""Verify a cast recording against its frozen dialogue table and released PCM master."""
import csv
import importlib.util
import json
import wave
from pathlib import Path

from production_contracts import checked_ref, digest, read_ref


def verify_cast(root, report, release_file):
    root = Path(root)
    current = json.loads((root / 'CURRENT.json').read_text())
    contract = read_ref(root, current['request_contract'])
    if contract.get('episode_editorial_override', {}).get('format') != '分角色二创小剧场':
        raise ValueError('cast validation requires a frozen character-dialogue project')
    pack = read_ref(root, report['reference_preflight'])
    if pack.get('schema') != 'cast_voice_evidence_v1':
        raise ValueError('missing cast voice evidence')
    script = checked_ref(root, report['bindings']['script'])
    master = checked_ref(root, report['bindings']['narration'])
    with script.open(encoding='utf-8-sig', newline='') as stream:
        rows = list(csv.DictReader(stream, delimiter='\t'))
    lines = read_ref(root, pack['segments'])
    sources = read_ref(root, pack['cast_source'])
    if sources['script']['sha256'] != digest(script):
        raise ValueError('cast source is bound to another script')
    roles = {row['角色'] for row in rows}
    if len(roles) < 2 or len(rows) != len(lines) or len(rows) != len(pack['line_inputs']):
        raise ValueError('cast lines do not cover the dialogue table')
    refs = {name: checked_ref(root, value) for name, value in sources['refs'].items()}
    selection = sources['opening']
    opening = checked_ref(root, selection)
    if not selection.get('selection') or not selection.get('scope'):
        raise ValueError('opening audition selection missing')
    release = json.loads(release_file.read_text())
    state = read_ref(root, pack['released_manifest'])
    if (state.get('state') != 'released' or not release.get('release_ready')
            or state['canonical_sha256'] != digest(script) or state['master_sha256'] != digest(master)
            or release['master_sha256'] != state['master_sha256']
            or release['canonical_sha256'] != state['canonical_sha256']
            or release['audition_receipt_sha256'] != state['human_audition']['receipt_sha256']):
        raise ValueError('cast release does not bind the approved script, master and audition')
    validator_path = Path(__file__).resolve().parents[2] / 'voxcpm-batch-dubbing/scripts/audio_release_state.py'
    spec = importlib.util.spec_from_file_location('cast_audio_release_state', validator_path)
    validator = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(validator)
    result = validator.validate(state)
    if result['status'] != 'pass':
        raise ValueError('cast release audit failed: ' + str(result['errors']))
    previous_end = 0
    with wave.open(str(master), 'rb') as wav, wave.open(str(opening), 'rb') as intro:
        if (wav.getparams()[:3] != intro.getparams()[:3]
                or wav.readframes(intro.getnframes()) != intro.readframes(intro.getnframes())):
            raise ValueError('selected opening is different in the master')
        for n, (row, line, evidence) in enumerate(zip(rows, lines, pack['line_inputs']), 1):
            role, text = row['角色'], row['二创对白']
            voice = line['reference']
            if (line['i'] != n or line['role'] != role or line['text'] != text or voice not in refs
                    or (voice != role and not voice.startswith(role + '·'))):
                raise ValueError(f'wrong cast, voice or text on line {n}')
            inp_path = checked_ref(root, evidence['input'])
            take = checked_ref(root, evidence['take'])
            inp = json.loads(inp_path.read_text())
            if inp_path != take.with_suffix('.input.json') or inp['reference'] != sources['refs'][voice]['sha256']:
                raise ValueError(f'wrong synthesis reference on line {n}')
            if inp.get('prompt'):
                checked_ref(root, inp['prompt'])
            a, e = line['start_sample'], line['end_sample']
            if a < previous_end or e <= a or e > wav.getnframes():
                raise ValueError(f'invalid cast samples on line {n}')
            previous_end = e
            if line.get('locked_opening'):
                if Path(line['source']).resolve() != opening or e > intro.getnframes() or text not in inp['text']:
                    raise ValueError(f'wrong opening take on line {n}')
            elif Path(line['source']).resolve() != take or inp['text'] != text or inp['i'] != n:
                raise ValueError(f'wrong generated take on line {n}')
            rendered = checked_ref(release_file.parent, {'path':line['file'],'sha256':line['sha256']})
            wav.setpos(a)
            with wave.open(str(rendered), 'rb') as clip:
                if (clip.getparams()[:3] != wav.getparams()[:3] or clip.getnframes() != e-a
                        or clip.readframes(e-a) != wav.readframes(e-a)):
                    raise ValueError(f'accepted file differs from master on line {n}')
