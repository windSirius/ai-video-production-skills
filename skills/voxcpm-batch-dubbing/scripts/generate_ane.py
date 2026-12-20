"""Generate sequential, immutable VoxCPMANE2 attempts using the pinned voice."""
import argparse
import hashlib
import importlib.metadata as metadata
import json
import os
from pathlib import Path
import time

from verify_voice_reference import verify, binding


DEFAULT_RULE = Path(__file__).resolve().parents[1] / 'references/foxjiu-voice-reference.json'


def generation_plan(source, phase, opening_attempt=None):
    texts = source['texts']
    if not isinstance(texts, list) or not texts or not all(isinstance(t, str) and t.strip() for t in texts):
        raise ValueError('texts must contain nonempty generation blocks')
    indices = source.get('block_indices', list(range(1, len(texts)+1)))
    attempts = source.get('attempt_indices', [1]*len(texts))
    if not all(isinstance(v, list) and len(v) == len(texts) for v in (indices, attempts)):
        raise ValueError('Block/attempt indices must match texts')
    if any(type(v) is not int or v < 1 for v in indices+attempts):
        raise ValueError('Indices must be positive integers')
    if opening_attempt is not None:
        if phase != 'reference' or indices[0] != 1 or opening_attempt < 1:
            raise ValueError('Opening attempt needs a reference manifest starting at block 1')
        return [(texts[0], 1, opening_attempt)]
    if phase == 'reference' and len(texts) > 2:
        raise ValueError('Reference smoke test accepts at most two blocks; use --opening-attempt for a full manifest')
    return list(zip(texts, indices, attempts))


def reviewed_opening(report_path, check, plan, runtime):
    """Reuse the bytes actually auditioned. Record the source, never regenerate block 1."""
    if check['phase'] != 'bulk' or not check.get('smoke_review_binding'):
        raise ValueError('Opening reuse requires a validated bulk smoke review')
    report = json.loads(report_path.read_text())
    smoke = json.loads(Path(check['smoke_review_binding']['path']).read_text())
    preflight = report['preflight']
    if (report.get('status') != 'generated_awaiting_qa' or len(report['samples']) != 1
            or preflight.get('phase') != 'reference' or preflight.get('passed') is not True
            or preflight['source_manifest_binding'] != check['source_manifest_binding']
            or preflight['rule_binding'] != check['rule_binding']
            or report['runtime'] != binding(runtime)):
        raise ValueError('Opening must come from the same verified source, voice rule and runtime')
    row = report['samples'][0]
    path = report_path.resolve().parent / '001.wav'
    if (plan[0][1] != 1 or any(index == 1 for _, index, _ in plan[1:])
            or row['block_index'] != 1 or row['text'] != plan[0][0]
            or row['audio'] != binding(path)
            or row['audio']['sha256'] != smoke['sample_audio']['sha256']):
        raise ValueError('Opening does not match approved sample or block 1')
    return {**row, 'reused_from': binding(report_path)}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--runtime', type=Path, required=True)
    parser.add_argument('--source-manifest', type=Path, required=True)
    parser.add_argument('--output-dir', type=Path, required=True)
    parser.add_argument('--phase', choices=['reference', 'bulk', 'repair'], default='reference')
    parser.add_argument('--smoke-review', type=Path)
    parser.add_argument('--rule', type=Path, default=DEFAULT_RULE,
                        help='Fixed reference rule. Independent profiles are for new, non-Foxjiu projects only.')
    parser.add_argument('--opening-attempt', type=int, help='Reference only: render block 1 of a full manifest with this attempt index')
    parser.add_argument('--reuse-opening', type=Path, help='Bulk only: selected reference generation.json')
    args = parser.parse_args()
    rule = args.rule.expanduser()
    if rule.resolve() != DEFAULT_RULE.resolve():
        custom = json.loads(rule.read_text())
        if custom.get('schema') != 'creator_fixed_voice_reference_v1' and binding(rule)['sha256'] != binding(DEFAULT_RULE)['sha256']:
            raise ValueError('Expected an independent creator rule or an exact copy of the fixed rule')
    check = verify(args.source_manifest, rule, args.phase, args.smoke_review)
    if not check['passed']:
        raise ValueError(check['failures'])
    source = json.loads(args.source_manifest.read_text())
    runtime = json.loads(args.runtime.read_text())
    cfg = source['generation_config']
    if not source.get('generation_profile'):
        raise ValueError('Bind an immutable generation_profile before synthesis')
    if cfg.get('backend') != 'ane_coreml' or cfg.get('runtime_version') != runtime['runtime_version']:
        raise ValueError('Source profile and ANE runtime disagree')
    if metadata.version('voxcpmane2') != runtime['runtime_version']:
        raise ValueError('Installed ANE version differs from pinned runtime')
    plan = generation_plan(source, args.phase, args.opening_attempt)
    opening = reviewed_opening(args.reuse_opening, check, plan, args.runtime) if args.reuse_opening else None
    policy = source['seed_policy']
    import fcntl
    tokenizer = Path(runtime['tokenizer']).expanduser()
    if hashlib.sha256(tokenizer.read_bytes()).hexdigest() != runtime['tokenizer_sha256']:
        raise ValueError('Tokenizer binding changed')
    cache = Path(runtime['cache_root']).expanduser()
    for env, name in [('HF_HOME','hf'), ('XDG_CACHE_HOME','xdg'), ('TMPDIR','tmp')]:
        p = cache/name
        p.mkdir(parents=True, exist_ok=True)
        os.environ[env] = str(p)
    os.environ['HF_HUB_OFFLINE'] = '1'
    os.environ['TOKENIZERS_PARALLELISM'] = 'false'
    args.output_dir.mkdir(parents=True, exist_ok=False)
    if opening:
        # Preserve a complete, sequential batch for older downstream assemblers.
        import shutil
        dest = args.output_dir / '001.wav'
        with Path(opening['audio']['path']).open('rb') as src, dest.open('xb') as out:
            shutil.copyfileobj(src, out)
        if binding(dest)['sha256'] != opening['audio']['sha256']:
            raise ValueError('Opening changed while staging the batch')
        opening = {**opening, 'approved_source': opening['audio'], 'audio': binding(dest)}
    report = {'status':'generating', 'release_ready':False, 'preflight':check,
              'runtime':binding(args.runtime), 'samples':[opening] if opening else []}

    def save():
        (args.output_dir/'generation.json').write_text(json.dumps(report, ensure_ascii=False, indent=2)+'\n')

    if opening and len(plan) == 1:
        report['status'] = 'generated_awaiting_qa'
        save()
        return
    lock_path = Path(runtime['lock_path']).expanduser()
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    with lock_path.open('a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        import numpy as np
        import soundfile as sf
        from tokenizers import Tokenizer
        from voxcpmane.generator import VoxCPM2Generator
        started = time.monotonic()
        model_dir = Path(runtime['model_dir']).expanduser()
        size = runtime['prefill_chunk_size']
        model = VoxCPM2Generator(model_dir,
            base_lm_model_path=model_dir/'base_lm_multifunction.mlmodelc',
            residual_lm_model_path=model_dir/'residual_lm_fused_multifunction.mlmodelc',
            lm_prefill_chunk_size=size, lm_restrict_to_preload=True,
            lm_preload_chunk_sizes=[size])
        # Mirrors the pinned runtime's preload_tokenizer without network access.
        model._tokenizer = Tokenizer.from_file(str(tokenizer))
        model._unk_token_id = model._tokenizer.token_to_id('<unk>')
        model._multichar_chinese_tokens = {t for t in model._tokenizer.get_vocab()
            if len(t) >= 2 and all('\u4e00' <= c <= '\u9fff' for c in t)}
        report['load_seconds'] = time.monotonic()-started
        save()
        for n, (text, index, attempt) in enumerate(plan, 1):
            if n == 1 and opening:
                continue
            seed = policy['base'] + policy['block_stride']*index + attempt
            events = []
            def on_metric(event, value):
                if event != 'ar_loop':
                    events.append({'event':event, **value})
            started = time.monotonic()
            try:
                chunks = list(model.generate_streaming(target_text=text,
                    prompt_text=cfg['prompt_text'],
                    prompt_wav_path=str(Path(cfg['prompt_wav_path']).expanduser()),
                    reference_wav_path=str(Path(cfg['reference_wav_path']).expanduser()),
                    inference_timesteps=cfg['inference_timesteps'], cfg_value=cfg['cfg_value'],
                    seed=seed, max_len=cfg['max_len'], metrics_callback=on_metric))
                audio = np.concatenate(chunks).astype(np.float32)
                elapsed = time.monotonic()-started
                if not len(audio) or not np.isfinite(audio).all():
                    raise ValueError('Empty/nonfinite audio')
                dest = args.output_dir/f'{n:03d}.wav'
                sf.write(dest, audio, 48000, subtype='FLOAT')
                report['samples'].append({'block_index':index,'attempt_index':attempt,'seed':seed,
                    'text':text,'audio':binding(dest),'generation_seconds':elapsed,
                    'audio_seconds':len(audio)/48000,'events':events})
                final = next(e for e in reversed(events) if e['event']=='final')
                if final['status'] != 'completed':
                    raise ValueError(f'Incomplete generation: {final["status"]}')
                save()
                print(f'Generated {n}/{len(plan)}: {dest}', flush=True)
            except Exception as exc:
                report.update(status='repair_required', error=str(exc))
                save()
                raise
        report['status'] = 'generated_awaiting_qa'
        save()


if __name__ == '__main__':
    main()
