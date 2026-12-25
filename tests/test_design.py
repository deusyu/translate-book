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
    def test_reader_styles_take_fixed_values_from_the_registry(self):
        # Relative geometry (fr, %, viewport height) and zero are intentional.
        literal = re.compile(r"(?:\d*\.)?\d+(?:r?em|px|pt|pc|cm|mm|in|ch|ex)\b"
                             r"|#[0-9a-f]{3,8}\b|\b(?:rgb|hsl)a?\(", re.I)
        for name, css in stylesheets():
            with self.subTest(sheet=name):
                css = re.sub(r"/\*.*?\*/", "", css, flags=re.S)
                self.assertNotRegex(css, literal)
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
                        self.assertNotRegex(html, r"var\(|<script|toc-toggle")

    def test_text_and_controls_have_sufficient_contrast(self):
        def luminance(token):
            rgb = bytes.fromhex(design_tokens.TOKENS[token].lstrip("#"))
            linear = [v / 12.92 if v <= 0.04045 else ((v + 0.055) / 1.055) ** 2.4
                      for v in (channel / 255 for channel in rgb)]
            return sum(c * w for c, w in zip(linear, (0.2126, 0.7152, 0.0722)))

        for ink in ("heading", "ink", "secondary", "accent"):
            for paper in ("paper", "muted", "highlight"):
                with self.subTest(ink=ink, paper=paper):
                    self.assertGreaterEqual((luminance(paper) + 0.05) / (luminance(ink) + 0.05), 4.5)
