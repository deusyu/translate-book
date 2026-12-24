import process_guard  # noqa: F401  first, so it guards every process the tests below start
import contextlib
import io
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path


SCRIPT_DIR = Path(__file__).resolve().parents[1] / "scripts"
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

import manifest  # noqa: E402


class ValidateForMergeTests(unittest.TestCase):
    def _write(self, path, content):
        Path(path).write_text(content, encoding="utf-8")

    def _workspace(self, tmp):
        temp_dir = Path(tmp)
        self._write(temp_dir / "input.md", "Source text one.\n\nSource text two.\n")
        self._write(temp_dir / "chunk0001.md", "Source text one.\n")
        self._write(temp_dir / "chunk0002.md", "Source text two.\n")
        self._write(temp_dir / "output_chunk0001.md", "译文一。\n")
        self._write(temp_dir / "output_chunk0002.md", "译文二。\n")
        manifest.create_manifest(
            str(temp_dir),
            ["chunk0001.md", "chunk0002.md"],
            str(temp_dir / "input.md"),
        )
        return temp_dir

    def _validate(self, temp_dir):
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            ok, ordered, warnings = manifest.validate_for_merge(str(temp_dir))
        return ok, ordered, warnings, buf.getvalue()

    def test_passes_with_complete_outputs(self):
        with tempfile.TemporaryDirectory() as tmp:
            temp_dir = self._workspace(tmp)
            ok, ordered, _, _ = self._validate(temp_dir)

        self.assertTrue(ok)
        self.assertEqual(len(ordered), 2)

    def test_rejects_empty_output(self):
        with tempfile.TemporaryDirectory() as tmp:
            temp_dir = self._workspace(tmp)
            self._write(temp_dir / "output_chunk0002.md", "")
            ok, ordered, _, out = self._validate(temp_dir)

        self.assertFalse(ok)
        self.assertIsNone(ordered)
        self.assertIn("Empty output", out)

    def test_rejects_blank_whitespace_only_output(self):
        # Whitespace-only files have bytes on disk but merge to nothing after
        # strip() — a chunk's content would vanish silently without this check.
        with tempfile.TemporaryDirectory() as tmp:
            temp_dir = self._workspace(tmp)
            self._write(temp_dir / "output_chunk0002.md", "\n   \n\t\n")
            ok, ordered, _, out = self._validate(temp_dir)

        self.assertFalse(ok)
        self.assertIsNone(ordered)
        self.assertIn("Blank output", out)
        self.assertIn("output_chunk0002.md", out)

    def test_rejects_undecodable_output(self):
        with tempfile.TemporaryDirectory() as tmp:
            temp_dir = self._workspace(tmp)
            (temp_dir / "output_chunk0002.md").write_bytes(b"\xff\xfe\x00 broken")
            ok, ordered, _, out = self._validate(temp_dir)

        self.assertFalse(ok)
        self.assertIsNone(ordered)
        self.assertIn("Unreadable output", out)

    def test_rejects_missing_output(self):
        with tempfile.TemporaryDirectory() as tmp:
            temp_dir = self._workspace(tmp)
            (temp_dir / "output_chunk0001.md").unlink()
            ok, ordered, _, out = self._validate(temp_dir)

        self.assertFalse(ok)
        self.assertIn("Missing output", out)


class ReadOutputTextTests(unittest.TestCase):
    def test_returns_text_for_utf8_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "output_chunk0001.md"
            path.write_text("译文。\n", encoding="utf-8")
            self.assertEqual(manifest.read_output_text(str(path)), "译文。\n")

    def test_returns_none_for_missing_file(self):
        self.assertIsNone(manifest.read_output_text("/nonexistent/path.md"))

    def test_returns_none_for_invalid_utf8(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "output_chunk0001.md"
            path.write_bytes(b"\xff\xfe\x00")
            self.assertIsNone(manifest.read_output_text(str(path)))



class ChunkFileNameTests(unittest.TestCase):
    def write(self, tmp, *names):
        for name in names:
            Path(tmp, name).write_text(name, encoding="utf-8")

    def test_lists_chunks_in_numeric_order(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.write(tmp, "chunk0010.md", "chunk10000.md", "chunk9999.md", "chunk0002.md",
                       "output_chunk0002.md", "output_chunk0002.meta.json", "input.md",
                       "glossary.json", "chunk0002.md.bak")
            self.assertEqual(manifest.list_chunk_files(tmp),
                             ["chunk0002.md", "chunk0010.md", "chunk9999.md", "chunk10000.md"])
            self.assertEqual(manifest.list_chunk_files(tmp, "output"), ["output_chunk0002.md"])
            self.assertEqual(manifest.list_chunk_files(tmp, "meta"), ["output_chunk0002.meta.json"])

    def test_rejects_other_chunk_like_names(self):
        cases = [("source", "chunk1.md"), ("source", "chunk0001 .md"), ("source", "chunk$(x).md"),
                 ("source", "chunk0001.md.md"), ("source", "chunk-0001.md"),
                 ("output", "output_chunk12.md"), ("output", "output_chunk0001;x.md"),
                 ("meta", "output_chunk1.meta.json")]
        for kind, name in cases:
            with self.subTest(name=name), tempfile.TemporaryDirectory() as tmp:
                self.write(tmp, name)
                with self.assertRaises(ValueError) as raised:
                    manifest.list_chunk_files(tmp, kind)
                self.assertIn(repr(name), str(raised.exception))

    def test_rejects_symlinks_directories_and_repeated_numbers(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.write(tmp, "target.md")
            os.symlink(os.path.join(tmp, "target.md"), os.path.join(tmp, "chunk0001.md"))
            with self.assertRaisesRegex(ValueError, "symlink"):
                manifest.list_chunk_files(tmp)
        with tempfile.TemporaryDirectory() as tmp:
            os.mkdir(os.path.join(tmp, "chunk0001.md"))
            with self.assertRaisesRegex(ValueError, "not a regular file"):
                manifest.list_chunk_files(tmp)
        with tempfile.TemporaryDirectory() as tmp:
            self.write(tmp, "chunk0001.md", "chunk00001.md")
            with self.assertRaisesRegex(ValueError, "same chunk number"):
                manifest.list_chunk_files(tmp)

    def test_chunk_ids_and_file_names(self):
        self.assertEqual(manifest.chunk_id_from_file_name("chunk0001.md"), "chunk0001")
        self.assertEqual(manifest.chunk_id_from_file_name("output_chunk0001.meta.json", "meta"), "chunk0001")
        self.assertEqual(manifest.chunk_file_name("chunk0001", "output"), "output_chunk0001.md")
        for name, kind in (("../chunk0001.md", "source"), ("chunk0001.md", "output"), ("chunk1.md", "source")):
            with self.subTest(name=name), self.assertRaises(ValueError):
                manifest.chunk_id_from_file_name(name, kind)
        for value in ("chunk1", "chunk0001\n", "../chunk0001", None, 1):
            with self.subTest(value=value), self.assertRaises(ValueError):
                manifest.check_chunk_id(value)


class PreservedIdsTests(unittest.TestCase):
    SOURCE = {"path": "/books/book.epub", "size": 10, "sha256": "ab" * 32}
    FULL = dict(SOURCE, version=2, parser=None, target_lang="de")
    BROKEN = '{"chunks": [{"id": "invalid"}]}'

    def test_full_translation_helpers_can_use_chunks_without_a_working_manifest(self):
        with tempfile.TemporaryDirectory() as tmp:
            Path(tmp, "source_fingerprint.json").write_text(json.dumps(self.FULL))
            Path(tmp, "manifest.json").write_text(self.BROKEN)
            Path(tmp, "chunk0001.md").write_text("River")
            Path(tmp, "chunk0002.md").write_text("River again.")
            glossary = Path(tmp, "glossary.json")
            glossary.write_text(json.dumps({"version": 1, "terms": [{"source": "River", "target": "Fluss"}]}))
            neighbor = process_guard.run_script("chunk_context.py", tmp, "chunk0002.md", "--json")
            self.assertEqual(neighbor.returncode, 0, neighbor.stderr)
            self.assertEqual(json.loads(neighbor.stdout)["prev_excerpt"], "River")
            counted = process_guard.run_script("glossary.py", "count-frequencies", tmp)
            self.assertEqual(counted.returncode, 0, counted.stderr)
            self.assertEqual(json.loads(glossary.read_text())["terms"][0]["frequency"], 2)
            table = process_guard.run_script("glossary.py", "print-terms-for-chunk", tmp, "chunk0001.md")
            self.assertEqual(table.returncode, 0, table.stderr)
            self.assertIn("Fluss", table.stdout)
            self.assertEqual(Path(tmp, "manifest.json").read_text(), self.BROKEN)

    def test_only_preservation_lookup_tolerates_a_damaged_full_manifest(self):
        with tempfile.TemporaryDirectory() as tmp:
            mobi = dict(self.FULL, version=8, path="/books/book.mobi", input_extension=".mobi", reader_rules=4)
            for identity in (self.SOURCE, self.FULL, dict(self.FULL, version=4), mobi):
                Path(tmp, "source_fingerprint.json").write_text(json.dumps(identity))
                for damaged in (self.BROKEN.encode(), b"", b'{"chunks":', b'\xff'):
                    with self.subTest(version=identity.get("version"), manifest=damaged):
                        Path(tmp, "manifest.json").write_bytes(damaged)
                        self.assertEqual(manifest.preserved_ids(tmp), frozenset())
                        with self.assertRaises(ValueError):
                            manifest.load_manifest(tmp)
                        with self.assertRaises(ValueError):
                            manifest.validate_for_merge(tmp)

    def test_damaged_manifest_needs_a_confirmed_full_run_and_no_plan(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp, "manifest.json")
            selective = dict(self.FULL, version=3, preserve_sections=["cover"], section_rules=3,
                             chunk_size=6000, preservation_digest="cd" * 32)
            docx = dict(selective, version=5, path="/books/book.docx", section_rules=2)
            for identity in (None, {"version": 2}, selective, docx, dict(self.FULL, version=3),
                             dict(self.FULL, version=8, input_extension=".mobi"),
                             dict(self.FULL, version=8, input_extension=".mobi", reader_rules=1),
                             dict(self.FULL, version=8, input_extension=".mobi", reader_rules=2),
                             dict(self.FULL, version=8, input_extension=".mobi", reader_rules=3),
                             dict(self.FULL, version=8, input_extension=".md", reader_rules=4),
                             dict(self.FULL, preserve_sections=["cover"]), dict(self.FULL, version=99)):
                if identity is not None:
                    Path(tmp, "source_fingerprint.json").write_text(json.dumps(identity))
                for damaged in (self.BROKEN, ""):
                    path.write_text(damaged)
                    with self.subTest(identity=identity, manifest=damaged), self.assertRaises(ValueError):
                        manifest.preserved_ids(tmp)
            Path(tmp, "source_fingerprint.json").write_text(json.dumps(selective))
            path.write_text('{"chunks": []}')
            with self.assertRaisesRegex(ValueError, "lacks the EPUB preservation plan"):
                manifest.preserved_ids(tmp)
            Path(tmp, "source_fingerprint.json").write_text(json.dumps(self.FULL))
            for damaged in ('{"chunks": [], "preservation": null}', '{"preservation":',
                            '{"chunks": [{"id": "invalid"}], "preservation": {}}'):
                path.write_text(damaged)
                with self.assertRaises(ValueError):
                    manifest.preserved_ids(tmp)
            path.unlink()
            path.symlink_to("chunk0001.md")
            with self.assertRaisesRegex(ValueError, "regular file"):
                manifest.preserved_ids(tmp)

    def test_page_break_warnings_are_limited_to_requested_docx_sections(self):
        with tempfile.TemporaryDirectory() as tmp:
            src = Path(tmp, "chunk0001.md")
            src.write_text("Preface")
            plan = {"version": 1, "categories": ["preface"], "chunks": {}, "ambiguous_page_breaks": ["preface"]}
            data = manifest.create_manifest(tmp, [src.name], src, preservation=plan)
            for invalid in (None, "preface", [], ["preface", "preface"], ["acknowledgments"], ["contents"]):
                with self.subTest(invalid=invalid), self.assertRaisesRegex(ValueError, "page break warnings"):
                    manifest.create_manifest(tmp, [src.name], src, preservation=dict(plan, ambiguous_page_breaks=invalid))
            identity = dict(self.FULL, version=3, section_rules=manifest.selection_rules(3),
                            preserve_sections=["preface"], chunk_size=6000,
                            preservation_digest=manifest.preservation_digest(data, manifest.EPUB_SELECTION))
            Path(tmp, "source_fingerprint.json").write_text(json.dumps(identity))
            with self.assertRaisesRegex(ValueError, "page break warnings"):
                manifest.load_manifest(tmp)

    def test_docx_plan_cannot_be_lost_changed_or_used_under_different_rules(self):
        with tempfile.TemporaryDirectory() as tmp:
            src = Path(tmp, "chunk0001.md")
            src.write_text("Credits")
            Path(tmp, "output_chunk0001.md").write_bytes(src.read_bytes())
            plan = {"version": 1, "categories": ["copyright"],
                    "chunks": {"chunk0001": {"category": "copyright", "reason": "Copyright"}}}
            data = manifest.create_manifest(tmp, [src.name], src, preservation=plan)
            # Digest recorded for this fixture before Markdown selection was added.
            legacy = "8dbdbad7a29ea714158e931bc1d395e0ba87ba6c2aec71c0e4f9f994b3d1380d"
            for reader in (manifest.EPUB_SELECTION, manifest.DOCX_SELECTION):
                self.assertEqual(manifest.preservation_digest(data, reader), legacy)
            record = dict(self.FULL, version=5, path="/books/book.docx", section_rules=2,
                          preserve_sections=["copyright"], chunk_size=6000,
                          preservation_digest=legacy)
            identity = Path(tmp, "source_fingerprint.json")
            identity.write_text(json.dumps(record))
            self.assertEqual(manifest.preserved_ids(tmp), {"chunk0001"})
            self.assertTrue(manifest.validate_for_merge(tmp)[0])
            other = dict(record, version=manifest.MARKDOWN_SELECTION, path="/books/book.md",
                         section_rules=manifest.selection_rules(manifest.MARKDOWN_SELECTION))
            identity.write_text(json.dumps(other))
            with self.assertRaisesRegex(ValueError, "Markdown preservation plan differs"):
                manifest.validate_for_merge(tmp)
            for version in (True, 1, 3):
                identity.write_text(json.dumps(dict(record, section_rules=version)))
                with self.assertRaisesRegex(ValueError, "DOCX section rule version"):
                    manifest.preserved_ids(tmp)
            identity.write_text(json.dumps(record))
            for invalid in (dict(data, preservation=dict(plan, chunks={})),
                            {key: value for key, value in data.items() if key != "preservation"}, None):
                if invalid is None:
                    Path(tmp, "manifest.json").unlink()
                else:
                    manifest.save_manifest(tmp, invalid)
                with self.subTest(manifest=invalid):
                    for check in (manifest.preserved_ids, manifest.validate_for_merge):
                        with self.assertRaisesRegex(ValueError, "DOCX preservation"):
                            check(tmp)


class LoadManifestValidationTests(unittest.TestCase):
    ENTRY = {"id": "chunk0001", "source_file": "chunk0001.md", "output_file": "output_chunk0001.md",
             "order": 1, "source_hash": "ab" * 32}

    def load(self, chunks):
        with tempfile.TemporaryDirectory() as tmp:
            Path(tmp, "manifest.json").write_text(json.dumps({"chunks": chunks}), encoding="utf-8")
            return manifest.load_manifest(tmp)

    def test_accepts_a_valid_manifest(self):
        self.assertEqual(self.load([self.ENTRY])["chunks"], [self.ENTRY])
        # create_manifest writes an empty hash for a chunk file it could not find.
        self.assertEqual(self.load([dict(self.ENTRY, source_hash="")])["chunks"][0]["source_hash"], "")

    def test_accepts_what_create_manifest_writes(self):
        with tempfile.TemporaryDirectory() as tmp:
            Path(tmp, "chunk0001.md").write_text("Body\n", encoding="utf-8")
            Path(tmp, "input.md").write_text("Body\n", encoding="utf-8")
            manifest.create_manifest(tmp, ["chunk0001.md", "chunk0002.md"], os.path.join(tmp, "input.md"))
            self.assertEqual([c["id"] for c in manifest.load_manifest(tmp)["chunks"]],
                             ["chunk0001", "chunk0002"])

    def test_rejects_entries_that_point_elsewhere(self):
        cases = [
            dict(self.ENTRY, id="../chunk0001"),
            dict(self.ENTRY, source_file="../../etc/passwd"),
            dict(self.ENTRY, output_file="output_chunk0002.md"),
            "chunk0001",
        ]
        for entry in cases:
            with self.subTest(entry=entry), self.assertRaises(ValueError):
                self.load([entry])

    def test_rejects_incomplete_or_mistyped_entries(self):
        cases = [{k: v for k, v in self.ENTRY.items() if k != key} for key in self.ENTRY]
        cases += [dict(self.ENTRY, **{key: value}) for key, value in (
            ("order", True), ("order", "1"), ("order", 0), ("order", -1), ("order", 1.0),
            ("source_hash", None), ("source_hash", 5), ("source_hash", "abc"),
            ("source_hash", "AB" * 32), ("source_hash", "ab" * 32 + "\n"), ("notes", "x"))]
        for entry in cases:
            with self.subTest(entry=entry), self.assertRaises(ValueError):
                self.load([entry])

    def test_rejects_entries_listed_twice(self):
        with self.assertRaisesRegex(ValueError, "listed twice"):
            self.load([self.ENTRY, dict(self.ENTRY, order=2)])
        with self.assertRaisesRegex(ValueError, "not a list"):
            self.load({"chunk0001": self.ENTRY})


if __name__ == "__main__":
    unittest.main()
