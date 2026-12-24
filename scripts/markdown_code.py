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
# Pandoc handles quoting and escapes inside attributes. Backticks outside
# the braces (as in ```pip install demo```) still disqualify an opener.
_ATTRIBUTES = re.compile(r'[^`{}\s]*\s*\{.*\}')


class CodeBlock(NamedTuple):
    start: int
    stop: int
    fence: str  # empty for indented code
    nested: bool


def _opening_fence(line):
    """Return the delimiter alone, after container prefixes have been removed."""
    match = _FENCE.match(line)
    if not match:
        return ''
    fence, info = match.groups()
    info = info.strip()
    # ```js title="a.js" opens a block although Pandoc wants braces: were it
    # rejected, its closing fence would open one and hide the text after it.
    if '`' in info and not _ATTRIBUTES.fullmatch(info):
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


def code_blocks(lines, *, include_unclosed=False):
    """Yield disjoint code blocks, with an exclusive end index.

    In an existing chunk a fence can continue in the next chunk. The
    heading outline hides its tail, but the splitter needs a real pair.
    """
    # A failed top-level search rules out all longer fences of its kind
    # for the rest of the document. Do not rescan the book for each one.
    unmatched = {}
    margins = [0]
    parents = []
    block_start = True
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
            block_start = True
        if not body:
            block_start = True
            i += 1
            continue

        # A list continuation can have four leading spaces without being
        # code. Only subtract the item's own margin, never all whitespace.
        while indent < margins[-1]:
            margins.pop()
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
                continue
        else:
            item = _ITEM.match(body)
            if item or _NOTE.match(body):
                width = item.end() if item and body[0] not in ':~' else 4
                margin = indent + width
                margins.append(margin)
                body = body[item.end():] if item else ''
            fence = _opening_fence(body)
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
                    block_start = True
                    continue
        block_start = bool(_BLOCK_END.match(body))
        i += 1


def code_lines(lines, *, include_unclosed=False):
    """Indices of code and its delimiters in the unmodified input."""
    return {i for block in code_blocks(lines, include_unclosed=include_unclosed)
            for i in range(block.start, block.stop)}
