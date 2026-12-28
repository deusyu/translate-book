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
import errno
import importlib.util
import math
import os
import selectors
import shutil
import signal
import stat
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
PANDOC_PROBE_TIMEOUT = 10
PANDOC_TIMEOUT = 600
LOG_BYTES = 64 * 1024
# Unlike logs a book cannot be truncated. Fail before buffering an unlimited stream.
DOCUMENT_BYTES = 512 * 1024 * 1024
# How long, after the group was sent SIGKILL, to wait for its processes to be gone.
GROUP_EXIT_WAIT = 10
TERMINATING_SIGNALS = (signal.SIGTERM, signal.SIGHUP)

Result = collections.namedtuple("Result", "returncode stdout stderr")


# Select names, never a copy of the agent's environment. Do not propagate
# arbitrary prefixes, startup hooks, proxy credentials or provider tokens.
_COMMON_ENV = (
    "PATH", "HOME", "TMPDIR", "TMP", "TEMP", "ZDOTDIR", "LANG", "LC_ALL",
    "LC_CTYPE", "LC_MESSAGES", "TZ", "XDG_CONFIG_HOME", "XDG_CACHE_HOME",
    "XDG_DATA_HOME", "XDG_STATE_HOME", "PYTHONNOUSERSITE", "PYTHONDONTWRITEBYTECODE",
    "PYTHONUTF8", "PYTHONIOENCODING",
)
_CALIBRE_ENV = (
    "CALIBRE_CONFIG_DIRECTORY", "CALIBRE_CACHE_DIRECTORY", "CALIBRE_TEMP_DIR",
    "QT_QPA_PLATFORM", "DISPLAY", "WAYLAND_DISPLAY", "XDG_RUNTIME_DIR",
)


def _is_working_directory(directory):
    try:
        return os.path.samefile(directory, os.curdir)
    except OSError:
        return False


def _tool_directories():
    # An empty or relative entry may even resolve differently after a parser changes cwd.
    return [d for d in os.get_exec_path() if os.path.isabs(d) and not _is_working_directory(d)]


def _environment(*extra, directories=None):
    env = {key: os.environ[key] for key in (*_COMMON_ENV, *extra) if key in os.environ}
    if "PATH" in env:
        # Keep wrappers from searching the working directory. An empty PATH would do so.
        env["PATH"] = os.pathsep.join(_tool_directories() if directories is None else directories) or os.devnull
    return env


def calibre_environment():
    return _environment(*_CALIBRE_ENV)


def publisher_environment():
    # Only the Python publisher needs to know whether to use the macOS fallback.
    return _environment(*_CALIBRE_ENV, "CODEX_SANDBOX")


def parser_environment():
    env = _environment("HF_HOME", "HF_HUB_CACHE", "HF_HUB_OFFLINE", "TORCH_HOME",
                       "HF_HUB_DISABLE_IMPLICIT_TOKEN", "HF_HUB_DISABLE_TELEMETRY", "DO_NOT_TRACK",
                       "CUDA_VISIBLE_DEVICES", "DOCLING_ARTIFACTS_PATH", "MINERU_MODEL_SOURCE")
    # A cached Hub login can still be used even without HF_TOKEN in the environment.
    if not env.get("HF_HUB_DISABLE_IMPLICIT_TOKEN"):
        env["HF_HUB_DISABLE_IMPLICIT_TOKEN"] = "1"
    return env


class CalibreProblem(Exception):
    """ebook-convert is installed but does not run; the message says which one and why."""


class PandocConfigurationError(OSError):
    """The user has to correct which Pandoc is used: the configured one could not be found or
    used, or the only one on PATH is in a place that the lookup skips."""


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
def _signals(out, err):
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
    interrupted = None
    try:
        yield signals
    except (KeyboardInterrupt, Terminated) as e:
        interrupted = e
    finally:
        # SIGINT last: once it is Python's again, a Ctrl+C raises at once,
        # which would otherwise leave SIGTERM's and SIGHUP's still installed.
        for signum, handler in reversed(list(saved.items())):
            signal.signal(signum, handler)
        if signals.arrived and interrupted is None:
            interrupted = _signal_exception(signals.arrived[0])
        # This also covers signals deferred until after group cleanup.
        if interrupted is not None:
            interrupted.stdout = out[-LOG_BYTES:].decode("utf-8", errors="replace")
            interrupted.stderr = err.decode("utf-8", errors="replace")
            raise interrupted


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


def _end_group(proc, pipes, abandoned, stop_signal, stop_wait):
    """Kill proc's process group and wait until it is gone.

    When proc is abandoned while running, the group gets stop_signal first and
    proc up to stop_wait seconds to exit by itself.
    """
    if abandoned and stop_wait:
        _killpg(proc.pid, stop_signal)
        # A suspended publisher cannot handle a pending termination request
        # or stop its own Calibre session until it is allowed to run again.
        _killpg(proc.pid, signal.SIGCONT)
        try:
            # The publisher may be writing diagnostics while it cleans up.
            _wait(proc, pipes, stop_wait)
        except (subprocess.TimeoutExpired, OSError):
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


def _drain(pipes, wait):
    """Read one chunk per ready pipe. Only document data is kept in full."""
    ready = pipes.select(wait)
    for key, _ in ready:
        data = os.read(key.fd, 65536)
        if not data:
            pipes.unregister(key.fd)
            continue
        buffer, document, observe = key.data
        if observe is not None:
            observe(data)
        if document and len(buffer) + len(data) > DOCUMENT_BYTES:
            raise ValueError(f"Pandoc output exceeds {DOCUMENT_BYTES} bytes")
        buffer.extend(data)
        if not document:
            del buffer[:-LOG_BYTES]
    return bool(ready)


def _wait(proc, pipes, timeout):
    # Don't wait for EOF to notice the leader exited: a child can inherit
    # either pipe and keep it open until we end the group.
    deadline = time.monotonic() + timeout
    while pipes.get_map() and proc.poll() is None:
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise subprocess.TimeoutExpired(proc.args, timeout)
        _drain(pipes, min(remaining, 0.1))
    proc.wait(max(0, deadline - time.monotonic()))


def run_tree(cmd, timeout, *, env=None, cwd=None, input_text=None, document=False,
             on_stdout=None, on_stderr=None, stop_signal=signal.SIGKILL, stop_wait=0):
    """Run a tool in a separate process group with a finite deadline.

    Use a filtered Calibre environment by default. Other callers pass their
    tool's allowlist. Retain the tail of each diagnostic stream in memory;
    Pandoc's JSON and bilingual HTML on stdout must be returned intact.
    Observers receive chunks of bytes before trimming so that early warnings
    survive even when a tool succeeds and later emits a long progress log.
    """
    if timeout is None or not math.isfinite(timeout) or timeout <= 0:
        raise ValueError("timeout must be finite and positive")
    out, err = bytearray(), bytearray()
    with contextlib.ExitStack() as stack, selectors.DefaultSelector() as pipes, _signals(out, err) as signals:
        stdin = subprocess.DEVNULL
        if input_text is not None:
            # Never block writing a pipe to a tool that stopped reading stdin.
            stdin = stack.enter_context(tempfile.TemporaryFile())
            stdin.write(input_text.encode("utf-8"))
            stdin.seek(0)
        proc = None
        interrupted = None
        abandoned = timed_out = True
        try:
            proc = subprocess.Popen(cmd, stdin=stdin, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                    cwd=cwd, env=calibre_environment() if env is None else env,
                                    start_new_session=True)
            pipes.register(stack.enter_context(proc.stdout), selectors.EVENT_READ, (out, document, on_stdout))
            pipes.register(stack.enter_context(proc.stderr), selectors.EVENT_READ, (err, False, on_stderr))
            try:
                signals.start_raising()
                _wait(proc, pipes, timeout)
                signals.stop_raising()
                abandoned = timed_out = False
            except subprocess.TimeoutExpired:
                signals.stop_raising()
            except (KeyboardInterrupt, Terminated) as e:
                # Stop the group, then drain any last diagnostics before
                # passing the original signal on to the caller.
                interrupted = e
        finally:
            signals.stop_raising()
            if proc is not None:
                _end_group(proc, pipes, abandoned, stop_signal, stop_wait)
        # The leader may have exited before the first poll. Read bytes still
        # in the pipes, without waiting on descendants outside the group.
        deadline = time.monotonic() + 1
        while pipes.get_map() and _drain(pipes, 0):
            if time.monotonic() > deadline:
                if document and not timed_out:
                    raise ValueError("Pandoc output stream did not close")
                break
        if interrupted is not None:
            raise interrupted
        stderr = err.decode("utf-8", errors="replace")
        if timed_out:
            raise TimedOut(timeout, out[-LOG_BYTES:].decode("utf-8", errors="replace"), stderr)
        stdout = out.decode("utf-8", errors="strict" if document and not proc.returncode else "replace")
        return Result(proc.returncode, stdout, stderr)


def _path_candidates(name, directories=None, *, errors=None):
    """Include broken links for diagnostics, but skip links back to the working directory."""
    if os.path.dirname(name):
        return
    for directory in _tool_directories() if directories is None else directories:
        candidate = os.path.join(directory, name)
        try:
            os.lstat(candidate)
        except (FileNotFoundError, NotADirectoryError):
            continue
        except OSError as e:
            # A directory we cannot search is not evidence that the tool is missing.
            # Keep looking, but let the caller report the first error if nothing works.
            if errors is not None and not errors:
                errors.append(e)
            continue
        if not _is_working_directory(os.path.dirname(os.path.realpath(candidate))):
            yield candidate


def find_on_path(name):
    return next((path for path in _path_candidates(name) if shutil.which(path)), None)


def skipped_on_path(name, *, selected=None):
    """Describe a skipped copy without running it, or return None."""
    searched = set(_path_candidates(name))
    for directory in os.get_exec_path():
        candidate = os.path.join(directory or os.curdir, name)
        if candidate in searched or not shutil.which(candidate):
            continue
        if selected is not None:
            try:
                if os.path.samestat(selected, os.stat(candidate)):
                    continue
            except OSError:
                # We cannot establish that this is an alias of the failed copy.
                pass
        # Resolve directory symlinks before "..", but keep the command's own name.
        path = os.path.join(os.path.realpath(directory or os.curdir), name)
        return (f"{path} was skipped because it leads to the working directory "
                "or comes from a relative PATH entry")
    return None


class PandocAttempt:
    """Keep the last selection for this HTML build, even if the executable disappears."""

    def __init__(self):
        self.selected = None


def skipped_pandoc_message(attempt=None):
    """Explain how to select a skipped copy without ever running it automatically."""
    skipped = skipped_on_path("pandoc", selected=attempt.selected if attempt is not None else None)
    if skipped:
        return f"{skipped}. If you trust it, set PYPANDOC_PANDOC to that path"
    return None


def _pandoc_path(directories=None, *, raise_on_skipped=False):
    # Calling the binary ourselves also covers installations that bundle it
    # with pypandoc, without letting a wrapper launch unsupervised processes.
    configured = os.environ.get("PYPANDOC_PANDOC")
    if configured and os.path.dirname(configured):
        return configured if os.path.isabs(configured) else None
    broken = None
    errors = []
    for candidate in _path_candidates(configured or "pandoc", directories, errors=errors):
        if shutil.which(candidate):
            return candidate
        # A broken installation should fail the probe if no other copy works.
        broken = broken or candidate
    if not configured:
        spec = importlib.util.find_spec("pypandoc")
        if spec and spec.origin and os.path.isabs(spec.origin):
            package = os.path.dirname(spec.origin)
            bundled = os.path.join(package, "files", "pandoc")
            if (os.path.lexists(bundled) and not _is_working_directory(package)
                    and not _is_working_directory(os.path.dirname(package))
                    and not _is_working_directory(os.path.dirname(os.path.realpath(bundled)))):
                if shutil.which(bundled):
                    return bundled
                broken = broken or bundled
        # A broken installation must not hide a skipped executable. An ordinary
        # probe failure lets the build cache fallback HTML without formulas.
        skipped = skipped_pandoc_message() if raise_on_skipped else None
        if skipped:
            detail = f"{errors[0]}. " if errors else ""
            raise PandocConfigurationError(detail + skipped)
    if not broken and errors:
        if configured:
            raise PandocConfigurationError(f"PYPANDOC_PANDOC={configured!r}: {errors[0]}") from errors[0]
        raise errors[0]
    return broken


def run_pandoc(args, *, input_text=None, document=False, on_stderr=None, attempt=None):
    """Supervise both the availability probe and each conversion."""
    if attempt is not None:
        # A conversion can choose a different file than the preceding probe.
        attempt.selected = None
    probe = args == ["--version"]
    timeout = PANDOC_PROBE_TIMEOUT if probe else PANDOC_TIMEOUT
    directories = _tool_directories()
    path = _pandoc_path(directories, raise_on_skipped=True)
    configured = os.environ.get("PYPANDOC_PANDOC")
    if path is None:
        if configured:
            raise PandocConfigurationError(
                f"PYPANDOC_PANDOC={configured!r}: use an absolute path or a command on PATH "
                "outside the working directory")
        raise FileNotFoundError("pandoc not found")
    cmd = [path, *args]
    env = _environment(directories=directories)
    try:
        selected = os.stat(path)
        if not stat.S_ISREG(selected.st_mode) or not os.access(path, os.X_OK):
            raise PermissionError(errno.EACCES, os.strerror(errno.EACCES), path)
        if attempt is not None:
            attempt.selected = selected
        result = run_tree(cmd, timeout, env=env, input_text=input_text, document=document,
                          on_stderr=on_stderr)
    except OSError as e:
        # A selected file can raise ENOENT too (e.g. a missing interpreter).
        # Reserve FileNotFoundError for a failed search without a candidate.
        source = f"PYPANDOC_PANDOC={configured!r} ({path})" if configured else f"pandoc at {path!r}"
        raise OSError(f"{source}: {e.strerror or e}") from e
    if result.returncode:
        raise subprocess.CalledProcessError(result.returncode, cmd, output=result.stdout if probe else None,
                                            stderr=result.stderr)
    return result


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
    yield from _path_candidates("ebook-convert")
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
    skipped = skipped_on_path("ebook-convert")
    if skipped:
        print(f"Warning: {skipped}. Put the absolute path of its directory on PATH and run from "
              "another directory")
    return None
