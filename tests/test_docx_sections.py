import process_guard  # noqa: F401  first, so it guards every process the tests below start
from pathlib import Path
import sys
import unittest
from xml.etree import ElementTree as ET

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))

import docx_sections  # noqa: E402
from sections import CATEGORIES  # noqa: E402


_NS = ('xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main" '
       'xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" '
       'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"')
_IMAGE = '<w:drawing><a:blip r:embed="rId1"/></w:drawing>'
_BREAK = '<w:br w:type="page"/>'
_BEFORE = '<w:pageBreakBefore/>'
_START = '<w:bookmarkStart w:id="1" w:name="start"/>'
_END = '<w:bookmarkEnd w:id="1"/>'


def p(text="", style="", props="", tail=""):
    style = f'<w:pStyle w:val="{style}"/>' if style else ''
    return f'<w:p><w:pPr>{style}{props}</w:pPr><w:r><w:t>{text}</w:t>{tail}</w:r></w:p>'


def style(key, name="", base="", props=""):
    return (f'<w:style w:type="paragraph" w:styleId="{key}"><w:name w:val="{name}"/>'
            f'<w:basedOn w:val="{base}"/><w:pPr>{props}</w:pPr></w:style>')


def section(kind):
    return f'<w:sectPr><w:type w:val="{kind}"/></w:sectPr>'


def spans(content, styles="", categories=CATEGORIES, final="<w:sectPr/>"):
    body = ET.fromstring(f'<w:body {_NS}>{content}{final}</w:body>')
    definitions = ET.fromstring(f'<w:styles {_NS}>{styles}</w:styles>') if styles else None
    found = docx_sections.regions(body, definitions, categories)
    return [(a, b, kind) for a, b, kind, _ in found]


class DocxSectionTests(unittest.TestCase):
    def test_returns_separate_ranges_in_source_order_for_each_selection(self):
        doc = (p(tail=_IMAGE) + p("Birds", "Title", _BEFORE) + p("A field guide", "Subtitle")
               + p("Ali", "Author") + p("2026", "Date") + p("First edition", "Copyright")
               + p("Contents", "TOCHeading") + p("Water", "TOC1") + p("Ducks", "TOC2")
               + p("Foreword", "Heading1") + p("At first.") + p("Water", "Heading1") + p("A lake.")
               + p("Acknowledgements", "Heading1") + p("For June.") + p("Index", "IndexHeading")
               + p("Ducks 3", "Index1") + p("Mallards 7", "Index2") + p("End of story."))
        expected = [(0, 1, "cover"), (1, 5, "titlepage"), (5, 6, "copyright"), (6, 9, "contents"),
                    (9, 11, "preface"), (13, 15, "acknowledgments"), (15, 18, "index")]
        self.assertEqual(spans(doc), expected)
        self.assertEqual(spans(doc, categories=[]), [])
        for region in expected:
            with self.subTest(region=region):
                self.assertEqual(spans(doc, categories=[region[2]]), [region])

    def test_chinese_names_inherited_styles_and_bookmarks_keep_original_offsets(self):
        styles = (style("t", "标题") + style("a", "作者") + style("1", "標題 1")
                  + style("part", "Division", "1") + style("sub", "Details", "part")
                  + style("toc", "目錄 1") + style("index", "索引 ２"))
        doc = (p() + p("山行", "t") + p("小李", "a") + _START + p("前　言", "sub") + p("开篇。") + _END
               + p("目錄", "part") + p("第一章　江水", "toc") + p("江水", "part") + p("内容。")
               + p("致謝", "part") + p("致友人。") + p("索引", "part") + p("大江，3", "index"))
        self.assertEqual(spans(doc, styles), [(1, 3, "titlepage"), (4, 6, "preface"), (7, 9, "contents"),
                                              (11, 13, "acknowledgments"), (13, 15, "index")])

    def test_only_opening_title_and_its_styled_credits_are_copied(self):
        doc = p("Book", "Title") + p() + p("Jo", "Author") + p("First line.") + p("Book II", "Title")
        self.assertEqual(spans(doc), [(0, 3, "titlepage")])
        self.assertEqual(spans(p("Book") + p("Jo", "Author") + p("Later", "Title")), [])
        self.assertEqual(spans(p("Book", "Title") + p("Later", "Subtitle", _BEFORE)), [(0, 1, "titlepage")])

    def test_cover_needs_one_opening_image_and_an_explicit_page_boundary(self):
        for image, following in ((p(tail=_IMAGE), p("Part", props=_BEFORE)),
                                 (p(tail=_IMAGE + _BREAK), p("Part")),
                                 (p(tail=_IMAGE), p(tail=_BREAK) + p("Part"))):
            self.assertEqual(spans(image + following), [(0, 1, "cover")])
        for doc in (p(tail=_IMAGE) + p("Part"), p(tail=_IMAGE + '<w:lastRenderedPageBreak/>') + p("Part"),
                    p("Part") + p(tail=_IMAGE + _BREAK), p("Part", tail=_IMAGE + _BREAK),
                    p(tail=_IMAGE + _IMAGE + _BREAK), p(tail='<w:drawing/>' + _BREAK),
                    p(tail=_IMAGE.replace('r:embed', 'r:link') + _BREAK)):
            with self.subTest(doc=doc):
                self.assertEqual(spans(doc + p("Body")), [])

    def test_style_page_break_can_be_inherited_or_explicitly_disabled(self):
        styles = style("NewPage", props=_BEFORE) + style("Start", base="NewPage")
        opening = p(tail=_IMAGE)
        self.assertEqual(spans(opening + p("Part", "Start"), styles), [(0, 1, "cover")])
        for value in ("false", "0", "off"):
            doc = opening + p("Part", "Start", f'<w:pageBreakBefore w:val="{value}"/>')
            self.assertEqual(spans(doc, styles), [])

    def test_cover_uses_the_start_type_of_the_following_section(self):
        # The cover's own start type says nothing about where the title starts.
        title = p("Birds", "Title") + p("Chapter I", "Heading1")
        for final in ("<w:sectPr/>", section("nextPage"), section("oddPage"), section("evenPage")):
            for start, cover in ((1, p(props=section("continuous"), tail=_IMAGE)),
                                 (5, p(tail=_IMAGE) + p(props="<w:sectPr/>") + _START + p() + _END)):
                with self.subTest(final=final, cover=cover):
                    self.assertEqual(spans(cover + title, final=final),
                                     [(0, 1, "cover"), (start, start + 1, "titlepage")])
        for kind in ("continuous", "nextColumn"):
            with self.subTest(kind=kind):
                self.assertEqual(spans(p(props=section("oddPage"), tail=_IMAGE) + title,
                                       final=section(kind)), [])
        self.assertEqual(spans(p(tail=_IMAGE) + title, final=section("nextPage")), [])

    def test_each_section_uses_its_own_properties_in_a_multi_section_document(self):
        doc = (p(tail=_IMAGE, props=section("continuous"))
               + p("Birds", "Title", section("evenPage"))
               + p("Joy", "Author", section("continuous")) + p("2026", "Date"))
        self.assertEqual(spans(doc), [(0, 1, "cover"), (1, 3, "titlepage")])

    def test_section_break_excludes_the_unstyled_opening_of_the_next_section(self):
        intro = p("Preface", "Heading1") + p("Once.", props="<w:sectPr/>")
        next_part = p("Intro paragraph") + p("Chapter 1", "Heading1")
        self.assertEqual(spans(intro + next_part), [(0, 2, "preface")])
        self.assertEqual(spans(intro + next_part, final=section("continuous")), [(0, 3, "preface")])
        self.assertEqual(spans(intro + next_part, final=section("nextColumn")), [(0, 3, "preface")])

    def test_manual_break_inside_prose_never_copies_only_the_first_page(self):
        for title in ("Preface", "前言", "致謝", "Acknowledgments"):
            for pages in (p("One", tail=_BREAK) + p("Two"), p("One") + p("Two", props=_BEFORE),
                          p("One") + p(tail=_BREAK) + p("Two"),
                          p("One") + p("Two").replace("<w:r>", "<w:r>" + _BREAK)):
                with self.subTest(title=title, pages=pages):
                    self.assertEqual(spans(p(title, "Heading1") + pages + p("Next", "Heading1")), [])
        doc = p("前言", "Heading1") + p("一", tail=_BREAK) + p("第一章", "Heading1")
        self.assertEqual(spans(doc), [(0, 2, "preface")])

    def test_break_inside_a_paragraph_leaves_the_whole_passage_for_translation(self):
        pages = p("First.") + p("Left.", tail=_BREAK + "<w:t>Right.</w:t>")
        doc = p("前言", "Heading1") + pages + p("Chapter 1", "Heading1") + p("Body.")
        doc += p("Acknowledgments", "Heading1") + pages
        body = ET.fromstring(f'<w:body {_NS}>{doc}</w:body>')
        warnings = set()
        self.assertEqual(docx_sections.regions(body, None, ["preface"], ambiguous_pages=warnings), [])
        self.assertEqual(warnings, {"preface"})
        self.assertEqual(docx_sections.regions(body, None, CATEGORIES, ambiguous_pages=warnings), [])
        self.assertEqual(warnings, {"preface", "acknowledgments"})

    def test_prose_needs_a_top_level_heading_and_a_known_end(self):
        intro = p("Preface", "Heading1") + p("Once.")
        self.assertEqual(spans(intro + p("Next", "Heading1")), [(0, 2, "preface")])
        for doc in (intro, p("Preface") + p("Once.") + p("Next", "Heading1"),
                    p("Preface to chapter one", "Heading1") + p("Once.") + p("Next", "Heading1"),
                    p("Preface", "Heading1") + p("Next", "Heading1"),
                    p("Chapter", "Heading1") + p("Preface", "Heading2") + p("Once.") + p("Next", "Heading1"),
                    intro + p("Scene", "Heading2") + p("Next", "Heading1"),
                    p("Introduction", "Heading1") + p("Opening.") + p("Next", "Heading1")):
            with self.subTest(doc=doc):
                self.assertEqual(spans(doc), [])

    def test_outline_headings_and_explicit_page_breaks_close_prose(self):
        level = '<w:outlineLvl w:val="0"/>'
        heading = p("版权页", props=level)
        self.assertEqual(spans(heading + p("© Publisher.") + p("Body", props=_BEFORE)), [(0, 2, "copyright")])
        self.assertEqual(spans(heading + p("© Publisher.", tail=_BREAK) + p("Body")), [(0, 2, "copyright")])
        self.assertEqual(spans(heading + p("© Publisher.", tail=_BREAK + '<w:t>Body</w:t>')), [])
        disabled = p("版权页", "Heading1", '<w:outlineLvl w:val="9"/>')
        self.assertEqual(spans(disabled + p("© Publisher.") + p("Next", "Heading1")), [])

    def test_mixed_and_footnoted_sections_remain_translatable(self):
        for item in (p("Text", tail='<w:footnoteReference w:id="1"/>'),
                     p("Text", tail='<w:endnoteReference w:id="2"/>'), p(tail=_IMAGE),
                     p("Chapter I"), p("第十二章 水"), p("Chapter One. A lake."),
                     '<w:tbl><w:tr><w:tc>' + p("Book", "Title") + '</w:tc></w:tr></w:tbl>',
                     '<w:sdt><w:sdtContent>' + p("Contents", "TOC1") + '</w:sdtContent></w:sdt>'):
            with self.subTest(item=item):
                doc = p("Preface", "Heading1") + p("Opening") + item + p("Part", "Heading1")
                self.assertEqual(spans(doc), [])

    def test_dedicated_styles_stop_before_normal_prose(self):
        doc = (p("版权声明", "CopyrightPage") + p("© Publisher", "Copyright") + p("Story.")
               + p("Index", "Heading1") + p("Index is a town.") + p("目录", "TOCHeading")
               + p("Not an entry.") + p("Water", "TOC1") + p("Story.") + p("Ends", "TOC10"))
        self.assertEqual(spans(doc), [(0, 2, "copyright"), (7, 8, "contents")])

    def test_contents_control_requires_visible_styled_entries_and_no_body_text(self):
        def control(content):
            return ('<w:sdt><w:sdtPr><w:docPartObj><w:docPartGallery w:val="Table of Contents"/>'
                    '</w:docPartObj></w:sdtPr><w:sdtContent>' + content + '</w:sdtContent></w:sdt>')

        title = p("Contents", "TOCHeading")
        entry = p("Rivers 5", "TOC1")
        self.assertEqual(spans(control(title + entry) + p("Story.")), [(0, 1, "contents")])
        self.assertEqual(spans(title + control(entry) + p("Story.")), [(0, 2, "contents")])
        for content in (title, title + p("", "TOC1"), title + entry + p("Story."), title + '<w:tbl/>' + entry):
            self.assertEqual(spans(control(content)), [])

    def test_cycle_does_not_produce_a_heading(self):
        doc = p("Preface", "A") + p("Opening") + p("Chapter", "Heading1")
        styles = style("A", "Heading 1", "B") + style("B", base="A")
        self.assertEqual(spans(doc, styles), [])

    def test_conflicting_style_id_and_name_cannot_claim_body_text(self):
        styles = style("TOC1", "Heading 1")
        self.assertEqual(spans(p("Part I", "TOC1") + p("Text."), styles), [])

    def test_specialized_entries_close_prose_without_joining_it(self):
        for style_id, kind in (("TOC1", "contents"), ("Index1", "index"), ("Copyright", "copyright")):
            with self.subTest(style=style_id):
                doc = p("Preface", "Heading1") + p("Text.") + p("Entry", style_id) + p("Body", "Heading1")
                self.assertEqual(spans(doc, categories=["preface"]), [(0, 2, "preface")])
                self.assertEqual(spans(doc, categories=[kind]), [(2, 3, kind)])
                self.assertEqual(spans(doc), [(0, 2, "preface"), (2, 3, kind)])
        self.assertEqual(spans(p("Copyright", "Heading1") + p("© Publisher", "Copyright")), [(1, 2, "copyright")])

    def test_only_clear_closing_acknowledgments_can_run_to_the_end(self):
        chapter = p("第一章", "Heading1") + p("正文。")
        thanks = p("致谢", "Heading1") + p("感谢。") + p("谢谢。")
        for final in ("", "<w:sectPr/>", section("oddPage")):
            with self.subTest(final=final):
                self.assertEqual(spans(chapter + thanks + p() + _END, final=final), [(2, 5, "acknowledgments")])
        self.assertEqual(spans(p("Preface", "Heading1") + p("Text.") + thanks), [(0, 2, "preface")])
        for doc in (thanks, p("Part 1", "Heading1") + thanks,
                    chapter + thanks + p("Chapter II"), chapter + thanks + p("Next", props=_BEFORE),
                    chapter + p("Copyright", "Heading1") + p("Publisher"),
                    chapter + p("Preface", "Heading1") + p("Text.")):
            with self.subTest(doc=doc):
                self.assertEqual(spans(doc), [])

    def test_end_of_body_properties_do_not_turn_an_image_into_a_cover(self):
        self.assertEqual(spans(p(tail=_IMAGE) + p(tail=_BREAK)), [])
