#!/usr/bin/env python3
"""
convert.py - Convert e-books and documents to Markdown chunks via Calibre HTMLZ
Combines the original steps 1-2 into a single script.

Markdown input (.md/.markdown) skips Calibre entirely. Use it for PDFs that
Calibre's coordinate-heuristic reflow mangles (formulas, tables, multi-column
layouts): extract them with a layout-aware parser such as MinerU, Marker or
docling first, then pass the resulting Markdown here.
"""

import os
import sys
import subprocess
import zipfile
import shutil
import tempfile
import argparse
import base64
import binascii
import bisect
import errno
import glob
import hashlib
import json
import mmap
import re
import stat
import unicodedata
import urllib.parse
from collections import Counter, namedtuple
from html import unescape
from html.parser import HTMLParser

from manifest import (DOCX_SELECTION, EPUB_SELECTION, MARKDOWN_SELECTION, PDF_SELECTION, SELECTION_FORMATS, chunk_file_name,
                      create_manifest, file_hash, list_chunk_files, missing_preserved_images, nth_chunk_id,
                      pdf_ranges, preservation_digest, selection_rules)
import sections
from bilingual import load_record, number_chunks, save_record
from markdown_code import code_blocks, code_lines

if os.name == "nt":
    sys.exit("translate-book runs on macOS and Linux only. "
             "On Windows, run it in WSL (Windows Subsystem for Linux).")


from calibre_runner import (CalibreProblem, TimedOut, find_calibre_convert, find_on_path,
                            parser_environment, run_pandoc, run_tree, skipped_on_path)


PARSER_TIMEOUT = 3600
MARKDOWN_EXTENSIONS = ('.md', '.markdown')
# These readers only support whole books. Section selection needs a reader
# that can identify the original boundaries before conversion loses them.
FB2_EXTENSIONS = ('.fb2', '.fbz')
FULL_ONLY_EXTENSIONS = ('.mobi', '.azw', '.azw3', '.prc', '.kepub', *FB2_EXTENSIONS, '.lit', '.lrf',
                        '.odt', '.rtf', '.txt')
CALIBRE_EXTENSIONS = ('.pdf', '.docx', '.epub') + FULL_ONLY_EXTENSIONS
INPUT_EXTENSIONS = CALIBRE_EXTENSIONS + MARKDOWN_EXTENSIONS
INPUT_FORMATS = ', '.join(ext[1:].upper() for ext in CALIBRE_EXTENSIONS) + ' or Markdown (.md, .markdown)'


def require_calibre():
    """find_calibre_convert(), or exit 1 saying whether Calibre is missing or does not run."""
    try:
        calibre_path = find_calibre_convert()
    except CalibreProblem as e:
        print(f"Error: {e}")
        sys.exit(1)
    if not calibre_path:
        print("Error: Calibre ebook-convert not found")
        print("Please install Calibre: https://calibre-ebook.com/")
        sys.exit(1)
    return calibre_path


def _check_plain_text(path):
    """Reject binary or misencoded TXT before Calibre can silently replace characters."""
    try:
        with open(path, encoding="utf-8-sig") as f:
            has_text = False
            for block in iter(lambda: f.read(65536), ""):
                if "\0" in block:
                    raise ValueError("TXT contains NUL characters. Save the text as UTF-8 and try again.")
                has_text = has_text or bool(block.strip())
    except UnicodeDecodeError:
        raise ValueError("TXT must be UTF-8. Save a UTF-8 copy and try again.") from None
    if not has_text:
        raise ValueError("TXT has no content to translate.")


_RTF_PICTURE_GROUP = re.compile(rb"\{\s*(?:\\\*\s*)?\\(shppict|nonshppict|pict)\b", re.I)
_RTF_PICTURE_ADVICE = ("Check the illustrations against the original before translating. "
                       "If possible, save the original as DOCX and import that copy.")


def _check_rtf_pictures(source, html_file):
    """Warn about likely image loss without decoding or rewriting the RTF."""
    try:
        # The private source copy may be large because pictures use hex text.
        with open(source, "rb") as f:
            if not os.fstat(f.fileno()).st_size:
                return
            with mmap.mmap(f.fileno(), 0, access=mmap.ACCESS_READ) as data:
                counts = Counter(m[1].lower() for m in _RTF_PICTURE_GROUP.finditer(data))
        # A nonshppict fallback normally repeats a shppict image. Plain pict
        # groups can also occur alongside the paired pictures.
        fallbacks = min(counts[b"shppict"], counts[b"nonshppict"])
        expected = max(counts[b"shppict"], counts[b"pict"] - fallbacks)
        if not expected:
            return
        with open(html_file, encoding="utf-8") as f:
            found = sum(1 for _ in _HTML_IMG_RE.finditer(f.read()))
    except (OSError, ValueError) as e:
        print(f"Warning: Could not check RTF illustrations ({e}). {_RTF_PICTURE_ADVICE}")
        return
    if found < expected:
        print(f"Warning: RTF pictures may be missing. Expected at least {expected} from the source, "
              f"found {found} in Calibre's HTML. {_RTF_PICTURE_ADVICE}")


class _WMFFailure:
    """Notice a WMF warning even across reads, without retaining the log."""
    marker = b"Failed to convert WMF image"

    def __init__(self):
        self.seen = False
        self.overlap = b""

    def feed(self, data):
        if not self.seen:
            data = self.overlap + data
            self.seen = self.marker in data
            self.overlap = data[1 - len(self.marker):]


def convert_to_htmlz(input_file, htmlz_file, calibre_path, *, keep_docx_cover=False):
    """Convert input file to HTMLZ using Calibre"""
    try:
        print(f"Converting {input_file} to HTMLZ...")
        cmd = [calibre_path, input_file, htmlz_file]
        extension = os.path.splitext(input_file)[1].lower()
        if extension == ".txt":
            _check_plain_text(input_file)
            # Do not let markup-like prose switch Calibre to Markdown or Textile.
            cmd.extend(["--formatting-type", "plain", "--input-encoding", "utf-8"])
        elif extension in FB2_EXTENSIONS:
            # Calibre otherwise prepends a list of all sections, even individual notes.
            cmd.append("--no-inline-fb2-toc")
        if keep_docx_cover:
            # A selected cover must stay between its markers in the book.
            cmd.append("--docx-no-cover")
        if extension == ".rtf":
            out, err = _WMFFailure(), _WMFFailure()
            result = run_tree(cmd, 600, on_stdout=out.feed, on_stderr=err.feed)
        else:
            result = run_tree(cmd, 600)

        if result.returncode == 0:
            file_size = os.path.getsize(htmlz_file)
            print(f"HTMLZ conversion successful: {htmlz_file} ({file_size} bytes)")
            if extension == ".rtf" and (out.seen or err.seen):
                print("Warning: Calibre failed to convert a WMF image in this RTF. "
                      f"A placeholder may have replaced the picture. {_RTF_PICTURE_ADVICE}")
            return True
        else:
            print(f"HTMLZ conversion failed: {_output_tail(result)}")
            if extension in FULL_ONLY_EXTENSIONS:
                print("Check that this file is DRM-free and that your version of Calibre can read it.")
            return False
    except TimedOut as e:
        print(f"HTMLZ conversion timed out after {e.timeout} seconds: {_output_tail(e)}")
        return False
    except Exception as e:
        print(f"HTMLZ conversion error: {e}")
        return False


def extract_metadata_from_htmlz(extract_dir):
    """Extract metadata from metadata.opf file in HTMLZ"""
    try:
        import xml.etree.ElementTree as ET

        metadata_file = None
        for root, dirs, files in os.walk(extract_dir):
            for file in files:
                if file.lower() == 'metadata.opf':
                    metadata_file = os.path.join(root, file)
                    break
            if metadata_file:
                break

        if not metadata_file:
            return {}

        tree = ET.parse(metadata_file)
        root = tree.getroot()

        namespaces = {
            'opf': 'http://www.idpf.org/2007/opf',
            'dc': 'http://purl.org/dc/elements/1.1/',
            'dcterms': 'http://purl.org/dc/terms/'
        }

        metadata = {}

        title_elem = root.find('.//dc:title', namespaces)
        if title_elem is not None and title_elem.text:
            metadata['title'] = title_elem.text.strip()

        creator_elem = root.find('.//dc:creator', namespaces)
        if creator_elem is not None and creator_elem.text:
            metadata['creator'] = creator_elem.text.strip()

        publisher_elem = root.find('.//dc:publisher', namespaces)
        if publisher_elem is not None and publisher_elem.text:
            metadata['publisher'] = publisher_elem.text.strip()

        language_elem = root.find('.//dc:language', namespaces)
        if language_elem is not None and language_elem.text:
            metadata['language'] = language_elem.text.strip()

        return metadata

    except Exception as e:
        print(f"Warning: Error extracting metadata: {e}")
        return {}


def _html_title(html_file):
    """The <title> of an HTML file, or None. Calibre copies the book title there."""
    try:
        with open(html_file, 'r', encoding='utf-8', errors='replace') as f:
            head = f.read(65536)
    except OSError:
        return None
    match = re.search(r'<title[^>]*>(.*?)</title>', head, re.IGNORECASE | re.DOTALL)
    if not match:
        return None
    import html as html_lib
    title = html_lib.unescape(re.sub(r'\s+', ' ', match.group(1))).strip()
    return title or None


def extract_htmlz(htmlz_file, temp_dir):
    """Extract HTMLZ file and return paths to HTML and images"""
    try:
        with zipfile.ZipFile(htmlz_file, 'r') as zip_file:
            zip_file.extractall(temp_dir)

        html_file = None
        images_dir = None

        for root, dirs, files in os.walk(temp_dir):
            for file in files:
                if file.lower() in ['index.html', 'index.htm']:
                    html_file = os.path.join(root, file)
                    break
            for dir_name in dirs:
                if dir_name.lower() in ['images', 'image', 'pics', 'pictures']:
                    images_dir = os.path.join(root, dir_name)
                    break

        if not html_file:
            for root, dirs, files in os.walk(temp_dir):
                for file in files:
                    if file.lower().endswith(('.html', '.htm')):
                        html_file = os.path.join(root, file)
                        break
                if html_file:
                    break

        return html_file, images_dir

    except Exception as e:
        print(f"Error extracting HTMLZ: {e}")
        return None, None


# The temp dir path appears in every shell command of SKILL.md, so it may only
# hold ASCII letters, digits and `._-/` plus non-ASCII letters, digits and
# combining marks: none of them is shell or glob syntax in sh, bash or zsh, and
# non-ASCII characters are bytes >= 0x80, which no shell treats specially.
TEMP_STEM_MAX_BYTES = 160


def _is_variation_selector(ch):
    cp = ord(ch)
    return 0xFE00 <= cp <= 0xFE0F or 0xE0100 <= cp <= 0xE01EF or 0x180B <= cp <= 0x180F


def safe_temp_stem(name):
    """Turn a file name stem into the stem of a shell-safe temp dir name.

    After NFKC (full-width punctuation folds to ASCII and is then replaced),
    keeps ASCII letters, digits and `._-`, non-ASCII letters and digits, and a
    combining mark only right after a kept letter, digit or mark. Enclosing
    marks and variation selectors are dropped; every other character becomes
    `_`. Runs of `_` collapse, `_.-` go from both ends, and the result is cut
    at a character boundary to TEMP_STEM_MAX_BYTES of UTF-8. 'book' if empty.
    """
    out = []
    after_word = False
    for ch in unicodedata.normalize('NFKC', name):
        if ch.isascii():
            keep = ch.isalnum() or ch in '._-'
            out.append(ch if keep else '_')
            after_word = ch.isalnum()
            continue
        category = unicodedata.category(ch)
        if category == 'Me' or _is_variation_selector(ch):
            continue
        if category[0] in 'LN' or (category in ('Mn', 'Mc') and after_word):
            out.append(ch)
            after_word = True
        else:
            out.append('_')
            after_word = False
    stem = re.sub(r'_+', '_', ''.join(out)).strip('_.-')
    size = 0
    for i, ch in enumerate(stem):
        size += len(ch.encode('utf-8'))
        if size > TEMP_STEM_MAX_BYTES:
            stem = stem[:i].rstrip('_.-')
            break
    return stem or 'book'


def build_temp_dir(input_file, temp_root=None):
    """Return the working directory path for an input file: <temp_root>/<safe stem>_temp.

    Pure: looks at no file. Without temp_root the path is relative to the cwd.
    """
    stem = os.path.splitext(os.path.basename(input_file))[0]
    leaf = f"{safe_temp_stem(stem)}_temp"
    if temp_root:
        return os.path.join(temp_root, leaf)
    return leaf


def legacy_temp_dir(input_file, temp_root=None):
    """The temp dir path versions up to 1.x used: the raw file name stem plus _temp."""
    leaf = os.path.splitext(os.path.basename(input_file))[0] + "_temp"
    return os.path.join(temp_root, leaf) if temp_root else leaf


def _is_safe_path_char(ch):
    if ch.isascii():
        return ch.isalnum() or ch in '._-'
    category = unicodedata.category(ch)
    return (category[0] in 'LN' or category in ('Mn', 'Mc')) and not _is_variation_selector(ch)


def validate_temp_root(temp_root):
    """Return temp_root with `~` expanded and trailing slashes removed.

    Every `/`-separated segment must consist of the characters a temp dir
    name may hold, must not be `.` or `..`, and must not start with `-`, so
    the path is safe in a shell command and is never read as an option. The
    path is checked, not rewritten. Raises ValueError naming the first bad
    segment; an existing path must be a directory.
    """
    root = os.path.expanduser(temp_root)
    if '\\' in root:
        raise ValueError(f"temp_root {temp_root!r} contains a backslash; use / between directories")
    body = root[1:] if root.startswith('/') else root
    body = body.rstrip('/')
    if not body:
        raise ValueError(f"temp_root {temp_root!r} names no directory")
    for segment in body.split('/'):
        problem = None
        if not segment:
            problem = "is empty (two slashes in a row)"
        elif segment in ('.', '..'):
            problem = "is . or .., which is not allowed"
        elif segment.startswith('-'):
            problem = "starts with -, which a command would read as an option"
        elif unicodedata.category(segment[0]).startswith('M'):
            problem = "starts with a combining mark, which belongs after a letter or digit"
        elif not all(_is_safe_path_char(ch) for ch in segment):
            problem = ("has characters other than letters, digits, '.', '_' and '-', "
                       "such as a space or punctuation")
        if problem:
            raise ValueError(
                f"temp_root {temp_root!r}: the part {segment!r} {problem}. The temp directory "
                f"path goes into shell commands, so choose a directory whose path has only "
                f"letters, digits, '.', '_', '-' and '/', or leave temp_root out to use the "
                f"current directory."
            )
    root = ('/' if root.startswith('/') else '') + body
    if os.path.exists(root) and not os.path.isdir(root):
        raise ValueError(f"temp_root {root!r} exists but is not a directory")
    return root


SOURCE_FINGERPRINT_FILE = "source_fingerprint.json"

# Files whose presence means the temp dir carries conversion state derived
# from some source book — and must therefore be tied to the current one.
_SOURCE_CACHE_MARKERS = (
    "input.html",
    "input.md",
    "manifest.json",
    "run_state.json",
    "glossary.json",
    "output.md",
)


class TempDirError(Exception):
    """The temp dir cannot be used for this run; the message says why and what to do."""


class UnreadableFingerprint(Exception):
    """source_fingerprint.json is there but is not a record translate-book wrote."""


class SourceChanged(Exception):
    """The book file's bytes differ from the ones this run identified."""


def source_fingerprint(input_file):
    """Stable identity of the exact source bytes being converted."""
    return {
        "path": os.path.realpath(input_file),
        "size": os.path.getsize(input_file),
        "sha256": file_hash(input_file),
    }


_FINGERPRINT_VERSION = 2
_FULL_EPUB_VERSION = 4
_FULL_CALIBRE_VERSION = 8
_FULL_CALIBRE_RULES = 4
_SUPPORTED_VERSIONS = sorted((_FINGERPRINT_VERSION, _FULL_EPUB_VERSION, _FULL_CALIBRE_VERSION, *SELECTION_FORMATS))
_FINGERPRINT_KEYS = {"version", "path", "size", "sha256", "parser", "target_lang"}
_SELECTIVE_KEYS = {"preserve_sections", "section_rules", "chunk_size", "preservation_digest"}
# What versions before 2 wrote; they converted without a parser and kept the
# target language in config.txt only.
_OLDER_FINGERPRINT_KEYS = {"path", "size", "sha256"}


def run_identity(input_file, target_lang, parser=None, preserve_sections=(), chunk_size=6000):
    """What a temp dir's chunks and translations are derived from.

    The source bytes, the parser, which shapes the Markdown, and the target
    language of the translations. Stored as source_fingerprint.json.
    """
    identity = {"version": _FINGERPRINT_VERSION}
    identity.update(source_fingerprint(input_file))
    identity.update(parser=parser, target_lang=target_lang)
    extension = os.path.splitext(input_file)[1].lower()
    if preserve_sections:
        version = _SELECTION_VERSIONS[extension]
        identity.update(version=version, preserve_sections=list(preserve_sections),
                        section_rules=selection_rules(version), chunk_size=chunk_size, preservation_digest=None)
    elif parser is None and extension == ".epub":
        identity["version"] = _FULL_EPUB_VERSION
    elif extension in FULL_ONLY_EXTENSIONS:
        # Calibre chooses a reader by the supplied extension. The real path
        # in the fingerprint may be the target of a differently named link.
        identity.update(version=_FULL_CALIBRE_VERSION, input_extension=extension, reader_rules=_FULL_CALIBRE_RULES)
    return identity


class Own:
    """A file or directory this run wrote, created or read, held open until close().

    While it is open its inode cannot pass to another file, so a file found
    later with that inode is this one. data is the bytes this run wrote or
    read; None for a directory.
    """

    def __init__(self, fd, data=None):
        self._fd, self.data = fd, data

    def fileno(self):
        return self._fd

    def is_this(self, found):
        """Whether the os.stat_result found is of this file or directory."""
        return self._fd is not None and os.path.samestat(found, os.fstat(self._fd))

    def unchanged(self):
        """Whether the file still holds data, read through the descriptor."""
        return self._fd is not None and os.pread(self._fd, len(self.data) + 1, 0) == self.data

    def close(self):
        fd, self._fd = self._fd, None
        if fd is not None:
            os.close(fd)

    __del__ = close


def _fingerprint_bytes(fingerprint):
    return (json.dumps(fingerprint, indent=2, sort_keys=True) + '\n').encode('utf-8')


def _write_source_fingerprint(temp_dir, fingerprint):
    """Write the fingerprint; return the file written as an Own."""
    os.makedirs(temp_dir, exist_ok=True)
    data = _fingerprint_bytes(fingerprint)
    fd, tmp = tempfile.mkstemp(dir=temp_dir, prefix='.fingerprint.', suffix='.tmp')
    written = Own(fd, data)
    try:
        with open(fd, 'wb', closefd=False) as f:
            f.write(data)
        os.replace(tmp, os.path.join(temp_dir, SOURCE_FINGERPRINT_FILE))
    except BaseException:
        _remove_own_file(tmp, written, same_bytes=False)
        written.close()
        raise
    return written


def _claim_temp_dir(temp_dir, identity):
    """Write the identity into a temp dir that has none.

    Returns the file written as an Own, or None if a fingerprint appeared meanwhile."""
    path = os.path.join(temp_dir, SOURCE_FINGERPRINT_FILE)
    data = _fingerprint_bytes(identity)
    try:
        fd = os.open(path, os.O_RDWR | os.O_CREAT | os.O_EXCL | getattr(os, 'O_NOFOLLOW', 0), 0o644)
    except FileExistsError:
        return None
    try:
        with open(fd, 'wb', closefd=False) as f:
            f.write(data)
    except BaseException:
        os.close(fd)
        raise
    return Own(fd, data)


def _make_temp_dir(temp_dir):
    """Create temp_dir; return it as an Own if this call created it, None if it was there."""
    os.makedirs(os.path.dirname(temp_dir) or '.', exist_ok=True)
    try:
        os.mkdir(temp_dir)
    except FileExistsError:
        return None
    return Own(os.open(temp_dir, os.O_RDONLY | getattr(os, 'O_DIRECTORY', 0) | getattr(os, 'O_NOFOLLOW', 0)))


def _aside(path):
    """A name in path's directory that no one else uses, to move path to before checking it."""
    return os.path.join(os.path.dirname(path) or '.', f".translate-book-{os.urandom(8).hex()}.removing")


def _put_back(aside, path, why="changed while this run was checking it"):
    """Move aside back to path, never over something that appeared at path meanwhile; return whether it did."""
    try:
        if os.path.isdir(aside) and not os.path.islink(aside):
            if os.path.lexists(path):
                raise FileExistsError(path)
            os.rename(aside, path)
        else:
            os.link(aside, path, follow_symlinks=False)
            os.unlink(aside)
    except OSError:
        print(f"Warning: {path} {why}. What was there is now {aside}; if it is yours, rename it back.")
        return False
    return True


def _remove_own_file(path, own, same_bytes=True):
    """Remove path if it is still the file own holds; return whether it was.

    With same_bytes, the file must also still hold own's bytes. Nothing at
    path is opened, so a FIFO or device put there neither blocks nor changes:
    the file is compared by inode, and its bytes are read through own's
    descriptor. path is moved to a name of this run's own in the same
    directory before the last check, so that the file checked is the file
    removed; anything else is moved back, and so is the file if it cannot be
    removed. If it can be neither removed nor moved back, a warning says
    where it is and the OSError of the removal is raised.
    """
    try:
        if not own.is_this(os.lstat(path)):
            return False
    except OSError:
        return False
    aside = _aside(path)
    try:
        os.rename(path, aside)
    except OSError:
        return False
    try:
        found = os.lstat(aside)
        is_own = stat.S_ISREG(found.st_mode) and own.is_this(found) and (not same_bytes or own.unchanged())
    except OSError:
        is_own = False
    if not is_own:
        _put_back(aside, path)
        return False
    try:
        os.unlink(aside)
    except OSError as e:
        if not _put_back(aside, path, f"could not be removed ({e.strerror})"):
            raise
        return False
    return True


def _remove_own_dir(path, own):
    """Remove path if it is still the directory own holds and is empty; return whether it was."""
    try:
        if not own.is_this(os.lstat(path)):
            return False
    except OSError:
        return False
    aside = _aside(path)
    try:
        os.rename(path, aside)
    except OSError:
        return False
    try:
        found = os.lstat(aside)
        if stat.S_ISDIR(found.st_mode) and own.is_this(found):
            os.rmdir(aside)
            return True
    except OSError:
        pass
    _put_back(aside, path)
    return False


def _empty_own_dir(fd):
    """Remove everything inside the directory open as fd, through fd.

    Only what is inside that directory goes, whatever path leads to it now."""
    for name in os.listdir(fd):
        try:
            if stat.S_ISDIR(os.stat(name, dir_fd=fd, follow_symlinks=False).st_mode):
                sub_fd = os.open(
                    name,
                    os.O_RDONLY | getattr(os, "O_DIRECTORY", 0) | getattr(os, "O_NOFOLLOW", 0),
                    dir_fd=fd,
                )
                try:
                    _empty_own_dir(sub_fd)
                finally:
                    os.close(sub_fd)
                os.rmdir(name, dir_fd=fd)
            else:
                os.unlink(name, dir_fd=fd)
        except OSError:
            pass


class OwnDir:
    """A directory this run created for files of its own, held open from the start.

    remove() empties it through that descriptor and removes it only if path
    still leads to it, so a directory put at path meanwhile is left as it is.
    """

    def __init__(self, path):
        changed = OSError(f"{path} changed right after this run created it; it was left as it is")
        try:
            fd = os.open(path, os.O_RDONLY | getattr(os, 'O_DIRECTORY', 0) | getattr(os, 'O_NOFOLLOW', 0))
        except OSError:
            raise changed from None
        self.path, self._own = path, Own(fd)
        try:
            if os.listdir(fd):
                raise changed
        except BaseException:
            self._own.close()
            raise

    @classmethod
    def make(cls, path):
        """Create the directory path; raises FileExistsError if anything is there."""
        os.mkdir(path)
        return cls(path)

    @classmethod
    def make_temp(cls, prefix, dir=None):
        """Create a new directory in dir, or in tempfile's directory."""
        return cls(tempfile.mkdtemp(prefix=prefix, dir=dir))

    def fileno(self):
        return self._own.fileno()

    def make_dir(self, name):
        """Create the directory name inside this one; return its path."""
        os.mkdir(name, dir_fd=self.fileno())
        return os.path.join(self.path, name)

    def remove(self):
        if self._own.fileno() is None:
            return
        try:
            _empty_own_dir(self._own.fileno())
            if not _remove_own_dir(self.path, self._own) and os.path.lexists(self.path):
                print(f"Warning: {self.path} was left as it is: it is no longer the empty directory "
                      f"this run created. Remove it once you have checked what is in it.")
        finally:
            self._own.close()


def _fingerprint_problem(data):
    """Why data is not a fingerprint translate-book wrote, or None.

    Every field must be there with its type, so a partial record never passes
    for a complete one."""
    if not isinstance(data, dict):
        return "it does not hold a JSON object"
    if "version" in data:
        if type(data["version"]) is not int or data["version"] not in _SUPPORTED_VERSIONS:
            return f"its version {data['version']!r} is unsupported (expected {', '.join(map(str, _SUPPORTED_VERSIONS))})"
        expected = _FINGERPRINT_KEYS
        if data["version"] in SELECTION_FORMATS:
            expected = expected | _SELECTIVE_KEYS
        elif data["version"] == _FULL_CALIBRE_VERSION:
            expected = expected | {"input_extension", "reader_rules"}
    else:
        expected = _OLDER_FINGERPRINT_KEYS
    if set(data) != expected:
        return f"its keys are {', '.join(sorted(data)) or 'none'}, not {', '.join(sorted(expected))}"
    if not isinstance(data["path"], str) or not data["path"]:
        return "its path is not a file path"
    if type(data["size"]) is not int or data["size"] < 0:
        return "its size is not a number of bytes"
    if not isinstance(data["sha256"], str) or not re.fullmatch(r'[0-9a-f]{64}', data["sha256"]):
        return "its sha256 is not 64 lowercase hex digits"
    if expected is _OLDER_FINGERPRINT_KEYS:
        return None
    if data["version"] == _FULL_EPUB_VERSION and data["parser"] is not None:
        return "a full EPUB fingerprint cannot specify a PDF parser"
    if data["version"] == _FULL_CALIBRE_VERSION:
        if data["parser"] is not None or data["input_extension"] not in FULL_ONLY_EXTENSIONS:
            return "its Calibre input extension or parser is invalid"
        if type(data["reader_rules"]) is not int or data["reader_rules"] != _FULL_CALIBRE_RULES:
            return "its Calibre reader rules are unsupported"
    if data["version"] in SELECTION_FORMATS:
        digest = data["preservation_digest"]
        if (data["parser"] is not None and data["version"] != PDF_SELECTION
                or not data["preserve_sections"] or not isinstance(data["preserve_sections"], list)
                or data["preserve_sections"] != [k for k in sections.CATEGORIES if k in data["preserve_sections"]]
                or type(data["section_rules"]) is not int or type(data["chunk_size"]) is not int
                or data["chunk_size"] < 1
                or digest is not None and not (isinstance(digest, str) and re.fullmatch('[0-9a-f]{64}', digest))):
            return f"its {SELECTION_FORMATS[data['version']]} selection is invalid"
    if data["parser"] is not None and not (isinstance(data["parser"], str) and data["parser"] in PARSERS):
        return f"its parser {data['parser']!r} is not one of {', '.join(PARSERS)} or null"
    try:
        if normalize_target_lang(data["target_lang"]) != data["target_lang"]:
            raise ValueError
    except ValueError:
        return f"its target_lang {data['target_lang']!r} is not a language code"
    return None


def _load_source_fingerprint(temp_dir):
    """The identity recorded in temp_dir, or None when it records none.

    Raises UnreadableFingerprint when the file is there but cannot be read or
    is not a record translate-book wrote: a damaged record must not pass for
    the missing one of a temp dir made before fingerprints existed.
    """
    path = os.path.join(temp_dir, SOURCE_FINGERPRINT_FILE)
    if not os.path.lexists(path):
        return None
    if os.path.islink(path):
        raise UnreadableFingerprint("it is a symlink")
    try:
        with open(path, 'r', encoding='utf-8') as f:
            data = json.load(f)
    except (OSError, ValueError) as e:
        raise UnreadableFingerprint(str(e)) from None
    problem = _fingerprint_problem(data)
    if problem:
        raise UnreadableFingerprint(problem)
    return data


def _has_reusable_source_cache(temp_dir):
    if not os.path.isdir(temp_dir):
        return False
    for name in _SOURCE_CACHE_MARKERS:
        if os.path.exists(os.path.join(temp_dir, name)):
            return True
    for pattern in ('chunk*.md', 'output_chunk*.md'):
        if glob.glob(os.path.join(glob.escape(temp_dir), pattern)):
            return True
    return False


def _config_values(temp_dir):
    """config.txt as a dict; empty when it is missing or unreadable."""
    values = {}
    try:
        with open(os.path.join(temp_dir, "config.txt"), 'r', encoding='utf-8') as f:
            for line in f:
                line = line.rstrip('\r\n')
                if '=' in line and not line.lstrip().startswith('#'):
                    key, value = line.split('=', 1)
                    values[key.strip()] = value
    except (OSError, UnicodeDecodeError):
        pass
    return values


def _config_metadata(temp_dir):
    """The book metadata an earlier run recorded in config.txt, keyed as create_config_file takes it."""
    stored = _config_values(temp_dir)
    return {key: stored[name] for key, name in (
        ('title', 'original_title'), ('creator', 'creator'),
        ('publisher', 'publisher'), ('language', 'source_language'),
    ) if name in stored}


def _stored_target_lang(temp_dir, stored):
    """The target language a temp dir was converted for, or None if unrecorded.

    A versioned fingerprint records it; for an older one, or none, only a
    valid output_lang in config.txt does."""
    if "version" in stored:
        return stored["target_lang"]
    try:
        return normalize_target_lang(_config_values(temp_dir).get("output_lang", ""))
    except ValueError:
        return None


def _language_mismatch(temp_dir, stored_lang, target_lang):
    return 'mismatch', (
        f"{temp_dir}/ holds a translation into {stored_lang}; this run asks for "
        f"{target_lang}. Mixing them would give a book in two languages."
    )


def _check_unfingerprinted_cache(temp_dir, identity, input_file):
    """check_source_cache for a cache made by a version without fingerprints."""
    recorded = _config_values(temp_dir).get("input_file", "")
    name = os.path.basename(input_file) if input_file else None
    if not (name and recorded and os.path.basename(recorded) == _config_value(name)):
        return 'unknown', (
            f"{temp_dir}/ holds a conversion by an older version, without "
            f"{SOURCE_FINGERPRINT_FILE}, of "
            + (f"a file called {os.path.basename(recorded)!r}" if recorded else "an unrecorded file")
            + ", so it cannot be tied to this book."
        )
    if identity["parser"]:
        return 'mismatch', (
            f"{temp_dir}/ holds a conversion by an older version, made without a parser; this "
            f"run asks for {identity['parser']!r}, which would give different chunks."
        )
    stored_lang = _stored_target_lang(temp_dir, {})
    if stored_lang is None:
        return 'unknown', (
            f"{temp_dir}/ holds a conversion by an older version, without "
            f"{SOURCE_FINGERPRINT_FILE}, and its config.txt records no usable target "
            f"language, so it cannot be tied to this run."
        )
    if stored_lang != identity["target_lang"]:
        return _language_mismatch(temp_dir, stored_lang, identity["target_lang"])
    return 'adopt', (
        f"{temp_dir}/ holds a conversion by an older version, without "
        f"{SOURCE_FINGERPRINT_FILE}. Its config.txt names a file called {name!r} and the "
        f"target language {stored_lang}, so it is taken to be this book's and fingerprinted "
        f"now. If that file was replaced since, set temp_root to another directory and "
        f"convert again."
    )


def check_source_cache(temp_dir, identity, input_file=None):
    """Compare the temp dir's recorded identity with the current run.

    Returns (status, message):
      (None, None)          — absent or empty temp dir, or the identity matches.
      ('adopt', message)    — cache from a version without fingerprints whose
                              config.txt names a file of the same name as
                              input_file and the same target language, made
                              without a parser: take it as this book's (keeps old
                              temp dirs resumable) and record the identity now.
      ('restart', None)     — this book's temp dir, recorded with other settings
                              by a run that converted nothing: record this run's.
      ('mismatch', message) — built from other source bytes, with another
                              parser, or for another target language.
      ('unknown', message)  — files that cannot be tied to this book: an
                              unreadable fingerprint, a cache without fingerprint
                              for another or unrecorded file name or language,
                              or files translate-book did not write.

    Source content is compared by sha256 and size, so moving or renaming the
    source file within the same format does not invalidate the cache.
    """
    if not os.path.isdir(temp_dir):
        return None, None
    try:
        stored = _load_source_fingerprint(temp_dir)
    except UnreadableFingerprint as e:
        return 'unknown', (
            f"{temp_dir}/{SOURCE_FINGERPRINT_FILE} cannot be read ({e}), so it is not known "
            f"which book and settings {temp_dir}/ holds."
        )
    # A PDF selection caches no input.html. Refuse to adopt it as a full
    # translation before Calibre writes files, even if its fingerprint was lost.
    if (not identity.get("preserve_sections") and not (stored or {}).get("preserve_sections")
            and os.path.splitext(input_file or identity["path"])[1].lower() == ".pdf"):
        path = os.path.join(temp_dir, "manifest.json")
        if os.path.lexists(path):
            if not stat.S_ISREG(os.lstat(path).st_mode):
                return 'unknown', f"{path} is not a regular file."
            with open(path, "rb") as f:
                if b'"preservation"' in f.read():
                    return 'unknown', f"{path} holds a PDF selection without a matching fingerprint."
    if stored is None:
        if not _has_reusable_source_cache(temp_dir):
            if os.listdir(temp_dir):
                return 'unknown', (
                    f"{temp_dir}/ is not empty and holds no translate-book conversion, "
                    f"so it is not used.")
            return None, None
        if identity.get("preserve_sections"):
            format_name = SELECTION_FORMATS[identity["version"]]
            return 'unknown', f"{temp_dir}/ has no fingerprint for this {format_name} selection."
        if "input_extension" in identity:
            return 'unknown', f"{temp_dir}/ has no fingerprint for this {identity['input_extension']} book."
        return _check_unfingerprinted_cache(temp_dir, identity, input_file)

    if stored["sha256"] != identity["sha256"] or stored["size"] != identity["size"]:
        return 'mismatch', (
            f"{temp_dir}/ was created from different source bytes: {stored.get('path')!r} "
            f"(sha256 {str(stored.get('sha256', ''))[:12]}...), while this run converts "
            f"{identity['path']!r} (sha256 {identity['sha256'][:12]}...). Reusing its chunks "
            f"would translate the wrong book. Two books can get the same temp directory name "
            f"because the name keeps only letters, digits, '.', '_' and '-' and is shortened."
        )
    # The same bytes can mean different things in, for example, TXT and Markdown.
    if stored.get("input_extension") != identity.get("input_extension"):
        return 'mismatch', f"{temp_dir}/ was created for a different input format."
    if not _has_reusable_source_cache(temp_dir):
        return (None, None) if stored == identity else ('restart', None)
    previous = SELECTION_FORMATS.get(stored.get("version"))
    current = SELECTION_FORMATS.get(identity["version"])
    if previous and current and previous != current:
        return 'mismatch', f"{temp_dir}/ was split from {previous}. This run requests {current}."
    if any(stored.get(k) != identity.get(k) for k in ("preserve_sections", "section_rules", "chunk_size")):
        return 'mismatch', (f"{temp_dir}/ used a different {previous or current} selection, rule version or chunk size. "
                            "Reusing its chunks could mistake source text for a translation.")
    stored_parser = stored.get("parser")
    if stored_parser != identity["parser"]:
        return 'mismatch', (
            f"{temp_dir}/ was converted with "
            + (f"the parser {stored_parser!r}" if stored_parser else "no parser")
            + "; this run asks for "
            + (f"the parser {identity['parser']!r}" if identity['parser'] else "no parser")
            + ", which would give different chunks."
        )
    stored_lang = _stored_target_lang(temp_dir, stored)
    if stored_lang is None:
        return 'unknown', (
            f"{temp_dir}/{SOURCE_FINGERPRINT_FILE} was written by an older version, which "
            f"did not record the target language, and config.txt records no usable one, so "
            f"it is not known which language {temp_dir}/ holds."
        )
    if stored_lang != identity["target_lang"]:
        return _language_mismatch(temp_dir, stored_lang, identity["target_lang"])
    return None, None


def _refuse(status, message, temp_dir):
    if status == 'unknown':
        advice = "Set temp_root to another directory to convert this book there."
    else:
        advice = (f"To convert this book, set temp_root to another directory. To continue the "
                  f"run in {temp_dir}/, use the source file, parser and target language it "
                  f"was made from.")
    raise TempDirError(f"{message}\nNothing was changed. {advice}")


def _migrate_legacy_temp_dir(legacy, temp_dir, identity, input_file):
    """Rename this book's temp dir from its 1.x name to temp_dir, when that is safe.

    Renames only a real directory (never a symlink) that verifiably holds this
    book's conversion, and only when temp_dir does not exist. Returns the notes
    to print; raises TempDirError when this book's cache and temp_dir conflict.
    """
    if os.path.islink(legacy):
        raise TempDirError(
            f"{legacy} is a symlink, and translate-book never renames a symlink to the new "
            f"temp directory name {temp_dir}. If it leads to this book's earlier run, move "
            f"that directory to {temp_dir} yourself; otherwise rename or move the symlink. "
            f"Then run again, or set temp_root to another directory."
        )
    if not os.path.isdir(legacy):
        return []
    if os.path.lexists(temp_dir) and os.path.isdir(temp_dir) and os.path.samefile(legacy, temp_dir):
        return []  # the same directory under another spelling (case or Unicode form)

    status, message = check_source_cache(legacy, identity, input_file)
    if status is None and not _has_reusable_source_cache(legacy) \
            and _load_source_fingerprint(legacy) is None:
        return []  # nothing to resume there
    if status in ('mismatch', 'unknown'):
        return [f"Note: {legacy} was left as it is: {message}"]

    if not os.path.lexists(temp_dir):
        try:
            os.rename(legacy, temp_dir)
        except OSError as e:
            raise TempDirError(
                f"Could not rename this book's temp directory {legacy} to {temp_dir}: {e}. "
                f"Nothing was changed; rename it yourself, then run again."
            ) from None
        return [f"Renamed {legacy} to {temp_dir}: temp directory names now keep only "
                f"letters, digits, '.', '_' and '-'."]

    target_status, _ = check_source_cache(temp_dir, identity, input_file)
    if target_status is None and _load_source_fingerprint(temp_dir) is not None:
        return [f"Note: {legacy} was left as it is; using {temp_dir}, which holds this "
                f"book's conversion too."]
    raise TempDirError(
        f"This book's earlier run is in {legacy}, which now has to be named {temp_dir}, "
        f"but {temp_dir} already exists and is not known to hold this book's conversion. "
        f"Nothing was changed. Rename or move {temp_dir} to free the name, then run again, "
        f"or set temp_root to another directory."
    )


class TempDirClaim(namedtuple("TempDirClaim", "directory fingerprint")):
    """What prepare_temp_dir() made, so that release_temp_dir() removes that only.

    directory is the temp dir as an Own if this run's os.mkdir created it;
    fingerprint is the fingerprint file as an Own if this run wrote it. Each
    is None otherwise: a run that joins a temp dir with this run's identity
    already in it owns neither.
    """
    __slots__ = ()

    def close(self):
        for own in self:
            if own is not None:
                own.close()


def prepare_temp_dir(input_file, temp_root, identity):
    """Return the temp dir for this run, after migrating, checking or claiming it.

    Raises TempDirError, without changing anything, when the temp dir is a
    symlink, belongs to another book or run, has an unreadable fingerprint, or
    holds files of unknown origin. A fresh temp dir gets the identity at once,
    so a second book whose name maps to the same directory is refused even
    while the first is converting; release_temp_dir() gives it up again when
    the run converts nothing. Returns (temp_dir, notes, TempDirClaim).
    """
    temp_dir = build_temp_dir(input_file, temp_root)
    notes = []
    if os.path.islink(temp_dir):
        raise TempDirError(f"{temp_dir} is a symlink; translate-book only works in a real "
                           f"directory. Set temp_root to another directory.")
    if os.path.lexists(temp_dir) and not os.path.isdir(temp_dir):
        raise TempDirError(f"{temp_dir} exists and is not a directory. Set temp_root to "
                           f"another directory.")
    legacy = legacy_temp_dir(input_file, temp_root)
    if legacy != temp_dir and os.path.lexists(legacy):
        notes += _migrate_legacy_temp_dir(legacy, temp_dir, identity, input_file)

    directory = None
    for _ in range(2):
        status, message = check_source_cache(temp_dir, identity, input_file)
        if status in ('mismatch', 'unknown'):
            _refuse(status, message, temp_dir)
        stored = _load_source_fingerprint(temp_dir)
        if (identity.get("version") == _FULL_EPUB_VERSION
                and (stored or {}).get("version") != _FULL_EPUB_VERSION
                and any(os.path.lexists(os.path.join(temp_dir, name)) for name in ("manifest.json", "input.md"))):
            # Preserve the old reader on a warm resume and when adopting a
            # pre-fingerprint cache. Cleanup can still require it later.
            identity["version"] = _FINGERPRINT_VERSION
        if status in ('adopt', 'restart'):
            if status == 'adopt':
                notes.append(f"Warning: {message}")
            return temp_dir, notes, TempDirClaim(directory, _write_source_fingerprint(temp_dir, identity))
        if stored is not None:
            return temp_dir, notes, TempDirClaim(directory, None)
        directory = directory or _make_temp_dir(temp_dir)
        fingerprint = _claim_temp_dir(temp_dir, identity)
        if fingerprint is not None:
            return temp_dir, notes, TempDirClaim(directory, fingerprint)
    raise TempDirError(f"Could not claim {temp_dir}; another conversion may be using it.")


def release_temp_dir(temp_dir, claim):
    """After a failed run, remove what prepare_temp_dir() made if temp_dir holds nothing else.

    The fingerprint goes only if this run wrote it (claim.fingerprint), it is
    still that file, and temp_dir holds nothing besides it, such as conversion
    state a re-run of the same book can resume; with nothing else there, it
    would only keep other settings or another book out. The temp dir goes too
    if this run created it (claim.directory) and it is then empty. Each goes
    only if it is still what this run made: it is checked where it is, moved
    to a name of this run's own, checked again and removed, or moved back.
    """
    if claim.fingerprint is None:
        return
    try:
        if os.listdir(temp_dir) != [SOURCE_FINGERPRINT_FILE]:
            return
    except OSError:
        return
    if _remove_own_file(os.path.join(temp_dir, SOURCE_FINGERPRINT_FILE), claim.fingerprint) \
            and claim.directory is not None:
        try:
            if os.listdir(temp_dir):
                return
        except OSError:
            return
        _remove_own_dir(temp_dir, claim.directory)


def copy_source(input_file, scratch, identity):
    """Copy the book into scratch and return the copy's absolute path.

    scratch is the OwnDir this run created for the copy, outside the temp dir.
    The copy is hashed as it is written, and conversion reads only the copy,
    so the chunks come from the bytes the identity names even if the file is
    replaced meanwhile. Raises SourceChanged when the bytes differ.
    """
    name = os.path.basename(input_file)
    copy = os.path.abspath(os.path.join(scratch.path, name))
    digest, size = hashlib.sha256(), 0

    def in_scratch(path, flags):
        return os.open(path, flags, 0o600, dir_fd=scratch.fileno())

    with open(input_file, 'rb') as src, open(name, 'xb', opener=in_scratch) as dst:
        for block in iter(lambda: src.read(1 << 20), b''):
            digest.update(block)
            size += len(block)
            dst.write(block)
    if digest.hexdigest() != identity["sha256"] or size != identity["size"]:
        raise SourceChanged(
            f"{input_file} changed while it was being read (it now has {size} bytes, sha256 "
            f"{digest.hexdigest()[:12]}...). Nothing was converted; once the file stays the "
            f"same, run this step again."
        )
    return copy


def setup_temp_directory(temp_dir, html_file, images_dir):
    """Copy the HTML and images into the temp dir, keeping copies made before."""
    try:
        os.makedirs(temp_dir, exist_ok=True)

        input_html = os.path.join(temp_dir, "input.html")
        if os.path.exists(input_html):
            print(f"Skipping HTML copy - input.html already exists")
        else:
            shutil.copy2(html_file, input_html)
            print(f"Copied HTML to: {input_html}")

        if images_dir and os.path.exists(images_dir):
            target_images_dir = os.path.join(temp_dir, "images")
            if os.path.exists(target_images_dir):
                print(f"Skipping images copy - images directory already exists")
            else:
                shutil.copytree(images_dir, target_images_dir)
                print(f"Copied images to: {target_images_dir}")

        return temp_dir
    except Exception as e:
        print(f"Error setting up temp directory: {e}")
        return None


# =============================================================================
# Structural cleanup on pandoc's JSON AST (Calibre HTML -> Markdown)
# =============================================================================

_INLINE_TYPES = frozenset({
    "Str", "Emph", "Underline", "Strong", "Strikeout", "Superscript", "Subscript",
    "SmallCaps", "Quoted", "Cite", "Code", "Space", "SoftBreak", "LineBreak",
    "Math", "RawInline", "Link", "Image", "Note", "Span",
})
_SPACE_TYPES = frozenset({"Space", "SoftBreak", "LineBreak"})
_FORMATTING_TYPES = frozenset({
    "Emph", "Underline", "Strong", "Strikeout", "Superscript", "Subscript", "SmallCaps",
})
# Digits or note symbols, optionally bracketed and/or followed by a period:
# "1", "[12]", "(3)", "4.", "*", "†".
_FOOTNOTE_MARKER_RE = re.compile(r'^[\[(]?(\d{1,4}|[*†‡§¶‖]{1,3})[\])]?\.?$')
_NOTE_MARKER_TRAILERS = frozenset({".", ")", "]", ":"})


def _map_inline_lists(node, fn, top_down=False):
    """Rewrite every inline list of a pandoc JSON AST in place via fn(list) -> list."""
    if isinstance(node, dict):
        if isinstance(node.get("c"), list):
            _map_inline_lists(node["c"], fn, top_down)
        return
    if not isinstance(node, list):
        return
    is_inline_list = bool(node) and all(
        isinstance(x, dict) and x.get("t") in _INLINE_TYPES for x in node
    )
    if is_inline_list and top_down:
        node[:] = fn(node)
    for item in node:
        _map_inline_lists(item, fn, top_down)
    if is_inline_list and not top_down:
        node[:] = fn(node)


def _inline_text(inlines):
    parts = []
    for x in inlines:
        t = x.get("t")
        if t == "Str":
            parts.append(x["c"])
        elif t in _SPACE_TYPES:
            parts.append(" ")
        elif t in _FORMATTING_TYPES:
            parts.append(_inline_text(x["c"]))
        elif t in ("Span", "Link", "Quoted"):
            parts.append(_inline_text(x["c"][1]))
        elif t == "Code":
            parts.append(x["c"][1])
    return "".join(parts)


def _is_anchor(inline):
    """An element that renders nothing, e.g. an id-only <a id="page_12"/>."""
    if inline.get("t") not in ("Span", "Link"):
        return False
    return all(_is_anchor(x) for x in inline["c"][1])


def _is_filler(inline):
    """Whitespace, or a span/link holding nothing but whitespace and anchors."""
    if inline.get("t") in _SPACE_TYPES:
        return True
    if inline.get("t") not in ("Span", "Link"):
        return False
    return all(_is_filler(x) for x in inline["c"][1])


def _footnote_marker(inlines):
    match = _FOOTNOTE_MARKER_RE.match(_inline_text(inlines).strip())
    return match.group(1) if match else None


def _footnote_link(inline):
    """Return (link, anchor ids) when inline is a footnote-marker link to an in-book target.

    The link may sit alone or inside <sup>/<span> wrappers; the ids are every
    anchor a note's back-link may point at (the link's own id and its wrapping
    spans' ids).
    """
    t = inline.get("t")
    if t == "Link":
        attr, content, (url, _title) = inline["c"]
        if url.startswith("#") and len(url) > 1 and _footnote_marker(content):
            return inline, [attr[0]] if attr[0] else []
        return None
    if t in ("Superscript", "Span"):
        content = inline["c"] if t == "Superscript" else inline["c"][1]
        solid = [x for x in content if not _is_filler(x)]
        if len(solid) == 1:
            found = _footnote_link(solid[0])
            if found and t == "Span" and inline["c"][0][0]:
                found[1].append(inline["c"][0][0])
            return found
    return None


def _index_footnote_refs(blocks):
    """Map anchor id -> footnote reference link, for marker links inside running text.

    A marker link that opens its line is a note's back-link or a contents
    entry, never a reference, so it is not indexed.
    """
    refs = {}

    def visit(inlines):
        after_text = False
        for x in inlines:
            if after_text:
                found = _footnote_link(x)
                if found:
                    link, anchor_ids = found
                    for anchor_id in anchor_ids:
                        refs.setdefault(anchor_id, link)
            if not _is_filler(x):
                after_text = True
        return inlines

    _map_inline_lists(blocks, visit)
    return refs


def _note_body(block, refs):
    """Return (reference link, note inlines) when block opens with a back-link to a known reference."""
    if block.get("t") not in ("Para", "Plain"):
        return None
    inlines = block["c"]
    while len(inlines) == 1 and inlines[0].get("t") == "Span":
        # Pandoc keeps the id of an element around all of a paragraph's
        # text, such as <li id="n1"> with inline content, on a span.
        inlines = inlines[0]["c"][1]
    i = 0
    while i < len(inlines) and _is_filler(inlines[i]):
        i += 1
    found = _footnote_link(inlines[i]) if i < len(inlines) else None
    if not found:
        return None
    backlink = found[0]
    ref = refs.get(backlink["c"][2][0][1:])
    if ref is None or _footnote_marker(ref["c"][1]) != _footnote_marker(backlink["c"][1]):
        return None
    body = inlines[i + 1:]
    while body and (
        _is_filler(body[0])
        or (body[0].get("t") == "Str" and body[0]["c"] in _NOTE_MARKER_TRAILERS)
    ):
        body = body[1:]
    return (ref, body) if body else None


def _solid_blocks(blocks):
    """The blocks that are not empty or anchor-only paragraphs."""
    return [b for b in blocks if not (
        b.get("t") in ("Para", "Plain") and all(_is_filler(x) for x in b["c"])
    )]


def _item_blocks(blocks):
    """The solid blocks of a list item, with the divs that open it opened up.

    Pandoc reads <li id="n1"><p>...</p></li> as an item holding a div with
    that id around the paragraphs (it drops an id on a <p>), and keeps a
    <div> written in the <li>.
    """
    solid = _solid_blocks(blocks)
    while solid and solid[0].get("t") == "Div":
        solid = _solid_blocks(solid[0]["c"][1]) + solid[1:]
    return solid


def _walk(node):
    """Every element of a pandoc JSON AST inside node, at any depth, node included."""
    if isinstance(node, dict):
        yield node
        node = node.get("c")
    if isinstance(node, list):
        for x in node:
            yield from _walk(x)


def _item_groups(block):
    """The lists of items in block: a list's items, and each definition list term's definitions."""
    t = block.get("t")
    if t == "BulletList":
        return [block["c"]]
    if t == "OrderedList":
        return [block["c"][1]]
    if t == "DefinitionList":
        return [definitions for _term, definitions in block["c"]]
    return []


def _block_lists(block):
    """Every block list directly inside block, in order.

    These are its items and definitions, the body of a div or block quote, a
    figure's caption and body, and a table's caption and cells.
    """
    t, c = block.get("t"), block.get("c")
    if t == "BlockQuote":
        return [c]
    if t == "Div":
        return [c[1]]
    if t == "Figure":
        return [c[1][1], c[2]]
    if t == "Table":
        _attr, caption, _widths, head, bodies, foot = c
        rows = head[1] + [row for body in bodies for row in body[2] + body[3]] + foot[1]
        return [caption[1]] + [cell[4] for row in rows for cell in row[1]]
    return [item for group in _item_groups(block) for item in group]


def _notes_in(node, refs):
    """The references of the notes anywhere in node, in tables and figures too."""
    return [hit[0] for x in _walk(node) if (hit := _note_body(x, refs))]


# A table row or figure caption that links back to the text is as likely a
# cross-reference as a note, so notes there are not paired; _notes_in still
# sees them, so they keep any note around them from taking them in.
_UNPAIRED = ("Table", "Figure")


def _carried_ids(block, refs, owner):
    """The ids a note carries: its nearest ancestor's with one, and those on it up to its back-link, that included."""
    ids = {owner}
    for x in _walk(block):
        if x.get("t") in ("Div", "Span", "Link"):
            ids.add(x["c"][0][0])
        if x.get("t") == "Link" and x["c"][2][0][:1] == "#" and x["c"][2][0][1:] in refs:
            break
    return ids


def _collect_notes(blocks, refs, found, owner=""):
    """Append (ref, container, block, note blocks, carried ids) for the notes in blocks.

    A note is a paragraph that opens with a back-link to a known reference
    (_note_body); nothing else counts as one. A list item or definition
    (EPUB endnotes are often an <ol> of <li> notes), or a div the reference
    points at, that opens with note K and holds no note but K at any depth
    is that note as a whole, later blocks included; otherwise each note
    inside it is a note on its own. Notes in tables and figures are left.
    owner is the id of the nearest div around blocks that has one.
    """
    for block in blocks:
        hit = _note_body(block, refs)
        if hit:
            found.append((hit[0], blocks, block, [{"t": "Para", "c": hit[1]}], _carried_ids(block, refs, owner)))
        elif _item_groups(block):
            for items in _item_groups(block):
                for item in items:
                    _collect_whole(items, item, item, _item_blocks(item), None, owner, refs, found)
        elif block.get("t") == "Div":
            attr, inner = block["c"]
            _collect_whole(blocks, block, inner, _solid_blocks(inner), attr[0], owner, refs, found)
        elif block.get("t") not in _UNPAIRED:
            for inner in _block_lists(block):
                _collect_notes(inner, refs, found, owner)


def _collect_whole(container, block, inner, solid, target, owner, refs, found):
    """Collect block (an item, or a div) as one note, or else the notes inside it.

    target is the div's id, which the reference must point at (a div is the
    whole note only then), or None for an item.
    """
    inside = []
    _collect_notes(inner, refs, inside, target or owner)
    hit = _note_body(solid[0], refs) if solid else None
    if (hit and (target is None or hit[0]["c"][2][0] == "#" + target)
            and all(ref is hit[0] for ref in _notes_in(inner, refs))):
        found.append((hit[0], container, block, [{"t": "Para", "c": hit[1]}] + solid[1:],
                      _carried_ids(block, refs, owner)))
    else:
        found.extend(inside)


def _pandoc_notes(node):
    """Return the block lists of the Note elements found anywhere in node."""
    return [x["c"] for x in _walk(node) if x.get("t") == "Note"]


def convert_footnotes(blocks):
    """Turn EPUB-style footnotes into pandoc notes. Returns the number converted.

    A reference is a short marker link in running text (`<a href="#n1"><sup>1</sup></a>`,
    `<sup><a>1</a></sup>`, `[1]`); its note is the paragraph, list item or
    definition (or the div the reference points at), outside tables and
    figures, that opens with a back-link to that reference with the same
    marker. Calibre renames ids and classes, so pairing relies only on this
    two-way link structure. Pandoc's Markdown writer then numbers the notes
    across the whole book, so labels stay unique when per-chapter numbering
    restarts.
    """
    refs = _index_footnote_refs(blocks)
    if not refs:
        return 0
    candidates = []
    _collect_notes(blocks, refs, candidates)

    # A paragraph inside one note can open like another note. When a
    # reference has several notes, the first that carries the id the
    # reference points at wins; failing that, the first.
    notes, carried = {}, {}
    for ref, container, block, content, ids in candidates:
        key, target = id(ref), ref["c"][2][0][1:]
        if key not in notes or (target in ids and target not in carried[key]):
            notes[key], carried[key] = (container, block, content), ids
    # Pandoc before 3.13 drops a note written inside another note, so nothing
    # that would end up nested is converted: a reference inside a note (one
    # pandoc already read, e.g. a DPUB-ARIA note, or one converted here) stays
    # inline, and a note whose text holds a pandoc note stays a paragraph.
    nested = set()
    for note in _pandoc_notes(blocks) + [[block] for _container, block, _content in notes.values()]:
        nested.update(id(link) for link in _index_footnote_refs(note).values())
    for key, (_container, _block, content) in notes.items():
        if _pandoc_notes(content):
            nested.add(key)
    for key in nested:
        notes.pop(key, None)

    used = set()

    def replace(inlines):
        out = []
        for x in inlines:
            found = _footnote_link(x)
            key = id(found[0]) if found else None
            if key in notes and key not in used:
                used.add(key)
                out.append({"t": "Note", "c": notes[key][2]})
            else:
                out.append(x)
        return out

    _map_inline_lists(blocks, replace, top_down=True)

    emptied = set()
    for key in used:
        container, block, _content = notes[key]
        for i, candidate in enumerate(container):
            if candidate is block:
                del container[i]
                emptied.add(id(container))
                break
    _drop_emptied_items(blocks, emptied)
    return len(used)


def _empty_blocks(blocks):
    """True when blocks show nothing: empty or anchor-only paragraphs, lists without items, divs and quotes of them."""
    return all(
        (b.get("t") in ("Para", "Plain") and all(_is_filler(x) for x in b["c"]))
        or (b.get("t") in ("Div", "BlockQuote") and all(_empty_blocks(x) for x in _block_lists(b)))
        or (b.get("t") in ("OrderedList", "BulletList") and not _block_lists(b))
        for b in blocks
    )


def _drop_emptied_items(blocks, emptied):
    """Drop the items, definitions, divs, block quotes and lists a pairing emptied.

    A pairing empties a container when it takes at least one block out of
    it, at any depth, and what is left shows nothing (_empty_blocks); what
    is left goes with it, empty lists and divs included. emptied holds the
    ids of the block and item lists a note was taken from. Returns whether
    blocks lost anything, at any depth. Whatever lost nothing stays as it
    is, empty or not, and a definition list keeps the term of a definition
    that goes.
    """
    lost = id(blocks) in emptied
    kept = []
    for block in blocks:
        block_lost = False
        groups = _item_groups(block)
        for items in groups:
            left = []
            for item in items:
                item_lost = _drop_emptied_items(item, emptied)
                block_lost = block_lost or item_lost
                if not (item_lost and _empty_blocks(item)):
                    left.append(item)
            block_lost = block_lost or id(items) in emptied
            items[:] = left
        if not groups:
            for inner in _block_lists(block):
                block_lost = _drop_emptied_items(inner, emptied) or block_lost
        lost = lost or block_lost
        if not (block_lost and _empty_blocks([block])):
            kept.append(block)
    blocks[:] = kept
    return lost


_URL_SCHEME = re.compile(r"^[A-Za-z][A-Za-z0-9+.-]*:")


def _is_in_book_target(target):
    """True for a link into the source book rather than out of it.

    Calibre rewrites resolvable in-book links to `#anchor` targets, but a link
    to a part of the book it did not keep (a cover page, a nav file) stays a
    relative file link such as `9780063517578_Cover.xhtml#cover`. Neither kind
    can resolve in the translated book, so both lose their target.
    """
    return target.startswith("#") or not _URL_SCHEME.match(target)


def _unwrap_inline_markup(inlines):
    """Unwrap spans and in-book links, clear the attributes of other links, and
    drop empty anchors inside text.

    Lists made only of anchors are left alone: they become `[]` lines that
    clean_calibre_markers() drops after its page-number pass, which keeps that
    pass seeing the same neighbouring lines as before.
    """
    if all(_is_filler(x) for x in inlines):
        return inlines
    out = []
    # Unwrapped children are processed in turn, so an anchor nested in a span
    # is still dropped while the span's spaces and line breaks are kept.
    pending = list(reversed(inlines))
    while pending:
        x = pending.pop()
        t = x.get("t")
        if _is_anchor(x):
            continue
        if t == "Span" or (t == "Link" and (_is_in_book_target(x["c"][2][0]) or _is_filler(x))):
            pending.extend(reversed(x["c"][1]))
        else:
            if t == "Link":
                x["c"][0] = ["", [], []]
            out.append(x)
    # Re-join text split by an unwrapped element, as pandoc's readers would:
    # the Markdown writer only escapes a leading "4." or "#" it sees in one Str.
    merged = []
    for x in out:
        if merged and x.get("t") == "Str" and merged[-1].get("t") == "Str":
            merged[-1] = {"t": "Str", "c": merged[-1]["c"] + x["c"]}
        else:
            merged.append(x)
    return merged


def _clear_header_attributes(node):
    if isinstance(node, dict):
        if node.get("t") == "Header":
            node["c"][1] = ["", [], []]
        if isinstance(node.get("c"), list):
            _clear_header_attributes(node["c"])
    elif isinstance(node, list):
        for item in node:
            _clear_header_attributes(item)


def clean_calibre_ast(doc):
    """Structural cleanup of a pandoc JSON AST read from Calibre's HTML, in place.

    - EPUB footnotes become real pandoc notes (see convert_footnotes()).
    - In-book links (`#anchor` or a relative file such as `Cover.xhtml#c`) lose
      their targets but keep their text: what they point at does not survive
      into the translated book.
    - Spans are unwrapped, so `{lang="…"}` and class attributes never reach
      the Markdown.
    - Empty anchors inside text (`<a id="page_12"/>`) are dropped.
    - Heading and link attributes are cleared, whatever their id or class
      (external links keep their URL and title).
    """
    blocks = doc.get("blocks", [])
    footnotes = convert_footnotes(blocks)
    _map_inline_lists(blocks, _unwrap_inline_markup)
    _clear_header_attributes(blocks)
    return footnotes


# Navigation that an EPUB's nav document holds; Calibre keeps it as body text
# when the nav document is in the spine. Values of type (epub:type) or role.
_NAV_KINDS = frozenset({"toc", "doc-toc", "page-list", "doc-pagelist", "landmarks"})
_PLAIN_PRE = re.compile(r"([^<]+)</pre\s*>", re.I)
_VOID_TAGS = frozenset({
    "area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta",
    "param", "source", "track", "wbr",
})


def _attr_tokens(attrs, *names):
    return {token.lower() for name, value in attrs if name in names
            for token in (value or "").split()}


class _CalibreHtmlScan(HTMLParser):
    """Find the nav blocks and note references prepare_calibre_html() rewrites.

    Offsets are character offsets into the scanned text.
    """

    def __init__(self, text):
        super().__init__(convert_charrefs=False)
        self._text = text
        self._line_starts = [0] + [m.end() for m in re.finditer("\n", text)]
        self._stack = []        # (tag, role attribute or None)
        self._nav = None        # [start, nav depth] of the nav block being dropped
        self.navs = []          # (start, end)
        self.plain_pre = []     # contents of a pre with no nested markup
        self.noterefs = []      # (start, start tag text, target id)
        self.endnote_ids = set()

    def _offset(self):
        line, column = self.getpos()
        return self._line_starts[line - 1] + column

    def _pandoc_fills_note(self):
        """True when pandoc 3.6+ fills a note from an <li id> opened here.

        It does for an <li> whose nearest list is an <ol> below an element whose
        role is exactly "doc-endnotes" (that role on the <ol> itself does not
        count). Pandoc 3.6+ takes every <ol> inside such an element out of the
        text as a note list, so an <li> nested in another <ol> there, which 3.6
        still fills and 3.14 leaves empty, loses its text on 3.14 whether the
        reference keeps its role or not; it counts as filled.
        """
        lists = [i for i, (tag, _role) in enumerate(self._stack) if tag in ("ol", "ul")]
        if not lists or self._stack[lists[-1]][0] != "ol":
            return False
        return any(role == "doc-endnotes" for _tag, role in self._stack[:lists[-1]])

    def _close_nav(self, end):
        self._nav[1] -= 1
        if not self._nav[1]:
            self.navs.append((self._nav[0], end))
            self._nav = None

    def handle_starttag(self, tag, attrs):
        start = self._offset()
        values = dict(attrs)
        if tag == "nav":
            if self._nav is not None:
                self._nav[1] += 1
            elif _attr_tokens(attrs, "type", "epub:type", "role") & _NAV_KINDS:
                self._nav = [start, 1]
        elif self._nav is not None:
            pass
        elif tag == "pre":
            match = _PLAIN_PRE.match(self._text, start + len(self.get_starttag_text()))
            if match:
                self.plain_pre.append(match.span(1))
        elif tag == "a" and values.get("role") == "doc-noteref":
            # Pandoc reads a link as a note only when role is exactly this.
            href = values.get("href") or ""
            if href.startswith("#"):
                self.noterefs.append((start, self.get_starttag_text(), href[1:]))
        elif tag == "li" and values.get("id") and self._pandoc_fills_note():
            self.endnote_ids.add(values["id"])
        if tag not in _VOID_TAGS:
            self._stack.append((tag, values.get("role")))

    def handle_startendtag(self, tag, attrs):
        start = self._offset()
        self.handle_starttag(tag, attrs)
        if tag not in _VOID_TAGS:
            self._stack.pop()
        if tag == "nav" and self._nav is not None:
            self._close_nav(start + len(self.get_starttag_text()))

    def handle_endtag(self, tag):
        if tag == "nav" and self._nav is not None:
            end = self._text.find(">", self._offset())
            self._close_nav(len(self._text) if end < 0 else end + 1)
        for i in range(len(self._stack) - 1, -1, -1):
            if self._stack[i][0] == tag:
                del self._stack[i:]
                break


_TAG_NAME = re.compile(r"<[^\s/>]+")
_ATTRIBUTE = re.compile(r"""\s*([^\s"'/>=][^\s/>=]*)(?:\s*=\s*(?:"[^"]*"|'[^']*'|[^\s>]*))?""")


def _without_role(tag):
    """Return start tag text without its role attribute."""
    pos = _TAG_NAME.match(tag).end()
    while True:
        m = _ATTRIBUTE.match(tag, pos)
        if not m:
            return tag
        if m.group(1).lower() == "role":
            rest = tag[m.end():]
            # Keep what followed apart from what preceded: <a role="x"href="#n1">.
            gap = "" if rest[:1] in ("", ">", "/") or rest[:1].isspace() else " "
            return tag[:m.start()] + gap + rest
        pos = m.end()


def prepare_calibre_html(html, *, protect_pre=False):
    """Take out of Calibre's HTML what pandoc would turn into the wrong Markdown.

    - The table of contents, page list and landmarks of an EPUB's nav document
      (<nav> with that type or role) are removed: they are navigation, not
      text to translate, and the built book gets a TOC from its headings.
    - role="doc-noteref" is removed from a note reference unless pandoc 3.6+
      fills the note from its target (see _CalibreHtmlScan._pandoc_fills_note).
      Pandoc turns a reference to any other target into an empty note and
      drops the link, so convert_footnotes() could no longer pair it; without
      the role it stays a link, as older pandoc reads it.

    Returns the text unchanged when there is nothing to take out.
    """
    scan = _CalibreHtmlScan(html)
    scan.feed(html)
    scan.close()
    edits = [(start, end, "") for start, end in scan.navs]
    if protect_pre:
        # Pandoc 3.15 reads a bare pre as prose with NBSP padding. Give
        # plain preformatted text the same CodeBlock as in earlier readers.
        for start, end in scan.plain_pre:
            edits.append((start, end, "<code>" + html[start:end] + "</code>"))
    for start, tag, target in scan.noterefs:
        if target not in scan.endnote_ids and html.startswith(tag, start):
            edits.append((start, start + len(tag), _without_role(tag)))
    out, pos = [], 0
    for start, end, replacement in sorted(edits):
        out.append(html[pos:start])
        out.append(replacement)
        pos = end
    out.append(html[pos:])
    return "".join(out)


def _pandoc_html_to_json(html):
    """Give the HTML reader only the document on stdin, without access to linked resources."""
    return run_pandoc(["--sandbox", "-f", "html", "-t", "json"], input_text=html, document=True).stdout


def _pandoc_json_to_markdown(json_text):
    # Keep typographic dashes and quotes as Unicode. Put each note right
    # after the paragraph citing it, usually in the same chunk.
    return run_pandoc(["-f", "json", "-t", "markdown-smart", "--wrap=none",
                       "--reference-location=block"], input_text=json_text, document=True).stdout


def _fence_section_wrappers(blocks, nonce):
    """Make Pandoc 3.1 write fences for plain divs around our section markers.

    It otherwise emits raw <div> tags. The normal Calibre cleanup removes
    fences, so the markers reach the top level without relaxing the checks
    for raw HTML, lists, code or tables in sections.extract().
    """
    found = False
    for block in blocks:
        if block["t"] == "Div":
            attr, inner = block["c"]
            if _fence_section_wrappers(inner, nonce):
                if attr == ["", [], []]:
                    attr[1].append("calibre")
                found = True
        elif block["t"] == "Para" and len(block["c"]) == 1:
            inline = block["c"][0]
            if inline["t"] == "Str" and inline["c"].startswith(nonce):
                found = True
    return found


def _normalize_prose_spaces(inlines):
    """Expose NBSPs as word boundaries before Pandoc escapes Markdown.

    The walk is bottom-up. Move padding out of emphasis so nested formatting
    keeps the spaces between words without putting them inside the delimiters.
    Code, math and link targets have no Str nodes and stay unchanged.
    """
    result = []

    def space():
        if not result or result[-1]["t"] != "Space":
            result.append({"t": "Space"})

    for item in inlines:
        kind = item["t"]
        if kind == "Str" and "\u00a0" in item["c"]:
            for i, word in enumerate(item["c"].split("\u00a0")):
                if i:
                    space()
                if word:
                    result.append({"t": "Str", "c": word})
        elif kind in ("Space", "SoftBreak"):
            # With --wrap=none, a soft wrap also adds space inside delimiters.
            space()
        elif kind in _FORMATTING_TYPES:
            inner = item["c"]
            if inner and inner[0]["t"] == "Space":
                inner.pop(0)
                space()
            trailing = bool(inner) and inner[-1]["t"] == "Space"
            if trailing:
                inner.pop()
            if inner:
                result.append(item)
            if trailing:
                space()
        else:
            result.append(item)
    return result


def _prepare_paragraph_starts(blocks):
    """Remove Calibre's paragraph padding before Pandoc escapes Markdown syntax.

    Leave code nodes alone. Strip the padding before checking for literal
    fence and separator lines.
    """
    for block in _walk(blocks):
        if block.get("t") not in ("Para", "Plain"):
            continue
        inlines = block["c"]
        start = 0
        for item in inlines:
            if item["t"] == "Str":
                item["c"] = item["c"].lstrip(" \t\u00a0\u3000\ufeff")
                if item["c"]:
                    break
            elif item["t"] not in ("Space", "SoftBreak"):
                break
            start += 1
        del inlines[:start]
        if inlines and inlines[-1]["t"] == "Space":
            inlines.pop()
        if inlines and inlines[0]["t"] == "Str":
            text = inlines[0]["c"]
            # Pandoc leaves these literal prefixes unescaped. They would be
            # dropped as a Div fence or read back as a horizontal rule.
            if text.startswith(":::"):
                inlines[0]["c"] = text[1:]
                inlines.insert(0, {"t": "RawInline", "c": ["markdown", "&#58;"]})
            elif len(inlines) == 1 and re.fullmatch(r"-{3,}", text):
                # Escape every dash so the book's smart punctuation keeps them literal.
                inlines[0] = {"t": "RawInline", "c": ["markdown", r"\-" * len(text)]}


def _flatten_fb2_note_links(blocks):
    """Keep bracketed note numbers as text when in-book links are unwrapped.

    Calibre adds a superscript even if the source already has one. Pandoc
    parses the contents of a superscript twice, so a bracketed 1 can link
    to chapter 1 despite the Markdown writer escaping the brackets.
    """
    for link in _walk(blocks):
        if link.get("t") != "Link" or not link["c"][2][0].startswith("#"):
            continue
        label = link["c"][1]
        while len(label) == 1 and label[0]["t"] == "Superscript":
            label = label[0]["c"]
        if len(label) == 1 and label[0]["t"] == "Str" and re.fullmatch(r"\[\d+\]", label[0]["c"]):
            link["c"][1] = label


_FB2_NOTE_BODIES = {"notes", "comments", "footnotes"}
# Only inside a named notes body. A group title like "Part 1" remains a heading.
_FB2_NOTE_NUMBER = re.compile(
    r"(?:(?:note|footnote|comment|примечание|сноска|комментарий)\s+)?"
    r"(?:\d+|\[\s*\d+\s*\]|\(\s*\d+\s*\)|\{\s*\d+\s*\})\.?", re.I)


def _is_fb2_note_label(text):
    return bool(_FB2_NOTE_NUMBER.fullmatch(text) or _FOOTNOTE_MARKER_RE.fullmatch(text))


def _format_fb2_headings(blocks):
    """Keep scene breaks and individual endnotes out of the chapter list.

    Calibre starts each named body with an h4 and separates bodies with hr.
    A subtitle made of ornaments only is a scene break, even in the main body.
    """
    in_notes = False
    result = []
    for i, block in enumerate(blocks):
        kind = block["t"]
        if kind == "Div":
            _format_fb2_headings(block["c"][1])
        elif kind == "HorizontalRule":
            in_notes = False
        elif kind == "Header":
            level, _, title = block["c"]
            text = _inline_text(title).strip()
            following = blocks[i + 1] if i + 1 < len(blocks) else None
            if level == 4 and (i == 0 or blocks[i - 1]["t"] == "HorizontalRule"):
                in_notes = text.casefold() in _FB2_NOTE_BODIES
                # Prefer the author's title to a separate chunk for the body name.
                if in_notes and following and following["t"] == "Header":
                    heading = _inline_text(following["c"][2]).strip()
                    if any(ch.isalnum() for ch in heading) and not _is_fb2_note_label(heading):
                        continue
            if in_notes and _is_fb2_note_label(text):
                while title and title[-1]["t"] in _SPACE_TYPES:
                    title.pop()
                label = {"t": "Strong", "c": title}
                if following and following["t"] == "Para":
                    following["c"][:0] = [label, {"t": "Space"}]
                    continue
                block = {"t": "Para", "c": [label]}
            elif text and not any(ch.isalnum() for ch in text):
                block = {"t": "Para", "c": title}
        result.append(block)
    blocks[:] = result


def convert_html_to_markdown(html_file, md_file, strip_page_numbers=False, detect_page_numbers=True,
                             selection=None, input_extension=None, legacy_titles=False,
                             docx_markers=None, pdf_selection=None):
    """Convert HTML to Markdown using pandoc"""
    try:
        with open(html_file, encoding='utf-8') as f:
            html = f.read()
    except (OSError, UnicodeDecodeError) as e:
        print(f"Cannot read {html_file}: {e}")
        return False
    try:
        spans = None
        if pdf_selection is not None:
            import pdf_sections
            categories, metadata, spans = pdf_selection
            html, state = pdf_sections.annotate(html, categories, metadata)
        elif docx_markers is not None:
            state, spans = docx_markers
        elif selection is not None:
            categories, spans = selection
            html, state = sections.annotate(html, categories)
        elif input_extension == ".epub" or input_extension in FULL_ONLY_EXTENSIONS:
            # Calibre can retain titlepage and halftitlepage in other formats too.
            html, _ = sections.annotate(html, ())
        elif legacy_titles:
            html = sections.protect_legacy_titles(html)
        html = prepare_calibre_html(html, protect_pre=input_extension in FULL_ONLY_EXTENSIONS)
        doc = json.loads(_pandoc_html_to_json(html))
        if input_extension in FB2_EXTENSIONS:
            _flatten_fb2_note_links(doc["blocks"])
        footnotes = clean_calibre_ast(doc)
        if input_extension in FB2_EXTENSIONS:
            _format_fb2_headings(doc["blocks"])
        if input_extension in FULL_ONLY_EXTENSIONS:
            _map_inline_lists(doc["blocks"], _normalize_prose_spaces)
            _prepare_paragraph_starts(doc["blocks"])
        if spans is not None and state:
            _fence_section_wrappers(doc["blocks"], state[0])
        if footnotes:
            print(f"Converted {footnotes} footnote(s) to Markdown footnotes")
        # A rerun reuses input.md. Never expose a partial conversion as a cache hit.
        content = _pandoc_json_to_markdown(json.dumps(doc))
        content = content.replace('\ufeff', '')
        if input_extension not in FULL_ONLY_EXTENSIONS:
            content = content.replace('\u00a0', ' ')
        content = clean_calibre_markers(
            content,
            strip_page_numbers=strip_page_numbers,
            detect_page_numbers=detect_page_numbers,
        )

        if spans is not None:
            reader = "PDF" if pdf_selection is not None else "DOCX" if docx_markers is not None else "EPUB"
            content, found = sections.extract(content, state, reader)
            spans.extend(found)
        if not content or content.isspace():
            raise ValueError(f"{html_file} has no content to translate. Check the source and conversion.")
        _write_atomically(md_file, content.encode("utf-8"))
        print(f"Markdown conversion successful: {md_file}")
        return True
    except FileNotFoundError:
        print("The pandoc binary was not found. "
              "Install pandoc (https://pandoc.org/installing.html)")
        return False
    except TimedOut as e:
        print(f"HTML to Markdown conversion failed: pandoc timed out after {e.timeout} seconds")
        return False
    except subprocess.CalledProcessError as e:
        print(f"HTML to Markdown conversion failed: {(e.stderr or '').strip()[-500:]}")
        return False
    except Exception as e:
        print(f"HTML to Markdown conversion failed: {e}")
        return False


_PAGE_SEQUENCE_MIN_LENGTH = 4
_PAGE_SEQUENCE_MIN_RATIO = 0.5


def _detect_page_number_lines(lines):
    """Detect standalone-digit lines that form a monotonic page-number sequence.

    Returns a set of line indices that should be dropped as page numbers.

    Algorithm: collect every standalone-digit line in document order, find the
    Longest Non-Decreasing Subsequence (LNDS) of their integer values via
    bisect_right with parent-pointer reconstruction. If the LNDS is long enough
    and covers a large enough fraction of all standalone digits, treat those
    elements as page numbers. Outliers (years like 1984, chapter numbers,
    citation indices) sit off the monotonic spine and stay preserved.
    """
    digit_indices = []
    digit_values = []
    for i, line in enumerate(lines):
        s = line.strip()
        # Superscript footnote marks such as ¹ pass isdigit() but not int().
        if s.isdecimal():
            digit_indices.append(i)
            digit_values.append(int(s))

    n = len(digit_values)
    if n < _PAGE_SEQUENCE_MIN_LENGTH:
        return set()

    tails = []
    tails_idx = []
    parents = [-1] * n

    for i, v in enumerate(digit_values):
        pos = bisect.bisect_right(tails, v)
        if pos > 0:
            parents[i] = tails_idx[pos - 1]
        if pos == len(tails):
            tails.append(v)
            tails_idx.append(i)
        else:
            tails[pos] = v
            tails_idx[pos] = i

    lnds = []
    cur = tails_idx[-1]
    while cur != -1:
        lnds.append(cur)
        cur = parents[cur]
    lnds.reverse()

    if len(lnds) < _PAGE_SEQUENCE_MIN_LENGTH:
        return set()
    if len(lnds) / n < _PAGE_SEQUENCE_MIN_RATIO:
        return set()

    return {digit_indices[i] for i in lnds}


def _is_empty_anchor_line(line):
    """True for a body line that only holds empty anchors, e.g. `[]` or `[]{#page_3}`.

    Indented lines are code, never anchors; fenced code is excluded by the caller.
    """
    if line[:1].isspace():
        return False
    residue = re.sub(r'\{[^}]*\}|\(#[^)\s]*\)', '', line)
    return '[' in residue and not residue.strip('[] \t')


def clean_calibre_markers(content, strip_page_numbers=False, detect_page_numbers=True):
    """Clean up Calibre-specific markers from markdown content.

    With detect_page_numbers, standalone digit lines are handled in two layers:
      1. If a line is adjacent to Calibre noise (::: fence, .ct}/.cn} marker),
         drop it — clearly leftover.
      2. Otherwise, run LNDS over all standalone digits to detect a monotonic
         page-number sequence and drop those. Outliers like years (1984),
         chapter numbers, and citation indices stay preserved.

    detect_page_numbers=False keeps every standalone digit line: it is meant
    for formats whose page numbers are not text (EPUB anchors, DOCX footers),
    where such lines are chapter, verse or exercise numbers.

    Pass strip_page_numbers=True to bypass both layers and aggressively delete
    every standalone-digit line (legacy behavior).

    Lines holding only empty anchors are dropped as well, but they still count
    as neighbours for layer 1.
    """
    content = re.sub(r'\{\.calibre[^}]*\}', '', content)
    content = re.sub(r'\(#calibre_link-\d+\)', '', content)

    # Clean heading calibre attribute blocks: {#calibre_link-N .calibreN}
    content = re.sub(r'\s*\{#calibre_link-\d+[^}]*\}', '', content)

    # Clean [**text**] format to **text**
    content = re.sub(r'\[\*\*([^*]+)\*\*\]', r'**\1**', content)

    lines = content.split('\n')

    page_number_lines = _detect_page_number_lines(lines) if detect_page_numbers and not strip_page_numbers else set()
    code = code_lines(lines)

    def is_calibre_noise(line):
        s = line.strip()
        if not s:
            return False
        if s.startswith(':::'):
            return True
        if s.endswith('.ct}') or s.endswith('.cn}'):
            return True
        return False

    def prev_nonblank(idx):
        for j in range(idx - 1, -1, -1):
            if lines[j].strip():
                return lines[j]
        return None

    def next_nonblank(idx):
        for j in range(idx + 1, len(lines)):
            if lines[j].strip():
                return lines[j]
        return None

    cleaned_lines = []
    for i, line in enumerate(lines):
        stripped_line = line.strip()

        if stripped_line.startswith(':::'):
            continue
        if stripped_line.endswith('.ct}') or stripped_line.endswith('.cn}'):
            continue
        if i not in code and _is_empty_anchor_line(line):
            continue

        if re.match(r'^\s*\d+\s*$', line):
            if strip_page_numbers:
                continue
            if detect_page_numbers:
                if i in page_number_lines:
                    continue
                prev = prev_nonblank(i)
                nxt = next_nonblank(i)
                if (prev is not None and is_calibre_noise(prev)) or \
                   (nxt is not None and is_calibre_noise(nxt)):
                    continue
            # else: preserve as real content

        cleaned_lines.append(line)

    content = '\n'.join(cleaned_lines)
    content = re.sub(r'\n{3,}', '\n\n', content)
    return content


# =============================================================================
# Markdown input: pre-extracted Markdown (e.g. from MinerU / Marker / docling) skips Calibre
# =============================================================================

_SELECTION_VERSIONS = {'.epub': EPUB_SELECTION, '.docx': DOCX_SELECTION, '.pdf': PDF_SELECTION,
                       **dict.fromkeys(MARKDOWN_EXTENSIONS, MARKDOWN_SELECTION)}
CALIBRE_CONVERSION_METHOD = "calibre_htmlz"
MARKDOWN_CONVERSION_METHOD = "markdown"

_MD_IMG_RE = re.compile(r'(!\[[^\]]*\]\(\s*)(<[^>]+>|[^)\s]+)')
_HTML_IMG_RE = re.compile(r'(<img\b[^>]*?\bsrc\s*=\s*)(["\'])(.*?)\2', re.IGNORECASE | re.DOTALL)
_HTML_MEDIA_RE = re.compile(r'(<(?:img|embed)\b[^>]*?\ssrc\s*=\s*)(["\'])(.*?)\2', re.IGNORECASE | re.DOTALL)
_HTML_SRCSET_RE = re.compile(r'(<(?:img|source)\b[^>]*?\ssrcset\s*=\s*)(["\'])(.*?)\2', re.IGNORECASE | re.DOTALL)
_SRCSET_URL = re.compile(r'[^, \t\n\f\r][^ \t\n\f\r]*')
_DATA_URI_RE = re.compile(r'^data:image/([A-Za-z0-9.+-]+);base64,(.*)$', re.DOTALL)
_URI_SCHEME_RE = re.compile(r'^[A-Za-z][A-Za-z0-9+.-]*:')
_DATA_URI_EXTENSIONS = {
    "jpeg": ".jpg", "jpg": ".jpg", "png": ".png", "gif": ".gif",
    "webp": ".webp", "svg+xml": ".svg", "bmp": ".bmp",
}
# Comments a parser leaves where it dropped content; translation cannot bring it back.
_FORMULA_PLACEHOLDER = "<!-- formula-not-decoded -->"
_PARSER_PLACEHOLDERS = (
    (_FORMULA_PLACEHOLDER, "formula(s) were not decoded",
     "re-extract with formula recognition on (docling: --enrich-formula)"),
    ("<!-- image -->", "image(s) were exported as placeholders",
     "re-extract with images embedded or referenced (docling: --image-export-mode embedded)"),
)
# Formula models such as docling's write `&` and `\\` rows outside any
# environment. Pandoc's TeX reader rejects them and prints the formula as raw TeX.
# A $$...$$ block on lines of its own; like pandoc, never across a blank line.
_DISPLAY_MATH_RE = re.compile(r'^([ \t]*\$\$)((?:(?!\n[ \t]*\n)[^$])+?)(\$\$[ \t]*)$', re.MULTILINE)
_TEX_ENV_RE = re.compile(r'\\begin\{([^}]*)\}.*?\\end\{\1\}', re.DOTALL)
_TEX_ALIGN_TOKEN_RE = re.compile(r'\\\\|\\.|&', re.DOTALL)
# `$...$` as pandoc reads it: no space just inside either dollar, no digit right after the closing one.
_INLINE_MATH_RE = re.compile(r'(?<![$\\])\$(?![\s$])(?:\\.|[^$\\\n])+?(?<!\s)\$(?![$\d])')
# A document with only a formula or two may well have no inline math.
_INLINE_MATH_CHECK_MIN_DISPLAY = 3

_FRONT_MATTER_RE = re.compile(r'\A---[ \t]*\n(.*?)\n(?:---|\.\.\.)[ \t]*(?:\n|\Z)', re.DOTALL)
_FRONT_MATTER_KEYS = {
    "title": "title",
    "author": "creator",
    "creator": "creator",
    "publisher": "publisher",
    "lang": "language",
    "language": "language",
}


def _unquote_yaml_scalar(value):
    value = value.strip()
    if len(value) >= 2 and value[0] == value[-1] and value[0] in ('"', "'"):
        return value[1:-1]
    return value


def split_front_matter(content):
    """Split a leading YAML front matter block off content.

    Returns (metadata, body). Only flat `key: value` scalars and `- item`
    lists for the keys in _FRONT_MATTER_KEYS are read; anything fancier is
    ignored. A leading `---` block without any `key:` line is left alone,
    since it is more likely a thematic break than metadata.
    """
    match = _FRONT_MATTER_RE.match(content)
    if not match:
        return {}, content
    lines = match.group(1).split('\n')
    if not any(re.match(r'^[A-Za-z_][\w-]*\s*:', line) for line in lines):
        return {}, content

    metadata = {}
    current_key = None
    for line in lines:
        key_match = re.match(r'^([A-Za-z_][\w-]*)\s*:\s*(.*)$', line)
        if key_match:
            key = _FRONT_MATTER_KEYS.get(key_match.group(1).lower())
            value = _unquote_yaml_scalar(key_match.group(2))
            current_key = None
            if key and key not in metadata:
                if value:
                    metadata[key] = value
                else:
                    current_key = key  # value follows as a `- item` list
            continue
        item_match = re.match(r'^\s+-\s+(.+)$', line)
        if current_key and item_match:
            item = _unquote_yaml_scalar(item_match.group(1))
            if item:
                existing = metadata.get(current_key)
                metadata[current_key] = f"{existing}, {item}" if existing else item
    return metadata, content[match.end():]


def _first_h1_title(content):
    """Return the text of the document's first heading if it is level 1.

    Layout parsers put a paper's title first, as `# Title`. If the first
    heading is deeper than H1 it is a section, not the title, so return None.
    """
    lines = content.split('\n')
    code = code_lines(lines, include_text=True)
    for i, line in enumerate(lines):
        if i in code:
            continue
        heading = re.match(r'^ {0,3}(#{1,6})\s+(.*?)\s*#*\s*$', line)
        if heading:
            if len(heading.group(1)) != 1:
                return None
            title = re.sub(r'\s*<!--(?:(?!-->)[^`])*$', '', heading.group(2))  # A comment can end lines later.
            title = re.sub(r'\s*\{[^}]*\}$', '', title).strip()
            return title or None
    return None


def markdown_metadata(content):
    """Book metadata for Markdown input: front matter first, then the first H1."""
    return _markdown_metadata_and_title(content)[0]


def _markdown_metadata_and_title(content):
    """Return config metadata and the independent title supplied by the author.

    A fallback inferred from an H1 cannot establish that the H1 is a title page.
    """
    metadata, body = split_front_matter(content.replace('﻿', ''))
    explicit = metadata.get('title', '')
    if 'title' not in metadata:
        title = _first_h1_title(body)
        if title:
            metadata['title'] = title
    return metadata, explicit


def align_display_math(content):
    r"""Wrap display formulas that have bare `&` or `\\` rows in an aligned environment.

    Returns (content, number of formulas wrapped). Fenced code is left alone.
    """
    wrapped = 0

    def wrap(m):
        nonlocal wrapped
        tokens = _TEX_ALIGN_TOKEN_RE.findall(_TEX_ENV_RE.sub('', m.group(2)))
        if '&' not in tokens and '\\\\' not in tokens:
            return m.group(0)
        wrapped += 1
        return f"{m.group(1)}\\begin{{aligned}}{m.group(2)}\\end{{aligned}}{m.group(3)}"

    lines = content.split('\n')
    code = code_lines(lines)
    parts, start = [], 0
    for i in range(len(lines) + 1):
        if i == len(lines) or i in code:
            if start < i:
                parts.append(_DISPLAY_MATH_RE.sub(wrap, '\n'.join(lines[start:i])))
            if i < len(lines):
                parts.append(lines[i])
            start = i + 1
    return '\n'.join(parts), wrapped


def formula_counts(content):
    """Return (display formulas, inline formulas) outside fenced code.

    Placeholders for formulas a parser could not decode count as display formulas.
    """
    lines = content.split('\n')
    code = code_lines(lines)
    text = '\n'.join(line for i, line in enumerate(lines) if i not in code)
    display = len(_DISPLAY_MATH_RE.findall(text)) + text.count(_FORMULA_PLACEHOLDER)
    inline = len(_INLINE_MATH_RE.findall(_DISPLAY_MATH_RE.sub('', text)))
    return display, inline


def _is_within(path, root):
    """True if path is root or lies below it. Pass both through os.path.realpath first."""
    try:
        return os.path.commonpath([root, path]) == root
    except ValueError:  # on Windows, paths on different drives
        return False


def srcset_url_spans(value):
    """Yield URL offsets, leaving separators and width/density descriptors in place.

    Commas inside URLs (especially data URIs) are part of the URL. A trailing
    comma ends a descriptorless candidate, as in "small.png, large.png 2x".
    """
    pos = 0
    while True:
        match = _SRCSET_URL.search(value, pos)
        if not match:
            return
        end = match.start() + len(match.group().rstrip(","))
        yield match.start(), end
        pos = match.end()
        if end == pos:
            comma = value.find(",", pos)
            if comma == -1:
                return
            pos = comma + 1


def _html_srcset_spans(value):
    # HTMLParser has already decoded the reader's attributes. For raw Markdown
    # HTML, keep offsets into the original attribute when a separator is escaped.
    def separator(match):
        raw = match[0]
        return " " * len(raw) if unescape(raw) in (" ", "\t", "\n", "\r", "\f") else raw

    spaced = re.sub(r"&(?:Tab;|NewLine;|#(?:[0-9]+|[xX][0-9a-fA-F]+);?)", separator, value)
    return srcset_url_spans(spaced)


def _image_target(target):
    return target[1:-1] if target.startswith("<") and target.endswith(">") else target


def _html_media_ref(value):
    # Match HTMLParser's character reference decoding for attributes read by regex.
    return unescape(value).lstrip()


def is_remote_media_url(ref):
    """Recognize network references without parsing or validating the host."""
    # URL readers ignore ASCII tabs and line breaks even within a scheme.
    # Strip them only for classification, never from a local filename.
    ref = ref.replace("\t", "").replace("\n", "").replace("\r", "")
    # Pandoc percent-encodes whitespace inside Markdown's <...>. Only skip
    # leading padding for this check. Local file resolution uses the original.
    ref = re.sub(r"^(?:\s|%20|%0[9aAdD])+", "", ref)
    # Pandoc expands tabs in raw HTML to spaces. Only join those spaces
    # for a network-style address, not a filename such as "ht tp:cover.png".
    if " " in ref:
        joined = ref.replace(" ", "")
        if joined.startswith("//") or "://" in joined:
            ref = joined
    match = _URI_SCHEME_RE.match(ref)
    if not match:
        # Without a host, e.g. ///path, the reader must still check the path.
        return bool(re.match(r"//[^/?#\s]", ref))
    scheme = match.group().lower()
    if scheme in ("file:", "data:"):
        return False
    return scheme in ("http:", "https:") or ref.startswith("//", match.end())


def _is_local_media_path(ref):
    # A space before "draft:cover.png" makes it a filename, but a padded
    # network URL must never appear in missing-file diagnostics.
    if _URI_SCHEME_RE.match(ref) or is_remote_media_url(ref):
        return False
    # ///path names no host, so it is an absolute path like /path.
    return not ref.lstrip().lower().startswith(("#", "data:", "file:"))


def import_markdown(md_path, temp_dir, base_dir=None, *, assets=None):
    r"""Return Markdown content ready for chunking, with images moved under temp_dir/images/.

    Image paths, relative or absolute, are resolved against base_dir (by
    default the Markdown file's directory; a copy of the book is read with its
    original directory) and copied in only if they lie inside that directory tree once
    `..` and symlinks are resolved, so a Markdown file cannot pull other local
    files into the book. Base64 data URIs (MinerU and docling inline images
    that way) are decoded to files so chunks handed to translators never carry
    image payloads. Remote URLs stay untouched. YAML front matter is dropped
    from the body — its metadata goes to config.txt via markdown_metadata().
    Display formulas with bare `&` / `\\` rows are wrapped so pandoc can render
    them. Placeholders a parser left for dropped formulas or images are reported,
    and so are display formulas without any inline math, the mark of a parser
    that turned inline math into plain text.

    For a selection, assets receives file digests from a fresh scratch
    directory. Keep the rewritten destinations usable as bare Markdown URLs.
    """
    with open(md_path, 'r', encoding='utf-8') as f:
        content = f.read()
    content = content.replace('﻿', '').replace(' ', ' ')
    _, content = split_front_matter(content)

    md_dir = os.path.abspath(base_dir) if base_dir else os.path.dirname(os.path.abspath(md_path))
    md_root = os.path.realpath(md_dir)
    images_dir = os.path.join(temp_dir, "images")
    refs = {}
    stored = {} if assets is None else assets
    unresolved = set()
    embedded_count = 0

    def store(name, data):
        if assets is not None:
            name = re.sub(r"[^\w.-]", "_", name)
        base, ext = os.path.splitext(name)
        digest = hashlib.sha256(data).hexdigest()
        candidate, n = name, 1
        while candidate in stored and stored[candidate] != digest:
            n += 1
            # Make room for the disambiguating suffix without splitting a character.
            limit = os.pathconf(images_dir, "PC_NAME_MAX")
            suffix = f"-{n}{ext}"
            while base and limit > 0 and len(os.fsencode(base + suffix)) > limit:
                base = base[:-1]
            candidate = base + suffix if base else f"image-{n}"
        if candidate not in stored:
            os.makedirs(images_dir, exist_ok=True)
            if not stat.S_ISDIR(os.lstat(images_dir).st_mode):
                raise ValueError(f"Invalid Markdown image directory: {images_dir}")
            target = os.path.join(images_dir, candidate)
            # An interrupted import can leave images before input.md is ready.
            # Resume only with the same bytes and never replace a user's edits.
            if assets is None and os.path.lexists(target):
                if not stat.S_ISREG(os.lstat(target).st_mode) or file_hash(target) != digest:
                    raise ValueError(f"Conflicting Markdown image: {target}. Use another temp_root.")
            else:
                _write_chunk(target, data, part_label="image")
            stored[candidate] = digest
        return f"images/{candidate}"

    def localize(target, *, html=False):
        nonlocal embedded_count
        # HTML ignores leading whitespace in a URL. Inside Markdown's <...>
        # it is part of the filename. Classify before sharing a cached copy.
        raw = target if html else _image_target(target)
        data_uri = _DATA_URI_RE.match(raw)
        if not data_uri:
            url_like = not _is_local_media_path(_html_media_ref(raw) if html else raw)
            if url_like and html:
                return target
            name = urllib.parse.unquote(raw)
            # A Markdown basename like " file:cover.png" can look like a URL.
            # Only try a space-prefixed filename beside the source, without a query.
            if url_like and (not name[:1].isspace() or re.search(r"[/\\?\x00]", name)):
                return target
        if raw in refs:
            return refs[raw]
        new_ref = target
        if data_uri:
            try:
                data = base64.b64decode(data_uri.group(2))
            except (binascii.Error, ValueError):
                data = b''
            if data:
                subtype = data_uri.group(1).lower()
                ext = _DATA_URI_EXTENSIONS.get(subtype, '.' + re.sub(r'[^a-z0-9]', '', subtype))
                embedded_count += 1
                new_ref = store(f"embedded-{embedded_count:04d}{ext}", data)
            else:
                print("Warning: could not decode an embedded data-URI image; left inline")
        else:
            path = os.path.normpath(os.path.join(md_dir, name))
            src = os.path.realpath(path)
            inside = _is_within(src, md_root)
            if inside and os.path.isfile(src):
                with open(src, 'rb') as f:
                    new_ref = store(os.path.basename(path), f.read())
                if url_like and assets is None:
                    # The stored name is literal. In a URL, '#' starts a fragment.
                    new_ref = urllib.parse.quote(new_ref, safe="/:")
            elif url_like:
                return target
            elif not inside:
                unresolved.add(raw)
                print("Warning: image outside the Markdown file's directory, not copied, "
                      f"reference kept as-is: {raw}")
            else:
                unresolved.add(raw)
                print(f"Warning: image not found next to the Markdown file, reference kept as-is: {raw}")
        refs[raw] = new_ref
        return new_ref

    def localize_srcset(match):
        prefix, quote, value = match.groups()
        parts = [prefix, quote]
        pos = 0
        for start, end in _html_srcset_spans(value):
            raw = value[start:end]
            ref = localize(raw, html=True)
            # Spaces in a srcset URL would start a descriptor.
            parts.extend((value[pos:start], urllib.parse.quote(ref) if ref != raw else raw))
            pos = end
        return "".join(parts) + value[pos:] + quote

    content = _MD_IMG_RE.sub(lambda m: m.group(1) + localize(m.group(2)), content)
    content = _HTML_MEDIA_RE.sub(
        lambda m: f"{m.group(1)}{m.group(2)}{localize(m.group(3), html=True)}{m.group(2)}", content
    )
    content = _HTML_SRCSET_RE.sub(localize_srcset, content)

    if assets is not None and any("images/" + name in unresolved for name in stored):
        raise ValueError("Unresolved Markdown image conflicts with a localized image")
    if stored:
        print(f"Localized {len(stored)} image(s) into {images_dir}/")
    content, aligned = align_display_math(content)
    if aligned:
        print(f"Wrapped {aligned} display formula(s) with bare & or \\\\ rows in an aligned environment")
    for placeholder, what, fix in _PARSER_PLACEHOLDERS:
        count = content.count(placeholder)
        if count:
            print(f"Warning: {count} {what} ({placeholder}); {fix}")
    display, inline = formula_counts(content)
    if display >= _INLINE_MATH_CHECK_MIN_DISPLAY and not inline:
        print(f"Warning: {display} display formula(s) but no inline math; the parser may have "
              "turned inline math into plain text (docling's standard pipeline does); "
              "MinerU and Marker keep it as LaTeX")
    return content


def import_markdown_input(input_file, input_md, temp_dir, original=None):
    """Copy a Markdown source into temp_dir/input.md with its images localized.

    original is the book file when input_file is a copy of it: its directory
    is where the images are, and error messages name it.
    """
    os.makedirs(temp_dir, exist_ok=True)
    base_dir = os.path.dirname(os.path.abspath(original)) if original else None
    content = import_markdown(input_file, temp_dir, base_dir)
    if not content.strip():
        print(f"Error: {original or input_file} has no content to translate")
        return False
    _write_atomically(input_md, content.encode("utf-8"))
    print(f"Markdown import successful: {input_md}")
    return True


# =============================================================================
# Structural block parsing and chunk splitting (Step 3)
# =============================================================================

# Pandoc footnote labels cannot contain whitespace, ^, [ or ].
_FOOTNOTE_DEF_RE = re.compile(r'^ {0,3}\[\^[^\]\s^\[]+\]:')


def _is_indented_text(line):
    return line.startswith(('    ', '\t')) and bool(line.strip())


def parse_structural_blocks(content):
    """Parse markdown into structural blocks that should not be split.

    Returns list of (text, block_type) tuples where block_type is one of:
    'heading', 'code_block', 'math_block', 'table', 'list', 'blockquote',
    'footnote', 'image', 'paragraph', 'indented_code', 'container'
    """
    blocks = []
    lines = content.split('\n')
    code = {block.start: block for block in code_blocks(lines)}

    def add_paragraph(i):
        """Collect contiguous non-empty, non-special lines from i on, and return
        the line after them."""
        start, kind = i, 'paragraph'
        while i < len(lines):
            # Text between tildes stays with the text around it: after a blank
            # line it would be code. So does raw HTML, as a paragraph can go on
            # after a comment. It is cut only where the merge restores it.
            if i in code and (code[i].is_text or code[i].html):
                if code[i].html:
                    kind = 'indented_code'
                i = code[i].stop
                continue
            s = lines[i].strip()
            if i > start and (s == '' or i in code or s.startswith('$$') or re.match(r'^#{1,6}\s', s) or
                    s.startswith('>') or s.startswith('|') or
                    re.match(r'^[-*+]\s', s) or re.match(r'^\d+\.\s', s) or
                    re.match(r'!\[', s)):
                break
            i += 1
        blocks.append(('\n'.join(lines[start:i]), kind))
        return i

    i = 0
    while i < len(lines):
        line = lines[i]
        stripped = line.strip()

        # Only a complete, top-level fence can safely be closed and
        # reopened between chunks. Other code must keep its indentation, and
        # a fence that may be text must come out of the merge as it went in.
        # Code on the first line of a note, or indented code on that of an item,
        # stays in the note or list.
        if i in code and not code[i].is_text and not _FOOTNOTE_DEF_RE.match(line) and not (
                code[i].html and stripped.startswith('>')) and (
                code[i].fence or _is_indented_text(line) or not re.match(r'(?:[-*+]|\d+\.)\s', stripped)):
            block = code[i]
            if block.html and not block.nested:
                # The comment can be in a heading, or be followed by more text.
                if block.text_before and re.match(r'#{1,6}\s', stripped):
                    blocks.append(('\n'.join(lines[i:block.stop]), 'heading'))
                    i = block.stop
                else:
                    i = add_paragraph(i)
                continue
            if not block.fence or not block.nested and not block.certain:
                kind = 'indented_code'
            else:
                kind = 'container' if block.nested else 'code_block'
            blocks.append(('\n'.join(lines[i:block.stop]), kind))
            i = block.stop
            continue

        # Display math ($$ ... $$). Lines inside may look like list items or
        # tables, so the block must be kept whole. Like pandoc, never pair
        # delimiters across a blank line — an unclosed $$ must not swallow
        # the rest of the chapter.
        if stripped.startswith('$$'):
            if len(stripped) >= 4 and stripped.endswith('$$'):
                blocks.append((line, 'math_block'))
                i += 1
                continue
            end = None
            for j in range(i + 1, len(lines)):
                s = lines[j].strip()
                if not s:
                    break
                if s.endswith('$$'):
                    end = j
                    break
            if end is not None:
                blocks.append(('\n'.join(lines[i:end + 1]), 'math_block'))
                i = end + 1
                continue

        # Heading
        if re.match(r'^#{1,6}\s', stripped):
            blocks.append((line, 'heading'))
            i += 1
            continue

        # Blockquote
        if stripped.startswith('>'):
            start = i
            i += 1
            while i < len(lines) and (lines[i].strip().startswith('>') or
                                       (lines[i].strip() and not re.match(r'^#{1,6}\s', lines[i].strip())
                                        and i not in code
                                        and not lines[i].strip().startswith('|')
                                        and not re.match(r'^[-*+]\s', lines[i].strip())
                                        and not re.match(r'^\d+\.\s', lines[i].strip())
                                        and lines[i - 1].strip().startswith('>'))):
                i += 1
            kind = 'container' if any(j in code for j in range(start, i)) else 'blockquote'
            blocks.append(('\n'.join(lines[start:i]), kind))
            continue

        # Table (lines starting with |)
        if stripped.startswith('|'):
            block_lines = [line]
            i += 1
            while i < len(lines) and lines[i].strip().startswith('|'):
                block_lines.append(lines[i])
                i += 1
            blocks.append(('\n'.join(block_lines), 'table'))
            continue

        # List (unordered or ordered)
        if re.match(r'^[-*+]\s', stripped) or re.match(r'^\d+\.\s', stripped):
            start = i
            i = code[i].stop if i in code else i + 1
            while i < len(lines):
                if i in code:
                    if not code[i].nested:
                        break
                    i = code[i].stop
                    continue
                s = lines[i].strip()
                # Continue list: list items, indented continuation, or blank lines within list
                if (re.match(r'^[-*+]\s', s) or re.match(r'^\d+\.\s', s) or
                        (lines[i].startswith('  ') and s) or
                        (s == '' and i + 1 < len(lines) and
                         (re.match(r'^[-*+]\s', lines[i+1].strip()) or
                          re.match(r'^\d+\.\s', lines[i+1].strip()) or
                          lines[i+1].startswith('  ')))):
                    i += 1
                else:
                    break
            blocks.append(('\n'.join(lines[start:i]), 'list'))
            continue

        # Footnote definition plus its indented continuation paragraphs. Kept
        # whole so that a continuation cannot be translated as body text.
        if _FOOTNOTE_DEF_RE.match(line):
            start = i
            i = code[i].stop if i in code else i + 1
            while i < len(lines):
                if i in code and code[i].nested:
                    i = code[i].stop
                elif _is_indented_text(lines[i]) or (
                    not lines[i].strip() and i + 1 < len(lines) and _is_indented_text(lines[i + 1])
                ):
                    i += 1
                else:
                    break
            blocks.append(('\n'.join(lines[start:i]), 'footnote'))
            continue

        # Image line (standalone or with surrounding caption)
        if re.match(r'!\[', stripped):
            blocks.append((line, 'image'))
            i += 1
            continue

        # Empty line — just a paragraph separator
        if stripped == '':
            blocks.append((line, 'paragraph'))
            i += 1
            continue

        i = add_paragraph(i)

    return blocks


def merge_blocks_to_chunks(blocks, target_size=6000, *, preserve=False):
    """Merge structural blocks into chunks respecting target_size.

    Prefers to split at heading boundaries. Never splits within a single
    structural block unless the block itself exceeds target_size * 2.
    """
    chunks = []
    current_parts = []
    current_size = 0

    def flush():
        nonlocal current_parts, current_size
        if current_parts:
            chunks.append('\n'.join(current_parts))
            current_parts = []
            current_size = 0

    previous = ''
    blocks = list(blocks)
    for (text, btype), (following, _) in zip(blocks, [*blocks[1:], ('', '')]):
        block_size = len(text)
        # Tildes right under other text, such as an item, can be text. The blank
        # line between two chunks would make them open a code block.
        # So would a heading between them, unless the tildes are clearly code.
        glued = previous.strip() and (
            btype != 'code_block' and text.lstrip().startswith('~~~')
            or btype == 'heading' and re.fullmatch(r' *~{3,} *(?:\n(?! *~~~).*)*', following))
        previous = text

        # If a single block is oversized, handle degradation
        if block_size > target_size * 2 and not preserve:
            if not glued:
                flush()
            if btype in ('footnote', 'container'):
                # A continuation paragraph cut loose from its `[^N]:` line
                # loses its indent when chunks are merged and becomes body text.
                # Cutting a container would leave a fence or quote open.
                sub_chunks = [text]
            elif btype in ('list', 'indented_code', 'heading'):  # A heading can hold a long comment.
                sub_chunks = _split_list_or_code(text, target_size, is_code=btype != 'list')
            else:
                sub_chunks = _force_split_block(text, target_size, fenced=btype == 'code_block')
            if len(sub_chunks) > 1:
                print(f"  WARNING: Oversized {btype} block ({block_size} chars), force-splitting")
            for chunk in sub_chunks:
                if len(chunk) > target_size * 2:
                    print(f"  WARNING: Oversized {btype} ({len(chunk)} chars), kept in one chunk")
            if glued:
                if not current_parts:
                    current_parts.append(chunks.pop())
                current_parts.append(sub_chunks.pop(0))
                flush()
            chunks.extend(sub_chunks)
            continue

        # Prefer to split at heading boundaries
        if btype == 'heading' and current_size > 0 and not glued:
            flush()

        if glued and not current_parts:
            current_parts.append(chunks.pop())
            current_size = len(current_parts[0])
        # Would adding this block exceed target?
        elif not glued and current_size + block_size > target_size and current_parts:
            flush()

        current_parts.append(text)
        current_size += block_size

    flush()
    # The blank line after a final oversized block would otherwise be its own
    # chunk, and an empty translation of it fails the merge.
    return [chunk for chunk in chunks if chunk.strip()]


def _split_list_or_code(text, target_size, *, is_code):
    """Split an oversized list or indented_code block where the merge, which
    puts a blank line between chunks, can put it back together.

    A list is split between its items. An item that is itself oversized is
    split where the merge keeps the indentation (four spaces or more), but not
    inside a fenced block. What is still oversized stays whole if it holds a
    fenced block, and is otherwise split like any other text.
    """
    lines = text.split('\n')
    after_blank = [i for i in range(1, len(lines)) if lines[i].strip() and not lines[i - 1].strip()]
    fences = list(code_blocks(lines, fenced_only=True))
    if is_code:
        # Two blank lines in code would come back as one.
        cuts = [[i for i in after_blank if lines[i - 2].strip()]]
    else:
        def indent(i):
            line = lines[i].expandtabs(4)
            return len(line) - len(line.lstrip())

        inside = {i for block in fences for i in range(block.start + 1, block.stop)}
        after_blank = [i for i in after_blank if i not in inside]
        cuts = [
            [i for i in after_blank if indent(i) <= indent(0)],
            [i for i in after_blank if indent(i) >= 4],
            # Items without blank lines between them.
            [i for i in range(1, len(lines)) if i not in inside and indent(i) <= indent(0)
             and re.match(r'(?:[-*+]|\d+\.)\s', lines[i].lstrip())],
        ]

    def size(start, stop):
        return sum(len(line) + 1 for line in lines[start:stop])

    parts = [(0, len(lines))]
    for starts in cuts:
        refined = []
        for start, stop in parts:
            edges = [start, stop]
            if size(start, stop) > target_size * 2:
                edges[1:1] = [i for i in starts if start < i < stop]
            refined.extend(zip(edges, edges[1:]))
        parts = refined

    edges, total = [0], 0
    for start, stop in parts:
        part_size = size(start, stop)
        if total and total + part_size > target_size:
            edges.append(start)
            total = 0
        total += part_size
    edges.append(len(lines))

    chunks = []
    for start, stop in zip(edges, edges[1:]):
        while stop < len(lines) and not lines[stop - 1].strip():
            stop -= 1
        chunk = '\n'.join(lines[start:stop])
        whole = is_code or any(fence.start < stop and fence.stop > start for fence in fences)
        if len(chunk) > target_size * 2 and not whole:
            chunks.extend(_force_split_block(chunk, target_size))
        else:
            chunks.append(chunk)
    return chunks


def _force_split_block(text, target_size, *, fenced=False):
    """Force-split an oversized block by paragraph (empty lines), then by lines.

    For fenced code blocks, each resulting chunk gets proper opening/closing fences
    so it remains valid Markdown.
    """
    if not fenced:
        paragraphs = re.split(r'\n\n+', text)
        if len(paragraphs) > 1:
            chunks = []
            current = []
            current_size = 0
            for para in paragraphs:
                para_size = len(para)
                if current_size + para_size > target_size and current:
                    chunks.append('\n\n'.join(current))
                    current = [para]
                    current_size = para_size
                else:
                    current.append(para)
                    current_size += para_size
            if current:
                chunks.append('\n\n'.join(current))
            return chunks

    # Split by lines
    lines = text.split('\n')

    if fenced:
        if len(lines) == 2:
            return [text]  # empty block with an oversized opener
        opener, closer = lines[0], lines[-1]
        lines = lines[1:-1]

    chunks = []
    current = []
    current_size = 0
    for line in lines:
        line_size = len(line) + 1
        # A chunk of prose that starts with tildes would start with code.
        if current_size + line_size > target_size and current and (fenced or not line.lstrip().startswith('~~~')):
            chunks.append('\n'.join(current))
            current = [line]
            current_size = line_size
        else:
            current.append(line)
            current_size += line_size
    if current:
        chunks.append('\n'.join(current))

    # Re-wrap each chunk in fences for code blocks
    if fenced:
        chunks = [f"{opener}\n{chunk}\n{closer}" for chunk in chunks]

    return chunks


def _split_chunks(md_file, target_size, numbered):
    """({chunk file name: UTF-8 bytes} in chunk order, [names of the chunks with markers])."""
    with open(md_file, 'r', encoding='utf-8') as f:
        content = f.read()
    blocks = parse_structural_blocks(content)
    chunk_texts = merge_blocks_to_chunks(blocks, target_size)
    return _encode_chunks(chunk_texts, numbered)


def _encode_chunks(chunk_texts, numbered):
    names = [chunk_file_name(nth_chunk_id(i)) for i in range(1, len(chunk_texts) + 1)]
    marked = []
    if numbered:
        numbered_chunks = number_chunks(chunk_texts)
        chunk_texts = [text for text, _ in numbered_chunks]
        marked = [name for name, (_, is_marked) in zip(names, numbered_chunks) if is_marked]
    return {name: text.encode('utf-8') for name, text in zip(names, chunk_texts)}, marked


def split_markdown_structured(md_file, target_size=6000, numbered=False):
    """Split markdown into structural chunks, in memory.

    Returns {chunk file name: UTF-8 bytes} in chunk order (e.g. {'chunk0001.md': b'...', ...}).
    The same input, target_size and numbered always give the same chunks.
    numbered puts a paragraph marker line above each top-level block, for the
    bilingual page (bilingual.number_chunks); the chunks are cut in the same
    places either way, and removing the marker lines gives the plain chunks.
    """
    return _split_chunks(md_file, target_size, numbered)[0]


def _write_chunk(path, data, replace=False, *, part_label=None):
    """Write data to path so that path never holds only part of it.

    data goes to a new file first, which is then linked to path, so a file
    that appeared at path meanwhile is not replaced; with replace, it is
    renamed over the file at path. A run killed in between can leave that
    file, named .<label>.<random>.part: it is not a chunk file, and nothing
    reads it. Use a short label for image names that may already fill NAME_MAX.
    """
    label = part_label or os.path.basename(path)
    part = os.path.join(os.path.dirname(path), f".{label}.{os.urandom(8).hex()}.part")
    written = Own(os.open(part, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, 'O_NOFOLLOW', 0), 0o666))
    try:
        with open(written.fileno(), 'wb', closefd=False) as f:
            f.write(data)
        if replace:
            os.replace(part, path)
            return
        try:
            os.link(part, path)
        except FileExistsError:
            raise FileExistsError(f"{path} appeared while this run wrote it") from None
        except OSError as e:
            if e.errno not in (errno.EPERM, errno.ENOTSUP, errno.EOPNOTSUPP, errno.ENOSYS):
                raise
            # The file system has no hard links (exFAT, some network shares and FUSE mounts).
            if os.path.lexists(path):
                raise FileExistsError(f"{path} appeared while this run wrote it") from None
            os.rename(part, path)
            return
        os.unlink(part)
    except BaseException:
        _remove_own_file(part, written, same_bytes=False)
        raise
    finally:
        written.close()


def _find_existing_chunk_files(temp_dir):
    """Existing chunk source file names in chunk order; raises ValueError for stray chunk*.md names."""
    return list_chunk_files(temp_dir)


def _config_value(value):
    """A value as config.txt can hold it on one line: control characters such as
    line breaks become spaces, and undecodable file name bytes become U+FFFD."""
    return ''.join(
        ' ' if unicodedata.category(ch) == 'Cc' else '\ufffd' if unicodedata.category(ch) == 'Cs' else ch
        for ch in str(value)
    )


def create_config_file(temp_dir, input_file, input_lang, output_lang, metadata=None,
                       conversion_method=CALIBRE_CONVERSION_METHOD, parser=None):
    """Create config.txt file for the pipeline"""
    try:
        config_file = os.path.join(temp_dir, "config.txt")

        config_content = f"""# Translation Configuration
input_file={_config_value(input_file)}
input_lang={_config_value(input_lang)}
output_lang={_config_value(output_lang)}
conversion_method={conversion_method}
"""
        if parser:
            config_content += f"parser={parser}\n"
        if metadata:
            config_content += f"\n# Book Metadata\n"
            if 'title' in metadata:
                config_content += f"original_title={_config_value(metadata['title'])}\n"
            if 'creator' in metadata:
                config_content += f"creator={_config_value(metadata['creator'])}\n"
            if 'publisher' in metadata:
                config_content += f"publisher={_config_value(metadata['publisher'])}\n"
            if 'language' in metadata:
                config_content += f"source_language={_config_value(metadata['language'])}\n"

        with open(config_file, 'w', encoding='utf-8') as f:
            f.write(config_content)

        print(f"Created config file: {config_file}")
        return True
    except Exception as e:
        print(f"Error creating config file: {e}")
        return False


def _chunk_state(path, exists):
    """'missing', 'empty' or 'all NUL bytes' for a chunk file with no content, else None."""
    if not exists:
        return 'missing'
    with open(path, 'rb') as f:
        data = f.read()
    if not data:
        return 'empty'
    return None if data.strip(b'\0') else 'all NUL bytes'


def _restore_full_epub(temp_dir, input_md, legacy, **options):
    """Recover a cleaned book only if its original Markdown can be reproduced.

    Version 2 covered both the released reader and a draft that protected
    title paragraphs. The manifest's whole-book hash distinguishes the two.
    """
    from manifest import load_manifest

    previous = load_manifest(temp_dir)
    if not previous or "preservation" in previous or not previous.get("source_hash"):
        raise ValueError("No full EPUB source hash to restore. Use another temp_root.")
    readers = ("current", "released", "draft") if legacy else ("current",)
    with tempfile.TemporaryDirectory() as work:
        for reader in readers:
            candidate = os.path.join(work, reader + ".md")
            if not convert_html_to_markdown(os.path.join(temp_dir, "input.html"), candidate,
                                            input_extension=".epub" if reader == "current" else None,
                                            legacy_titles=reader == "draft",
                                            **options):
                raise ValueError("Cannot rebuild EPUB Markdown.")
            with open(candidate, "rb") as f:
                data = f.read()
            if hashlib.sha256(data).hexdigest() == previous["source_hash"]:
                _write_chunk(input_md, data)
                return
    raise ValueError("Rebuilt EPUB differs from manifest.json. Use another temp_root.")


def _docx_html(source, scratch, identity, metadata):
    """Read styles before Calibre flattens them. Keep both marked files private."""
    import docx_input

    calibre = require_calibre()
    work = scratch.make_dir("docx")
    ambiguous_pages = set()
    book, markers = docx_input.marked_copy(
        copy_source(source, scratch, identity), os.path.join(work, "selected.docx"),
        identity["preserve_sections"], ambiguous_pages=ambiguous_pages)
    htmlz = os.path.join(work, "input.htmlz")
    if not convert_to_htmlz(book, htmlz, calibre, keep_docx_cover=True):
        raise ValueError("Cannot convert selected DOCX to HTMLZ.")
    html, images = extract_htmlz(htmlz, work)
    if not html:
        raise ValueError("No HTML in the converted DOCX.")
    metadata.update(extract_metadata_from_htmlz(work))
    return html, images, markers, ambiguous_pages


def _markdown_selection(source, original, scratch, selection, title):
    """Localize in private storage until the rebuilt plan and source hash match."""
    import markdown_sections

    work = scratch.make_dir("markdown")
    assets = {}
    text = import_markdown(source, work, os.path.dirname(original), assets=assets)
    if not text.strip():
        raise ValueError(f"{original} has no content to translate")
    pdf = selection["version"] == PDF_SELECTION
    if pdf:
        import pdf_sections
        spans = list(pdf_sections.parser_regions(text, selection["preserve_sections"], title, assets))
    else:
        spans = markdown_sections.regions(text, selection["preserve_sections"], title=title, images=assets)
    return text, spans, os.path.join(work, "images") if assets else None, _image_plan(text, spans, assets, pdf=pdf)


def _image_plan(text, spans, assets, *, pdf):
    # The Markdown hash alone cannot detect a replaced external image.
    extra = {}
    kept = {}
    for start, end, category, _ in spans:
        piece = text[start:end]
        refs = [_image_target(m[2]) for m in _MD_IMG_RE.finditer(piece)]
        refs.extend(_html_media_ref(m[3]) for m in _HTML_MEDIA_RE.finditer(piece))
        for match in _HTML_SRCSET_RE.finditer(piece):
            value = match[3]
            refs.extend(urllib.parse.unquote(_html_media_ref(value[a:b])).lstrip()
                        for a, b in _html_srcset_spans(value))
        for ref in refs:
            name = ref.removeprefix("images/")
            if not ref.startswith("images/") or name not in assets:
                if pdf and _is_local_media_path(ref):
                    raise ValueError(f"Missing local image in preserved PDF section: {ref}")
                continue
            if category == "cover":
                extra["cover_image"] = {"name": name, "sha256": assets[name]}
            elif name != extra.get("cover_image", {}).get("name"):
                kept[name] = assets[name]
    if kept:
        extra["markdown_images"] = kept
    return extra


def _pdf_selection(source, temp_dir, scratch, identity, metadata):
    """Read the verified PDF only for a new split or to restore missing files."""
    book = copy_source(source, scratch, identity)
    parser = identity["parser"]
    if parser:
        path, parsed = run_parser(parser, book, temp_dir)
        if not path:
            raise ValueError("Cannot identify sections without the parser's Markdown.")
        try:
            with open(path, encoding="utf-8") as f:
                info, title = _markdown_metadata_and_title(f.read())
            metadata.update(info)
            return _markdown_selection(path, path, scratch, identity, title)
        finally:
            parsed.remove()

    work = scratch.make_dir("pdf")
    htmlz = os.path.join(work, "input.htmlz")
    if not convert_to_htmlz(book, htmlz, require_calibre()):
        raise ValueError("Cannot convert selected PDF to HTMLZ.")
    html, images = extract_htmlz(htmlz, work)
    if not html:
        raise ValueError("No HTML in the converted PDF.")
    info = extract_metadata_from_htmlz(work)
    metadata.update(info)
    # Calibre falls back to the filename for PDFs with no title metadata.
    if info.get("title") == os.path.splitext(os.path.basename(source))[0]:
        info.pop("title")
    spans = []
    md = os.path.join(work, "book.md")
    if not convert_html_to_markdown(html, md, detect_page_numbers=False,
                                    pdf_selection=(identity["preserve_sections"], info, spans)):
        raise ValueError("Cannot identify PDF sections. No chunks were written.")
    with open(md, encoding="utf-8") as f:
        text = f.read()
    assets = {}
    if images:
        for name in os.listdir(images):
            path = os.path.join(images, name)
            if not stat.S_ISREG(os.lstat(path).st_mode):
                raise ValueError(f"Unexpected PDF image entry: {path}")
            assets[name] = file_hash(path)
    extra = _image_plan(text, spans, assets, pdf=True)
    if any(category == "cover" for _, _, category, _ in spans) and "cover_image" not in extra:
        raise ValueError("PDF cover image missing after conversion.")
    return text, spans, images, extra


def _save_selection_images(temp_dir, images, format_name):
    """Fill gaps after cleanup or an interrupted copy, leaving user files alone."""
    directory = os.path.join(temp_dir, "images")
    os.makedirs(directory, exist_ok=True)
    if not stat.S_ISDIR(os.lstat(directory).st_mode):
        raise ValueError(f"Invalid {format_name} image directory: {directory}")
    for name in os.listdir(images):
        source = os.path.join(images, name)
        target = os.path.join(directory, name)
        if not stat.S_ISREG(os.lstat(source).st_mode):
            raise ValueError(f"Unexpected {format_name} image entry: {source}")
        if os.path.lexists(target):
            if not stat.S_ISREG(os.lstat(target).st_mode):
                raise ValueError(f"Invalid {format_name} image: {target}")
            continue
        with open(source, "rb") as f:
            _write_chunk(target, f.read(), part_label="image")


def _html_selection(temp_dir, selection, source):
    """Keep HTML conversion markers private until Pandoc has preserved them all."""
    spans, images = [], None
    extra = {}
    format_name = SELECTION_FORMATS[selection["version"]]
    if selection["version"] == DOCX_SELECTION:
        html, images, markers, ambiguous_pages = source()
        if ambiguous_pages:
            extra["ambiguous_page_breaks"] = sorted(ambiguous_pages)
        options = {"docx_markers": (markers, spans)}
    else:
        html = os.path.join(temp_dir, "input.html")
        options = {"selection": (selection["preserve_sections"], spans)}
    with tempfile.TemporaryDirectory() as work:
        scratch = os.path.join(work, "book.md")
        if not convert_html_to_markdown(html, scratch, detect_page_numbers=False, **options):
            raise ValueError(f"Cannot identify {format_name} sections. No chunks were written.")
        with open(scratch, encoding="utf-8") as f:
            text = f.read()
    for start, end, category, _ in spans:
        if category == "cover" and selection["version"] == DOCX_SELECTION:
            refs = _MD_IMG_RE.findall(text[start:end])
            match = re.fullmatch(r"images/([\w-]+\.[\w-]+)", refs[0][1]) if len(refs) == 1 else None
            if not match or not images:
                raise ValueError("DOCX cover image missing after conversion.")
            name = match.group(1)
            extra["cover_image"] = {"name": name, "sha256": file_hash(os.path.join(images, name))}
    return text, spans, images, extra


def _split_selected(temp_dir, input_md, selection, numbered, previous=None, source=None):
    """Apply nonoverlapping section decisions before numbering the whole book."""
    format_name = SELECTION_FORMATS[selection["version"]]
    if selection["version"] in (MARKDOWN_SELECTION, PDF_SELECTION):
        text, spans, images, extra = source()
    else:
        text, spans, images, extra = _html_selection(temp_dir, selection, source)
    data = text.encode("utf-8")
    chunks, decisions = [], {}

    def append(piece, category=None, reason=None):
        if not piece.strip():
            return
        piece = piece.strip('\n')
        if selection["version"] in (MARKDOWN_SELECTION, PDF_SELECTION):
            import markdown_sections
            blocks = markdown_sections.blocks(piece, parse_structural_blocks)
        else:
            blocks = parse_structural_blocks(piece)
        for chunk in merge_blocks_to_chunks(blocks, selection["chunk_size"], preserve=bool(category)):
            chunks.append(chunk)
            if category:
                decisions[nth_chunk_id(len(chunks))] = {"category": category, "reason": reason}

    cursor = 0
    starts = []
    for start, end, category, reason in spans:
        append(text[cursor:start])
        first = len(chunks)
        append(text[start:end], category, reason)
        if len(chunks) > first:
            starts.append(nth_chunk_id(first + 1))
        cursor = end
    append(text[cursor:])
    files, marked = _encode_chunks(chunks, numbered)
    plan = {"version": 1, "categories": selection["preserve_sections"], "chunks": decisions, **extra}
    if starts and selection["version"] == PDF_SELECTION and selection["section_rules"] >= 2:
        plan["pdf_range_starts"] = starts
    digest = hashlib.sha256(data).hexdigest()
    if previous and (plan != previous["preservation"] or digest != previous["source_hash"]):
        raise ValueError(f"Rebuilt {format_name} selection differs. Use another temp_root.")
    if images:
        missing_preserved_images(temp_dir, plan)  # check for conflicts before writing
    if not os.path.lexists(input_md):
        _write_chunk(input_md, data)
    elif not _has_cached_markdown(input_md):
        _write_chunk(input_md, data, replace=True)
    elif file_hash(input_md) != digest:
        raise ValueError(f"Cached input.md differs from this {format_name} conversion. Use another temp_root.")
    if images:
        _save_selection_images(temp_dir, images, format_name)
    return files, marked, plan


def _preserved_copies(temp_dir, plan, reference):
    """Preflight every conflict before writing anything. A copy is never an edit."""
    missing = []
    for key in plan["chunks"]:
        src = chunk_file_name(key)
        dst = os.path.join(temp_dir, chunk_file_name(key, "output"))
        if os.path.lexists(dst):
            if not stat.S_ISREG(os.lstat(dst).st_mode) or file_hash(dst) != reference[src]:
                raise ValueError(f"Conflicting preserved original: {dst}. File left unchanged.")
        else:
            missing.append((os.path.join(temp_dir, src), dst, reference[src]))
    return missing


def _pdf_excerpt(text):
    """A single line of bounded, printable text. Never echo a whole passage."""
    text = re.sub(r"<!--.*?-->|<img\b[^>]*>|!\[[^\]]*\]\([^)]*\)", " ", text, flags=re.I | re.S)
    text = re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", text)
    text = re.sub(r"^#{1,6}\s+|\*\*|__", "", text, flags=re.M)
    text = " ".join("".join(c if c.isprintable() else " " for c in text).split())
    length = len(text)
    width = min(36, length // 3)
    if width:
        first = json.dumps(text[:width].rstrip(), ensure_ascii=False)
        last = json.dumps(text[-width:].lstrip(), ensure_ascii=False)
        sample = f"{first} … {last}"
    else:
        sample = "…" if length else "[image]"
    return f"({length} characters): {sample}"


def _print_pdf_ranges(temp_dir, manifest):
    for ids in pdf_ranges(manifest):
        category = manifest["preservation"]["chunks"][ids[0]]["category"]
        label = ids[0] if len(ids) == 1 else f"{ids[0]}–{ids[-1]}"
        texts = []
        for key in ids:
            with open(os.path.join(temp_dir, chunk_file_name(key)), encoding="utf-8") as f:
                texts.append(f.read())
        print(f"    {category} {label} {_pdf_excerpt(' '.join(texts))}")


def _do_split_and_manifest(temp_dir, input_md, chunk_size, bilingual=False, selection=None, selection_source=None):
    """Write the chunks of input_md that temp_dir lacks, then manifest.json. Returns chunk count or 0 on failure.

    bilingual asks for the bilingual page. A new split then puts paragraph
    markers in the chunks, and bilingual.json, written before the first chunk,
    lists the chunks that have them. A temp dir keeps what it has: with
    bilingual.json its chunks are written with markers, also without
    bilingual; without it they are written plain, and bilingual only adds an
    empty bilingual.json, so the page pairs each chunk as a whole.

    A chunk file name only ever holds a whole chunk, and manifest.json is
    written last, so a manifest.json that exists lists a split that finished,
    and a split that stopped part way left none. The chunks are checked
    against a reference: the chunks manifest.json lists, with their hashes,
    or without a readable manifest.json, the chunks of input_md split again.

    - A chunk missing, empty or all NUL bytes holds no one's work, so it is
      written from the new split, but only when that gives the hash the
      reference holds for it.
    - A chunk that matches the reference is kept.
    - A chunk that differs is kept and its hash written again when
      manifest.json lists it (SKILL.md Step 9: a source chunk edited by hand);
      without manifest.json nothing tells whether a split wrote it.
    - A chunk*.md the reference does not name is not part of the book.

    Anything that cannot be kept or written raises ValueError before the first
    write, so nothing is changed.
    """
    from manifest import load_manifest

    manifest_path = os.path.join(temp_dir, "manifest.json")
    if os.path.lexists(manifest_path) and not stat.S_ISREG(os.lstat(manifest_path).st_mode):
        raise ValueError(f"{manifest_path} is not a regular file, so this run does not read it. "
                         f"Nothing was changed. Move it out of {temp_dir}/ and run again.")
    existing = _find_existing_chunk_files(temp_dir)
    try:
        # A new selective conversion has a claim but no completed split yet.
        # A damaged completed plan cannot safely fall back to legacy globbing.
        if selection and _load_source_fingerprint(temp_dir)["preservation_digest"] is None:
            manifest = None
        else:
            manifest = load_manifest(temp_dir)
    except (OSError, ValueError) as e:
        if selection:
            raise
        print(f"Warning: {temp_dir}/manifest.json cannot be read ({e}); "
              f"checking the chunks against a new split of {input_md}")
        manifest = None
    if manifest is not None and not manifest["chunks"]:
        raise ValueError(f"{manifest_path} lists no chunks, and no split writes such a manifest. "
                         f"Nothing was changed. Move it out of {temp_dir}/ and run again.")
    try:
        record = load_record(temp_dir)
    except ValueError as e:
        raise ValueError(f"{e}. Nothing was changed. Move it out of {temp_dir}/ and run again.") from None
    new_record = None
    if record is not None:
        # An empty record: bilingual was asked for after a plain split.
        numbered = bool(record)
        if numbered and not bilingual:
            print(f"Note: the chunks in {temp_dir}/ were split with paragraph markers for the bilingual "
                  f"page, so they keep them and the build still makes it. For a book without it, "
                  f"convert the book into a new temp directory.")
        elif not numbered:
            print(f"Note: the chunks in {temp_dir}/ were split without paragraph markers, and an earlier "
                  f"run asked for the bilingual page, so the build makes it and pairs each chunk as a "
                  f"whole. For a book without it, or paired paragraph by paragraph, convert the book "
                  f"into a new temp directory.")
    elif existing or manifest is not None:
        numbered = False
        if bilingual:
            print(f"Note: the chunks in {temp_dir}/ were split without paragraph markers, so the "
                  f"bilingual page will pair each chunk as a whole. To pair it paragraph by paragraph, "
                  f"convert the book into a new temp directory with bilingual set.")
            new_record = []
    else:
        numbered = bilingual
    split, marked, plan = None, None, None
    if selection:
        format_name = SELECTION_FORMATS[selection["version"]]

        def split_selected():
            return _split_selected(temp_dir, input_md, selection, numbered, manifest, selection_source)

    if manifest is None:
        if selection:
            split, marked, plan = split_selected()
        else:
            split, marked = _split_chunks(input_md, chunk_size, numbered)
            if not split:
                raise ValueError(f"{input_md} has no content to translate. Check the source and conversion.")
    elif selection:
        plan = manifest["preservation"]
        if not os.path.lexists(input_md) or missing_preserved_images(temp_dir, plan):
            # --cleanup removes input.md as well as both sets of chunk files.
            split, _, _ = split_selected()
        elif not stat.S_ISREG(os.lstat(input_md).st_mode) or file_hash(input_md) != manifest["source_hash"]:
            raise ValueError(f"The selective {format_name} split needs its original input.md. Use another temp_root.")
    elif "preservation" in manifest:
        raise ValueError("This book used preserve_sections. Use another temp_root.")
    if numbered and record is None and new_record is None:
        new_record = marked
    if manifest is None:
        reference = {name: hashlib.sha256(data).hexdigest() for name, data in split.items()}
    else:
        reference = {entry["source_file"]: entry["source_hash"]
                     for entry in sorted(manifest["chunks"], key=lambda entry: entry["order"])}

    for name in existing:
        if name in reference:
            continue
        if manifest is not None:
            raise ValueError(
                f"{name} in {temp_dir}/ is not listed in manifest.json, so it is not a chunk of the "
                f"split that finished there, and merge_and_build.py, which merges only the chunks "
                f"manifest.json lists, would leave it out of the book. Nothing was changed. Move {name} "
                f"out of {temp_dir}/ and run again."
            )
        raise ValueError(
            f"{name} in {temp_dir}/ is not a chunk of {input_md}: this run splits it into "
            f"{len(split)} chunks, none named {name}, and there is no readable manifest.json. "
            f"Nothing was changed. Move {name} out of {temp_dir}/ and run again; if it is from an "
            f"earlier split of this book, set temp_root to another directory to convert it there."
        )

    copies = _preserved_copies(temp_dir, plan, reference) if plan else []
    preserved = {chunk_file_name(k) for k in plan["chunks"]} if plan else set()
    to_write = []
    for name, recorded_hash in reference.items():
        path = os.path.join(temp_dir, name)
        state = _chunk_state(path, name in existing)
        if name in preserved and name in existing and file_hash(path) != recorded_hash:
            raise ValueError(f"Changed preserved source: {name}. File left unchanged.")
        if state is None:
            if manifest is None:
                with open(path, 'rb') as f:
                    if f.read() != split[name]:
                        raise ValueError(
                            f"{name} in {temp_dir}/ is not the chunk of that name that this run splits "
                            f"off {input_md}, and there is no readable manifest.json, so this run cannot "
                            f"tell whether a split wrote it. Nothing was changed. If {name} is not yours, "
                            f"move it out of {temp_dir}/ and run again; otherwise set temp_root to "
                            f"another directory to convert this book there."
                        )
            continue
        if split is None:
            if selection:
                split, _, _ = split_selected()
            else:
                split = split_markdown_structured(input_md, chunk_size, numbered)
        data = split.get(name)
        if data is None or hashlib.sha256(data).hexdigest() != recorded_hash:
            given = (f"this run splits {input_md} into {len(split)} chunks, none named {name}"
                     if data is None else
                     f"the chunk of that name that this run splits off {input_md} does not have the "
                     f"hash manifest.json records for it")
            raise ValueError(
                f"{name} in {temp_dir}/ is {state}, and {given}, so it cannot be written again. "
                f"Nothing was changed. Put {name} back, or set temp_root to another directory to "
                f"convert this book there."
            )
        to_write.append((name, data, name in existing))

    if new_record is not None:
        save_record(temp_dir, new_record)
    for name, data, replace in to_write:
        _write_chunk(os.path.join(temp_dir, name), data, replace)
    chunk_files = _find_existing_chunk_files(temp_dir)
    if not existing and manifest is None:
        print(f"Split into {len(chunk_files)} chunks")
        for filename in chunk_files:
            print(f"  {filename}: {os.path.getsize(os.path.join(temp_dir, filename))} characters")
    elif to_write:
        print(f"Found {len(existing)} existing chunk files; wrote the {len(to_write)} missing or "
              f"with no content: {', '.join(name for name, _, _ in to_write)}")
    else:
        print(f"Skipping markdown splitting - found {len(existing)} existing chunk files")
    if not chunk_files:
        return 0
    for src, dst, expected in copies:
        with open(src, 'rb') as f:
            data = f.read()
        if hashlib.sha256(data).hexdigest() != expected:
            raise ValueError(f"Preserved source changed while copying: {src}")
        _write_chunk(dst, data)
    saved = create_manifest(temp_dir, chunk_files, input_md, preservation=plan)
    if plan:
        selection["preservation_digest"] = preservation_digest(saved, selection["version"], parser=selection["parser"])
        kept = plan["chunks"]
        print(f"{format_name} selection: {len(chunk_files) - len(kept)} to translate, {len(kept)} preserved")
        print("Only the listed chunks are preserved. Unrecognized material, even in the same "
              "category, stays in the translation queue.")
        for category in plan["categories"]:
            ids = [key for key, item in kept.items() if item["category"] == category]
            print(f"  {category}: " + (", ".join(ids) or "no reliable match; left for translation"))
        if "pdf_range_starts" in plan:
            _print_pdf_ranges(temp_dir, saved)
        for category in plan.get("ambiguous_page_breaks", []):
            print(f"  Warning: {category}: ambiguous page break. "
                  "Each affected section will be translated in full.")
    return len(chunk_files)


def _has_cached_markdown(input_md):
    """Retry a blank conversion only if it never reached the split."""
    if not os.path.lexists(input_md):
        return False
    if not stat.S_ISREG(os.lstat(input_md).st_mode):
        raise ValueError(f"{input_md} is not a regular file. Use another temp_root.")
    with open(input_md, encoding="utf-8-sig") as f:
        if any(not block.isspace() for block in iter(lambda: f.read(8192), "")):
            return True
    # A new conversion could change the source hash behind existing chunks.
    temp_dir = os.path.dirname(input_md) or "."
    if (any(os.path.lexists(os.path.join(temp_dir, name)) for name in ("manifest.json", "bilingual.json"))
            or list_chunk_files(temp_dir) or list_chunk_files(temp_dir, "output")):
        raise ValueError(f"{input_md} is empty but a split already exists. Use another temp_root.")
    return False


def _check_strip_page_numbers_cache_conflict(strip_flag, temp_dir, input_md):
    """Return cached files that would silently neutralize a page-number flag.

    --strip-page-numbers and --detect-page-numbers only take effect inside
    clean_calibre_markers, which runs during HTML→Markdown conversion. If
    nonblank input.md or chunk*.md already exist from a prior run, both are reused
    as-is and the flag becomes a no-op. Surface that conflict so the user
    knows to clean up.
    """
    if not strip_flag:
        return []
    if not os.path.isdir(temp_dir):
        return []

    blockers = []
    if _has_cached_markdown(input_md):
        blockers.append(input_md)

    existing_chunks = list_chunk_files(temp_dir)
    if existing_chunks:
        blockers.append(f"{len(existing_chunks)} chunk file(s) under {temp_dir}/")

    return blockers


def _abort_on_strip_cache_conflict(blockers, temp_dir):
    if not blockers:
        return
    print("Error: page-number options cannot take effect because cached files exist:")
    for b in blockers:
        print(f"  - {b}")
    print(f"They act only while input.md is made, which already happened in {temp_dir}/. "
          f"Run without them to keep using its chunks, or set temp_root to another "
          f"directory to convert the book again with them.")
    sys.exit(1)


# =============================================================================
# Request file, PDF parsers and cover
# =============================================================================

# SKILL.md's Step 2 command is fixed text. Everything that varies (the book's
# path, the target language, temp_root, the cover, the parser) reaches this
# script inside a JSON file the agent writes with its file-writing tool.
REQUEST_FILE_NAME = "translate-book-request.json"
STORED_REQUEST_FILE = "request.json"
_REQUEST_KEYS = ("input", "target_lang", "temp_root", "cover", "parser", "bilingual", "preserve_sections")
# Requests stored before "bilingual" existed lack it; it was false for them.
_REQUIRED_STORED_KEYS = frozenset(_REQUEST_KEYS) - {"bilingual", "preserve_sections"}
_REQUEST_MAX_BYTES = 64 * 1024
COVER_EXTENSIONS = ('.jpg', '.jpeg', '.png', '.webp', '.gif')
_LANG_TAG_RE = re.compile(r'[A-Za-z]{2,3}(?:-[A-Za-z0-9]{1,8})*')

# Layout-aware PDF parsers, each run as its own fixed executable with the
# fixed arguments of _parser_argv() and nothing else.
PARSERS = {
    "mineru": "mineru-kit",
    "marker": "marker_single",
    "docling": "docling",
}
PARSED_DIR = "parsed"


def normalize_target_lang(value):
    """Return a language tag such as zh, it, pt-BR or zh-TW (`_` read as `-`); raise ValueError otherwise."""
    tag = str(value).strip().replace('_', '-')
    if len(tag) > 35 or not _LANG_TAG_RE.fullmatch(tag):
        raise ValueError(f"target language {value!r} is not a language code such as zh, it, pt-BR or zh-TW")
    return tag


def check_input_file(path):
    """Return the absolute path of a convertible input file; raise ValueError otherwise."""
    path = os.path.abspath(path)
    if not os.path.isfile(path):
        raise ValueError(f"Input file not found: {path}")
    ext = os.path.splitext(path)[1].lower()
    if ext not in INPUT_EXTENSIONS:
        raise ValueError(f"Unsupported file type: {ext or '(none)'}; use {INPUT_FORMATS}")
    return path


def check_cover_file(path):
    """Return the absolute path of a cover image; raise ValueError otherwise."""
    path = os.path.abspath(path)
    if not os.path.isfile(path):
        raise ValueError(f"Cover image not found: {path}")
    ext = os.path.splitext(path)[1].lower()
    if ext not in COVER_EXTENSIONS:
        raise ValueError(f"Cover image {path} is not one of {', '.join(COVER_EXTENSIONS)}")
    return path


def _reject_duplicate_keys(pairs):
    keys = [key for key, _ in pairs]
    repeated = sorted({key for key in keys if keys.count(key) > 1})
    if repeated:
        raise ValueError(f"the key(s) {', '.join(map(repr, repeated))} appear more than once")
    return dict(pairs)


def _request_text(data, key, required=False):
    value = data.get(key)
    if value is None:
        if required:
            raise ValueError(f"{key!r} is required")
        return None
    if not isinstance(value, str):
        raise ValueError(f"{key!r} must be a string" + ("" if required else " or null"))
    if not value.strip():
        raise ValueError(f"{key!r} is empty")
    bad = next((ch for ch in value if unicodedata.category(ch) in ('Cc', 'Cs')), None)
    if bad is not None and unicodedata.category(bad) == 'Cs':
        raise ValueError(f"{key!r} contains the lone surrogate \\u{ord(bad):04x}, which is not "
                         f"text; rename the file so that its name is valid UTF-8")
    if bad is not None:
        raise ValueError(f"{key!r} contains the control character U+{ord(bad):04X}; in JSON, "
                         f"write each backslash of a path as two backslashes")
    return value


def read_request(path):
    """Read and check a request file. Returns (raw bytes, request, read_from).

    request has every key of _REQUEST_KEYS: absolute input and cover paths, a
    normalized target_lang (default zh), a checked temp_root or None, and the
    parser or None. read_from is the file read, as an Own holding raw.
    Raises ValueError naming the problem; nothing is created or changed.
    """
    try:
        fd = os.open(path, os.O_RDONLY)
        read_from = Own(fd)
        with open(fd, 'rb', closefd=False) as f:
            raw = f.read(_REQUEST_MAX_BYTES + 1)
        read_from.data = raw
    except FileNotFoundError:
        raise ValueError(f"cannot read the request file {path}: it does not exist. Write it "
                         f"before each run: a successful run keeps a copy in the temp directory "
                         f"as {STORED_REQUEST_FILE} and removes the file it read unless that "
                         f"changed meanwhile") from None
    except OSError as e:
        raise ValueError(f"cannot read the request file {path}: {e.strerror}") from None
    if len(raw) > _REQUEST_MAX_BYTES:
        raise ValueError(f"{path} is larger than {_REQUEST_MAX_BYTES} bytes; a request holds a few paths")
    try:
        data = json.loads(raw.decode('utf-8-sig'), object_pairs_hook=_reject_duplicate_keys)
    except UnicodeDecodeError:
        raise ValueError(f"{path} is not UTF-8 text") from None
    except json.JSONDecodeError as e:
        raise ValueError(
            f"{path} is not valid JSON ({e.msg} at line {e.lineno}, column {e.colno}). Put double "
            f"quotes around keys and strings, write null rather than None, leave no comma after "
            f"the last item, and write each backslash of a path as two backslashes."
        ) from None
    except ValueError as e:
        raise ValueError(f"{path}: {e}") from None
    try:
        return raw, _check_request(data), read_from
    except ValueError as e:
        raise ValueError(f"{path}: {e}") from None


def _selection(input_file, categories):
    if not isinstance(categories, list) or any(key not in sections.CATEGORIES for key in categories):
        raise ValueError(f"preserve_sections must be an array of names from {', '.join(sections.CATEGORIES)}")
    if categories and os.path.splitext(input_file)[1].lower() not in _SELECTION_VERSIONS:
        raise ValueError("preserve_sections only supports PDF, EPUB, DOCX and Markdown input")
    return [key for key in sections.CATEGORIES if key in categories]


def _check_request(data):
    if not isinstance(data, dict):
        raise ValueError('it must hold a JSON object such as {"input": "/path/to/book.epub", "target_lang": "zh"}')
    if 'parser_args' in data:
        raise ValueError("'parser_args' is not supported: convert.py runs each parser with fixed "
                         "arguments only. To use other parser options, run the parser yourself "
                         "and give convert.py the Markdown file it writes as input, with parser null")
    unknown = sorted(set(data) - set(_REQUEST_KEYS))
    if unknown:
        raise ValueError(f"unknown key(s) {', '.join(map(repr, unknown))}; the keys are {', '.join(_REQUEST_KEYS)}")

    input_file = check_input_file(os.path.expanduser(_request_text(data, 'input', required=True)))
    target_lang = _request_text(data, 'target_lang')
    target_lang = normalize_target_lang(target_lang) if target_lang is not None else 'zh'
    temp_root = _request_text(data, 'temp_root')
    temp_root = validate_temp_root(temp_root) if temp_root is not None else None
    cover = _request_text(data, 'cover')
    cover = check_cover_file(os.path.expanduser(cover)) if cover is not None else None

    parser = data.get('parser')
    if parser is not None and (not isinstance(parser, str) or parser not in PARSERS):
        raise ValueError(f"parser {parser!r} is not one of {', '.join(PARSERS)} (or null)")
    if parser and os.path.splitext(input_file)[1].lower() != '.pdf':
        raise ValueError(f"parser {parser!r} only reads PDF input")
    bilingual = data.get('bilingual')
    if bilingual is None:
        bilingual = False
    if not isinstance(bilingual, bool):
        raise ValueError(f"bilingual {bilingual!r} is not true, false or null")
    categories = _selection(input_file, data.get('preserve_sections', []))
    return {
        "input": input_file,
        "target_lang": target_lang,
        "temp_root": temp_root,
        "cover": cover,
        "parser": parser,
        "bilingual": bilingual,
        **({"preserve_sections": categories} if categories else {}),
    }


def check_stored_request(data):
    """Return data if it is a request as store_request() writes it; raise ValueError otherwise.

    Optional settings are omitted when off. The files need not exist any more.
    """
    if not isinstance(data, dict) or not _REQUIRED_STORED_KEYS <= set(data) <= set(_REQUEST_KEYS):
        raise ValueError(f"it does not hold exactly the keys {', '.join(_REQUEST_KEYS)}")
    if not isinstance(data.get('bilingual', False), bool):
        raise ValueError(f"its bilingual {data['bilingual']!r} is not true or false")
    for key, extensions in (('input', INPUT_EXTENSIONS), ('cover', COVER_EXTENSIONS)):
        value = data[key]
        if value is None and key == 'cover':
            continue
        if not (isinstance(value, str) and os.path.isabs(value)
                and os.path.splitext(value)[1].lower() in extensions):
            raise ValueError(f"its {key} {value!r} is not an absolute path to a "
                             f"{'/'.join(extensions)} file")
    try:
        if normalize_target_lang(data['target_lang']) != data['target_lang']:
            raise ValueError
        temp_root = data['temp_root']
        if temp_root is not None and not (isinstance(temp_root, str)
                                          and validate_temp_root(temp_root) == temp_root):
            raise ValueError
    except ValueError:
        raise ValueError(f"its target_lang {data['target_lang']!r} or temp_root "
                         f"{data['temp_root']!r} is not in the form convert.py stores") from None
    if data['parser'] is not None and not (isinstance(data['parser'], str) and data['parser'] in PARSERS):
        raise ValueError(f"its parser {data['parser']!r} is not one of {', '.join(PARSERS)} or null")
    if data["parser"] is not None and not data["input"].lower().endswith(".pdf"):
        raise ValueError(f"parser {data['parser']!r} only reads PDF input")
    if "preserve_sections" in data:
        selected = _selection(data["input"], data["preserve_sections"])
        if not selected or selected != data["preserve_sections"]:
            raise ValueError("invalid stored preserve_sections settings")
    return data


def load_stored_request(temp_dir):
    """The request a successful run stored in temp_dir, or None when there is none.

    Raises ValueError when <temp_dir>/request.json is there but is not a regular
    file holding a request convert.py stored.
    """
    path = os.path.join(temp_dir, STORED_REQUEST_FILE)
    if not os.path.lexists(path):
        return None
    try:
        if os.path.islink(path) or not os.path.isfile(path):
            raise ValueError("it is not a regular file")
        with open(path, 'rb') as f:
            data = json.loads(f.read(_REQUEST_MAX_BYTES + 1).decode('utf-8'),
                              object_pairs_hook=_reject_duplicate_keys)
        return check_stored_request(data)
    except (OSError, ValueError) as e:
        raise ValueError(f"{path} is not a request convert.py stored ({e})") from None


def _write_atomically(path, data):
    fd, tmp = tempfile.mkstemp(dir=os.path.dirname(path) or '.', prefix='.tmp.', suffix='.part')
    written = Own(fd)
    try:
        with open(fd, 'wb', closefd=False) as f:
            f.write(data)
        os.replace(tmp, path)
    except BaseException:
        _remove_own_file(tmp, written, same_bytes=False)
        raise
    finally:
        written.close()


def store_request(temp_dir, request_path, request, read_from):
    """Keep the request as <temp_dir>/request.json and remove the file it was read from.

    The checked request is written to a new file inside temp_dir and renamed
    over request.json, which main() has checked is absent or a request an
    earlier run stored. The original is removed only if it is still the file
    this run read (read_from, from read_request()) and holds the bytes it
    read: a request written meanwhile, for another book or by another run,
    stays where it is.
    """
    stored = os.path.join(temp_dir, STORED_REQUEST_FILE)
    # bilingual is kept only when true, so a request without it is stored as it always was.
    request = {key: value for key, value in request.items() if key != 'bilingual' or value}
    _write_atomically(stored, (json.dumps(request, indent=2, ensure_ascii=False) + '\n').encode('utf-8'))
    try:
        if os.path.samefile(request_path, stored):
            return
    except OSError:
        return
    _remove_own_file(request_path, read_from)


def _parser_argv(parser, executable, pdf, parsed_dir):
    if parser == "mineru":
        return [executable, "parse", pdf, "-o", os.path.join(parsed_dir, "book.md")]
    if parser == "marker":
        return [executable, pdf, "--output_dir", parsed_dir]
    return [executable, pdf, "--enrich-formula", "--output", parsed_dir]


def _manual_parser_route(parser):
    fixed = ' '.join(_parser_argv(parser, PARSERS[parser], '<pdf>', '<dir>'))
    return (f"convert.py runs {PARSERS[parser]} only as `{fixed}`. If your version of it "
            f"needs other arguments, run {PARSERS[parser]} yourself and give convert.py the "
            f"Markdown file it writes as input, with parser null.")


def _output_tail(result, lines=20):
    """Keep a noisy progress stream from hiding the tool's reason for failure."""
    parts = []
    for name, log in (("stderr", result.stderr), ("stdout", result.stdout)):
        if log.strip():
            parts.append(name + ":\n" + "\n".join(log.splitlines()[-lines:]).rstrip())
    return "\n".join(parts)


def _parser_not_found(parser):
    program = PARSERS[parser]
    skipped = skipped_on_path(program)
    if skipped:
        return (f"{program} not used: {skipped}. Put the absolute path of its directory on PATH and run "
                "from another directory, or set parser to null")
    return f"{program} not found; install {parser} or set parser to null"


def run_parser(parser, input_pdf, temp_dir):
    """Run a layout-aware parser on the PDF; return (Markdown file, parsed dir) or (None, None).

    The parser gets the fixed arguments of _parser_argv() and writes into
    <temp_dir>/parsed/, which this function creates and returns as an OwnDir;
    the caller removes it with remove() once it has read the Markdown. A
    parsed/ that already exists, even as a symlink or a file, is neither used
    nor changed. On failure the directory is removed here. Exactly one
    Markdown file must come out, a regular file inside parsed/.
    """
    executable = find_on_path(PARSERS[parser])
    if not executable:
        print(f"Error: {_parser_not_found(parser)}")
        return None, None
    path = os.path.join(temp_dir, PARSED_DIR)
    try:
        parsed = OwnDir.make(path)
    except FileExistsError:
        print(f"Error: {path} already exists. The parser writes only into a {PARSED_DIR}/ "
              f"that this run creates, so that one was neither used nor changed; rename or "
              f"move it, then run again.")
        return None, None
    try:
        markdown_file = _parse(parser, executable, input_pdf, os.path.abspath(path))
    except BaseException:
        parsed.remove()
        raise
    if markdown_file is None:
        parsed.remove()
        return None, None
    return markdown_file, parsed


def _parse(parser, executable, input_pdf, parsed):
    argv = _parser_argv(parser, executable, input_pdf, parsed)
    print(f"Running {PARSERS[parser]}; this can take many minutes.")
    try:
        result = run_tree(argv, PARSER_TIMEOUT, cwd=parsed, env=parser_environment())
    except TimedOut as e:
        print(f"Error: {PARSERS[parser]} timed out after {e.timeout} seconds. End of its "
              f"output:\n{_output_tail(e)}\n{_manual_parser_route(parser)}")
        return None
    except OSError as e:
        print(f"Error: could not run {PARSERS[parser]} ({e}). {_manual_parser_route(parser)}")
        return None
    if result.returncode != 0:
        print(f"Error: {PARSERS[parser]} exited with status {result.returncode}. End of its "
              f"output:\n{_output_tail(result)}\n{_manual_parser_route(parser)}")
        return None
    root = os.path.realpath(parsed)
    found = [os.path.join(dirpath, name)
             for dirpath, _, names in os.walk(parsed)
             for name in names if name.lower().endswith(MARKDOWN_EXTENSIONS)]
    usable = [p for p in found if not os.path.islink(p) and os.path.isfile(p)
              and _is_within(os.path.realpath(p), root)]
    if len(found) != 1 or len(usable) != 1:
        listed = ', '.join(repr(os.path.relpath(p, parsed)) for p in sorted(found)) or 'none'
        print(f"Error: expected one Markdown file from {PARSERS[parser]} in {parsed}, found "
              f"{listed}. {_manual_parser_route(parser)}")
        return None
    return usable[0]


def main():
    """Main conversion function"""
    parser = argparse.ArgumentParser(
        description="Split a DRM-free book into Markdown chunks. Calibre reads all formats except Markdown."
    )
    parser.add_argument(
        "input_file", nargs="?",
        help=f"Input file: {INPUT_FORMATS}. Use UTF-8 for TXT and Markdown. "
             "PRC must be a Mobipocket book.",
    )
    parser.add_argument(
        "--request", metavar="FILE",
        help=f"Read the input file and settings from a JSON request file such as {REQUEST_FILE_NAME} "
             f"(keys: {', '.join(_REQUEST_KEYS)}) instead of the command line. After a successful "
             f"conversion a copy is kept as <temp_dir>/{STORED_REQUEST_FILE}, and the file is "
             f"removed if it still holds what was read.",
    )
    parser.add_argument("-l", "--ilang", default="auto", help="Input language (default: auto)")
    parser.add_argument("--olang", default=None, help="Output language (default: zh)")
    parser.add_argument("--chunk-size", type=int, default=6000, help="Target chunk size in characters (default: 6000)")
    parser.add_argument(
        "--temp-root",
        default=None,
        help="Directory under which <name>_temp/ will be created; its path may hold letters, "
             "digits, '.', '_', '-' and '/' only (default: current working directory)",
    )
    parser.add_argument(
        "--strip-page-numbers",
        action="store_true",
        help="Aggressively delete every standalone-digit line (legacy behavior).",
    )
    parser.add_argument(
        "--detect-page-numbers",
        action="store_true",
        help="Drop detected page-number lines from other full translations through Calibre too. "
             "Only full PDF translation through Calibre does this by default.",
    )

    parser.add_argument(
        "--bilingual",
        action="store_true",
        help="Also make the bilingual page: new chunks get a paragraph marker above each "
             "block, and merge_and_build.py pairs source and translation by them.",
    )

    parser.add_argument("--preserve-sections", nargs="+", choices=sections.CATEGORIES,
                        help="Keep recognized PDF, EPUB, DOCX or Markdown sections in the original "
                             "language. Cannot be combined with page-number flags.")
    args = parser.parse_args()
    if args.request and (args.input_file or args.olang is not None or args.temp_root is not None
                         or args.bilingual or args.preserve_sections):
        parser.error("with --request, give the input file, the language, temp_root and bilingual "
                     "in the request file, along with any preserve_sections")
    if not args.request and not args.input_file:
        parser.error("give an input file, or --request with a request file")

    try:
        if args.request:
            _, request, read_from = read_request(args.request)
        else:
            read_from, request = None, {
                "input": check_input_file(args.input_file),
                "target_lang": normalize_target_lang(args.olang if args.olang is not None else "zh"),
                "temp_root": validate_temp_root(args.temp_root) if args.temp_root else None,
                "cover": None,
                "parser": None,
                "bilingual": args.bilingual,
            }
            if args.preserve_sections:
                request["preserve_sections"] = _selection(request["input"], args.preserve_sections)
    except ValueError as e:
        print(f"Error: {e}")
        sys.exit(1)

    input_file = request["input"]
    target_lang = request["target_lang"]
    parser_name = request["parser"]
    file_ext = os.path.splitext(input_file)[1].lower()
    is_markdown = file_ext in MARKDOWN_EXTENSIONS
    page_number_flag = args.strip_page_numbers or args.detect_page_numbers
    selected = request.get("preserve_sections", [])
    selective_docx = bool(selected) and file_ext == ".docx"
    selective_pdf = bool(selected) and file_ext == ".pdf"
    if selected and (args.chunk_size < 1 or page_number_flag):
        parser.error("Section preservation needs a positive chunk size and no page-number removal flags")
    if (is_markdown or parser_name) and page_number_flag:
        flag = "--strip-page-numbers" if args.strip_page_numbers else "--detect-page-numbers"
        print(f"Error: {flag} only cleans Calibre output; it does not apply to Markdown input "
              f"or parser output.")
        sys.exit(1)
    if parser_name and not selective_pdf and not find_on_path(PARSERS[parser_name]) and not os.path.exists(
            os.path.join(build_temp_dir(input_file, request["temp_root"]), "input.md")):
        print(f"Error: {_parser_not_found(parser_name)}")
        sys.exit(1)
    # Outside PDF a standalone number may well be a chapter or verse.
    detect_page_numbers = args.detect_page_numbers or file_ext == '.pdf'

    if is_markdown:
        print("=== Markdown Import (no Calibre) ===")
    elif parser_name:
        print(f"=== PDF Import via {PARSERS[parser_name]} ===")
    else:
        print("=== File Conversion via Calibre HTMLZ ===")
    print(f"Input file: {input_file}")
    print(f"Target chunk size: {args.chunk_size} characters")
    if request["temp_root"]:
        print(f"Temp root: {request['temp_root']}")

    calibre_path = None
    use_cached_html = not (is_markdown or parser_name or selective_docx or selective_pdf)
    if use_cached_html and not any(
            os.path.isfile(os.path.join(d, "input.html")) for d in (
                build_temp_dir(input_file, request["temp_root"]),
                legacy_temp_dir(input_file, request["temp_root"]))):
        calibre_path = require_calibre()

    temp_dir = None
    succeeded = False
    scratch = None
    try:
        identity = run_identity(input_file, target_lang, parser_name, selected, args.chunk_size)
        try:
            temp_dir, notes, claim = prepare_temp_dir(input_file, request["temp_root"], identity)
        except TempDirError as e:
            print(f"Error: {e}")
            sys.exit(1)
        if args.request:
            try:
                load_stored_request(temp_dir)
            except ValueError as e:
                print(f"Error: {e}. It is not replaced; rename or move it, then run again.")
                sys.exit(1)
        for note in notes:
            print(note)
        input_md = os.path.join(temp_dir, "input.md")
        conversion_method = CALIBRE_CONVERSION_METHOD
        # The copy of the book that conversion reads goes into a directory of
        # this run's own, outside the temp dir.
        scratch = OwnDir.make_temp("translate-book-")
        selection_source = None

        if is_markdown:
            conversion_method = MARKDOWN_CONVERSION_METHOD
            markdown_copy = copy_source(input_file, scratch, identity)
            with open(markdown_copy, 'r', encoding='utf-8') as f:
                metadata, front_title = _markdown_metadata_and_title(f.read())
            if selected:
                def selection_source():
                    return _markdown_selection(markdown_copy, input_file, scratch, identity, front_title)

            elif _has_cached_markdown(input_md):
                print("Skipping Markdown import - input.md already exists")
            elif not import_markdown_input(markdown_copy, input_md, temp_dir, original=input_file):
                sys.exit(1)
        elif selective_pdf:
            metadata = _config_metadata(temp_dir)
            if parser_name:
                conversion_method = MARKDOWN_CONVERSION_METHOD

            def selection_source():
                return _pdf_selection(input_file, temp_dir, scratch, identity, metadata)

        elif parser_name:
            conversion_method = MARKDOWN_CONVERSION_METHOD
            if _has_cached_markdown(input_md):
                print("Skipping PDF parsing - input.md already exists")
                metadata = _config_metadata(temp_dir)
            else:
                markdown_file, parsed = run_parser(
                    parser_name, copy_source(input_file, scratch, identity), temp_dir)
                if not markdown_file:
                    sys.exit(1)
                try:
                    with open(markdown_file, 'r', encoding='utf-8') as f:
                        metadata = markdown_metadata(f.read())
                    if not import_markdown_input(markdown_file, input_md, temp_dir):
                        sys.exit(1)
                finally:
                    parsed.remove()
                # The parser's own Markdown is gone now; keep its metadata for re-runs.
                create_config_file(temp_dir, input_file, args.ilang, target_lang, metadata,
                                   conversion_method=conversion_method, parser=parser_name)
        elif selective_docx:
            # The marked HTML never goes into the cache. A complete split
            # can resume without reading Word XML or running either converter.
            metadata = _config_metadata(temp_dir)

            def selection_source():
                return _docx_html(input_file, scratch, identity, metadata)

        elif os.path.exists(os.path.join(temp_dir, "input.html")):
            input_html_path = os.path.join(temp_dir, "input.html")
            print(f"Skipping HTMLZ conversion - input.html already exists")
            metadata = _config_metadata(temp_dir)
            if 'title' not in metadata:
                html_title = _html_title(input_html_path)
                if html_title:
                    metadata['title'] = html_title

        else:
            calibre_path = calibre_path or require_calibre()

            # Never next to the source: that path may be the user's own
            # <book>.htmlz, which Calibre would overwrite and we would delete.
            extract_dir = scratch.make_dir("htmlz")
            htmlz_file = os.path.join(extract_dir, "input.htmlz")
            source = copy_source(input_file, scratch, identity)
            if not convert_to_htmlz(source, htmlz_file, calibre_path):
                sys.exit(1)

            html_file, images_dir = extract_htmlz(htmlz_file, extract_dir)
            if not html_file:
                sys.exit(1)
            if file_ext == ".rtf":
                _check_rtf_pictures(source, html_file)

            metadata = extract_metadata_from_htmlz(extract_dir)

            if not setup_temp_directory(temp_dir, html_file, images_dir):
                sys.exit(1)
            # Write the metadata now: later steps can fail (no pandoc, say), and
            # a re-run takes the cached input.html path, which only finds the
            # book's title and author in config.txt.
            create_config_file(temp_dir, input_file, args.ilang, target_lang, metadata)

        if use_cached_html and not selected:
            _abort_on_strip_cache_conflict(
                _check_strip_page_numbers_cache_conflict(page_number_flag, temp_dir, input_md),
                temp_dir,
            )
            full_epub = file_ext == ".epub"
            has_manifest = os.path.lexists(os.path.join(temp_dir, "manifest.json"))
            options = dict(strip_page_numbers=args.strip_page_numbers, detect_page_numbers=detect_page_numbers)
            if _has_cached_markdown(input_md):
                print("Skipping HTML to Markdown conversion - input.md already exists")
            elif full_epub and has_manifest:
                _restore_full_epub(temp_dir, input_md, legacy=identity["version"] == _FINGERPRINT_VERSION,
                                   **options)
            elif not convert_html_to_markdown(
                    os.path.join(temp_dir, "input.html"), input_md, input_extension=file_ext, **options):
                sys.exit(1)

        chunk_count = _do_split_and_manifest(temp_dir, input_md, args.chunk_size, request["bilingual"],
                                             identity if selected else None, selection_source)
        if chunk_count == 0:
            sys.exit(1)

        create_config_file(temp_dir, input_file, args.ilang, target_lang, metadata,
                           conversion_method=conversion_method, parser=parser_name)
        _write_source_fingerprint(temp_dir, identity).close()
        if args.request:
            store_request(temp_dir, args.request, request, read_from)
        succeeded = True

        print("Conversion completed successfully!")
        print(f"Temp directory: {temp_dir}")
        print(f"Markdown chunks: {chunk_count} files")

    except KeyboardInterrupt:
        print("\nConversion interrupted by user")
        sys.exit(1)
    except Exception as e:
        print(f"Error: {e}")
        sys.exit(1)
    finally:
        if scratch is not None:
            scratch.remove()
        if temp_dir is not None and not succeeded:
            release_temp_dir(temp_dir, claim)
        if temp_dir is not None:
            claim.close()
        if read_from is not None:
            read_from.close()


if __name__ == "__main__":
    main()
