"""Find Calibre's ebook-convert, and run programs so that what they start ends with the call.

run_tree() starts the program in a session of its own (setsid), so the program
and every process it starts share one process group that no terminal sends
signals to: the terminal's Ctrl+C reaches only this Python process. When the
call ends (the program exits, the time runs out, Ctrl+C, SIGTERM or SIGHUP
arrives, also while the program is being started, or another exception is
raised while it waits), run_tree() kills the group with SIGKILL and returns or
raises only after no process of the group is left, except in the first case
under Not covered. A caller that removes a working directory afterwards, or
starts the next conversion, therefore finds nothing of the last one still
running, also when ebook-convert on PATH is a wrapper script that runs Calibre
without exec. A signal that arrives while the group is being ended is raised
once it is gone, in place of the result, unless a signal is already being
passed on.

Not covered: a signal that arrives in the few instructions between another
exception ending the wait and the start of the cleanup, which then skips the
cleanup and leaves the group running (closing it needs handlers that only note
signals and a wait that polls for them); a process that leaves the group itself
(setsid or setpgid; Calibre does not); this process being killed with SIGKILL,
which no code can follow up; and a killed process that stays a zombie because
PID 1 does not reap orphans, which is warned about after GROUP_EXIT_WAIT
seconds. After the program exits by itself, the group is killed once its leader
is reaped; POSIX keeps a process group ID from being reused while the group has
members, so this reaches only the group's own leftovers unless the ID is reused
for a new group in between, which needs the PID counter to wrap around first.

POSIX only, like the scripts that use it: they exit at once on native Windows.
There a port would put the program in a Job Object with
JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE (or start it with CREATE_NEW_PROCESS_GROUP
and stop it with taskkill /T /F), and catch CTRL_C_EVENT.
"""

import collections
import contextlib
import os
import signal
import subprocess
import sys
import tempfile
import threading
import time

# Where Calibre puts ebook-convert, tried after the ones on PATH.
CALIBRE_LOCATIONS = (
    "/Applications/calibre.app/Contents/MacOS/ebook-convert",
    "/usr/bin/ebook-convert",
    "/usr/local/bin/ebook-convert",
)
CALIBRE_PROBE_TIMEOUT = 10
# How long, after the group was sent SIGKILL, to wait for its processes to be gone.
GROUP_EXIT_WAIT = 10
TERMINATING_SIGNALS = (signal.SIGTERM, signal.SIGHUP)

Result = collections.namedtuple("Result", "returncode stdout stderr")


class CalibreProblem(Exception):
    """ebook-convert is installed but does not run; the message says which one and why."""


class TimedOut(Exception):
    """The program was still running after the timeout; it and everything it started are gone."""

    def __init__(self, timeout, stdout, stderr):
        super().__init__(f"still running after {timeout} seconds")
        self.timeout, self.stdout, self.stderr = timeout, stdout, stderr


class Terminated(SystemExit):
    """SIGTERM or SIGHUP arrived during run_tree(); exits with 128 + the signal number, as the signal would."""

    def __init__(self, signum):
        super().__init__(128 + signum)
        self.signum = signum


def _signal_exception(signum):
    return KeyboardInterrupt() if signum == signal.SIGINT else Terminated(signum)


class _Signals:
    """While installed, SIGINT, SIGTERM and SIGHUP are noted; between start_raising() and
    stop_raising() the first one raises, and the others wait for the group to be gone."""

    def __init__(self):
        self.raising = False
        self.arrived = []

    def __call__(self, signum, frame):
        if self.raising:
            self.raising = False
            raise _signal_exception(signum)
        self.arrived.append(signum)

    def start_raising(self):
        """Raise for a signal that arrived before, or for the next one."""
        self.raising = True
        if self.arrived:
            self.raising = False
            raise _signal_exception(self.arrived.pop(0))

    def stop_raising(self):
        self.raising = False


@contextlib.contextmanager
def _signals():
    """Install a _Signals for the signals whose handling is Python's default.

    On exit, a signal that arrived without raising is raised, in place of
    whatever else the block raised, unless that was already a signal's
    KeyboardInterrupt or Terminated: a second Ctrl+C is not raised again,
    and SIGINT does not take the place of SIGTERM's exit status.
    """
    signals = _Signals()
    saved = {}
    if threading.current_thread() is threading.main_thread():
        for signum in (signal.SIGINT, *TERMINATING_SIGNALS):
            default = signal.default_int_handler if signum == signal.SIGINT else signal.SIG_DFL
            if signal.getsignal(signum) is default:
                saved[signum] = signal.signal(signum, signals)
    passing_signal = False
    try:
        yield signals
    except (KeyboardInterrupt, Terminated):
        passing_signal = True
        raise
    finally:
        # SIGINT last: once it is Python's again, a Ctrl+C raises at once,
        # which would otherwise leave SIGTERM's and SIGHUP's still installed.
        for signum, handler in reversed(list(saved.items())):
            signal.signal(signum, handler)
        if signals.arrived and not passing_signal:
            raise _signal_exception(signals.arrived[0])


def _killpg(pgid, signum):
    try:
        os.killpg(pgid, signum)
    except ProcessLookupError:
        pass


def _group_exists(pgid):
    try:
        os.killpg(pgid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def _end_group(proc, abandoned, stop_signal, stop_wait):
    """Kill proc's process group and wait until it is gone.

    When proc is abandoned while running, the group gets stop_signal first and
    proc up to stop_wait seconds to exit by itself.
    """
    if abandoned and stop_wait:
        _killpg(proc.pid, stop_signal)
        try:
            proc.wait(stop_wait)
        except subprocess.TimeoutExpired:
            pass
    _killpg(proc.pid, signal.SIGKILL)
    proc.wait()
    deadline = time.monotonic() + GROUP_EXIT_WAIT
    while _group_exists(proc.pid):
        if time.monotonic() > deadline:
            print(f"Warning: processes started by {proc.args[0]} were still listed {GROUP_EXIT_WAIT} seconds "
                  "after they were killed", file=sys.stderr)
            return
        time.sleep(0.02)


def _read(output):
    output.seek(0)
    return output.read().decode("utf-8", errors="replace")


def run_tree(cmd, timeout=None, *, env=None, stop_signal=signal.SIGKILL, stop_wait=0):
    """Run cmd in a session of its own and return Result(returncode, stdout, stderr), as text.

    Raises TimedOut after timeout seconds, and passes on whatever else ends
    the wait, KeyboardInterrupt and Terminated included; either way the
    process group is gone first (see the module docstring). Output bytes that
    are not UTF-8 are replaced, never raised about.
    """
    with tempfile.TemporaryFile() as out, tempfile.TemporaryFile() as err, _signals() as signals:
        # A signal raises only once proc is set and inside the try, so the
        # finally always has the group to end.
        proc = None
        abandoned = timed_out = True
        try:
            proc = subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=out, stderr=err,
                                    env=env, start_new_session=True)
            try:
                signals.start_raising()
                proc.wait(timeout)
                signals.stop_raising()
                abandoned = timed_out = False
            except subprocess.TimeoutExpired:
                signals.stop_raising()
        finally:
            # Whatever ended the wait, a signal from here on waits for the group to be gone.
            signals.stop_raising()
            if proc is not None:
                _end_group(proc, abandoned, stop_signal, stop_wait)
        if timed_out:
            raise TimedOut(timeout, _read(out), _read(err))
        return Result(proc.returncode, _read(out), _read(err))


def _calibre_problem(path):
    """Why path does not answer `--version`, or None if it does."""
    try:
        result = run_tree([path, "--version"], CALIBRE_PROBE_TIMEOUT)
    except TimedOut:
        return f"did not answer --version within {CALIBRE_PROBE_TIMEOUT} seconds"
    except OSError as e:
        return f"could not be started ({e.strerror or e})"
    if result.returncode != 0:
        said = (result.stderr.strip() or result.stdout.strip()).splitlines()
        return f"exited with status {result.returncode} on --version" + (f": {said[-1]}" if said else "")
    return None


def _candidates():
    for directory in os.environ.get("PATH", os.defpath).split(os.pathsep):
        if directory:
            yield os.path.join(directory, "ebook-convert")
    yield from CALIBRE_LOCATIONS


def find_calibre_convert():
    """Return the path of an ebook-convert that runs, or None if none is installed.

    Each ebook-convert on PATH comes first, in PATH order, then
    CALIBRE_LOCATIONS. One that is there but does not answer `--version` is
    skipped with a warning; if every one found is like that, CalibreProblem
    names each and says what went wrong.
    """
    seen, problems = set(), []
    for path in _candidates():
        if not os.path.isfile(path) or not os.access(path, os.X_OK) or os.path.realpath(path) in seen:
            continue
        seen.add(os.path.realpath(path))
        problem = _calibre_problem(path)
        if problem:
            problems.append(f"{path} {problem}")
            continue
        for found in problems:
            print(f"Warning: skipped Calibre's ebook-convert at {found}")
        print(f"Found Calibre ebook-convert: {path}")
        return path
    if problems:
        raise CalibreProblem(
            "Calibre's ebook-convert is installed but does not run: " + "; ".join(problems)
            + ". Run it with --version yourself to see why, or reinstall Calibre.")
    return None
