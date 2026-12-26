import process_guard  # noqa: F401  first, so it guards every process the tests below start
import contextlib
import inspect
import io
import os
import signal
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock


SCRIPT_DIR = Path(__file__).resolve().parents[1] / "scripts"
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

import calibre_html_publish  # noqa: E402
import calibre_runner  # noqa: E402
import merge_and_build  # noqa: E402

# Characters that are special in HTML, and a backslash.
TITLE = "O'Brien's \"Third\" Policeman & List<T>"
AUTHOR = "Flann O'Brien & \"Myles\" <na gCopaleen> \\1"


def _write_book_doc(path):
    """Write book_doc.html the way merge_and_build.py does."""
    return merge_and_build.apply_template_to_html(
        "<p>x</p>", str(SCRIPT_DIR / "template_ebook.html"), str(path),
        TITLE, merge_and_build.get_lang_config("en"), AUTHOR,
    )


class ExtractHtmlMetadataTests(unittest.TestCase):
    def _extract(self, html):
        with tempfile.TemporaryDirectory() as temp_dir:
            path = Path(temp_dir) / "in.html"
            path.write_text(html, encoding="utf-8")
            return calibre_html_publish.extract_html_metadata(str(path))

    def test_reads_back_what_merge_and_build_writes(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            book = Path(temp_dir) / "book_doc.html"
            self.assertTrue(_write_book_doc(book))
            self.assertEqual(calibre_html_publish.extract_html_metadata(str(book)), (TITLE, AUTHOR))

    def test_reads_a_quote_inside_the_other_kind_of_quote(self):
        self.assertEqual(
            self._extract('<html><head><title>T</title><meta name="author" content="Flann O\'Brien">'),
            ("T", "Flann O'Brien"),
        )
        self.assertEqual(
            self._extract("<html><head><title>T</title><meta name='author' content='Myles \"na gCopaleen\"'>"),
            ("T", 'Myles "na gCopaleen"'),
        )

    def test_decodes_character_references(self):
        html = (
            '<html><head><meta name="author" content="Tom &amp; Jerry &lt;TJ&gt; &#39;s"></head>'
            "<body><h1>Q&amp;A <em>&lt;T&gt;</em></h1></body></html>"
        )
        self.assertEqual(self._extract(html), ("Q&A <T>", "Tom & Jerry <TJ> 's"))


class FontForLanguageTests(unittest.TestCase):
    def test_fonts_follow_the_primary_language(self):
        # kok is Konkani, kos Kosraean, jav Javanese, jam Jamaican Creole and zha Zhuang.
        cases = {
            "zh-CN": "FangSong", "zh-TW": "FangSong", "zh_TW": "FangSong", "zh-Hant-HK": "FangSong",
            "ja": "Hiragino Mincho ProN", "ja-JP": "Hiragino Mincho ProN",
            "ko": "Nanum Myeongjo", "ko-KR": "Nanum Myeongjo",
            "kok": "Georgia", "kos": "Georgia", "jav": "Georgia", "jam": "Georgia", "zha": "Georgia",
            "it": "Georgia", "pt-BR": "Georgia",
        }
        for lang, font in cases.items():
            with self.subTest(lang=lang):
                family = calibre_html_publish._get_font_family_for_lang(lang)
                self.assertEqual(family.split(",")[0].strip('"'), font)
                self.assertEqual(calibre_html_publish._get_pdf_font_for_lang(lang), font)

    def test_formats_pick_fonts_from_the_same_entry_as_book_html(self):
        for code in ("zh", "zh-TW", "ja", "ko-KR", "en", "it", "kok", "jav", "zha", "zho", "kor"):
            with self.subTest(code=code):
                cfg = merge_and_build.get_lang_config(code)
                lang = cfg["lang_attr"]
                self.assertEqual(calibre_html_publish._get_font_family_for_lang(lang), cfg["font_family_ebook"])
                self.assertEqual(calibre_html_publish._get_pdf_font_for_lang(lang), cfg["pdf_font"])


class ConvertHtmlWithCalibreTests(unittest.TestCase):
    def test_builds_expected_epub_command(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            input_html = Path(temp_dir) / "input.html"
            output_file = Path(temp_dir) / "output.epub"
            input_html.write_text("<html><head><title>Book</title></head></html>", encoding="utf-8")

            def fake_run(cmd, timeout, env=None):
                output_file.write_text("epub", encoding="utf-8")
                return mock.Mock(returncode=0, stdout="", stderr="")

            with mock.patch.object(
                calibre_html_publish, "find_calibre_convert", return_value="/usr/bin/ebook-convert"
            ), mock.patch.object(
                calibre_html_publish, "extract_html_metadata", return_value=("Book", "Author")
            ), mock.patch.object(
                calibre_html_publish, "run_tree", side_effect=fake_run
            ) as run_mock:
                ok = calibre_html_publish.convert_html_with_calibre(
                    str(input_html), str(output_file), "epub", timeout=12, lang="ja"
                )

            self.assertTrue(ok)
            cmd = run_mock.call_args.args[0]
            self.assertEqual(cmd[0], "/usr/bin/ebook-convert")
            self.assertEqual(cmd[1], str(input_html))
            self.assertEqual(cmd[2], str(output_file))
            self.assertIn("--title", cmd)
            self.assertIn("--authors", cmd)
            self.assertIn("--language", cmd)
            self.assertIn("ja", cmd)
            self.assertIn("--epub-version", cmd)
            self.assertIn("3", cmd)
            self.assertNotIn("--disable-font-rescaling", cmd)
            # TOC comes from heading levels, in any language.
            self.assertEqual(cmd[cmd.index("--level1-toc") + 1], "//h:h1")
            self.assertEqual(cmd[cmd.index("--level2-toc") + 1], "//h:h2")

    def test_h2_chapters_share_toc_level_one_with_the_title(self):
        # Pandoc's title block is the only h1 when the chapters are h2. With
        # `//h:h1` as level 1, every chapter would nest under the book title.
        with tempfile.TemporaryDirectory() as temp_dir:
            input_html = Path(temp_dir) / "input.html"
            output_file = Path(temp_dir) / "output.epub"
            input_html.write_text(
                '<html><body><header id="title-block-header"><h1 class="title">Book</h1></header>'
                '<h2 id="one">One</h2><h3 id="one-1">1.1</h3><h2 id="two">Two</h2></body></html>',
                encoding="utf-8",
            )

            def fake_run(cmd, timeout, env=None):
                output_file.write_text("epub", encoding="utf-8")
                return mock.Mock(returncode=0, stdout="", stderr="")

            with mock.patch.object(
                calibre_html_publish, "find_calibre_convert", return_value="/usr/bin/ebook-convert"
            ), mock.patch.object(
                calibre_html_publish, "extract_html_metadata", return_value=("Book", "Author")
            ), mock.patch.object(
                calibre_html_publish, "run_tree", side_effect=fake_run
            ) as run_mock:
                ok = calibre_html_publish.convert_html_with_calibre(
                    str(input_html), str(output_file), "epub", timeout=12, lang="zh-CN"
                )

            self.assertTrue(ok)
            cmd = run_mock.call_args.args[0]
            self.assertEqual(cmd[cmd.index("--level1-toc") + 1], "//h:h1 | //h:h2")
            self.assertEqual(cmd[cmd.index("--level2-toc") + 1], "//h:h3")

    @unittest.skipUnless(
        "cover" in inspect.signature(calibre_html_publish.convert_html_with_calibre).parameters,
        "cover parameter unavailable",
    )
    def test_includes_cover_argument_when_requested(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            input_html = Path(temp_dir) / "input.html"
            output_file = Path(temp_dir) / "output.epub"
            cover_file = Path(temp_dir) / "cover.jpg"
            input_html.write_text("<html><head><title>Book</title></head></html>", encoding="utf-8")
            cover_file.write_text("img", encoding="utf-8")

            def fake_run(cmd, timeout, env=None):
                output_file.write_text("epub", encoding="utf-8")
                return mock.Mock(returncode=0, stdout="", stderr="")

            with mock.patch.object(
                calibre_html_publish, "find_calibre_convert", return_value="/usr/bin/ebook-convert"
            ), mock.patch.object(
                calibre_html_publish, "extract_html_metadata", return_value=("Book", "Author")
            ), mock.patch.object(
                calibre_html_publish, "run_tree", side_effect=fake_run
            ) as run_mock:
                ok = calibre_html_publish.convert_html_with_calibre(
                    str(input_html),
                    str(output_file),
                    "epub",
                    timeout=12,
                    lang="ja",
                    cover=str(cover_file),
                )

            self.assertTrue(ok)
            cmd = run_mock.call_args.args[0]
            self.assertIn("--cover", cmd)
            self.assertIn(str(cover_file), cmd)

    def test_passes_the_whole_title_and_author_for_every_format(self):
        def fake_run(cmd, timeout, env=None):
            Path(cmd[2]).write_text("x", encoding="utf-8")
            return mock.Mock(returncode=0, stdout="", stderr="")

        with tempfile.TemporaryDirectory() as temp_dir:
            book = Path(temp_dir) / "book_doc.html"
            self.assertTrue(_write_book_doc(book))
            for fmt in ("docx", "epub", "pdf"):
                with self.subTest(fmt=fmt):
                    argv = ["calibre_html_publish.py", str(book), "-o", str(Path(temp_dir) / f"book.{fmt}")]
                    with mock.patch.object(sys, "argv", argv), mock.patch.object(
                        calibre_html_publish, "find_calibre_convert", return_value="ebook-convert"
                    ), mock.patch.object(
                        calibre_html_publish, "run_tree", side_effect=fake_run
                    ) as run_mock, contextlib.redirect_stdout(io.StringIO()):
                        calibre_html_publish.main()

                    cmd = run_mock.call_args.args[0]
                    self.assertEqual(cmd[cmd.index("--authors") + 1], AUTHOR)
                    self.assertEqual(cmd[cmd.index("--title") + 1], TITLE)


class MacSandboxTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.book = self.root / "book.html"
        _write_book_doc(self.book)
        self.converter = self.root / "ebook-convert"
        self.converter.touch(mode=0o700)
        self.debug = self.root / "calibre-debug"
        self.debug.touch(mode=0o700)

    def publish(self, run, ext="pdf", sandbox=True, platform="darwin"):
        args = ["calibre_html_publish.py", str(self.book), "-o", str(self.root / ("book." + ext)),
                "--calibre", str(self.converter)]
        keep = {"PATH": "/usr/bin", "HOME": str(self.root), "TMPDIR": str(self.root / "tmp"),
                "CALIBRE_CACHE_DIRECTORY": "custom"}
        if not sandbox:
            keep.update(CALIBRE_CONFIG_DIRECTORY="config", CALIBRE_TEMP_DIR="temporary")
        private = {"FAKE_API_KEY": "private", "OPENAI_API_KEY": "private", "PYTHONPATH": "unrelated"}
        if sandbox:
            private["CODEX_SANDBOX"] = "seatbelt"
        env = {**keep, **private}
        out = io.StringIO()
        with mock.patch.object(sys, "platform", platform), mock.patch.dict(os.environ, env, clear=True), \
                mock.patch.object(sys, "argv", args), \
                contextlib.redirect_stdout(out), contextlib.redirect_stderr(out), \
                mock.patch.object(calibre_html_publish, "run_tree", side_effect=run) as renderer:
            try:
                calibre_html_publish.main()
                code = 0
            except SystemExit as e:
                code = e.code
            self.assertEqual(dict(os.environ), env)
            child_env = renderer.call_args.kwargs["env"]
            self.assertFalse(private.keys() & child_env.keys())
            for key, value in keep.items():
                self.assertEqual(child_env[key], value)
        return code, out.getvalue(), renderer

    def test_text_pdf_uses_the_bundled_offscreen_renderer_in_the_sandbox(self):
        def render(cmd, timeout, env):
            self.assertEqual(cmd[0:2], [str(self.debug), "-e"])
            self.assertTrue(Path(cmd[2]).is_file())
            self.assertEqual(cmd[3], "--")
            self.assertEqual(cmd[6:8], [TITLE, AUTHOR])
            self.assertEqual(env["QT_QPA_PLATFORM"], "offscreen")
            self.assertEqual(Path(env["CALIBRE_CONFIG_DIRECTORY"]).parent, Path(cmd[4]).parent)
            self.assertEqual(Path(env["CALIBRE_TEMP_DIR"]), Path(cmd[4]).parent)
            Path(cmd[5]).write_bytes(b"%PDF-1.4\nexample\n%%EOF\n")
            return calibre_runner.Result(0, "", "")

        code, out, runner = self.publish(render)
        self.assertEqual(code, 0, out)
        self.assertEqual(runner.call_count, 1)
        self.assertIn(calibre_html_publish.OFFSCREEN_NOTICE, out)
        self.assertTrue((self.root / "book.pdf").read_bytes().startswith(b"%PDF-"))
        self.assertFalse(list(self.root.glob("*_conversion_*")))

    def test_ordinary_exports_and_other_formats_keep_ebook_convert(self):
        for ext, sandbox, platform in [("pdf", False, "darwin"), ("pdf", False, "linux"),
                                       ("docx", True, "darwin"), ("epub", True, "darwin")]:
            def render(cmd, timeout, env=None):
                self.assertEqual(cmd[0], str(self.converter))
                if sandbox:
                    self.assertEqual(Path(env["CALIBRE_CONFIG_DIRECTORY"]).parent, Path(cmd[1]).parent)
                self.assertNotIn("QT_QPA_PLATFORM", env)
                Path(cmd[2]).write_bytes(b"made")
                return calibre_runner.Result(0, "", "")

            with self.subTest(ext=ext, sandbox=sandbox, platform=platform):
                code, out, _ = self.publish(render, ext, sandbox, platform)
                self.assertEqual(code, 0, out)
                self.assertNotIn(calibre_html_publish.OFFSCREEN_NOTICE, out)

    def test_an_abort_outside_the_sandbox_is_an_ordinary_failure(self):
        def abort(cmd, timeout, env):
            return calibre_runner.Result(-signal.SIGABRT, "", "conversion aborted")

        code, out, _ = self.publish(abort, sandbox=False)
        self.assertEqual(code, 1, out)
        self.assertIn("conversion aborted", out)
        self.assertNotIn("graphics services", out)

    def test_rich_content_is_never_silently_dropped_when_webengine_aborts(self):
        for body in ('<math><mi>x</mi></math>', '<img src="images/figure.png">', '<svg></svg>'):
            self.book.write_text("<html><body>" + body + "</body></html>", encoding="utf-8")
            (self.root / "book.pdf").write_bytes(b"previous")

            def abort(cmd, timeout, env=None):
                self.assertEqual(cmd[0], str(self.converter))
                Path(cmd[2]).write_bytes(b"partial")
                return calibre_runner.Result(-signal.SIGABRT, "", "ThermalStateObserverMac")

            code, out, runner = self.publish(abort)
            self.assertEqual(code, calibre_html_publish.EXIT_PDF_BLOCKED, out)
            self.assertIn("sandbox", out)
            self.assertIn("ThermalStateObserverMac", out)
            self.assertEqual(runner.call_count, 1)
            self.assertEqual((self.root / "book.pdf").read_bytes(), b"previous")

    def test_an_unfinished_offscreen_pdf_cannot_replace_the_previous_one(self):
        def partial(cmd, timeout, env):
            Path(cmd[5]).write_bytes(b"%PDF-1.4\npartial")
            return calibre_runner.Result(0, "", "")

        (self.root / "book.pdf").write_bytes(b"previous")
        code, out, _ = self.publish(partial)
        self.assertEqual(code, 1, out)
        self.assertIn("did not finish the PDF", out)
        self.assertEqual((self.root / "book.pdf").read_bytes(), b"previous")

    def test_offscreen_failure_is_not_reported_as_a_webengine_abort(self):
        def error(cmd, timeout, env):
            self.assertEqual(cmd[0], str(self.debug))
            return calibre_runner.Result(1, "", "could not print page")

        code, out, _ = self.publish(error)
        self.assertEqual(code, 1, out)
        self.assertIn("could not print page", out)
        self.assertNotIn("graphics services", out)

    def test_an_unqualified_command_does_not_pick_up_a_local_debug_helper(self):
        self.assertIsNone(calibre_html_publish._text_renderer("ebook-convert", self.book))

    def test_css_examples_in_prose_are_text_but_external_styles_need_webengine(self):
        self.book.write_text("<p>curl(...) and @import</p>", encoding="utf-8")
        self.assertEqual(calibre_html_publish._text_renderer(self.converter, self.book), str(self.debug))
        self.book.write_text("<style>@import 'page.css'</style><p>x</p>", encoding="utf-8")
        self.assertIsNone(calibre_html_publish._text_renderer(self.converter, self.book))

    def test_missing_helper_keeps_the_normal_renderer_and_non_sandbox_errors(self):
        self.debug.unlink()

        def error(cmd, timeout, env=None):
            self.assertEqual(cmd[0], str(self.converter))
            return calibre_runner.Result(1, "", "bad HTML")

        code, out, _ = self.publish(error)
        self.assertEqual(code, 1, out)
        self.assertIn("bad HTML", out)


class TimeLimitTests(unittest.TestCase):
    """Calibre's time limit grows with the book, so a large book is not stopped while it is laid out."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.book = self.root / "book_doc.html"

    def limit_for(self, size):
        with open(self.book, "wb") as book:
            book.truncate(size)
        return calibre_html_publish.calibre_timeout(str(self.book))

    def test_the_limit_is_240_seconds_per_mb_and_at_least_600(self):
        self.assertEqual(self.limit_for(13), 600)
        self.assertEqual(self.limit_for(2_500_000), 600)
        self.assertEqual(self.limit_for(2_500_001), 601)
        # The size of the 1216-chunk test book, whose PDF took 322 seconds.
        self.assertEqual(self.limit_for(5_930_000), 1424)

    def run_main(self, *args):
        limits = []

        def calibre(cmd, timeout, env=None):
            limits.append(timeout)
            Path(cmd[2]).write_text("x", encoding="utf-8")
            return mock.Mock(returncode=0, stdout="", stderr="")

        out = io.StringIO()
        argv = ["calibre_html_publish.py", str(self.book), "-o", str(self.root / "book.pdf"),
                "--calibre", "/x/ebook-convert", *args]
        with mock.patch.object(sys, "argv", argv), \
                mock.patch.object(calibre_html_publish, "run_tree", side_effect=calibre), \
                contextlib.redirect_stdout(out):
            calibre_html_publish.main()
        return limits, out.getvalue()

    def test_without_timeout_the_limit_comes_from_the_size_and_a_given_one_is_kept(self):
        self.limit_for(5_000_000)
        limits, out = self.run_main()
        self.assertEqual(limits, [1200])
        self.assertIn("Timeout: 1200 seconds", out)
        self.assertEqual(self.run_main("--timeout", "30")[0], [30])


class WorkingDirectoryTests(unittest.TestCase):
    """Calibre reads from a directory of the run's own, which goes afterwards; nothing else is touched."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.book = self.root / "book_doc.html"
        self.assertTrue(_write_book_doc(self.book))
        (self.root / "images").mkdir()
        (self.root / "images" / "fig1.png").write_bytes(b"png")
        # The HTML each Calibre run read, and what was beside it then.
        self.seen = []

    def convert(self, calibre=None):
        def run(cmd, timeout, env=None):
            work = Path(cmd[1]).parent
            self.seen.append((Path(cmd[1]), sorted(p.relative_to(work).as_posix() for p in work.rglob("*"))))
            if calibre:
                return calibre(cmd)
            Path(cmd[2]).write_text("x", encoding="utf-8")
            return mock.Mock(returncode=0, stdout="", stderr="")

        out, err = io.StringIO(), io.StringIO()
        argv = ["calibre_html_publish.py", str(self.book), "-o", str(self.root / "book.docx")]
        with mock.patch.object(sys, "argv", argv), mock.patch.object(
            calibre_html_publish, "find_calibre_convert", return_value="ebook-convert"
        ), mock.patch.object(calibre_html_publish, "run_tree", side_effect=run), \
                contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            try:
                calibre_html_publish.main()
            except SystemExit as e:
                return e.code, out.getvalue(), err.getvalue()
        return 0, out.getvalue(), err.getvalue()

    def tree(self):
        return sorted(p.relative_to(self.root).as_posix() for p in self.root.rglob("*"))

    def test_a_directory_with_the_old_fixed_name_is_left_alone(self):
        # Earlier versions worked in <base>_conversion_temp, made with exist_ok
        # and removed with rmtree whatever was in it.
        old = self.root / "book_doc_conversion_temp"
        old.mkdir()
        (old / "keep.txt").write_text("keep", encoding="utf-8")
        before = self.tree()

        code, _, _ = self.convert()

        self.assertEqual(code, 0)
        self.assertEqual(self.tree(), sorted(before + ["book.docx"]))
        self.assertEqual((old / "keep.txt").read_text(encoding="utf-8"), "keep")
        html, beside = self.seen[0]
        self.assertEqual(html.parent.parent, self.root)
        self.assertTrue(html.parent.name.startswith("book_doc_conversion_"))
        self.assertNotEqual(html.parent, old)
        self.assertEqual(beside, ["images", "images/fig1.png", "work.html"])

    def test_each_run_works_in_a_new_directory_that_goes_afterwards(self):
        before = self.tree()
        for _ in range(2):
            self.assertEqual(self.convert()[0], 0)
        first, second = (html.parent for html, _ in self.seen)
        self.assertNotEqual(first, second)
        self.assertEqual(self.tree(), sorted(before + ["book.docx"]))

    def test_the_working_directory_goes_when_the_conversion_fails(self):
        def fails(cmd):
            return mock.Mock(returncode=1, stdout="", stderr="Calibre failed")

        def crashes(cmd):
            raise OSError("ebook-convert crashed")

        def is_interrupted(cmd):
            raise KeyboardInterrupt

        before = self.tree()
        for calibre in [fails, crashes, is_interrupted]:
            with self.subTest(calibre=calibre.__name__):
                code, _, _ = self.convert(calibre)
                self.assertEqual(code, 1)
                self.assertEqual(self.tree(), before)

    def test_a_directory_put_in_place_of_the_working_directory_is_left(self):
        def swap(cmd):
            work = Path(cmd[1]).parent
            work.rename(self.root / "moved")
            work.mkdir()
            (work / "theirs.txt").write_text("theirs", encoding="utf-8")
            Path(cmd[2]).write_text("x", encoding="utf-8")
            return mock.Mock(returncode=0, stdout="", stderr="")

        code, out, _ = self.convert(swap)

        # What Calibre wrote went into the directory put in its place, so
        # there is no finished file to rename over the output.
        self.assertEqual(code, 1)
        self.assertFalse((self.root / "book.docx").exists())
        work = self.seen[0][0].parent
        self.assertEqual(sorted(p.name for p in work.iterdir()), ["book.docx", "theirs.txt"])
        self.assertIn(f"Warning: {work} was left as it is", out)
        # The run's own directory, emptied through the descriptor it held.
        self.assertEqual(list((self.root / "moved").iterdir()), [])

    def test_calibre_writes_under_the_output_name_in_the_working_directory(self):
        (self.root / "book.docx").write_text("earlier", encoding="utf-8")
        before = self.tree()
        written = []

        def calibre(cmd):
            written.append(Path(cmd[2]))
            Path(cmd[2]).write_text("new", encoding="utf-8")
            return mock.Mock(returncode=0, stdout="", stderr="")

        code, _, _ = self.convert(calibre)

        self.assertEqual(code, 0)
        # Calibre picks the format by the extension, so the name is kept.
        self.assertEqual(written[0].name, "book.docx")
        self.assertEqual(written[0].parent, self.seen[0][0].parent)
        self.assertEqual((self.root / "book.docx").read_text(encoding="utf-8"), "new")
        self.assertEqual(self.tree(), before)

    def test_a_failed_conversion_leaves_the_earlier_output_and_shows_calibres_output(self):
        (self.root / "book.docx").write_text("earlier", encoding="utf-8")
        before = self.tree()

        def half_written(cmd):
            Path(cmd[2]).write_text("half", encoding="utf-8")
            stderr = "".join(f"line {i}\n" for i in range(60)) + "Traceback: it broke\n"
            return mock.Mock(returncode=1, stdout="progress\n", stderr=stderr)

        code, out, err = self.convert(half_written)

        self.assertEqual(code, 1)
        self.assertEqual((self.root / "book.docx").read_text(encoding="utf-8"), "earlier")
        self.assertEqual(self.tree(), before)
        self.assertIn("failed with exit status 1", out)
        self.assertIn("progress", out)
        self.assertNotIn("Traceback: it broke", out)
        self.assertIn("Traceback: it broke", err)
        self.assertNotIn("line 10\n", err)
        self.assertNotIn("progress", err)

    def test_a_full_stderr_tail_cannot_crowd_out_a_failure_on_stdout(self):
        def fails(cmd):
            return calibre_runner.Result(7, "Could not load chapter\n", "end".rjust(calibre_runner.LOG_BYTES, "x"))

        code, out, err = self.convert(fails)
        self.assertEqual(code, 1)
        # The parent retains only the last LOG_BYTES of each stream.
        tail = out.encode()[-calibre_runner.LOG_BYTES:]
        self.assertIn(b"Could not load chapter", tail)
        self.assertIn(b"failed with exit status 7", tail)
        self.assertTrue(err.endswith("xxxend\n"))

    def test_a_conversion_that_times_out_exits_with_its_own_status_and_shows_calibres_output(self):
        before = self.tree()

        def hangs(cmd):
            Path(cmd[2]).write_text("half", encoding="utf-8")
            stdout = "Rendering 1 HTML files\n" + "".join(f"progress {i}\n" for i in range(60))
            stderr = "".join(f"js: warning {i}\n" for i in range(60))
            raise calibre_runner.TimedOut(600, stdout, stderr + "V8 process OOM (Oilpan: Unprotecting memory.).\n")

        code, out, err = self.convert(hangs)

        self.assertEqual(code, calibre_html_publish.EXIT_TIMED_OUT)
        self.assertEqual(self.tree(), before)
        # merge_and_build.py shows only the tail of this output; the reason must be in it.
        tail = "\n".join(out.splitlines()[-merge_and_build.PUBLISH_OUTPUT_LINES:])
        self.assertIn("still converting after 600 seconds", tail)
        self.assertIn("V8 process OOM", err)
        self.assertIn("progress 59", tail)
        self.assertNotIn("progress 10\n", out)
        self.assertNotIn("js: warning 10\n", err)

    def test_an_empty_file_is_not_a_finished_conversion(self):
        (self.root / "book.docx").write_text("earlier", encoding="utf-8")
        before = self.tree()

        def empty(cmd):
            Path(cmd[2]).write_bytes(b"")
            return mock.Mock(returncode=0, stdout="", stderr="")

        code, out, _ = self.convert(empty)

        self.assertEqual(code, 1)
        self.assertEqual((self.root / "book.docx").read_text(encoding="utf-8"), "earlier")
        self.assertEqual(self.tree(), before)
        self.assertIn("the DOCX file it wrote is empty", out)

    def test_an_ebook_convert_given_by_the_caller_is_not_looked_for_again(self):
        argv = ["calibre_html_publish.py", str(self.book), "-o", str(self.root / "book.docx"),
                "--calibre", "/given/ebook-convert"]
        commands = []

        def calibre(cmd, timeout, env=None):
            commands.append(cmd)
            Path(cmd[2]).write_text("x", encoding="utf-8")
            return mock.Mock(returncode=0, stdout="", stderr="")

        with mock.patch.object(sys, "argv", argv), \
                mock.patch.object(calibre_html_publish, "find_calibre_convert") as find, \
                mock.patch.object(calibre_html_publish, "run_tree", side_effect=calibre), \
                contextlib.redirect_stdout(io.StringIO()):
            calibre_html_publish.main()
        find.assert_not_called()
        self.assertEqual(commands[0][0], "/given/ebook-convert")

    def run_main_finding(self, **find):
        out = io.StringIO()
        argv = ["calibre_html_publish.py", str(self.book), "-o", str(self.root / "book.pdf")]
        before = self.tree()
        with mock.patch.object(sys, "argv", argv), \
                mock.patch.object(calibre_html_publish, "find_calibre_convert", **find), \
                mock.patch.object(calibre_html_publish, "run_tree") as run_mock, \
                contextlib.redirect_stdout(out), self.assertRaises(SystemExit) as raised:
            calibre_html_publish.main()
        run_mock.assert_not_called()
        self.assertEqual(self.tree(), before)
        return raised.exception.code, out.getvalue()

    def test_without_calibre_it_exits_with_its_own_status(self):
        code, out = self.run_main_finding(return_value=None)
        self.assertEqual(code, calibre_html_publish.EXIT_NO_CALIBRE)
        self.assertIn("Calibre ebook-convert not found. Please install Calibre", out)

    def test_a_calibre_that_does_not_run_is_a_failure_not_a_missing_calibre(self):
        problem = calibre_runner.CalibreProblem("Calibre's ebook-convert is installed but does not run: "
                                         "/x/ebook-convert did not answer --version within 10 seconds")
        code, out = self.run_main_finding(side_effect=problem)
        self.assertEqual(code, 1)
        self.assertIn("/x/ebook-convert did not answer --version within 10 seconds", out)
        self.assertNotIn("Please install", out)
