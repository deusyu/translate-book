import process_guard  # noqa: F401  first, so it guards every process the tests below start
import base64
import html
import json
import stat
import sys
import tempfile
import unittest
from io import BytesIO
from pathlib import Path
from unittest import mock

from compat import enter_context
from test_figure_text import png, sha256

import comic
import comic_layout


IMAGE = png(80, 60)
PAGE = dict(source_name="page.png", width=80, height=60, sha256=sha256(IMAGE))
EMPTY = dict(sha256=PAGE["sha256"], blocks=[], translations=[], boxes=[])
FIRST = [1, 12, 10, 28, 34, 12]
SECOND = [2, 40, 10, 56, 34, 12]


def sidecar(**changes):
    data = dict(EMPTY, blocks=["Yes", "Yes"], translations=["对", "是"], boxes=[FIRST, SECOND])
    data.update(changes)
    return data


class DialogueTests(unittest.TestCase):
    def test_blank_page_requires_explicit_recognition(self):
        self.assertEqual(comic.dialogue(EMPTY, PAGE)["entries"], [])
        for field in EMPTY:
            incomplete = EMPTY.copy()
            del incomplete[field]
            with self.subTest(field=field), self.assertRaises(ValueError):
                comic.dialogue(incomplete, PAGE)

    def test_repeated_and_unlocated_lines_keep_reading_order(self):
        columns = [[1, 24, 10, 34, 35, 10], [1, 10, 10, 20, 35, 10]]
        data = sidecar(boxes=columns, vertical=[1], bubbles=[1], keep=[2])
        a, b = comic.dialogue(data, PAGE)["entries"]
        self.assertEqual([a["source"], b["source"]], ["Yes", "Yes"])
        self.assertEqual([a["translation"], b["translation"]], ["对", "是"])
        self.assertEqual(a["boxes"], [box[1:] for box in columns])
        self.assertTrue(a["vertical"] and a["bubble"] and not a["keep"])
        self.assertEqual(b["boxes"], [])
        self.assertTrue(b["keep"] and not b["vertical"] and not b["bubble"])

    def test_reject_stale_or_malformed_recognition(self):
        for change in (dict(sha256="0"*64), dict(unknown=True), dict(blocks="Yes"),
                       dict(translations=["对"]), dict(translations=[" ", "是"]),
                       dict(credit="bad\0text"), dict(unreadable=[4]), dict(title="a"*4001),
                       dict(vertical=[True]), dict(keep=[0]), dict(bubbles=[3]),
                       dict(boxes=[FIRST]*513)):
            with self.subTest(field=next(iter(change))), self.assertRaises(ValueError):
                comic.dialogue(sidecar(**change), PAGE)

    def test_boxes_require_six_integers_inside_page(self):
        for box in (FIRST[:-1], [True, *FIRST[1:]], [1, 1.0, 2, 10, 15, 8],
                    [3, 1, 2, 10, 15, 8], [1, -1, 2, 10, 15, 8], [1, 5, 2, 5, 15, 8],
                    [1, 1, 2, 81, 15, 8], [1, 1, 2, 10, 61, 8], [1, 1, 2, 10, 15, 14]):
            with self.subTest(box=box), self.assertRaises(ValueError):
                comic.dialogue(sidecar(boxes=[box]), PAGE)


class OutlineTests(unittest.TestCase):
    def test_skip_non_bubbles_and_missing_locations_before_decoding(self):
        entries = comic.dialogue(sidecar(boxes=[FIRST], bubbles=[2]), PAGE)["entries"]
        with mock.patch.object(comic_layout, "_raster", side_effect=AssertionError):
            self.assertEqual(comic_layout.balloon_outlines(IMAGE, entries), {})

    def test_trace_one_balloon_for_two_columns_but_never_highlight_a_shared_or_open_one(self):
        with mock.patch.dict(sys.modules, {"numpy": None}):
            try:
                from PIL import Image, ImageDraw
            except ImportError:
                self.skipTest("Pillow is not installed")
            sheet = Image.new("L", (150, 125), 255)
            draw = ImageDraw.Draw(sheet)
            draw.ellipse((62, 2, 149, 112), outline=0, width=2)
            draw.rectangle((117, 34, 121, 82), fill=0)
            draw.rectangle((90, 32, 94, 79), fill=0)
            line = dict(bubble=True, boxes=[[112, 30, 126, 86, 14], [84, 29, 98, 85, 14]])
            peer = dict(bubble=False, boxes=[[93, 40, 105, 76, 12]])

            def outlines(entries):
                stream = BytesIO()
                sheet.save(stream, format="PNG")
                return comic_layout.balloon_outlines(stream.getvalue(), entries)

            path = outlines([dict(peer, boxes=[]), line])[1]
            self.assertLessEqual(len(path), 128)
            # Follow the ellipse itself, including its right edge at the page boundary.
            for x, y in path:
                self.assertAlmostEqual(((x-106)/42)**2 + ((y-57)/54)**2, 1, delta=.12)
            self.assertEqual(outlines([line, peer]), {})
            draw.rectangle((59, 47, 72, 69), fill=255)
            self.assertEqual(outlines([line]), {})

    def test_open_balloon_does_not_turn_the_surrounding_panel_into_a_tap_target(self):
        enter_context(self, mock.patch.dict(sys.modules, {"numpy": None}))
        try:
            from PIL import Image, ImageDraw
        except ImportError:
            self.skipTest("Pillow is not installed")
        sheet = Image.new("L", (500, 340), 255)
        draw = ImageDraw.Draw(sheet)
        draw.rectangle((10, 10, 345, 280), outline=0, width=2)
        draw.ellipse((40, 25, 290, 240), outline=0, width=2)
        for y in (65, 110, 155):
            for x in (90, 125, 160, 195):
                draw.rectangle((x, y, x+28, y+31), outline=0, width=3)
        line = dict(bubble=True, boxes=[[90, 65, 224, 187, 35]])

        def outlines(page):
            stream = BytesIO()
            page.save(stream, format="PNG")
            return comic_layout.balloon_outlines(stream.getvalue(), [line])

        self.assertLessEqual(max(x for x, y in outlines(sheet)[0]), 290)
        # The upward search can encounter either an open arc or the panel first.
        for gap in ((30, 90, 60, 170), (120, 20, 210, 50)):
            with self.subTest(gap=gap):
                opened = sheet.copy()
                ImageDraw.Draw(opened).rectangle(gap, fill=255)
                self.assertFalse(outlines(opened))

    def test_excessive_windows_are_rejected_before_cropping(self):
        raster = mock.MagicMock(mode="L", width=9000, height=9000)
        raster.__enter__.return_value = raster
        entry = dict(bubble=True, boxes=[[1, 1, 4000, 5000, 60]])
        with mock.patch.object(comic_layout, "_raster", return_value=raster):
            self.assertEqual(comic_layout.balloon_outlines(IMAGE, [entry]), {})
        raster.crop.assert_not_called()


class LayoutTests(unittest.TestCase):
    def setUp(self):
        # Test the margins even without Pillow. The build tests decode actual PNGs.
        self.ink = {(x, y) for x in (17, 20, 45, 48) for y in range(14, 30)}
        self.paper = (255, 255, 255)
        image = mock.MagicMock(mode="RGB", size=(80, 60))
        image.__enter__.return_value = image
        enter_context(self, mock.patch.object(comic_layout, "_raster", return_value=image))
        enter_context(self, mock.patch.object(comic_layout, "_read_pixels", return_value=self.pixel))
        self.entries = comic.dialogue(sidecar(bubbles=[1, 2], vertical=[1]), PAGE)["entries"]

    def pixel(self, x, y):
        return (0, 0, 0) if (x, y) in self.ink else self.paper

    def test_vertical_only_for_cjk_and_no_overlay_for_keep_or_unchanged(self):
        a, b = self.entries
        self.assertTrue(comic_layout.layout(IMAGE, [a], "zh-TW")[0]["vertical"])
        self.assertFalse(comic_layout.layout(IMAGE, [a], "fr")[0]["vertical"])
        self.assertEqual(comic_layout.layout(IMAGE, [dict(a, keep=True)], "zh"), {})
        self.assertEqual(comic_layout.layout(IMAGE, [dict(b, translation=b["source"])], "zh"), {})

    def test_light_grey_scan_keeps_dark_ink(self):
        self.paper = (200, 200, 200)
        self.assertTrue(comic_layout.layout(IMAGE, self.entries[:1], "zh")[0]["light"])

    def test_expansion_includes_corner_punctuation_but_stops_before_frame(self):
        a = [self.entries[0]]
        self.ink.update((8, y) for y in range(60))
        self.ink.add((12, 10))
        left, top, _, _ = comic_layout.layout(IMAGE, a, "zh")[0]["rect"]
        self.assertTrue(8 < left < 12)
        self.assertLess(top, 10)

    def test_no_overlay_on_blank_paper_or_when_ink_crosses_every_possible_edge(self):
        a = [self.entries[0]]
        self.ink.clear()
        self.assertEqual(comic_layout.layout(IMAGE, a, "zh"), {})
        self.ink.update((x, 20) for x in range(80))
        self.assertEqual(comic_layout.layout(IMAGE, a, "zh"), {})

    def test_isolated_tail_mostly_outside_the_bubble_remains_visible(self):
        self.ink.update((x, 25) for x in range(26, 37))
        region = comic_layout.layout(IMAGE, [self.entries[0]], "zh")[0]
        self.assertLessEqual(region["rect"][2], 26)
        self.assertFalse(region["patches"])

    def test_rounded_corner_is_not_part_of_the_translation(self):
        self.ink.update((17, y) for y in range(11, 33))
        self.ink.update((x, 15) for x in range(17, 28))
        self.ink.update((x, 31) for x in range(25, 38))
        region = comic_layout.layout(IMAGE, [self.entries[0]], "zh")[0]
        self.assertTrue(region["patches"])
        for l, t, r, b in [region["rect"]] + region["patches"]:
            self.assertFalse(t <= 31 < b and r > 25)

    def test_glyph_touching_the_outline_keeps_the_original(self):
        # The outline passes beside the letters and may cut a corner of the box.
        self.ink.update((30, y) for y in range(60))
        self.ink.update((x, 32) for x in range(26, 40))
        a = [self.entries[0]]
        self.assertIn(0, comic_layout.layout(IMAGE, a, "zh"))
        # A stroke joined to it has the balloon's paper on both sides.
        self.ink.update((24, y) for y in range(16, 24))
        self.assertIn(0, comic_layout.layout(IMAGE, a, "zh"))
        self.ink.update((x, 20) for x in range(24, 30))
        self.assertEqual(comic_layout.layout(IMAGE, a, "zh"), {})

    def test_small_balloon_inside_the_box_is_never_covered(self):
        a = [self.entries[0]]
        self.ink = {(x, y) for x in (18, 21) for y in range(16, 28)}
        outline = {(x, y) for x in range(13, 27) for y in range(11, 33) if x in (13, 26) or y in (11, 32)}
        self.ink |= outline
        for joined in (False, True):
            if joined:
                self.ink.update((x, 20) for x in range(21, 26))
            with self.subTest(joined=joined):
                for plan in comic_layout.layout(IMAGE, a, "zh").values():
                    for l, t, r, b in [plan["rect"]] + plan["patches"]:
                        self.assertFalse(any(l <= x < r and t <= y < b for x, y in outline))
        # A closed glyph is no larger than the type size.
        self.ink = {(x, y) for x in range(14, 25) for y in range(16, 27) if x in (14, 24) or y in (16, 26)}
        self.assertIn(0, comic_layout.layout(IMAGE, a, "zh"))

    def test_line_in_an_empty_corner_is_not_a_glyph(self):
        entry = dict(self.entries[0], boxes=[[12, 10, 42, 50, 12]])
        self.ink = {(x, y) for x in (17, 20, 23) for y in range(14, 30)}
        self.ink.update((x, 44) for x in range(35, 60))
        self.assertIn(0, comic_layout.layout(IMAGE, [entry], "zh"))

    def test_last_glyph_touching_the_outline(self):
        # A whole character after a space, or just the thin final 一 in 日本一.
        spaced = {(20, y) for y in range(42, 50)} | {(x, 42) for x in range(16, 25)}
        thin = {(x, 49) for x in range(14, 26)}
        for end, last in ((30, spaced), (44, thin)):
            first = {(x, y) for x in (16, 20, 24) for y in range(10, end)}
            for vertical in (True, False):
                box = [14, 10, 26, 50, 12] if vertical else [10, 14, 50, 26, 12]
                entry = dict(self.entries[0], vertical=vertical, boxes=[box])
                self.ink = first | last | {(x, 51) for x in range(60)}
                if not vertical:
                    self.ink = {(y, x) for x, y in self.ink}
                with self.subTest(vertical=vertical, spaced=last == spaced):
                    self.assertIn(0, comic_layout.layout(IMAGE, [entry], "zh"))
                    self.ink.update((x, 50) if vertical else (50, x) for x in range(60))
                    self.assertEqual(comic_layout.layout(IMAGE, [entry], "zh"), {})

    def test_16_bit_greys_keep_the_paper_colour(self):
        for mode in ("I;16", "I"):
            image = mock.MagicMock(mode=mode, size=(80, 60))
            image.__enter__.return_value = image
            image.load.return_value.__getitem__.side_effect = lambda at: 0 if at in self.ink else 0xC8C8
            with self.subTest(mode=mode), mock.patch.object(comic_layout, "_raster", return_value=image):
                self.assertEqual(comic_layout.layout(IMAGE, self.entries[:1], "zh")[0]["bg"], "#c8c8c8")
            image.convert.assert_not_called()

    def test_no_overlap_with_kept_text_or_another_expanded_margin(self):
        a, b = self.entries
        both = comic_layout.layout(IMAGE, [a, b], "zh")
        self.assertLessEqual(both[0]["rect"][2], both[1]["rect"][0])
        neighbour = dict(b, keep=True, boxes=[[30, 16, 38, 28, 8]])
        self.assertLessEqual(comic_layout.layout(IMAGE, [a, neighbour], "zh")[0]["rect"][2], 30)
        self.assertEqual(comic_layout.layout(IMAGE, [a, dict(a, keep=True)], "zh"), {})


def write(path, obj):
    path.write_text(json.dumps(obj), encoding="utf-8")


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def identity(data):
    return dict(size=len(data), sha256=sha256(data))


class ComicTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(enter_context(self, tempfile.TemporaryDirectory()))
        self.source = self.root / "Pages 1.5"
        self.source.mkdir()
        (self.source / "1.png").write_bytes(IMAGE)
        self.request = dict(input=str(self.source), temp_root=str(self.root), target_lang="zh_TW")

    def prepare(self):
        # Some Pillow versions import NumPy for typing, which would load ctypes.
        enter_context(self, mock.patch.dict(sys.modules, {"numpy": None}))
        try:
            from PIL import Image  # noqa: F401
        except ImportError:
            self.skipTest("Pillow is not installed")
        plan = comic.prepare(self.request)
        self.work = Path(plan.pop("temp_dir"))
        self.manifest = self.work / "comic.json"
        self.dialogue = self.work / "dialogue/0001.json"
        self.book = self.work / "book.html"
        self.assertEqual(plan, read(self.manifest))
        return plan

    def test_prepare_invalid_request_or_missing_pillow_leaves_no_work(self):
        for change in (dict(unknown=True), dict(target_lang="!"), dict(temp_root=str(self.source))):
            with self.subTest(change=change), self.assertRaises(ValueError):
                comic.prepare(dict(self.request, **change))
        with mock.patch.dict(sys.modules, {"PIL": None}), self.assertRaisesRegex(ValueError, "Pillow"):
            comic.prepare(self.request)
        self.assertEqual(list(self.root.iterdir()), [self.source])

    def test_folder_names_keep_their_dots_and_files_lose_their_extension(self):
        for source, title, folder in ((self.source, "Pages 1.5", "Pages_1.5_comic_temp"),
                                      (self.source / "1.png", "1", "1_comic_temp")):
            with self.subTest(title=title), mock.patch.object(comic.comic_input, "prepare", return_value=[]):
                plan = comic.prepare(dict(self.request, input=str(source)))
            self.assertEqual((plan["title"], Path(plan["temp_dir"]).name), (title, folder))

    def test_book_is_as_readable_as_any_new_file(self):
        with mock.patch.object(comic.comic_input, "image_size", return_value=(80, 60)), \
                mock.patch.object(comic, "render", side_effect=lambda title, target, pages, inline: str(list(pages))):
            work = Path(comic.prepare(self.request)["temp_dir"])
            write(work / "dialogue/0001.json", EMPTY)
            reader = Path(comic.build(work)["reader"])
        expected = stat.S_IMODE((work / "dialogue/0001.json").stat().st_mode)
        for path in (work / "book.html", reader):
            self.assertEqual(stat.S_IMODE(path.stat().st_mode), expected)
        self.assertEqual({path.name for path in work.iterdir()},
                         {"book.html", "build_outputs.json", "comic.json", "dialogue", "images"})

    def test_prepare_never_reuses_a_previous_work_directory(self):
        plan = self.prepare()
        self.assertEqual((plan["version"], plan["target_lang"]), (1, "zh-TW"))
        self.assertEqual(plan["pages"], [dict(PAGE, source_name="1.png", file="images/0001.png",
                                              sidecar="dialogue/0001.json")])
        write(self.dialogue, EMPTY)
        other = Path(comic.prepare(self.request)["temp_dir"])
        self.assertNotEqual(self.work, other)
        self.assertFalse((other / "dialogue/0001.json").exists())
        self.assertEqual(read(self.dialogue), EMPTY)

    def test_build_rejects_wrong_manifest_version_paths_and_dimensions(self):
        plan = self.prepare()
        write(self.dialogue, sidecar())
        for version in (2, True, 1.0):
            write(self.manifest, dict(plan, version=version))
            with self.subTest(version=version), self.assertRaisesRegex(ValueError, "manifest"):
                comic.build(self.work)
        for change in (dict(file="../1.png"), dict(sidecar="dialogue/0002.json"),
                       dict(width="80"), dict(height=59)):
            write(self.manifest, dict(plan, pages=[dict(plan["pages"][0], **change)]))
            with self.subTest(change=change), self.assertRaisesRegex(ValueError, "paths|dimensions"):
                comic.build(self.work)
        self.assertFalse(self.book.exists())

    def test_build_requires_each_sidecar_and_checks_last_page_hash_before_writing(self):
        (self.source / "2.png").write_bytes(IMAGE)
        self.prepare()
        write(self.dialogue, sidecar())
        last = self.work / "dialogue/0002.json"
        with self.assertRaisesRegex(ValueError, "0002.json"):
            comic.build(self.work)
        last.write_text('{"blocks":[],"blocks":[]}', encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "more than once"):
            comic.build(self.work)
        write(last, EMPTY)
        (self.work / "images/0002.png").write_bytes(png(80, 60, salt=b"edited"))
        with self.assertRaisesRegex(ValueError, "Image changed"):
            comic.build(self.work)
        self.assertFalse(self.book.exists())
        self.assertFalse((self.work / "build_outputs.json").exists())

    def test_build_escapes_text_and_exports_blank_and_recognized_pages(self):
        (self.source / "2.png").write_bytes(IMAGE)
        plan = self.prepare()
        write(self.manifest, dict(plan, title="Book <one>"))
        write(self.dialogue, sidecar(title='Page "A" <x>', credit="A & B", unreadable=["<blur>"],
                                      blocks=["<b>Yes</b>"]*2, translations=["$title$ <i>", "是"],
                                      boxes=[FIRST], keep=[1]))
        write(self.work / "dialogue/0002.json", EMPTY)
        result = comic.build(self.work)
        self.assertEqual((result["pages"], result["entries"]), (2, 2))
        reader = Path(result["reader"])
        self.assertEqual(reader.read_bytes(), self.book.read_bytes())
        output = reader.read_text(encoding="utf-8")
        for text in ("Book <one>", 'Page "A" <x>', "A & B", "<blur>", "$title$ <i>"):
            self.assertIn(html.escape(text), output)
            self.assertNotIn(text, output)
        self.assertEqual(output.count("&lt;b&gt;Yes&lt;/b&gt;"), 2)
        self.assertNotIn("<b>Yes</b>", output)
        self.assertEqual(output.count("data:image/png;base64," + base64.b64encode(IMAGE).decode()), 2)
        files = {"book.html": identity(self.book.read_bytes())}
        self.assertEqual(read(self.work / "build_outputs.json")["files"], files)
        self.assertEqual(read(reader.parent / "build_outputs.json"), dict(version=1, files=files, assets={}))

    def test_external_images_are_recorded_and_edited_books_never_overwritten(self):
        self.prepare()
        write(self.dialogue, EMPTY)
        self.book.write_bytes(b"untracked")
        with self.assertRaisesRegex(ValueError, "book.html"):
            comic.build(self.work)
        self.assertEqual(self.book.read_bytes(), b"untracked")
        self.book.unlink()
        with mock.patch.object(comic, "DOWNLOAD_BUDGET", 0):
            reader = Path(comic.build(self.work)["reader"])
        asset = "images/0001.png"
        self.assertIn(asset, reader.read_text(encoding="utf-8"))
        self.assertEqual((reader.parent / asset).read_bytes(), IMAGE)
        self.assertEqual(read(reader.parent / "build_outputs.json")["assets"], {asset: identity(IMAGE)})
        reader.write_bytes(b"edited export")
        self.assertNotEqual(Path(comic.build(self.work)["reader"]), reader)
        self.assertEqual(reader.read_bytes(), b"edited export")
        self.book.write_bytes(b"edited original")
        with self.assertRaisesRegex(ValueError, "book.html"):
            comic.build(self.work)
        self.assertEqual(self.book.read_bytes(), b"edited original")


if __name__ == "__main__":
    unittest.main()
