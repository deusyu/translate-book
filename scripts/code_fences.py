"""Where fenced code starts and ends in Markdown, as Pandoc and CommonMark read it."""

import re

# Attributes may hold backticks in their values: ```{.python title="use `pip`"}
_ATTRIBUTES = r'''\{(?:[^`"'={}]|=(?:"(?:\\.|[^"\\])*"|'(?:\\.|[^'\\])*'|[^\s"'}][^\s}]*(?=[\s}])|(?=[\s}])))*\}'''
# With any other backtick behind it, ``` starts inline code: ```x``` is a word.
_OPENING_RE = re.compile(r' {0,3}(`{3,}(?=[^`]*$|\s*(?:[^\s`{}]+\s*)?' + _ATTRIBUTES + r'\s*$)|~{3,})')
_CLOSING_RE = re.compile(r' {0,3}(`{3,}|~{3,})\s*$')


def opening_fence(line):
    """The backticks or tildes with which line opens a code block, else None.

    line is the original one: with four spaces before it, a fence is itself
    the text of an indented code block.
    """
    match = _OPENING_RE.match(line)
    return match.group(1) if match else None


def closes_fence(line, fence, margin=''):
    """Whether line ends the code block that fence opened: only the same
    character, at least as many times, indented by up to three spaces, not
    counting the margin of the list item or note the block is in."""
    match = _CLOSING_RE.match(line[len(margin):] if line.startswith(margin) else line)
    return bool(match) and match.group(1).startswith(fence)
