#!/usr/bin/env python3
"""
bilingual.py - Paragraph markers for the bilingual page, and pairing by them.

When the user asks for a bilingual page, convert.py writes a marker line
`<!-- tb:NNNN.KKK -->` above each top-level block of a chunk (chunk NNNN,
block KKK), records the chunks it marked in <temp_dir>/bilingual.json, and
the translation keeps each marker above the block it translates. The build
removes the markers of those chunks before output.md, so every other output
is the same as without them, and pairs source and translation by them for
book_bilingual.html. A temp dir without bilingual.json is never touched: a
book's own text that looks like a marker stays as it is.

Where a block starts is read line by line, the way Pandoc reads it, by
Scanner: inside a fenced code block, a fenced div, an HTML block, an HTML
comment or a multiline table there is no block start and no marker line, and
a list or a definition list with blank lines in it is one block. The scanner carries its
state from one chunk to the next, since a chunk can end inside such a block.
When in doubt it finds fewer block starts, which pairs more coarsely but
never puts a marker inside a block.
"""

import json
import os
import re
import stat

from manifest import chunk_id_from_file_name
from markdown_code import LIST_MARKER, code_blocks

MARKER_FORMAT = "<!-- tb:{chunk:04d}.{block:03d} -->"
RECORD_FILE = "bilingual.json"
_RECORD_MAX_BYTES = 4 * 1024 * 1024

# A marker on a line of its own, as the translation must keep it.
_MARKER_LINE_RE = re.compile(r'<!-- tb:(\d{4,}\.\d{3,}) -->[ \t]*\r?')
# A marker behind the line number a file-reading tool shows, copied into the
# translation with it: `30|`, `  30→`, `L30:` or `30` and a tab.
_PREFIXED_MARKER_LINE_RE = re.compile(
    r'[ \t]*L?\d+[ \t]*(?:[|\u2502\u2192:]|\t)[ \t]*<!-- tb:(\d{4,}\.\d{3,}) -->[ \t]*\r?')
# Anything that looks like the start of a marker, also one that was altered.
_MARKER_START_RE = re.compile(r'<!--\s*tb:')

_FENCE_RE = re.compile(r'[ \t]*(`{3,}|~{3,})(.*)')
_DIV_OPEN_RE = re.compile(r'[ \t]*:{3,}[ \t]*(?:\{[^}]*\}|[^\s:{}]+)[ \t]*:*[ \t]*\r?')
_DIV_CLOSE_RE = re.compile(r'[ \t]*:{3,}[ \t]*\r?')
_COMMENT_OPEN_RE = re.compile(r' {0,3}<!--')
# The rule above and below a Pandoc multiline table, whose rows have blank lines between them.
_TABLE_RULE_RE = re.compile(r' {0,3}-{3,}(?:[ \t]+-{3,})*[ \t]*\r?')
# Under a marker line, Pandoc reads a line of - or = as a setext heading
# underline, and the marker as the heading; such a block gets no marker.
_UNDERLINE_RE = re.compile(r'(?:=+|-+(?:[ \t]+-+)*)[ \t]*\r?')
_HTML_OPEN_RE = re.compile(r' {0,3}<([A-Za-z][A-Za-z0-9-]*)(?![\w-])')
# Block-level HTML elements whose end tag Pandoc waits for; p, li, td and the
# like may be left open in HTML, so they never hold a block together.
_HTML_BLOCK_TAGS = frozenset((
    'address article aside audio blockquote canvas center details dialog div dl fieldset figcaption '
    'figure footer form header hgroup iframe main map math menu nav noscript object ol pre script '
    'section style svg table template textarea ul video').split())
_LIST_ITEM_RE = re.compile(LIST_MARKER + r'(?:[ \t]|\r?$)')
_DEFINITION_RE = re.compile(r'[ \t]{0,3}[:~](?:[ \t]|\r?$)')

# Line kinds Scanner.scan gives.
BLANK, START, TOP, INSIDE, MARKER = 'blank', 'start', 'top', 'inside', 'marker'


def marker(chunk_number, block_number):
    return MARKER_FORMAT.format(chunk=chunk_number, block=block_number)


def _marker_id(line):
    """The id of the marker on line, alone or behind a line number, else None."""
    found = _MARKER_LINE_RE.fullmatch(line) or _PREFIXED_MARKER_LINE_RE.fullmatch(line)
    return found.group(1) if found else None


# A tag with its quoted attribute values, which may hold < and >.
_TAG_RE = re.compile(r'<[A-Za-z/][^"\'<>]*(?:(?:"[^"]*"|\'[^\']*\')[^"\'<>]*)*>')
_ATTRIBUTE_VALUE_RE = re.compile(r'"[^"]*"|\'[^\']*\'')


def _comment_left_open(line):
    """Whether the last <!-- on line has no --> after it."""
    return line.rfind('<!--') > line.rfind('-->')


def _tag_depth(line, tag):
    """How many more <tag> elements line opens than it closes, leaving out
    what quoted attribute values hold."""
    line = _TAG_RE.sub(lambda tag_text: _ATTRIBUTE_VALUE_RE.sub('""', tag_text.group()), line)
    opened = len(re.findall(rf'<{tag}(?![\w-])', line, re.IGNORECASE))
    self_closed = len(re.findall(rf'<{tag}(?![\w-])[^<>]*/>', line, re.IGNORECASE))
    closed = len(re.findall(rf'</{tag}\s*>', line, re.IGNORECASE))
    return opened - self_closed - closed


class Scanner:
    """Reads chunks in book order and says what each line is (scan)."""

    def __init__(self):
        self.stack = []          # open blocks: ('fence', char, length), ('div',), ('comment',), ('html', tag, depth), ('table',)
        self.list_or_definitions = None   # 'list' or 'definitions' when the last block was one

    def copy(self):
        other = Scanner()
        other.stack = list(self.stack)
        other.list_or_definitions = self.list_or_definitions
        return other

    def scan(self, text):
        """The kind of each line of text ('\\n'-separated): BLANK, START (the
        first line of a top-level block, where a marker may go above it), TOP
        (another top-level line), INSIDE (inside a fenced code block, fenced
        div, HTML block, HTML comment or multiline table) or MARKER (a marker line at the top
        level, alone or behind a line number). A chunk starts as after a blank line."""
        lines = text.split('\n')
        kinds, after_blank = [], True
        for i, line in enumerate(lines):
            following = lines[i + 1] if i + 1 < len(lines) else None
            if self.stack:
                self._inside(line, following)
                kinds.append(INSIDE)
                after_blank = False
                continue
            if not line.strip():
                kinds.append(BLANK)
                after_blank = True
                continue
            if _marker_id(line) is not None:
                kinds.append(MARKER)
                continue
            kind = TOP
            if after_blank and not line[0].isspace() and not self._continues(line, lines, i):
                kind = START
                self.list_or_definitions = 'list' if _LIST_ITEM_RE.match(line) else None
            kinds.append(kind)
            after_blank = False
            if kind == START and _TABLE_RULE_RE.fullmatch(line) and following and following.strip():
                self.stack.append(('table',))
            else:
                self._open(line)
        return kinds

    def _continues(self, line, lines, i):
        """Whether line, at column 0 after a blank line, goes on with the block before."""
        if _DEFINITION_RE.match(line):
            self.list_or_definitions = 'definitions'
            return True
        if self.list_or_definitions == 'list' and _LIST_ITEM_RE.match(line):
            return True
        if self.list_or_definitions == 'definitions':
            # Another term: a line whose definition follows, after at most one blank line.
            following = [later for later in lines[i + 1:i + 3] if later.strip()][:1]
            return bool(following) and bool(_DEFINITION_RE.match(following[0]))
        return False

    def _open(self, line):
        """Push the block line opens, if any."""
        fence = _FENCE_RE.fullmatch(line)
        if fence and (fence.group(1)[0] == '~' or '`' not in fence.group(2)):
            self.stack.append(('fence', fence.group(1)[0], len(fence.group(1))))
        elif _COMMENT_OPEN_RE.match(line) and _comment_left_open(line):
            self.stack.append(('comment',))
        elif _DIV_OPEN_RE.fullmatch(line):
            self.stack.append(('div',))
        else:
            tag = _HTML_OPEN_RE.match(line)
            if tag and tag.group(1).lower() in _HTML_BLOCK_TAGS:
                depth = _tag_depth(line, tag.group(1))
                if depth > 0:
                    self.stack.append(('html', tag.group(1), depth))

    def _inside(self, line, following):
        top = self.stack[-1]
        if top[0] == 'table':
            # A horizontal rule after a blank line, followed by text, reads as a
            # table that is not closed; the scanner then finds fewer block starts.
            if _TABLE_RULE_RE.fullmatch(line) and not (following or '').strip():
                self.stack.pop()
        elif top[0] == 'fence':
            fence = _FENCE_RE.fullmatch(line)
            if (fence and fence.group(1)[0] == top[1] and len(fence.group(1)) >= top[2]
                    and not fence.group(2).strip()):
                self.stack.pop()
        elif top[0] == 'comment':
            if '-->' in line and not _comment_left_open(line):
                self.stack.pop()
        elif top[0] == 'html':
            depth = top[2] + _tag_depth(line, top[1])
            self.stack[-1] = ('html', top[1], depth)
            if depth <= 0:
                self.stack.pop()
        elif _DIV_CLOSE_RE.fullmatch(line):
            self.stack.pop()
        elif line.strip():
            self._open(line)


def number_chunks(texts):
    """[(text, marked)] for the plain chunk texts of a book, in order: a chunk
    is marked with a marker line above each top-level block that starts in it.

    Removing the marker lines gives each chunk back byte for byte. A block
    that starts with a line of - or = (a horizontal rule, a table's rule)
    gets no marker and so joins the block before it. A chunk is
    left as it is when it has no block start that gets a marker, or when its own text has a line
    that reads as a marker at the top level, since the merge could not tell
    that line from a marker.
    """
    scanner, numbered = Scanner(), []
    for chunk_number, text in enumerate(texts, 1):
        before = scanner.copy()
        kinds = scanner.scan(text)
        if MARKER in kinds or START not in kinds:
            numbered.append((text, False))
            continue
        # Only restrict new insertions. Changing Scanner's marker removal
        # would leak markers already written by older versions, for example
        # inside a fence whose Pandoc attributes contain backticks.
        raw = text.split('\n')
        inside_code = {i for block in code_blocks(raw) for i in range(block.start + 1, block.stop)}
        lines, block_number = [], 0
        for i, (line, kind) in enumerate(zip(raw, kinds)):
            if kind == START and i not in inside_code and not _UNDERLINE_RE.fullmatch(line):
                block_number += 1
                lines.append(marker(chunk_number, block_number))
            lines.append(line)
        marked = '\n'.join(lines)
        if not block_number or strip_markers(marked, before) != text:
            numbered.append((text, False))
            continue
        numbered.append((marked, True))
    return numbered


def strip_markers(text, scanner=None):
    """text without its top-level marker lines (alone or behind a line number).
    Pass the scanner that read the chunks before this one, so that a chunk that
    starts inside a block is read the way the book is; it reads this chunk too.
    Every other line stays as it is."""
    kinds = (scanner or Scanner()).scan(text)
    return '\n'.join(line for line, kind in zip(text.split('\n'), kinds) if kind != MARKER)


def strip_book(texts, marked):
    """The texts of a book's chunks in order, each without its markers when
    marked says so; the others are read for the scanner's state only."""
    scanner, stripped = Scanner(), []
    for text, is_marked in zip(texts, marked):
        if is_marked:
            stripped.append(strip_markers(text, scanner))
        else:
            scanner.scan(text)
            stripped.append(text)
    return stripped


def _groups(text, kinds):
    """(lines before the first marker, [(marker id, [lines under it]), ...])."""
    lead, groups = [], []
    for line, kind in zip(text.split('\n'), kinds):
        if kind == MARKER:
            groups.append((_marker_id(line), []))
        elif groups:
            groups[-1][1].append(line)
        else:
            lead.append(line)
    return lead, groups


def _loose_markers(text, kinds):
    """How many marker starts text has on top-level lines that are not marker lines."""
    return sum(len(_MARKER_START_RE.findall(line))
               for line, kind in zip(text.split('\n'), kinds) if kind in (START, TOP))


def _sample(ids, limit=3):
    ids = list(ids)
    return ', '.join(ids[:limit]) + (', ...' if len(ids) > limit else '')


def _marker_problem(source_ids, translation_ids, loose, source_lead, translation_lead):
    """Why the translation's markers cannot pair it with its source, or None."""
    if loose > 0:
        return f"{loose} marker(s) not on a line of their own, or altered"
    if not translation_ids:
        return "no markers in the translation"
    has_lead = (any(line.strip() for line in source_lead), any(line.strip() for line in translation_lead))
    if has_lead == (True, False):
        return "text before the first marker in the source chunk only"
    if has_lead == (False, True):
        return "text before the first marker in the translation only"
    if translation_ids == source_ids:
        return None
    source_set, translation_set = set(source_ids), set(translation_ids)
    missing = [i for i in source_ids if i not in translation_set]
    if missing:
        return f"{len(missing)} marker(s) missing ({_sample(missing)})"
    extra = [i for i in translation_ids if i not in source_set]
    if extra:
        return f"{len(extra)} marker(s) not in the source ({_sample(extra)})"
    if len(translation_ids) != len(set(translation_ids)):
        repeated = [i for i in dict.fromkeys(translation_ids) if translation_ids.count(i) > 1]
        return f"marker(s) repeated ({_sample(repeated)})"
    return "markers out of order"


class ChunkPairs:
    """A chunk's pairs: source (lines of the source without markers) and
    translation (lines of the translation, without markers when the chunk is
    marked), as [(source lines, translation lines)]. Each side's lines, in
    order, are the side's whole text. problem says why the chunk is one pair
    as a whole, or is None; prefixed counts the translation's marker lines
    behind a line number."""

    def __init__(self, name, source, translation, pairs, problem, prefixed):
        self.name, self.source, self.translation = name, source, translation
        self.pairs, self.problem, self.prefixed = pairs, problem, prefixed


def _pair_chunk(name, source, translation, marked, source_scanner, translation_scanner):
    source_kinds = source_scanner.scan(source)
    translation_kinds = translation_scanner.scan(translation)
    if not marked:
        source_lines, translation_lines = source.split('\n'), translation.split('\n')
        return ChunkPairs(name, source_lines, translation_lines, [(source_lines, translation_lines)],
                          "split without markers (no block in it takes a marker, or a line of its own "
                          "that reads as a marker)", 0)
    source_lines = [line for line, kind in zip(source.split('\n'), source_kinds) if kind != MARKER]
    translation_lines = [line for line, kind in zip(translation.split('\n'), translation_kinds)
                         if kind != MARKER]
    prefixed = sum(1 for line, kind in zip(translation.split('\n'), translation_kinds)
                   if kind == MARKER and not _MARKER_LINE_RE.fullmatch(line))
    source_lead, source_groups = _groups(source, source_kinds)
    translation_lead, translation_groups = _groups(translation, translation_kinds)
    loose = _loose_markers(translation, translation_kinds) - _loose_markers(source, source_kinds)
    problem = _marker_problem([i for i, _ in source_groups], [i for i, _ in translation_groups],
                              loose, source_lead, translation_lead)
    if problem:
        return ChunkPairs(name, source_lines, translation_lines, [(source_lines, translation_lines)],
                          problem, prefixed)

    pairs = []
    if any(line.strip() for line in source_lead):
        pairs.append((source_lead, translation_lead))
        waiting_source, waiting_translation = [], []
    else:
        waiting_source, waiting_translation = source_lead, translation_lead
    # A marker with nothing under it in the translation, where blocks were
    # merged (such as a chapter number and its title made one heading), joins
    # its source block to the next pair, or to the one before when it is the last.
    for (_, source_block), (_, translation_block) in zip(source_groups, translation_groups):
        waiting_source = waiting_source + source_block
        waiting_translation = waiting_translation + translation_block
        if any(line.strip() for line in translation_block):
            pairs.append((waiting_source, waiting_translation))
            waiting_source, waiting_translation = [], []
    if waiting_source or waiting_translation:
        if pairs:
            last_source, last_translation = pairs[-1]
            pairs[-1] = (last_source + waiting_source, last_translation + waiting_translation)
        else:
            pairs.append((waiting_source, waiting_translation))
    return ChunkPairs(name, source_lines, translation_lines, pairs, None, prefixed)


def pair_book(chunks):
    """Pair a book's chunks, given as [(name, source, translation, marked)] in
    order. Returns [ChunkPairs]. Raises ValueError if the pairs of a chunk do
    not hold its source and translation, line for line."""
    source_scanner, translation_scanner, paired = Scanner(), Scanner(), []
    for name, source, translation, marked in chunks:
        chunk = _pair_chunk(name, source, translation, marked, source_scanner, translation_scanner)
        for side, whole in ((0, chunk.source), (1, chunk.translation)):
            if [line for pair in chunk.pairs for line in pair[side]] != whole:
                raise ValueError(f"the pairs of {name} do not hold its whole text")
        paired.append(chunk)
    return paired


def load_record(temp_dir):
    """The chunk file names that <temp_dir>/bilingual.json lists as marked, or
    None when the file is not there (the temp dir is not bilingual). Raises
    ValueError when it is there but is not one convert.py writes."""
    path = os.path.join(temp_dir, RECORD_FILE)
    if not os.path.lexists(path):
        return None
    problem = f"{path} is not a record convert.py writes"
    if not stat.S_ISREG(os.lstat(path).st_mode) or os.path.getsize(path) > _RECORD_MAX_BYTES:
        raise ValueError(problem)
    try:
        with open(path, encoding='utf-8') as f:
            data = json.load(f)
    except (OSError, UnicodeDecodeError, ValueError):
        raise ValueError(problem) from None
    if not isinstance(data, dict) or set(data) != {"marked_chunks"} \
            or not isinstance(data["marked_chunks"], list):
        raise ValueError(problem)
    names = data["marked_chunks"]
    for name in names:
        try:
            chunk_id_from_file_name(name if isinstance(name, str) else '')
        except ValueError:
            raise ValueError(problem) from None
    if len(set(names)) != len(names):
        raise ValueError(problem)
    return frozenset(names)


def save_record(temp_dir, names):
    """Write <temp_dir>/bilingual.json listing the marked chunks, whole or not at all."""
    path = os.path.join(temp_dir, RECORD_FILE)
    partial = path + '.partial'
    with open(partial, 'w', encoding='utf-8') as f:
        json.dump({"marked_chunks": list(names)}, f, indent=1)
        f.write('\n')
    os.replace(partial, path)
