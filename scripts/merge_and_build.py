#!/usr/bin/env python3
"""
merge_and_build.py - Merge translated pages and build final outputs
Combines original steps 4-7: merge -> HTML -> TOC -> DOCX/EPUB/PDF

Usage: merge_and_build.py --temp-dir <path> [--title <title>] [--author <author>] [--lang <lang>]
"""

import os
import sys
import re
import glob
import json
import shutil
import signal
import stat
import subprocess
import tempfile
import argparse
import hashlib
import html as _html_lib
from collections import Counter
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import unquote

from bilingual import load_record, pair_book, strip_book
from figure_text import figure_block_ranges, figure_blocks, figure_text_error, resolve_ref, without_figure_blocks
from figure_overlay import FigureOverlay, MARKER as OVERLAY_MARKER
from design_tokens import TOKENS, expand_tokens, reader_template
from manifest import (chunk_id_from_file_name, list_chunk_files, load_manifest, preserved_ids,
                      read_output_text, validate_for_merge)
from calibre_html_publish import (EXIT_PDF_BLOCKED, EXIT_TIMED_OUT, OFFSCREEN_NOTICE,
                                  _move_into_place, calibre_timeout)
from calibre_runner import (TERMINATING_SIGNALS, CalibreProblem, PandocAttempt, PandocConfigurationError, Terminated,
                            TimedOut, find_calibre_convert, publisher_environment, run_pandoc, run_tree,
                            skipped_pandoc_message)
from convert import (Own, OwnDir, _remove_own_file, _write_atomically, check_cover_file, is_remote_media_url,
                     load_stored_request, srcset_url_spans)
from markdown_code import code_lines

if os.name == "nt":
    sys.exit("translate-book runs on macOS and Linux only. "
             "On Windows, run it in WSL (Windows Subsystem for Linux).")


# =============================================================================
# Image structure validation helpers
# =============================================================================

# Markdown image: `![alt](url)` or `![alt](url "title")`.
# - Negative lookbehind on `\` skips escaped `\![...]` (renders as literal text).
# - Closing `)` is required — a missing `)` means the image won't render, so
#   such a fragment must NOT count as a preserved image reference.
_MD_IMG_RE = re.compile(r'(?<!\\)!\[[^\]]*\]\(\s*([^)\s]+)[^)]*\)')
_VALID_ATTR_NAME_RE = re.compile(r'^[A-Za-z_][A-Za-z0-9_:.\-]*$')


class _ImgTagCollector(HTMLParser):
    """Collects every <img> tag found in fed text. Uses stdlib HTMLParser, which
    correctly handles `>` inside quoted attribute values — unlike a plain
    `<img\\b[^>]*>` regex, which would truncate at the first `>`."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.records = []  # list of (raw_tag_text, attrs_list)

    def handle_starttag(self, tag, attrs):
        if tag == 'img':
            self.records.append((self.get_starttag_text(), list(attrs)))

    handle_startendtag = handle_starttag


def _scan_img_tags(text):
    """Return (Counter of <img> srcs, list of (raw_tag, bad_attr_name) tuples).

    Feeds the entire text to HTMLParser rather than pre-extracting tags via regex,
    so quoted attribute values containing `>` are handled correctly."""
    src_counts = Counter()
    bad_attrs = []
    parser = _ImgTagCollector()
    try:
        parser.feed(text)
        parser.close()
    except Exception as e:
        bad_attrs.append(('<unparseable input>', f'<parser error: {e}>'))
        return src_counts, bad_attrs
    for raw_tag, attrs in parser.records:
        for name, _ in attrs:
            if not _VALID_ATTR_NAME_RE.match(name):
                bad_attrs.append((raw_tag, name))
        for name, val in attrs:
            if name == 'src' and val:
                src_counts[val] += 1
    return src_counts, bad_attrs


def _outside_figure_labels(text):
    # A diagram can quote an <img> tag or a footnote marker. Both become
    # literal cells. Malformed lists are reported by the structural check.
    try:
        return without_figure_blocks(text) if '.figure-text' in text else text
    except ValueError:
        return text


def _scan_image_refs(text):
    """Return (Counter html_srcs, Counter md_srcs, list bad_attrs)."""
    text = _outside_figure_labels(text)
    html_srcs, bad_attrs = _scan_img_tags(text)
    md_srcs = Counter(_MD_IMG_RE.findall(text))
    return html_srcs, md_srcs, bad_attrs


def _validate_chunk_images(temp_dir):
    """Verify each output_chunk*.md preserves the image structure of its chunk*.md.

    Bad-attribute detection uses a per-chunk DELTA: a malformed <img> attribute
    is flagged only if it appears in the output chunk but not in the source
    chunk. This avoids false positives on code blocks that legitimately contain
    deliberately-broken <img> examples — both chunks carry the same example, so
    the delta is empty.

    Returns False on any divergence; collects all errors and prints them
    together so an agent can fix many chunks in one pass.
    """
    temp_path = Path(temp_dir)
    errors = []
    for src_chunk in (temp_path / name for name in list_chunk_files(temp_dir)):
        out_chunk = temp_path / f'output_{src_chunk.name}'
        if not out_chunk.exists():
            continue  # missing-output is the manifest validator's job
        src_html, src_md, src_bad = _scan_image_refs(src_chunk.read_text(encoding='utf-8'))
        out_html, out_md, out_bad = _scan_image_refs(out_chunk.read_text(encoding='utf-8'))

        src_bad_counts = Counter(name for _, name in src_bad)
        out_bad_counts = Counter(name for _, name in out_bad)
        new_bad_counts = out_bad_counts - src_bad_counts
        if new_bad_counts:
            new_bad_examples = [
                (raw_tag, attr_name)
                for raw_tag, attr_name in out_bad
                if new_bad_counts.get(attr_name, 0) > 0
            ]
            for raw_tag, attr_name in new_bad_examples:
                errors.append(
                    f"ERROR: {out_chunk.name} introduced malformed <img> tag (not present in source)\n"
                    f"  tag: {raw_tag}\n"
                    f"  problem: attribute name '{attr_name}' is not a valid HTML identifier\n"
                    f"  likely cause: an unescaped quote inside alt=\"...\" or title=\"...\" closed the attribute early\n"
                    f"  fix: in {out_chunk.name}, replace the inner quote with a curly quote in the target language or with &quot; / &#39;\n"
                    f"  source chunk for reference: {src_chunk.name}"
                )

        if src_html != out_html or src_md != out_md:
            errors.append(
                f"ERROR: {out_chunk.name} image references diverge from {src_chunk.name}\n"
                f"  missing <img src> (count): {sorted((src_html - out_html).items()) or 'none'}\n"
                f"  extra   <img src> (count): {sorted((out_html - src_html).items()) or 'none'}\n"
                f"  missing ![](path) (count): {sorted((src_md - out_md).items()) or 'none'}\n"
                f"  extra   ![](path) (count): {sorted((out_md - src_md).items()) or 'none'}\n"
                f"  fix: restore the missing image refs in {out_chunk.name} from {src_chunk.name}"
            )

    if errors:
        print("\n=== Image validation failed ===")
        for e in errors:
            print(e)
            print()
        return False
    return True


# Pandoc footnote labels cannot contain whitespace, ^, [ or ]; this also keeps
# `[^1^]` pseudo-footnotes from older conversions out of the comparison.
_FOOTNOTE_LABEL_RE = re.compile(r'\[\^([^\]\s^\[]+)\]')


def _scan_footnote_labels(text):
    """Return (Counter of reference labels, Counter of definition labels)."""
    text = _outside_figure_labels(text)
    refs, defs = Counter(), Counter()
    for m in _FOOTNOTE_LABEL_RE.finditer(text):
        line_start = text.rfind('\n', 0, m.start()) + 1
        indent = text[line_start:m.start()]
        is_definition = len(indent) <= 3 and not indent.strip() and text.startswith(':', m.end())
        (defs if is_definition else refs)[m.group(1)] += 1
    return refs, defs


def _validate_chunk_footnotes(temp_dir):
    """Verify each output_chunk*.md keeps the footnote labels of its chunk*.md.

    A dropped or renumbered `[^N]` / `[^N]:` leaves a dangling reference or an
    orphaned note in the merged book. Returns False on any divergence and
    prints every error at once.
    """
    temp_path = Path(temp_dir)
    errors = []
    for src_chunk in (temp_path / name for name in list_chunk_files(temp_dir)):
        out_chunk = temp_path / f'output_{src_chunk.name}'
        if not out_chunk.exists():
            continue
        src_text = read_output_text(src_chunk)
        out_text = read_output_text(out_chunk)
        if src_text is None or out_text is None:
            continue  # unreadable files are the manifest validator's job
        src_refs, src_defs = _scan_footnote_labels(src_text)
        out_refs, out_defs = _scan_footnote_labels(out_text)
        if src_refs != out_refs or src_defs != out_defs:
            errors.append(
                f"ERROR: {out_chunk.name} footnote markers diverge from {src_chunk.name}\n"
                f"  missing references [^N] (count): {sorted((src_refs - out_refs).items()) or 'none'}\n"
                f"  extra   references [^N] (count): {sorted((out_refs - src_refs).items()) or 'none'}\n"
                f"  missing definitions [^N]: (count): {sorted((src_defs - out_defs).items()) or 'none'}\n"
                f"  extra   definitions [^N]: (count): {sorted((out_defs - src_defs).items()) or 'none'}\n"
                f"  fix: in {out_chunk.name}, restore every footnote marker exactly as in {src_chunk.name}; "
                f"translate only the note text"
            )

    if errors:
        print("\n=== Footnote validation failed ===")
        for e in errors:
            print(e)
            print()
        return False
    return True


def _validate_chunk_figure_text(temp_dir):
    """Verify each output_chunk*.md keeps the figure-text blocks of its chunk*.md.

    Returns False on any divergence and prints every error at once.
    """
    temp_path = Path(temp_dir)
    errors = []
    preserved = preserved_ids(temp_dir)
    for src_chunk in (temp_path / name for name in list_chunk_files(temp_dir)):
        if chunk_id_from_file_name(src_chunk.name) in preserved:
            continue
        out_chunk = temp_path / f'output_{src_chunk.name}'
        if not out_chunk.exists():
            continue
        src_text = read_output_text(src_chunk)
        out_text = read_output_text(out_chunk)
        if src_text is None or out_text is None:
            continue  # unreadable files are the manifest validator's job
        problem = figure_text_error(src_text, out_text)
        if problem:
            errors.append(
                f"ERROR: {out_chunk.name} figure-text blocks diverge from {src_chunk.name}\n"
                f"  {problem}\n"
                f"  fix: in {out_chunk.name}, keep each figure block and translate every item "
                f"once, in order. If it predates the injected labels, translate it again."
            )

    if errors:
        print("\n=== Figure text validation failed ===")
        for e in errors:
            print(e)
            print()
        return False
    return True


def _check_generated_html_sanity(html_path):
    """Sanity-check generated HTML for malformed <img> tags. Returns False on problems.

    Note: we deliberately do NOT flag `&lt;img` in the rendered HTML — books that
    discuss HTML in prose or code blocks legitimately render escaped `<img>` text,
    and that's not a corruption signal. Real corruption produces a malformed
    actual `<img>` tag, which the attribute-name check catches."""
    try:
        text = Path(html_path).read_text(encoding='utf-8')
    except Exception as e:
        print(f"ERROR: cannot read {html_path}: {e}")
        return False

    _, bad_attrs = _scan_img_tags(text)
    if not bad_attrs:
        return True

    print(f"ERROR: image sanity check failed on {Path(html_path).name}")
    for raw_tag, attr_name in bad_attrs:
        print(f"  - malformed <img>: {raw_tag}")
        print(f"    bad attribute name: '{attr_name}'")
    print(
        "  fix: inspect output.md and the corresponding output_chunk*.md;\n"
        "       if alt text contains literal quotes, replace with curly quotes or HTML entity"
    )
    return False

# Try to import BeautifulSoup for TOC generation
try:
    from bs4 import BeautifulSoup
    BS4_AVAILABLE = True
except ImportError:
    BS4_AVAILABLE = False

# Try to import markdown
try:
    import markdown
    MARKDOWN_AVAILABLE = True
except ImportError:
    MARKDOWN_AVAILABLE = False

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))

# =============================================================================
# Language configuration — single source of truth for lang-dependent values
# =============================================================================

LANG_CONFIG = {
    'zh': {
        'lang_attr': 'zh-CN',
        'font_family': "'FangSong', '仿宋', 'STFangSong', '华文仿宋', serif",
        'font_family_ebook': '"FangSong", "FangSong_GB2312", "仿宋", "仿宋_GB2312", "STFangSong", "SimSun", serif',
        'toc_label': '目录',
        'original_label': '原文',
        'pdf_font': 'FangSong',
    },
    'en': {
        'lang_attr': 'en',
        'font_family': "Georgia, 'Times New Roman', Times, serif",
        'font_family_ebook': 'Georgia, "Times New Roman", Times, serif',
        'toc_label': 'Contents',
        'original_label': 'Original',
        'pdf_font': 'Georgia',
    },
    'ja': {
        'lang_attr': 'ja',
        'font_family': "'Hiragino Mincho ProN', 'Yu Mincho', 'MS Mincho', serif",
        'font_family_ebook': '"Hiragino Mincho ProN", "Yu Mincho", "MS Mincho", serif',
        'toc_label': '目次',
        'original_label': '原文',
        'pdf_font': 'Hiragino Mincho ProN',
    },
    'ko': {
        'lang_attr': 'ko',
        'font_family': "'Nanum Myeongjo', 'Batang', serif",
        'font_family_ebook': '"Nanum Myeongjo", "Batang", serif',
        'toc_label': '목차',
        'original_label': '원문',
        'pdf_font': 'Nanum Myeongjo',
    },
    'fr': {
        'lang_attr': 'fr',
        'font_family': "Georgia, 'Times New Roman', Times, serif",
        'font_family_ebook': 'Georgia, "Times New Roman", Times, serif',
        'toc_label': 'Table des matières',
        'original_label': 'Texte original',
        'pdf_font': 'Georgia',
    },
    'de': {
        'lang_attr': 'de',
        'font_family': "Georgia, 'Times New Roman', Times, serif",
        'font_family_ebook': 'Georgia, "Times New Roman", Times, serif',
        'toc_label': 'Inhaltsverzeichnis',
        'original_label': 'Original',
        'pdf_font': 'Georgia',
    },
    'es': {
        'lang_attr': 'es',
        'font_family': "Georgia, 'Times New Roman', Times, serif",
        'font_family_ebook': 'Georgia, "Times New Roman", Times, serif',
        'toc_label': 'Índice',
        'original_label': 'Original',
        'pdf_font': 'Georgia',
    },
}

# Default fallback for unknown languages
_DEFAULT_LANG_CONFIG = {
    'lang_attr': 'en',
    'font_family': "Georgia, 'Times New Roman', Times, serif",
    'font_family_ebook': 'Georgia, "Times New Roman", Times, serif',
    'toc_label': 'Contents',
    'original_label': 'Original',
    'pdf_font': 'Georgia',
}

# A BCP 47 language tag such as it, pt-BR or zh-Hant-TW.
_LANG_TAG_RE = re.compile(r'[A-Za-z]{2,3}(?:-[A-Za-z0-9]{1,8})*')


def _is_traditional_chinese(tag):
    """Whether a zh tag asks for Traditional Chinese.

    A script subtag decides: Hant is Traditional, Hans is Simplified. Without
    one, Taiwan, Hong Kong and Macau mean Traditional.
    """
    subtags = [s.lower() for s in tag.split('-')[1:]]
    scripts = [s for s in subtags if len(s) == 4 and s.isalpha()]
    if scripts:
        return scripts[0] == 'hant'
    return any(s in ('tw', 'hk', 'mo') for s in subtags)


def get_lang_config(lang_code):
    """Get language config for a language tag, such as it, pt-BR or zh-TW.

    The tag becomes lang_attr as given, with an underscore read as a hyphen.
    Fonts and the TOC label come from the table entry for its primary subtag
    (zh for zh-TW), or from the defaults when there is none; Traditional
    Chinese gets its own TOC label. A bare code that is in the table keeps
    its entry's lang_attr, so zh is written as zh-CN.
    """
    tag = (lang_code or '').strip().replace('_', '-')
    if not _LANG_TAG_RE.fullmatch(tag):
        print(f"Warning: '{lang_code}' is not a language code such as it, pt-BR or zh-TW; "
              f"marking the book as {_DEFAULT_LANG_CONFIG['lang_attr']}")
        return _DEFAULT_LANG_CONFIG
    primary = tag.split('-')[0].lower()
    if tag.lower() == primary and primary in LANG_CONFIG:
        return LANG_CONFIG[primary]
    cfg = {**LANG_CONFIG.get(primary, _DEFAULT_LANG_CONFIG), 'lang_attr': tag}
    if primary == 'zh' and _is_traditional_chinese(tag):
        cfg['toc_label'] = '目錄'
    return cfg


def load_config(temp_dir):
    """Load configuration from config.txt"""
    config_file = os.path.join(temp_dir, 'config.txt')
    if not os.path.exists(config_file):
        print("Error: config.txt not found in temp directory.")
        sys.exit(1)

    config = {}
    with open(config_file, 'r', encoding='utf-8') as f:
        for line in f:
            line = line.rstrip('\r\n')
            if '=' in line and not line.lstrip().startswith('#'):
                key, value = line.split('=', 1)
                config[key.strip()] = value
    return config


# SKILL.md's build command takes no book text: the agent writes the translated
# title, the export name and an author override to these files instead.
TITLE_FILE = 'title.txt'
EXPORT_NAME_FILE = 'export_name.txt'
AUTHOR_FILE = 'author.txt'


def read_name_file(temp_dir, name):
    """The text of <temp_dir>/<name> with surrounding whitespace removed, or None
    when the file is missing or blank. Raises ValueError for text that is not UTF-8.
    newline='' keeps a carriage return inside the text, as --delete-outputs reads it."""
    try:
        with open(os.path.join(temp_dir, name), 'r', encoding='utf-8', newline='') as f:
            text = f.read().strip()
    except FileNotFoundError:
        return None
    except UnicodeDecodeError:
        raise ValueError(f"{name} in {temp_dir} is not UTF-8 text") from None
    return text or None


def stored_request_cover(temp_dir):
    """The cover image named in the request convert.py stored in temp_dir, or None.
    Raises ValueError when request.json is not one convert.py stored, or the
    image it names is gone."""
    try:
        request = load_stored_request(temp_dir)
    except ValueError as e:
        raise ValueError(f"{e}. Rename or move it; the conversion step stores the request "
                         f"again") from None
    if request is None or request["cover"] is None:
        return None
    try:
        return check_cover_file(request["cover"])
    except ValueError as e:
        raise ValueError(f"{e}, the cover that request.json names. Run the conversion step "
                         f"again with the cover's current path, or with cover null") from None


def natural_sort_key(text):
    """Natural sorting key for filenames with numbers"""
    return [int(t) if t.isdigit() else t.lower() for t in re.split(r'(\d+)', text)]


# An ATX heading as pandoc reads it: no indent, and a space or the line end after
# the #s, so `#hashtag` is text.
_ATX_HEADING_RE = re.compile(r'^#+(?:[ \t]|$)')


def heading_outline(temp_dir):
    """List the headings of the output chunks in book order, as `file:line: heading`.

    Skip fenced code and mark preserved chunks without showing their text:
    the agent reviewing the outline must leave the original headings alone.
    """
    rows = []
    preserved = preserved_ids(temp_dir)
    for name in list_chunk_files(temp_dir, 'output'):
        if chunk_id_from_file_name(name, 'output') in preserved:
            rows.append(f"{name}: [preserved original, do not edit]")
            continue
        text = read_output_text(os.path.join(temp_dir, name))
        if text is None:
            continue
        lines = text.split('\n')
        code = code_lines(lines, include_unclosed=True, include_text=True)
        rows.extend(f"{name}:{i + 1}: {line.rstrip()}"
                    for i, line in enumerate(lines)
                    if i not in code and _ATX_HEADING_RE.match(line))
    return rows


# =============================================================================
# Step 4: Merge translated markdown files
# =============================================================================

def _without_markers(output_files, contents, marked):
    """contents of output_files without the paragraph markers of the chunks
    bilingual.json lists (marked), in book order; unchanged when marked is None."""
    if marked is None:
        return contents
    names = [os.path.basename(path)[len('output_'):] for path in output_files]
    return strip_book(contents, [name in marked for name in names])


def _trim_markdown(text):
    """Trim padding without turning an indented code sample into Markdown."""
    text = re.sub(r'^\s*\n', '', text.rstrip())
    return text if re.match(r' {4}| {0,3}\t', text) else text.lstrip()


def merge_markdown_files(temp_dir):
    """Merge all translated output files into output.md"""
    print("=== Merging translated markdown files ===")

    output_md = os.path.join(temp_dir, 'output.md')

    # Always validate manifest, even if output.md exists (catch stale/corrupt outputs)
    try:
        ok, ordered_files, warnings = validate_for_merge(temp_dir)
    except (OSError, ValueError) as e:
        # A conflicting preserved copy may be a user edit. Leave all files,
        # including a previous successful merge, for inspection.
        print(f"Error: {e}")
        return False

    # Image, footnote and figure-text validation run unconditionally — bad chunks invalidate any cached output.md
    images_ok = _validate_chunk_images(temp_dir)
    footnotes_ok = _validate_chunk_footnotes(temp_dir)
    figure_text_ok = _validate_chunk_figure_text(temp_dir)
    if not (images_ok and footnotes_ok and figure_text_ok):
        if os.path.exists(output_md):
            print("Removing stale output.md (built from chunks that failed validation)")
            os.remove(output_md)
        return False

    if os.path.exists(output_md):
        if not ok:
            print(f"WARNING: output.md exists but manifest validation failed — deleting stale output.md")
            os.remove(output_md)
        else:
            # Check if any output_chunk is newer than output.md (re-translated chunks)
            output_md_mtime = os.path.getmtime(output_md)
            newer_chunks = []
            if ordered_files:
                newer_chunks = [
                    os.path.basename(f) for f in ordered_files
                    if os.path.getmtime(f) > output_md_mtime
                ]
            if newer_chunks:
                print(f"Re-merging — {len(newer_chunks)} chunk(s) newer than output.md: {', '.join(newer_chunks[:5])}{'...' if len(newer_chunks) > 5 else ''}")
                os.remove(output_md)
            else:
                print(f"Skipping merge - output.md already exists and is up to date")
                return True

    if not ok:
        print("ERROR: Merge validation failed. Fix the issues above before merging.")
        return False
    try:
        marked = load_record(temp_dir)
    except ValueError as e:
        print(f"ERROR: {e}")
        return False

    if ordered_files is not None:
        # Manifest-based merge
        print(f"Merging {len(ordered_files)} translated files (manifest-ordered)")
        merged_content = ""
        contents = []
        for file_path in ordered_files:
            content = read_output_text(file_path)
            if content is None:
                print(f"ERROR: Cannot read {os.path.basename(file_path)} — aborting merge")
                return False
            contents.append(content)
        for file_path, content in zip(ordered_files, _without_markers(ordered_files, contents, marked)):
            content = _trim_markdown(content)
            if not content:
                # validate_for_merge already rejects blank outputs; this is a
                # last line of defense so a chunk can never vanish silently.
                print(f"ERROR: Blank output {os.path.basename(file_path)} — aborting merge")
                return False
            merged_content += content + "\n\n"
    else:
        # Legacy fallback: glob-based merge (no manifest)
        print("WARNING: No manifest.json found — using legacy glob-based merge.")
        print("  For hash validation, re-run convert.py to generate manifest.json")

        output_files = [os.path.join(temp_dir, name) for name in list_chunk_files(temp_dir, 'output')]
        source_basenames = list_chunk_files(temp_dir)

        if not output_files:
            print("Error: No translated markdown files found.")
            return False

        # Verify a 1:1 match between source chunks and outputs
        expected_outputs = set(f"output_{name}" for name in source_basenames)
        actual_outputs = set(os.path.basename(f) for f in output_files)

        missing = expected_outputs - actual_outputs
        orphaned = actual_outputs - expected_outputs

        if missing or orphaned:
            if missing:
                print(f"ERROR: Missing translations for: {', '.join(sorted(missing, key=natural_sort_key))}")
            if orphaned:
                print(f"ERROR: Orphaned outputs (no matching source): {', '.join(sorted(orphaned, key=natural_sort_key))}")
            return False

        # Verify no empty, unreadable, or whitespace-only output files
        for fp in output_files:
            if os.path.getsize(fp) == 0:
                print(f"ERROR: Empty output file: {os.path.basename(fp)}")
                return False
            text = read_output_text(fp)
            if text is None:
                print(f"ERROR: Unreadable output file: {os.path.basename(fp)}")
                return False
            if not text.strip():
                print(f"ERROR: Blank output file: {os.path.basename(fp)}")
                return False

        # Use source order to determine merge order (via expected output names)
        output_files = [
            os.path.join(temp_dir, f"output_{name}")
            for name in source_basenames
        ]
        print(f"Merging {len(output_files)} translated files (legacy glob)")

        merged_content = ""
        contents = []
        for file_path in output_files:
            content = read_output_text(file_path)
            if content is None:
                print(f"ERROR: Cannot read {os.path.basename(file_path)} — aborting merge")
                return False
            contents.append(content)
        for file_path, content in zip(output_files, _without_markers(output_files, contents, marked)):
            content = _trim_markdown(content)
            if not content:
                print(f"ERROR: Blank output {os.path.basename(file_path)} — aborting merge")
                return False
            merged_content += content + "\n\n"

    try:
        with open(output_md, 'w', encoding='utf-8') as f:
            f.write(merged_content)
        file_size = os.path.getsize(output_md)
        print(f"Merged into output.md ({file_size:,} bytes)")
        return True
    except Exception as e:
        print(f"Error saving merged file: {e}")
        return False


# =============================================================================
# Step 5: Convert markdown to HTML
# =============================================================================

class _MathWarnings:
    """Count Pandoc's TeX fallbacks before the diagnostic tail is trimmed.

    A formula can span lines or be much larger than the tail. Keep only the
    first five previews and enough bytes to recognize a split delimiter.
    """
    start = b"Could not convert TeX math "
    end = b", rendering as TeX"

    def __init__(self):
        self.count = 0
        self.samples = []
        self._preview = None
        self._overlap = b""

    def feed(self, data):
        data = self._overlap + data
        pos = 0
        while True:
            marker = self.start if self._preview is None else self.end
            found = data.find(marker, pos)
            end = found if found >= 0 else max(pos, len(data) - len(marker) + 1)
            if self._preview is not None and self.count < 5:
                self._preview += data[pos:min(end, pos + 512 - len(self._preview))]
            if found < 0:
                self._overlap = data[end:]
                return
            if self._preview is None:
                self._preview = b""
            else:
                self.count += 1
                if self.count <= 5:
                    self.samples.append(self._preview.decode("utf-8", errors="replace"))
                self._preview = None
            pos = found + len(marker)


def check_pandoc_available(*, raise_on_error=False, attempt=None):
    """Allow ordinary HTML to fall back unless the configured command was rejected."""
    try:
        run_pandoc(['--version'], attempt=attempt)
        return True
    except FileNotFoundError:
        return False
    except TimedOut as e:
        if raise_on_error:
            raise
        print(f"Pandoc version check timed out after {e.timeout} seconds")
        return False
    except (subprocess.CalledProcessError, OSError) as e:
        why = f"pandoc version check failed: {e}"
        if isinstance(e, subprocess.CalledProcessError):
            said = ((e.stderr or '').strip() or (e.stdout or '').strip()).splitlines()
            if said:
                why += f" {said[-1]}"
        if raise_on_error or isinstance(e, PandocConfigurationError):
            raise ValueError(why) from e
        print(why)
        return False


def _publish_staged(stage, name, output_file):
    """A zero exit status is insufficient if a converter left no new file."""
    staged = os.stat(name, dir_fd=stage.fileno(), follow_symlinks=False)
    if not stat.S_ISREG(staged.st_mode) or not staged.st_size:
        raise OSError("expected a nonempty regular file")
    if name.endswith(".html"):
        fd = os.open(name, _NO_FOLLOW_OR_WAIT, dir_fd=stage.fileno())
        with os.fdopen(fd, encoding="utf-8-sig") as f:
            if not any(not block.isspace() for block in iter(lambda: f.read(8192), "")):
                raise OSError("pandoc returned blank HTML")
    _move_into_place(stage, name, output_file)


def convert_with_pandoc(md_file, html_file, title, lang_attr, markdown_input=None, *, attempt=None):
    """Convert markdown to HTML using pandoc"""
    options = [
        '--standalone',
        '--metadata', f'title={title}',
        '--metadata', f'lang={lang_attr}',
        # ascii_identifiers: heading ids such as `section-1` instead of
        # `第一章-掉进兔子洞`. Calibre drops non-ASCII anchors from its TOC
        # entries when it splits the book, so every entry pointed at the
        # first file.
        '--from', 'markdown+smart+east_asian_line_breaks+ascii_identifiers',
        '--to', 'html5',
        # Without this, pandoc emits any TeX it cannot approximate in plain
        # HTML (fractions, roots, display math) as raw `$...$` text.
        '--mathml'
    ]

    try:
        warnings = _MathWarnings()
        stage = OwnDir.make_temp(".pandoc-", dir=os.path.dirname(html_file) or ".")
        try:
            name = os.path.basename(html_file)
            source = md_file if markdown_input is None else '-'
            cmd = [source, '-o', os.path.join(stage.path, name), *options]
            run_pandoc(cmd, input_text=markdown_input, on_stderr=warnings.feed, attempt=attempt)
            _publish_staged(stage, name, html_file)
        finally:
            stage.remove()
        print("Converted with pandoc")
        if warnings.count:
            print(f"Warning: pandoc left {warnings.count} formula(s) as raw TeX instead of MathML:")
            for tex in warnings.samples:
                tex = ' '.join(tex.split())
                print(f"  {tex[:70]}{'...' if len(tex) > 70 else ''}")
        return True
    except TimedOut as e:
        print(f"Pandoc conversion timed out after {e.timeout} seconds")
        return False
    except subprocess.CalledProcessError as e:
        print(f"Pandoc conversion failed: {e.stderr}")
        return False
    except (OSError, UnicodeError) as e:
        print(f"Pandoc conversion failed: {e}")
        return False


def convert_with_python_markdown(md_file, html_file, title):
    """Convert markdown to HTML using python-markdown (fallback 1)"""
    if not MARKDOWN_AVAILABLE:
        return False

    try:
        with open(md_file, 'r', encoding='utf-8') as f:
            md_content = f.read()

        extensions = ['toc', 'tables', 'fenced_code', 'codehilite', 'nl2br', 'footnotes']
        md = markdown.Markdown(extensions=extensions)
        html_content = md.convert(md_content)

        full_html = f"""<!DOCTYPE html>
<html>
<head>
<meta charset="UTF-8">
<title>{title}</title>
</head>
<body>
{html_content}
</body>
</html>"""

        with open(html_file, 'w', encoding='utf-8') as f:
            f.write(full_html)

        print("Converted with python-markdown (fallback)")
        return True
    except Exception as e:
        print(f"python-markdown conversion failed: {e}")
        return False


def convert_with_basic_regex(md_file, html_file, title):
    """Convert markdown to HTML using basic regex (fallback 2)"""
    try:
        with open(md_file, 'r', encoding='utf-8') as f:
            md_content = f.read()

        html_content = md_content

        # Headers
        html_content = re.sub(r'^#### (.*?)$', r'<h4>\1</h4>', html_content, flags=re.MULTILINE)
        html_content = re.sub(r'^### (.*?)$', r'<h3>\1</h3>', html_content, flags=re.MULTILINE)
        html_content = re.sub(r'^## (.*?)$', r'<h2>\1</h2>', html_content, flags=re.MULTILINE)
        html_content = re.sub(r'^# (.*?)$', r'<h1>\1</h1>', html_content, flags=re.MULTILINE)

        # Bold and italic
        html_content = re.sub(r'\*\*(.*?)\*\*', r'<strong>\1</strong>', html_content)
        html_content = re.sub(r'\*(.*?)\*', r'<em>\1</em>', html_content)
        html_content = re.sub(r'_(.*?)_', r'<em>\1</em>', html_content)

        # Images — escape alt and src so quotes in alt text don't break the tag
        def _md_img_to_html(m):
            alt = _html_lib.escape(m.group(1), quote=True)
            src = _html_lib.escape(m.group(2), quote=True)
            return f'<img src="{src}" alt="{alt}">'
        html_content = re.sub(r'!\[([^\]]*)\]\(([^)]*)\)', _md_img_to_html, html_content)

        # Links
        html_content = re.sub(r'\[([^\]]*)\]\(([^)]*)\)', r'<a href="\2">\1</a>', html_content)

        # Lists and paragraphs
        lines = html_content.split('\n')
        result_lines = []
        in_list = False

        for line in lines:
            stripped = line.strip()
            if stripped.startswith('- '):
                if not in_list:
                    result_lines.append('<ul>')
                    in_list = 'ul'
                item = stripped[2:]
                result_lines.append(f'<li>{item}</li>')
            elif re.match(r'^\d+\. ', stripped):
                if not in_list:
                    result_lines.append('<ol>')
                    in_list = 'ol'
                item = re.sub(r'^\d+\. ', '', stripped)
                result_lines.append(f'<li>{item}</li>')
            else:
                if in_list:
                    result_lines.append(f'</{in_list}>')
                    in_list = False
                if stripped and not stripped.startswith('<'):
                    result_lines.append(f'<p>{line}</p>')
                else:
                    result_lines.append(line)

        if in_list:
            result_lines.append(f'</{in_list}>')

        html_content = '\n'.join(result_lines)

        # Page separators
        html_content = re.sub(r'<p>---</p>', '<div class="page-separator"></div>', html_content)

        full_html = f"""<!DOCTYPE html>
<html>
<head>
<meta charset="UTF-8">
<title>{title}</title>
</head>
<body>
{html_content}
</body>
</html>"""

        with open(html_file, 'w', encoding='utf-8') as f:
            f.write(full_html)

        print("Converted with basic regex (fallback 2)")
        return True
    except Exception as e:
        print(f"Basic regex conversion failed: {e}")
        return False


def apply_template_to_html(html_content, template_file, output_file, title, lang_cfg, author=None,
                           toc_html='', template_text=None, overlay=None):
    """Apply a template (template_file, or the template itself as template_text)
    to HTML content with language-aware substitutions"""
    if template_text is None and (not template_file or not os.path.exists(template_file)):
        print(f"Warning: Template {template_file} not found")
        return False

    try:
        if template_text is not None:
            template_content = template_text
        else:
            with open(template_file, 'r', encoding='utf-8') as f:
                template_content = f.read()

        template_content = reader_template(template_content)
        if overlay is not None:
            template_content = overlay.template(template_content)
        if '$body$' in template_content:
            parts, body = template_content.split('$body$'), html_content
        elif '{{content}}' in template_content:
            parts, body = template_content.split('{{content}}'), html_content
        else:
            if '</body>' in template_content:
                parts, body = template_content.split('</body>'), f'{html_content}\n</body>'
            else:
                parts, body = [template_content, ''], html_content

        # Fill in the template around the body, all placeholders in one pass:
        # the body and the title come from the book, and a $title$ or $lang$
        # written in them must come through as written.
        fields = {
            'title': _html_lib.escape(title),
            'lang': lang_cfg['lang_attr'],
            'body_font': lang_cfg['font_family'],
            'toc_label': lang_cfg['toc_label'],
            'toc': toc_html,
        }
        full_html = body.join(
            re.sub(r'\$(title|lang|body_font|toc_label|toc)\$', lambda m: fields[m.group(1)], part)
            for part in parts
        )

        # Inject author meta tag into <head> so calibre_html_publish.py can extract it
        if author:
            author_meta = f'<meta name="author" content="{_html_lib.escape(author)}">'
            if '<head>' in full_html or '<head ' in full_html:
                # A function, not a replacement string: re.sub would read a
                # backslash in the name as an escape or a group reference.
                full_html = re.sub(
                    r'(<head[^>]*>)',
                    lambda m: m.group(1) + '\n    ' + author_meta,
                    full_html,
                    count=1,
                    flags=re.IGNORECASE
                )

        with open(output_file, 'w', encoding='utf-8') as f:
            f.write(full_html)
        return True
    except Exception as e:
        print(f"Error applying template: {e}")
        return False


def _html_separators(content):
    content = re.sub(r'<hr\s*/?>', '<div class="page-separator"></div>', content)
    return re.sub(r'<p>\s*---\s*</p>', '<div class="page-separator"></div>', content)


def process_html_separators(html_file):
    """Process page separators in HTML"""
    try:
        with open(html_file, 'r', encoding='utf-8') as f:
            content = f.read()

        with open(html_file, 'w', encoding='utf-8') as f:
            f.write(_html_separators(content))
        return True
    except Exception as e:
        print(f"Error processing separators: {e}")
        return False


# Each table keeps literal image labels (including punctuation and code-like
# strings) out of Pandoc's smart punctuation, link and HTML processing.
_FIGURE_UI = {
    'zh': ('图中原文', '译文', '展开其余 {n} 条', '收起'),
    'zh-Hant': ('圖中原文', '譯文', '展開其餘 {n} 條', '收起'),
    'en': ('In the figure', 'Translation', 'Show {n} more', 'Show less'),
    'ja': ('図中の原文', '訳文', '残り {n} 件を表示', '折りたたむ'),
    'ko': ('그림 원문', '번역', '{n}개 더 보기', '접기'),
    'fr': ('Dans la figure', 'Traduction', 'Afficher la suite ({n})', 'Réduire'),
    'de': ('In der Abbildung', 'Übersetzung', 'Weitere anzeigen ({n})', 'Weniger anzeigen'),
    'es': ('En la figura', 'Traducción', 'Mostrar más ({n})', 'Mostrar menos'),
}


def _source_language(config):
    # Markdown often has only the explicit --ilang. The metadata in a PDF
    # can also name the language of the authoring tool instead of the text.
    return _lang_tag(config.get('input_lang')) or _lang_tag(config.get('source_language'))


def _figure_cell(text):
    """Undo the single layer of escapes added by figure_text.escape_markdown."""
    literal = re.sub(r'\\([\\`*_\[\]<>$~^#+\-:|@().])', r'\1', text)
    return _html_lib.escape(literal, quote=False)


class _FigureTables:
    """Replace each translated list by a unique comment during Markdown conversion.

    Expand after rendering so a shared bilingual figure still counts as one
    illustration. Match occurrences in book order, even for repeated images.
    Neither the saved chunks nor output.md need an extra copy of the source.
    """

    def __init__(self, source_lang, target_lang, overlay=None):
        self.overlay = overlay
        self.source = _lang_tag(source_lang)
        self.target = _lang_tag(target_lang)
        language = self.target.split('-')[0].lower()
        if language == 'zh' and _is_traditional_chinese(self.target):
            language = 'zh-Hant'
        self.labels = _FIGURE_UI.get(language, _FIGURE_UI['en'])
        self.prefix = '<!--tb-figure-' + os.urandom(12).hex() + '-'
        self.tables = []

    def _table(self, opening, originals, translations):
        if self.overlay is not None:
            self.overlay.register(opening.split('"')[1], originals)
        image = _html_lib.escape(opening.split('"')[1])
        source, target, more, less = self.labels
        rows = ''.join(
            f'<tr><td lang="{self.source}" dir="auto">{_figure_cell(left)}</td>'
            f'<td lang="{self.target}" dir="auto">{_figure_cell(right)}</td></tr>\n'
            for left, right in zip(originals, translations))
        return (f'<div class="figure-text" data-image="{image}" data-more="{more}" data-less="{less}">\n'
                f'<table><thead><tr><th scope="col">{source}</th><th scope="col">{target}</th></tr></thead>\n'
                f'<tbody>{rows}</tbody></table>\n</div>')

    def mask(self, originals, translated):
        ranges = figure_block_ranges(translated)
        if len(originals) != len(ranges):
            raise ValueError("figure blocks differ from the source, check the merged Markdown")
        if not ranges:
            return translated
        lines = translated.split('\n')
        out, pos = [], 0
        for (expected, source), (start, stop, opening, items) in zip(originals, ranges):
            if expected != opening or len(source) != len(items):
                raise ValueError(f"figure labels differ from the source at {opening}")
            out.extend(lines[pos:start])
            out.append(f'{self.prefix}{len(self.tables)}-->')
            self.tables.append(self._table(opening, source, items))
            pos = stop
        return '\n'.join(out + lines[pos:])

    def prepare(self, chunks, preserved):
        """Keep original-language sections untouched, including literal examples."""
        for name, src, tgt, marked in chunks:
            if chunk_id_from_file_name(name) not in preserved and '.figure-text' in src:
                tgt = self.mask(figure_blocks(src), tgt)
                src = without_figure_blocks(src)
            yield name, src, tgt, marked

    def expand(self, body):
        if not self.tables:
            return body
        marker = re.compile(re.escape(self.prefix) + r'(\d+)-->')
        if marker.findall(body) != [str(i) for i in range(len(self.tables))]:
            raise ValueError("Pandoc dropped or reordered figure labels")
        return marker.sub(lambda m: self.tables[int(m[1])], body)


def _figure_manuscript(temp_dir, merged, tables):
    """Reassemble a rendering copy in the same order as merge_markdown_files."""
    chunks = _read_chunks(temp_dir, list_chunk_files(temp_dir), load_record(temp_dir) or ())
    manifest = load_manifest(temp_dir)
    if manifest:
        order = {entry['source_file']: entry['order'] for entry in manifest['chunks']}
        chunks = sorted((chunk for chunk in chunks if chunk[0] in order), key=lambda chunk: order[chunk[0]])

    def manuscript(rows):
        texts = strip_book([row[2] for row in rows], [row[3] for row in rows])
        return ''.join(_trim_markdown(text) + '\n\n' for text in texts)

    prepared = list(tables.prepare(chunks, preserved_ids(temp_dir)))
    if not tables.tables:
        return None
    if manuscript(chunks) != merged:
        raise ValueError("output.md differs from the translated chunks, merge them again")
    return manuscript(prepared)


def convert_md_to_html(temp_dir, title, lang_cfg, author=None, overlay=None, *, raise_on_pandoc_error=False):
    """Convert output.md to HTML with templates"""
    print("=== Converting markdown to HTML ===")

    md_file = os.path.join(temp_dir, 'output.md')
    if not os.path.exists(md_file):
        print("Error: output.md not found.")
        return False

    book_doc_file = os.path.join(temp_dir, 'book_doc.html')

    # Skip HTML generation if book_doc.html exists and is newer than output.md
    if os.path.exists(book_doc_file):
        if os.path.getmtime(book_doc_file) > os.path.getmtime(md_file):
            if _check_generated_html_sanity(book_doc_file):
                cached = Path(temp_dir, 'book.html')
                if cached.is_file():
                    html = cached.read_text(encoding='utf-8')
                    if ('class="figure-text"' in html and
                            ((OVERLAY_MARKER in html) != (overlay is not None) or
                             (overlay is not None and overlay.VISION_MARKER not in html))):
                        print("Figure overlay setting changed. Run --delete-outputs before rebuilding.")
                        return False
                print("Skipping HTML generation - book_doc.html is up to date")
                return True
            print("Stale book_doc.html failed image sanity — regenerating")
            os.remove(book_doc_file)
        else:
            print("Re-generating HTML - output.md is newer")

    temp_html_file = os.path.join(temp_dir, 'output.html')

    # Translate labels once. Pair them with the original at build time only.
    tables, markdown_input = None, None
    try:
        with open(md_file, 'rb') as source:
            has_figures = any(b'.figure-text' in line for line in source)
        if has_figures:
            config = load_config(temp_dir) if Path(temp_dir, 'config.txt').exists() else {}
            tables = _FigureTables(_source_language(config), lang_cfg['lang_attr'], overlay)
            markdown_input = _figure_manuscript(temp_dir, Path(md_file).read_text(encoding="utf-8"), tables)
    except (OSError, ValueError) as e:
        print(f"Cannot prepare figure labels: {e}")
        return False

    # Only automatic discovery allows a fallback renderer. A failed override
    # must not leave lower-fidelity HTML that a corrected build would reuse.
    configured = bool(os.environ.get("PYPANDOC_PANDOC"))
    success = False
    try:
        attempt = PandocAttempt()
        if check_pandoc_available(raise_on_error=configured, attempt=attempt):
            success = convert_with_pandoc(md_file, temp_html_file, title, lang_cfg['lang_attr'],
                                          markdown_input, attempt=attempt)
        if not success:
            if configured:
                raise ValueError("PYPANDOC_PANDOC did not produce HTML. Check the configured command and retry.")
            # A candidate can pass the PATH check but fail to start or convert.
            # Do not cache fallback HTML if another copy was skipped.
            skipped = skipped_pandoc_message(attempt)
            if skipped:
                raise ValueError(skipped)
    except (TimedOut, ValueError) as e:
        if raise_on_pandoc_error:
            raise PandocConfigurationError(str(e)) from e
        print(f"Error: {e}")
        return False
    # The fallback renderers cannot preserve Pandoc figure blocks.
    if markdown_input is not None and not success:
        print("Error: a working Pandoc is required for figure labels.")
        return False

    if not success:
        success = convert_with_python_markdown(md_file, temp_html_file, title)

    if not success:
        success = convert_with_basic_regex(md_file, temp_html_file, title)

    if not success:
        print("Error: All markdown-to-HTML converters failed")
        return False

    if not process_html_separators(temp_html_file):
        return False

    # Extract body content
    try:
        with open(temp_html_file, 'r', encoding='utf-8') as f:
            html_content = f.read()
        if tables and tables.tables:
            html_content = tables.expand(html_content)
            Path(temp_html_file).write_text(html_content, encoding='utf-8')
    except Exception as e:
        print(f"Error reading HTML file: {e}")
        return False

    body_match = re.search(r'<body[^>]*>(.*?)</body>', html_content, re.DOTALL | re.IGNORECASE)
    body_content = body_match.group(1).strip() if body_match else html_content

    # Generate book_doc.html with ebook template
    template_ebook = os.path.join(SCRIPT_DIR, 'template_ebook.html')
    book_doc_file = os.path.join(temp_dir, 'book_doc.html')
    if not apply_template_to_html(body_content, template_ebook, book_doc_file, title, lang_cfg, author):
        return False

    # Generate book.html with web template
    template_web = os.path.join(SCRIPT_DIR, 'template.html')
    book_file = os.path.join(temp_dir, 'book.html')
    if not apply_template_to_html(body_content, template_web, book_file, title, lang_cfg, author, overlay=overlay):
        return False

    if not _check_generated_html_sanity(book_doc_file):
        return False
    if not _check_generated_html_sanity(book_file):
        return False

    _record_outputs(temp_dir, "output.html", "book_doc.html", "book.html")
    print(f"Generated: output.html, book_doc.html, book.html")
    return True


# =============================================================================
# Step 6: Add TOC
# =============================================================================

def _new_heading_id(number, taken_ids):
    """heading-<number>, or the next number that is not already an id in the page."""
    while f"heading-{number}" in taken_ids:
        number += 1
    heading_id = f"heading-{number}"
    taken_ids.add(heading_id)
    return heading_id


_CHAPTER_NUMBER = re.compile(
    r'^(?:第\s*[〇零一二三四五六七八九十百千万两兩\d]+\s*[章回]|'
    r'(?:chapter|chapitre|kapitel|capítulo)\s+(?:\d+|[ivxlcdm]+)\b)', re.I)


def _chapter_level(toc_data):
    """Use one level of the rendered outline in both HTML readers.

    Ignore Pandoc's title. A repeated chapter number pattern can identify
    chapters under part headings. Never promote a lone chapter's subsections.
    """
    headings = [item for item in toc_data if not item.get('title') and item['text'].strip()]
    candidates = []
    for level in (1, 2, 3):
        peers = [h for h in headings if h['level'] == level]
        if not peers:
            continue
        numbered = sum(bool(_CHAPTER_NUMBER.match(h['text'].strip())) for h in peers)
        if numbered >= 2:
            return level
        if len(peers) >= 2:
            candidates.append(level)
        elif numbered or re.fullmatch(r'(?:[IVX]+|\d+)[.、]?', peers[0]['text'].strip()):
            break
    return candidates[0] if candidates else None


def generate_simple_toc_html(toc_data):
    """Generate simple HTML for table of contents"""
    if not toc_data:
        return ""

    toc_html = '<ul>\n'
    current_level = 1
    chapter_level = _chapter_level(toc_data)

    for item in toc_data:
        level = item['level']
        text = item['text']
        heading_id = item['id']

        if level > current_level:
            while current_level < level:
                toc_html += '<li><ul>\n'
                current_level += 1
        elif level < current_level:
            while current_level > level:
                toc_html += '</ul></li>\n'
                current_level -= 1

        marker = ' data-tb-chapter' if level == chapter_level and not item.get('title') else ''
        toc_html += f'<li{marker}><a href="#{heading_id}">{text}</a></li>\n'

    while current_level > 1:
        toc_html += '</ul></li>\n'
        current_level -= 1

    toc_html += '</ul>\n'
    return toc_html


def insert_toc_with_bs4(html_file):
    """Insert TOC using BeautifulSoup"""
    try:
        with open(html_file, 'r', encoding='utf-8') as f:
            html_content = f.read()
    except Exception as e:
        print(f"Error reading HTML file: {e}")
        return False

    soup = BeautifulSoup(html_content, 'html.parser')

    toc_data = []
    taken_ids = {element['id'] for element in soup.find_all(id=True)}

    for heading in soup.find_all(['h1', 'h2', 'h3', 'h4', 'h5', 'h6']):
        if heading.find_parent(class_='toc-sidebar'):
            continue
        level = int(heading.name[1])
        text = heading.get_text().strip()
        if not text:
            continue

        # Links in the book may point to the id a heading already has
        # (Pandoc and python-markdown give each one); keep it.
        heading_id = heading.get('id') or _new_heading_id(len(toc_data) + 1, taken_ids)
        heading['id'] = heading_id
        toc_data.append({'level': level, 'text': _html_lib.escape(text),
                         'id': _html_lib.escape(heading_id, quote=True),
                         'title': heading.find_parent(id='title-block-header') is not None})

    if not toc_data:
        print("No headings found for TOC")
        return False

    toc_html = generate_simple_toc_html(toc_data)

    toc_content_div = soup.find('div', class_='toc-content')
    if toc_content_div:
        toc_content_div.clear()
        toc_soup = BeautifulSoup(toc_html, 'html.parser')
        toc_content_div.append(toc_soup)
        print(f"TOC inserted ({len(toc_data)} headings)")
    else:
        print("Warning: .toc-content div not found, TOC not inserted")
        return False

    try:
        with open(html_file, 'w', encoding='utf-8') as f:
            f.write(str(soup))
        return True
    except Exception as e:
        print(f"Error saving HTML file: {e}")
        return False


_ID_ATTR_RE = re.compile(r'''\sid\s*=\s*(?:"([^"]*)"|'([^']*)'|([^\s"'>]+))''', re.IGNORECASE)


def _id_value(match):
    return next(value for value in match.groups() if value is not None)


def insert_toc_with_regex(html_file):
    """Insert TOC using regex (fallback)"""
    try:
        with open(html_file, 'r', encoding='utf-8') as f:
            html_content = f.read()
    except Exception as e:
        print(f"Error reading HTML file: {e}")
        return False

    # The sidebar's own label heading sits between its opening tag and its
    # .toc-content div; it is not part of the book.
    label_span = None
    sidebar = re.search(r'<div[^>]*class="toc-sidebar[^"]*"[^>]*>', html_content)
    if sidebar:
        own_content = re.compile(r'<div[^>]*class="toc-content[^"]*"[^>]*>').search(
            html_content, sidebar.end())
        if own_content:
            label_span = (sidebar.end(), own_content.start())

    heading_pattern = r'<(h[1-6])(?:[^>]*)>(.*?)</\1>'
    headings = [
        m for m in re.finditer(heading_pattern, html_content, re.IGNORECASE | re.DOTALL)
        if not (label_span and label_span[0] <= m.start() < label_span[1])
    ]

    if not headings:
        print("No headings found for TOC")
        return False

    taken_ids = {_id_value(m) for m in _ID_ATTR_RE.finditer(html_content)}
    toc_data = []
    title_header = re.search(r'<header\b[^>]*\bid="title-block-header".*?</header>', html_content, re.S)
    pieces = []
    copied_to = 0
    for i, match in enumerate(headings):
        tag, text = match.group(1), match.group(2)
        level = int(tag[1])
        clean_text = re.sub(r'<[^>]+>', '', text).strip()

        # Links in the book may point to the id a heading already has
        # (Pandoc and python-markdown give each one); keep it.
        opening = html_content[match.start():match.start(2)]
        own_id = _ID_ATTR_RE.search(opening)
        if own_id:
            heading_id = _id_value(own_id)
        else:
            heading_id = _new_heading_id(i + 1, taken_ids)
            pieces.append(html_content[copied_to:match.start()])
            pieces.append(f'<{tag} id="{heading_id}"{opening[1 + len(tag):]}')
            copied_to = match.start(2)

        href = heading_id.replace('"', '&quot;')
        toc_data.append({'level': level, 'text': clean_text, 'id': href,
                         'title': bool(title_header and title_header.start() <= match.start() < title_header.end())})

    pieces.append(html_content[copied_to:])
    html_content = ''.join(pieces)
    toc_html = generate_simple_toc_html(toc_data)

    toc_content_pattern = r'(<div[^>]*class="toc-content[^"]*"[^>]*>).*?(</div>)'
    if re.search(toc_content_pattern, html_content, re.DOTALL):
        html_content = re.sub(
            toc_content_pattern,
            lambda m: m.group(1) + toc_html + m.group(2),
            html_content,
            flags=re.DOTALL
        )
        print(f"TOC inserted ({len(headings)} headings)")
    else:
        print("Warning: .toc-content div not found")
        return False

    try:
        with open(html_file, 'w', encoding='utf-8') as f:
            f.write(html_content)
        return True
    except Exception as e:
        print(f"Error saving HTML file: {e}")
        return False


def add_toc(temp_dir):
    """Add TOC to book.html"""
    print("=== Adding Table of Contents ===")

    book_file = os.path.join(temp_dir, 'book.html')
    if not os.path.exists(book_file):
        print("Warning: book.html not found, skipping TOC")
        return False

    written = insert_toc_with_bs4(book_file) if BS4_AVAILABLE else insert_toc_with_regex(book_file)
    if written:
        _record_outputs(temp_dir, "book.html")
    return written


# =============================================================================
# Step 6.5: Bilingual page (when the temp dir has bilingual.json)
# =============================================================================

BILINGUAL_PAGE = "book_bilingual.html"
_PAIR_SENTINEL = "<!--tb-pair-{}-->"
_PAIR_SENTINEL_RE = re.compile(r'<!--tb-pair-(\d+)-->\n?')
# Pandoc 3.1 writes <aside id="footnotes">; Pandoc 3.9 gives the id the
# --id-prefix too: <section id="src-footnotes">.
_FOOTNOTES_RE = re.compile(r'<(aside|section) id="(?:[\w-]+-)?footnotes"(?=[^>]*role="doc-endnotes")(.*?)</\1>\s*\Z',
                           re.DOTALL)
_FOOTNOTES_ID_RE = re.compile(r' id="(?:[\w-]+-)?footnotes"')
_HEADING_TAG_RE = re.compile(r'<h([1-6])\b[^>]*>(.*?)</h\1>', re.DOTALL | re.IGNORECASE)
_NOTE_REF_RE = re.compile(r'<a\b[^>]*class="footnote-ref"[^>]*>.*?</a>', re.DOTALL)
_VOID_TAGS = frozenset('area base br col embed hr img input link meta param source track wbr'.split())
# HTML lets these be left open, so they do not count when checking that tags close.
_OPTIONAL_END_TAGS = frozenset('p li dt dd tr td th thead tbody tfoot colgroup option optgroup rt rp'.split())
# The page is template.html with a wider body and these rules.
_PAIR_STYLES = """
        /* 原文译文对照：宽屏左右两栏，同一行取两边较高的一侧 */
        .pair {
            display: grid;
            grid-template-columns: minmax(0, 1fr) minmax(0, 1fr);
            column-gap: $tb-space-12$;
            align-items: start;
            padding: $tb-space-2$ 0;
            scroll-margin-top: $tb-space-4$;
        }

        .pair > div {
            min-width: 0;
        }

        .pair > div > :first-child {
            margin-top: 0;
        }

        /* 段距交给 .pair 的上下留白，一屏能多放几段 */
        .pair > div > :last-child {
            margin-bottom: 0;
        }

        .pair p {
            margin-bottom: $tb-space-4$;
        }

        /* 章节标题前多留些空 */
        .pair > div > h1:first-child, .pair > div > h2:first-child {
            padding-top: $tb-space-6$;
        }

        /* 用反斜杠硬换行的诗渲染成带 <br> 的段落，和列表项、脚注里的段落一样不缩进 */
        .pair p:has(> br), .pair li p {
            text-indent: 0;
        }

        .pair .src {
            color: $tb-secondary$;
        }

        .pair .src p {
            text-indent: 0;
        }

        .pair.figure, .pair.preserved {
            grid-template-columns: minmax(0, 1fr);
        }

        .pair .original-label {
            color: $tb-secondary$;
            font-size: $tb-type-small$;
            justify-self: start;
            border-bottom: $tb-hairline$ solid currentColor;
            margin-bottom: $tb-space-2$;
        }

        .pair.notes {
            margin-top: $tb-space-12$;
            font-size: $tb-type-secondary$;
        }

        /* 窄屏上下对照：原文在上，灰色小字；原文标题缩成一行小字，不带横线 */
        @media (max-width: $tb-stack$) {
            .pair {
                grid-template-columns: minmax(0, 1fr);
                row-gap: $tb-space-2$;
                padding: $tb-space-3$ 0;
            }

            .pair .src {
                font-size: $tb-type-secondary$;
            }

            .pair .src h1, .pair .src h2, .pair .src h3, .pair .src h4, .pair .src h5, .pair .src h6 {
                font-size: $tb-type-base$;
                color: $tb-secondary$;
                border-bottom: none;
                padding-bottom: 0;
                margin-bottom: 0;
            }

            .pair > div > h1:first-child, .pair > div > h2:first-child {
                padding-top: $tb-space-4$;
            }

            .pair > .tgt > h1:first-child, .pair > .tgt > h2:first-child {
                padding-top: 0;
            }

            .book-title h1 {
                margin-bottom: $tb-space-4$;
            }
        }

        /* 中日韩那一栏（看栏上的 lang）：没有真斜体，浏览器只能硬拉斜，改用正体；
           诗和引文不缩进；强调用着重号 */
        .pair blockquote:lang(zh), .pair blockquote:lang(ja), .pair blockquote:lang(ko),
        .pair em:lang(zh), .pair em:lang(ja), .pair em:lang(ko),
        .pair i:lang(zh), .pair i:lang(ja), .pair i:lang(ko) {
            font-style: normal;
        }

        .pair blockquote:lang(zh) p, .pair blockquote:lang(ja) p, .pair blockquote:lang(ko) p {
            text-indent: 0;
        }

        .pair em:lang(zh), .pair em:lang(ja), .pair em:lang(ko),
        .pair i:lang(zh), .pair i:lang(ja), .pair i:lang(ko) {
            -webkit-text-emphasis: filled dot;
            text-emphasis: filled dot;
            -webkit-text-emphasis-position: under right;
            text-emphasis-position: under right;
        }

        /* 各栏的字体与对齐 */

        .book-title h1:empty {
            display: none;
        }

        /* Both columns have room for the contents button from the first
           side-by-side width. The narrow page uses the shared corner button. */
        @media screen and (min-width: $tb-columns$) {
            body {
                padding-left: $tb-rail$;
                padding-right: $tb-rail$;
            }
        }

        @media screen and (min-width: $tb-side$) {
            .toc-overlay {
                display: none;
            }

            body.toc-open {
                margin-left: max($tb-panel-offset$, (100% - $tb-spread$) / 2);
                overflow: visible;
            }
        }
"""
_BILINGUAL_CSS = expand_tokens(_PAIR_STYLES, themed=True)
# Where build_bilingual_page puts the font and alignment rules of the page's columns.
_COLUMN_FONTS = '        /* 各栏的字体与对齐 */\n'
_TEMPLATE_EDITS = (
    (f"body {{ max-width: {TOKENS['page']}; }}", f"body {{ max-width: {TOKENS['spread']}; }}"),
    ('</style>', _BILINGUAL_CSS + '    </style>'),
    ('<!-- 目录内容将插入到这里 -->', '$toc$'),
    ('$body$', '<header class="book-title"><h1>$title$</h1></header>\n    $body$'),
)


# Tried before the generic serif, which on a system without FangSong can be
# a blurry bitmap face.
_CHINESE_SERIF_FALLBACKS = {
    'Hans': "'Songti SC', 'STSong', 'Noto Serif CJK SC', 'Source Han Serif SC', 'Noto Serif SC', 'SimSun'",
    'Hant': "'Songti TC', 'Noto Serif CJK TC', 'Source Han Serif TC', 'Noto Serif TC', 'PMingLiU'",
}
# template.html gives these the page's font by name, so a column's font has to name them too.
_FONT_ELEMENTS = ('', ' h1', ' h2', ' h3', ' h4', ' h5', ' h6', ' p', ' blockquote')
# template.html justifies these; a column in a language written with spaces sets them ragged.
_ALIGN_ELEMENTS = (' p', ' li', ' blockquote')
_CJK_LANGS = ('zh', 'ja', 'ko')


def _column_fonts(columns, page_family):
    """CSS for each column of the page, (side, language tag), whose page font
    is page_family.

    A Chinese column gets the Chinese font list with serif Chinese faces
    before the generic serif. A column not known to be Chinese, Japanese or
    Korean (its tag may be empty) is set ragged right, as justified narrow
    columns of words open wide gaps, and, when the page's font is a CJK one,
    gets the Western serif faces first, so that its letters are not the CJK
    font's own; CJK text in it still falls through to the page's font."""
    western = LANG_CONFIG['en']['font_family']
    rules = []

    def rule(elements, side, declarations):
        selectors = ', '.join(f'.pair > .{side}{element}' for element in elements)
        body = ''.join(f"            {name}: {value};\n" for name, value in declarations)
        rules.append(f"        {selectors} {{\n{body}        }}\n")

    for side, tag in columns:
        primary = tag.split('-')[0].lower() if tag else ''
        if primary == 'zh':
            script = 'Hant' if _is_traditional_chinese(tag) else 'Hans'
            family = LANG_CONFIG['zh']['font_family']
            rule(_FONT_ELEMENTS, side,
                 [('font-family', f"{family[:-len('serif')]}{_CHINESE_SERIF_FALLBACKS[script]}, serif")])
        elif primary not in _CJK_LANGS:
            if page_family != western:
                rule(_FONT_ELEMENTS, side, [('font-family', f"{western[:-len('serif')]}{page_family}")])
            rule(_ALIGN_ELEMENTS, side, [('text-align', 'left'), ('-webkit-hyphens', 'auto'),
                                         ('hyphens', 'auto')])
    return ''.join(rules)


def bilingual_template():
    """template.html made into the bilingual page's template. Raises ValueError
    when template.html no longer has a place this edits."""
    with open(os.path.join(SCRIPT_DIR, 'template.html'), encoding='utf-8') as f:
        text = reader_template(f.read())
    for old, new in _TEMPLATE_EDITS:
        if text.count(old) != 1:
            raise ValueError(f"template.html does not have {old!r} exactly once")
        text = text.replace(old, new)
    return text


class _HtmlShape(HTMLParser):
    """Whether an HTML fragment closes the tags it opens, in order, and the
    src of each image it shows, and whether it shows text outside a figcaption."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.open, self.closes_in_order, self.images, self.text, self.in_caption = [], True, [], False, 0

    def handle_starttag(self, tag, attrs):
        if tag == 'img':
            self.images.append(dict(attrs).get('src') or '')
        elif tag == 'figcaption':
            self.in_caption += 1
        if tag not in _VOID_TAGS and tag not in _OPTIONAL_END_TAGS:
            self.open.append(tag)

    def handle_endtag(self, tag):
        if tag == 'figcaption':
            self.in_caption -= 1
        if tag in _VOID_TAGS or tag in _OPTIONAL_END_TAGS:
            return
        if self.open and self.open[-1] == tag:
            self.open.pop()
        else:
            self.closes_in_order = False

    def handle_data(self, data):
        if data.strip() and self.in_caption <= 0:
            self.text = True


def _html_shape(html):
    """(whether html's tags close in order, the src of its images when images are all it shows, else None)."""
    shape = _HtmlShape()
    shape.feed(html)
    shape.close()
    # A comment left open would hide the rest of the page.
    comment_open = '<!--' in re.sub(r'<!--.*?-->', '', html, flags=re.DOTALL)
    return (shape.closes_in_order and not shape.open and not comment_open,
            shape.images if shape.images and not shape.text else None)


def _image_sources(html):
    return _html_shape(html)[1]


def _read_chunks(temp_dir, names, marked):
    """[(name, source, translation, marked)] for the book's chunks, in order."""
    chunks = []
    for name in names:
        source = read_output_text(os.path.join(temp_dir, name))
        translation = read_output_text(os.path.join(temp_dir, f"output_{name}"))
        if source is None or translation is None:
            raise ValueError(f"cannot read {name} or output_{name}")
        chunks.append((name, source, translation, name in marked))
    return chunks


def _check_complete(temp_dir, chunks, paired):
    """Raise ValueError unless the pairs hold the whole book: on the source side
    every chunk without its markers, on the translation side output.md."""
    sources = strip_book([source for _, source, _, _ in chunks], [m for _, _, _, m in chunks])
    for (name, _, _, _), source, chunk in zip(chunks, sources, paired):
        if '\n'.join(line for pair in chunk.pairs for line in pair[0]) != source:
            raise ValueError(f"the source side does not hold the whole of {name}")
    translations = ''.join(_trim_markdown('\n'.join(line for pair in chunk.pairs for line in pair[1])) + '\n\n'
                           for chunk in paired)
    with open(os.path.join(temp_dir, 'output.md'), encoding='utf-8') as f:
        if f.read() != translations:
            raise ValueError("the translation side is not the whole of output.md; build again to merge "
                             "the translations into output.md")


def _render_side(markdowns, prefix):
    """Render one side of the page with pandoc in one run.

    Returns (one HTML fragment per Markdown text, or None, the side's
    footnotes or '', the indexes of the texts whose HTML does not close its
    tags or that ran into the next text). Each side numbers its own footnotes,
    and prefix keeps its ids apart from the other side's. Raises ValueError
    when pandoc fails.
    """
    text = ''.join(f"{_PAIR_SENTINEL.format(i)}\n\n{md}\n\n" for i, md in enumerate(markdowns))
    cmd = ['--from', 'markdown+smart+east_asian_line_breaks+ascii_identifiers',
           '--to', 'html5', '--mathml', f'--id-prefix={prefix}-']
    try:
        result = run_pandoc(cmd, input_text=text, document=True)
    except TimedOut as e:
        raise ValueError(f"pandoc timed out after {e.timeout} seconds") from e
    except subprocess.CalledProcessError as e:
        raise ValueError(f"pandoc failed: {e.stderr.strip()}") from e
    html = result.stdout
    if markdowns and not html.strip():
        raise ValueError("pandoc returned no bilingual HTML")
    notes = ''
    found = _FOOTNOTES_RE.search(html)
    if found:
        notes = _FOOTNOTES_ID_RE.sub(f' id="{prefix}-footnotes"', found.group(0), 1)
        html = html[:found.start()]
    pieces = _PAIR_SENTINEL_RE.split(html)
    numbers = [int(i) for i in pieces[1::2]]
    if pieces[0].strip():
        return None, '', {0}
    if numbers != list(range(len(markdowns))):
        lost = next((k for k, number in enumerate(numbers) if number != k), len(numbers))
        return None, '', {max(lost - 1, 0)}
    bodies = [piece.strip() for piece in pieces[2::2]]
    unclosed = {i for i, body in enumerate(bodies) if not _html_shape(body)[0]}
    return [_html_separators(body) for body in bodies], notes, unclosed


def _unit_pairs(unit, paired, whole):
    """The (source, translation) Markdown pairs of a run of chunks (unit)."""
    if len(unit) == 1 and unit[0] not in whole:
        return [(_trim_markdown('\n'.join(source)), _trim_markdown('\n'.join(translation)))
                for source, translation in paired[unit[0]].pairs]
    return [('\n\n'.join(_trim_markdown('\n'.join(paired[i].source)) for i in unit),
             '\n\n'.join(_trim_markdown('\n'.join(paired[i].translation)) for i in unit))]


def _render_pairs(paired):
    """Render every pair, pairing a chunk as a whole when one of its pairs
    does not render on its own, and a chunk with the next when it does not
    either (a code block, fenced div, table or HTML element that runs across
    them).

    Returns (units: runs of chunk indexes, [(unit index, source HTML,
    translation HTML)], source notes, translation notes, {chunk index: why it
    is paired as a whole}). Raises ValueError when the book does not render
    in pairs at all."""
    units = [[i] for i in range(len(paired))]
    whole = {i: chunk.problem for i, chunk in enumerate(paired) if chunk.problem}
    for _ in range(2 * len(paired) + 1):
        flat = [(u, src, tgt) for u, unit in enumerate(units) for src, tgt in _unit_pairs(unit, paired, whole)]
        sources, source_notes, source_bad = _render_side([src for _, src, _ in flat], 'src')
        targets, target_notes, target_bad = _render_side([tgt for _, _, tgt in flat], 'tgt')
        bad = sorted(source_bad | target_bad)
        if not bad:
            # Footnote-only pairs have moved to the notes. Index just the
            # visible rows so adjacent originals share a single label.
            rows = [(u, src, tgt) for (u, _, _), src, tgt in zip(flat, sources, targets) if src or tgt]
            return units, rows, source_notes, target_notes, whole
        u = flat[bad[0]][0]
        if len(units[u]) == 1 and units[u][0] not in whole:
            whole[units[u][0]] = "a pair does not render on its own (HTML left open)"
            continue
        if len(units) == 1:
            raise ValueError("the book's HTML does not close its tags, so it cannot be shown in pairs")
        first = u if u + 1 < len(units) else u - 1
        merged = units[first] + units[first + 1]
        units[first:first + 2] = [merged]
        names = [paired[i].name for i in merged]
        for i in merged:
            others = ', '.join(name for name in names if name != paired[i].name)
            whole[i] = (f"paired with {others} as a whole: a code block, fenced div, table or HTML element "
                        f"runs across them")
    raise ValueError("the pairs do not render on their own")


def _lang_tag(tag):
    tag = (tag or '').replace('_', '-')
    return tag if tag and _LANG_TAG_RE.fullmatch(tag) else ''


def _lang_attribute(tag):
    tag = _lang_tag(tag)
    return f' lang="{tag}"' if tag else ''


class _LocalLinks(HTMLParser):
    """The anchors and links of a row, including its two column prefixes."""

    def __init__(self, source, translation):
        super().__init__()
        self.ids = set()
        self.targets = set()
        self.feed(source)
        self.feed(translation)
        self.close()

    def handle_starttag(self, tag, attrs):
        for key, value in attrs:
            if key == 'id' and value:
                self.ids.add(value)
            elif key in ('href', 'xlink:href') and value and value.startswith('#'):
                self.targets.add(unquote(value[1:]))


def _shared_original_rows(rendered, kept_units, source_notes, target_notes):
    """Share identical rows only when neither side needs a separate link.

    Pandoc prefixes even plain headings' ids by side. Keep both renderings
    for incoming links to a target id, outgoing internal links, or differences
    in the rendered text (for example, separately numbered footnotes).
    """
    if not kept_units:
        return set()
    targets = _LocalLinks(source_notes, target_notes).targets
    candidates = {}
    for i, (u, src, tgt) in enumerate(rendered):
        links = _LocalLinks(src, tgt)
        targets.update(links.targets)
        if u in kept_units and not links.targets and src.replace(' id="src-', ' id="tgt-') == tgt:
            candidates[i] = links.ids
    return {i for i, ids in candidates.items() if ids.isdisjoint(targets)}


def build_bilingual_page(temp_dir, title, lang_cfg, author=None, source_lang=None, overlay=None):
    """Write book_bilingual.html: source and translation side by side, paragraph by paragraph.

    Returns (status, why): FORMAT_OK, FORMAT_SKIPPED when pandoc is not
    installed or there are no chunks to make it from, or FORMAT_FAILED. The
    page is OK only when its source side holds every chunk without markers and
    its translation side all of output.md, every pair's HTML closes its tags,
    and there is at least one pair; it is written under another name first and
    renamed only then, so a page that fails leaves the earlier one as it was.
    A chunk whose markers do not pair it paragraph by paragraph is one pair as
    a whole, and the build lists it; that does not fail the page.
    """
    print("=== Making the bilingual page ===")
    try:
        names = list_chunk_files(temp_dir)
        if not names:
            print(f"Skipping {BILINGUAL_PAGE} - no chunk files to make it from (--cleanup deletes them)")
            return FORMAT_SKIPPED, "no chunk files"
        available = check_pandoc_available(raise_on_error=True)
    except TimedOut as e:
        why = f"pandoc version check timed out after {e.timeout} seconds"
        print(f"Cannot make {BILINGUAL_PAGE}: {why}")
        return FORMAT_TIMED_OUT, why
    except (OSError, ValueError) as e:
        print(f"Cannot make {BILINGUAL_PAGE}: {e}")
        return FORMAT_FAILED, str(e)
    if not available:
        print(f"Skipping {BILINGUAL_PAGE} - pandoc not found")
        return FORMAT_SKIPPED, "pandoc is not installed"
    partial = os.path.join(temp_dir, BILINGUAL_PAGE + '.partial')
    try:
        marked = load_record(temp_dir) or frozenset()
        chunks = _read_chunks(temp_dir, names, marked)
        paired = pair_book(chunks)
        _check_complete(temp_dir, chunks, paired)
        preserved = preserved_ids(temp_dir)
        tables = _FigureTables(source_lang, lang_cfg['lang_attr'], overlay)
        if any('.figure-text' in src for _, src, _, _ in chunks):
            # The completeness check above uses the original manuscripts. Only
            # the rendering copies have their two lists combined into one table.
            paired = pair_book(list(tables.prepare(chunks, preserved)))
        units, rendered, source_notes, target_notes, whole = _render_pairs(paired)
        kept = {i for i, chunk in enumerate(paired) if chunk_id_from_file_name(chunk.name) in preserved}
        kept_units = {u for u, unit in enumerate(units) if kept.issuperset(unit)}
        shared = _shared_original_rows(rendered, kept_units, source_notes, target_notes)

        # Empty when the source language is unknown, so the source column does
        # not take the translation's language from <html>.
        src_tag, tgt_tag = _lang_tag(source_lang), _lang_tag(lang_cfg['lang_attr'])
        src_lang = f' lang="{src_tag}"'
        tgt_lang = _lang_attribute(tgt_tag)
        rows, toc_data = [], []
        for row, (u, src_html, tgt_html) in enumerate(rendered):
            row_id = f"p{row + 1}"
            for level, heading in _HEADING_TAG_RE.findall(tgt_html):
                text = ' '.join(re.sub(r'<[^>]+>', '', _NOTE_REF_RE.sub('', heading)).split())
                if text:
                    toc_data.append({'level': int(level), 'text': text, 'id': row_id})
            classes = 'pair' + (' whole' if any(i in whole for i in units[u]) else '')
            # A preserved image follows the same link and language rules as
            # preserved text. Never collapse mixed source/translation units.
            images = _image_sources(src_html) if kept.isdisjoint(units[u]) else None
            if row in shared:
                label = ('' if row - 1 in shared else
                         f'<span class="original-label">{lang_cfg["original_label"]}</span>')
                rows.append(f'<div class="{classes} preserved" id="{row_id}">\n{label}\n'
                            f'<div class="src"{src_lang}>\n{src_html}\n</div>\n</div>')
            elif images and images == _image_sources(tgt_html):
                rows.append(f'<div class="{classes} figure" id="{row_id}">\n'
                            f'<div class="tgt"{tgt_lang}>\n{tgt_html}\n</div>\n</div>')
            else:
                row_lang = src_lang if u in kept_units else tgt_lang
                rows.append(f'<div class="{classes}" id="{row_id}">\n<div class="src"{src_lang}>\n{src_html}\n'
                            f'</div>\n<div class="tgt"{row_lang}>\n{tgt_html}\n</div>\n</div>')
        if not rows:
            raise ValueError("no pair shows anything")
        if source_notes or target_notes:
            rows.append(f'<div class="pair notes">\n<div class="src"{src_lang}>\n{source_notes}\n</div>\n'
                        f'<div class="tgt"{tgt_lang}>\n{target_notes}\n</div>\n</div>')

        fonts = _COLUMN_FONTS + _column_fonts((('src', src_tag), ('tgt', tgt_tag)), lang_cfg['font_family'])
        if not apply_template_to_html(tables.expand('\n'.join(rows)), None, partial, title, lang_cfg, author,
                                      toc_html=generate_simple_toc_html(toc_data),
                                      template_text=bilingual_template().replace(_COLUMN_FONTS, fonts),
                                      overlay=overlay):
            raise ValueError("the template could not be applied")
        if not _check_generated_html_sanity(partial):
            raise ValueError("it failed the image check above")
        os.replace(partial, os.path.join(temp_dir, BILINGUAL_PAGE))
    except (OSError, ValueError) as e:
        print(f"Cannot make {BILINGUAL_PAGE}: {e}")
        return FORMAT_FAILED, str(e)
    finally:
        if os.path.lexists(partial):
            os.remove(partial)
    _record_outputs(temp_dir, BILINGUAL_PAGE)

    print(f"Generated: {BILINGUAL_PAGE} ({len(rendered)} pairs from {len(chunks)} chunks)")
    if not marked:
        print("  The chunks have no paragraph markers (the book was split without bilingual), "
              "so each chunk is paired as a whole.")
    elif whole:
        print(f"  {len(whole)} chunk(s) paired as a whole, because they do not pair "
              f"paragraph by paragraph:")
        for i in sorted(whole):
            print(f"    {paired[i].name}: {whole[i]}")
    prefixed = [(chunk.name, chunk.prefixed) for chunk in paired if chunk.prefixed]
    if prefixed:
        print(f"  {len(prefixed)} chunk(s) have a line number in front of marker lines in the "
              f"translation; check them, other lines may have one too:")
        for name, count in prefixed:
            print(f"    {name}: {count} marker line(s)")
    return FORMAT_OK, None


# =============================================================================
# Step 7: Generate DOCX/EPUB/PDF with error transparency
# =============================================================================

FORMAT_OK = "OK"
FORMAT_SKIPPED = "SKIPPED"
FORMAT_FAILED = "FAILED"
FORMAT_TIMED_OUT = "FAILED (timed out)"
FORMAT_PDF_BLOCKED = "FAILED (macOS sandbox)"
FORMAT_STOPPED = "FAILED (stopped by a signal)"
# How much of calibre_html_publish.py's output a failed format shows; it
# ends with the end of Calibre's own output.
PUBLISH_OUTPUT_LINES = 40
# The exit status of a build in which a format failed. 1 is a build that
# stopped before the formats, and 2 is argparse's usage error.
EXIT_FORMATS_FAILED = 3
# Seconds on top of Calibre's own limit for the publisher to prepare the
# inputs, finish the output and remove its working directory.
PUBLISHER_OVERHEAD = 60
# How long calibre_html_publish.py gets, once interrupted, to stop Calibre and
# remove its working directory before it is killed.
PUBLISHER_STOP_WAIT = 60


class CalibreOnce:
    """Looks for Calibre once, when a format first needs it, and remembers what it found."""

    def __init__(self):
        self.looked = False
        self.path = None
        self.problem = None

    def find(self):
        if not self.looked:
            self.looked = True
            try:
                self.path = find_calibre_convert()
            except CalibreProblem as e:
                self.problem = str(e)
        return self.path


def _print_publisher_output(result):
    # A signal can arrive before the runner has opened its pipes.
    for output in (getattr(result, "stdout", ""), getattr(result, "stderr", "")):
        for line in output.rstrip().splitlines()[-PUBLISH_OUTPUT_LINES:]:
            print(f"  {line}")


def generate_format(html_file, temp_dir, output_ext, lang_attr, cover=None, calibre=None):
    """Generate a specific format using calibre_html_publish.py.

    Returns FORMAT_OK when the file was made, or is there and not older than
    what it is made from; FORMAT_SKIPPED when it has to be made and Calibre is
    not installed; FORMAT_TIMED_OUT when Calibre or its publisher ran out of time;
    FORMAT_PDF_BLOCKED when the macOS sandbox cannot render the PDF;
    FORMAT_STOPPED when SIGTERM or SIGHUP stopped the publisher; and
    FORMAT_FAILED otherwise. calibre, a CalibreOnce, is shared by the formats
    of one build.
    """
    calibre = calibre or CalibreOnce()
    name = f"book{output_ext}"
    output_file = os.path.join(temp_dir, name)
    cover = cover if output_ext == '.epub' else None
    if cover and not os.path.isfile(cover):
        print(f"Cannot make {output_ext}: cover image not found: {cover}")
        return FORMAT_FAILED

    if os.path.exists(output_file):
        output_mtime = os.path.getmtime(output_file)

        # Check if source HTML is newer
        html_newer = os.path.getmtime(html_file) > output_mtime

        # Check if any image asset is newer (Calibre embeds these)
        images_newer = False
        images_dir = os.path.join(temp_dir, 'images')
        if os.path.isdir(images_dir):
            for img in os.listdir(images_dir):
                img_path = os.path.join(images_dir, img)
                if os.path.isfile(img_path) and os.path.getmtime(img_path) > output_mtime:
                    images_newer = True
                    break

        cover_newer = bool(cover and os.path.getmtime(cover) > output_mtime)

        if not html_newer and not images_newer and not cover_newer:
            file_size = os.path.getsize(output_file)
            print(f"Skipping {output_ext} - already exists and up to date ({file_size:,} bytes)")
            return FORMAT_OK
        else:
            reasons = []
            if html_newer:
                reasons.append("source HTML changed")
            if images_newer:
                reasons.append("image assets changed")
            if cover_newer:
                reasons.append("cover image changed")
            print(f"Rebuilding {output_ext} - {', '.join(reasons)}")

    publish_script = os.path.join(SCRIPT_DIR, "calibre_html_publish.py")
    if not os.path.exists(publish_script):
        print(f"Cannot make {output_ext}: calibre_html_publish.py not found at {publish_script}")
        return FORMAT_FAILED

    calibre_path = calibre.find()
    if calibre.problem:
        print(f"Cannot make {output_ext}: {calibre.problem}")
        return FORMAT_FAILED
    if not calibre_path:
        print(f"Skipping {output_ext} - Calibre ebook-convert not found")
        return FORMAT_SKIPPED

    timeout = calibre_timeout(html_file)
    # The publisher can still time out cleaning up after it writes the file.
    # Keep each attempt beside the output until we know it exited successfully.
    try:
        stage = OwnDir.make_temp(".publish-", dir=temp_dir)
    except OSError as e:
        print(f"Cannot make {output_ext}: could not create a staging directory: {e}")
        return FORMAT_FAILED
    try:
        # The filtered PATH may no longer contain the Python that started this build.
        cmd = [sys.executable, publish_script, html_file, "-o", os.path.join(stage.path, name),
               "--lang", lang_attr, "--calibre", calibre_path, "--timeout", str(timeout)]
        if cover:
            cmd.extend(["--cover", cover])
        publisher_timeout = timeout + PUBLISHER_OVERHEAD
        print(f"Making {output_ext} with Calibre (time limit: {timeout} seconds), "
              f"publisher time limit including setup: {publisher_timeout} seconds", flush=True)
        # Give the publisher time to stop its separate Calibre session.
        # Background shells may ignore SIGINT even before Python starts.
        result = run_tree(cmd, publisher_timeout, env=publisher_environment(),
                          stop_signal=signal.SIGTERM, stop_wait=PUBLISHER_STOP_WAIT)
    except (KeyboardInterrupt, Terminated) as e:
        _print_publisher_output(e)
        raise
    except TimedOut as e:
        print(f"Failed to generate {output_ext} (calibre_html_publish.py timed out after {e.timeout} seconds):")
        _print_publisher_output(e)
        return FORMAT_TIMED_OUT
    except OSError as e:
        print(f"Cannot make {output_ext}: calibre_html_publish.py could not be started: {e}")
        return FORMAT_FAILED
    else:
        if result.returncode == 0:
            try:
                _publish_staged(stage, name, output_file)
            except OSError as e:
                print(f"Cannot make {output_ext}: could not publish staged {name}: {e}")
                _print_publisher_output(result)
                return FORMAT_FAILED
            _record_outputs(temp_dir, name)
            if output_ext == ".pdf" and OFFSCREEN_NOTICE in result.stdout.splitlines():
                print(OFFSCREEN_NOTICE)
            return FORMAT_OK
    finally:
        try:
            stage.remove()
        except OSError as e:
            print(f"Warning: could not remove staging directory {stage.path}: {e}")

    print(f"Failed to generate {output_ext} (calibre_html_publish.py exited {result.returncode}):")
    _print_publisher_output(result)
    if result.returncode == EXIT_PDF_BLOCKED and output_ext == ".pdf":
        return FORMAT_PDF_BLOCKED
    if result.returncode == EXIT_TIMED_OUT:
        return FORMAT_TIMED_OUT
    if result.returncode in {code for s in TERMINATING_SIGNALS for code in (128 + s, -s)}:
        return FORMAT_STOPPED
    return FORMAT_FAILED


def _metadata_title(title):
    """Drop the 《》 a Chinese title is often wrapped in.

    Readers show the metadata title in page headers and library views, where
    书名号 look wrong; they belong around a title quoted inside prose.
    """
    title = title.strip()
    if title.startswith('《') and title.endswith('》') and title.count('《') == 1:
        title = title[1:-1].strip()
    return title


FORMAT_EXTS = ('.docx', '.epub', '.pdf')


def generate_formats(temp_dir, lang_attr, cover=None):
    """Generate DOCX, EPUB, and PDF; print a summary and return {ext: status}.

    Each status is the result of generate_format() for that format alone.
    """
    print("=== Generating output formats ===")

    html_file = os.path.join(temp_dir, "book_doc.html")
    if not os.path.exists(html_file):
        html_files = glob.glob(os.path.join(glob.escape(temp_dir), "*.html"))
        if html_files:
            html_file = max(html_files, key=os.path.getmtime)
        else:
            print("Cannot make any format: no HTML files found for format generation")
            return {ext: FORMAT_FAILED for ext in FORMAT_EXTS}

    results = {}
    calibre = CalibreOnce()
    for ext in FORMAT_EXTS:
        status = generate_format(html_file, temp_dir, ext, lang_attr, cover=cover, calibre=calibre)
        if status == FORMAT_FAILED and ext == '.pdf' and calibre.path:
            # Calibre's PDF renderer (Qt WebEngine) fails intermittently on
            # macOS with GPU backend errors; a second run usually succeeds.
            # A conversion that timed out or was stopped is not tried again.
            print("Retrying .pdf once")
            status = generate_format(html_file, temp_dir, ext, lang_attr, cover=cover, calibre=calibre)
        results[ext] = status

    print("\nFormat results:")
    for ext, status in results.items():
        if status == FORMAT_OK:
            print(f"  {ext}: {status} ({os.path.getsize(os.path.join(temp_dir, 'book' + ext)):,} bytes)")
        elif status == FORMAT_SKIPPED:
            print(f"  {ext}: {status} (Calibre is not installed)")
        else:
            print(f"  {ext}: {status}")
    if FORMAT_SKIPPED in results.values():
        print("Install Calibre (https://calibre-ebook.com/) to make DOCX, EPUB and PDF.")
    return results


# Files the pipeline keeps in temp_dir under the name the HTML alias of these
# stems would take.
_RESERVED_EXPORT_STEMS = {
    "figure_preview": "figure_preview.html",
    "book_doc": "book_doc.html",
    "book_bilingual": "book_bilingual.html",
    "input": "input.html",
    "output": "output.html",
}

# What a build writes besides the export copies; the next build regenerates
# all of them.
BUILD_OUTPUTS = ("book.html", "book_doc.html", "output.html", "book.docx", "book.epub", "book.pdf",
                 "book_bilingual.html", "figure_preview.html")

# Where builds record each output and export copy they write, so that
# --delete-outputs can tell those files from others under the same names.
OUTPUTS_RECORD = "build_outputs.json"

# Builds before OUTPUTS_RECORD listed only the names of their export copies here.
EXPORT_COPIES_FILE = "export_copies.json"

# The usual file name limit (NAME_MAX), in bytes.
_MAX_FILE_NAME_BYTES = 255


def _validate_export_name(name, label='--export-name', bilingual=False):
    """Validate an export filename stem. Keep aliases inside temp_dir.

    The copy of book_bilingual.html, the longest copy name, counts only with bilingual.
    """
    if not name or not name.strip():
        raise ValueError(f"{label} must not be empty")
    if '\x00' in name or '/' in name or '\\' in name:
        raise ValueError(f"{label} must be a filename stem, not a path")
    stem = name.strip()
    try:
        size = len(os.fsencode(stem))
    except UnicodeError:
        raise ValueError(f"{label} contains characters a file name cannot hold") from None
    # Each copy name must fit in a file name. Fail here, before anything is built,
    # not at the copies once every format is done.
    longest_suffix = max((suffix for src, suffix in _export_copy_names("").items()
                          if bilingual or src != BILINGUAL_PAGE), key=len)
    room = _MAX_FILE_NAME_BYTES - len(longest_suffix)
    if size > room:
        raise ValueError(f"{label} is too long: it takes {size} bytes in UTF-8, so its "
                         f"{longest_suffix} copy would need a {size + len(longest_suffix)}-byte file "
                         f"name, and a file name can take {_MAX_FILE_NAME_BYTES}; shorten it to {room} "
                         f"bytes or fewer, such as {room // 3} CJK characters")
    # Check case-insensitively so the same names are safe on macOS/Windows.
    reserved = _RESERVED_EXPORT_STEMS.get(stem.casefold())
    if reserved:
        raise ValueError(f"{label} would overwrite {reserved}, which the pipeline keeps "
                         f"in the temp dir; choose another name")
    return stem


def _export_copy_names(stem):
    """Map each canonical output to the name of its copy for this stem."""
    return {
        "book.html": f"{stem}.html",
        "book_doc.html": f"{stem}_doc.html",
        "book.docx": f"{stem}.docx",
        "book.epub": f"{stem}.epub",
        "book.pdf": f"{stem}.pdf",
        "book_bilingual.html": f"{stem}_bilingual.html",
    }


def _export_copy_path(temp_dir, name):
    """Return temp_dir/name if some valid export name gives a copy called name, else None."""
    def made_with(src, suffix):
        stem = name[:-len(suffix)]
        try:
            return (name.endswith(suffix)
                    and _validate_export_name(stem, bilingual=src == BILINGUAL_PAGE) == stem)
        except ValueError:
            return False

    if not any(made_with(src, suffix) for src, suffix in _export_copy_names("").items()):
        return None
    path = os.path.join(temp_dir, name)
    # A Windows drive prefix such as "D:" would still lead out of temp_dir.
    if os.path.dirname(os.path.abspath(path)) != os.path.abspath(temp_dir):
        return None
    return path


def _read_export_copies(temp_dir):
    """Return the names an earlier version listed in EXPORT_COPIES_FILE, or None if there is none.

    Raises ValueError if the file is there but unusable: not a regular file,
    not the JSON those builds wrote, or listing a name that no export copy in
    temp_dir has. A symlink or FIFO in its place is neither followed nor
    waited on.
    """
    try:
        data = _read_json_file(os.path.join(temp_dir, EXPORT_COPIES_FILE))
    except FileNotFoundError:
        return None
    names = data.get("copies") if isinstance(data, dict) else None
    if not isinstance(names, list) or not all(isinstance(name, str) for name in names):
        raise ValueError('"copies" is not a list of file names')
    bad = [name for name in names if not _export_copy_path(temp_dir, name)]
    if bad:
        raise ValueError("it lists names no export copy has: " + ", ".join(map(repr, bad)))
    return names


# Opens a file without following a symlink or waiting on a FIFO put in its place.
_NO_FOLLOW_OR_WAIT = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK


def _sha256_through(fd, size):
    """The SHA-256 of the file open as fd if it holds exactly size bytes, else None.

    It reads no more than size bytes, and a file that is longer, or grows
    while it is read, counts as holding something else.
    """
    digest, offset = hashlib.sha256(), 0
    while offset < size:
        chunk = os.pread(fd, min(1 << 20, size - offset), offset)
        if not chunk:
            return None
        digest.update(chunk)
        offset += len(chunk)
    return None if os.pread(fd, 1, size) else digest.hexdigest()


def _identity(fd):
    """What OUTPUTS_RECORD holds of the file open as fd: its size and SHA-256.

    --delete-outputs deletes a recorded file only while it still has both.
    None if the file changed size while it was read.
    """
    size = os.fstat(fd).st_size
    sha256 = _sha256_through(fd, size)
    return None if sha256 is None else {"size": size, "sha256": sha256}


class _RecordedFile(Own):
    """A file found under a recorded name, held open; unchanged() compares it with the record."""

    def __init__(self, fd, entry):
        super().__init__(fd)
        self.entry = entry

    def unchanged(self):
        return (self.fileno() is not None
                and _sha256_through(self.fileno(), self.entry["size"]) == self.entry["sha256"])


def _kind(mode):
    """What a file with this st_mode is, for messages."""
    kinds = [(stat.S_ISREG, "a regular file"), (stat.S_ISLNK, "a symlink"), (stat.S_ISDIR, "a directory"),
             (stat.S_ISFIFO, "a FIFO"), (stat.S_ISSOCK, "a socket")]
    return next((kind for is_kind, kind in kinds if is_kind(mode)), "a device")


def _is_identity(entry):
    return (isinstance(entry, dict) and set(entry) == {"size", "sha256"}
            and type(entry["size"]) is int and entry["size"] >= 0
            and isinstance(entry["sha256"], str) and re.fullmatch(r"[0-9a-f]{64}", entry["sha256"]) is not None)


def _read_json_file(path):
    """Return the JSON in the regular file at path.

    Raises FileNotFoundError if nothing is there, and ValueError if what is
    there is not a regular file, cannot be read or holds no JSON. A symlink or
    FIFO in its place is neither followed nor waited on.
    """
    try:
        fd = os.open(path, _NO_FOLLOW_OR_WAIT)
    except FileNotFoundError:
        raise
    except OSError as e:
        try:
            mode = os.lstat(path).st_mode
        except OSError:
            mode = stat.S_IFREG
        raise ValueError(e.strerror if stat.S_ISREG(mode) else f"it is {_kind(mode)}") from None
    try:
        found = os.fstat(fd)
        if not stat.S_ISREG(found.st_mode):
            raise ValueError(f"it is {_kind(found.st_mode)}")
        with open(fd, encoding='utf-8', errors='surrogateescape', closefd=False) as f:
            return json.load(f)
    except (OSError, ValueError) as e:
        raise ValueError(str(e)) from None
    finally:
        os.close(fd)


class _ReadingFolderError(ValueError):
    """A published edition cannot be used as a build cache."""


def _read_outputs_record(temp_dir, *, expected_assets=None):
    """Return {name: identity} from OUTPUTS_RECORD, or {} if temp_dir has none.

    Raises ValueError if it is there but unusable: not a regular file, not the
    JSON a build writes, or naming a file no build writes in temp_dir. A symlink
    or FIFO in its place is neither followed nor waited on.
    """
    try:
        data = _read_json_file(os.path.join(temp_dir, OUTPUTS_RECORD))
    except FileNotFoundError:
        return {}
    # Only the exporter can supply the exact set of media it just copied.
    # Never accept asset paths from a record as targets for --delete-outputs.
    if isinstance(data, dict) and "assets" in data and expected_assets is None:
        raise _ReadingFolderError("This is a reading folder. Use the working directory instead.")
    if expected_assets is not None:
        assets = data.pop("assets", None) if isinstance(data, dict) else None
        if (not isinstance(assets, dict) or set(assets) != set(expected_assets)
                or not all(_is_identity(entry) for entry in assets.values())):
            raise ValueError(f"missing or invalid media entries in {OUTPUTS_RECORD}")
    if not (isinstance(data, dict) and set(data) == {"version", "files"} and type(data["version"]) is int
            and data["version"] == 1 and isinstance(data["files"], dict)):
        raise ValueError('it is not {"version": 1, "files": {...}} as a build writes it')
    for name, entry in data["files"].items():
        if name not in BUILD_OUTPUTS and not _export_copy_path(temp_dir, name):
            raise ValueError(f"it names {name!r}, which is not a file a build writes")
        if not _is_identity(entry):
            raise ValueError(f"its entry for {name!r} is not what a build records")
    return data["files"]


def _unusable_record(reason):
    """Explain an OUTPUTS_RECORD that _read_outputs_record() rejected."""
    if isinstance(reason, _ReadingFolderError):
        return str(reason)
    return (f"{OUTPUTS_RECORD} cannot be used ({reason}). It records the files earlier builds "
            f"wrote, so that --delete-outputs deletes those and nothing else. Repair it, or "
            f"delete it; --delete-outputs then leaves the outputs of earlier builds for you to "
            f"delete.")


def _write_outputs_record(temp_dir, files, *, assets=None):
    record = {"version": 1, "files": files}
    if assets is not None:
        record["assets"] = assets
    data = json.dumps(record, ensure_ascii=False, indent=2, sort_keys=True) + '\n'
    _write_atomically(os.path.join(temp_dir, OUTPUTS_RECORD), data.encode('utf-8', 'surrogateescape'))


def _identity_at(path):
    """The identity of the regular file at path, or None if there is none or it changes while read."""
    try:
        fd = os.open(path, _NO_FOLLOW_OR_WAIT)
    except OSError:
        return None
    try:
        return _identity(fd) if stat.S_ISREG(os.fstat(fd).st_mode) else None
    except OSError:
        return None
    finally:
        os.close(fd)


def _record_outputs(temp_dir, *names, assets=None):
    """Record in OUTPUTS_RECORD the files in temp_dir named names, which the caller has just written.

    Call it only once a write has succeeded, and never for a file a step
    skipped: --delete-outputs deletes what is recorded while it is unchanged.
    A step that fails records nothing, so --delete-outputs leaves what it
    half-wrote. The entries of other files stay as they were. For a new
    reading folder, record its media separately and require every copy.
    """
    written = {name: _identity_at(os.path.join(temp_dir, name)) for name in names}
    found = {name: identity for name, identity in written.items() if identity is not None}
    if assets is not None:
        media = {name: _identity_at(os.path.join(temp_dir, name)) for name in assets}
        if len(found) != len(written) or None in media.values():
            raise OSError(f"could not identify every reading copy for {OUTPUTS_RECORD}")
        try:
            _write_outputs_record(temp_dir, found, assets=media)
        except OSError as e:
            raise OSError(f"could not write {OUTPUTS_RECORD}: {e}") from e
        return
    why = "it is not a regular file, or it changed while it was read"
    if found:
        try:
            files = _read_outputs_record(temp_dir)
            files.update(found)
            _write_outputs_record(temp_dir, files)
        except (OSError, ValueError) as e:
            found, why = {}, str(e)
    missed = [name for name in names if name not in found]
    if missed:
        print(f"Warning: could not record {', '.join(map(repr, missed))} in {OUTPUTS_RECORD} "
              f"({why}); --delete-outputs will leave {'it' if len(missed) == 1 else 'them'} "
              f"for you to delete.")


def export_named_aliases(temp_dir, export_name, bilingual=False):
    """Copy canonical outputs to optional user-facing filenames.

    Canonical artifacts remain untouched. The alias names use export_name as a
    filename stem, with book_doc.html receiving a _doc suffix to avoid colliding
    with the web HTML alias. Each copy is made in a new file in temp_dir and
    renamed over its name once complete, so a copy that fails leaves that name
    as it was. Each copy is recorded in OUTPUTS_RECORD once renamed, also when a
    later one fails, so --delete-outputs deletes it later, also after the export
    name changes. An interrupt between a rename and the recording leaves that
    copy complete under its name but unrecorded. book_bilingual.html is copied
    only with bilingual, when this build made it.
    """
    stem = _validate_export_name(export_name, bilingual=bilingual)
    pending = []
    for src_name, dst_name in _export_copy_names(stem).items():
        if src_name == BILINGUAL_PAGE and not bilingual:
            continue
        src = os.path.join(temp_dir, src_name)
        if not os.path.exists(src):
            continue
        dst = os.path.join(temp_dir, dst_name)
        if os.path.exists(dst) and os.path.samefile(src, dst):
            continue
        pending.append((src, dst, dst_name))
    copied = []
    try:
        for src, dst, dst_name in pending:
            fd, tmp = tempfile.mkstemp(dir=temp_dir, prefix='.tmp.', suffix='.part')
            made = Own(fd)
            try:
                shutil.copy2(src, tmp)
                os.replace(tmp, dst)
            except BaseException:
                _remove_own_file(tmp, made, same_bytes=False)
                raise
            finally:
                made.close()
            copied.append(dst_name)
    finally:
        _record_outputs(temp_dir, *copied)
    return copied


# href loads a resource on these tags. On <a> and in MathML it only names a page to visit.
_LOADING_HREF_TAGS = frozenset((
    "base", "link", "script", "image", "use", "feimage", "pattern", "lineargradient", "radialgradient",
    "textpath", "mpath"))
# SVG accepts these CSS properties as attributes.
_CSS_ATTRIBUTES = frozenset((
    "style", "fill", "stroke", "filter", "mask", "clip-path", "cursor", "marker", "marker-start",
    "marker-mid", "marker-end"))
# Consume comments and strings whole so their contents cannot start a URL or close a function.
# Match runs of ordinary characters together, even for large inline images.
_CSS_TOKEN_RE = re.compile(
    r'''/\*.*?(?:\*/|\Z)|'[^'\\]*(?:\\.[^'\\]*)*'|"[^"\\]*(?:\\.[^"\\]*)*"'''
    r'''|\burl\(\s*([^\s"')\\]*(?:\\.[^\s"')\\]*)*)'''  # Escaped quotes and ')' belong to the URL.
    r'''|\bimage-set\(|\bvar\(|@import\b|@namespace\b|[(),;]''',
    re.IGNORECASE | re.DOTALL)
# <meta http-equiv="refresh" content="0; url=...">, where "url=" and the quotes are optional.
_REFRESH_RE = re.compile(r'''\s*[\d.]+(?:\s*[;,]|\s)\s*(?:url\s*=\s*)?["']?([^"']+)''', re.IGNORECASE)


class _ReaderMedia(HTMLParser):
    """Collect reader dependencies without changing the bilingual image pairing rules.

    Only images and embeds are copied. Other resources that HTML or CSS loads
    count for the remote warning only. Requests made by scripts are not visible here.
    """

    def __init__(self):
        super().__init__()
        self.refs = []
        self.remote = False
        self.frames = []
        self._css = None

    def _record(self, src, *, copy_local=False):
        if is_remote_media_url(src):
            self.remote = True
        elif copy_local and src.lstrip()[:5].lower() != "data:":
            self.refs.append(src)

    def _record_css(self, css):
        # Track whether a comma at each depth can introduce an image-set
        # candidate. Only var() in a candidate position inherits this rule.
        image_lists = [False]
        namespace = False
        expect_url = False
        for match in _CSS_TOKEN_RE.finditer(css):
            token = match[0]
            if token.startswith("/*"):
                continue
            if token.startswith(('"', "'")):
                if expect_url:
                    self._record(token[1:-1])
                expect_url = False
                continue
            token = "url(" if match[1] else token.rstrip().lower()
            # A namespace URL is only a name.
            if namespace or token == "@namespace":
                namespace = token != ";"
                continue
            if match[1]:  # Unquoted url(...)
                self._record(match[1])
            if token.endswith("("):
                image_lists.append(token == "image-set("
                                   or token == "var(" and expect_url and image_lists[-1])
            elif token == ")" and len(image_lists) > 1:
                image_lists.pop()
            expect_url = (token in ("@import", "url(", "image-set(")
                          or token == "," and image_lists[-1])

    def handle_starttag(self, tag, attrs):
        if tag == "style":
            self._css = []
        attrs = dict(attrs)
        # A canonical URL identifies the page. A mixed rel can still load a resource.
        canonical = tag == "link" and (attrs.get("rel") or "").strip().lower() == "canonical"
        if tag == "meta" and (attrs.get("http-equiv") or "").strip().lower() == "refresh":
            target = _REFRESH_RE.match(attrs.get("content") or "")
            if target:
                self._record(target[1])
        for name, value in attrs.items():
            if not value:
                continue
            if name == "src":
                self._record(value, copy_local=tag in ("img", "embed"))
            elif name in ("srcset", "imagesrcset"):
                for a, b in srcset_url_spans(value):
                    self._record(value[a:b], copy_local=name == "srcset" and tag in ("img", "source"))
            elif (name in ("poster", "background") or name == "data" and tag == "object"
                    or name in ("href", "xlink:href") and tag in _LOADING_HREF_TAGS and not canonical):
                self._record(value)
            elif name == "srcdoc" and tag == "iframe":
                self.frames.append(value)
            elif name in _CSS_ATTRIBUTES:
                self._record_css(value)

    def handle_data(self, data):
        # The text of one <style> can arrive in pieces.
        if self._css is not None:
            self._css.append(data)

    def handle_endtag(self, tag):
        if tag == "style" and self._css is not None:
            self._record_css("".join(self._css))
            self._css = None

    def close(self):
        super().close()
        # Python 3.9 keeps the text of an unclosed <style> here instead of passing it on.
        self.handle_data(self.rawdata)
        self.handle_endtag("style")


class _FrameMedia(_ReaderMedia):
    def parse_marked_section(self, i, report=1):
        # Older HTMLParser versions raise on unknown <![...]> declarations.
        # Treat just that declaration as a comment and scan the rest of srcdoc.
        try:
            return super().parse_marked_section(i, report)
        except (AssertionError, NotImplementedError):
            return self.parse_bogus_comment(i)


def _page_images(root, page, copy_name):
    """Find the local media used by this reader, including the bilingual source."""
    parser = _ReaderMedia()
    parser.feed(page.read_text(encoding="utf-8"))
    parser.close()
    for src in parser.refs:
        relative = resolve_ref(root, src)
        if not relative or not (root / relative).is_file():
            raise ValueError(f"missing or unsafe local media {src!r} in {page.name}")
        yield Path(relative)
    # An iframe can hold a whole page in an attribute, with more iframes inside.
    remote, frames = parser.remote, parser.frames
    while frames and not remote:
        parser = _FrameMedia()
        try:
            parser.feed(frames.pop())
            parser.close()
        except (AssertionError, NotImplementedError):
            # Older Pythons raise these at a malformed <![...]. It must not stop the export.
            pass
        remote = parser.remote
        frames += parser.frames
    if remote:
        print(f"Warning: {copy_name!r} references remote media. Opening it may contact external sites.")


def export_folder(temp_dir, export_name, results):
    """Publish one complete reading folder beside the cache, preserving earlier editions."""
    root = Path(temp_dir).resolve()
    bilingual = results.get(BILINGUAL_PAGE) == FORMAT_OK
    stem = _validate_export_name(export_name, bilingual=bilingual) if export_name else "book"
    names = _export_copy_names(stem)
    pages = ["book.html", BILINGUAL_PAGE] if bilingual else ["book.html"]
    files = pages + ["book" + ext for ext in FORMAT_EXTS if results.get(ext) == FORMAT_OK]
    for name in files:
        source = root / name
        if source.is_symlink() or not source.is_file():
            raise ValueError(f"missing or unsafe export source: {source}")
    images = {path for page in pages for path in _page_images(root, root / page, names[page])}

    # Stage on the same filesystem. A failed copy or interrupt only leaves the
    # temporary directory to clean up, and never consumes an edition number.
    with tempfile.TemporaryDirectory(prefix=".translate-book-export-", dir=root.parent) as staging:
        edition = Path(staging) / "edition"
        edition.mkdir()
        for path in sorted(images):
            (edition / path).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(root / path, edition / path)
        for name in files:
            shutil.copy2(root / name, edition / names[name])
        copies = [names[name] for name in files]
        assets = {path.as_posix() for path in images}
        _record_outputs(edition, *copies, assets=assets)
        if set(_read_outputs_record(edition, expected_assets=assets)) != set(copies):
            raise OSError(f"could not record the reading copies in {OUTPUTS_RECORD}")

        base = root.name.removesuffix("_temp") + "_translated"
        number = 1
        while True:
            folder = root.parent / (base if number == 1 else f"{base}-{number}")
            number += 1
            if os.path.lexists(folder):
                continue
            try:
                return edition.rename(folder)
            except OSError:
                # Another export may have finished while we chose this name.
                if not os.path.lexists(folder):
                    raise


def _delete_recorded(path, entry):
    """Delete path if it still holds what a build recorded as entry.

    Returns (outcome, why). outcome is 'deleted'; 'gone' if nothing is there;
    'left' if what is there now holds something else; or 'stuck' if it may
    still be the build's file but could not be read or deleted. Nothing at
    path is followed or waited on. The file checked is held open and moved to
    a name of this run's own before the last check, so the file deleted is the
    file checked (see _remove_own_file).
    """
    try:
        found = os.lstat(path)
    except FileNotFoundError:
        return "gone", None
    except OSError as e:
        return "stuck", f"it cannot be checked ({e.strerror})"
    if not stat.S_ISREG(found.st_mode):
        return "left", f"it is {_kind(found.st_mode)}, and builds write only regular files"
    changed = "it no longer holds what the build wrote"
    if found.st_size != entry["size"]:
        return "left", changed
    try:
        fd = os.open(path, _NO_FOLLOW_OR_WAIT)
    except OSError as e:
        return "stuck", f"it cannot be read to check it ({e.strerror})"
    own = _RecordedFile(fd, entry)
    try:
        if not own.is_this(found):
            return "left", "another file took its place while it was being checked"
        if not own.unchanged():
            return "left", changed
        try:
            if _remove_own_file(path, own):
                return "deleted", None
        except OSError as e:
            return "stuck", (f"it could not be deleted ({e.strerror}) or put back; the warning above "
                             f"says where it is")
        # Nothing was moved, or what was moved is back.
        try:
            back = own.is_this(os.lstat(path))
        except FileNotFoundError:
            back = False
        if back and own.unchanged():
            return "stuck", "it could not be moved aside or deleted; check the temp directory's permissions"
        return "left", "it changed while it was being deleted"
    except OSError as e:
        return "stuck", f"it cannot be read to check it ({e.strerror})"
    finally:
        own.close()


def delete_outputs(temp_dir):
    """Delete the files earlier builds wrote and recorded, so a rebuild regenerates them.

    A file listed in OUTPUTS_RECORD goes only while it still holds what was
    recorded there (see _delete_recorded); the entry of any file left stays.
    Anything else under its name is left and named, and so are files under
    BUILD_OUTPUTS names that no build recorded, such as those of versions
    before the record or of a step that failed, and the copies that an
    EXPORT_COPIES_FILE of an earlier version lists. Chunks, translations and
    the other intermediates stay. Returns False if the record or
    EXPORT_COPIES_FILE is unusable, in which case nothing is deleted, if any
    file was left, or if the record could not be updated.
    """
    print("=== Deleting build outputs ===")
    try:
        recorded = _read_outputs_record(temp_dir)
    except ValueError as e:
        print(f"Error: {_unusable_record(e)} Nothing was deleted.")
        return False
    try:
        legacy = _read_export_copies(temp_dir) or []
    except ValueError as e:
        print(f"Error: {EXPORT_COPIES_FILE} cannot be used ({e}). Versions before {OUTPUTS_RECORD} "
              f"listed their export copies there, so that --delete-outputs can name them. Repair "
              f"it, or delete it once you have checked for those copies yourself. Nothing was "
              f"deleted.")
        return False

    deleted, left, stuck, kept = [], [], [], {}
    for name, entry in recorded.items():
        outcome, why = _delete_recorded(os.path.join(temp_dir, name), entry)
        if outcome == "deleted":
            deleted.append(name)
        elif outcome != "gone":
            (stuck if outcome == "stuck" else left).append((name, why))
            kept[name] = entry
    for name in BUILD_OUTPUTS:
        if name not in recorded and os.path.lexists(os.path.join(temp_dir, name)):
            left.append((name, "no build recorded it: a step that failed, or a version that did not "
                               "record its outputs, made it, or it is not a build output"))
    for name in dict.fromkeys(legacy):
        if (name not in recorded and name not in BUILD_OUTPUTS
                and os.path.lexists(os.path.join(temp_dir, name))):
            left.append((name, "an earlier version recorded only the name of its copy, which does "
                               "not tell that copy from a file of yours"))

    if deleted:
        print(f"Deleted {len(deleted)} file(s):")
        for name in deleted:
            print(f"  {name!r}")
    else:
        print("No recorded build outputs to delete.")
    if left or stuck:
        print(f"Left {len(left) + len(stuck)} file(s) as they are:")
        for name, why in left + stuck:
            print(f"  {name!r}: {why}")

    updated = True
    if kept != recorded:
        try:
            _write_outputs_record(temp_dir, kept)
        except OSError as e:
            print(f"Error: could not update {OUTPUTS_RECORD}: {e}")
            updated = False
    if not (left or stuck) and updated:
        print("Nothing was built; run the build command to rebuild.")
        return True
    print("Nothing was built.")
    if left:
        print("Files that do not hold what a build recorded writing there were left: if you no "
              "longer need them, delete or move them yourself, then run --delete-outputs again.")
    if stuck or not updated:
        print("Some files could not be read or deleted, or the record could not be updated: fix "
              "what the messages above name, such as permissions, then run --delete-outputs again.")
    return False


# =============================================================================
# Main
# =============================================================================

def preview_figures(temp_dir, title, lang_cfg, source_lang):
    """Preview up to three distinct translated figures without merging or running Calibre."""
    name = 'figure_preview.html'
    destination = Path(temp_dir, name)
    recorded = _read_outputs_record(temp_dir).get(name)
    if os.path.lexists(destination) and (not recorded or _identity_at(destination) != recorded):
        raise ValueError(f"Refusing to overwrite an unrecognized or modified {name}")
    overlay = FigureOverlay(temp_dir)
    tables = _FigureTables(source_lang, lang_cfg['lang_attr'], overlay)
    parts = []
    kept = preserved_ids(temp_dir)
    for filename in list_chunk_files(temp_dir):
        if chunk_id_from_file_name(filename) in kept:
            continue
        source = read_output_text(Path(temp_dir, filename))
        if not source or '.figure-text' not in source:
            continue
        target = read_output_text(Path(temp_dir, 'output_' + filename))
        if not target or figure_text_error(source, target):
            raise ValueError(f"Missing or inconsistent translated labels for {filename}")
        for (opening, labels), (_, translated) in zip(figure_blocks(source), figure_blocks(target)):
            ref = opening.split('"')[1]
            if ref in overlay.results or resolve_ref(temp_dir, ref) is None:
                continue
            before = len(overlay.cache)
            table = tables._table(opening, labels, translated)
            if before == len(overlay.cache) and 'kind' in overlay.results[ref]:
                continue
            image = _html_lib.escape(ref)
            parts.append(f'<figure><img src="{image}" alt="{image}"></figure>\n' + table)
            if len(parts) == 3:
                break
        if len(parts) == 3:
            break
    if not parts:
        raise ValueError("No translated local figure labels available for preview")
    with tempfile.TemporaryDirectory(dir=temp_dir) as folder:
        path = Path(folder, name)
        if not apply_template_to_html('\n'.join(parts), Path(SCRIPT_DIR, 'template.html'), path,
                                      title, lang_cfg, overlay=overlay):
            raise ValueError("Failed to build figure preview")
        os.replace(path, destination)
    _record_outputs(temp_dir, name)
    print(f"Generated: {name} ({len(parts)} figures)")


def main():
    parser = argparse.ArgumentParser(description='Merge translated pages and build final outputs')
    parser.add_argument('--temp-dir', required=True, help='Temp directory path')
    parser.add_argument('--title', default=None, help='Translated book title (override config)')
    parser.add_argument('--author', default=None, help='Author name (override config)')
    parser.add_argument('--lang', default=None, help='Output language code (override config)')
    parser.add_argument('--cover', default=None, help='Cover image path for EPUB output')
    parser.add_argument('--export-folder', action='store_true',
                        help='Copy the readers, their local images and successful formats to a new sibling folder')
    parser.add_argument('--export-name', default=None, help='Optional filename stem for exported copies')
    parser.add_argument('--cleanup', action='store_true', help='Remove intermediate artifacts after successful build')
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument('--figure-overlay', action='store_true',
                      help='Experimental: try translated labels over original images in the HTML readers')
    mode.add_argument('--figure-preview', action='store_true',
                      help='Preview the first three translated figures without building the book')
    mode.add_argument('--headings', action='store_true',
                      help='List the headings of output_chunk*.md, skipping fenced code, and exit without building')
    mode.add_argument('--delete-outputs', action='store_true',
                      help='Delete the outputs and export copies that earlier builds recorded in '
                           f'{OUTPUTS_RECORD}, if unchanged since, keeping chunks and translations, '
                           'and exit without building')

    args = parser.parse_args()
    if args.export_folder and (args.figure_preview or args.headings or args.delete_outputs):
        parser.error('--export-folder requires a full build')
    temp_dir = args.temp_dir

    if not os.path.isdir(temp_dir):
        print(f"Error: Temp directory not found: {temp_dir}")
        sys.exit(1)

    if not args.delete_outputs:
        try:
            list_chunk_files(temp_dir)
            if args.headings:
                rows = heading_outline(temp_dir)
            else:
                load_manifest(temp_dir)
                list_chunk_files(temp_dir, 'output')
        except (OSError, ValueError) as e:
            print(f"Error: {e}")
            sys.exit(1)

    if args.headings:
        print('\n'.join(rows) if rows else "No headings in output_chunk*.md")
        return

    if args.delete_outputs:
        if not delete_outputs(temp_dir):
            sys.exit(1)
        return

    try:
        title_override = args.title or read_name_file(temp_dir, TITLE_FILE)
        author_override = args.author or read_name_file(temp_dir, AUTHOR_FILE)
        # A later cleanup must not recreate aliases from the last export or
        # overwrite files the user placed beside the canonical outputs.
        export_name_given = args.export_name
        if not export_name_given and (not args.cleanup or args.export_folder):
            export_name_given = read_name_file(temp_dir, EXPORT_NAME_FILE)
        cover = args.cover or stored_request_cover(temp_dir)
        bilingual = load_record(temp_dir) is not None
    except (OSError, ValueError) as e:
        print(f"Error: {e}")
        sys.exit(1)
    if cover:
        if not os.path.isfile(cover):
            print(f"Error: Cover image not found: {cover}")
            sys.exit(1)
        cover = os.path.abspath(cover)

    export_name = None
    if export_name_given:
        try:
            export_name = _validate_export_name(
                export_name_given, '--export-name' if args.export_name else EXPORT_NAME_FILE,
                bilingual=bilingual)
        except ValueError as e:
            print(f"Error: {e}")
            sys.exit(1)
    try:
        _read_outputs_record(temp_dir)
    except ValueError as e:
        print(f"Error: {_unusable_record(e)} Nothing was built.")
        sys.exit(1)

    # Load config as base, CLI args override
    config = load_config(temp_dir)

    lang_code = args.lang or config.get('output_lang', 'zh')
    lang_cfg = get_lang_config(lang_code)

    title = _metadata_title(title_override or config.get('original_title', 'Translated Book'))
    author = author_override or config.get('creator', 'Unknown Author')

    if args.figure_preview:
        try:
            preview_figures(temp_dir, title, lang_cfg, _source_language(config))
        except (ValueError, OSError) as e:
            print(f"Error: {e}")
            sys.exit(1)
        return
    overlay = FigureOverlay(temp_dir) if args.figure_overlay else None

    print(f"=== Merge and Build ===")
    print(f"Temp directory: {temp_dir}")
    print(f"Title: {title}")
    print(f"Author: {author}")
    print(f"Language: {lang_code} (attr: {lang_cfg['lang_attr']})")

    # Step 4: Merge
    if not merge_markdown_files(temp_dir):
        sys.exit(1)

    # Step 5: Convert to HTML
    try:
        made = convert_md_to_html(temp_dir, title, lang_cfg, author, overlay=overlay,
                                  raise_on_pandoc_error=bilingual)
    except PandocConfigurationError as e:
        print(f"{BILINGUAL_PAGE}: FAILED ({e})")
        sys.exit(EXIT_FORMATS_FAILED)
    if not made:
        sys.exit(1)

    # Step 6: Add TOC
    add_toc(temp_dir)

    bilingual_status = bilingual_why = None
    if bilingual:
        bilingual_status, bilingual_why = build_bilingual_page(temp_dir, title, lang_cfg, author,
                                                               source_lang=_source_language(config), overlay=overlay)

    # Step 7: Generate formats
    format_results = generate_formats(temp_dir, lang_cfg['lang_attr'], cover=cover)
    if bilingual_status is not None:
        print(f"\nBilingual page:\n  {BILINGUAL_PAGE}: {bilingual_status}"
              + (f" ({bilingual_why})" if bilingual_why else ""))
        format_results[BILINGUAL_PAGE] = bilingual_status
    all_formats_ok = all(status == FORMAT_OK for status in format_results.values())
    failed = [ext for ext, status in format_results.items() if status not in (FORMAT_OK, FORMAT_SKIPPED)]

    if args.export_folder:
        try:
            folder = export_folder(temp_dir, export_name, format_results)
        except (OSError, ValueError) as e:
            print(f"Could not export the reading folder: {e}", file=sys.stderr)
            sys.exit(EXIT_FORMATS_FAILED)
    elif export_name:
        if all_formats_ok:
            aliases = export_named_aliases(temp_dir, export_name, bilingual=bilingual_status == FORMAT_OK)
            if aliases:
                print("\nExport aliases:")
                for name in aliases:
                    print(f"  {name}")
        else:
            print("\nSkipping export aliases — some formats were not made.")

    if failed:
        print(f"\n=== Build finished, but {', '.join(failed)} failed ===")
    else:
        print("\n=== Build Complete ===")
    if args.export_folder:
        print(f"Reading folder: {folder}")
        print(f"Build files in: {temp_dir}")
    elif failed:
        print(f"The other outputs are saved to: {temp_dir}")
    else:
        print(f"All outputs saved to: {temp_dir}")

    # List generated files
    for ext in ['book.html', 'book_doc.html', 'book.docx', 'book.epub', 'book.pdf', BILINGUAL_PAGE]:
        filepath = os.path.join(temp_dir, ext)
        if os.path.exists(filepath):
            size = os.path.getsize(filepath)
            key = ext if ext == BILINGUAL_PAGE else os.path.splitext(ext)[1]
            earlier = format_results.get(key, FORMAT_OK if ext != BILINGUAL_PAGE else None) != FORMAT_OK
            print(f"  {ext}: {size:,} bytes" + (" (from an earlier build, not made by this one)" if earlier else ""))

    # Cleanup intermediate artifacts if requested (skip if any format failed)
    if args.cleanup:
        if all_formats_ok:
            cleanup_intermediate_files(temp_dir)
        else:
            print("\nSkipping cleanup — some formats were not made. Intermediate files kept for diagnosis/retry.")

    if failed:
        print(f"\nError: {', '.join(failed)} could not be made; "
              "the reason is under \"Cannot make\" or \"Failed to generate\" above.")
        sys.exit(EXIT_FORMATS_FAILED)


def cleanup_intermediate_files(temp_dir):
    """Remove intermediate artifacts, keeping only final outputs."""
    print("\n=== Cleaning up intermediate files ===")

    removed = []

    # Remove chunk*.md and output_chunk*.md
    for pattern in ['chunk*.md', 'output_chunk*.md']:
        for filepath in glob.glob(os.path.join(glob.escape(temp_dir), pattern)):
            os.remove(filepath)
            removed.append(os.path.basename(filepath))

    # Remove specific intermediate files
    for name in ['input.html', 'input.md', 'output.html']:
        filepath = os.path.join(temp_dir, name)
        if os.path.exists(filepath):
            os.remove(filepath)
            removed.append(name)

    if removed:
        print(f"Removed {len(removed)} intermediate file(s):")
        # Summarize chunk files instead of listing each one
        chunk_files = [f for f in removed if 'chunk' in f]
        other_files = [f for f in removed if 'chunk' not in f]
        if chunk_files:
            print(f"  {len(chunk_files)} chunk files (chunk*.md, output_chunk*.md)")
        for f in other_files:
            print(f"  {f}")
    else:
        print("No intermediate files to remove.")


if __name__ == "__main__":
    main()
