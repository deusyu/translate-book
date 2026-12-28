import process_guard  # noqa: F401  first, so it guards every process the tests below start
import contextlib
import difflib
import errno
import io
import json
import os
import re
import shutil
import sys
import tempfile
import unittest
from html.parser import HTMLParser
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from compat import chdir, enter_context


SCRIPT_DIR = Path(__file__).resolve().parents[1] / "scripts"
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

import bilingual  # noqa: E402
import chunk_context  # noqa: E402
import convert  # noqa: E402
import manifest  # noqa: E402
import merge_and_build  # noqa: E402
from design_tokens import reader_template  # noqa: E402


# Every kind of block the markers must not go inside, and text that looks
# like a marker in code, in a block and inline.
TRICKY = (
    "Lead paragraph before any heading.\n\n"
    "# Chapter 1\n\n"
    "```python\ncode with a blank line\n\n<!-- tb:0001.001 -->\nstill code\n```\n\n"
    "~~~\ntilde fence\n\n```\ninner backticks\n```\n~~~\n\n"
    "````markdown\n```\nnested fence\n```\n\n<!-- tb:0009.009 -->\n````\n\n"
    "::: {.note}\nA div paragraph.\n\n::: inner\nNested div.\n\n<!-- tb:0007.007 -->\n:::\n\n"
    "Still the div.\n:::\n\n"
    "<div class=\"box\">\n\nInside an HTML block.\n\n<!-- tb:0002.002 -->\n\n</div>\n\n"
    "<!--\nA multi-line comment\n\nwith a blank line\n-->\n\n"
    "<!-- closed --> <!-- opened on the same line\n\nstill the comment -->\n\n"
    "<div title=\"</div>\">\nA tag in a quoted value.\n\nStill in the quoted div.\n</div>\n\n"
    "- loose item one\n\n- loose item two\n\n  continued in item two\n\n"
    "> quote one\n>\n> quote two\n\n"
    "| a | b |\n|---|---|\n| 1 | 2 |\n\n"
    "--------------------------------\nHead   Wide header\n------ -------------------------\n"
    "One    A row that runs on\n       to a second line.\n\nTwo    Another row.\n"
    "--------------------------------\n\n"
    "------ -------------------------\nNo     header, rows apart\n\nAt     all\n"
    "------ -------------------------\n\n"
    "A rule follows.\n\n------------------------------------------------------------------------\n\n"
    "Setext heading\n--------------\n\n"
    "Term\n: Definition one\n\n: Definition two\n\n"
    "Inline `<!-- tb:0003.003 -->` code and text <!-- tb:0004.004 --> inline.\n\n"
    "A note.[^1]\n\n"
    "[^1]: The note.\n\n    It goes on.\n\n    <!-- tb:0005.005 -->\n\n"
    "# Chapter 2\n\n"
    "Last paragraph.\n"
)
LITERAL_IDS = ("0001.001", "0009.009", "0007.007", "0002.002", "0003.003", "0004.004", "0005.005")
# Sizes from one chunk per chapter down to splits inside code blocks and lists.
SIZES = (100000, 120, 20)
# A line of the book's own that reads as a marker at the top level.
STANDALONE = "Before.\n\n<!-- tb:0001.002 -->\n\nAfter.\n"


def split(text, size, numbered):
    with tempfile.TemporaryDirectory() as tmp:
        md = Path(tmp) / "input.md"
        md.write_text(text, encoding="utf-8")
        with contextlib.redirect_stdout(io.StringIO()):
            chunks = convert.split_markdown_structured(str(md), size, numbered=numbered)
    return [data.decode("utf-8") for data in chunks.values()]


def translate(text):
    """A stand-in translation: every line but the marker lines upper-cased,
    with image and link targets kept (the book's are lower case)."""
    lines = []
    for line in text.split("\n"):
        if bilingual._marker_id(line) is None:
            line = re.sub(r"(\]\(|SRC=['\"]?)([^)'\" >]*)", lambda m: m.group(1).lower() + m.group(2).lower(),
                          line.upper())
        lines.append(line)
    return "\n".join(lines)


def write_temp(temp, book, size=100000, numbered=True, translation=translate):
    """A temp dir as a translated run leaves it, split by convert.py; returns the chunk names."""
    temp.mkdir(exist_ok=True)
    (temp / "input.md").write_text(book, encoding="utf-8")
    with contextlib.redirect_stdout(io.StringIO()):
        count = convert._do_split_and_manifest(str(temp), str(temp / "input.md"), size, numbered)
    assert count, "the split failed"
    names = sorted(p.name for p in temp.glob("chunk*.md"))
    for name in names:
        (temp / f"output_{name}").write_text(translation((temp / name).read_text(encoding="utf-8")),
                                             encoding="utf-8")
    (temp / "config.txt").write_text("output_lang=zh\nsource_language=en_GB\noriginal_title=Book\n",
                                     encoding="utf-8")
    return names


def merge(temp):
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        ok = merge_and_build.merge_markdown_files(str(temp))
    return ok, out.getvalue()


def preserve_first(temp, book):
    """The first section has a local copy, the others have model outputs."""
    names = write_temp(temp, book)
    (temp / f"output_{names[0]}").write_bytes((temp / names[0]).read_bytes())
    with contextlib.redirect_stdout(io.StringIO()):
        manifest.create_manifest(str(temp), names, str(temp / "input.md"), preservation={
            "version": 1,
            "categories": ["copyright"],
            "chunks": {"chunk0001": {"category": "copyright", "reason": "test"}},
        })


def pandoc_blocks(text):
    result = process_guard.run_tool("pandoc", "--from", "markdown", "--to", "json", input=text)
    assert result.returncode == 0, result.stderr
    return json.loads(result.stdout)["blocks"]


def is_marker_block(block):
    return block["t"] == "RawBlock" and re.fullmatch(r"<!-- tb:\d{4}\.\d{3} -->\n?", block["c"][1])


class MarkerTests(unittest.TestCase):
    def test_marker_format(self):
        self.assertEqual(bilingual.marker(12, 3), "<!-- tb:0012.003 -->")

    def test_only_whole_marker_lines_at_the_top_level_are_removed(self):
        text = ("<!-- tb:0001.001 -->\nA <!-- tb:0001.009 --> b.\n\n  <!-- tb:0001.008 -->\n"
                "<!--  tb:0001.007 -->\n\n```\n<!-- tb:0001.006 -->\n```\n\n30|<!-- tb:0001.002 -->\nB.\r\n"
                "<!-- tb:0001.003 -->  \r\n")
        self.assertEqual(bilingual.strip_markers(text),
                         "A <!-- tb:0001.009 --> b.\n\n  <!-- tb:0001.008 -->\n<!--  tb:0001.007 -->\n\n"
                         "```\n<!-- tb:0001.006 -->\n```\n\nB.\r\n")

    def test_a_chunk_that_starts_inside_a_fence_is_read_with_the_book(self):
        texts = ["~~~\nopen\n", "<!-- tb:0002.001 -->\n~~~\n\n<!-- tb:0002.002 -->\nAfter.\n"]
        self.assertEqual(bilingual.strip_book(texts, [False, True])[1],
                         "<!-- tb:0002.001 -->\n~~~\n\nAfter.\n")


class NumberingTests(unittest.TestCase):
    """Invariant 2: markers go only between top-level blocks."""

    def test_removing_the_markers_gives_the_plain_chunks_back(self):
        for size in SIZES:
            with self.subTest(size=size):
                plain, numbered = split(TRICKY, size, False), split(TRICKY, size, True)
                self.assertEqual(len(plain), len(numbered))
                marked = [a != b for a, b in zip(plain, numbered)]
                self.assertTrue(any(marked))
                self.assertEqual(bilingual.strip_book(numbered, marked), plain)

    def test_no_marker_inside_a_fence_div_html_block_or_comment(self):
        numbered = "\n\n".join(split(TRICKY, 100000, True))
        for block in (r"```python\n.*?\n```\n", r"~~~\n.*?\n~~~\n", r"````markdown\n.*?\n````\n",
                      r"::: \{\.note\}\n.*?\nStill the div\.\n:::\n", r"<div class=\"box\">\n.*?</div>\n",
                      r"<!--\nA multi-line comment.*?-->\n", r"- loose item one.*?item two\n",
                      r"Term\n.*?Definition two\n", r"\[\^1\]: The note.*?tb:0005\.005 -->\n",
                      r"-{32}\nHead.*?Another row\.\n-{32}\n", r"-{6} -{25}\nNo .*?At     all\n",
                      r"<!-- closed -->.*?still the comment -->\n", r"<div title=.*?quoted div\.\n</div>\n"):
            with self.subTest(block=block):
                found = re.search(block, numbered, re.DOTALL).group(0)
                inserted = [i for i in re.findall(r"tb:(\d{4}\.\d{3})", found) if i not in LITERAL_IDS]
                self.assertEqual(inserted, [])

    @process_guard.needs("pandoc")
    def test_each_marker_is_a_top_level_block_of_its_own_in_pandoc(self):
        for size in SIZES:
            with self.subTest(size=size):
                plain = pandoc_blocks("\n\n".join(split(TRICKY, size, False)))
                numbered = pandoc_blocks("\n\n".join(split(TRICKY, size, True)))
                self.assertGreater(len(numbered), len(plain))
                self.assertEqual([b for b in numbered if not is_marker_block(b)], plain)

    def test_quoted_attributes_protect_new_code_but_old_markers_still_strip(self):
        code = '```{.python title="use `pip`"}\nstart\n\nprint(1)\n```'
        (numbered, marked), = bilingual.number_chunks([code])
        self.assertTrue(marked)
        self.assertEqual(numbered, '<!-- tb:0001.001 -->\n' + code)
        old = numbered.replace('print(1)', '<!-- tb:0001.002 -->\nprint(1)')
        self.assertEqual(bilingual.strip_book([old], [True]), [code])

    def test_a_rule_closes_a_table_only_before_a_blank_line(self):
        kinds = bilingual.Scanner().scan("Text.\n\n---\n\nMore.\n\nTitle\n---\nText.\n\n"
                                         "---\ntitle: x\n---\n\nAfter.")
        self.assertEqual([k for k in kinds if k == bilingual.START], [bilingual.START] * 6)
        self.assertNotIn(bilingual.INSIDE, kinds[:9])
        self.assertEqual(kinds[11:14], [bilingual.INSIDE, bilingual.INSIDE, bilingual.BLANK])
        self.assertEqual(kinds[14], bilingual.START)

    def test_a_chunk_with_a_marker_line_of_its_own_is_not_marked(self):
        (text, marked), = bilingual.number_chunks([STANDALONE])
        self.assertEqual((text, marked), (STANDALONE, False))

    def test_a_chunk_with_no_block_start_is_not_marked(self):
        texts = ["```\na\n", "b\n\nc\n```\n", "---\n\n=====\n"]
        self.assertEqual(bilingual.number_chunks(texts)[1:], [(texts[1], False), (texts[2], False)])

    def test_no_marker_goes_above_a_line_pandoc_would_read_as_an_underline(self):
        (text, _), = bilingual.number_chunks(["A.\n\n---\n\n------ ----\nx y\n------ ----\n\n===\n\nB.\n"])
        self.assertEqual(text, "<!-- tb:0001.001 -->\nA.\n\n---\n\n------ ----\nx y\n------ ----\n\n===\n\n"
                               "<!-- tb:0001.002 -->\nB.\n")


class RecordTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.temp = Path(tmp.name)

    def test_record_round_trip_and_malformed_records(self):
        self.assertIsNone(bilingual.load_record(str(self.temp)))
        bilingual.save_record(str(self.temp), ["chunk0001.md", "chunk0003.md"])
        self.assertEqual(bilingual.load_record(str(self.temp)), {"chunk0001.md", "chunk0003.md"})
        self.assertFalse((self.temp / "bilingual.json.partial").exists())
        for data in ('[]', '{"marked_chunks": ["page1.md"]}', '{"marked_chunks": [], "x": 1}',
                     '{"marked_chunks": ["chunk0001.md", "chunk0001.md"]}', 'not json'):
            with self.subTest(data=data):
                (self.temp / "bilingual.json").write_text(data, encoding="utf-8")
                with self.assertRaisesRegex(ValueError, "is not a record convert.py writes"):
                    bilingual.load_record(str(self.temp))


class ConvertTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.temp = Path(tmp.name) / "book_temp"
        self.temp.mkdir()
        (self.temp / "input.md").write_text(TRICKY + "\n" + STANDALONE, encoding="utf-8")

    def split(self, bilingual_asked, size=120):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            count = convert._do_split_and_manifest(str(self.temp), str(self.temp / "input.md"), size,
                                                   bilingual_asked)
        self.assertGreater(count, 1, out.getvalue())
        return out.getvalue()

    def chunks(self):
        return {p.name: p.read_bytes() for p in sorted(self.temp.glob("chunk*.md"))}

    def test_without_bilingual_the_split_is_the_plain_split_and_leaves_no_record(self):
        self.split(False)
        self.assertFalse((self.temp / "bilingual.json").exists())
        self.assertEqual(list(self.chunks().values()),
                         [t.encode() for t in split(TRICKY + "\n" + STANDALONE, 120, False)])

    def test_bilingual_records_the_chunks_it_marked(self):
        self.split(True)
        record = bilingual.load_record(str(self.temp))
        plain = split(TRICKY + "\n" + STANDALONE, 120, False)
        for (name, data), text in zip(self.chunks().items(), plain):
            with self.subTest(name=name):
                self.assertEqual(name in record, data.decode() != text)
        standalone = next(n for n, d in self.chunks().items() if b"Before." in d)
        self.assertNotIn(standalone, record)

    def test_plain_chunks_stay_plain_when_bilingual_is_asked_later(self):
        self.split(False)
        before = self.chunks()
        out = self.split(True)
        self.assertEqual(self.chunks(), before)
        self.assertIn("were split without paragraph markers", out)
        self.assertEqual(bilingual.load_record(str(self.temp)), frozenset())

    def test_marked_chunks_stay_marked_without_bilingual(self):
        self.split(True)
        before = self.chunks()
        (self.temp / "chunk0002.md").unlink()
        out = self.split(False)
        self.assertEqual(self.chunks(), before)
        self.assertIn("were split with paragraph markers", out)

    def lose(self, name, how):
        path = self.temp / name
        if how == "missing":
            path.unlink()
        else:
            path.write_bytes(b"" if how == "empty" else b"\0" * len(path.read_bytes()))

    def test_an_unedited_chunk_is_written_again_as_it_was_split(self):
        for asked_first, asked_later in ((False, True), (False, False), (True, True), (True, False)):
            for how in ("missing", "empty", "nul"):
                with self.subTest(first=asked_first, later=asked_later, how=how):
                    for path in self.temp.iterdir():
                        if path.name != "input.md":
                            path.unlink()
                    self.split(asked_first)
                    if not asked_first:
                        self.split(True)
                    before = self.chunks()
                    self.assertEqual(bool(bilingual.load_record(str(self.temp))), asked_first)
                    self.lose("chunk0002.md", how)
                    self.split(asked_later)
                    self.assertEqual(self.chunks(), before)

    def test_an_empty_record_is_reported_as_chunks_without_markers(self):
        self.split(False)
        self.split(True)
        for asked in (False, True):
            with self.subTest(asked=asked):
                out = self.split(asked)
                self.assertIn("were split without paragraph markers", out)
                self.assertNotIn("were split with paragraph markers", out)
                self.assertEqual(bilingual.load_record(str(self.temp)), frozenset())

    def test_a_malformed_record_changes_nothing(self):
        (self.temp / "bilingual.json").write_text("[]", encoding="utf-8")
        out = io.StringIO()
        with contextlib.redirect_stdout(out), self.assertRaisesRegex(ValueError, "Nothing was changed"):
            convert._do_split_and_manifest(str(self.temp), str(self.temp / "input.md"), 120, True)
        self.assertEqual(self.chunks(), {})


class ChunkContextTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.temp = Path(tmp.name)

    def test_a_temp_dir_without_a_record_is_read_as_it_is(self):
        for n, text in enumerate(("<!-- tb:0001.001 -->\nPrevious end.", "Middle.", STANDALONE), 1):
            (self.temp / f"chunk{n:04d}.md").write_text(text, encoding="utf-8")
        ctx = chunk_context.get_neighbor_context(str(self.temp), "chunk0002.md")
        self.assertEqual(ctx["prev_excerpt"], "<!-- tb:0001.001 -->\nPrevious end.")
        self.assertEqual(ctx["next_excerpt"], STANDALONE.strip())

    def test_marked_chunks_are_read_without_their_markers(self):
        texts = ["~~~\n<!-- tb:0001.001 -->\n", "<!-- tb:0002.001 -->\n~~~\n\n<!-- tb:0002.002 -->\nEnd.",
                 "Middle.", "<!-- tb:0004.001 -->\nNext start."]
        for n, text in enumerate(texts, 1):
            (self.temp / f"chunk{n:04d}.md").write_text(text, encoding="utf-8")
        bilingual.save_record(str(self.temp), ["chunk0002.md", "chunk0004.md"])
        ctx = chunk_context.get_neighbor_context(str(self.temp), "chunk0003.md")
        self.assertEqual(ctx["prev_excerpt"], "<!-- tb:0002.001 -->\n~~~\n\nEnd.")
        self.assertEqual(ctx["next_excerpt"], "Next start.")


class MergeTests(unittest.TestCase):
    """Invariant 1, and the merge side of 2: output.md is the same with and without markers."""

    def test_preserved_headings_are_private_to_the_book_and_a_conflict_keeps_the_merge(self):
        with tempfile.TemporaryDirectory() as tmp:
            temp = Path(tmp) / "book_temp"
            preserve_first(temp, "# Original edition\n\nCredits\n\n# Chapter\n\nBody.\n")
            self.assertEqual(merge_and_build.heading_outline(str(temp)), [
                "output_chunk0001.md: [preserved original, do not edit]",
                "output_chunk0002.md:2: # CHAPTER",
            ])
            ok, out = merge(temp)
            self.assertTrue(ok, out)
            previous = (temp / "output.md").read_text(encoding="utf-8")
            self.assertIn("# Original edition\n\nCredits", previous)
            self.assertIn("# CHAPTER\n\nBODY.", previous)
            copy = temp / "output_chunk0001.md"
            copy.write_text("My edit", encoding="utf-8")
            ok, out = merge(temp)
            self.assertFalse(ok)
            self.assertIn("output_chunk0001.md", out)
            self.assertEqual((temp / "output.md").read_text(encoding="utf-8"), previous)
            self.assertEqual(copy.read_text(encoding="utf-8"), "My edit")

    def test_a_temp_dir_without_a_record_merges_every_byte(self):
        for book in (TRICKY, STANDALONE, TRICKY + "\n" + STANDALONE):
            with self.subTest(book=book[:20]), tempfile.TemporaryDirectory() as tmp:
                temp = Path(tmp) / "book_temp"
                names = write_temp(temp, book, size=120, numbered=False)
                # Marker lines a translation added are the book's own here: no record.
                out_file = temp / f"output_{names[0]}"
                out_file.write_text("<!-- tb:0001.001 -->\n" + out_file.read_text(encoding="utf-8"),
                                    encoding="utf-8")
                ok, out = merge(temp)
                self.assertTrue(ok, out)
                expected = "".join((temp / f"output_{name}").read_text(encoding="utf-8").strip() + "\n\n"
                                   for name in names)
                self.assertEqual((temp / "output.md").read_text(encoding="utf-8"), expected)

    def test_output_md_is_the_same_with_and_without_markers(self):
        for size in SIZES:
            merged = []
            for numbered in (False, True):
                with tempfile.TemporaryDirectory() as tmp:
                    temp = Path(tmp) / "book_temp"
                    write_temp(temp, TRICKY + "\n" + STANDALONE, size=size, numbered=numbered)
                    ok, out = merge(temp)
                    self.assertTrue(ok, out)
                    merged.append((temp / "output.md").read_bytes())
            with self.subTest(size=size):
                self.assertEqual(merged[0], merged[1])

    def test_a_marker_line_behind_a_line_number_goes_whole(self):
        merged = []
        for prefix in ("", "30|", "  30→", "L30:"):
            with tempfile.TemporaryDirectory() as tmp:
                temp = Path(tmp) / "book_temp"
                names = write_temp(temp, TRICKY)
                out_file = temp / f"output_{names[1]}"
                out_file.write_text(out_file.read_text(encoding="utf-8").replace(
                    "<!-- tb:0002.002 -->\n```", prefix + "<!-- tb:0002.002 -->\n```", 1), encoding="utf-8")
                ok, out = merge(temp)
                self.assertTrue(ok, out)
                merged.append((temp / "output.md").read_bytes())
        self.assertEqual(len(set(merged)), 1)

    def test_a_malformed_record_stops_the_merge(self):
        with tempfile.TemporaryDirectory() as tmp:
            temp = Path(tmp) / "book_temp"
            write_temp(temp, TRICKY)
            (temp / "bilingual.json").write_text("{}", encoding="utf-8")
            ok, out = merge(temp)
            self.assertFalse(ok)
            self.assertIn("is not a record convert.py writes", out)


class PairTests(unittest.TestCase):
    SOURCE = "<!-- tb:0001.001 -->\n# Title\n\n<!-- tb:0001.002 -->\nOne.\n\n<!-- tb:0001.003 -->\nTwo.\n"

    def pair(self, translation, source=None, marked=True, before=()):
        chunks = [(f"chunk{n:04d}.md", text, translate(text), False) for n, text in enumerate(before, 1)]
        chunk = bilingual.pair_book(chunks + [("chunk0009.md", source or self.SOURCE, translation, marked)])[-1]
        joined = [("\n".join(s).strip(), "\n".join(t).strip()) for s, t in chunk.pairs]
        return joined, chunk

    def test_pairs_follow_the_markers(self):
        pairs, chunk = self.pair(translate(self.SOURCE))
        self.assertEqual(pairs, [("# Title", "# TITLE"), ("One.", "ONE."), ("Two.", "TWO.")])
        self.assertIsNone(chunk.problem)

    def test_text_before_the_first_marker_is_a_pair_of_its_own(self):
        source = "still the code\n```\n\n" + self.SOURCE
        pairs, chunk = self.pair(translate(source), source, before=["```\ncode\n"])
        self.assertIsNone(chunk.problem)
        self.assertEqual(pairs[0], ("still the code\n```", "STILL THE CODE\n```"))
        source = "Lead.\n\n" + self.SOURCE
        _, chunk = self.pair(translate(self.SOURCE), source)
        self.assertEqual(chunk.problem, "text before the first marker in the source chunk only")
        self.assertEqual(len(chunk.pairs), 1)

    def test_a_marker_with_nothing_under_it_joins_the_next_pair(self):
        translation = "<!-- tb:0001.001 -->\n<!-- tb:0001.002 -->\n# TITLE ONE.\n\n<!-- tb:0001.003 -->\nTWO.\n"
        pairs, chunk = self.pair(translation)
        self.assertIsNone(chunk.problem)
        self.assertEqual(pairs, [("# Title\n\nOne.", "# TITLE ONE."), ("Two.", "TWO.")])

    def test_an_empty_last_marker_joins_the_pair_before(self):
        translation = "<!-- tb:0001.001 -->\n# TITLE\n\n<!-- tb:0001.002 -->\nONE. TWO.\n<!-- tb:0001.003 -->\n"
        pairs, _ = self.pair(translation)
        self.assertEqual(pairs[-1], ("One.\n\nTwo.", "ONE. TWO."))

    def test_a_marker_behind_a_line_number_pairs_and_is_counted(self):
        pairs, chunk = self.pair(translate(self.SOURCE).replace("<!-- tb:0001.002", "12|<!-- tb:0001.002"))
        self.assertIsNone(chunk.problem)
        self.assertEqual(chunk.prefixed, 1)
        self.assertEqual(pairs[1], ("One.", "ONE."))

    def test_mismatched_markers_pair_the_chunk_as_a_whole(self):
        def changed(old, new):
            return translate(self.SOURCE).replace(old, new, 1)
        for translation, problem in (
                (changed("<!-- tb:0001.002 -->\n", ""), "1 marker(s) missing (0001.002)"),
                (changed("TWO.", "TWO.\n\n<!-- tb:0001.009 -->\nX."), "1 marker(s) not in the source (0001.009)"),
                (changed("TWO.", "TWO.\n\n<!-- tb:0001.002 -->\nX."), "marker(s) repeated (0001.002)"),
                (changed("<!-- tb:0001.002 -->", "<!-- tb:0001.002 --> ONE"),
                 "1 marker(s) not on a line of their own, or altered"),
                (changed("<!-- tb:0001.002 -->", "<!--tb:0001.002-->"),
                 "1 marker(s) not on a line of their own, or altered"),
                ("ONE. TWO.\n", "no markers in the translation"),
                ("LEAD.\n\n" + translate(self.SOURCE), "text before the first marker in the translation only")):
            with self.subTest(problem=problem):
                pairs, chunk = self.pair(translation)
                self.assertEqual(chunk.problem, problem)
                self.assertEqual(len(pairs), 1)

    def test_every_line_is_in_a_pair(self):
        for size in SIZES:
            numbered = split(TRICKY, size, True)
            plain = split(TRICKY, size, False)
            chunks = [(f"chunk{n:04d}.md", text, translate(text), text != p)
                      for n, (text, p) in enumerate(zip(numbered, plain), 1)]
            for chunk, source in zip(bilingual.pair_book(chunks), plain):
                with self.subTest(size=size, chunk=chunk.name):
                    self.assertEqual("\n".join(line for pair in chunk.pairs for line in pair[0]), source)


class RenderSideTests(unittest.TestCase):
    def render(self, html):
        done = SimpleNamespace(returncode=0, stdout=html, stderr="")
        with mock.patch.object(merge_and_build, "run_pandoc", return_value=done):
            return merge_and_build._render_side(["a", "b"], "src")

    def test_text_before_the_first_pair_is_laid_to_the_first_pair(self):
        self.assertEqual(self.render("stray<!--tb-pair-0-->\n<p>a</p>\n<!--tb-pair-1-->\n<p>b</p>\n"),
                         (None, "", {0}))

    def test_a_sentinel_inside_an_element_is_laid_to_the_pairs_around_it(self):
        # Pandoc 3.9 closes a <div> left open at the end of the document, around later pairs.
        self.assertEqual(self.render("<!--tb-pair-0-->\n<div>\n<p>a</p>\n<!--tb-pair-1-->\n<p>b</p>\n</div>\n")[2],
                         {0, 1})

    def test_footnotes_are_taken_out_as_either_pandoc_writes_them(self):
        body = "<!--tb-pair-0-->\n<p>a<sup>1</sup></p>\n<!--tb-pair-1-->\n<p>b</p>\n"
        for opening, closing in (('<aside id="footnotes" class="footnotes" role="doc-endnotes">', "</aside>"),
                                 ('<section id="src-footnotes" class="footnotes" role="doc-endnotes">', "</section>")):
            with self.subTest(opening=opening):
                bodies, notes, unclosed = self.render(f"{body}{opening}\n<hr />\n<ol><li>n</li></ol>\n{closing}\n")
                self.assertEqual((bodies, unclosed), (["<p>a<sup>1</sup></p>", "<p>b</p>"], set()))
                self.assertTrue(notes.startswith(f'{opening.split(" id=")[0]} id="src-footnotes"'), notes)
                self.assertTrue(notes.rstrip().endswith(closing))

    def test_a_lost_sentinel_is_laid_to_the_pair_before_it(self):
        self.assertEqual(self.render("<!--tb-pair-0-->\n<p>a b</p>\n"), (None, "", {0}))
        self.assertEqual(self.render("<!--tb-pair-0-->\n<p>a</p>\n<!--tb-pair-1-->\n<p>b</p>\n")[2], set())


class ImageTests(unittest.TestCase):
    def test_image_only_html_in_any_quoting(self):
        for html, sources in (
                ('<figure><img src="a.png" alt="x" /><figcaption>Cap</figcaption></figure>', ["a.png"]),
                ("<p><img src='b.png'></p>", ["b.png"]),
                ("<p><img alt='q' src=c.png></p>", ["c.png"]),
                ('<p>Text <img src="a.png"></p>', None),
                ("<p>Text only</p>", None)):
            with self.subTest(html=html):
                self.assertEqual(merge_and_build._image_sources(html), sources)

    def test_html_shape_ignores_void_and_optional_end_tags(self):
        self.assertTrue(merge_and_build._html_shape("<ul><li>a<li>b</ul><p>c<br>")[0])
        self.assertFalse(merge_and_build._html_shape("<div><p>a</p>")[0])
        self.assertFalse(merge_and_build._html_shape("</div><div>")[0])
        self.assertFalse(merge_and_build._html_shape("<!--\n<p>A comment left open</p>")[0])
        self.assertTrue(merge_and_build._html_shape("<!-- a --><p>b</p><!--\nc\n-->")[0])


def css_rules(css):
    """[(media condition or None, selectors, {property: value})] of plain CSS
    with at most one level of @media; other at-rules (@keyframes) are left out."""
    css = re.sub(r"/\*.*?\*/", "", css, flags=re.S)
    rules = []

    def read(text, media):
        pos = 0
        while True:
            head = re.compile(r"\s*([^{}]+?)\s*\{").match(text, pos)
            if not head:
                return
            if head.group(1).startswith("@"):
                depth, end = 1, head.end()
                while depth:
                    depth += {"{": 1, "}": -1}.get(text[end], 0)
                    end += 1
                if head.group(1).startswith("@media"):
                    read(text[head.end():end - 1], head.group(1)[len("@media"):].strip())
                pos = end
            else:
                end = text.index("}", head.end())
                declarations = (d.split(":", 1) for d in text[head.end():end].split(";") if d.strip())
                rules.append((media, [s.strip() for s in head.group(1).split(",")],
                              {k.strip(): v.strip() for k, v in declarations}))
                pos = end + 1

    read(css, None)
    return rules


PAGE_RULES = css_rules(merge_and_build._BILINGUAL_CSS)
TEMPLATE_HTML = reader_template((SCRIPT_DIR / "template.html").read_text(encoding="utf-8"))
TEMPLATE_RULES = css_rules(TEMPLATE_HTML[TEMPLATE_HTML.index("<style>") + 7:TEMPLATE_HTML.index("</style>")])
SIDE_MODE = "screen and (min-width: 1100px)"
CJK = ("zh", "ja", "ko")


def visible_words(html):
    """The words of the page a reader sees: everything but scripts and styles."""
    words, skip = [], []
    reader = HTMLParser()
    reader.handle_starttag = lambda tag, attrs: skip.append(tag) if tag in ("script", "style") else None
    reader.handle_endtag = lambda tag: skip.pop() if skip and skip[-1] == tag else None
    reader.handle_data = lambda data: None if skip else words.extend(data.split())
    reader.feed(html)
    return words


class TemplateTests(unittest.TestCase):
    def test_the_page_template_is_template_html_with_columns(self):
        page = merge_and_build.bilingual_template()
        base = TEMPLATE_HTML
        self.assertIn("max-width: 1280px;", page)
        self.assertNotIn("body { max-width: 700px; }", page)
        self.assertIn("@media (max-width: 768px)", page)
        self.assertIn("$toc$", page)
        self.assertEqual(page.count("</style>"), 1)
        undone = page
        for old, new in reversed(merge_and_build._TEMPLATE_EDITS):
            self.assertEqual(undone.count(new), 1, new)
            undone = undone.replace(new, old)
        self.assertEqual(undone, base)
        self.assertFalse((SCRIPT_DIR / "template_bilingual.html").exists())

    def fill(self, title):
        with tempfile.TemporaryDirectory() as temp_dir:
            out = Path(temp_dir) / "book_bilingual.html"
            self.assertTrue(merge_and_build.apply_template_to_html(
                '<div class="pair"></div>', None, str(out), title, merge_and_build.get_lang_config("zh"),
                template_text=merge_and_build.bilingual_template()))
            return out.read_text(encoding="utf-8")

    def test_the_page_opens_with_the_book_title(self):
        page = self.fill("A & <B>")
        heading = '<header class="book-title"><h1>A &amp; &lt;B&gt;</h1></header>'
        self.assertEqual(page.count(heading), 1)
        self.assertLess(page.index(heading), page.index('<div class="pair">'))
        self.assertIn("<h1></h1>", self.fill(""))
        self.assertIn((None, [".book-title h1:empty"], {"display": "none"}), PAGE_RULES)

    def test_a_template_without_the_places_it_edits_is_an_error(self):
        with mock.patch("builtins.open", mock.mock_open(read_data="<style></style>")):
            with self.assertRaisesRegex(ValueError, "exactly once"):
                merge_and_build.bilingual_template()

    def test_language_tags_take_a_hyphen(self):
        self.assertEqual(merge_and_build._lang_attribute("en_GB"), ' lang="en-GB"')
        self.assertEqual(merge_and_build._lang_attribute("not a tag"), "")


class LayoutInvariantTests(unittest.TestCase):
    """What the page's template adds to template.html keeps these:

    1. No text lost: the page's text is what template.html would show, plus the title.
    2. Language scope: CJK typography and the Chinese fonts reach only a column
       whose lang is CJK; the source column has lang="" when its language is unknown.
    3. Screen only: the button gutter and the side TOC are screen rules; print is
       template.html's print layout.
    4. TOC mode: from 1100 px up, a side panel with no overlay and no lock;
       below, overlay and lock. The lock is a class the CSS reads, so it follows a
       resize; closing on a TOC link or a click on the page is as before.
    5. Opening the TOC moves the text and leaves its maximum width alone.

    1, and 2 on a built page, are in BilingualPageTests.
    """

    def test_language_scope_cjk_rules_only_under_a_cjk_lang(self):
        # Upright blockquote, em and i, unindented verse, emphasis dots: each
        # only under :lang() of a CJK language, the same for zh, ja and ko.
        scoped = {}
        for media, selectors, declarations in PAGE_RULES:
            for selector in selectors:
                if ":lang(" not in selector:
                    self.assertFalse({"font-style", "text-emphasis"} & set(declarations), selector)
                    continue
                self.assertIsNone(media, selector)
                match = re.fullmatch(r"\.pair (blockquote|em|i):lang\((\w+)\)( p)?", selector)
                self.assertTrue(match, selector)
                self.assertIn(match.group(2), CJK)
                element = match.group(1) + (match.group(3) or "")
                scoped.setdefault(match.group(2), set()).update((element, p, v) for p, v in declarations.items())
        expected = {("blockquote", "font-style", "normal"), ("em", "font-style", "normal"),
                    ("i", "font-style", "normal"), ("blockquote p", "text-indent", "0")}
        expected |= {(e, p, v) for e in ("em", "i")
                     for p, v in (("text-emphasis", "filled dot"), ("-webkit-text-emphasis", "filled dot"),
                                  ("text-emphasis-position", "under right"),
                                  ("-webkit-text-emphasis-position", "under right"))}
        self.assertEqual(scoped, {lang: expected for lang in CJK})
        # template.html slants em and i alike; both are set upright.
        self.assertIn((None, ["em", "i"], "italic"), [(m, s, d.get("font-style")) for m, s, d in TEMPLATE_RULES])

    def test_language_scope_only_chinese_columns_get_the_chinese_fonts(self):
        western = merge_and_build.LANG_CONFIG["en"]["font_family"]

        def font_rules(columns, page_family=western):
            return [r for r in css_rules(merge_and_build._column_fonts(columns, page_family)) if "font-family" in r[2]]

        self.assertEqual(font_rules([("src", ""), ("tgt", "en")]), [])
        self.assertEqual(font_rules([("src", "ja"), ("tgt", "en")]), [])
        self.assertEqual(font_rules([("src", "ko"), ("tgt", "fr")]), [])
        # The elements template.html gives the page's font by name.
        named = {s for _, selectors, d in TEMPLATE_RULES if d.get("font-family") == "$body_font$" for s in selectors}
        self.assertEqual(named, {"body", "h1", "h2", "h3", "h4", "h5", "h6", "p", "blockquote"})
        chinese = merge_and_build.LANG_CONFIG["zh"]["font_family"]
        for tag, last, other in (("zh-CN", "'SimSun'", "'PMingLiU'"), ("zh-Hans-TW", "'SimSun'", "'PMingLiU'"),
                                 ("zh-TW", "'PMingLiU'", "'SimSun'"), ("zh-HK", "'PMingLiU'", "'SimSun'"),
                                 ("zh-Hant", "'PMingLiU'", "'SimSun'")):
            for side, other_side in (("tgt", "src"), ("src", "tgt")):
                with self.subTest(tag=tag, side=side):
                    (rule,) = font_rules([(side, tag), (other_side, "en")])
                    self.assertIsNone(rule[0])
                    self.assertEqual(set(rule[1]), {f".pair > .{side}" + ("" if e == "body" else f" {e}")
                                                    for e in named})
                    family = rule[2]["font-family"]
                    self.assertTrue(family.startswith(chinese[:-len("serif")]), family)
                    self.assertTrue(family.endswith(f"{last}, serif"), family)
                    self.assertNotIn(other, family)
        self.assertEqual(merge_and_build.bilingual_template().count(merge_and_build._COLUMN_FONTS), 1)

    def test_language_scope_columns_of_words_are_ragged_with_western_letters(self):
        # A column not known to be CJK (its tag may be empty) is set ragged
        # right, as justified narrow columns of words open wide gaps; on a
        # page whose font is a CJK one its letters come from Western serif
        # faces, and anything else in it still falls through to the page's font.
        western = merge_and_build.LANG_CONFIG["en"]["font_family"]
        named = [""] + [f" {e}" for e in ("h1", "h2", "h3", "h4", "h5", "h6", "p", "blockquote")]
        for target in ("zh", "ja", "ko"):
            page = merge_and_build.LANG_CONFIG[target]["font_family"]
            for src in ("", "en-GB", "fr"):
                with self.subTest(target=target, src=src):
                    rules = css_rules(merge_and_build._column_fonts([("src", src), ("tgt", target)], page))
                    src_rules = [(s, d) for _, s, d in rules if s[0].startswith(".pair > .src")]
                    self.assertIn(([f".pair > .src{e}" for e in named],
                                   {"font-family": western[:-len("serif")] + page}), src_rules)
                    self.assertIn(([".pair > .src p", ".pair > .src li", ".pair > .src blockquote"],
                                   {"text-align": "left", "-webkit-hyphens": "auto", "hyphens": "auto"}), src_rules)
                    # The CJK column stays justified.
                    self.assertFalse([d for _, s, d in rules
                                      if s[0].startswith(".pair > .tgt") and "text-align" in d])
        # A page in a language of words already has Western faces: only the alignment.
        rules = css_rules(merge_and_build._column_fonts([("src", ""), ("tgt", "fr")], western))
        self.assertEqual([d for _, _, d in rules], [{"text-align": "left", "-webkit-hyphens": "auto",
                                                     "hyphens": "auto"}] * 2)
        # template.html justifies the elements the alignment names.
        justified = {s for _, selectors, d in TEMPLATE_RULES if d.get("text-align") == "justify" for s in selectors}
        self.assertEqual(justified, {"body", "p"})

    def test_verse_list_and_note_paragraphs_are_not_indented(self):
        # Verse with hard line breaks renders as a paragraph with <br>; it,
        # like paragraphs in list items and footnotes, takes no first-line indent.
        self.assertIn((None, [".pair p:has(> br)", ".pair li p"], {"text-indent": "0"}), PAGE_RULES)
        self.assertIn((None, ["p"]), [(m, s) for m, s, d in TEMPLATE_RULES if d.get("text-indent") == "2em"])

    def test_pairs_are_spaced_by_their_padding(self):
        self.assertIn((None, [".pair > div > :last-child"], {"margin-bottom": "0"}), PAGE_RULES)
        self.assertIn((None, [".pair > div > :first-child"], {"margin-top": "0"}), PAGE_RULES)
        self.assertIn((None, [".pair p"], {"margin-bottom": "1rem"}), PAGE_RULES)

    def test_narrow_screens_shrink_the_source_headings(self):
        narrow = "(max-width: 768px)"
        headings = [f".pair .src h{n}" for n in range(1, 7)]
        (declarations,) = [d for m, s, d in PAGE_RULES if m == narrow and s == headings]
        self.assertEqual(declarations["border-bottom"], "none")
        self.assertEqual(declarations["font-size"], "1rem")

    def test_screen_only_print_keeps_the_template_layout(self):
        # Only pair and title styling can override the shared printed page.
        for media, selectors, declarations in PAGE_RULES:
            if media and media.split(" and ")[0] == "screen":
                continue
            for selector in selectors:
                self.assertTrue(selector.startswith((".pair", ".book-title")), (media, selector))
        self.assertIn((None, ["body"], {"max-width": "none", "padding": "0", "font-size": "12pt",
                                        "line-height": "1.5", "color": "#000"}),
                      [(None, s, d) for m, s, d in TEMPLATE_RULES if m == "print"])

    def test_screen_only_the_toc_button_has_a_gutter(self):
        def rule(rules, media, selector):
            return [d for m, s, d in rules if m == media and s == [selector]][-1]

        def px(value):
            return float(value[:-3]) * 16 if value.endswith("rem") else float(value[:-2])
        button = rule(TEMPLATE_RULES, None, ".toc-toggle")
        gutter = px(rule(PAGE_RULES, "screen and (min-width: 769px)", "body")["padding-left"])
        self.assertLess(px(button["left"]) + px(button["width"]), gutter)
        # Narrow screens have no room for a gutter: the margins are even and
        # the button sits in the bottom right corner, open, closed or hovered.
        narrow = "screen and (max-width: 768px)"
        self.assertEqual(rule(TEMPLATE_RULES, "(max-width: 768px)", "body")["padding"], "1.5rem")
        self.assertEqual(rule(TEMPLATE_RULES, "(max-width: 480px)", "body")["padding"], "1.5rem 1rem")
        (corner,) = [(s, d) for m, s, d in TEMPLATE_RULES if m == narrow and ".toc-toggle" in s]
        self.assertEqual(corner[0], [".toc-toggle", ".toc-toggle.active", ".toc-toggle:hover"])
        self.assertEqual({k: corner[1][k] for k in ("left", "top", "transform")},
                         {"left": "auto", "top": "auto", "transform": "none"})
        self.assertGreaterEqual(px(corner[1]["width"]), 44)
        # The page's rules come after all of template.html's, so they win at every width.
        page = merge_and_build.bilingual_template()
        self.assertLess(page.index("@media print"), page.index(merge_and_build._BILINGUAL_CSS))

    def test_toc_mode_decides_lock_overlay_and_closing(self):
        page = merge_and_build.bilingual_template()
        # The lock is a class the CSS reads, never set inline, so it always
        # matches the media query in force, also after a resize.
        self.assertNotIn("style.overflow", page)
        self.assertEqual(page.count("document.body.classList.add('toc-open');"), 1)
        self.assertEqual(page.count("document.body.classList.remove('toc-open');"), 1)
        self.assertIn((None, ["body.toc-open"], {"overflow": "hidden"}), TEMPLATE_RULES)
        self.assertEqual([(m, d) for m, s, d in PAGE_RULES if s == ["body.toc-open"]],
                         [(SIDE_MODE, {"margin-left": "max(320px, (100% - 1280px) / 2)", "overflow": "visible"})])
        self.assertEqual([(m, d) for m, s, d in PAGE_RULES if ".toc-overlay" in s], [(SIDE_MODE, {"display": "none"})])
        # The same handler reads the computed overlay mode on both pages.
        # The browser check exercises link selection and dismissal in each mode.
        self.assertEqual(page.split("<script>")[1], TEMPLATE_HTML.split("<script>")[1])
        self.assertIn("getComputedStyle(overlay).display", page)
        self.assertIn("window.addEventListener('resize', syncPanel)", page)
        self.assertIn('id="tocOverlay" onclick="closeToc()"', page)

    def test_side_toc_moves_the_text_without_widening_it(self):
        for media, selectors, declarations in PAGE_RULES:
            if "body.toc-open" in selectors:
                self.assertFalse({"max-width", "width", "margin-right"} & set(declarations), declarations)
        self.assertFalse([s for m, s, d in PAGE_RULES if "max-width" in d and "body" in " ".join(s)])


_VOID = merge_and_build._VOID_TAGS
_OPTIONAL = merge_and_build._OPTIONAL_END_TAGS


class _PageReader(HTMLParser):
    """The page's rows, the text of each side, and every tag that does not close in order."""

    def __init__(self):
        super().__init__()
        self.rows, self.ids, self.toc, self.unclosed = [], set(), [], []
        self._stack = []   # (tag, the row side it opens or None)

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if attrs.get("id"):
            self.ids.add(attrs["id"])
        classes = (attrs.get("class") or "").split()
        if tag == "a" and any(t == "nav" or "toc" in (c or "") for t, c in self._stack):
            self.toc.append(attrs["href"])
        if tag in _VOID or tag in _OPTIONAL:
            return
        side = None
        if tag == "div" and "pair" in classes:
            self.rows.append({"id": attrs.get("id"), "classes": classes, "src": "", "tgt": "",
                              "children": [], "lang": {}})
        elif tag == "div" and self._stack and self._stack[-1][1] == "row" and classes[:1] in (["src"], ["tgt"]):
            side = classes[0]
            self.rows[-1]["children"].append(side)
            self.rows[-1]["lang"][side] = attrs.get("lang")
        if tag == "div" and "toc-content" in classes:
            side = "toc"
        self._stack.append((tag, "row" if tag == "div" and "pair" in classes else side))

    def handle_endtag(self, tag):
        if tag in _VOID or tag in _OPTIONAL:
            return
        if self._stack and self._stack[-1][0] == tag:
            self._stack.pop()
        else:
            self.unclosed.append((tag, list(self._stack)))

    def handle_data(self, data):
        side = next((s for _, s in reversed(self._stack) if s in ("src", "tgt")), None)
        if side and self.rows:
            self.rows[-1][side] += data


def words(text):
    return " ".join(text.split())


class PageCase(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.temp = Path(tmp.name) / "book_temp"

    def build(self, source_lang="en_GB"):
        out = io.StringIO()
        with contextlib.redirect_stdout(out), process_guard.library_processes("pandoc"):
            status, why = merge_and_build.build_bilingual_page(
                str(self.temp), "书", merge_and_build.get_lang_config("zh"), source_lang=source_lang)
        reader = _PageReader()
        page = self.temp / "book_bilingual.html"
        if page.exists():
            reader.feed(page.read_text(encoding="utf-8"))
            reader.close()
        return status, why, out.getvalue(), reader

    def ready(self, book, size=100000, numbered=True, translation=translate):
        names = write_temp(self.temp, book, size, numbered, translation)
        ok, out = merge(self.temp)
        self.assertTrue(ok, out)
        return names

    def render(self, markdown, prefix):
        with process_guard.library_processes("pandoc"):
            (html,), notes, _ = merge_and_build._render_side([markdown], prefix)
        reader = HTMLParser()
        text = []
        reader.handle_data = text.append
        reader.feed(html + notes)
        return words("".join(text))

    def assertWholeBook(self, page):
        """Invariant 3: each side holds the whole book, and every row's sides close their tags."""
        self.assertEqual(page.unclosed, [])
        for row in page.rows:
            expected = ["tgt"] if "figure" in row["classes"] else ["src", "tgt"]
            if "preserved" in row["classes"]:
                expected = ["src"]
            self.assertEqual(row["children"], expected, row["id"])
        sources = [(self.temp / p.name).read_text(encoding="utf-8")
                   for p in sorted(self.temp.glob("chunk*.md"))]
        record = bilingual.load_record(str(self.temp)) or frozenset()
        marked = [p.name in record for p in sorted(self.temp.glob("chunk*.md"))]
        source_md = "\n\n".join(s.strip() for s in bilingual.strip_book(sources, marked))
        self.assertEqual(words("".join(r["src"] for r in page.rows)), self.render(source_md, "src"))
        target_md = (self.temp / "output.md").read_text(encoding="utf-8")
        target = "".join(r["src"] if "preserved" in r["classes"] else r["tgt"] for r in page.rows)
        self.assertEqual(words(target), self.render(target_md, "tgt"))


@process_guard.needs("pandoc")
class BilingualPageTests(PageCase):
    def test_preserved_rows_share_the_source_and_keep_toc_and_language(self):
        preserve_first(self.temp, "# Title\n\nOriginal credits.\n\n![a figure](images/a.png)\n\n"
                                  "# Chapter\n\nNORMAL.\n")
        ok, out = merge(self.temp)
        self.assertTrue(ok, out)
        status, _, out, page = self.build()
        self.assertEqual(status, merge_and_build.FORMAT_OK, out)
        self.assertWholeBook(page)
        self.assertEqual(page.toc, ["#p1", "#p4"])
        self.assertEqual([r["lang"] for r in page.rows[:3]], [{"src": "en-GB"}] * 3)
        self.assertEqual(page.rows[-1]["children"], ["src", "tgt"])  # same text, still translated
        html = (self.temp / "book_bilingual.html").read_text(encoding="utf-8")
        self.assertEqual(html.count('class="original-label">原文'), 1)
        self.assertEqual(html.count("Original credits."), 1)
        self.assertEqual(html.count('src="images/a.png"'), 1)

    def test_footnote_definition_between_shared_rows_does_not_repeat_the_label(self):
        preserve_first(self.temp, "# Credits\n\n[^1]: A note.\n\nOriginal credits.\n\n"
                                  "# Chapter\n\nBody.[^1]\n")
        ok, out = merge(self.temp)
        self.assertTrue(ok, out)
        status, _, out, page = self.build()
        self.assertEqual(status, merge_and_build.FORMAT_OK, out)
        self.assertWholeBook(page)
        self.assertEqual([r["id"] for r in page.rows if "preserved" in r["classes"]], ["p1", "p2"])
        self.assertEqual(page.toc, ["#p1", "#p3"])
        self.assertTrue({"src-fn1", "tgt-fn1"} <= page.ids)
        html = (self.temp / "book_bilingual.html").read_text(encoding="utf-8")
        self.assertEqual(html.count('class="original-label">原文'), 1)

    def test_links_and_footnotes_still_have_both_targets_in_preserved_rows(self):
        preserve_first(self.temp, "# License\n\nRead this.[^1]\n\n[^1]: Original note.\n\n"
                                  "# Chapter\n\n[See license](#license)\n")
        ok, out = merge(self.temp)
        self.assertTrue(ok, out)
        status, _, out, page = self.build()
        self.assertEqual(status, merge_and_build.FORMAT_OK, out)
        self.assertWholeBook(page)
        self.assertTrue({"src-license", "tgt-license", "src-fn1", "tgt-fn1"} <= page.ids)
        self.assertEqual(page.rows[0]["lang"], {"src": "en-GB", "tgt": "en-GB"})
        self.assertEqual(page.rows[1]["children"], ["src", "tgt"])

    def test_a_row_spanning_preserved_and_translated_chunks_stays_in_two_columns(self):
        preserve_first(self.temp, "# Title\n\n<section>\n\nOriginal.\n\n# Body\n\nEnd.\n\n</section>\n")
        # A translation identical to the source must not make the whole section preserved.
        (self.temp / "output_chunk0002.md").write_bytes((self.temp / "chunk0002.md").read_bytes())
        ok, out = merge(self.temp)
        self.assertTrue(ok, out)
        status, _, out, page = self.build()
        self.assertEqual(status, merge_and_build.FORMAT_OK, out)
        self.assertWholeBook(page)
        self.assertEqual([r["children"] for r in page.rows], [["src", "tgt"]])

    def test_the_page_holds_the_whole_book_in_pairs(self):
        """Invariants 3 and 4, at sizes that split inside code blocks, lists and divs."""
        for size in SIZES:
            with self.subTest(size=size):
                if self.temp.exists():
                    for path in self.temp.iterdir():
                        path.unlink()
                self.ready(TRICKY, size)
                status, why, out, page = self.build()
                self.assertEqual((status, why), (merge_and_build.FORMAT_OK, None), out)
                self.assertWholeBook(page)
                html = (self.temp / "book_bilingual.html").read_text(encoding="utf-8")
                # The book's own marker-like text stays: as code, or as the comments it is.
                self.assertLessEqual(set(re.findall(r"tb:(\d{4}\.\d{3})", html)), set(LITERAL_IDS))
                text = words("".join(r["src"] for r in page.rows))
                for literal in ("0001.001", "0009.009", "0003.003"):
                    self.assertIn(f"tb:{literal}", text)
                for literal in ("0007.007", "0002.002", "0004.004", "0005.005"):
                    self.assertIn(f"<!-- tb:{literal} -->", html)
                self.assertNotIn("tb-pair", html)
                self.assertGreater(len(page.rows), 10 if size == 100000 else 3)
                self.assertFalse(list(self.temp.glob("*.partial")))

    def test_layout_adds_no_text_but_the_title(self):
        """Layout invariant 1: the page reads as one built on template.html with only the TOC in place."""
        self.ready(TRICKY)
        status, _, out, page = self.build()
        self.assertEqual(status, merge_and_build.FORMAT_OK, out)
        built = (self.temp / "book_bilingual.html").read_text(encoding="utf-8")
        plain = TEMPLATE_HTML.replace("<!-- 目录内容将插入到这里 -->", "$toc$")
        with mock.patch.object(merge_and_build, "bilingual_template", return_value=plain):
            status, _, out, bare = self.build()
        self.assertEqual(status, merge_and_build.FORMAT_OK, out)
        self.assertEqual(page.rows, bare.rows)
        before = visible_words((self.temp / "book_bilingual.html").read_text(encoding="utf-8"))
        after = visible_words(built)
        changes = [(op, after[j1:j2]) for op, i1, i2, j1, j2 in
                   difflib.SequenceMatcher(None, before, after, autojunk=False).get_opcodes() if op != "equal"]
        self.assertEqual(changes, [("insert", ["书"])])

    def test_layout_language_scope_on_the_built_page(self):
        """Layout invariant 2: CJK rules follow each column's lang, also without a source language."""
        self.ready(TRICKY)
        for source_lang, src in (("en_GB", "en-GB"), (None, ""), ("not a tag", "")):
            with self.subTest(source_lang=source_lang):
                status, _, out, page = self.build(source_lang)
                self.assertEqual(status, merge_and_build.FORMAT_OK, out)
                langs = {(side, lang) for row in page.rows for side, lang in row["lang"].items()}
                self.assertEqual(langs, {("src", src), ("tgt", "zh-CN")})
                html = (self.temp / "book_bilingual.html").read_text(encoding="utf-8")
                rules = css_rules(html[html.index("<style>") + 7:html.index("</style>")])
                fonts = [s for m, s, d in rules if "Songti SC" in d.get("font-family", "")]
                self.assertEqual(fonts, [[".pair > .tgt" + ("" if e == "body" else f" {e}")
                                          for e in ("body", "h1", "h2", "h3", "h4", "h5", "h6", "p", "blockquote")]])
                # The source column, English or unknown, has Western letters before the page's font.
                western = [s[0] for m, s, d in rules if d.get("font-family", "").startswith("Georgia")]
                self.assertEqual(western, [".pair > .src"])
                # Everything else keeps the page's own font, as in book.html.
                self.assertIn((None, ["body"]), [(m, s) for m, s, d in rules
                                                 if d.get("font-family") == "'FangSong', '仿宋', 'STFangSong', '华文仿宋', serif"])

    def test_rows_footnotes_languages_and_contents(self):
        self.ready(TRICKY)
        status, _, out, page = self.build()
        self.assertEqual(status, merge_and_build.FORMAT_OK, out)
        self.assertEqual(words(page.rows[0]["src"]), "Lead paragraph before any heading.")
        self.assertEqual(words(page.rows[0]["tgt"]), "LEAD PARAGRAPH BEFORE ANY HEADING.")
        self.assertEqual(page.rows[0]["lang"], {"src": "en-GB", "tgt": "zh-CN"})
        notes = [r for r in page.rows if "notes" in r["classes"]]
        self.assertEqual(len(notes), 1)
        self.assertIn("The note.", notes[0]["src"])
        self.assertIn("THE NOTE.", notes[0]["tgt"])
        html = (self.temp / "book_bilingual.html").read_text(encoding="utf-8")
        notes_html = html[html.index('class="pair notes"'):]
        self.assertIn("<hr />", notes_html)
        self.assertNotIn("page-separator", notes_html)
        self.assertTrue({"src-fn1", "tgt-fn1", "src-footnotes", "tgt-footnotes"} <= page.ids)
        headings = [r["id"] for r in page.rows if words(r["tgt"]).startswith(("CHAPTER", "SETEXT HEADING"))]
        self.assertEqual(page.toc, [f"#{row_id}" for row_id in headings])
        self.assertEqual(len(page.toc), 3)
        self.assertIn("book_bilingual.html", merge_and_build._read_outputs_record(str(self.temp)))

    def test_an_image_the_same_on_both_sides_is_shown_once(self):
        book = "Text.\n\n![a figure](images/fig.png)\n\n<p><img src='images/b.png'></p>\n\nMore.\n"
        self.ready(book)
        status, _, out, page = self.build()
        self.assertEqual(status, merge_and_build.FORMAT_OK, out)
        figures = [r for r in page.rows if "figure" in r["classes"]]
        self.assertEqual(len(figures), 2)
        self.assertEqual(words(figures[0]["tgt"]), "A FIGURE")

    def test_a_chunk_whose_markers_do_not_match_is_one_row(self):
        names = self.ready(TRICKY)
        broken = self.temp / f"output_{names[1]}"
        text = broken.read_text(encoding="utf-8")
        broken.write_text(re.sub(r"<!-- tb:0002\.002 -->\n", "", text, count=1), encoding="utf-8")
        (self.temp / "output.md").unlink()
        self.assertTrue(merge(self.temp)[0])
        status, _, out, page = self.build()
        self.assertEqual(status, merge_and_build.FORMAT_OK, out)
        self.assertIn(f"{names[1]}: 1 marker(s) missing (0002.002)", out)
        self.assertEqual(len([r for r in page.rows if "whole" in r["classes"]]), 1)
        self.assertWholeBook(page)

    def test_a_marker_behind_a_line_number_pairs_and_is_listed(self):
        names = self.ready(TRICKY, translation=lambda t: translate(t).replace(
            "<!-- tb:0002.003 -->", "12|<!-- tb:0002.003 -->"))
        status, _, out, page = self.build()
        self.assertEqual(status, merge_and_build.FORMAT_OK, out)
        self.assertEqual([r for r in page.rows if "whole" in r["classes"]], [])
        self.assertIn(f"    {names[1]}: 1 marker line(s)", out)
        self.assertNotIn("12|", (self.temp / "book_bilingual.html").read_text(encoding="utf-8"))

    def test_a_chunk_left_unmarked_is_paired_whole_and_listed(self):
        names = self.ready(TRICKY + "\n" + STANDALONE, 120)
        unmarked = [n for n in names if n not in bilingual.load_record(str(self.temp))]
        literal = [n for n in unmarked if STANDALONE.split("\n")[2] in (self.temp / n).read_text(encoding="utf-8")]
        self.assertEqual(len(literal), 1)
        status, _, out, page = self.build()
        self.assertEqual(status, merge_and_build.FORMAT_OK, out)
        self.assertIn(f"{literal[0]}: split without markers (no block in it takes a marker, or a line of its own "
                      f"that reads as a marker)", out)
        for name in unmarked:
            self.assertIn(f"    {name}: ", out)
        self.assertWholeBook(page)

    def test_chunks_without_markers_are_paired_whole(self):
        self.ready(TRICKY + "\n" + STANDALONE, 120, numbered=False)
        bilingual.save_record(str(self.temp), [])
        status, _, out, page = self.build()
        self.assertEqual(status, merge_and_build.FORMAT_OK, out)
        self.assertIn("The chunks have no paragraph markers", out)
        self.assertTrue(all("whole" in r["classes"] for r in page.rows if "notes" not in r["classes"]))
        self.assertWholeBook(page)
        self.assertIn("tb:0001.002", (self.temp / "book_bilingual.html").read_text(encoding="utf-8"))

    def test_html_a_pair_leaves_open_pairs_its_chunk_whole(self):
        def unclosed(text):
            return translate(text).replace("STILL THE DIV.", "<section>\n\nSTILL THE DIV.").replace(
                "LAST PARAGRAPH.", "</section>\n\nLAST PARAGRAPH.")
        self.ready(TRICKY, translation=unclosed)
        status, _, out, page = self.build()
        self.assertEqual(status, merge_and_build.FORMAT_OK, out)
        self.assertRegex(out, r"chunk0002\.md: paired with chunk0003\.md as a whole")
        self.assertWholeBook(page)

        for path in self.temp.iterdir():
            path.unlink()
        self.ready(TRICKY, translation=lambda t: translate(t).replace(
            "INLINE `", "<h4>\n\nINLINE `").replace("A NOTE.[^1]", "A NOTE.[^1]\n\n</h4>"))
        status, _, out, page = self.build()
        self.assertEqual(status, merge_and_build.FORMAT_OK, out)
        self.assertIn("chunk0002.md: a pair does not render on its own (HTML left open)", out)
        self.assertWholeBook(page)


@process_guard.needs("pandoc")
class PageStatusTests(PageCase):
    """Invariant 4: OK only for a whole page with a pair; else FAILED or SKIPPED, and the earlier page stays."""

    def earlier_page(self):
        (self.temp / "book_bilingual.html").write_text("earlier", encoding="utf-8")

    def assertFailed(self, why_pattern):
        status, why, out, _ = self.build()
        self.assertEqual(status, merge_and_build.FORMAT_FAILED, out)
        self.assertRegex(why, why_pattern)
        self.assertIn("Cannot make book_bilingual.html", out)
        self.assertEqual((self.temp / "book_bilingual.html").read_text(encoding="utf-8"), "earlier")
        self.assertFalse(list(self.temp.glob("*.partial")))

    def test_html_left_open_gives_a_whole_page_or_fails(self):
        """Pandoc 3.1 leaves an unclosed <div> open; Pandoc 3.9 closes it, at the
        end of its quotation or of the document, around later pairs. Either way
        an OK page holds the whole book in well-nested pairs, and otherwise the
        page fails and the earlier one stays."""
        for where, opened in (("in a quotation", "> <div>QUOTE ONE"), ("at the top level", "<div>\nA NOTE.")):
            with self.subTest(where=where):
                if self.temp.exists():
                    for path in self.temp.iterdir():
                        path.unlink()
                plain = opened.replace("<div>", "").replace("\n", "")
                self.ready(TRICKY, translation=lambda t: translate(t).replace(plain, opened, 1))
                self.assertIn(opened, (self.temp / "output.md").read_text(encoding="utf-8"))
                self.earlier_page()
                status, why, out, page = self.build()
                if status == merge_and_build.FORMAT_OK:
                    self.assertWholeBook(page)
                else:
                    self.assertFailed("does not close its tags")

    def test_pairs_that_never_close_their_tags_fail(self):
        def unclosed(markdowns, prefix):
            return [""] * len(markdowns), "", set(range(len(markdowns)))
        self.ready(TRICKY)
        self.earlier_page()
        with mock.patch.object(merge_and_build, "_render_side", side_effect=unclosed):
            self.assertFailed("does not close its tags")

    def test_an_output_md_that_is_not_the_translations_fails(self):
        self.ready(TRICKY)
        with open(self.temp / "output.md", "a", encoding="utf-8") as f:
            f.write("Edited by hand.\n")
        self.earlier_page()
        self.assertFailed("not the whole of output.md")

    def test_a_missing_translation_fails(self):
        names = self.ready(TRICKY, 120)
        (self.temp / f"output_{names[-1]}").unlink()
        self.earlier_page()
        self.assertFailed(f"cannot read {names[-1]}")

    def test_a_page_with_no_pair_to_show_fails(self):
        self.ready("[^1]: Only a note.\n")
        self.earlier_page()
        self.assertFailed("no pair shows anything")

    def test_a_page_that_fails_the_image_check_is_not_kept(self):
        self.ready(TRICKY)
        self.earlier_page()
        with mock.patch.object(merge_and_build, "_check_generated_html_sanity", return_value=False):
            self.assertFailed("image check")

    def test_without_chunks_the_page_is_skipped(self):
        self.ready(TRICKY)
        for path in self.temp.glob("*chunk*.md"):
            path.unlink()
        with mock.patch.object(merge_and_build, "run_pandoc", side_effect=OSError("broken install")) as probe:
            status, why, out, _ = self.build()
        probe.assert_not_called()
        self.assertEqual((status, why), (merge_and_build.FORMAT_SKIPPED, "no chunk files"), out)
        self.assertFalse((self.temp / "book_bilingual.html").exists())


class BuildTests(unittest.TestCase):
    """Invariant 5, and the page decided by bilingual.json."""

    def setUp(self):
        enter_context(self, mock.patch.object(merge_and_build, "find_calibre_convert",
                                              return_value="/x/ebook-convert"))
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.temp = Path(tmp.name) / "book_temp"

    def main(self, *args, pandoc_env=None, cwd=None):
        def calibre(cmd, timeout, **kwargs):
            Path(cmd[4]).write_bytes(b"made from " + cmd[2].encode())
            return SimpleNamespace(returncode=0, stdout="", stderr="")

        out = io.StringIO()
        argv = ["merge_and_build.py", "--temp-dir", str(self.temp), *args]
        patches = [mock.patch.object(merge_and_build, "run_tree", side_effect=calibre),
                   mock.patch.object(sys, "argv", argv)]
        if pandoc_env:
            patches.append(mock.patch.dict(os.environ, pandoc_env))
        with process_guard.library_processes("pandoc"), contextlib.ExitStack() as stack, \
                contextlib.redirect_stdout(out):
            if cwd is not None:
                stack.enter_context(chdir(cwd))
            for patch in patches:
                stack.enter_context(patch)
            try:
                merge_and_build.main()
                code = 0
            except SystemExit as e:
                code = e.code or 0
        return code, out.getvalue()

    @process_guard.needs("pandoc")
    def test_a_record_makes_the_page_and_its_copy(self):
        write_temp(self.temp, TRICKY)
        (self.temp / "export_name.txt").write_text("My Book\n", encoding="utf-8")
        code, out = self.main()
        self.assertEqual(code, 0, out)
        self.assertIn("book_bilingual.html: OK", out)
        page = (self.temp / "book_bilingual.html").read_bytes()
        self.assertEqual((self.temp / "My Book_bilingual.html").read_bytes(), page)
        record = merge_and_build._read_outputs_record(str(self.temp))
        self.assertTrue({"book_bilingual.html", "My Book_bilingual.html"} <= set(record))

        code, out = self.main("--delete-outputs")
        self.assertEqual(code, 0, out)
        self.assertFalse((self.temp / "book_bilingual.html").exists())
        self.assertFalse((self.temp / "My Book_bilingual.html").exists())

    @process_guard.needs("pandoc")
    def test_without_a_record_no_page_and_the_request_is_not_read(self):
        write_temp(self.temp, TRICKY + "\n" + STANDALONE, numbered=False)
        (self.temp / "request.json").write_text("not a request", encoding="utf-8")
        cover = self.temp.parent / "cover.png"
        cover.write_bytes(b"\x89PNG\r\n\x1a\n")
        code, out = self.main("--cover", str(cover))
        self.assertEqual(code, 0, out)
        self.assertNotIn("Bilingual page", out)
        self.assertFalse((self.temp / "book_bilingual.html").exists())
        self.assertIn(b"<!-- tb:0001.002 -->", (self.temp / "output.md").read_bytes())

    def test_the_build_has_no_bilingual_option(self):
        write_temp(self.temp, TRICKY)
        with self.assertRaises(SystemExit), contextlib.redirect_stderr(io.StringIO()):
            with mock.patch.object(sys, "argv", ["merge_and_build.py", "--temp-dir", str(self.temp),
                                                 "--bilingual"]):
                merge_and_build.main()

    def test_a_malformed_record_stops_the_build(self):
        write_temp(self.temp, TRICKY)
        (self.temp / "bilingual.json").write_text("[]", encoding="utf-8")
        code, out = self.main()
        self.assertEqual(code, 1)
        self.assertIn("is not a record convert.py writes", out)

    def test_without_pandoc_the_page_is_skipped(self):
        write_temp(self.temp, TRICKY)
        with mock.patch.dict(sys.modules, {"pypandoc": None}):
            code, out = self.main(pandoc_env={"PATH": str(self.temp.parent)})
        self.assertEqual(code, 0, out)
        self.assertIn("book_bilingual.html: SKIPPED (pandoc is not installed)", out)
        self.assertTrue((self.temp / "book.html").is_file())

    def assertProbeFailed(self, env, *messages):
        earlier = self.temp / "book_bilingual.html"
        earlier.write_bytes(b"earlier")
        code, out = self.main(pandoc_env=env)
        self.assertEqual(code, merge_and_build.EXIT_FORMATS_FAILED, out)
        self.assertIn("book_bilingual.html: FAILED (pandoc version check failed:", out)
        self.assertNotIn("pandoc is not installed", out)
        for message in messages:
            self.assertIn(message, out)
        if env and env.get("PYPANDOC_PANDOC"):
            for name in ("output.html", "book.html", "book_doc.html"):
                self.assertFalse((self.temp / name).exists(), out)
        else:
            self.assertTrue((self.temp / "book.html").is_file())
        self.assertEqual(earlier.read_bytes(), b"earlier")

    def test_bad_explicit_pandoc_fails_even_with_a_working_program_on_path(self):
        write_temp(self.temp, TRICKY)
        other = self.temp.parent / "pandoc"
        other.write_text(f"#!{sys.executable}\nfrom pathlib import Path\nPath(__file__).with_suffix('.ran').touch()\n",
                         encoding="utf-8")
        other.chmod(0o755)
        configured = self.temp / "pandoc"
        env = {"PATH": str(other.parent), "PYPANDOC_PANDOC": str(configured)}
        self.assertProbeFailed(env, "PYPANDOC_PANDOC", str(configured), os.strerror(errno.ENOENT))
        configured.write_bytes(b"not executable")
        configured.chmod(0o644)
        self.assertProbeFailed(env, "PYPANDOC_PANDOC", str(configured), os.strerror(errno.EACCES))
        self.assertFalse(other.with_suffix(".ran").exists())

    def assertPandocRetry(self, env, *, bilingual_page=False, skipped=None):
        write_temp(self.temp, "Math: $x^2$\n\n| a | b |\n|---|---|\n| 1 | 2 |\n",
                   numbered=bilingual_page, translation=lambda text: text)
        cwd = self.temp.parent if skipped else None
        code, out = self.main("--export-folder", cwd=cwd, pandoc_env=env)
        self.assertEqual(code, merge_and_build.EXIT_FORMATS_FAILED if bilingual_page else 1, out)
        self.assertIn("PYPANDOC_PANDOC", out)
        self.assertFalse(list(self.temp.glob("*.html")), out)
        self.assertFalse(merge_and_build._read_outputs_record(self.temp), out)
        folder = self.temp.with_name(self.temp.name.removesuffix("_temp") + "_translated")
        self.assertFalse(folder.exists(), out)

        # Retry in place with a corrected override or normal discovery, without deleting outputs.
        retry_env = None
        if skipped:
            self.assertIn(f"{skipped} was skipped", out)
            retry_env = dict(env, PYPANDOC_PANDOC=str(skipped))
        code, out = self.main("--export-folder", cwd=cwd, pandoc_env=retry_env)
        self.assertEqual(code, 0, out)
        self.assertTrue((folder / "book.html").is_file(), out)
        pages = ["book.html", "book_doc.html"]
        if bilingual_page:
            pages.append("book_bilingual.html")
        for name in pages:
            page = (self.temp / name).read_text(encoding="utf-8")
            self.assertIn("<math", page)
            self.assertIn("<table", page)

    @process_guard.needs("pandoc")
    @mock.patch.dict(sys.modules, {"pypandoc": None})
    def test_skipped_pandoc_with_a_broken_install_does_not_cache_fallback_html(self):
        root = self.temp.parent.resolve()
        program = root / "tools" / "pandoc"
        program.parent.mkdir()
        program.symlink_to(shutil.which("pandoc"))
        scripts = {
            "missing_interpreter": "#!/no/such/interpreter\n",
            "failed_probe": "#!/bin/sh\nexit 17\n",
            "failed_conversion": '#!/bin/sh\n[ "$1" = "--version" ] || exit 17\n',
        }
        for kind in ("link", "directory", "file", *scripts):
            broken = root / kind / "pandoc"
            broken.parent.mkdir()
            if kind == "link":
                broken.symlink_to("missing")
            elif kind == "directory":
                broken.mkdir()
            elif kind == "file":
                broken.write_bytes(b"not executable")
            else:
                broken.write_text(scripts[kind], encoding="utf-8")
                broken.chmod(0o755)
            path = os.pathsep.join(("tools", str(broken.parent)))
            for bilingual_page in (False, True):
                with self.subTest(kind=kind, bilingual=bilingual_page):
                    self.temp = root / f"{kind}_{bilingual_page}_temp"
                    self.assertPandocRetry({"PATH": path}, bilingual_page=bilingual_page, skipped=program)

    @process_guard.needs("pandoc")
    def test_single_language_retry_after_a_bad_absolute_pandoc_path(self):
        program = self.temp.parent / "pandoc"
        for case in ("missing", "not_executable"):
            with self.subTest(case=case):
                if case == "not_executable":
                    program.write_bytes(b"not executable")
                    program.chmod(0o644)
                self.temp = program.parent / f"{case}_temp"
                self.assertPandocRetry({"PYPANDOC_PANDOC": str(program)})

    @process_guard.needs("pandoc")
    def test_single_language_retry_when_pandoc_disappears_after_the_probe(self):
        program = self.temp.parent / "pandoc"
        program.write_text(f"#!{sys.executable}\nimport sys\nfrom pathlib import Path\n"
                           "if sys.argv[1:] == ['--version']:\n    Path(__file__).unlink()\n", encoding="utf-8")
        program.chmod(0o755)
        self.assertPandocRetry({"PATH": str(program.parent), "PYPANDOC_PANDOC": "pandoc"})
        self.assertFalse(program.exists())

    def failing_pandoc(self):
        program = self.temp.parent.resolve() / "bin" / "pandoc"
        program.parent.mkdir()
        program.write_bytes(b"#!/bin/sh\nexit 17\n")
        program.chmod(0o755)
        return program

    def test_duplicate_path_to_failed_pandoc_preserves_the_normal_fallback(self):
        program = self.failing_pandoc()
        root = program.parent.parent
        (root / "symlink").mkdir()
        (root / "symlink" / "pandoc").symlink_to(program)
        (root / "hardlink").mkdir()
        os.link(program, root / "hardlink" / "pandoc")
        absolute = str(program.parent)
        paths = (("./bin", absolute), (absolute, "./bin"), ("symlink", absolute), ("hardlink", absolute))
        for i, entries in enumerate(paths):
            for bilingual_page in (False, True):
                with self.subTest(entries=entries, bilingual=bilingual_page):
                    stem = f"duplicate_{i}_{bilingual_page}"
                    self.temp = root / f"{stem}_temp"
                    write_temp(self.temp, "A short paragraph.\n", numbered=bilingual_page,
                               translation=lambda text: text)
                    env = {"PATH": os.pathsep.join(entries)}
                    code, out = self.main("--export-folder", cwd=root, pandoc_env=env)
                    self.assertEqual(code, merge_and_build.EXIT_FORMATS_FAILED if bilingual_page else 0, out)
                    self.assertIn(str(program), out)
                    self.assertIn("status 17", out)
                    self.assertNotIn("was skipped", out)
                    self.assertNotIn("PYPANDOC_PANDOC", out)
                    page = root / f"{stem}_translated" / "book.html"
                    self.assertIn("A short paragraph.", page.read_text(encoding="utf-8"))
                    if bilingual_page:
                        self.assertIn("book_bilingual.html: FAILED", out)

    def test_relative_alias_of_failed_bundled_pandoc_is_not_a_retry_option(self):
        root = self.temp.parent.resolve()
        package = root / "site-packages" / "pypandoc"
        bundled = package / "files" / "pandoc"
        bundled.parent.mkdir(parents=True)
        bundled.symlink_to(self.failing_pandoc())
        spec = SimpleNamespace(origin=str(package / "__init__.py"))
        with mock.patch("importlib.util.find_spec", return_value=spec):
            for bilingual_page in (False, True):
                with self.subTest(bilingual=bilingual_page):
                    self.temp = root / f"bundled_{bilingual_page}_temp"
                    write_temp(self.temp, "A short paragraph.\n", numbered=bilingual_page)
                    code, out = self.main(cwd=root, pandoc_env={"PATH": "./bin"})
                    self.assertEqual(code, merge_and_build.EXIT_FORMATS_FAILED if bilingual_page else 0, out)
                    self.assertIn(str(bundled), out)
                    self.assertIn("status 17", out)
                    self.assertNotIn("was skipped", out)
                    self.assertTrue((self.temp / "book.html").is_file(), out)

    @process_guard.needs("pandoc")
    def test_duplicate_failed_pandoc_does_not_hide_a_different_skipped_copy(self):
        failed = self.failing_pandoc()
        root = failed.parent.parent
        other = root / "tools" / "pandoc"
        other.parent.mkdir()
        other.symlink_to(shutil.which("pandoc"))
        for repeat_tools in (False, True):
            entries = ["./bin", str(failed.parent), "tools"]
            if repeat_tools:
                entries.append(str(other.parent))
            for bilingual_page in (False, True):
                with self.subTest(entries=entries, bilingual=bilingual_page):
                    self.temp = root / f"other_{repeat_tools}_{bilingual_page}_temp"
                    env = {"PATH": os.pathsep.join(entries)}
                    self.assertPandocRetry(env, bilingual_page=bilingual_page, skipped=other)

    @process_guard.needs("pandoc")
    def test_disappearing_pandoc_does_not_hide_the_next_copy_or_cache_fallback_html(self):
        root = self.temp.parent.resolve()
        program = root / "bin" / "pandoc"
        program.parent.mkdir()
        other = root / "tools" / "pandoc"
        other.parent.mkdir()
        other.symlink_to(Path(shutil.which("pandoc")).resolve())
        # The next executable on PATH is also reachable through a skipped entry.
        path = os.pathsep.join((str(program.parent), "tools", str(other.parent)))
        for stage in ("probe", "conversion"):
            for bilingual_page in (False, True):
                with self.subTest(stage=stage, bilingual=bilingual_page):
                    self.temp = root / f"{stage}_{bilingual_page}_temp"
                    program.write_text(
                        f"#!{sys.executable}\nimport sys\nfrom pathlib import Path\n"
                        f"if {stage!r} == 'conversion' and sys.argv[1:] == ['--version']:\n"
                        "    sys.exit(0)\n"
                        "Path(__file__).unlink()\nsys.exit(17)\n", encoding="utf-8")
                    program.chmod(0o755)
                    self.assertPandocRetry({"PATH": path}, bilingual_page=bilingual_page, skipped=other)
                    self.assertFalse(program.exists())

    def test_pandoc_on_path_with_missing_interpreter_is_not_absent(self):
        write_temp(self.temp, TRICKY)
        program = self.temp.parent / "pandoc"
        program.write_text("#!/no/such/interpreter\n", encoding="utf-8")
        program.chmod(0o755)
        self.assertProbeFailed({"PATH": str(program.parent)}, str(program), os.strerror(errno.ENOENT))

    def test_broken_pandoc_link_on_path_is_not_a_missing_installation(self):
        write_temp(self.temp, TRICKY)
        program = self.temp.parent / "pandoc"
        program.symlink_to("removed-pandoc")
        with mock.patch.dict(sys.modules, {"pypandoc": None}):
            self.assertProbeFailed({"PATH": str(program.parent)}, str(program), os.strerror(errno.ENOENT))

    def test_nonzero_probe_reports_status_and_tool_diagnostic(self):
        write_temp(self.temp, TRICKY)
        program = self.temp.parent / "pandoc"
        program.write_text(f"#!{sys.executable}\nimport sys\nprint('broken install', file=sys.stderr)\nsys.exit(17)\n",
                           encoding="utf-8")
        program.chmod(0o755)
        self.assertProbeFailed({"PATH": str(program.parent)}, "status 17", "broken install")

    def test_empty_output_from_explicit_pandoc_leaves_previous_html_intact(self):
        write_temp(self.temp, "Fresh body text.\n")
        tool = self.temp.parent / "pandoc"
        tool.write_bytes(b"#!/bin/sh\nexit 0\n")
        tool.chmod(0o755)
        for name in ("output.html", "book.html", "book_bilingual.html"):
            (self.temp / name).write_bytes(b"previous")
        code, out = self.main("--export-folder", pandoc_env={"PYPANDOC_PANDOC": str(tool)})
        self.assertEqual(code, merge_and_build.EXIT_FORMATS_FAILED, out)
        self.assertIn("book_bilingual.html: FAILED", out)
        self.assertFalse((self.temp / "book_doc.html").exists())
        self.assertFalse((self.temp.parent / "book_translated").exists())
        for name in ("output.html", "book.html", "book_bilingual.html"):
            self.assertEqual((self.temp / name).read_bytes(), b"previous")
        self.assertFalse(list(self.temp.glob(".pandoc-*")))

    def test_zero_exit_without_html_from_auto_discovery_uses_the_fallback_and_fails_the_bilingual_page(self):
        tool = self.temp.parent / "pandoc"
        tool.write_text(f"""#!{sys.executable}
import sys
from pathlib import Path
if '--version' in sys.argv:
    print('pandoc 3')
elif '-o' in sys.argv and 'blank_temp' in sys.argv[1]:
    Path(sys.argv[sys.argv.index('-o') + 1]).write_text(' \\n')
""")
        tool.chmod(0o755)
        for case in ("new", "old", "blank"):
            with self.subTest(case=case):
                self.temp = tool.parent / f"{case}_temp"
                write_temp(self.temp, "Fresh body text.\n", translation=lambda text: text)
                if case != "new":
                    (self.temp / "output.html").write_text("<p>Stale body text.</p>")
                code, out = self.main(pandoc_env={"PATH": str(tool.parent)})
                self.assertEqual(code, merge_and_build.EXIT_FORMATS_FAILED, out)
                self.assertIn("book_bilingual.html: FAILED", out)
                for name in ("output.html", "book.html", "book_doc.html"):
                    body = (self.temp / name).read_text(encoding="utf-8")
                    self.assertIn("Fresh body text.", body)
                    self.assertNotIn("Stale body text.", body)
                self.assertFalse(list(self.temp.glob(".pandoc-*")))

    def test_probe_io_error_is_not_a_missing_pandoc(self):
        write_temp(self.temp, TRICKY)
        with mock.patch.object(merge_and_build, "run_pandoc", side_effect=OSError("probe I/O failed")):
            self.assertProbeFailed(None, "probe I/O failed")

    def test_a_timed_out_probe_is_not_a_missing_pandoc(self):
        write_temp(self.temp, TRICKY)
        earlier = self.temp / "book_bilingual.html"
        earlier.write_bytes(b"earlier")
        with mock.patch.object(merge_and_build, "run_pandoc",
                               side_effect=merge_and_build.TimedOut(10, "", "")):
            code, out = self.main()
        self.assertEqual(code, merge_and_build.EXIT_FORMATS_FAILED, out)
        self.assertIn("book_bilingual.html: FAILED (timed out)", out)
        self.assertIn("pandoc version check timed out after 10 seconds", out)
        self.assertNotIn("SKIPPED (pandoc is not installed)", out)
        self.assertEqual(earlier.read_bytes(), b"earlier")

    @process_guard.needs("pandoc")
    def test_cleanup_keeps_the_page_and_a_later_build_stops_at_the_merge(self):
        write_temp(self.temp, TRICKY)
        code, out = self.main("--cleanup")
        self.assertEqual(code, 0, out)
        self.assertFalse(list(self.temp.glob("chunk*.md")))
        self.assertTrue((self.temp / "bilingual.json").exists())
        page = (self.temp / "book_bilingual.html").read_bytes()
        code, out = self.main()
        self.assertEqual(code, 1, out)
        self.assertIn("Merge validation failed", out)
        self.assertEqual((self.temp / "book_bilingual.html").read_bytes(), page)

    def test_the_bilingual_copy_needs_room_only_with_bilingual(self):
        self.temp.mkdir()
        name = "a" * 246
        self.assertEqual(merge_and_build._validate_export_name(name), name)
        with self.assertRaisesRegex(ValueError, "_bilingual.html copy .* shorten it to 240 bytes"):
            merge_and_build._validate_export_name(name, bilingual=True)
        self.assertIsNone(merge_and_build._export_copy_path(str(self.temp), name + "_bilingual.html"))
        short = "a" * 240
        self.assertIsNotNone(merge_and_build._export_copy_path(str(self.temp), short + "_bilingual.html"))

    def test_book_bilingual_is_a_reserved_export_name(self):
        with self.assertRaisesRegex(ValueError, "would overwrite"):
            merge_and_build._validate_export_name("Book_Bilingual")


class RequestTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.book = Path(tmp.name) / "book.epub"
        self.book.write_bytes(b"epub")
        self.path = Path(tmp.name) / "translate-book-request.json"

    def read(self, data):
        self.path.write_text(json.dumps(data), encoding="utf-8")
        return convert.read_request(str(self.path))[1]

    def test_bilingual_defaults_to_false_and_takes_a_bool(self):
        self.assertIs(self.read({"input": str(self.book)})["bilingual"], False)
        self.assertIs(self.read({"input": str(self.book), "bilingual": None})["bilingual"], False)
        self.assertIs(self.read({"input": str(self.book), "bilingual": True})["bilingual"], True)
        with self.assertRaisesRegex(ValueError, "bilingual 'yes' is not true, false or null"):
            self.read({"input": str(self.book), "bilingual": "yes"})

    def test_the_stored_request_has_bilingual_only_when_it_is_true(self):
        for value, stored in ((None, None), (False, None), (True, True)):
            with self.subTest(bilingual=value):
                self.path.write_text(json.dumps({"input": str(self.book), "bilingual": value}), encoding="utf-8")
                _, request, read_from = convert.read_request(str(self.path))
                temp = self.path.parent / f"temp_{value}"
                temp.mkdir()
                convert.store_request(str(temp), str(self.path), request, read_from)
                data = json.loads((temp / "request.json").read_text(encoding="utf-8"))
                self.assertEqual(data.get("bilingual"), stored)
                self.assertEqual(list(data)[:5], ["input", "target_lang", "temp_root", "cover", "parser"])
                self.assertEqual(convert.load_stored_request(str(temp))["input"], str(self.book))

    def test_a_request_stored_before_bilingual_is_accepted(self):
        older = {"input": "/books/a.epub", "target_lang": "zh", "temp_root": None, "cover": None, "parser": None}
        self.assertEqual(convert.check_stored_request(dict(older)), older)
        self.assertEqual(convert.check_stored_request(dict(older, bilingual=True))["bilingual"], True)
        with self.assertRaises(ValueError):
            convert.check_stored_request(dict(older, bilingual="yes"))


if __name__ == "__main__":
    unittest.main()
