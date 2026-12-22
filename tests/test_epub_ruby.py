import process_guard  # noqa: F401  first, so it guards every process the tests below start
import contextlib
import io
import json
from pathlib import Path
import sys
import tempfile
import unittest

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))

import convert


@process_guard.needs("pandoc")
class EpubRubyTests(unittest.TestCase):
    def convert(self, body, selected=()):
        spans = []
        with tempfile.TemporaryDirectory() as tmp, process_guard.library_processes("pandoc"):
            html, md = Path(tmp) / "input.html", Path(tmp) / "input.md"
            html.write_text("<html><body>" + body + "</body></html>", encoding="utf-8")
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertTrue(convert.convert_html_to_markdown(
                    str(html), str(md), detect_page_numbers=False, epub=not selected,
                    selection=(selected, spans) if selected else None))
            text = md.read_text(encoding="utf-8")
        return text.strip(), [(kind, text[a:b]) for a, b, kind, _ in spans]

    def test_separates_kanji_and_readings_without_importing_attributes(self):
        body = ('<p>夏の<ruby class="calibre" onclick="bad()">星<rt class="calibre15">ほし</rt></ruby>、'
                '<ruby>青<rt>あお</rt>空<rt>ぞら</rt></ruby>。</p>')
        self.assertEqual(self.convert(body)[0],
                         "夏の<ruby>星<rt>ほし</rt></ruby>、<ruby>青<rt>あお</rt>空<rt>ぞら</rt></ruby>。")

    def test_selected_and_translated_text_keep_readings_and_fallback_once(self):
        title = "<ruby><rb>雪</rb><rp>（</rp><rt>ゆき</rt><rp>）</rp></ruby>"
        story = "<ruby>山<rt>やま</rt></ruby>。"
        body = ('<nav type="toc">' + title + '</nav>'
                '<section type="titlepage"><p>' + title + '</p></section><p>' + story + '</p>')
        text, kept = self.convert(body, ["titlepage"])
        self.assertEqual(kept, [("titlepage", title)])
        self.assertEqual(text.split(), [title, story])

    def test_live_ruby_and_a_literal_code_example_stay_distinct(self):
        body = ('<p><ruby>H<sub>2</sub><rt>hydrogen</rt></ruby></p>'
                '<p><code>&lt;ruby&gt;example&lt;/ruby&gt;</code></p>')
        text, _ = self.convert(body)
        parsed = process_guard.run_tool("pandoc", "-f", "markdown", "-t", "json", input=text)
        self.assertEqual(parsed.returncode, 0, parsed.stderr)
        nodes = list(convert._walk(json.loads(parsed.stdout)["blocks"]))
        self.assertEqual([n["c"][1] for n in nodes if n["t"] == "RawInline"],
                         ["<ruby>", "<rt>", "</rt>", "</ruby>"])
        self.assertEqual([n["c"][1] for n in nodes if n["t"] == "Code"], ["<ruby>example</ruby>"])
        self.assertTrue(any(n["t"] == "Subscript" for n in nodes))

    def test_rebuilding_a_cleaned_book_respects_the_pre_ruby_manifest(self):
        for selected in ([], ["titlepage"]):
            with self.subTest(selected=selected), tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                source, work = root / "book.epub", root / "book_temp"
                source.write_bytes(b"Book")
                work.mkdir()
                request = root / convert.REQUEST_FILE_NAME
                identity = convert.run_identity(source, "zh", preserve_sections=selected)
                (work / convert.SOURCE_FINGERPRINT_FILE).write_text(json.dumps(identity))

                def run(body):
                    request.write_text(json.dumps({"input": str(source), "preserve_sections": selected}))
                    (work / "input.html").write_text('<section type="titlepage">Book</section>'
                                                     '<p>' + body + '</p>', encoding="utf-8")
                    result = process_guard.run_script("convert.py", "--request", request.name, cwd=root)
                    self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
                    return (work / "input.md").read_bytes()

                old = run("雪ゆき")
                for path in work.glob("*.md"):
                    path.unlink()
                self.assertEqual(run("<ruby>雪<rt>ゆき</rt></ruby>"), old)
