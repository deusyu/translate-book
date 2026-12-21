import process_guard  # noqa: F401  first, so it guards every process the tests below start
import sys
import unittest
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))

import pdf_sections
from sections import CATEGORIES


def selected(body, **metadata):
    html = '<html><body><div class="calibre">' + body + '</div></body></html>'
    marked, state = pdf_sections.annotate(html, CATEGORIES, metadata)
    if not state:
        return []
    nonce, spans = state
    if marked.count(nonce) != 2 * len(spans):
        raise AssertionError(marked)
    return [(category, html[start:end]) for start, end, category, _ in spans]


class PdfSectionTests(unittest.TestCase):
    def test_image_only_opening_and_metadata_title_with_split_glyphs(self):
        cover = '<p id="calibre_link-1"><img alt="" src="images/000000.jpg"></p>'
        title = '<p id="calibre_link-2"><b>河<span>岸</span>灯火</b></p><p>李若安</p>'
        chapter = '<p id="calibre_link-3">第一章</p><p>正文。</p>'
        self.assertEqual(selected(cover + title + chapter, title="河岸灯火", creator="李若安"),
                         [("cover", cover), ("titlepage", title)])
        self.assertFalse(selected(cover + title + chapter))
        self.assertFalse(selected(cover + title + chapter, title="河岸灯火", creator="其他作者"))
        self.assertFalse(selected(cover + chapter, title="第一章"))
        map_image = cover.replace('alt=""', 'alt="Map"')
        self.assertEqual(selected(map_image + title + chapter, title="河岸灯火", creator="李若安"),
                         [("titlepage", title)])

    def test_explicit_titles_require_an_opening_and_a_boundary(self):
        title = '<p id="page_1">扉页</p><p>星星</p><p>林</p>'
        chapter = '<h2>Chapter 1</h2><p>First paragraph.</p>'
        self.assertEqual(selected(title + chapter), [("titlepage", title)])
        self.assertFalse(selected(title))
        self.assertFalse(selected(chapter + title + chapter))
        self.assertFalse(selected('<p>Title Page</p><p>A paragraph.</p>' + chapter))

    def test_printed_entries_keep_the_folio_but_require_real_page_references(self):
        toc = '<p id="page_2">目錄</p><p>緒論⋯⋯3</p><p>正文……5</p><p>結語 ... 7</p><p>2</p>'
        main = '<h2>Chapter 1</h2><p>Story.</p>'
        index = '<p id="page_8">索引</p><p>河流，3–5</p><p>8</p>'
        self.assertEqual(selected(toc + main + index), [("contents", toc), ("index", index)])
        self.assertFalse(selected(toc.replace("正文……5", "Chapter 5") + main + index.replace("河流，3–5", "See 3.2")))

    def test_linked_contents_need_distinct_later_targets(self):
        toc = '<h2>Contents</h2>' + ''.join(f'<p><a href="#p{i}">Chapter {i}</a></p>' for i in range(3))
        main = ''.join(f'<h2 id="p{i}">Chapter {i}</h2><p>Story.</p>' for i in range(3))
        self.assertEqual(selected(toc + main), [("contents", toc)])
        bold = toc.replace(">Chapter", "><b>Chapter").replace("</a>", "</b></a>")
        self.assertEqual(selected(bold + main), [("contents", bold)])
        for wrong in (toc.replace("#p2", "#p1"), toc.replace("#p2", "#missing"),
                      toc.replace("#p2", "https://example.org/"), toc.replace("</a>", "</a> Some prose.")):
            self.assertFalse(selected(wrong + main))
        self.assertFalse(selected(main + toc + '<h2>End</h2>'))

    def test_titles_and_prefaces_never_swallow_a_lost_chapter_boundary(self):
        for heading in ("Title Page", "Preface"):
            for signal in ('<p id="page_2"> </p>', '<p>3</p><div class="calibre6"></div>',
                           '<p>Chapter 1</p>', '<p>尾声<br><b>第一章</b></p>',
                           '<p>Opening.<br>Chapter 1<br>Story.</p>',
                           '<p>Intro <a id="page_2"></a>Chapter 1</p>'):
                with self.subTest(heading=heading, signal=signal):
                    html = (f'<p id="page_1">{heading}</p><p>A line.</p>' + signal
                            + '<p>Translate this.</p><p id="page_3">Chapter 2</p>')
                    self.assertNotIn("Translate this.", "".join(text for _, text in selected(html)))

    def test_same_page_heading_with_no_anchor_does_not_hide_body_text(self):
        for label, next_label in (("Preface", "Introduction"), ("扉页", "楔子"),
                                  ("致谢", "正文"), ("Copyright", "<b>About this edition</b>")):
            with self.subTest(label=label):
                mixed = (f'<p id="page_1"><span class="calibre2">{label}</span></p><p>One.</p>'
                         f'<p><span class="calibre2">{next_label}</span></p><p>Two.</p>')
                self.assertFalse(selected(mixed + "<h2>Chapter II</h2>"))
        self.assertFalse(selected('<h2>Preface</h2><p>One.</p><p><b>New story</b></p>'
                                  '<p>Two.</p><h2>Chapter II</h2>'))
        text = "# Preface\n\nOne.\n\n**Introduction**\n\nTwo.\n\n# Chapter II"
        self.assertFalse(list(pdf_sections.parser_regions(text, CATEGORIES, "", ())))

    def test_prose_and_nested_or_unbounded_headings_do_not_open_a_section(self):
        for body in ('<p>Preface</p><p>Story.</p><h2>Next</h2>',
                     '<h2>Preface</h2><p>A line.</p><h3>Part one</h3><p>Story.</p>',
                     '<blockquote><h2>Preface</h2><p>Quoted.</p></blockquote><h2>One</h2>',
                     '<p id="page_1">Copyright</p><p>Notice.</p><p>Story.</p>',
                     '<h2>Acknowledgments</h2><p>Story.</p>'):
            with self.subTest(body=body):
                self.assertFalse(selected(body))

    def test_bad_boundaries_and_image_only_input_are_reported(self):
        for source in ('<p id="page_2">Story.</p><p id="page_2">Preface</p>',
                       '<p>Preface</h2>', '<p><img src="images/01.png"></p><p>123</p>'):
            with self.subTest(source=source), self.assertRaisesRegex(ValueError, "PDF"):
                selected(source)
