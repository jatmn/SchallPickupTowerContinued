#!/usr/bin/env python3
"""Build a reproducible, installable ZIP from tracked mod files."""
import argparse
import hashlib
import json
from pathlib import Path
import subprocess
import zipfile

from release_notes import collect_notes, next_patch, note_files, released_history, render

ROOT = Path(__file__).resolve().parents[1]


def development_files(info, history, notes):
    """Preview pending notes under the next patch without modifying the checkout."""
    if not notes:
        return {}
    info = {key: value for key, value in info.items() if key != 'date'}
    info['version'] = next_patch(info['version'])
    return {
        'info.json': (json.dumps(info, indent=2, ensure_ascii=False) + '\n').encode(),
        'changelog.txt': render(history, info['version'], notes).encode(),
    }


def pack(root, output):
    info = json.loads((root / 'info.json').read_text())
    overrides = development_files(info, released_history(root), collect_notes(note_files(root)))
    if overrides:
        info = json.loads(overrides['info.json'])
    name = f'{info["name"]}_{info["version"]}'
    target = output / (name + '.zip')
    tracked = subprocess.check_output(['git', 'ls-files', '-z', '--', '*.lua', 'info.json',
                                       'changelog.txt', 'license.txt', 'thumbnail.png', 'graphics', 'locale',
                                       ':!tests', ':!tools', ':!docs', ':!.github'], cwd=root)
    with zipfile.ZipFile(target, 'w', compression=zipfile.ZIP_DEFLATED) as archive:
        for path in sorted(filter(None, tracked.decode().split('\0'))):
            source = root / path
            if source.is_symlink() or not source.is_file():
                raise ValueError(f'Expected regular mod file: {path}')
            entry = zipfile.ZipInfo(f'{name}/{path}')
            entry.compress_type = zipfile.ZIP_DEFLATED
            entry.create_system = 3
            entry.external_attr = 0o644 << 16
            archive.writestr(entry, overrides.get(path, source.read_bytes()), compresslevel=9)
    checksum = hashlib.sha256(target.read_bytes()).hexdigest()
    (output / 'SHA256SUMS').write_text(f'{checksum}  {target.name}\n')
    print(target)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, default=ROOT / 'build/dist')
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    pack(ROOT, args.output)
