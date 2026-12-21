import process_guard  # noqa: F401  first, so it guards every process the tests below start
import sys
import unittest
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))

import markdown_sections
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


def parsed(text):
    return [(category, text[a:b]) for a, b, category, _ in pdf_sections.parser_regions(text, CATEGORIES, "", ())]


class PdfSectionTests(unittest.TestCase):
    def check_both_readers(self, heading, lines, expected=None, title=""):
        """Feed the same reflowed paragraphs to Calibre HTML and parser Markdown."""
        page = f'<p id="page_1">{heading}</p>' + "".join(f"<p>{line}</p>" for line in lines)
        md = f"# {heading}\n\n" + "\n\n".join(lines) + "\n\n"
        with self.subTest(reader="html", heading=heading, lines=lines):
            self.assertEqual(selected(page + "<h2>Chapter 2</h2><p>Story.</p>", title=title),
                             [(expected, page)] if expected else [])
        with self.subTest(reader="parser", heading=heading, lines=lines):
            source = md + "# Chapter 2\n\nStory."
            spans = pdf_sections.parser_regions(source, CATEGORIES, title, ())
            self.assertEqual([(kind, source[a:b]) for a, b, kind, _ in spans], [(expected, md)] if expected else [])

    def test_credits_cannot_absorb_an_unmarked_dedication_or_appendix(self):
        for label in ("Dedication", "献辞", "獻辭", "题辞", "译者序", "譯序", "推荐序",
                      "附录", "附錄", "Appendix", "Appendix A", "Translator’s Preface"):
            self.check_both_readers("Copyright", ["All rights reserved.", label, "For my parents."])
            self.check_both_readers("Title Page", ["Shore", label, "For my parents."])

    def test_short_title_followed_by_prose_is_not_a_credit(self):
        for label in ("The Beginning", "A River at Dusk", "The Midnight Express", "星空下"):
            self.check_both_readers("Copyright", ["All rights reserved.", label, "My life began here."])
            self.check_both_readers("Title Page", ["Shore", "A. Lee", label, "My life began here."])
        self.check_both_readers("Title Page", ["The Beginning", "For my parents."])

    def test_book_titles_names_and_imprints_are_still_preserved(self):
        self.check_both_readers("Title Page", ["The Beginning", "A. Lee"], "titlepage")
        self.check_both_readers("Title Page", ["Dedication", "A. Lee"], "titlepage", title="Dedication")
        self.check_both_readers("Title Page", ["Dedication", "For my parents."], title="Dedication")
        self.check_both_readers("Copyright", ["Copyright © 2026", "A. Lee", "ABC Press",
                                              "ISBN 978-1-234-56789-0", "All rights reserved."], "copyright")
        self.check_both_readers("版权页", ["山川出版社", "第一版", "版权所有。"], "copyright")
        self.check_both_readers("扉页", ["星空下", "林一 著", "山川出版社"], "titlepage")

    def test_publication_and_cataloguing_lines_are_not_headings(self):
        for lines in (["First published in 2020", "Reprinted 2021."],
                      ["First published 2020", "Reprinted 2021, 2022."],
                      ["First edition 2020", "Second edition 2021."],
                      ["Text copyright Rowan Lee", "Illustrations copyright A. Doe."],
                      ["Text © Rowan Lee 2020", "Illustrations © A. Doe."],
                      ["Library of Congress Cataloging-in-Publication Data", "Names: Lee, Rowan, author."],
                      ["Library of Congress Cataloging-in-Publication Data", "Title: The shore / Rowan Lee."],
                      ["Library of Congress Cataloging-in-Publication Data", "Title: Chapter One / A. Lee."],
                      ["www.shorepress.com", "For more information, visit our website."],
                      ["ISBN 978-1-234-56789-0", "www.example.com", "Visit our website."],
                      ["https://example.org/books", "Visit our website."]):
            self.check_both_readers("Copyright", lines, "copyright")
            self.check_both_readers("Copyright", lines + ["The Beginning", "I was born here."])
        for line in ("www.example.com", "First published in 2020", "Text copyright Rowan Lee"):
            self.check_both_readers("Copyright", [line, "My life began here."])

    def test_imprint_keywords_alone_cannot_hide_body_text(self):
        for lines in (["Reprinted 2021", "Reprinted stories begin here."],
                      ["Reprinted 2021", "Reprinted 2022 stories begin here."],
                      ["Reprinted 2021", "Names: For my parents."],
                      ["Library of Congress Cataloging-in-Publication Data", "Names: For my parents."],
                      ["Library of Congress Cataloging-in-Publication Data", "Title: A story begins."],
                      ["Library of Congress Cataloging-in-Publication Data", "Title: Shore / Rowan Lee. More text."],
                      ["www.shorepress.com", "Visit our website. My story begins here."]):
            self.check_both_readers("Copyright", lines)

    def test_only_a_confirmed_title_can_be_followed_by_a_genre_credit(self):
        for title, credit in (("Dedication", "A novel by Rowan Lee."), ("The Beginning", "A novel."),
                              ("Dedication", "a novel by rowan lee."), ("Dedication", "A novel by 林一."),
                              ("Dedication", "A novel by 林一。"), ("Dedication", "A novel by a. lee."),
                              ("Foreword", "A Novel by A. Lee.")):
            self.check_both_readers("Title Page", [title, credit], "titlepage", title=title)
            self.check_both_readers("Title Page", [title, credit], title="Different")
            self.check_both_readers("Title Page", [title, "For my parents."], title=title)
            self.check_both_readers("Title Page", [title, "A novel changed my life."], title=title)
            self.check_both_readers("Title Page", [title, credit, "For my parents."], title=title)
        self.check_both_readers("Title Page", ["The Beginning", "A novel.", "ABC Press", "1"],
                                "titlepage", title="The Beginning")
        for line in ("A novel by itself changed my life.", "A novel by the sea.",
                     "A novel by rowan lee. For my parents."):
            self.check_both_readers("Title Page", ["Dedication", line], title="Dedication")

    def test_preface_and_foreword_mentions_are_not_headings(self):
        for line in ("I read the book. Preface writers are rarely thanked.",
                     "Thanks to all. Foreword writers deserve credit too.",
                     "Thanks to all… Preface writers excluded.",
                     "We met in spring. Preface material was added later.",
                     "Thanks to my editor. Preface and notes were his idea.",
                     "Foreword writers helped me."):
            for heading in ("Preface", "Acknowledgments"):
                self.check_both_readers(heading, [line], heading.lower())
        for line in ("Thanks. Foreword by A. Lee.", "Done. Preface to the third edition.",
                     "Thanks. Preface. The story begins.", "Done. Foreword: A new life.",
                     "Thanks. Preface The boy looked up."):
            self.check_both_readers("Acknowledgments", [line])

    def test_short_chinese_heading_and_numbered_chapters_after_pauses(self):
        for line in ("感谢。序。故事开始了。", "One winter night; Chapter One begins.",
                     "One winter night: Chapter One begins.", "Done: Chapter IV The story.",
                     "Thanks; Chapter 12 begins.", "写完了：第一章男孩抬头。", "谢谢；第２章来了。"):
            self.check_both_readers("Preface", [line])
            self.check_both_readers("Acknowledgments", [line])
        for line in ("感谢。序列已经准备好了。", "感谢。序号见附表。", "分工如下：第一位校对。",
                     "I have a question: where is the light?", "We agreed; chapter titles were helpful.",
                     "We met at 12:30; she brought notes."):
            self.check_both_readers("Preface", [line], "preface")

    def test_ellipses_and_joined_forewords_cannot_hide_a_section(self):
        for line in ("很久以前…第一章男孩抬头。", "很久以前……第一章男孩抬头。",
                     "One winter night… The Beginning The boy looked up.",
                     "One winter night. Foreword by A. Lee.", "Done…” Foreword by Jane.",
                     "The end... Chapter II begins."):
            for heading in ("Preface", "Acknowledgments"):
                self.check_both_readers(heading, [line])
        self.check_both_readers("Preface", ["I paused… then continued."], "preface")
        self.check_both_readers("前言", ["我想了想……接着说。"], "preface")

    def test_a_note_on_the_text_is_a_boundary_even_without_following_prose(self):
        for lines in (["A Note on the Text"], ["A Note on the Text", "Edited by A. Lee."],
                      ["All rights reserved. A Note on the Text"], ["A NOTE ON THE TEXT", "Our sources"]):
            self.check_both_readers("Copyright", ["ISBN 978-1-234-56789-0"] + lines)
        self.check_both_readers("Title Page", ["A Note on the Text", "Rowan Lee"],
                                "titlepage", title="A Note on the Text")

    def test_run_in_headings_are_checked_at_each_sentence_boundary(self):
        for line in ("很久以前。第一章男孩抬头。", "感谢所有帮助过我的人。第一章 故事开始了，男孩抬头。",
                     "很久以前。序幕故事开始了。", "写在前面。 序幕故事开始了。", "序写完了！第一章故事开始。",
                     "One winter night. The Beginning The boy looked up.",
                     "One winter night. Introduction begins here.", "One day! Chapter One begins.",
                     "Is this the end?  Chapter 1 begins.", "First. Second. Chapter 3 begins.",
                     "The end.” Chapter One begins.", "结束。”第一章故事开始。"):
            for heading in ("Preface", "Acknowledgments"):
                self.check_both_readers(heading, [line])

    def test_ordinary_sentences_and_decimals_do_not_start_a_chapter(self):
        for line in ("We used version 3.2. It worked.", "I thank A. Lee. She was patient.",
                     "He asked, “Why?” I explained.", "这里是前言。 这是另一句话。",
                     "This is my story. Part of it was written in spring."):
            self.check_both_readers("Preface", [line], "preface")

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

    def test_title_folio_is_ignored_only_for_comparison(self):
        chapter = '<h2>Chapter 1</h2><p>One.</p>'
        title = '<p id="page_1">The Shore</p><p>Lee</p>'
        numbered = title + '<p><span>1</span></p>'
        self.assertEqual(selected(numbered + chapter, title="The Shore", creator="Lee"),
                         [("titlepage", numbered)])
        for extra in ('<p>12a</p>', '<p>2</p><p>3</p>', '<p>Volume 2</p>'):
            self.assertFalse(selected(title + extra + chapter, title="The Shore", creator="Lee"))
        self.assertFalse(selected('<h2>Title Page</h2><p>1</p>' + chapter))

    def test_spaced_leaders_match_only_in_pdf_and_do_not_rewrite_the_source(self):
        for leader, valid in ((". . . .", True), (".  .  .", True), (". .", False), (".", False),
                              (" ", False), ("3.", False)):
            with self.subTest(leader=leader):
                lines = [f"{key} {leader} {i}" for i, key in enumerate(("One", "Two", "Three"), 5)]
                toc = "<h2>Contents</h2>" + "".join(f"<p>{line}</p>" for line in lines)
                self.assertEqual(selected(toc + "<h2>One</h2><p>Story.</p>"), [("contents", toc)] if valid else [])
                printed = "# Contents\n\n" + "\n".join(lines) + "\n\n"
                text = printed + "# One\n\nStory."
                self.assertEqual(parsed(text), [("contents", printed)] if valid else [])
                self.assertFalse(markdown_sections.regions(text, CATEGORIES))

    def test_calibre_can_join_three_dot_leaders_on_one_line(self):
        line = "Chapter 1 . . . . 2 Chapter 2 . . . . 3 Chapter 3 . . . . 4"
        for entries, valid in ((line, True), (line + " Some prose.", False),
                               (". . . 2 . . . 3 . . . 4", False),
                               (line.replace(" . . . . 4", " 4"), False)):
            toc = f"<h2>Contents</h2><p>{entries}</p>"
            self.assertEqual(selected(toc + "<h2>One</h2>"), [("contents", toc)] if valid else [])
            md = "# Contents\n\n" + entries + "\n\n"
            self.assertEqual(parsed(md + "# One"), [("contents", md)] if valid else [])

    def test_leader_split_does_not_cut_a_page_range_or_link(self):
        index = '<h2>Index</h2><p>River . . . . 12 - 14</p>'
        self.assertEqual(selected('<h2>Chapter I</h2><p>Story.</p>' + index), [("index", index)])
        toc = "# Contents\n\n[One ... 1 entry](#a)\n[Two](#b)\n[Three](#c)\n\n"
        main = "# One {#a}\n\n# Two {#b}\n\n# Three {#c}"
        self.assertEqual(parsed(toc + main), [("contents", toc)])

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

    def test_plain_heading_in_a_preserved_section_keeps_the_body_in_the_queue(self):
        for first, embedded in (("Copyright", "Preface"), ("扉页", "引言"), ("Preface", "Contents"),
                                ("前言", "第一回"), ("Title Page", "Prologue"), ("版权页", "Part One"),
                                ("Preface", "I"), ("Preface", "The Beginning"), ("前言", "楔子"),
                                ("Preface", "Introduction"), ("Preface", "A strange journey")):
            with self.subTest(first=first, embedded=embedded):
                html = (f'<p id="page_1">{first}</p><p>Opening.</p><p>{embedded}</p>'
                        '<p>Body.</p><h2 id="calibre_link-9">Chapter 2</h2>')
                self.assertFalse(selected(html))
                self.assertFalse(parsed(f"# {first}\n\nOpening.\n\n{embedded}\n\nBody.\n\n# Chapter 2"))

    def test_reflow_splits_a_title_or_joins_it_to_an_adjacent_sentence(self):
        for parts in (("One winter night.The Beginning", "At dawn the story began."),
                      ("One winter night.I", "At dawn the story began."),
                      ("One winter night.", "The Beginning At dawn the story began."),
                      ("One winter night.", "I At dawn the story began."),
                      ("One winter night.The Beginning At dawn the story began.",),
                      ("One winter night.", "The", "Beginning", "At dawn the story began."),
                      ("One winter night.", "Introduction This is the first chapter."),
                      ("很久以前。", "导论男孩抬头望着高桥。"),
                      ("很久以前。正文男孩抬头望着高桥。",),
                      ("作者的话。", "後記他們又回到了故鄉。"),
                      ("One winter night.", "第一回 顾客到来。")):
            with self.subTest(parts=parts):
                self.assertFalse(selected('<h2>Preface</h2>' + ''.join(f'<p>{p}</p>' for p in parts)
                                          + '<h2>Chapter 2</h2>'))
                self.assertFalse(parsed("# Preface\n\n" + "\n\n".join(parts) + "\n\n# Chapter 2"))
        self.assertFalse(selected('<p id="page_1"><b>Preface</b> One winter night.The Beginning</p>'
                                  '<p>Body.</p><h2>Chapter 2</h2>'))
        self.assertFalse(selected('<h2>Preface</h2><p>Opening.</p><p><i>The</i></p>'
                                  '<p><i>Beginning</i></p><p>Body.</p><h2>Chapter 2</h2>'))

    def test_end_of_book_acknowledgments_do_not_swallow_an_afterword(self):
        for end in ("Afterword", "About the Author", "后记", "作者簡介"):
            self.assertFalse(selected('<h2>Chapter 1</h2><p>One.</p><h2>Acknowledgments</h2>'
                                      f'<p>Thanks.</p><p>{end}</p><p>Body.</p>'))
            self.assertFalse(parsed(f"# Chapter 1\n\nOne.\n\n# Acknowledgments\n\nThanks.\n\n{end}\n\nBody."))

    def test_page_boundary_cannot_leave_half_a_sentence_untranslated(self):
        for line in ("Written in the", "前言还没有写完，", "The river ran through " * 9):
            for boundary in ('<p id="page_2">next page.</p>', '<div></div><p>next page.</p>'):
                with self.subTest(line=line, boundary=boundary):
                    section = f'<p id="page_1">Preface</p><p>{line}</p><p>1</p>'
                    self.assertFalse(selected(section + boundary + "<h2>Next</h2>"))
        for line in ("I wrote this in winter.", "He asked, “Why?”", "他说：“谢谢。”", "On page 3.2 we begin."):
            with self.subTest(line=line):
                part = f'<p id="page_1">Preface</p><p>{line}</p><p>1</p>'
                self.assertEqual(selected(part + '<p id="page_2">Next</p>'), [("preface", part)])
                text = f"Preface\n=======\n\n{line}\n\n"
                self.assertEqual(parsed(text + "# Chapter 1"), [("preface", text)])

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
