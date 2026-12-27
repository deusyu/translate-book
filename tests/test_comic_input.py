import process_guard  # noqa: F401  first, so it guards every process the tests below start
import hashlib
import io
import os
import stat
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest import mock

from compat import enter_context
from test_figure_text import png

import comic_input


class ComicInputTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(enter_context(self, tempfile.TemporaryDirectory()))
        self.folder = self.root / "book"
        self.folder.mkdir()
        self.cbz = self.root / "book.CBZ"
        self.data = png(5, 7)

    def prepare(self, source):
        self.dest = Path(tempfile.mkdtemp(dir=self.root))
        return comic_input.prepare(source, self.dest)

    def archive(self, entries):
        with zipfile.ZipFile(self.cbz, "w", zipfile.ZIP_DEFLATED) as book:
            for name, data in entries:
                book.writestr(name, data)
        return self.cbz

    def test_missing_pillow(self):
        with mock.patch.dict(sys.modules, {"PIL": None}), self.assertRaisesRegex(ValueError, "Pillow"):
            comic_input.image_size(self.data, ".png")

    def test_no_silent_loss_of_pages(self):
        with self.assertRaisesRegex(ValueError, "No comic pages"):
            self.prepare(self.folder)
        for name in ["page.gif", "page.avif", "chapter.cbz", "unknown"]:
            with self.subTest(name=name), self.assertRaisesRegex(ValueError, "Unsupported"):
                self.prepare(self.archive([("1.png", self.data), (name, b"?")]))

    def test_parent_alias_of_explicit_image_is_allowed(self):
        self.pillow()
        alias = self.root / 'tmp'
        alias.symlink_to(self.folder, target_is_directory=True)
        (self.folder / 'test.png').write_bytes(self.data)
        self.assertEqual(self.prepare(alias / 'test.png')[0]['source_name'], 'test.png')

    def test_non_regular_inputs(self):
        target = self.root / "original.png"
        target.write_bytes(self.data)
        link = self.folder / "1.png"
        link.symlink_to(target)
        for source in [link, self.folder]:
            with self.assertRaisesRegex(ValueError, "(?i)symlink"):
                self.prepare(source)
        link.unlink()
        link.symlink_to(self.root)
        with self.assertRaisesRegex(ValueError, "Symlink"):
            self.prepare(self.folder)
        link.unlink()
        os.mkfifo(link)
        with self.assertRaisesRegex(ValueError, "special file"):
            self.prepare(self.folder)

    def test_unsafe_cbz_paths_duplicates_and_symlinks(self):
        link = zipfile.ZipInfo("link.png")
        link.external_attr = (stat.S_IFLNK | 0o777) << 16
        for name in ["../out.png", "/a.png", "a/./b.png", "a//b.png", r"a\b.png", "C:/a.png", link]:
            with self.subTest(name=name), self.assertRaisesRegex(ValueError, "Unsafe"):
                self.prepare(self.archive([(name, b"?")]))
        for first, second in [("P.png", "p.PNG"), ("é.png", "e\u0301.png")]:
            with self.assertRaisesRegex(ValueError, "Duplicate"):
                self.prepare(self.archive([(first, b"?"), (second, b"?")]))
        with self.assertWarns(UserWarning):
            self.archive([("a.png", b"?"), ("a.png", b"?")])
        with self.assertRaisesRegex(ValueError, "Duplicate"):
            self.prepare(self.cbz)
        self.assertFalse((self.root / "out.png").exists())

    def test_corrupt_cbz(self):
        self.cbz.write_bytes(b"invalid")
        with self.assertRaisesRegex(ValueError, "CBZ"):
            self.prepare(self.cbz)
        with zipfile.ZipFile(self.cbz, "w") as book:
            book.writestr("1.png", self.data)
        self.cbz.write_bytes(self.cbz.read_bytes().replace(self.data, b"x" * len(self.data)))
        with self.assertRaisesRegex(ValueError, "CBZ"):
            self.prepare(self.cbz)

    def test_reject_oversize_before_decoding(self):
        entries = [("1.png", b"x" * 8192), ("2.png", b"x" * 8192)]
        self.archive(entries)
        for name, data in entries:
            (self.folder / name).write_bytes(data)
        for limit, value in [("MAX_ENTRIES", 1), ("MAX_BYTES", 8191), ("MAX_TOTAL_BYTES", 16383)]:
            for source in (self.folder, self.cbz):
                with self.subTest(limit=limit, source=source), mock.patch.object(comic_input, limit, value), \
                        mock.patch.object(comic_input, "image_size", side_effect=AssertionError):
                    with self.assertRaisesRegex(ValueError, "exceeds"):
                        self.prepare(source)
        with mock.patch.object(comic_input, "_MAX_INDEX_BYTES", 80):
            with self.assertRaisesRegex(ValueError, "central directory"):
                self.prepare(self.cbz)

    def pillow(self):
        # Older Pillow imports NumPy for typing, which would load ctypes.
        enter_context(self, mock.patch.dict(sys.modules, {"numpy": None}))
        try:
            from PIL import Image
        except ImportError:
            self.skipTest("Pillow is not installed")
        return Image

    def test_directory_and_cbz_have_identical_natural_order_and_bytes(self):
        self.pillow()
        names = ["卷2/p1.png", "卷2/P2.PNG", "卷2/p10.png", "卷10/p1.png"]
        entries = [(name, self.data) for name in reversed(names)]
        metadata = [(".DS_Store", b"?"), ("ComicInfo.xml", b"?"), ("__MACOSX/._page.png", b"?")]
        for name, data in entries + metadata:
            path = self.folder / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data)
        self.archive([("卷2/", b"")] + entries + metadata)
        for source in [self.folder, self.cbz]:
            pages = self.prepare(source)
            self.assertEqual([page["source_name"] for page in pages], names)
            for index, page in enumerate(pages, 1):
                expected = f"images/{index:04d}.png"
                self.assertEqual(page, dict(source_name=names[index-1], file=expected, width=5, height=7,
                                            sha256=hashlib.sha256(self.data).hexdigest()))
                self.assertEqual((self.dest / expected).read_bytes(), self.data)

    def test_single_images(self):
        image = self.pillow().new("RGB", (5, 7))
        from PIL import features
        for ext in ["jpg", "JPEG"] + (["webp"] if features.check("webp") else []):
            source = self.root / f"page.{ext}"
            image.save(source)
            page, = self.prepare(source)
            self.assertEqual(page["file"], "images/0001." + ext.lower())
            self.assertEqual((page["width"], page["height"]), (5, 7))
            self.assertEqual((self.dest / page["file"]).read_bytes(), source.read_bytes())

    def test_mismatched_damaged_and_oversized_images(self):
        self.pillow()
        for data, suffix in [(self.data, ".jpg"), (self.data[:-1], ".png"), (b"?", ".jpg")]:
            with self.assertRaises(ValueError):
                comic_input.image_size(data, suffix)
        with mock.patch.object(comic_input, "MAX_PIXELS", 34), self.assertRaisesRegex(ValueError, "pixels"):
            comic_input.image_size(self.data, ".png")
        with mock.patch.object(comic_input, "MAX_TOTAL_PIXELS", 69):
            with self.assertRaisesRegex(ValueError, "total pixels"):
                self.prepare(self.archive([("1.png", self.data), ("2.png", self.data)]))

    def test_orientation_and_animation_cannot_shift_overlays(self):
        image = self.pillow()
        page = image.new("RGB", (5, 7))
        exif = page.getexif()
        for fmt, orientation in [("JPEG", 6), ("PNG", 2)]:
            exif[274] = orientation
            output = io.BytesIO()
            page.save(output, fmt, exif=exif.tobytes())
            with self.assertRaisesRegex(ValueError, "EXIF"):
                comic_input.image_size(output.getvalue(), "." + fmt)
        output = io.BytesIO()
        page.save(output, "PNG", save_all=True, append_images=[image.new("RGB", page.size, "red")])
        with self.assertRaisesRegex(ValueError, "still"):
            comic_input.image_size(output.getvalue(), ".png")


if __name__ == "__main__":
    unittest.main()
