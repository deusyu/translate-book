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
# Lines after which Pandoc starts a new block without a blank line. An inline
# tag or an autolink is not one of them: it belongs to a paragraph.
_BLOCK_TAGS = (
    'address|article|aside|blockquote|body|canvas|caption|center|col|colgroup|dd|details|dir|div|dl|dt|fieldset|'
    'figcaption|figure|footer|form|frameset|h[1-6]|head|header|hgroup|hr|html|isindex|li|main|menu|meta|nav|'
    'noframes|ol|output|p|pre|script|section|summary|table|tbody|td|textarea|tfoot|th|thead|title|tr|ul')
_PARAGRAPH_END = re.compile(rf'.*</?(?:{_BLOCK_TAGS})\b[^<>]*>\s*$|:{{3,}}\s*$', re.IGNORECASE)
# These are blocks only where no paragraph is open: an HTML comment, a tag that
# can also be inline, a link definition, a div, and a row of a table.
_NOT_A_PARAGRAPH = re.compile(
    r'<!--.*-->\s*$|</?(?:applet|audio|button|del|embed|iframe|ins|map|noscript|object|progress|source|style|svg|'
    r'track|video)\b[^<>]*>(?:.*</\w+>)?\s*$|\[[^\]^][^\]]*\]:\s*\S|:{3,}\s*(?:\S+|\{.*\})\s*:*\s*$|'
    r'\|(?: |.*\|\s*$)|\+[-=:+]+\+\s*$|\\(?:clear|cleardouble|new)page\s*$|\\pagebreak\s*$', re.IGNORECASE)
# What Pandoc accepts after a fence: one word, attributes in braces, or both.
_ATTRIBUTES = re.compile(r'''[^`{}\s]*\s*\{(?:\s|-|\#[\w:.-]+(?![\w:.-])|\.[^\W\d_][\w:.-]*(?![\w:.-])
    |[^\W\d_][\w:.-]*=(?:"(?:\\.|[^"\\])*"|'(?:\\.|[^'\\])*'|(?!["'])(?:\\.|[^\s}\\])*(?=[\s}])))*\}
    |\{=[\w-]+\}''', re.VERBOSE)


class CodeBlock(NamedTuple):
    start: int
    stop: int
    fence: str  # empty for indented code
    nested: bool
    is_text: bool  # Pandoc reads it as part of a paragraph.


def _opening_fence(line):
    """Return the delimiter alone, after container prefixes have been removed,
    and whether Pandoc accepts the text after it."""
    match = _FENCE.match(line)
    if not match:
        return '', False
    fence, info = match.groups()
    info = info.strip()
    # ```js title="a.js" opens a block although Pandoc wants braces: were it
    # rejected, its closing fence would open one and hide the text after it.
    valid = bool(re.fullmatch(r'[^`{}\s]*', info) or _ATTRIBUTES.fullmatch(info))
    if '`' in info and not valid:
        return '', False
    return fence, valid


def _line(line):
    """Quote depth, indentation within the quote, and the remaining text."""
    line = line.expandtabs(4)
    quote = _QUOTE.match(line)
    prefix = quote.group() if quote else ''
    body = line[len(prefix):].lstrip(' ')
    return prefix.count('>'), len(line) - len(prefix) - len(body), body


def _end(lines, start, depth, margin, fence, before_blank=False):
    """Find a bare closing delimiter within this container."""
    for i in range(start + 1, len(lines)):
        level, indent, body = _line(lines[i])
        if before_blank and not body:
            break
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
    in_note = after_quote = False
    paragraph = 0  # Lines of the open paragraph so far.
    unclosed = float('inf')  # As unmatched, for tildes up to the next blank line.

    def fence_at(i, depth, margin, body, in_text):
        """The fence that line i opens, and whether Pandoc reads it as text.
        Tildes cannot interrupt a paragraph, and they also decorate prose:
        ~~~ End of Part One ~~~. Such a fence has to close before a blank line,
        or it would hide all text up to the next one."""
        nonlocal unclosed
        fence, valid = _opening_fence(body)
        is_text = fence[:1] == '~' and (in_text or not valid)
        if is_text:
            nested = depth or margin
            if (not nested and len(fence) >= unclosed
                    or not _end(lines, i, depth, margin, fence, before_blank=True)):
                if not nested:
                    unclosed = min(unclosed, len(fence))
                return '', True
        return fence, is_text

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
                # Unquoted lines belong to the quote up to the next blank line.
                after_quote = True
            block_start = after_blank = True
        if not body:
            block_start = after_blank = True
            after_quote = False
            paragraph = 0
            unclosed = float('inf')
            i += 1
            continue

        # Without a blank line before it, unindented text still belongs to
        # the item above. Only another item, note or fence ends that item, and
        # only another note or a backtick fence ends the text of a note.
        if indent < margins[-1]:
            if not (after_blank or _NOTE.match(body) or _ITEM.match(body) and not in_note
                    or fence_at(i, depth, indent, body, in_note)[0]):
                block_start = False
                paragraph += 1
                i += 1
                continue
            if not after_blank or _ITEM.match(body) or _NOTE.match(body):
                # Of a note's own text only a fence gets here, and tildes are text there.
                paragraph = int(in_note and not after_blank and not _NOTE.match(body))
                after_quote = False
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
                yield CodeBlock(i, stop, '', bool(depth or margin), False)
                i = stop
                paragraph = 0
                unclosed = float('inf')
                continue
        else:
            margin = indent
            label = _ITEM.match(body) or _NOTE.match(body)
            # Not a rule such as * * *, nor text: only a definition or an
            # item of the same list can follow a paragraph's line.
            if _BLOCK_END.match(body) or paragraph and len(margins) == 1 and body[0] not in ':~':
                label = None
            while label:
                # An item or note can start with an item or a fence: - - ~~~
                in_note = body[0] == '['
                margin += 4 if body[0] in ':~[' else label.end()
                margins.append(margin)
                body = body[label.end():].lstrip(' ')
                paragraph = 0
                label = _ITEM.match(body) or _NOTE.match(body)
            margin = margins[-1]
            fence, is_text = fence_at(i, depth, margin, body, paragraph or after_quote)
            if fence:
                nested = bool(depth or margin)
                stop = None
                if nested or len(fence) < unmatched.get(fence[0], float('inf')):
                    stop = _end(lines, i, depth, margin, fence)
                    if not stop and not nested:
                        unmatched[fence[0]] = len(fence)
                if not stop and not nested and include_unclosed and not is_text:
                    stop = len(lines)
                if stop:
                    yield CodeBlock(i, stop, fence, nested, is_text)
                    i = stop
                    # Text goes on after the closing line, as after a second line.
                    block_start, paragraph = not is_text, 2 if is_text else 0
                    unclosed = float('inf')
                    continue
        block_start = bool(_BLOCK_END.match(body))
        underline = paragraph < 2 and re.match(r'-+\s*$', body) or paragraph == 1 and re.match(r'=+\s*$', body)
        if (not body or underline or _PARAGRAPH_END.match(body)
                or not paragraph and (block_start or _NOT_A_PARAGRAPH.match(body))):
            paragraph = 0
        else:
            paragraph += 1
        i += 1


def code_lines(lines, *, include_text=False, **options):
    """Indices of code and its delimiters in the unmodified input. With
    include_text also of what looks like code but is text to Pandoc: it holds
    no headings, but its images and words count."""
    return {i for block in code_blocks(lines, **options) if include_text or not block.is_text
            for i in range(block.start, block.stop)}
