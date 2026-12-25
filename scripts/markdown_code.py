"""Markdown code ranges used by splitting, metadata, figures and glossary lookup.

Read the original lines, including their indentation. Only complete fences
may be split and re-wrapped: Pandoc can read a lone fence as ordinary text.
"""

import itertools
import re
from typing import NamedTuple


_FENCE = re.compile(r'^(`{3,}|~{3,})(.*)$')
_QUOTE = re.compile(r'(?: {0,3}> ?)+')
LIST_MARKER = r'(?:[*+-]|\(?(?:\d+|#|[A-Za-z]|[ivxlcdmIVXLCDM]+|@[\w-]*)[.)])'
_ITEM = re.compile(rf'(?:{LIST_MARKER}|[:~])(?: +|$)')
_NOTE = re.compile(r'\[\^[^\]\s]+\]:')
_BLOCK_END = re.compile(r'#{1,6}(?: |$)|([-*_])(?: *\1){2,} *$')

# Lines after which Pandoc starts a new block without a blank line. Taking a
# line for one of them by mistake makes code of the text after it, so they are
# matched in full. An inline tag or an autolink belongs to a paragraph.
_BLOCK_TAG = (
    '(?:address|article|aside|blockquote|body|canvas|caption|center|col|colgroup|dd|details|dir|div|dl|dt|fieldset|'
    'figcaption|figure|footer|form|frameset|h[1-6]|head|header|hgroup|hr|html|isindex|li|main|menu|meta|nav|'
    'noframes|ol|output|p|pre|script|section|summary|table|tbody|td|textarea|tfoot|th|thead|title|tr|ul)')
# These tags are blocks only where no paragraph is open.
_OTHER_TAG = ('(?:applet|audio|button|del|embed|iframe|ins|map|noscript|object|progress|source|style|svg|track|'
              'video)')
_TAG_REST = r"""(?=[\s/>])(?:\s|/|[A-Za-z_][\w:-]*(?=[\s/>=])(?:\s*=\s*(?:"[^"]*"|'[^']*'|[^\s"'>]+(?=[\s>])))?)*>"""
_PARAGRAPH_END = re.compile(rf'(?:\\.|[^\\])*?<(/?{_BLOCK_TAG}){_TAG_REST}\s*$', re.IGNORECASE | re.DOTALL)
_TITLE = r"""(?:"(?!\s)(?:\\.|[^"\\]|"(?=\w))*"(?!\w)|'(?!\s)(?:\\.|[^'\\]|'(?=\w))*'(?!\w)|\((?:\\.|[^()\\])*\))"""
_LINK_ATTRIBUTES = r"""\{(?:[ ]*(?:[#.][^\W\d][\w:.-]*|[\w:-]+=(?:"[^"\n]*"|[^\s"{}]+)))*[ ]*\}"""
_GAP = r'[ ]*\n?[ ]*'
_OWN_BLOCK = re.compile(rf"""(?:
      <!--(?:(?!-->).)*--> | <\?(?:(?!\?>).)*\?>
    | <({_OTHER_TAG}){_TAG_REST}(?:(?:(?!</\1).)*</\1\s*>)? | </{_OTHER_TAG}\s*>
    | \[(?![@^])(?:\\.|[^\[\]\\]|\[[^\[\]]*\])*\]:{_GAP}   # A link definition.
      (?:<[^>\n]*>|(?![ ]*<[^>\n]*>)(?:[ ]*(?!\[|{_TITLE}|{_LINK_ATTRIBUTES})\S+(?!\S))+)
      (?:{_GAP}{_TITLE}|(?!{_GAP}{_TITLE}))(?:{_GAP}{_LINK_ATTRIBUTES})?
    | \\(?:(?:clear|cleardouble|new)page|pagebreak)
    )[ ]*(?=\n|$)""", re.IGNORECASE | re.DOTALL | re.VERBOSE)
_DIV = re.compile(r':{3,} *(?:\{[^{}]*\}|[^\s:{}]+) *:*\s*$')
_DIV_END = re.compile(r':{3,}\s*$')
_PIPE_RULE = re.compile(r'(?=.*[|+])\|? *:?-+:? *(?:[|+] *:?-+:? *)*\|?\s*$')
_GRID_RULE = re.compile(r'\+(?:[-=:]+\+)+\s*$')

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


def _own_block(lines, start, depth, body, indented):
    """How many lines the block takes that starts with body, if Pandoc ends it
    without a blank line: a table, a tag, a comment or a link definition. Only
    a pipe table and a link definition can be indented."""
    def following():
        for i in range(start + 1, len(lines)):
            level, indent, rest = _line(lines[i])
            if level != depth or not rest:
                return
            yield indent, rest

    count = 1
    if body[0] == '+' and not indented and _GRID_RULE.match(body):
        for size, (_, row) in enumerate(following(), 2):
            if row[0] not in '+|':
                break
            if size > 2 and _GRID_RULE.match(row):
                count = size
        return count if count > 1 else 0
    if '|' in body:
        rows = following()
        _, rule = next(rows, (0, ''))
        if _PIPE_RULE.match(rule):
            return 2 + sum(1 for _ in itertools.takewhile(lambda row: '|' in row[1], rows))
        if re.match(r'\|(?: |$)', body) and not indented:  # A line block. Its lines can be wrapped.
            return 1 + sum(1 for _ in itertools.takewhile(
                lambda row: row[0] or re.match(r'\|(?: |$)', row[1]), following()))
    if body[0] == '[' or body[0] in '<\\' and not indented:
        rows = [body, *(row for _, row in itertools.islice(following(), 20))]
        match = _OWN_BLOCK.match('\n'.join(rows)[:5000])  # Quadratic for unclosed quotes.
        if match:
            return match.group().count('\n') + 1
    return 0


def _last_tag(lines, i, body, paragraph):
    """The name in the tag, such as </p>, that ends this line of a paragraph.
    The tag can have started on an earlier line."""
    if not body.rstrip().endswith('>'):
        return ''
    match = _PARAGRAPH_END.match(body)
    if not match and '<' not in body:
        before = [_line(line)[2] for line in lines[i - min(paragraph, 5):i]]
        match = _PARAGRAPH_END.match('\n'.join([*before, body]))
    return match.group(1).lower() if match else ''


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


def _indented_stop(lines, start, depth, margin):
    """End of the indented code that starts at this line of the container."""
    stop = start + 1
    for i in range(stop, len(lines)):
        level, indent, body = _line(lines[i])
        if level != depth or body and indent < margin + 4:
            break
        if body:
            stop = i + 1
    return stop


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
    later = False  # In a list item, after its first blank line.
    paragraph = 0  # Lines of the open paragraph so far.
    block_stop = 0  # End of the last block that _own_block found.
    before_code = False  # Whether indented code can follow the open block.
    divs = 0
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
            block_start, after_blank = not after_quote, True
        if not body:
            block_start = after_blank = True
            after_quote = False
            later = margins[-1] > 0
            paragraph = 0
            unclosed = float('inf')
            i += 1
            continue

        # Without a blank line before it, unindented text still belongs to
        # the item above. Only another item, note or fence ends that item, and
        # only another note or a backtick fence ends the text of a note. In
        # the later paragraphs of an item, too, tildes are text. Backticks
        # there count as code even around a blank line, where Pandoc sees text.
        if indent < margins[-1]:
            if not (after_blank or _NOTE.match(body)
                    or _ITEM.match(body) and not in_note and not (later and body[0] in ':~')
                    or fence_at(i, depth, indent, body, in_note or later)[0]):
                block_start = False
                paragraph += 1
                i += 1
                continue
            if not after_blank or _ITEM.match(body) or _NOTE.match(body):
                # Of the text itself only a fence gets here.
                paragraph = int(not after_blank and not _NOTE.match(body)
                                and (in_note or later and not _ITEM.match(body)))
                after_quote = False
        after_blank = False

        # A list continuation can have four leading spaces without being
        # code. Only subtract the item's own margin, never all whitespace.
        while indent < margins[-1]:
            margins.pop()
        if fenced_only and block_start and indent >= margins[-1] + 4:
            margins.append(indent)
        margin = margins[-1]
        indented = indent > margin
        if indent >= margin + 4:
            if block_start:
                stop = _indented_stop(lines, i, depth, margin)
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
            if _BLOCK_END.match(body) or paragraph and len(margins) == 1 and (body[0] not in ':~' or paragraph > 1):
                label = None
            starts_with_code = False
            while label:
                # An item or note can start with an item or a fence: - - ~~~
                if len(margins) == 1:
                    later = False
                in_note = body[0] == '['
                rest = body[label.end():].lstrip(' ')
                marker = len(body[:label.end()].rstrip(' '))
                spaces = len(body) - marker - len(rest)
                # Four spaces more than needed make the rest of the line code.
                starts_with_code = bool(rest) and spaces >= (8 if in_note else 5) and not fenced_only
                margin += 4 if in_note else marker + 1 if starts_with_code or not rest else label.end()
                margins.append(margin)
                body = rest
                indented = False
                paragraph = 0
                label = None if starts_with_code else _ITEM.match(body) or _NOTE.match(body)
            margin = margins[-1]
            if starts_with_code:
                stop = _indented_stop(lines, i, depth, margin)
                yield CodeBlock(i, stop, '', True, False)
                i = stop
                block_start = True
                continue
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
        if body and not paragraph and i >= block_stop:
            block_stop = i + _own_block(lines, i, depth, body, indented)
            before_code = not re.match(r'\\|<(?!!--)|\|(?: |$)', body)
        block_start = (not body or not paragraph and bool(_BLOCK_END.match(body)) and not (indented and body[0] == '#')
                       or paragraph == 1 and bool(re.match(r'(?:=+|-+)\s*$', body)))
        ends = not block_start and i == block_stop - 1
        tag = '' if block_start or ends else _last_tag(lines, i, body, paragraph)
        if tag:
            ends, before_code = True, tag[0] == '/' or tag == 'div'
        if _DIV.match(body) and not paragraph and not indented:
            divs += 1
            ends = before_code = True
        elif divs and _DIV_END.match(body):
            divs -= 1
            ends = before_code = True
        paragraph = 0 if block_start or ends else paragraph + 1
        block_start = block_start or ends and before_code
        i += 1


def code_lines(lines, *, include_text=False, **options):
    """Indices of code and its delimiters in the unmodified input. With
    include_text also of what looks like code but is text to Pandoc: it holds
    no headings, but its images and words count."""
    return {i for block in code_blocks(lines, **options) if include_text or not block.is_text
            for i in range(block.start, block.stop)}
