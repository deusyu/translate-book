import process_guard  # noqa: F401  first, so it guards every process the tests below start
import contextlib
import io
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest import mock

SCRIPT_DIR = Path(__file__).resolve().parents[1] / "scripts"
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

import calibre_runner  # noqa: E402
import convert  # noqa: E402
import merge_and_build  # noqa: E402


class PandocRunnerTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.binary = self.root / "pandoc"

    def install(self, program):
        self.binary.write_text(f"#!{sys.executable}\n" + program, encoding="utf-8")
        self.binary.chmod(0o755)

    def test_probe_and_conversion_exclude_unrelated_variables_and_keep_document_bytes(self):
        self.install("""
import os, sys
if "FAKE_API_KEY" in os.environ or "RECORD_UNRELATED" in os.environ:
    sys.exit(2)
if sys.argv[1:] != ["--version"]:
    sys.stdout.buffer.write(sys.stdin.buffer.read())
""")
        keys = {"FAKE_API_KEY": "private", "RECORD_UNRELATED": "private"}
        text = "开头\n" + "段落\n" * 100000 + "结尾"
        with process_guard.library_processes("pandoc", path_dirs=[self.root], env=keys):
            self.assertTrue(merge_and_build.check_pandoc_available())
            self.assertEqual(convert._pandoc_html_to_json(text), text)
            self.assertEqual(os.environ["FAKE_API_KEY"], "private")

    def test_deadline_applies_even_if_the_program_never_reads_the_document(self):
        self.install("import time\ntime.sleep(30)\n")
        with process_guard.library_processes("pandoc", path_dirs=[self.root]), \
                mock.patch.object(calibre_runner, "PANDOC_TIMEOUT", 0.3), \
                mock.patch.object(calibre_runner, "PANDOC_PROBE_TIMEOUT", 0.2):
            output = io.StringIO()
            with contextlib.redirect_stdout(output):
                self.assertFalse(merge_and_build.check_pandoc_available())
                self.assertFalse(merge_and_build.convert_with_pandoc("in.md", "out.html", "Book", "en"))
                source = self.root / "input.html"
                source.write_text("<p>" + "x" * 200000 + "</p>", encoding="utf-8")
                self.assertFalse(convert.convert_html_to_markdown(str(source), str(self.root / "out.md")))
            self.assertIn("version check timed out after 0.2", output.getvalue())
            self.assertIn("conversion timed out after 0.3", output.getvalue())
            self.assertIn("pandoc timed out after 0.3", output.getvalue())
            with self.assertRaisesRegex(ValueError, "pandoc timed out after 0.3"):
                merge_and_build._render_side(["text"], "src")

    def test_nonzero_status_propagates_diagnostics_to_bilingual_build(self):
        self.install("import sys\nprint('format error', file=sys.stderr)\nsys.exit(1)\n")
        with process_guard.library_processes("pandoc", path_dirs=[self.root]):
            with self.assertRaisesRegex(ValueError, "pandoc failed: format error"):
                merge_and_build._render_side(["text"], "tgt")

    def test_incomplete_markdown_does_not_replace_the_cached_book(self):
        self.install("""
import sys, time
if 'html' in sys.argv:
    print('{"pandoc-api-version":[1,23],"meta":{},"blocks":[]}')
else:
    print("partial", flush=True)
    time.sleep(30)
""")
        source = self.root / "input.html"
        source.write_text("<p>text</p>", encoding="utf-8")
        cached = self.root / "input.md"
        cached.write_text("earlier", encoding="utf-8")
        with process_guard.library_processes("pandoc", path_dirs=[self.root]), \
                mock.patch.object(calibre_runner, "PANDOC_TIMEOUT", 2), \
                contextlib.redirect_stdout(io.StringIO()) as out:
            self.assertFalse(convert.convert_html_to_markdown(str(source), str(cached)))
            self.assertIn("timed out", out.getvalue())
            self.assertEqual(cached.read_text(encoding="utf-8"), "earlier")
            self.install("print('complete')")
            with mock.patch.object(convert, "_pandoc_html_to_json", return_value='{"blocks":[]}'):
                self.assertTrue(convert.convert_html_to_markdown(str(source), str(cached)))
            self.assertEqual(cached.read_text(encoding="utf-8").strip(), "complete")

    def test_oversize_document_fails_instead_of_returning_a_prefix(self):
        self.install("print('x' * 200000)")
        with process_guard.library_processes("pandoc", path_dirs=[self.root]), \
                mock.patch.object(calibre_runner, "DOCUMENT_BYTES", 1000), \
                self.assertRaisesRegex(ValueError, "Pandoc output exceeds"):
            convert._pandoc_html_to_json("text")

    def test_configured_binary_does_not_bypass_limits_or_receive_its_configuration(self):
        settings = {"PYPANDOC_PANDOC": str(self.binary), "CALIBRE_TEMP_DIR": "other-tool",
                    "HF_HOME": "other-tool", "CODEX_SANDBOX": "seatbelt", "FAKE_TOKEN": "private"}
        with mock.patch.dict(os.environ, settings), mock.patch.object(calibre_runner, "run_tree") as run:
            run.return_value.returncode = 0
            calibre_runner.run_pandoc(["--version"])
            calibre_runner.run_pandoc(["-f", "html", "-t", "json"], input_text="body", document=True)
        self.assertEqual([call.args[1] for call in run.call_args_list], [10, 600])
        for call in run.call_args_list:
            self.assertEqual(call.args[0][0], str(self.binary))
            self.assertFalse(settings.keys() & call.kwargs["env"].keys())

    def test_no_implicit_or_infinite_wait(self):
        for limit in (None, float("inf"), float("nan"), 0, -1):
            with self.subTest(limit=limit), self.assertRaises(ValueError):
                calibre_runner.run_tree(["pandoc", "--version"], limit)
