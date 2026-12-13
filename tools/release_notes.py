#!/usr/bin/env python3
"""Assemble per-PR player notes for development packages and stable releases."""
from pathlib import Path
import re

SEPARATOR = '-' * 99 + '\n'
NOTES = Path('changelog/unreleased')
CATEGORIES = (
    'Major Features', 'Features', 'Minor Features', 'Graphics', 'Sounds', 'Optimizations',
    'Balancing', 'Combat', 'Circuit Network', 'Changes', 'Bugfixes', 'Modding', 'Scripting',
    'Gui', 'Info',
)


def released_history(root, changelog='changelog.txt'):
    history = (root / changelog).read_text(encoding='utf-8')
    if history.startswith(SEPARATOR + 'Version: Unreleased\n'):
        raise ValueError('Move Unreleased notes to changelog/unreleased/<name>.txt')
    return history


def note_files(root, notes=None):
    directory = root / (NOTES if notes is None else notes)
    if directory.parent.is_symlink() or directory.is_symlink():
        raise ValueError(f'{NOTES} must be a directory of regular files')
    if not directory.exists():
        return []
    if not directory.is_dir():
        raise ValueError(f'{NOTES} must be a directory')
    files = []
    for path in sorted(directory.iterdir()):
        # Placeholders keep the empty folder in git. They are not player notes.
        if path.name in {'README.md', '.gitkeep'}:
            continue
        if path.is_symlink() or not path.is_file() or path.suffix != '.txt':
            raise ValueError(f'{path}: expected a regular .txt file in {NOTES}')
        files.append(path)
    return files


def collect_notes(files):
    grouped = {}
    for path in files:
        text = path.read_text(encoding='utf-8')
        if not text.endswith('\n'):
            raise ValueError(f'{path}: expected a note ending with a newline')
        category, has_entry = None, False
        for number, line in enumerate(text.splitlines(), 1):
            if '\t' in line or line != line.rstrip():
                raise ValueError(f'{path}:{number}: tabs or trailing whitespace')
            if not line:
                continue
            if re.fullmatch(r'  \S.*:', line):
                if category is not None and not has_entry:
                    raise ValueError(f'{path}:{number}: category {category} needs an entry')
                category, has_entry = line[2:-1], False
            elif category and (line.startswith('    - ') or (has_entry and line.startswith('      '))):
                grouped.setdefault(category, []).append(line)
                has_entry = True
            else:
                raise ValueError(f'{path}:{number}: expected a category or player note entry')
        if not has_entry:
            raise ValueError(f'{path}: expected an entry in the final category')
    order = [name for name in CATEGORIES if name in grouped] + sorted(grouped.keys() - set(CATEGORIES))
    return ''.join(f'  {name}:\n' + '\n'.join(grouped[name]) + '\n' for name in order)


def next_patch(version):
    major, minor, patch = map(int, version.split('.'))
    if patch >= 65535:
        raise ValueError('Upcoming patch would exceed Factorio version limits')
    return f'{major}.{minor}.{patch + 1}'


def render(history, version, notes, *, development=True):
    header = SEPARATOR + f'Version: {version}\n'
    if development:
        header += '  Info:\n    - Development snapshot.\n'
    elif not notes:
        notes = '  Info:\n    - No player-facing changes.\n'
    return header + notes + history


# Shared with tools/release_metadata.py. Keep these aligned with Yuoki Engines'
# tools/changelog.py so the release script can stay the same command.
MAX_VERSION_COMPONENT = 65535


def version_parts(version):
    if not isinstance(version, str) or not re.fullmatch(r'(0|[1-9][0-9]{0,4})(\.(0|[1-9][0-9]{0,4})){2}', version):
        raise ValueError('Expected a three-component numeric version within Factorio limits')
    parts = tuple(int(part) for part in version.split('.'))
    if max(parts) > MAX_VERSION_COMPONENT or parts == (0, 0, 0):
        raise ValueError('Version is outside Factorio limits')
    return parts


def entries(text, label):
    """Yield the category and original lines of each entry in a fragment."""
    category = None
    lines = []
    for number, line in enumerate(text.splitlines(), 1):
        if not line:
            continue
        if line != line.rstrip() or '\t' in line:
            raise ValueError(f'{label}:{number}: tabs or trailing whitespace')
        if re.fullmatch(r'  \S.*:', line):
            if category and not lines:
                raise ValueError(f'{label}:{number}: empty category {category}')
            if lines:
                yield category, lines
            category, lines = line[2:-1], []
        elif category and re.match(r'    - \S', line):
            if lines:
                yield category, lines
            lines = [line]
        elif lines and re.match(r'      \S', line):
            lines.append(line)
        else:
            raise ValueError(f'{label}:{number}: expected a Factorio category or entry')
    if category and not lines:
        raise ValueError(f'{label}: empty category {category}')
    if not lines:
        raise ValueError(f'{label}: expected a nonempty changelog entry')
    yield category, lines


def collect(files, snapshot=False):
    grouped = {}
    origins = {}
    for path in files:
        text = path.read_text(encoding='utf-8')
        if not text.endswith('\n'):
            raise ValueError(f'{path.name}: expected a final newline')
        for category, lines in entries(text, path.name):
            # One logical entry is the bullet plus its continuation lines. Two
            # entries may share a wrapped continuation without being duplicates.
            key = (category, tuple(lines))
            if key in origins:
                label = lines[0][6:] if lines and lines[0].startswith('    - ') else lines[0]
                raise ValueError(
                    f'Duplicate changelog line in {category}: {label} '
                    f'({origins[key]} and {path.name})'
                )
            origins[key] = path.name
            grouped.setdefault(category, []).extend(lines)
    if grouped and snapshot and ('Info', ('    - Development snapshot.',)) not in origins:
        grouped.setdefault('Info', []).insert(0, '    - Development snapshot.')
    categories = [name for name in CATEGORIES if name in grouped]
    categories.extend(sorted(grouped.keys() - CATEGORIES))
    return ''.join(f'  {name}:\n' + '\n'.join(grouped[name]) + '\n' for name in categories)


def validate_latest_section(text, expected):
    text = text.replace('\r\n', '\n')
    if not text.startswith(SEPARATOR):
        raise ValueError('Changelog must begin with the Factorio 99-dash separator')
    lines = re.split(r'^-{99}\n', text[len(SEPARATOR):], maxsplit=1, flags=re.MULTILINE)[0].splitlines()
    if not lines or lines[0] != f'Version: {expected}':
        raise ValueError('Newest changelog section must match the release version')
    if any(line.startswith('Version:') for line in lines[1:]):
        raise ValueError('Newest changelog section contains another Version header; check separators')
    if not any(line.startswith('    - ') and line[6:].strip() for line in lines[1:]):
        raise ValueError('Newest changelog section must contain entries')
