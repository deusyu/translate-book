import process_guard  # noqa: F401  first, so it guards every process the tests below start
import contextlib
import io
from pathlib import Path
import re
import sys
import tempfile
import unittest

from compat import enter_context

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))

import convert  # noqa: E402
import sections  # noqa: E402


def _markers(html):
    return re.findall(r"<p>(TBSECTION[A-F0-9]+X)</p>", html)


_CONTENTS = ('<h2>CONTENTS.</h2><p>&nbsp;</p><p><a href="#a">Chapter I. Water</a></p>'
             '<p><a href="#b">Chapter II. Index</a></p><p><a href="#c">Chapter III. Banks</a></p>')
_CHINESE_CONTENTS = ('<h2>目录</h2><ol><li><a href="#a">第一章水</a></li>'
                     '<li><a href="#b">第2章　索引</a></li>'
                     '<li><a href="#c">第３章：河岸</a></li></ol>')
_PREFACE = '<section type="preface"><h2>Preface</h2><p>The story began with a map.</p></section>'
_BODY = ('<section type="chapter"><h2 id="a">Water</h2><p>In the river…</p>'
         '<h2 id="b">Index</h2><p>Index is a small town.</p><h2 id="c">Banks</h2></section>')
_SVG = ('<svg height="100%" preserveAspectRatio="xMidYMid meet" version="1.1" '
        'viewBox="0 0 343 512" width="100%" class="calibre">'
        '<image width="343" height="512" href="images/000000.jpg"></image></svg>')
_COVER = '<div class="x-ebookmaker-coverpage"><div class="x-ebookmaker-cover">' + _SVG + '</div></div>'


class SectionTests(unittest.TestCase):
    def test_full_translation_leaves_legacy_markup_to_pandoc(self):
        html = '<section type="titlepage"><p>Title'
        annotated, state = sections.annotate(html, [])
        self.assertEqual(annotated, html)
        self.assertEqual(sections.extract("Title\n", state), ("Title\n", []))
        with self.assertRaises(ValueError):
            sections.annotate(html, ["not-a-section"])

    def test_title_protection_matches_an_unrelated_selection_and_keeps_attributes(self):
        page = '<section type="titlepage"><h1 type="title">Title</h1></section>'
        title = '<p id="t" epub:type="frontmatter titlepage" title="A &amp; B">Book</p>'
        expected = page.replace(' type="titlepage"', '') + title.replace('frontmatter titlepage', 'frontmatter')
        for selection in ([], ["index"]):
            self.assertEqual(sections.annotate(page + title, selection), (expected, None))

    def test_legacy_title_protection_reproduces_the_previous_full_translation(self):
        page = '<section type="titlepage"><h1 type="title">Title</h1></section>'
        mixed = '<div type="halftitlepage"><section type="chapter">Text</section></div>'
        title = '<p type="titlepage">Book</p>'
        self.assertEqual(sections.protect_legacy_titles(page + mixed + title),
                         page + mixed.replace(' type="halftitlepage"', '') + '<p>Book</p>')
        self.assertEqual(sections.protect_legacy_titles(title[:-4]), title[:-4])

    def test_malformed_containers_never_claim_body_text(self):
        for html in ('<section type="index"><div>Index</section></div>', '<section type="cover">',
                     '<section type="index" type="chapter">A chapter</section>'):
            with self.subTest(html=html), self.assertRaises(ValueError):
                sections.annotate(html, sections.CATEGORIES)

    def test_headings_css_and_nested_sections_are_not_reliable(self):
        for html in (
            '<h2>Index</h2><p>Index is a town.</p>',
            '<div class="x-ebookmaker-coverpage"><img src="c.jpg"/><p>Body</p></div>',
            '<section class="pg-boilerplate">NOT a Gutenberg license</section>',
            '<section class="epub-type-contains-word-titlepage" type="chapter">Alice</section>',
            '<div type="copyright-page chapter">Copyright infringement</div>',
            '<section role="doc-index" type="preface">Conflict</section>',
            '<section type="preface">' + _BODY + '</section>',
            '<section type="index preface">' + _PREFACE + '</section>',
            '<section type="introduction">Intro</section><h3>Foreword</h3>',
            '<nav type="toc">' + _CONTENTS + '</nav>',
            '<figure><figcaption>Copyright</figcaption></figure>',
            '<section type="preface"><p>A note <a role="doc-noteref" href="#n">1</a></p></section>',
            '<table><tr><td>' + _PREFACE + '</td></tr></table>',
            '<pre><code>' + _PREFACE + '</code></pre>',
            '<section type="chapter">' + _PREFACE + '</section>',
        ):
            with self.subTest(html=html):
                marked, _ = sections.annotate(html, sections.CATEGORIES)
                self.assertEqual(marked, html)

    def test_nested_search_respects_structural_barriers(self):
        for blocked in ('<section type="chapter">' + _PREFACE + '</section>',
                        '<div epub:type="bodymatter">' + _PREFACE + '</div>',
                        '<section type="custom:essay">' + _PREFACE + '</section>',
                        '<section type="cover index">' + _PREFACE + '</section>',
                        '<aside role="doc-footnote">' + _PREFACE + '</aside>',
                        '<nav type="toc">' + _PREFACE + '</nav>',
                        _CONTENTS + _BODY):
            html = '<section type="copyright-page">' + blocked + '</section>'
            with self.subTest(blocked=blocked):
                self.assertEqual(sections.annotate(html, ["contents", "preface"]), (html, None))

    def test_chinese_contents_need_the_same_boundaries_and_forward_links(self):
        toc = _CHINESE_CONTENTS
        for html in (
            toc + '<p>正文</p>' + _BODY,
            toc.replace('#b', '#a') + _BODY,
            toc.replace('#c', '#missing') + _BODY,
            toc.replace('#b', 'https://example.org') + _BODY,
            toc.replace('第2章', '第二节') + _BODY,
            toc.replace('第2章', '第几章') + _BODY,
            toc.replace('目录', '目录之外') + _BODY,
            '<div>' + toc + '<p>正文</p></div>' + _BODY,
            '<div>' + toc.replace('#c', '#a') + '</div>' + _BODY,
            _BODY + toc + _PREFACE,
            '<section type="chapter">' + toc + _BODY + '</section>',
        ):
            with self.subTest(html=html):
                self.assertEqual(sections.annotate(html, ["contents"]), (html, None))

    def test_printed_toc_requires_only_chapter_links_to_distinct_later_ids(self):
        for html in (
            _CONTENTS + '<p>Not a chapter link.</p>' + _BODY,
            _CONTENTS.replace('#b', '#a') + _BODY,
            _CONTENTS.replace('#c', '#missing') + _BODY,
            _CONTENTS + _BODY + '<div id="a"></div>',
            _BODY + _CONTENTS + _PREFACE,
            _CONTENTS.replace('#c', 'https://example.com') + _BODY,
            _CONTENTS.replace('Chapter III', 'See also') + _BODY,
            _CONTENTS.replace('CONTENTS.', 'List of Tables') + _BODY,
        ):
            with self.subTest(html=html):
                marked, _ = sections.annotate(html, ["contents"])
                self.assertEqual(marked, html)

    def test_only_empty_placeholders_are_left_unmarked(self):
        for blank in ('', '<a id="rights"></a>', '<p>&nbsp;<span id="c">&#xfeff;</span></p>',
                      '<section><div><a id="c"></a></div></section>'):
            html = '<section type="copyright-page">' + blank + '</section>'
            with self.subTest(blank=blank):
                self.assertEqual(sections.annotate(html, ["copyright"]), (html, None))
        for content in ('Rights', '<img src="images/rights.png"/>', '<hr/>', '<a href="#rights"></a>'):
            html = '<section type="copyright-page">' + content + '</section>'
            with self.subTest(content=content):
                marked, state = sections.annotate(html, ["copyright"])
                a, b = _markers(marked)
                with self.assertRaisesRegex(ValueError, "empty after conversion"):
                    sections.extract(a + "\n\n" + b, state)

    def test_nested_sections_conflict_but_title_metadata_does_not(self):
        for child in ('<aside role="doc-afterword">Afterword</aside>',
                      '<div><section epub:type="custom:essay">Essay</section></div>',
                      '<p type="titlepage">Separate title</p>',
                      '<p epub:type="z3998:poem">A poem</p>'):
            html = '<section type="imprint">Publisher' + child + '</section>'
            with self.subTest(child=child):
                # The child stays translatable. Strip the token Pandoc would
                # use to discard the title paragraph, even inside an imprint.
                expected = html.replace('<p type="titlepage">', '<p>')
                self.assertEqual(sections.annotate(html, ["copyright"]), (expected, None))
        title = ('<section type="titlepage"><h1 type="title">Book</h1>'
                 '<p><b type="z3998:author">Author</b></p></section>')
        self.assertEqual(len(_markers(sections.annotate(title, ["titlepage"])[0])), 2)

    def test_paragraph_with_title_semantics_cannot_overlap_a_printed_toc(self):
        html = _CONTENTS.replace('<p><a href="#a">', '<p type="titlepage"><a href="#a">') + _BODY
        marked, state = sections.annotate(html, ["contents", "titlepage"])
        self.assertEqual(len(_markers(marked)), 2)
        self.assertEqual([category for _, _, category, _ in state[1]], ["titlepage"])

    def test_only_a_selected_single_image_cover_is_unwrapped(self):
        for html, choices in ((_COVER, []), (_COVER, ["contents"]), (_SVG, ["cover"]),
                              ("<div>" + _SVG + "</div>", ["cover"])):
            with self.subTest(html=html, choices=choices):
                self.assertEqual(sections.annotate(html, choices)[0], html)
        marked, _ = sections.annotate(_COVER + _BODY + _SVG, ["cover"])
        self.assertEqual(marked.count('<img src="images/000000.jpg"'), 1)
        self.assertTrue(marked.endswith(_BODY + _SVG))

    def test_complex_cropped_and_external_svg_are_not_rewritten(self):
        for svg in (
            _SVG.replace("<image ", '<image transform="scale(2)" '),
            _SVG.replace("<svg ", '<svg style="transform:rotate(90deg)" '),
            _SVG.replace("xMidYMid meet", "xMidYMid slice"),
            _SVG.replace("0 0 343 512", "0 0 341 512"),
            _SVG.replace("<image ", '<image x="5" '),
            _SVG.replace("<image ", '<image clip-path="url(#crop)" '),
            _SVG.replace("</svg>", '<text>Title</text></svg>'),
            _SVG.replace("</svg>", '<path d="M 20 10"></path></svg>'),
            _SVG.replace("</svg>", '<image href="images/another.jpg" /></svg>'),
            _SVG.replace("href=", 'xlink:href="images/second.jpg" href='),
            *(_SVG.replace("images/000000.jpg", path) for path in (
                "https://example.org/cover.png", "../secret.jpg", "images/a/../b.jpg",
                "images/a%2fb.jpg", "images/..&#47;b.jpg", "images/file.svg", "images/c.jpg#view",
            )),
        ):
            with self.subTest(svg=svg):
                marked, _ = sections.annotate('<section type="cover">' + svg + '</section>', ["cover"])
                self.assertIn(svg, marked)
                self.assertNotIn("<img ", marked)

    def test_cover_alternative_text_is_preserved_and_escaped(self):
        svg = _SVG.replace('<image ', '<title>A &amp; B</title><desc>Blue sky</desc>'
                           '<image alt="&quot;Sky&quot; &lt;ink&gt;" ')
        marked, _ = sections.annotate(_COVER.replace(_SVG, svg), ["cover"])
        self.assertIn('alt="A &amp; B Blue sky &quot;Sky&quot; &lt;ink&gt;"', marked)

    def test_unexpected_markers_are_never_copied_or_used_as_boundaries(self):
        marked, state = sections.annotate(_PREFACE, ["preface"])
        a, b = _markers(marked)
        for md in ("No markers", a + "\n\ntext", a + "\n\n" + b,
                   b + "\n\ntext\n\n" + a, a + "\n\ntext\n\n" + a,
                   a + "\n\ntext\n\n" + b + "\n\n" + b,
                   "before " + a + "\n\ntext\n\n" + b,
                   "\n\n".join(["~~~", a, "text", b, "~~~"]),
                   "\n\n".join([a, "<table>", "text", b, "</table>"]),
                   a + "\n\nextra: " + b + "\n\n" + b):
            with self.subTest(md=md), self.assertRaises(ValueError):
                sections.extract(md, state)

    def test_offsets_are_character_offsets_and_independent_of_nonce(self):
        results = []
        for _ in range(2):
            marked, state = sections.annotate(_PREFACE + _PREFACE, ["preface"])
            a, b, c, d = _markers(marked)
            md = "\n\n".join(["水🌲", a, "第一", b, c, "第二", d, "TBSECTION012345X"])
            clean, spans = sections.extract(md, state)
            self.assertEqual(clean, "水🌲\n\n第一\n\n第二\n\nTBSECTION012345X")
            self.assertEqual([clean[start:end] for start, end, _, _ in spans], ["第一", "第二"])
            results.append((clean, spans))
        self.assertEqual(*results)


@process_guard.needs("pandoc")
class PandocSectionTests(unittest.TestCase):
    def setUp(self):
        enter_context(self, process_guard.library_processes("pandoc"))

    def convert(self, body, selected=sections.CATEGORIES):
        spans = []
        with tempfile.TemporaryDirectory() as tmp:
            html, md = Path(tmp) / "input.html", Path(tmp) / "input.md"
            html.write_text("<html><body>" + body + "</body></html>", encoding="utf-8")
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertTrue(convert.convert_html_to_markdown(
                    str(html), str(md), detect_page_numbers=False, input_extension=".epub",
                    selection=(selected, spans) if selected else None))
            clean = md.read_text(encoding="utf-8")
        self.assertNotIn("TBSECTION", clean)
        return clean, [(cat, clean[start:end]) for start, end, cat, _ in spans]

    def test_semantic_containers_printed_toc_and_body_survive_together(self):
        body = ('<nav type="toc"><p>Reader navigation</p></nav>'
                '<section epub:type="frontmatter titlepage"><h1>Notes on Rivers</h1></section>'
                '<div type="copyright-page">First edition</div>' + _CONTENTS + _PREFACE + _BODY +
                '<section role="doc-acknowledgments">For June</section>'
                '<section type="backmatter index"><h2>Index</h2><p>river, 8, 36</p></section>')
        clean, kept = self.convert(body)
        self.assertNotIn("Reader navigation", clean)
        self.assertIn("Index is a small town.", clean)
        self.assertNotIn("Index is a small town.", str(kept))
        self.assertEqual([c for c, _ in kept],
                         ["titlepage", "copyright", "contents", "preface", "acknowledgments", "index"])
        self.assertIn("Notes on Rivers", kept[0][1])
        self.assertTrue(kept[2][1].endswith("Banks"))
        self.assertIn("The story", kept[3][1])
        self.assertIn("river, 8, 36", kept[-1][1])
        again, selected = self.convert(body, ["contents"])
        self.assertEqual(again, clean)
        self.assertEqual(selected, [kept[2]])

    def test_title_pages_and_imprint_end_before_poem_and_illustration(self):
        body = ('<section type="titlepage"><h1>Alice</h1><p>By Lewis Carroll.</p></section>'
                '<section type="imprint"><h2>Imprint</h2><p>Publisher.</p></section>'
                '<section role="doc-epigraph"><blockquote>All in the golden afternoon</blockquote></section>'
                '<figure><img src="images/one.png" alt="Frontispiece"/></figure>'
                '<section type="halftitlepage"><h2>Alice</h2></section>' + _BODY)
        clean, kept = self.convert(body)
        self.assertIn("All in the golden afternoon", clean)
        self.assertIn("images/one.png", clean)
        self.assertNotIn("golden afternoon", str(kept))
        self.assertNotIn("images/one.png", str(kept))
        self.assertEqual([c for c, _ in kept], ["titlepage", "copyright", "titlepage"])
        self.assertEqual(clean.count("Alice"), 2)

    def test_standalone_titles_survive_with_every_selection(self):
        pages = ('<section epub:type="titlepage"><h1>Full title</h1></section>'
                 '<div type="halftitlepage"><p>Short title</p></div>')
        for choices in ([], ["index"], ["titlepage"]):
            with self.subTest(choices=choices):
                clean, kept = self.convert(pages + _BODY, choices)
                for text in ("Full title", "Short title", "In the river"):
                    self.assertEqual(clean.count(text), 1)
                self.assertEqual(len(kept), 2 if "titlepage" in choices else 0)

    def test_nested_selection_preserves_only_safe_children(self):
        page = ('<section type="titlepage"><h1>Book name</h1><div>'
                '<section epub:type="copyright-page"><p>Rights.</p></section></div>'
                '<section type="chapter">Story.</section></section>')
        for choices in (["copyright"], ["titlepage", "copyright"], ["titlepage"]):
            with self.subTest(choices=choices):
                clean, kept = self.convert(page, choices)
                self.assertEqual(kept, [("copyright", "Rights.")] if "copyright" in choices else [])
                for text in ("Book name", "Rights.", "Story."):
                    self.assertEqual(clean.count(text), 1)
        _, kept = self.convert('<section type="index">' + _PREFACE + '</section>')
        self.assertEqual([category for category, _ in kept], ["preface"])

    def test_markers_inside_plain_divs_survive_older_pandoc(self):
        body = ('<div type="titlepage"><p>Title</p><div class=""><div>'
                '<section type="copyright-page"><p>Rights.</p></section>'
                '</div></div><p>Body.</p></div>')
        clean, kept = self.convert(body, ["copyright"])
        self.assertEqual(kept, [("copyright", "Rights.")])
        self.assertEqual(clean, "Title\n\nRights.\n\nBody.")

    def test_chinese_contents_stop_before_the_body(self):
        for toc in (_CHINESE_CONTENTS,
                    '<div class="calibre">' + _CHINESE_CONTENTS + '</div>',
                    _CHINESE_CONTENTS.replace('目录', '目　錄').replace('第2章', '第 十二 章')):
            with self.subTest(toc=toc):
                clean, kept = self.convert(toc + _BODY, ["contents"])
                self.assertEqual([category for category, _ in kept], ["contents"])
                self.assertIn("第一章水", kept[0][1])
                self.assertIn("河岸", kept[0][1])
                self.assertNotIn("In the river", kept[0][1])
                self.assertIn("In the river", clean)

    def test_cover_has_a_resolvable_image_path_after_pandoc(self):
        clean, kept = self.convert(_COVER + _BODY, ["cover"])
        self.assertEqual(kept, [("cover", "![](images/000000.jpg)")])
        self.assertNotIn("data:image/svg", clean)
        self.assertIn("Index is a small town.", clean)

    def test_known_wrappers_need_an_image_or_a_delimited_notice(self):
        body = ('<div class="x-ebookmaker-coverpage"><img src="images/cover.jpg" /></div>'
                '<section class="pg-boilerplate"><h2>The Project Gutenberg eBook of One</h2>'
                '<p>*** START OF THE PROJECT GUTENBERG EBOOK ONE ***</p></section>'
                '<p>Read this.</p><section class="pg-boilerplate">'
                '<div>*** END OF THE PROJECT GUTENBERG EBOOK ONE ***</div>'
                '<h2>THE FULL PROJECT GUTENBERG™ LICENSE</h2></section>')
        clean, kept = self.convert(body)
        self.assertIn("Read this.", clean)
        self.assertNotIn("Read this.", str(kept))
        self.assertEqual([c for c, _ in kept], ["cover", "copyright", "copyright"])
        self.assertIn("images/cover.jpg", kept[0][1])

    def test_explicit_roles_and_spelling_variants(self):
        body = ('<section type="cover"><p>The front.</p></section>'
                '<div type="toc"><h2>Contents</h2><p>Water 24</p></div>'
                '<article role="doc-foreword">For the reader</article>'
                '<section type="acknowledgements">Our thanks</section>'
                '<section role="doc-index"><h2>Index</h2><p>water, 24</p></section>'
                '<div epub:type="backcover">The back.</div>')
        clean, kept = self.convert(body)
        self.assertEqual([c for c, _ in kept],
                         ["cover", "contents", "preface", "acknowledgments", "index", "cover"])
        self.assertEqual(clean, "\n\n".join(piece for _, piece in kept))

    def test_footnote_moved_in_from_outside_stays_translatable(self):
        body = ('<section type="preface"><p>In the beginning<sup>'
                '<a id="r" href="#n">1</a></sup>.</p></section>'
                '<section type="note"><p id="n"><a href="#r">1</a> A note.</p></section>')
        clean, kept = self.convert(body)
        self.assertEqual(kept, [])
        self.assertEqual(clean.count("A note."), 1)
        self.assertIn("In the beginning", clean)
