import process_guard  # noqa: F401  first, so it guards every process the tests below start
import contextlib
import errno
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
        self.binary = self.root / "my pandoc"
        self.install("print('ok')")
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

    def test_relative_or_invalid_override_fails_without_trying_another_pandoc(self):
        self.install("print('other')")
        with process_guard.library_processes("pandoc", path_dirs=[self.root]), \
                mock.patch.object(calibre_runner, "run_tree") as run:
            run.return_value.returncode = 0
            Path("pandoc").symlink_to(self.binary)
            for value in ("./pandoc", "bin/pandoc", "../pandoc", "missing-command", str(self.root)):
                with self.subTest(value=value), mock.patch.dict(os.environ, {"PYPANDOC_PANDOC": value}):
                    with self.assertRaisesRegex(ValueError, "PYPANDOC_PANDOC"):
                        merge_and_build.check_pandoc_available(raise_on_error=True)
            run.assert_not_called()

    def test_auto_and_configured_names_ignore_working_directory_and_relative_path_entries(self):
        self.install("import os\nprint(os.environ['PATH'])")
        with process_guard.library_processes("pandoc"):
            alias = self.root / "alias"
            alias.symlink_to(Path.cwd())
            Path("bin").mkdir()
            for name in ("pandoc", "bin/pandoc"):
                Path(name).write_text("#!/bin/sh\necho wrong\n")
                Path(name).chmod(0o755)
            for entry in ("", ".", "bin", str(Path.cwd()), str(alias)):
                for override in ("", "pandoc"):
                    env = {"PATH": entry + os.pathsep + str(self.root), "PYPANDOC_PANDOC": override}
                    with self.subTest(entry=entry, override=override), mock.patch.dict(os.environ, env):
                        self.assertEqual(calibre_runner._pandoc_path(), str(self.binary))
                        self.assertEqual(calibre_runner.run_pandoc(["--version"]).stdout.strip(), str(self.root))

    def test_no_eligible_candidate_never_retries_the_original_path(self):
        with process_guard.library_processes("pandoc"), mock.patch.dict(sys.modules, {"pypandoc": None}), \
                mock.patch.object(calibre_runner, "run_tree") as run:
            run.return_value.returncode = 0
            os.environ["PATH"] = ":."
            self.assertFalse(merge_and_build.check_pandoc_available(raise_on_error=True))
            Path("pandoc").mkdir()
            self.assertFalse(merge_and_build.check_pandoc_available(raise_on_error=True))
            Path("pandoc").rmdir()
            Path("pandoc").symlink_to(sys.executable)
            Path("tools").mkdir()
            Path("tools/pandoc").symlink_to(sys.executable)
            Path("tools/sub").mkdir()
            Path("alias").symlink_to("tools/sub")
            linked = self.root / "linked"
            linked.mkdir()
            (linked / "pandoc").symlink_to(Path.cwd() / "tool")
            Path("tool").write_bytes(b"#!/bin/sh\n")
            Path("tool").chmod(0o755)
            for entry, skipped in (("", "pandoc"), (".", "pandoc"), (str(Path.cwd()), "pandoc"),
                                   ("tools", "tools/pandoc"), ("alias/..", "tools/pandoc"),
                                   (str(linked), linked / "pandoc")):
                for strict in (False, True):
                    with self.subTest(entry=entry, strict=strict):
                        os.environ["PATH"] = entry + os.pathsep + str(self.root / "missing")
                        with self.assertRaises(ValueError) as error:
                            merge_and_build.check_pandoc_available(raise_on_error=strict)
                        self.assertIn(f"{Path.cwd() / skipped} was skipped", str(error.exception))
                        self.assertIn("PYPANDOC_PANDOC", str(error.exception))
            run.assert_not_called()

    def test_inaccessible_path_is_reported_only_if_no_eligible_pandoc_is_found(self):
        # chmod cannot deny a search to a test runner with root privileges.
        denied = self.root / "private" / "pandoc"
        lstat = os.lstat

        def deny_search(path, *args, **kwargs):
            if path == str(denied):
                raise PermissionError(errno.EACCES, os.strerror(errno.EACCES), path)
            return lstat(path, *args, **kwargs)

        self.install("print('on PATH')")
        package = self.root / "pypandoc"
        (package / "files").mkdir(parents=True)
        bundled = package / "files" / "pandoc"
        bundled.symlink_to(self.binary)
        with process_guard.library_processes("pandoc"), mock.patch.object(os, "lstat", deny_search), \
                mock.patch.object(calibre_runner.importlib.util, "find_spec") as find, \
                mock.patch.object(calibre_runner, "run_tree") as run:
            find.return_value = None
            os.environ["PATH"] = os.pathsep.join(("", ".", str(denied.parent)))
            Path("pandoc").symlink_to(self.binary)
            for override in ("", "pandoc"):
                with self.subTest(override=override), mock.patch.dict(os.environ, {"PYPANDOC_PANDOC": override}):
                    with self.assertRaises(ValueError) as error:
                        merge_and_build.check_pandoc_available(raise_on_error=True)
                    self.assertIn(str(denied), str(error.exception))
                    self.assertIn(os.strerror(errno.EACCES), str(error.exception))
                    if not override:
                        self.assertIn("was skipped", str(error.exception))
            run.assert_not_called()
            run.return_value.returncode = 0
            find.return_value = mock.Mock(origin=str(package / "__init__.py"))
            calibre_runner.run_pandoc(["--version"])
            self.assertEqual(run.call_args.args[0][0], str(bundled))
            os.environ["PATH"] += os.pathsep + str(self.root)
            calibre_runner.run_pandoc(["--version"])
            self.assertEqual(run.call_args.args[0][0], str(self.binary))

    def test_broken_bundled_pandoc_does_not_hide_a_skipped_executable(self):
        package = self.root / "pypandoc"
        (package / "files").mkdir(parents=True)
        (package / "files" / "pandoc").symlink_to("missing")
        with process_guard.library_processes("pandoc"), \
                mock.patch.object(calibre_runner.importlib.util, "find_spec") as find, \
                mock.patch.object(calibre_runner, "run_tree") as run:
            find.return_value.origin = str(package / "__init__.py")
            os.environ["PATH"] = "."
            Path("pandoc").symlink_to(sys.executable)
            with self.assertRaisesRegex(calibre_runner.PandocConfigurationError, "was skipped"):
                calibre_runner.run_pandoc(["--version"])
            run.assert_not_called()

    def test_only_an_installed_package_can_supply_the_bundled_fallback(self):
        with process_guard.library_processes("pandoc"), mock.patch.object(
                calibre_runner.importlib.util, "find_spec") as find:
            os.environ["PATH"] = ""
            for root in (Path.cwd(), self.root):
                package = root / "pypandoc"
                (package / "files").mkdir(parents=True)
                binary = package / "files" / "pandoc"
                binary.symlink_to(sys.executable)
                find.return_value.origin = str(package / "__init__.py")
                self.assertEqual(calibre_runner._pandoc_path(), None if root == Path.cwd() else str(binary))
            with mock.patch.dict(os.environ, {"PYPANDOC_PANDOC": "pandoc"}):
                self.assertIsNone(calibre_runner._pandoc_path())

    def test_no_implicit_or_infinite_wait(self):
        for limit in (None, float("inf"), float("nan"), 0, -1):
            with self.subTest(limit=limit), self.assertRaises(ValueError):
                calibre_runner.run_tree(["pandoc", "--version"], limit)
