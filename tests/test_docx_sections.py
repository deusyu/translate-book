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


def spans(content, styles="", categories=CATEGORIES):
    body = ET.fromstring(f'<w:body {_NS}>{content}<w:sectPr/></w:body>')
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

    def test_dedicated_notice_is_not_part_of_an_ambiguous_outer_section(self):
        doc = p("Preface", "Heading1") + p("Text.") + p("© Publisher", "Copyright") + p("Body", "Heading1")
        self.assertEqual(spans(doc, categories=["preface"]), [])
        self.assertEqual(spans(doc), [(2, 3, "copyright")])
        self.assertEqual(spans(p("Copyright", "Heading1") + p("© Publisher", "Copyright")), [(1, 2, "copyright")])
