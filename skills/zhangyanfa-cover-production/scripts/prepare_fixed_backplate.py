#!/usr/bin/env python3
"""Verify externally supplied Foxjiu originals against the bundled manifest.

Use a resolver-allocated covers/vNNN/sources directory. Never regenerate paper.
"""
import argparse
import hashlib
import json
from pathlib import Path


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--asset-dir', type=Path,
                        help='Authorized local directory containing source.png and three backplate PNGs. '
                             'Its own manifest is never trusted. Defaults to the installed asset directory.')
    parser.add_argument('--output-dir', type=Path)
    parser.add_argument('--check-only', action='store_true',
                        help='With output-dir, verify existing copies without writing.')
    args = parser.parse_args()
    package = Path(__file__).resolve().parents[1] / 'assets/foxjiu-fixed-backplate-v1'
    manifest_path = package / 'manifest.json'
    manifest_bytes = manifest_path.read_bytes()
    manifest = json.loads(manifest_bytes)
    source_dir = args.asset_dir.expanduser() if args.asset_dir else package
    assets = [manifest['source'], *manifest['variants'].values()]
    for asset in assets:
        src = source_dir / asset['file']
        if not src.is_file() or digest(src) != asset['sha256']:
            parser.exit(1, f'FAIL: missing or SHA-mismatched Foxjiu asset: {src}. '
                           'Supply authorized original files with --asset-dir.\n')
    if args.output_dir:
        if args.output_dir.exists() and not args.output_dir.is_dir():
            parser.exit(1, f'FAIL: not a directory: {args.output_dir}\n')
        # Preflight all paths before copying. Never overwrite a divergent file.
        for asset in manifest['variants'].values():
            dst = args.output_dir / asset['file']
            if dst.is_symlink() or (dst.exists() and
                    (not dst.is_file() or digest(dst) != asset['sha256'])):
                parser.exit(1, f'FAIL: existing destination differs: {dst}\n')
            if args.check_only and not dst.is_file():
                parser.exit(1, f'FAIL: missing frozen backplate: {dst}\n')
        receipt = args.output_dir / 'fixed_backplate_manifest.json'
        if receipt.is_symlink() or (receipt.exists() and
                (not receipt.is_file() or receipt.read_bytes() != manifest_bytes)):
            parser.exit(1, f'FAIL: existing manifest differs: {receipt}\n')
        if args.check_only and not receipt.is_file():
            parser.exit(1, f'FAIL: missing fixed backplate manifest: {receipt}\n')
        if not args.check_only:
            args.output_dir.mkdir(parents=True, exist_ok=True)
            for asset in manifest['variants'].values():
                dst = args.output_dir / asset['file']
                if not dst.exists():
                    content = (source_dir / asset['file']).read_bytes()
                    if hashlib.sha256(content).hexdigest() != asset['sha256']:
                        parser.exit(1, f'FAIL: asset changed during copy: {dst.name}\n')
                    with dst.open('xb') as stream:
                        stream.write(content)
            if not receipt.exists():
                with receipt.open('xb') as stream:
                    stream.write(manifest_bytes)
    print(json.dumps({'status': 'PASS', 'backplate_id': manifest['id'],
                      'checked': 'package and project copies' if args.output_dir else 'package',
                      'asset_origin': 'external' if args.asset_dir else 'installed',
                      'visual_composite_audited': False}, ensure_ascii=False))


if __name__ == '__main__':
    main()
