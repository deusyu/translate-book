#!/usr/bin/env python3
"""
figure_text.py - Translate the text inside figures through the normal chunk flow.

A vision-capable sub-agent transcribes the text it can see in a figure into a
sidecar file. `inject` writes that text into the chunk right after the figure
as a pandoc fenced div, so the regular translation pass, the glossary and
run_state cover it like any other text. Image files are only ever read.

  plan <temp_dir>      JSON list of the referenced images that still need recognition
  plan <temp_dir> --overlay  Also list cached transcriptions that still need positions
  validate <temp_dir>  Check every sidecar under <temp_dir>/figure_text/
  inject <temp_dir>    Insert or refresh the figure-text blocks in chunk*.md

Sidecar <temp_dir>/figure_text/<SHA-256 of the image file>.json:

  {"version": 1, "sha256": "<same hash>", "kind": "diagram", "blocks": ["Client", "Load balancer"]}

Blocks hold the text as it appears in the image, untranslated. Only kinds in
RENDERED_KINDS are injected. SVG images need no sidecar: the text of their
<text> elements is used unless a sidecar exists for them.

For the optional overlay, boxes is a list of [block, left, top, right, bottom,
line_height] in original image pixels, measured from the top left. Block numbers
start at one. Right and bottom are exclusive. Multiple boxes may refer to one
block. An empty list records an attempt that found no reliable positions.

Sidecars stay out of images/ because merge_and_build.py rebuilds the ebook
formats whenever a file there is newer than they are.
"""

import argparse
import hashlib
import json
import os
import re
import shutil
import struct
import sys
import xml.etree.ElementTree as ET
from collections import Counter
from pathlib import Path
from urllib.parse import quote, unquote

from calibre_runner import _pandoc_path
from markdown_code import _CODE_SPAN, code_blocks, code_lines
from manifest import file_hash, list_chunk_files, load_manifest, save_manifest

if os.name == "nt":
    sys.exit("translate-book runs on macOS and Linux only. "
             "On Windows, run it in WSL (Windows Subsystem for Linux).")


SIDECAR_VERSION = 1
SIDECAR_DIR = "figure_text"
RENDERED_KINDS = ("diagram", "chart", "screenshot", "table", "text")
KINDS = RENDERED_KINDS + ("photo", "decorative", "formula", "code", "other")
MAX_BLOCKS = 100
MAX_BOXES = 200
MAX_BLOCK_CHARS = 500
MAX_TOTAL_CHARS = 4000
# Image formats that vision-capable runtimes commonly accept as input.
VISION_FORMATS = ("png", "jpeg", "gif", "webp")
DEFAULT_MIN_SIDE = 48
DEFAULT_MIN_AREA = 100 * 100

_SHA256_RE = re.compile(r'^[0-9a-f]{64}$')
_MD_IMG_RE = re.compile(r'(?<!\\)!\[[^\]]*\]\(\s*(<[^>]+>|[^)\s]+)')
_HTML_IMG_RE = re.compile(r'<img\b[^>]*?\bsrc\s*=\s*(["\'])(.*?)\1', re.IGNORECASE)
_URI_SCHEME_RE = re.compile(r'^[A-Za-z][A-Za-z0-9+.-]*:')
_BLOCK_OPEN_RE = re.compile(r'^::: \{\.figure-text image="([^"]+)"\}$')
_ITEM_RE = re.compile(r'-[ \t]+(\S.*)')
_CAPTION_RE = re.compile(
    r'^[*_]{0,2}(?:figure|fig\.|figura|abbildung|abb\.|рисунок|рис\.|图|圖|図)\s*(?:[a-z][.\-])?\d',
    re.IGNORECASE,
)
_INLINE_SPECIAL_RE = re.compile(r'([\\`*_\[\]<>$~^])')
_CITATION_RE = re.compile(r'(?<!\w)@')
_LIST_MARKER_RE = re.compile(r'^(\(?)(\d+|[A-Za-z]|[IVXLCDMivxlcdm]+)([.)])(?=\s|$)')
_JPEG_SOF_MARKERS = {0xC0, 0xC1, 0xC2, 0xC3, 0xC5, 0xC6, 0xC7, 0xC9, 0xCA, 0xCB, 0xCD, 0xCE, 0xCF}
_SODIPODI_ROLE = '{http://sodipodi.sourceforge.net/DTD/sodipodi-0.dtd}role'


# =============================================================================
# Image files
# =============================================================================

def image_info(data):
    """Return (format, width, height) read from the file header.

    format is None when unrecognized; width and height are None when the
    header cannot be read.
    """
    if data.startswith(b'\x89PNG\r\n\x1a\n') and data[12:16] == b'IHDR' and len(data) >= 24:
        return ('png',) + struct.unpack('>II', data[16:24])
    if data[:6] in (b'GIF87a', b'GIF89a') and len(data) >= 10:
        return ('gif',) + struct.unpack('<HH', data[6:10])
    if data[:4] == b'RIFF' and data[8:12] == b'WEBP':
        return ('webp',) + _webp_size(data)
    if data.startswith(b'\xff\xd8'):
        return ('jpeg',) + _jpeg_size(data)
    head = data[:4096]
    if head.lstrip(b'\xef\xbb\xbf \t\r\n')[:1] == b'<' and b'<svg' in head:
        return 'svg', None, None
    return None, None, None


def _webp_size(data):
    chunk = data[12:16]
    if chunk == b'VP8 ' and len(data) >= 30:
        width, height = struct.unpack('<HH', data[26:30])
        return width & 0x3FFF, height & 0x3FFF
    if chunk == b'VP8L' and len(data) >= 25:
        bits = int.from_bytes(data[21:25], 'little')
        return (bits & 0x3FFF) + 1, ((bits >> 14) & 0x3FFF) + 1
    if chunk == b'VP8X' and len(data) >= 30:
        return int.from_bytes(data[24:27], 'little') + 1, int.from_bytes(data[27:30], 'little') + 1
    return None, None


def _jpeg_size(data):
    i = 2
    while i + 4 <= len(data):
        if data[i] != 0xFF:
            break
        marker = data[i + 1]
        if marker == 0xFF:
            i += 1
            continue
        if marker == 0x01 or 0xD0 <= marker <= 0xD9:
            i += 2
            continue
        if marker in _JPEG_SOF_MARKERS and i + 9 <= len(data):
            height, width = struct.unpack('>HH', data[i + 5:i + 9])
            return width, height
        i += 2 + struct.unpack('>H', data[i + 2:i + 4])[0]
    return None, None


def _local_name(tag):
    return tag.rsplit('}', 1)[-1] if isinstance(tag, str) else ''


def svg_text_blocks(data):
    """Return the text of each <text> element of an SVG file, in document order."""
    if b'<!ENTITY' in data:
        return []
    try:
        root = ET.fromstring(data)
    except (ET.ParseError, LookupError, ValueError):
        return []
    blocks = []
    for elem in root.iter():
        if _local_name(elem.tag) == 'text':
            text = _svg_element_text(elem)
            if text:
                blocks.append(text)
    return blocks


def _svg_element_text(elem):
    # A <tspan> that starts a new line (Inkscape line, new y, or a dy shift)
    # begins a new word; tspans on the same line are kerning runs of one word.
    parts = [elem.text or '']
    line_y = elem.get('y')
    for child in elem:
        if _local_name(child.tag) == 'tspan':
            y = child.get('y')
            if (child.get(_SODIPODI_ROLE) == 'line' or child.get('dy') not in (None, '', '0')
                    or (y is not None and y != line_y)):
                parts.append(' ')
            if y is not None:
                line_y = y
        parts.append(''.join(child.itertext()))
        parts.append(child.tail or '')
    return ' '.join(''.join(parts).split())


# =============================================================================
# Sidecars
# =============================================================================

def check_sidecar(data, sha256):
    """Return (sidecar, None) when data is a valid sidecar for sha256, else (None, reason)."""
    if not _SHA256_RE.fullmatch(sha256):
        return None, "file name must be the image's SHA-256 (64 lowercase hex digits)"
    if not isinstance(data, dict):
        return None, "top level must be a JSON object"
    if type(data.get("version")) is not int or data["version"] != SIDECAR_VERSION:
        return None, f"version must be {SIDECAR_VERSION}"
    if data.get("sha256") != sha256:
        return None, "sha256 must match the file name"
    if data.get("kind") not in KINDS:
        return None, f"kind must be one of: {', '.join(KINDS)}"
    blocks = data.get("blocks")
    if not isinstance(blocks, list) or not all(isinstance(b, str) for b in blocks):
        return None, "blocks must be a list of strings"
    if len(blocks) > MAX_BLOCKS:
        return None, f"{len(blocks)} blocks; at most {MAX_BLOCKS} allowed"
    for n, block in enumerate(blocks, 1):
        if not block.strip() or '\0' in block or re.search(r'[\ud800-\udfff]', block):
            return None, f"block {n} must be nonempty UTF-8 text without NUL characters"
        if len(block) > MAX_BLOCK_CHARS:
            return None, f"block {n} has {len(block)} characters; at most {MAX_BLOCK_CHARS} allowed"
    total = sum(len(b) for b in blocks)
    if total > MAX_TOTAL_CHARS:
        return None, f"blocks have {total} characters in total; at most {MAX_TOTAL_CHARS} allowed"
    return data, None


def _valid_boxes(sidecar, size):
    """Optional geometry can never invalidate the transcription."""
    boxes = sidecar.get("boxes")
    if not isinstance(boxes, list) or len(boxes) > MAX_BOXES:
        return
    width, height = size
    if not width or not height:
        return
    for box in boxes:
        if not isinstance(box, list) or len(box) != 6 or any(type(n) is not int for n in box):
            continue
        index, left, top, right, bottom, em = box
        if (1 <= index <= len(sidecar["blocks"]) and 0 <= left < right <= width
                and 0 <= top < bottom <= height and 0 < em <= bottom - top):
            yield box


def overlay_boxes(sidecar, size):
    """Map raw block numbers to the deduplicated labels in the figure table."""
    if sidecar["kind"] not in RENDERED_KINDS:
        return []
    blocks = sidecar["blocks"]
    indices = {text: i for i, text in enumerate(_renderable(blocks), 1)}
    result = []
    for index, *bounds in _valid_boxes(sidecar, size):
        text = ' '.join(blocks[index - 1].split())
        if text in indices:
            result.append([indices[text], *bounds])
    return result


def _regular_sidecar(path):
    return not path.is_symlink() and path.is_file() and path.stat().st_nlink == 1


def load_sidecar(path):
    """Return (sidecar, None) for a valid sidecar file, else (None, reason)."""
    path = Path(path)
    if not _regular_sidecar(path):
        return None, "sidecar must be a regular file, not a link"
    try:
        with open(path, 'r', encoding='utf-8') as f:
            data = json.load(f)
    except (OSError, UnicodeDecodeError, ValueError) as e:
        return None, f"cannot read JSON: {e}"
    return check_sidecar(data, path.stem)


def _sidecar_rel(sha256):
    return f"{SIDECAR_DIR}/{sha256}.json"


def _sidecar_dir(temp_dir):
    directory = Path(temp_dir) / SIDECAR_DIR
    if directory.is_symlink() or directory.exists() and not directory.is_dir():
        raise ValueError(f"{directory} must be a directory, not a link or file")
    return directory


# =============================================================================
# Image references in chunks
# =============================================================================

def _chunk_files(temp_dir):
    # Filter occurrences before deduplicating images. A cover image can also
    # appear in a translated chapter and still needs recognition there.
    names = list_chunk_files(temp_dir)
    manifest = load_manifest(temp_dir)
    if manifest:
        preserved = manifest.get("preservation", {}).get("chunks", {})
        selected = {chunk["source_file"] for chunk in manifest["chunks"] if chunk["id"] not in preserved}
        names = [name for name in names if name in selected]
    return [Path(temp_dir) / name for name in names]


def _line_image_refs(line, markdown=True):
    if '![' not in line and '<' not in line:
        return []
    if markdown:
        line = _CODE_SPAN.sub(' ', line)
        line = re.sub(r'<!--.*?-->|<(script|style|textarea)\b[^>]*>.*?</\1\s*>', ' ', line, flags=re.I)
    found = [(m.start(), m.group(1)) for m in _MD_IMG_RE.finditer(line)] if markdown else []
    found += [(m.start(), m.group(2)) for m in _HTML_IMG_RE.finditer(line)]
    return [ref for _, ref in sorted(found)]


def _code_and_html(lines):
    """Return the lines of fenced code, and the block of raw HTML each other line is in, if any."""
    code, html = set(), {}
    for block in code_blocks(lines, fenced_only=True, with_html=True):
        if block.html:
            html.update(dict.fromkeys(range(block.start, block.stop), block))
        elif not block.is_text:
            code.update(range(block.start, block.stop))
    return code, html


def _image_lines(lines, ranges=None):
    """Yield (index, refs) for each line that shows images. In raw HTML Markdown
    is literal text, and only <pre> can hold an <img>."""
    code, html = ranges or _code_and_html(lines)
    for i, line in enumerate(lines):
        if i in code:
            continue
        markdown = True
        if i in html:
            block = html[i]
            if block.html == '--':
                line = (line[:line.rfind('<!--')] if i == block.start
                        else line.split('-->', 1)[1] if i == block.stop - 1 else '')
            elif not (i == block.start and block.text_before or i == block.stop - 1 and block.text_after):
                line, markdown = line if block.html == 'pre' else '', False
        refs = _line_image_refs(line, markdown)
        if refs:
            yield i, refs


def resolve_ref(temp_dir, ref):
    """Only local, unlinked book images are eligible for recognition."""
    ref = ref.strip()
    if ref.startswith('<') and ref.endswith('>'):
        ref = ref[1:-1]
    ref = unquote(ref.split('#', 1)[0].split('?', 1)[0])
    if not ref or ref.startswith('/') or '\\' in ref or _URI_SCHEME_RE.match(ref) or re.search(r'[\x00-\x1f]', ref):
        return None
    relative = Path(ref)
    # Legacy workspaces also use SVG files next to their chunks. They are
    # parsed locally and never go to a vision model.
    local_svg = len(relative.parts) == 1 and relative.suffix.lower() == '.svg'
    if '..' in relative.parts or (relative.parts[:1] != ('images',) and not local_svg):
        return None
    full = Path(temp_dir)
    try:
        for part in relative.parts:
            full = full / part
            if full.is_symlink():
                return None
    except OSError:
        return None
    return relative.as_posix()


def _referenced_images(temp_dir, injected=None):
    """Return ({local path: [chunk names]}, {other ref: [chunk names]}) in order of first use."""
    local, other = {}, {}
    for chunk in _chunk_files(temp_dir):
        text = chunk.read_text(encoding='utf-8')
        ranges = figure_block_ranges(text)
        if injected is not None:
            for _, _, opening, _ in ranges:
                path = unquote(_BLOCK_OPEN_RE.fullmatch(opening).group(1))
                injected.setdefault(path, set()).add(chunk.name)
        # An image of HTML markup can itself contain an <img> tag. Only the
        # surrounding manuscript can supply image references on a later run.
        for _, refs in _image_lines(remove_blocks(text.split('\n'), ranges=ranges)):
            for ref in refs:
                path = resolve_ref(temp_dir, ref)
                chunks = local.setdefault(path, []) if path else other.setdefault(ref, [])
                if chunk.name not in chunks:
                    chunks.append(chunk.name)
    return local, other


def _read_image(temp_dir, path):
    full = os.path.join(temp_dir, path)
    if not os.path.isfile(full):
        return None, None
    data = Path(full).read_bytes()
    if not path.startswith('images/') and image_info(data)[0] != 'svg':
        return None, None
    return data, hashlib.sha256(data).hexdigest()


# =============================================================================
# plan / validate
# =============================================================================

def _add_by_hash(entries, sha256, path, chunks, **fields):
    entry = entries.setdefault(sha256, {"sha256": sha256, "paths": [], "chunks": [], **fields})
    entry["paths"].append(path)
    entry["chunks"].extend(c for c in chunks if c not in entry["chunks"])


def _pandoc_available():
    """Use the same executable as the build, without spawning a process during planning."""
    candidate = _pandoc_path()
    return bool(candidate and shutil.which(candidate))


def plan(temp_dir, min_side=DEFAULT_MIN_SIDE, min_area=DEFAULT_MIN_AREA, overlay=False):
    """List images referenced by chunks selected for translation. Read-only.

    queue:   raster images without a valid sidecar, for a vision sub-agent
    done:    images with a valid sidecar
    position_queue: subset of done that needs locations only (overlay mode)
    svg:     SVG images, whose text is read from the file itself
    skipped: missing, non-local, too small, or in a format vision input does not take
    unresolved_blocks: existing labels that an injection now would remove
    """
    sidecar_dir = _sidecar_dir(temp_dir)
    injected = {}
    local, other = _referenced_images(temp_dir, injected)
    queue, done, svg, skipped = {}, {}, [], []
    positions = {}
    for path, chunks in local.items():
        data, sha256 = _read_image(temp_dir, path)
        if data is None:
            skipped.append({"path": path, "reason": "missing", "chunks": chunks})
            continue
        fmt, width, height = image_info(data)
        small = width is not None and (min(width, height) < min_side or width * height < min_area)
        sidecar_rel = _sidecar_rel(sha256)
        sidecar_path = Path(temp_dir) / sidecar_rel
        # A queued sidecar is also a write destination for the agent. Never
        # suggest replacing a link, a directory or another special file.
        sidecar, error = load_sidecar(sidecar_path) if os.path.lexists(sidecar_path) else (None, None)
        if error and not _regular_sidecar(sidecar_path):
            raise ValueError(f"{sidecar_rel}: {error}")
        if sidecar:
            _add_by_hash(done, sha256, path, chunks, kind=sidecar["kind"], blocks=len(sidecar["blocks"]))
            if sidecar["kind"] in RENDERED_KINDS and _renderable(sidecar["blocks"]):
                if path in injected:
                    injected[path].difference_update(chunks)
                if (overlay and "boxes" not in sidecar and fmt in VISION_FORMATS
                        and width and height and not small):
                    _add_by_hash(positions, sha256, path, chunks, format=fmt, width=width, height=height,
                                 sidecar=sidecar_rel, blocks=sidecar["blocks"])
        elif fmt == 'svg':
            entry = {"path": path, "chunks": chunks, "blocks": len(_renderable(svg_text_blocks(data)))}
            if path in injected and entry["blocks"]:
                injected[path].difference_update(chunks)
            if error:
                entry["sidecar_error"] = error
            svg.append(entry)
        elif fmt not in VISION_FORMATS:
            skipped.append({"path": path, "reason": "unsupported_format", "chunks": chunks})
        elif small:
            skipped.append({"path": path, "reason": "small", "width": width, "height": height, "chunks": chunks})
        else:
            fields = {"format": fmt, "width": width, "height": height, "sidecar": sidecar_rel}
            if error:
                fields["sidecar_error"] = error
            _add_by_hash(queue, sha256, path, chunks, **fields)
    skipped += [{"path": ref, "reason": "not_local", "chunks": chunks} for ref, chunks in other.items()]
    return {
        "temp_dir": temp_dir,
        "sidecar_dir": str(sidecar_dir),
        "pandoc_available": _pandoc_available(),
        "unresolved_blocks": [{"path": path, "chunks": sorted(chunks)}
                              for path, chunks in injected.items() if chunks],
        "queue": list(queue.values()),
        **({"position_queue": list(positions.values())} if overlay else {}),
        "done": list(done.values()),
        "svg": svg,
        "skipped": skipped,
        "counts": {"queue": len(queue), "done": len(done), "svg": len(svg), "skipped": len(skipped)},
    }


def validate(temp_dir):
    """Check every sidecar file. Unused ones match no image the chunks reference."""
    sidecar_dir = _sidecar_dir(temp_dir)
    files = sorted(sidecar_dir.glob('*.json')) if sidecar_dir.is_dir() else []
    referenced = {}
    for path in _referenced_images(temp_dir)[0]:
        data, sha256 = _read_image(temp_dir, path)
        if sha256:
            referenced[sha256] = image_info(data)[1:]
    result = {"valid": [], "invalid": [], "unused": []}
    for path in files:
        rel = f"{SIDECAR_DIR}/{path.name}"
        sidecar, error = load_sidecar(path)
        if sidecar is None:
            result["invalid"].append({"file": rel, "error": error})
            continue
        result["valid"].append(rel)
        if path.stem not in referenced:
            result["unused"].append(rel)
        elif "boxes" in sidecar:
            boxes = sidecar["boxes"]
            accepted = sum(1 for _ in _valid_boxes(sidecar, referenced[path.stem]))
            if not isinstance(boxes, list) or accepted != len(boxes):
                result.setdefault("box_warnings", []).append({
                    "file": rel, "error": f"Invalid positions ignored. Expected at most {MAX_BOXES} in-bounds boxes."
                })
    return result


# =============================================================================
# inject
# =============================================================================

def _renderable(blocks):
    """Whitespace-collapsed, de-duplicated blocks; text without letters needs no translation."""
    items = []
    for block in blocks:
        text = ' '.join(block.split())
        if any(ch.isalpha() for ch in text) and text not in items:
            items.append(text)
    return items


def escape_markdown(text):
    """Escape text so pandoc reads it as the literal text of one list item."""
    text = _INLINE_SPECIAL_RE.sub(r'\\\1', ' '.join(text.split()))
    text = _CITATION_RE.sub(r'\\@', text)
    if text[:1] in ('#', '+', '-', ':', '|'):
        return '\\' + text
    return _LIST_MARKER_RE.sub(
        lambda m: ('\\(' if m.group(1) else '') + m.group(2) + '\\' + m.group(3), text, count=1
    )


def render_block(path, blocks):
    """Return the fenced-div lines for one image, or None when nothing is worth showing."""
    items = _renderable(blocks)
    if not items:
        return None
    return [f'::: {{.figure-text image="{quote(path)}"}}'] + [f'- {escape_markdown(t)}' for t in items] + [':::']


def figure_block_ranges(text):
    """Return (start, stop, opening, items) for each injected block in order.

    Indices refer to text.split('\n'), with stop exclusive. Items keep their
    Markdown escapes but not the list marker. Never consume a code example or
    guess how far to remove text when a block is malformed.
    """
    if '.figure-text' not in text:
        return []
    lines = text.split('\n')
    code = code_lines(lines)
    blocks = []
    start = None
    for i, line in enumerate(lines):
        stripped = line.strip()
        if i not in code and _BLOCK_OPEN_RE.fullmatch(stripped):
            if start is not None:
                break
            start, opening, items, malformed = i, stripped, [], False
        elif start is not None:
            if i not in code and stripped == ':::':
                if malformed or not items:
                    raise ValueError(f"{opening} at line {start + 1}: expected one nonempty '- ' item "
                                     "per line of figure text")
                blocks.append((start, i + 1, opening, items))
                start = None
            elif stripped:
                match = _ITEM_RE.fullmatch(stripped)
                if i in code or not match:
                    malformed = True
                else:
                    items.append(match.group(1))
    if start is not None:
        raise ValueError(f"blocks without a closing ::: line: 1 (at line {start + 1})")
    return blocks


def figure_blocks(text):
    """Ordered (opening line, escaped list items) pairs, including repeats."""
    return [(opening, items) for _, _, opening, items in figure_block_ranges(text)]


def figure_text_error(source, output):
    """One structural check for recording, resuming and merging a translation."""
    try:
        expected = figure_blocks(source)
        actual = figure_blocks(output)
    except ValueError as error:
        return str(error)
    if not expected and not actual:
        return None
    before = Counter(line for line, _ in expected)
    after = Counter(line for line, _ in actual)
    if before != after:
        return (f"missing opening lines (count): {sorted((before - after).items()) or 'none'}\n"
                f"  extra   opening lines (count): {sorted((after - before).items()) or 'none'}")
    for (line, items), (translated, labels) in zip(expected, actual):
        if line != translated:
            return f"figure-text blocks out of order, expected {line}"
        if len(items) != len(labels):
            return f"{line} expected {len(items)} items, found {len(labels)}"
    return None


def remove_blocks(lines, *, ranges=None):
    """Drop injected figure-text blocks and the blank line inserted before each."""
    if ranges is None:
        ranges = figure_block_ranges('\n'.join(lines))
    if not ranges:
        return lines
    out = []
    pos = 0
    for start, stop, _, _ in ranges:
        end = start - 1 if start > pos and not lines[start - 1] else start
        out.extend(lines[pos:end])
        pos = stop
    out.extend(lines[pos:])
    return out


def without_figure_blocks(text):
    """The original Markdown outside injected labels. Malformed blocks raise ValueError."""
    if '.figure-text' not in text:
        return text
    return '\n'.join(remove_blocks(text.split('\n')))


def _run_end(lines, i, code, html):
    while True:
        if i in html:
            i = html[i].stop - 1
        if i + 1 >= len(lines) or not lines[i + 1].strip() or i + 1 in code:
            return i
        i += 1


def _anchor(lines, i, code, html):
    """Index of the line the figure text for line i goes after: the end of the
    image's block, or of a "Figure N" caption right below it."""
    end = _run_end(lines, i, code, html)
    nxt = end + 1
    while nxt < len(lines) and not lines[nxt].strip():
        nxt += 1
    if nxt < len(lines) and nxt not in code and _CAPTION_RE.match(lines[nxt].strip()) and not _line_image_refs(lines[nxt]):
        end = _run_end(lines, nxt, code, html)
    return end


def inject_text(text, block_for):
    """Return (text with a figure-text block after each image that has one, block count).

    block_for(ref) returns the block lines for an image reference or None.
    Earlier blocks are replaced, so running this again changes nothing.
    """
    lines = remove_blocks(text.split('\n'))
    inserts = {}
    count = 0
    ranges = _code_and_html(lines)
    for i, refs in _image_lines(lines, ranges):
        found = [block for block in map(block_for, refs) if block]
        if found:
            inserts.setdefault(_anchor(lines, i, *ranges), []).extend(found)
            count += len(found)
    out = []
    for i, line in enumerate(lines):
        out.append(line)
        for block in inserts.get(i, ()):
            out.append('')
            out.extend(block)
    return '\n'.join(out), count


def _image_block(temp_dir, path, invalid):
    data, sha256 = _read_image(temp_dir, path)
    if data is None:
        return None
    sidecar_rel = _sidecar_rel(sha256)
    sidecar_path = os.path.join(temp_dir, sidecar_rel)
    if os.path.lexists(sidecar_path):
        sidecar, error = load_sidecar(sidecar_path)
        if sidecar:
            return render_block(path, sidecar["blocks"]) if sidecar["kind"] in RENDERED_KINDS else None
        invalid[sidecar_rel] = error
    if image_info(data)[0] == 'svg':
        return render_block(path, svg_text_blocks(data))
    return None


def _update_manifest(temp_dir, changed):
    """Record the new hash of each rewritten chunk. Returns the chunks whose
    entry was already out of date, which are left for merge to report."""
    manifest = load_manifest(temp_dir)
    if manifest is None or not changed:
        return []
    left_alone = []
    for entry in manifest.get("chunks", []):
        hashes = changed.get(entry.get("source_file"))
        if hashes is None:
            continue
        if entry.get("source_hash") == hashes[0]:
            entry["source_hash"] = hashes[1]
        else:
            left_alone.append(entry["source_file"])
    save_manifest(temp_dir, manifest)
    return left_alone


def inject(temp_dir):
    """Insert or refresh figure-text blocks in chunks selected for translation."""
    _sidecar_dir(temp_dir)
    cache, invalid = {}, {}

    def block_for(ref):
        path = resolve_ref(temp_dir, ref)
        if path is None:
            return None
        if path not in cache:
            cache[path] = _image_block(temp_dir, path, invalid)
        return cache[path]

    # Check all blocks before rewriting any chunk. A malformed block near
    # the end of a book must not leave earlier chunks ahead of the manifest.
    pending = {}
    blocks = 0
    for chunk in _chunk_files(temp_dir):
        old_text = chunk.read_text(encoding='utf-8')
        new_text, count = inject_text(old_text, block_for)
        blocks += count
        if new_text != old_text:
            if chunk.stat().st_nlink != 1:
                raise ValueError(f"Cannot update hard-linked chunk: {chunk}")
            pending[chunk] = new_text
    changed = {}
    for chunk, new_text in pending.items():
        old_hash = file_hash(chunk)
        chunk.write_text(new_text, encoding='utf-8')
        changed[chunk.name] = (old_hash, file_hash(chunk))
    temp_path = Path(temp_dir)
    return {
        "blocks": blocks,
        "updated_chunks": sorted(changed),
        "stale_outputs": [f"output_{name}" for name in sorted(changed) if (temp_path / f"output_{name}").exists()],
        "manifest_left_unchanged": _update_manifest(temp_dir, changed),
        "invalid_sidecars": [{"file": f, "error": e} for f, e in sorted(invalid.items())],
    }


def _print_json(data):
    print(json.dumps(data, ensure_ascii=False, indent=2))


def main(argv=None):
    parser = argparse.ArgumentParser(description="Recognize, check and inject the text inside figures")
    sub = parser.add_subparsers(dest='cmd', required=True)

    p_plan = sub.add_parser('plan', help="List the referenced images that still need recognition")
    p_plan.add_argument('temp_dir')
    p_plan.add_argument('--overlay', action='store_true', help="Also request positions for cached labels")
    p_plan.add_argument('--min-side', type=int, default=DEFAULT_MIN_SIDE,
                        help=f"Skip raster images with a shorter side in pixels (default: {DEFAULT_MIN_SIDE})")
    p_plan.add_argument('--min-area', type=int, default=DEFAULT_MIN_AREA,
                        help=f"Skip raster images with fewer pixels (default: {DEFAULT_MIN_AREA})")

    p_validate = sub.add_parser('validate', help="Check every sidecar under <temp_dir>/figure_text/")
    p_validate.add_argument('temp_dir')

    p_inject = sub.add_parser('inject', help="Insert or refresh the figure-text blocks in chunk*.md")
    p_inject.add_argument('temp_dir')

    args = parser.parse_args(argv)
    if not os.path.isdir(args.temp_dir):
        print(f"Error: Temp directory not found: {args.temp_dir}", file=sys.stderr)
        return 1

    try:
        if args.cmd == 'plan':
            _print_json(plan(args.temp_dir, args.min_side, args.min_area, overlay=args.overlay))
        elif args.cmd == 'validate':
            result = validate(args.temp_dir)
            _print_json(result)
            if result["invalid"]:
                return 1
        elif args.cmd == 'inject':
            if not _pandoc_available():
                print("Error: pandoc not found. Figure-text blocks are pandoc fenced divs; "
                      "merge_and_build.py's fallback converters would print them as plain text.",
                      file=sys.stderr)
                return 1
            _print_json(inject(args.temp_dir))
    except Exception as e:
        print(f"Error: {e}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
