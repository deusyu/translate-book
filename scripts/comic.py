#!/usr/bin/env python3
"""Import comic pages, then validate the vision agents' dialogue and build an offline reader."""
import argparse
import hashlib
import json
import os
import re
import stat
import sys
import tempfile
from pathlib import Path

if os.name == "nt":
    sys.exit("translate-book runs on macOS and Linux only. "
             "On Windows, run it in WSL (Windows Subsystem for Linux).")

import comic_input
import convert
import merge_and_build as books
from comic_reader import render
from figure_overlay import DOWNLOAD_BUDGET

REQUEST = 'translate-book-request.json'


def _read(path, limit):
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, 'rb') as stream:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            raise ValueError(f'Not a regular file: {path}')
        data = stream.read(limit+1)
    if len(data) > limit:
        raise ValueError(f'File too large: {path}')
    return data


def _json(path, limit=256*1024):
    obj = json.loads(_read(path, limit).decode('utf-8-sig'), object_pairs_hook=convert._reject_duplicate_keys)
    if not isinstance(obj, dict):
        raise ValueError(f'Expected a JSON object in {path}')
    return obj


def prepare(request):
    if set(request) - {'input', 'target_lang', 'temp_root'}:
        raise ValueError('Comic requests accept only input, target_lang and temp_root')
    source = Path(convert._request_text(request, 'input', required=True)).expanduser()
    target = convert.normalize_target_lang(convert._request_text(request, 'target_lang') or 'zh')
    location = convert._request_text(request, 'temp_root')
    parent = Path(convert.validate_temp_root(location)) if location else Path('.')
    if source.is_dir() and (source.resolve() == parent.resolve() or source.resolve() in parent.resolve().parents):
        raise ValueError('Use a working directory outside the source image directory')
    parent.mkdir(parents=True, exist_ok=True)
    # Only files have an extension. Keep "Chapter 1.5" whole for a folder.
    title = source.name if source.is_dir() else source.stem
    stem = convert.safe_temp_stem(title)
    with tempfile.TemporaryDirectory(dir=parent, prefix='.comic-') as tmp:
        stage = Path(tmp) / 'work'
        stage.mkdir(mode=0o700)
        pages = comic_input.prepare(source, stage)
        (stage / 'dialogue').mkdir()
        for n, item in enumerate(pages, 1):
            item['sidecar'] = f'dialogue/{n:04}.json'
        plan = dict(version=1, target_lang=target, title=title or 'Comic', pages=pages)
        (stage / 'comic.json').write_text(json.dumps(plan, ensure_ascii=False, indent=2), encoding='utf-8')
        number = 1
        while True:
            suffix = '' if number == 1 else f'-{number}'
            root = parent / f'{stem}_comic{suffix}_temp'
            if not os.path.lexists(root):
                try:
                    stage.rename(root)
                    break
                except OSError:
                    if not os.path.lexists(root):
                        raise
            number += 1
    return dict(temp_dir=str(root), **plan)


def _text(value):
    if not isinstance(value, str) or not value.strip() or len(value) > 4000 or '\0' in value:
        raise ValueError('Expected nonempty text of at most 4000 characters')
    return value.strip()


def dialogue(side, item):
    """Keep the model's reading order and repeated bubbles. Unlocated lines still get a row."""
    if side.get('sha256') != item['sha256']:
        raise ValueError('Dialogue belongs to a different image')
    fields = {'sha256', 'blocks', 'translations', 'boxes', 'vertical', 'bubbles', 'keep',
              'unreadable', 'title', 'credit'}
    if set(side) - fields:
        raise ValueError(f'Unknown dialogue fields: {sorted(set(side)-fields)}')
    for field in ('blocks', 'translations', 'boxes', 'unreadable'):
        rows = side.get(field, [] if field == 'unreadable' else None)
        if not isinstance(rows, list) or len(rows) > (512 if field == 'boxes' else 256):
            raise ValueError(f'Missing, invalid or excessive {field}')
    blocks, translations = side['blocks'], side['translations']
    if len(blocks) != len(translations):
        raise ValueError('Every block needs exactly one translation')
    entries = [dict(source=_text(src), translation=_text(dst), boxes=[], vertical=False,
                    bubble=False, keep=False) for src, dst in zip(blocks, translations)]
    for key, prop in [('vertical', 'vertical'), ('bubbles', 'bubble'), ('keep', 'keep')]:
        ids = side.get(key, [])
        if not isinstance(ids, list) or any(type(i) is not int or not 1 <= i <= len(entries) for i in ids):
            raise ValueError(f'Invalid {key} block numbers')
        for i in ids:
            entries[i-1][prop] = True
    for box in side['boxes']:
        if not isinstance(box, list) or len(box) != 6 or any(type(v) is not int for v in box):
            raise ValueError('A box needs six integers')
        i, l, t, r, b, em = box
        if not (1 <= i <= len(entries) and 0 <= l < r <= item['width'] and 0 <= t < b <= item['height']
                and 1 <= em <= max(b-t, r-l)):
            raise ValueError(f'Out-of-bounds location: {box}')
        entries[i-1]['boxes'].append(box[1:])
    return dict(entries=entries, title=_text(side.get('title', item['source_name'])),
                credit=_text(side['credit']) if 'credit' in side else '',
                unreadable=[_text(line) for line in side.get('unreadable', [])])


def build(root):
    if any(p.is_symlink() or not p.is_dir() for p in (root, root/'images', root/'dialogue')):
        raise ValueError('Use the original comic work directory')
    manifest = _json(root / 'comic.json', 12*1024*1024)
    pages = manifest.get('pages')
    if (type(manifest.get('version')) is not int or manifest['version'] != 1
            or not isinstance(pages, list) or not 1 <= len(pages) <= comic_input.MAX_ENTRIES):
        raise ValueError('Invalid comic manifest')
    target = convert.normalize_target_lang(_text(manifest.get('target_lang')))
    total = pixels = 0
    for n, item in enumerate(pages, 1):
        if (not isinstance(item, dict) or item.get('sidecar') != f'dialogue/{n:04}.json'
                or not isinstance(item.get('file'), str)
                or not re.fullmatch(rf'images/{n:04}\.(?:png|webp|jpe?g)', item['file'])):
            raise ValueError(f'Unexpected paths for comic page {n}')
        if any(type(item.get(k)) is not int or item[k] <= 0 for k in ('width', 'height')):
            raise ValueError(f'Invalid dimensions for comic page {n}')
        _text(item.get('source_name'))
        if not re.fullmatch('[0-9a-f]{64}', _text(item.get('sha256'))):
            raise ValueError(f'Invalid hash for comic page {n}')
        path = root / item['file']
        total += path.lstat().st_size
        if total > comic_input.MAX_TOTAL_BYTES:
            raise ValueError('Comic exceeds the total byte limit')
        try:
            item['dialogue'] = dialogue(_json(root / item['sidecar']), item)
        except (ValueError, OSError, KeyError) as exc:
            raise ValueError(f"Check {item['sidecar']}: {exc}") from exc

    def verified():
        nonlocal pixels
        for item in pages:
            path = root / item['file']
            data = _read(path, comic_input.MAX_BYTES)
            if hashlib.sha256(data).hexdigest() != item.get('sha256'):
                raise ValueError(f'Image changed after recognition: {path}')
            w, h = comic_input.image_size(data, path.suffix)
            pixels += w*h
            if (w, h) != (item['width'], item['height']) or pixels > comic_input.MAX_TOTAL_PIXELS:
                raise ValueError(f'Wrong or excessive image dimensions: {path}')
            yield item, data

    page = render(_text(manifest.get('title')), target, verified(), total <= DOWNLOAD_BUDGET)
    output = root / 'book.html'
    recorded = books._read_outputs_record(root)
    if os.path.lexists(output) and ('book.html' not in recorded or
                                    books._identity_at(output) != recorded['book.html']):
        raise ValueError('Keep the edited book.html. Build in a fresh work directory.')
    # The export keeps this file's mode. Create it with the usual permissions,
    # not the private ones of mkstemp, so that others can open a shared copy.
    with tempfile.TemporaryDirectory(dir=root, prefix='.comic-') as tmp:
        staged = Path(tmp) / 'book.html'
        staged.write_bytes(page.encode('utf-8'))
        os.replace(staged, output)
    books._record_outputs(root, 'book.html')
    edition = books.export_folder(root, None, {})
    return dict(reader=str(edition / 'book.html'), pages=len(pages),
                entries=sum(len(item['dialogue']['entries']) for item in pages))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest='command', required=True)
    commands.add_parser('prepare')
    commands.add_parser('build').add_argument('work', type=Path)
    args = parser.parse_args()
    try:
        if args.command == 'prepare':
            plan = prepare(_json(Path(REQUEST)))
            result = dict(temp_dir=plan['temp_dir'], page_count=len(plan['pages']), manifest='comic.json')
        else:
            result = build(args.work)
    except (ValueError, OSError, RecursionError, KeyError) as exc:
        sys.exit(f'Comic: {exc}')
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()
