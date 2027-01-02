import process_guard  # noqa: F401  guard processes before importing project modules
import re
import sys
import tempfile
import unittest
from pathlib import Path


SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))

import design_tokens  # noqa: E402
import merge_and_build as build  # noqa: E402


def stylesheets():
    for path in SCRIPTS.rglob("*.css"):
        yield path.name, path.read_text(encoding="utf-8")
    for path in SCRIPTS.rglob("*.html"):
        html = path.read_text(encoding="utf-8")
        for css in re.findall(r"<style\b[^>]*>(.*?)</style>", html, re.I | re.S):
            yield path.name, css
        for _, css in re.findall(r"""\sstyle\s*=\s*(["'])(.*?)\1""", html, re.I | re.S):
            yield path.name, css
    yield "bilingual", build._PAIR_STYLES


class DesignTests(unittest.TestCase):
    def test_chapter_boundaries_follow_the_outline_not_chunks_or_small_headings(self):
        for expected, outline in (
            (None, []),
            (None, [(1, '第一章'), (2, '甲'), (2, '乙')]),
            (None, [(2, 'A single chapter'), (3, 'x')]),
            (1, [(1, 'Overview'), (2, 'Install'), (2, 'Use'), (1, 'Git basics')]),
            (1, [(1, 'Data'), (2, 'XML'), (1, 'Interfaces'), (2, 'CLI')]),
            (2, [(1, 'Book'), (2, 'I'), (2, 'II'), (2, 'III')]),
            (2, [(1, '上卷'), (2, '第1章'), (1, '下卷'), (2, '第二章')]),
            (2, [(1, 'Part A'), (2, 'Chapter I. One'), (1, 'Part B'), (2, 'Chapter 2')]),
            (None, [(4, 'Deep'), (4, 'Deeper')]),
        ):
            with self.subTest(outline=outline):
                data = [{'level': 1, 'text': 'Pandoc title', 'title': True}]
                data.extend({'level': level, 'text': text} for level, text in outline)
                self.assertEqual(build._chapter_level(data), expected)

    def test_only_reader_templates_get_the_inline_chapter_controls(self):
        for name in ('template.html', 'template_ebook.html'):
            template = design_tokens.reader_template((SCRIPTS / name).read_text(encoding='utf-8'))
            self.assertNotRegex(template, r'\$(?:chapter|image|pairs|preferences)_(?:script|styles)\$')
            for marker in ('tbPreferences', 'tb-demand', 'tb-immersed', 'tb-image-viewer'):
                self.assertEqual(marker in template, name == 'template.html', marker)
            self.assertEqual('tb-paged' in template, name == 'template.html')
            self.assertNotIn('<script src=', template)

    def test_chapter_links_keep_existing_heading_ids_in_both_toc_builders(self):
        methods = [build.insert_toc_with_regex]
        if build.BS4_AVAILABLE:
            methods.append(build.insert_toc_with_bs4)
        body = ('<header id="title-block-header"><h1>Title</h1></header>'
                '<h1 id="one">A &amp; B</h1><h2>Section</h2><h1 id="two">End</h1>')
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'book.html'
            for insert in methods:
                with self.subTest(method=insert.__name__):
                    self.assertTrue(build.apply_template_to_html(
                        body, SCRIPTS / 'template.html', path, 'Title', build.get_lang_config('en')))
                    self.assertTrue(insert(path))
                    html = path.read_text(encoding='utf-8')
                    self.assertEqual(re.findall(r'<li data-tb-chapter[^>]*><a href="([^"]+)">', html),
                                     ['#one', '#two'])
                    self.assertIn('href="#one">A &amp; B</a>', html)

    def test_reader_styles_take_fixed_values_from_the_registry(self):
        # Relative geometry (fr, %, viewport height) and zero are intentional.
        literal = re.compile(r"(?:\d*\.)?\d+(?:r?em|px|pt|pc|cm|mm|in|ch|ex)\b"
                             r"|#[0-9a-f]{3,8}\b|\b(?:rgb|hsl)a?\(", re.I)
        for name, css in stylesheets():
            with self.subTest(sheet=name):
                css = re.sub(r"/\*.*?\*/", "", css, flags=re.S)
                self.assertNotRegex(css, literal)
                if name in ("template.html", "reader.css", "chapters.css", "bilingual") or name.startswith("reader_"):
                    self.assertNotRegex(css, r"(?:\d*\.)?\d+(?:ms|s)\b")
                self.assertNotIn("$tb-", design_tokens.expand_tokens(css))
                self.assertNotRegex(css, r"\bline-height:\s*\d")

    def test_unknown_token_is_an_error(self):
        with self.assertRaisesRegex(ValueError, "typo"):
            design_tokens.expand_tokens("padding: $tb-typo$;")

    def test_pages_are_self_contained_and_book_examples_stay_literal(self):
        text = "$tb-space-4$ $tb-typo$ $reader_styles$"
        with tempfile.TemporaryDirectory() as folder:
            output = Path(folder, "preview.html")
            for name in ("template.html", "template_ebook.html", "bilingual"):
                with self.subTest(template=name):
                    template = build.bilingual_template() if name == "bilingual" else None
                    self.assertTrue(build.apply_template_to_html(
                        f"<p>{text}</p>", SCRIPTS / name, output, text, build.get_lang_config("en"),
                        template_text=template))
                    html = output.read_text(encoding="utf-8")
                    self.assertIn(f"<p>{text}</p>", html)
                    self.assertIn(f"<title>{text}</title>", html)
                    self.assertNotRegex(html.replace(text, ""), r"\$tb-|\$reader_styles\$|@import|<link\b")
                    self.assertIn("overflow-wrap: anywhere", html)
                    self.assertIn("@media print", html)
                    if name == "template_ebook.html":
                        self.assertNotRegex(html, r"var\(|<script|toc-toggle|@keyframes|transition:|animation:")
                    else:
                        self.assertIn("prefers-reduced-motion: no-preference", html)
                        self.assertNotIn("scroll-behavior: smooth", html)

    def test_text_and_controls_have_sufficient_contrast(self):
        def luminance(token):
            rgb = bytes.fromhex(design_tokens.TOKENS[token].lstrip("#"))
            linear = [v / 12.92 if v <= 0.04045 else ((v + 0.055) / 1.055) ** 2.4
                      for v in (channel / 255 for channel in rgb)]
            return sum(c * w for c, w in zip(linear, (0.2126, 0.7152, 0.0722)))

        for palette in ("", "warm-", "night-"):
            for ink in ("heading", "ink", "secondary", "accent"):
                for paper in ("paper", "muted", "highlight"):
                    with self.subTest(palette=palette, ink=ink, paper=paper):
                        a, b = sorted((luminance(palette + ink), luminance(palette + paper)))
                        self.assertGreaterEqual((b + 0.05) / (a + 0.05), 4.5)
