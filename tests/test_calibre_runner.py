import process_guard  # noqa: F401  first, so it guards every process the tests below start
import contextlib
import fcntl
import io
import os
import signal
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

SCRIPT_DIR = Path(__file__).resolve().parents[1] / "scripts"
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

import calibre_html_publish  # noqa: E402
import calibre_runner  # noqa: E402
import convert  # noqa: E402

# Only the parent should see these. The fake reads its instructions from
# files in its own temporary directory and records the names it inherited.
SENTINELS = {"FAKE_API_KEY": "private", "RECORD_UNRELATED": "private"}

# A stand-in for Calibre. Before it acts, it starts a process of its own,
# as Calibre starts its renderer. Both hold a shared lock on "lock", which
# can be taken exclusively only once neither runs any more. "started" gets
# the child's PID. The modes that hang create "ready" once that process
# runs and, in "hang", its V8 line is written.
FAKE_CALIBRE = r'''
import fcntl, os, signal, subprocess, sys, time
from pathlib import Path

args = sys.argv[1:]
root = Path(__file__).resolve().parent.parent
mode = (root / ("version_mode" if args[:1] == ["--version"] else "mode")).read_text(encoding="utf-8")
lock = open(root / "lock", "a")
fcntl.flock(lock, fcntl.LOCK_SH)
child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(300)"], pass_fds=[lock.fileno()],
                         stdin=subprocess.DEVNULL)
with open(root / "started", "a") as started:
    started.write(f"{child.pid}\n")


def ancestor(level):
    pid = os.getpid()
    for _ in range(level):
        pid = int(subprocess.check_output(["ps", "-o", "ppid=", "-p", str(pid)]).strip())
    return pid


def write_output(text):
    if args[:1] != ["--version"]:
        with open(args[1], "w") as output:
            output.write(text)


if mode == "ok":
    (root / "environment").write_text("\n".join(sorted(os.environ)), encoding="utf-8")
    print("ebook-convert (calibre 9.0.0)" if args[:1] == ["--version"] else "Output saved")
    write_output("made")
elif mode == "verbose":
    for stream, name in ((sys.stdout, "stdout"), (sys.stderr, "stderr")):
        print(name + "-start" + "x" * (2 * 1024 * 1024) + name + "-end", file=stream, flush=True)
elif mode == "fail":
    write_output("half")
    sys.stdout.write("Rendering 1 HTML files\n")
    sys.stdout.flush()
    sys.stderr.buffer.write(b"bad \xff\xfe bytes\nTraceback: it broke\n")
    sys.exit(1)
elif mode == "hang":
    write_output("half")
    sys.stderr.write("V8 process OOM (Oilpan: Unprotecting memory.).\n")
    sys.stderr.flush()
    (root / "ready").touch()
    time.sleep(300)
elif mode.startswith("signal:"):
    _, name, level = mode.split(":")
    write_output("half")
    print("rendering before signal", flush=True)
    print("diagnostic before signal", file=sys.stderr, flush=True)
    os.kill(ancestor(int(level)), getattr(signal, "SIG" + name))
    time.sleep(300)
elif mode == "hang-stopped":
    def clean_up(signum, frame):
        (root / "cleaned").touch()
        sys.exit(1)
    signal.signal(signal.SIGTERM, clean_up)
    (root / "ready").touch()
    os.kill(os.getpid(), signal.SIGSTOP)
    time.sleep(300)
elif mode == "cleanup-on-int":
    def clean_up(signum, frame):
        # Even during the grace period, the parent must drain both pipes.
        sys.stderr.buffer.write(b"x" * (2 * 1024 * 1024))
        sys.stderr.flush()
        time.sleep(0.5)
        (root / "cleaned").touch()
        sys.exit(1)
    signal.signal(signal.SIGINT, clean_up)
    os.kill(ancestor(1), signal.SIGINT)
    time.sleep(300)
elif mode == "hang-then-term-runner-on-int":
    def clean_up(signum, frame):
        os.kill(ancestor(1), signal.SIGTERM)
        time.sleep(0.5)
        (root / "cleaned").touch()
        sys.exit(1)
    signal.signal(signal.SIGINT, clean_up)
    (root / "ready").touch()
    time.sleep(300)
elif mode.startswith("signal-then-on-int:"):
    _, first, second = mode.split(":")
    def clean_up(signum, frame):
        os.kill(ancestor(1), getattr(signal, "SIG" + second))
        time.sleep(0.5)
        (root / "cleaned").touch()
        sys.exit(1)
    signal.signal(signal.SIGINT, clean_up)
    os.kill(ancestor(1), getattr(signal, "SIG" + first))
    time.sleep(300)
'''


class FakeCalibre:
    """A bin directory with ebook-convert in it, either the fake itself or a wrapper that runs it without exec."""

    def __init__(self, root, wrapper=True):
        self.root = root
        self.bin = root / "bin"
        self.bin.mkdir()
        self.lock = root / "lock"
        self.started = root / "started"
        self.cleaned = root / "cleaned"
        self.ready = root / "ready"
        self.path = self.bin / "ebook-convert"
        if wrapper:
            fake = self.bin / "fake_calibre.py"
            fake.write_text(FAKE_CALIBRE, encoding="utf-8")
            self.path.write_text(f'#!/bin/sh\n"{sys.executable}" "{fake}" "$@"\n', encoding="utf-8")
        else:
            self.path.write_text(f"#!{sys.executable}\n" + FAKE_CALIBRE, encoding="utf-8")
        self.path.chmod(0o755)

    def configure(self, mode="ok", version_mode="ok"):
        (self.root / "mode").write_text(mode, encoding="utf-8")
        (self.root / "version_mode").write_text(version_mode, encoding="utf-8")

    def assert_filtered_environment(self, test):
        names = set((self.root / "environment").read_text(encoding="utf-8").splitlines())
        test.assertFalse(names.intersection(SENTINELS))
        test.assertLessEqual({"PATH", "HOME", "TMPDIR", "XDG_CONFIG_HOME", "XDG_CACHE_HOME"}, names)

    def assert_all_ended(self, test, mode="ok"):
        """No process of the fake runs any more; it must have started its own, unless it hung and was not ready."""
        if not mode.startswith("hang") or self.ready.is_file():
            test.assertTrue(self.started.is_file() and self.started.read_text().strip(),
                            "the fake Calibre did not get to start its own process")
        with open(self.lock, "a") as lock:
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                test.fail("a process the fake Calibre started is still running")


# Timeouts for a fake that hangs, tried in turn until the fake was ready before
# the timeout ended it, so that a slow machine makes a test slower, not failed.
HANG_TIMEOUTS = (2, 4, 8, 16, 32, 64)


def until_ready(root, attempt, wrapper=True):
    """Return attempt(calibre, timeout), for a new FakeCalibre under root and each of HANG_TIMEOUTS in turn,
    from the first attempt whose fake was ready."""
    for timeout in HANG_TIMEOUTS:
        calibre = FakeCalibre(Path(tempfile.mkdtemp(dir=root)), wrapper)
        returned = attempt(calibre, timeout)
        if calibre.ready.is_file():
            return timeout, returned
    raise AssertionError(f"the fake Calibre was not ready within {HANG_TIMEOUTS[-1]} seconds")


@contextlib.contextmanager
def python_signal_handling():
    """Python's own handling of SIGINT, SIGTERM and SIGHUP, whatever ran the tests set."""
    saved = {signum: signal.getsignal(signum) for signum in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP)}
    signal.signal(signal.SIGINT, signal.default_int_handler)
    signal.signal(signal.SIGTERM, signal.SIG_DFL)
    signal.signal(signal.SIGHUP, signal.SIG_DFL)
    try:
        yield
    finally:
        for signum, handler in saved.items():
            signal.signal(signum, handler)


class RunTreeTests(unittest.TestCase):
    """However a run_tree() call ends, every process the program started has ended first."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.output = self.root / "book.pdf"

    def run_tree(self, mode, wrapper=True, calibre=None, **kwargs):
        calibre = calibre or FakeCalibre(self.root, wrapper)
        calibre.configure(mode)
        with process_guard.library_processes("ebook-convert", env=SENTINELS), python_signal_handling():
            try:
                return calibre, calibre_runner.run_tree([str(calibre.path), "in.html", str(self.output)], **kwargs)
            except BaseException as e:
                calibre.assert_all_ended(self, mode)
                raise e

    def test_a_timeout_ends_every_process_the_program_started(self):
        def attempt(calibre, timeout):
            with self.assertRaises(calibre_runner.TimedOut) as raised:
                self.run_tree("hang", calibre=calibre, timeout=timeout)
            return raised.exception

        _, timed_out = until_ready(self.root, attempt)
        self.assertIn("V8 process OOM", timed_out.stderr)

    def test_a_failure_ends_the_tree_and_undecodable_output_is_replaced(self):
        calibre, result = self.run_tree("fail", timeout=60)
        calibre.assert_all_ended(self)
        self.assertEqual(result.returncode, 1)
        self.assertEqual(result.stdout, "Rendering 1 HTML files\n")
        self.assertEqual(result.stderr, "bad \ufffd\ufffd bytes\nTraceback: it broke\n")

    def test_large_logs_are_drained_and_only_the_tail_of_each_stream_is_kept(self):
        calibre, result = self.run_tree("verbose", timeout=30)
        calibre.assert_all_ended(self)
        self.assertEqual(result.returncode, 0)
        for name, log in (("stdout", result.stdout), ("stderr", result.stderr)):
            with self.subTest(stream=name):
                self.assertEqual(len(log), calibre_runner.LOG_BYTES)
                self.assertTrue(log.endswith(name + "-end\n"))
                self.assertNotIn(name + "-start", log)

    def test_document_output_stays_complete_while_its_diagnostics_are_bounded(self):
        calibre, result = self.run_tree("verbose", timeout=30, document=True)
        calibre.assert_all_ended(self)
        self.assertEqual(result.returncode, 0)
        self.assertEqual(result.stdout, "stdout-start" + "x" * (2 * 1024 * 1024) + "stdout-end\n")
        self.assertEqual(len(result.stderr), calibre_runner.LOG_BYTES)
        self.assertTrue(result.stderr.endswith("stderr-end\n"))

    def test_what_a_successful_program_leaves_running_is_ended(self):
        calibre, result = self.run_tree("ok", timeout=60)
        calibre.assert_all_ended(self)
        self.assertEqual(result.returncode, 0)
        self.assertEqual(self.output.read_text(encoding="utf-8"), "made")
        calibre.assert_filtered_environment(self)

    def test_an_interrupt_ends_the_tree_before_it_is_passed_on(self):
        # The fake runs under a wrapper, so its runner is two levels up.
        cases = [("INT", KeyboardInterrupt, None), ("TERM", calibre_runner.Terminated, 128 + signal.SIGTERM),
                 ("HUP", calibre_runner.Terminated, 128 + signal.SIGHUP)]
        for name, raised_type, code in cases:
            with self.subTest(signal=name):
                self.setUp()
                with self.assertRaises(raised_type) as raised:
                    self.run_tree(f"signal:{name}:2", timeout=60)
                if code is not None:
                    self.assertEqual(raised.exception.code, code)

    def test_an_abandoned_program_gets_the_stop_signal_and_time_to_clean_up(self):
        with self.assertRaises(KeyboardInterrupt):
            self.run_tree("cleanup-on-int", wrapper=False, timeout=60, stop_signal=signal.SIGINT, stop_wait=30)
        self.assertTrue((self.root / "cleaned").is_file())

    def test_a_stopped_publisher_is_resumed_to_handle_the_cleanup_request(self):
        def attempt(calibre, timeout):
            with self.assertRaises(calibre_runner.TimedOut):
                self.run_tree("hang-stopped", calibre=calibre, timeout=timeout,
                              stop_signal=signal.SIGTERM, stop_wait=5)
            return calibre

        _, calibre = until_ready(self.root, attempt, wrapper=False)
        self.assertTrue(calibre.cleaned.is_file())

    def test_a_signal_during_cleanup_keeps_both_diagnostic_tails(self):
        end_group = calibre_runner._end_group

        def interrupt(*args):
            signal.raise_signal(signal.SIGINT)
            end_group(*args)

        with mock.patch.object(calibre_runner, "_end_group", side_effect=interrupt), \
                self.assertRaises(KeyboardInterrupt) as raised:
            self.run_tree("fail", timeout=60)
        self.assertIn("Rendering 1 HTML files", raised.exception.stdout)
        self.assertIn("Traceback: it broke", raised.exception.stderr)

    def test_a_signal_before_the_wait_begins_ends_the_tree_before_it_is_passed_on(self):
        # The signal arrives once the program runs, before run_tree() waits
        # for it: where one that arrived during Popen also ends up.
        start_raising = calibre_runner._Signals.start_raising
        for name, raised_type in [("INT", KeyboardInterrupt), ("TERM", calibre_runner.Terminated)]:
            with self.subTest(signal=name):
                self.setUp()
                calibre = FakeCalibre(self.root)

                def signal_then_start_raising(signals):
                    deadline = time.monotonic() + 60
                    while not calibre.ready.is_file():
                        self.assertLess(time.monotonic(), deadline, "the fake Calibre was not ready")
                        time.sleep(0.02)
                    os.kill(os.getpid(), getattr(signal, "SIG" + name))
                    start_raising(signals)

                with mock.patch.object(calibre_runner._Signals, "start_raising", signal_then_start_raising), \
                        self.assertRaises(raised_type):
                    self.run_tree("hang", calibre=calibre, timeout=60)
                self.assertTrue(calibre.ready.is_file())

    def test_a_signal_is_held_until_the_wait_begins_and_raised_then(self):
        signals = calibre_runner._Signals()
        signals(signal.SIGTERM, None)
        with self.assertRaises(calibre_runner.Terminated) as raised:
            signals.start_raising()
        self.assertEqual(raised.exception.code, 128 + signal.SIGTERM)
        signals.start_raising()
        with self.assertRaises(KeyboardInterrupt):
            signals(signal.SIGINT, None)
        signals(signal.SIGHUP, None)
        self.assertEqual(signals.arrived, [signal.SIGHUP])

    def test_another_exception_while_waiting_ends_the_tree_before_it_is_passed_on(self):
        def raise_error(signum, frame):
            raise RuntimeError("raised while waiting")

        saved = signal.signal(signal.SIGUSR1, raise_error)
        self.addCleanup(signal.signal, signal.SIGUSR1, saved)
        with self.assertRaisesRegex(RuntimeError, "raised while waiting"):
            self.run_tree("signal:USR1:2", timeout=60)

    def test_a_signal_while_the_tree_is_being_ended_is_passed_on_once_it_is_gone(self):
        # The timeout sends the fake SIGINT, and the fake sends SIGTERM back
        # before it finishes cleaning up.
        def attempt(calibre, timeout):
            with self.assertRaises((calibre_runner.Terminated, calibre_runner.TimedOut)) as raised:
                self.run_tree("hang-then-term-runner-on-int", calibre=calibre, timeout=timeout,
                              stop_signal=signal.SIGINT, stop_wait=30)
            return calibre, raised.exception

        _, (calibre, raised) = until_ready(self.root, attempt, wrapper=False)
        self.assertIsInstance(raised, calibre_runner.Terminated)
        self.assertEqual(raised.code, 128 + signal.SIGTERM)
        self.assertTrue(calibre.cleaned.is_file())

    def run_signal_then_on_int(self, first, second, raised_type):
        """The fake sends its runner first; the stop signal, SIGINT, makes it send second before it cleans up."""
        with self.assertRaises(raised_type) as raised:
            self.run_tree(f"signal-then-on-int:{first}:{second}", wrapper=False, timeout=60,
                          stop_signal=signal.SIGINT, stop_wait=30)
        self.assertTrue((self.root / "cleaned").is_file())
        return raised.exception

    def test_a_second_interrupt_while_the_tree_is_being_ended_is_not_raised_again(self):
        raised = self.run_signal_then_on_int("INT", "INT", KeyboardInterrupt)
        self.assertIsNone(raised.__context__)

    def test_an_interrupt_while_the_tree_is_being_ended_keeps_sigterms_exit_status(self):
        raised = self.run_signal_then_on_int("TERM", "INT", calibre_runner.Terminated)
        self.assertEqual(raised.code, 128 + signal.SIGTERM)

    def test_a_signal_after_another_exception_waits_for_the_tree_to_be_gone(self):
        def raise_error(signum, frame):
            raise RuntimeError("raised while waiting")

        saved = signal.signal(signal.SIGUSR1, raise_error)
        self.addCleanup(signal.signal, signal.SIGUSR1, saved)
        raised = self.run_signal_then_on_int("USR1", "INT", KeyboardInterrupt)
        self.assertIsInstance(raised.__context__, RuntimeError)


class CalibreProbeTests(unittest.TestCase):
    """`ebook-convert --version`, the probe, ends its process tree too and never crashes on what it reads."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.calibre = FakeCalibre(self.root)

    def probe(self, version_mode, calibre=None, timeout=2):
        calibre = calibre or self.calibre
        calibre.configure(version_mode=version_mode)
        with process_guard.library_processes("ebook-convert", env=SENTINELS), \
                mock.patch.object(calibre_runner, "CALIBRE_PROBE_TIMEOUT", timeout):
            problem = calibre_runner._calibre_problem(str(calibre.path))
        calibre.assert_all_ended(self, version_mode)
        return problem

    def test_a_probe_that_hangs_is_stopped_with_everything_it_started(self):
        def attempt(calibre, timeout):
            self.assertEqual(self.probe("hang", calibre, timeout), f"did not answer --version within {timeout} seconds")

        until_ready(self.root, attempt)

    def test_a_probe_that_fails_says_why_whatever_bytes_it_wrote(self):
        self.assertEqual(self.probe("fail"), "exited with status 1 on --version: Traceback: it broke")

    def test_a_probe_that_answers_is_no_problem(self):
        self.assertIsNone(self.probe("ok"))
        self.calibre.assert_filtered_environment(self)

    def test_the_reason_comes_from_stdout_when_stderr_is_blank(self):
        result = calibre_runner.Result(2, "missing library\n", "\n")
        with mock.patch.object(calibre_runner, "run_tree", return_value=result):
            self.assertEqual(calibre_runner._calibre_problem("/x/ebook-convert"),
                             "exited with status 2 on --version: missing library")

    def test_a_program_that_cannot_be_started_is_named_with_the_reason(self):
        with mock.patch.object(calibre_runner, "run_tree", side_effect=PermissionError(13, "Permission denied")):
            self.assertEqual(calibre_runner._calibre_problem("/x/ebook-convert"),
                             "could not be started (Permission denied)")


class FindCalibreTests(unittest.TestCase):
    """Which ebook-convert is used, and what is said when none works."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.problems = {}
        self.probed = []

    def calibre(self, directory, problem=None, executable=True):
        path = self.root / directory / "ebook-convert"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("#!/bin/sh\n", encoding="utf-8")
        path.chmod(0o755 if executable else 0o644)
        self.problems[str(path)] = problem
        return str(path)

    def find(self, path_dirs, locations):
        def probe(path):
            self.probed.append(path)
            return self.problems[path]

        out = io.StringIO()
        path = os.pathsep.join(str(self.root / d) for d in path_dirs)
        with mock.patch.dict(os.environ, {"PATH": path}), \
                mock.patch.object(calibre_runner, "CALIBRE_LOCATIONS", tuple(locations)), \
                mock.patch.object(calibre_runner, "_calibre_problem", side_effect=probe), \
                contextlib.redirect_stdout(out):
            found = calibre_runner.find_calibre_convert()
        return found, out.getvalue()

    def test_path_comes_before_the_usual_locations(self):
        on_path = self.calibre("bin")
        usual = self.calibre("usr/bin")
        self.assertEqual(self.find(["bin"], [usual])[0], on_path)
        self.assertEqual(self.probed, [on_path])

    def test_tool_lookup_and_child_environments_skip_implicit_working_directory(self):
        with process_guard.library_processes("ebook-convert"):
            Path("ebook-convert").symlink_to(sys.executable)
            Path("docling").symlink_to(sys.executable)
            trusted = self.calibre("bin")
            parser = self.root / "bin" / "docling"
            parser.symlink_to(sys.executable)
            path = os.pathsep.join(("", ".", str(Path.cwd()), str(parser.parent)))
            with mock.patch.dict(os.environ, {"PATH": path}), \
                    mock.patch.object(calibre_runner, "_calibre_problem", return_value=None) as probe, \
                    contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(calibre_runner.find_calibre_convert(), trusted)
                probe.assert_called_once_with(trusted)
                self.assertEqual(calibre_runner.find_on_path("docling"), str(parser))
                for env in (calibre_runner.calibre_environment(), calibre_runner.publisher_environment(),
                            calibre_runner.parser_environment()):
                    self.assertEqual(env["PATH"], str(parser.parent))

    def test_a_tool_found_only_in_a_skipped_place_is_named_and_not_run(self):
        with process_guard.library_processes("ebook-convert"), \
                mock.patch.object(calibre_runner, "CALIBRE_LOCATIONS", ()), \
                mock.patch.object(calibre_runner, "run_tree") as run:
            Path("tools").mkdir()
            Path("tools/ebook-convert").symlink_to(sys.executable)
            path = Path.cwd() / "tools/ebook-convert"
            for entry, note in (("tools", f"Warning: {path} was skipped"), (str(self.root), "")):
                with self.subTest(entry=entry), mock.patch.dict(os.environ, {"PATH": entry}), \
                        contextlib.redirect_stdout(io.StringIO()) as out:
                    self.assertIsNone(calibre_runner.find_calibre_convert())
                    self.assertEqual(out.getvalue()[:len(note)], note)
                    self.assertEqual(bool(out.getvalue()), bool(note))
            run.assert_not_called()

    def test_a_tool_the_search_can_use_is_never_called_skipped(self):
        with process_guard.library_processes("ebook-convert"):
            self.calibre("bin")
            with mock.patch.dict(os.environ, {"PATH": str(self.root / "bin")}):
                self.assertIsNone(calibre_runner.skipped_on_path("ebook-convert"))

    def test_a_broken_one_on_path_is_skipped_for_the_next_on_path(self):
        broken = self.calibre("wrapper", "did not answer --version within 10 seconds")
        second = self.calibre("opt/calibre")
        usual = self.calibre("usr/bin")
        found, out = self.find(["wrapper", "opt/calibre"], [usual])
        self.assertEqual(found, second)
        self.assertEqual(self.probed, [broken, second])
        self.assertIn(f"Warning: skipped Calibre's ebook-convert at {broken} did not answer --version", out)

    def test_a_file_that_is_not_executable_is_not_tried(self):
        self.calibre("bin", executable=False)
        usual = self.calibre("usr/bin")
        self.assertEqual(self.find(["bin"], [usual])[0], usual)
        self.assertEqual(self.probed, [usual])

    def test_none_installed_is_none(self):
        self.assertIsNone(self.find(["nowhere"], [str(self.root / "nowhere" / "ebook-convert")])[0])
        self.assertEqual(self.probed, [])

    def test_when_none_runs_the_error_names_each_and_why(self):
        broken = self.calibre("bin", "did not answer --version within 10 seconds")
        failing = self.calibre("usr/bin", "exited with status 1 on --version: no display")
        with self.assertRaises(calibre_runner.CalibreProblem) as raised:
            self.find(["bin"], [failing])
        message = str(raised.exception)
        self.assertIn(f"{broken} did not answer --version within 10 seconds", message)
        self.assertIn(f"{failing} exited with status 1 on --version: no display", message)

    def test_one_file_reached_two_ways_is_tried_once(self):
        usual = self.calibre("usr/bin", "did not answer --version within 10 seconds")
        (self.root / "bin").mkdir()
        os.symlink(usual, self.root / "bin" / "ebook-convert")
        self.problems[str(self.root / "bin" / "ebook-convert")] = self.problems[usual]
        with self.assertRaises(calibre_runner.CalibreProblem):
            self.find(["bin"], [usual])
        self.assertEqual(self.probed, [str(self.root / "bin" / "ebook-convert")])


class RequireCalibreTests(unittest.TestCase):
    """convert.py stops, saying whether Calibre is missing or does not run."""

    def require(self, **find):
        out = io.StringIO()
        with mock.patch.object(convert, "find_calibre_convert", **find), contextlib.redirect_stdout(out), \
                self.assertRaises(SystemExit) as raised:
            convert.require_calibre()
        return raised.exception.code, out.getvalue()

    def test_a_calibre_that_does_not_run_is_not_reported_as_missing(self):
        problem = calibre_runner.CalibreProblem("Calibre's ebook-convert is installed but does not run: "
                                                "/x/ebook-convert exited with status 1 on --version")
        code, out = self.require(side_effect=problem)
        self.assertEqual(code, 1)
        self.assertIn("/x/ebook-convert exited with status 1 on --version", out)
        self.assertNotIn("Please install", out)

    def test_a_missing_calibre_says_to_install_it(self):
        code, out = self.require(return_value=None)
        self.assertEqual(code, 1)
        self.assertIn("Please install Calibre", out)

    def test_an_htmlz_conversion_that_times_out_is_reported(self):
        out = io.StringIO()
        with mock.patch.object(convert, "run_tree", side_effect=calibre_runner.TimedOut(600, "", "")), \
                contextlib.redirect_stdout(out):
            self.assertFalse(convert.convert_to_htmlz("book.epub", "book.htmlz", "/x/ebook-convert"))
        self.assertIn("HTMLZ conversion timed out", out.getvalue())


class PublisherProcessTreeTests(unittest.TestCase):
    """calibre_html_publish.py, run as merge_and_build.py runs it: Calibre's tree is gone when it exits."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.out_dir = self.root / "temp"
        self.out_dir.mkdir()
        self.book = self.out_dir / "book_doc.html"
        self.book.write_text("<html><head><title>Book</title></head><body><h1>One</h1></body></html>",
                             encoding="utf-8")
        self.output = self.out_dir / "book.pdf"
        self.output.write_text("earlier", encoding="utf-8")

    def publish(self, mode, *args, calibre=None):
        calibre = calibre or FakeCalibre(self.root)
        calibre.configure(mode)
        result = process_guard.run_script("calibre_html_publish.py", self.book, "-o", self.output,
                                          "--calibre", calibre.path, *args, env=SENTINELS, timeout=180)
        calibre.assert_all_ended(self, mode)
        self.assertEqual(sorted(p.name for p in self.out_dir.iterdir()), ["book.pdf", "book_doc.html"])
        return result

    def test_a_timeout_exits_4_with_the_tree_gone_and_the_earlier_output_kept(self):
        def attempt(calibre, timeout):
            result = self.publish("hang", "--timeout", str(timeout), calibre=calibre)
            self.assertEqual(result.returncode, calibre_html_publish.EXIT_TIMED_OUT, result.stdout + result.stderr)
            self.assertEqual(self.output.read_text(encoding="utf-8"), "earlier")
            return result

        timeout, result = until_ready(self.root, attempt)
        self.assertIn("V8 process OOM", result.stderr)
        self.assertIn(f"still converting after {timeout} seconds", result.stdout)

    def test_a_failure_shows_calibres_reason_even_in_bytes_that_are_not_utf8(self):
        result = self.publish("fail")
        self.assertEqual(result.returncode, 1)
        self.assertEqual(self.output.read_text(encoding="utf-8"), "earlier")
        self.assertIn("bad \ufffd\ufffd bytes", result.stderr)
        self.assertIn("Traceback: it broke", result.stderr)
        self.assertIn("failed with exit status 1", result.stdout)

    def test_background_publisher_honors_stop_and_forwards_calibre_diagnostics(self):
        # Non-interactive shells can ignore SIGINT for background jobs. The
        # publisher still needs to accept the build's group cleanup request.
        with python_signal_handling():
            signal.signal(signal.SIGINT, signal.SIG_IGN)
            result = self.publish("signal:INT:2", "--timeout", "5")
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn("rendering before signal", result.stdout)
        self.assertIn("diagnostic before signal", result.stderr)
        self.assertNotIn("by user", result.stdout)
        self.assertEqual(self.output.read_bytes(), b"earlier")

    def test_signals_to_the_publisher_end_calibre_and_its_working_directory_first(self):
        # The fake runs under a wrapper, so the publisher is two levels up.
        for name, code in [("INT", 1), ("TERM", 128 + signal.SIGTERM), ("HUP", 128 + signal.SIGHUP)]:
            with self.subTest(signal=name):
                self.setUp()
                result = self.publish(f"signal:{name}:2")
                self.assertEqual(result.returncode, code, result.stdout + result.stderr)
                self.assertEqual(self.output.read_text(encoding="utf-8"), "earlier")

    def test_only_a_finished_conversion_replaces_the_output(self):
        calibre = FakeCalibre(self.root)
        result = self.publish("ok", calibre=calibre)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(self.output.read_text(encoding="utf-8"), "made")
        calibre.assert_filtered_environment(self)


if __name__ == "__main__":
    unittest.main()
