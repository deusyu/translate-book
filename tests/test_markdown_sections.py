import process_guard  # noqa: F401  first, so it guards every process the tests below start
import sys
import unittest
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))

import markdown_sections
from sections import CATEGORIES


def kept(text, selected=CATEGORIES, **options):
    spans = markdown_sections.regions(text, selected, **options)
    found = []
    cursor = 0
    for start, end, category, reason in spans:
        if not (cursor <= start < end <= len(text) and reason and category in selected):
            raise AssertionError(spans)
        found.append((category, text[start:end].strip()))
        cursor = end
    return found


class MarkdownSectionTests(unittest.TestCase):
    def test_isolated_opening_image_requires_a_localized_cover_signal(self):
        for img in ("![Cover](images/one.png)", "![封面](images/one.png)", "![](images/cover.jpg)"):
            doc = img + "\n\n# A Book\n\nChapter text."
            self.assertEqual(kept(doc, images={"one.png", "cover.jpg"}), [("cover", img)])
            self.assertEqual(kept(doc), [])
        for img in ("![Map](images/one.png)", "![Cover](https://example.org/cover.jpg)",
                    "![Cover](images/one.png) and a caption", "![Cover](../one.png)",
                    "Text\n\n![Cover](images/one.png)", "![Cover](images/one.png)\nBody."):
            self.assertEqual(kept(img + "\n\n# One\n\nText", images={"one.png", "cover.jpg"}), [])

    def test_only_an_actual_yaml_title_can_match_an_arbitrary_h1(self):
        doc = "# River {#river}\n\nRivers flow.\n\n# Next\n\nBody"
        self.assertEqual(kept(doc, title="River"), [("titlepage", "# River {#river}")])
        self.assertFalse(kept(doc))
        self.assertFalse(kept("Intro\n\n" + doc, title="River"))
        self.assertFalse(kept(doc, title="Next"))
        self.assertFalse(kept("# Chapter 1\n\nText\n\n# Chapter 2\n\nMore"))
        self.assertEqual(kept("# 扉页\n\n山行\n\n# 第一章\n\n水"), [("titlepage", "# 扉页\n\n山行")])

    def test_english_and_chinese_headings_with_a_single_book_heading(self):
        doc = ("# My book\n\n## 版權頁\n\n© 2010\n\n## Foreword ##\n\nAhead\n\n"
               "## Introduction\n\nMain\n\n## 鳴謝\n\nThanks\n\n## Index\n\nBay, 1\nGulf, 4")
        self.assertEqual(kept(doc), [("copyright", "## 版權頁\n\n© 2010"),
                                     ("preface", "## Foreword ##\n\nAhead"),
                                     ("acknowledgments", "## 鳴謝\n\nThanks"),
                                     ("index", "## Index\n\nBay, 1\nGulf, 4")])
        self.assertEqual(kept(doc, ["preface"]), [("preface", "## Foreword ##\n\nAhead")])

    def test_setext_titles_and_end_of_book(self):
        doc = "前 言\n====\n\n说明。\n\n第一章\n====\n\n正文。\n\nAcknowledgements\n====\n\nThanks."
        self.assertEqual(kept(doc), [("preface", "前 言\n====\n\n说明。"),
                                     ("acknowledgments", "Acknowledgements\n====\n\nThanks.")])
        self.assertFalse(kept("Acknowledgments\n---\n\nThanks."))
        self.assertFalse(kept("Preface\n===\n\nText.\n\n---\n\nMore text."))

    def test_nested_or_ambiguous_prose_and_notes_do_not_claim_body_text(self):
        for body in ("# Preface\n\nText.", "# Preface\n\n# Main", "# Introduction\n\nText.\n\n# Main",
                     "# Chapter 1\n\n## Preface\n\nDiscussion.\n\n## Results\n\nBody.",
                     "# Part A\n\n## 前言\n\nText.\n\n# Part B", "# Preface to Chapter I\n\nText.\n\n# Main",
                     "# Preface\n\nText.\n\n## Chapter 1\n\nBody.\n\n# Main",
                     "# Preface\n\nText.\n\nChapter II\n\nBody.\n\n# Main",
                     "# Preface\n\nText.\n\n[^note]: Definition.\n\n# Chapter 1",
                     "# Preface\n\nText.\n\n  [^ref]: 定义。\n\n# Main"):
            with self.subTest(body=body):
                self.assertFalse(kept(body))

    def test_heading_lookalikes_are_never_boundaries(self):
        for left, right in (("```md", "```"), ("~~~~", "~~~~"), ("````", "````"),
                            ("<!--", "-->"), ("<div>", "</div>"), ("::: {.example}", ":::"), ("$$", "$$")):
            doc = left + "\n# Preface\nSample\n" + right + "\n\n# Next\n\nBody."
            with self.subTest(left=left):
                self.assertFalse(kept(doc))
        for prefix in ("    ", "\t", "> ", "- ", "  "):
            self.assertFalse(kept(prefix + "# Preface\n\nExample\n\n# Chapter 1"))
        self.assertFalse(kept("~~~\n\n# Preface\n\nOpen\n\n# Main"))

    def test_unreliable_chapter_boundaries_cannot_silently_preserve_the_body(self):
        for suspect in ("  Chapter 1", " 第一章 开端", "  # Chapter 1", "<h1>One</h1>", "   ## Foreword"):
            with self.subTest(suspect=suspect):
                self.assertFalse(kept(f"# Preface\n\nOpening.\n\n{suspect}\n\nStory.\n\n# Next"))
        self.assertFalse(kept("# Trees\n\nA discussion.\n\n## Preface\n\nThis is nested.\n\n## Next"))

    def test_fenced_examples_with_a_blank_before_a_fake_heading_stay_inside_the_passage(self):
        text = "# Foreword\n\n~~~md\n\n# Index\n\nEntry, 3\n~~~\n\nClosing."
        self.assertEqual(kept(text + "\n\n# Main\n\nStory."), [("preface", text)])

    def test_a_setext_chapter_or_nested_div_cannot_be_copied_into_a_preface(self):
        for chapter, close in (("1. The Journey\n===============", ""), ("[Journey](#x)\n===========", ""),
                               ("  Journey\n  =======", ""), ("::: {#journey}\n\n# Chapter 1", "\n\n:::"),
                               ("<div>\n\n# Chapter 1", "\n\n</div>")):
            doc = f"# Preface\n\nOpening.\n\n{chapter}\n\nBody to translate.{close}\n\n# Next\n\nMore."
            with self.subTest(chapter=chapter):
                self.assertNotIn("Body to translate", "".join(value for _, value in kept(doc)))

    def test_toc_targets_are_unique_stable_later_headings(self):
        entries = "\n".join(f"- [第{i}章](#ch{i})" for i in range(1, 4))
        toc = "# 目錄\n\n" + entries
        chapters = "".join(f"\n\n# 第{i}章 {{#ch{i}}}\n\nText" for i in range(1, 4))
        self.assertEqual(kept(toc + chapters), [("contents", toc)])
        for bad in (toc.replace("#ch1", "#ch2") + chapters, toc.replace("#ch3", "#missing") + chapters,
                    toc + "\n\nA body paragraph." + chapters, toc + chapters.replace(" {#ch2}", ""),
                    toc + chapters.replace("{#ch2}", "{#ch2 #other}"),
                    toc + chapters.replace("{#ch2}", '{title="Hello #ch2 World"}'),
                    toc.replace("[第2章](#ch2)", "Another item") + chapters,
                    toc + "\n- ch1" + chapters,
                    toc + chapters + "\n\n# End {#ch1}", toc.replace("#ch1", "https://example.org") + chapters,
                    toc + "\n- [Repeated chapter](#ch1)" + chapters):
            with self.subTest(bad=bad):
                self.assertFalse(kept(bad))

    def test_printed_contents_and_index_need_entries(self):
        toc = "# Contents\n\n1. Chapter I\n2. Chapter II\n3. Chapter III"
        self.assertEqual(kept(toc + "\n\n# Chapter I\n\nRiver"), [("contents", toc)])
        self.assertFalse(kept("# Contents\n\nInside the box was a map.\n\n# Main"))
        self.assertFalse(kept("# Story\n\nMain.\n\n# Index\n\nIndex is a town."))
        self.assertFalse(kept("# Story\n\nMain.\n\n# Index\n\n- Map, 3\n\nBody continues."))

    def test_unmarked_lines_ending_in_numbers_are_not_printed_contents(self):
        for body in ("Chapter 1\nChapter 2\nChapter 3",
                     "The box held 3\nWe counted 4\nThen we left 5",
                     "第一节 1\n第二节 2\n第三节 3",
                     "One ... 1\nTwo ... 2\nThree ... 3\nWe counted 4"):
            with self.subTest(body=body):
                self.assertFalse(kept("# Contents\n\n" + body + "\n\n# Main\n\nStory."))

    def test_index_requires_more_than_a_trailing_number_or_decimal(self):
        for line in ("See chapter 3", "See chapters 2–4", "See section 3.2", "The price was 19.99",
                     "We counted 1,000", "Version. 2", "参见第 3", "- See chapter 3"):
            with self.subTest(line=line):
                self.assertFalse(kept("# Main\n\nStory.\n\n# Index\n\n" + line))

    def test_page_separators_ranges_and_explicit_contents_lists(self):
        index = "# 索引\n\n鸟，3\nRiver, 10–13\nChapter 1, 21\n山川…… 25"
        for toc in ("# Contents\n\nOne ... 1\nTwo\t3-5\nThree···7",
                    "# 目录\n\n开篇……1\n正文…… 3\n结语…… 9",
                    "# Contents\n\n- Chapter 1\n- Chapter 2\n- Chapter 3"):
            with self.subTest(toc=toc):
                book = toc + "\n\n# Main\n\nStory.\n\n" + index
                self.assertEqual(kept(book), [("contents", toc), ("index", index)])
