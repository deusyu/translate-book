"""Stand-ins for the unittest and contextlib helpers that need Python 3.11.

The scripts and the tests support Python 3.9 (the /usr/bin/python3 of macOS),
so the tests use these instead of contextlib.chdir and TestCase.enterContext.
They are used on every Python, so every CI job runs the same code."""
import contextlib
import os


@contextlib.contextmanager
def chdir(path):
    """contextlib.chdir: work in path inside the with block, then go back."""
    previous = os.getcwd()
    os.chdir(path)
    try:
        yield
    finally:
        os.chdir(previous)


def enter_context(test, manager):
    """test.enterContext(manager): enter it now, exit it in test's cleanups; return what it gives."""
    result = type(manager).__enter__(manager)
    test.addCleanup(type(manager).__exit__, manager, None, None, None)
    return result
