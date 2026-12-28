"""Copy original comic pages into a new staging directory in natural order.

Pillow is required only when validating a page. Reject an incomplete book:
only known metadata may be skipped. Invalid input raises ValueError, filesystem
errors raise OSError. The caller removes the staging directory on failure.
"""
import hashlib
import io
import os
import re
import stat
import struct
import unicodedata
import zipfile
import zlib
from contextlib import ExitStack, contextmanager
from pathlib import Path

FORMATS = {".png": "PNG", ".jpg": "JPEG", ".jpeg": "JPEG", ".webp": "WEBP"}
MAX_ENTRIES = 4096  # including directories and metadata
MAX_BYTES = 32 * 1024 * 1024
MAX_TOTAL_BYTES = 512 * 1024 * 1024  # uncompressed
MAX_PIXELS = 40_000_000
MAX_TOTAL_PIXELS = 2_000_000_000
_MAX_INDEX_BYTES = 4 * 1024 * 1024
_NO_FOLLOW = os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW


def image_size(data: bytes, suffix: str) -> tuple[int, int]:
    """Validate a still image with a matching extension and return its pixel size."""
    fmt = FORMATS.get(suffix.lower())
    if not fmt or not 0 < len(data) <= MAX_BYTES:
        raise ValueError("Expected a nonempty PNG, JPEG or WebP of at most 32 MiB")
    try:
        from PIL import Image
    except ImportError as exc:
        raise ValueError("Comic input requires Pillow. Install it with python3 -m pip install Pillow") from exc

    try:
        if fmt == "PNG":
            # Pillow checks the chunk CRCs separately from decoding and stops
            # before the IEND checksum, even if that checksum was truncated.
            if b"IEND\xaeB\x60\x82" not in data:
                raise ValueError("Missing PNG end chunk")
            with Image.open(io.BytesIO(data), formats=[fmt]) as page:
                page.verify()
        with Image.open(io.BytesIO(data), formats=[fmt]) as page:
            # Phones store a gain or depth map as a second image in the JPEG
            # (MPO). Pillow decodes the first one, as browsers do.
            if (fmt, page.format) != ("JPEG", "MPO") and (
                    page.format != fmt or getattr(page, "is_animated", False)):
                raise ValueError("Expected a single still image")
            if page.width * page.height > MAX_PIXELS:
                raise ValueError(f"Image exceeds {MAX_PIXELS} pixels")
            page.load()
            if page.getexif().get(274, 1) != 1:
                raise ValueError("Apply the EXIF orientation to the image before importing it")
            return page.size
    except (OSError, SyntaxError, LookupError, EOFError, struct.error, OverflowError,
            Image.DecompressionBombError) as exc:
        raise ValueError(f"Cannot decode {fmt} page: {exc}") from exc


def _sort_key(name):
    # Split each path component so chapter 2 precedes chapter 10. The original
    # spelling breaks ties between numbers like 1 and 01 independently of input order.
    def natural(component):
        return tuple(int(part) if part.isdecimal() else part for part in re.split(r"(\d+)", component))

    return tuple(natural(part) for part in unicodedata.normalize("NFC", name).casefold().split("/")), name


def _pages(entries):
    seen, pages, total = set(), [], 0
    for name, size, directory in entries:
        if len(seen) >= MAX_ENTRIES:
            raise ValueError(f"Comic exceeds {MAX_ENTRIES} entries")
        parts = name.split("/")
        if (len(name.encode()) > 1024 or len(parts) > 64 or any(p in ("", ".", "..") for p in parts)
                or re.search(r"[\\\x00-\x1f\x7f]|^[a-zA-Z]:", name)):
            raise ValueError(f"Unsafe comic entry name: {name!r}")
        key = unicodedata.normalize("NFC", name).casefold()
        if key in seen:
            raise ValueError(f"Duplicate comic entry: {name!r}")
        seen.add(key)
        total += size
        if size > MAX_BYTES or total > MAX_TOTAL_BYTES:
            raise ValueError(f"Comic exceeds the page or total byte limit at {name!r}")
        if directory or parts[-1].casefold() in {".ds_store", "thumbs.db", "comicinfo.xml"}:
            continue
        # AppleDouble metadata. macOS writes it into __MACOSX in archives and
        # beside each page on exFAT and network drives.
        if parts[-1].startswith("._"):
            continue
        if Path(name).suffix.lower() not in FORMATS:
            raise ValueError(f"Unsupported comic entry {name!r}. Use PNG, JPEG or WebP pages")
        pages.append((name, size))
    if not pages:
        raise ValueError("No comic pages found")
    return sorted(pages, key=lambda item: _sort_key(item[0]))


@contextmanager
def _directory(path, parent=None):
    fd = os.open(path, _NO_FOLLOW | os.O_DIRECTORY, dir_fd=parent)
    try:
        yield fd
    finally:
        os.close(fd)


def _files(root, prefix=""):
    with os.scandir(root) as items:
        for item in items:
            name = prefix + item.name
            info = item.stat(follow_symlinks=False)
            if stat.S_ISDIR(info.st_mode):
                yield name, 0, True
                with _directory(item.name, root) as child:
                    yield from _files(child, name + "/")
            elif stat.S_ISREG(info.st_mode):
                yield name, info.st_size, False
            else:
                raise ValueError(f"Symlink or special file in comic: {name!r}")


@contextmanager
def _open_page(root, name):
    # A directory can be replaced by a symlink after enumeration. Open each
    # component relative to an already-open directory, with no symlink traversal.
    *parents, leaf = name.split("/")
    with ExitStack() as stack:
        for part in parents:
            root = stack.enter_context(_directory(part, root))
        with os.fdopen(os.open(leaf, _NO_FOLLOW, dir_fd=root), "rb") as stream:
            if not stat.S_ISREG(os.fstat(stream.fileno()).st_mode):
                raise ValueError(f"Not a regular file: {name!r}")
            yield stream


class _Archive(io.FileIO):
    # ZipFile reads the complete central directory before exposing its member
    # count. Bound that allocation even if the archive lies about its size.
    indexing = True

    def read(self, size=-1):
        if self.indexing and size > _MAX_INDEX_BYTES:
            raise ValueError("CBZ central directory exceeds 4 MiB")
        return super().read(size)


def _names(book):
    """Pair each entry with its name, recovering UTF-8 and Shift-JIS spellings.

    zipfile reads names without the UTF-8 flag as cp437. The macOS tools omit
    the flag, and Japanese tools may write Shift-JIS, where the second byte of
    characters such as 表 and 十 is a backslash. One tool wrote the archive, so
    choose one encoding for all of these names.
    """
    items = book.infolist()
    # A name that differs from the original came from a Unicode path field,
    # which newer versions of zipfile apply, or was cut at a NUL.
    legacy = [item for item in items if not item.flag_bits & 0x800 and item.filename == item.orig_filename]
    text = "\0".join(item.filename for item in legacy)
    raw = text.encode("cp437")
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError:
        # Shift-JIS also accepts the bytes of names like Übung. It turns them
        # into single characters between Latin letters. Look for Japanese ones
        # side by side, or beside a number as in 第1話 and 1巻.
        japanese, digit = "[\u3040-\u30ff\u4e00-\u9fff]", "[0-9０-９]"
        if "\\" not in text:
            japanese = f"{japanese}{digit}*{japanese}|{digit}{japanese}(?![A-Za-z])"
        try:
            decoded = raw.decode("cp932")
        except UnicodeDecodeError:
            decoded = ""
        # An archive can also have only fullwidth page or folder numbers.
        # Require a numeric component so that CaféParis stays in cp437.
        if re.search(japanese, decoded) or re.search(r"(?:^|[/\0])[０-９]+[./]", decoded):
            text = decoded
    names = dict(zip(legacy, text.split("\0")))
    return [(names.get(item, item.filename), item) for item in items]


def _members(entries):
    packed = 0
    for name, item in entries:
        directory = name.endswith("/")
        kind = stat.S_IFMT(item.external_attr >> 16)
        if ("\0" in item.orig_filename
                or kind not in (0, stat.S_IFDIR if directory else stat.S_IFREG)
                or (directory and item.file_size) or item.flag_bits & 1
                or item.compress_type not in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED)):
            raise ValueError(f"Unsafe or unsupported CBZ entry: {name!r}")
        # Bound work even for streams that consume input but produce little
        # data. Leave room for deflate overhead on already compressed pages.
        packed += item.compress_size
        if item.compress_size > MAX_BYTES + 65536 or packed > MAX_TOTAL_BYTES + 1024 * 1024:
            raise ValueError("CBZ exceeds the compressed byte limit")
        yield name.removesuffix("/"), item.file_size, directory


def _copy(entries, open_page, dest):
    pages = _pages(entries)
    (dest / "images").mkdir()
    result, pixels = [], 0
    for index, (name, size) in enumerate(pages, 1):
        suffix = Path(name).suffix.lower()
        with open_page(name) as stream:
            data = stream.read(size + 1)
        if len(data) != size:
            raise ValueError(f"Incorrect page size or changed file: {name!r}")
        try:
            width, height = image_size(data, suffix)
        except ValueError as exc:
            raise ValueError(f"{name!r}: {exc}") from exc
        pixels += width * height
        if pixels > MAX_TOTAL_PIXELS:
            raise ValueError(f"Comic exceeds {MAX_TOTAL_PIXELS} total pixels")
        relative = f"images/{index:04d}{suffix}"
        with (dest / relative).open("xb") as output:
            output.write(data)
        result.append(dict(source_name=name, file=relative, width=width, height=height,
                           sha256=hashlib.sha256(data).hexdigest()))
    return result


def prepare(source: Path, dest: Path) -> list[dict]:
    """Stage a single image, directory tree or CBZ in the caller's empty dest."""
    if not stat.S_ISDIR(dest.lstat().st_mode):
        raise ValueError("Expected a staging directory")
    info = source.lstat()
    if stat.S_ISDIR(info.st_mode):
        with _directory(source) as root:
            return _copy(_files(root), lambda name: _open_page(root, name), dest)
    if not stat.S_ISREG(info.st_mode):
        raise ValueError("Comic input must be a regular file or directory, not a symlink")
    if source.suffix.lower() != ".cbz":
        with _directory(source.parent.resolve()) as root:
            return _copy([(source.name, info.st_size, False)], lambda name: _open_page(root, name), dest)
    try:
        with _Archive(os.open(source, _NO_FOLLOW), "rb") as stream, zipfile.ZipFile(stream) as book:
            stream.indexing = False
            entries = _names(book)
            items = dict(entries)  # _pages rejects duplicates before opening any
            return _copy(_members(entries), lambda name: book.open(items[name]), dest)
    except (zipfile.BadZipFile, EOFError, RuntimeError, zlib.error, OverflowError, struct.error) as exc:
        raise ValueError(f"Cannot read CBZ: {exc}") from exc
