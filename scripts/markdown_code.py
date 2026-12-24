"""Markdown code ranges used by splitting, metadata, figures and glossary lookup.

Read the original lines, including their indentation. Only complete fences
may be split and re-wrapped: Pandoc can read a lone fence as ordinary text.
"""

import re
from typing import NamedTuple


_FENCE = re.compile(r'^(`{3,}|~{3,})(.*)$')
_QUOTE = re.compile(r'(?: {0,3}> ?)+')
LIST_MARKER = r'(?:[*+-]|\(?(?:\d+|#|[A-Za-z]|[ivxlcdmIVXLCDM]+|@[\w-]*)[.)])'
_ITEM = re.compile(rf'(?:{LIST_MARKER}|[:~]) +')
_NOTE = re.compile(r'\[\^[^\]\s]+\]:')
_BLOCK_END = re.compile(r'#{1,6}(?: |$)|(?:[-*_] *){3,}$')
# These end a paragraph, unlike the lines above: the line under a heading, the
# edge of a div, a line of HTML and a table row.
_PARAGRAPH_END = re.compile(r'(?:=+|-+)\s*$|:{3,}|<.*>\s*$|\|.*\|\s*$')
# Pandoc handles quoting and escapes inside attributes. Backticks outside
# the braces (as in ```pip install demo```) still disqualify an opener.
_ATTRIBUTES = re.compile(r'[^`{}\s]*\s*\{.*\}')


class CodeBlock(NamedTuple):
    start: int
    stop: int
    fence: str  # empty for indented code
    nested: bool


def _opening_fence(line, in_paragraph):
    """Return the delimiter alone, after container prefixes have been removed.

    in_paragraph says that the line before it is part of a paragraph.
    """
    match = _FENCE.match(line)
    if not match:
        return ''
    fence, info = match.groups()
    info = info.strip()
    # ```js title="a.js" opens a block although Pandoc wants braces: were it
    # rejected, its closing fence would open one and hide the text after it.
    if '`' in info and not _ATTRIBUTES.fullmatch(info):
        return ''
    if fence[0] == '~':
        # Tildes cannot interrupt a paragraph, and they also decorate
        # prose: ~~~ End of Part One ~~~
        if in_paragraph or ' ' in info and not re.search('[={]', info):
            return ''
    return fence


def _line(line):
    """Quote depth, indentation within the quote, and the remaining text."""
    line = line.expandtabs(4)
    quote = _QUOTE.match(line)
    prefix = quote.group() if quote else ''
    body = line[len(prefix):].lstrip(' ')
    return prefix.count('>'), len(line) - len(prefix) - len(body), body


def _end(lines, start, depth, margin, fence):
    """Find a bare closing delimiter within this container."""
    for i in range(start + 1, len(lines)):
        level, indent, body = _line(lines[i])
        # A > inside the sample is literal code, not a new block quote.
        if level > depth:
            continue
        if level < depth or (body and indent < margin):
            break
        if indent <= margin + 3 and body.startswith(fence) and not body.rstrip().strip(fence[0]):
            return i + 1
    return None


def code_blocks(lines, *, include_unclosed=False, fenced_only=False):
    """Yield disjoint code blocks, with an exclusive end index.

    In an existing chunk a fence can continue in the next chunk. The
    heading outline hides its tail, but the splitter needs a real pair.

    A chunk can also start inside a long list item, and the indented text
    of that item then looks like code. With fenced_only it is not taken for it.
    """
    # A failed top-level search rules out all longer fences of its kind
    # for the rest of the document. Do not rescan the book for each one.
    unmatched = {}
    margins = [0]
    parents = []
    block_start = after_blank = True
    in_paragraph = in_note = False
    i = 0
    while i < len(lines):
        depth, indent, body = _line(lines[i])
        if depth != len(parents):
            # A quote inside a list does not end the surrounding list.
            while depth > len(parents):
                parents.append(margins)
                margins = [0]
            while depth < len(parents):
                margins = parents.pop()
            # Not in_paragraph: unquoted text goes on with the quote's paragraph.
            block_start = after_blank = True
        if not body:
            block_start = after_blank = True
            in_paragraph = False
            i += 1
            continue

        # Without a blank line before it, unindented text still belongs to
        # the item above. Only another item, note or fence ends that item, and
        # only another note or a backtick fence ends the text of a note.
        if indent < margins[-1]:
            if not (after_blank or _NOTE.match(body) or _opening_fence(body, in_note)
                    or _ITEM.match(body) and not in_note):
                block_start, in_paragraph = False, True
                i += 1
                continue
            if not after_blank or _ITEM.match(body) or _NOTE.match(body):
                in_paragraph = False
        after_blank = False

        # A list continuation can have four leading spaces without being
        # code. Only subtract the item's own margin, never all whitespace.
        while indent < margins[-1]:
            margins.pop()
        if fenced_only and block_start and indent >= margins[-1] + 4:
            margins.append(indent)
        margin = margins[-1]
        if indent >= margin + 4:
            if block_start:
                stop = i + 1
                for j in range(stop, len(lines)):
                    level, spaces, rest = _line(lines[j])
                    if level != depth or (rest and spaces < margin + 4):
                        break
                    if rest:
                        stop = j + 1
                yield CodeBlock(i, stop, '', bool(depth or margin))
                i = stop
                in_paragraph = False
                continue
        else:
            margin = indent
            label = _ITEM.match(body) or _NOTE.match(body)
            # Not a rule such as * * *, nor text: only a definition or an
            # item of the same list can follow a paragraph's line.
            if _BLOCK_END.match(body) or in_paragraph and len(margins) == 1 and body[0] not in ':~':
                label = None
            while label:
                # An item or note can start with an item or a fence: - - ~~~
                in_note = body[0] == '['
                margin += 4 if body[0] in ':~[' else label.end()
                margins.append(margin)
                body = body[label.end():].lstrip(' ')
                in_paragraph = False
                label = _ITEM.match(body) or _NOTE.match(body)
            margin = margins[-1]
            fence = _opening_fence(body, in_paragraph)
            if fence:
                nested = bool(depth or margin)
                stop = None
                if nested or len(fence) < unmatched.get(fence[0], float('inf')):
                    stop = _end(lines, i, depth, margin, fence)
                    if not stop and not nested:
                        unmatched[fence[0]] = len(fence)
                if not stop and not nested and include_unclosed:
                    stop = len(lines)
                if stop:
                    yield CodeBlock(i, stop, fence, nested)
                    i = stop
                    block_start, in_paragraph = True, False
                    continue
        block_start = bool(_BLOCK_END.match(body))
        in_paragraph = bool(body) and not _PARAGRAPH_END.match(body) and (in_paragraph or not block_start)
        i += 1


def code_lines(lines, **options):
    """Indices of code and its delimiters in the unmodified input."""
    return {i for block in code_blocks(lines, **options)
            for i in range(block.start, block.stop)}
