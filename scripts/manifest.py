#!/usr/bin/env python3
"""
manifest.py - Manifest management for chunk tracking and merge validation.
"""

import os
import json
import hashlib
import re
import stat


# Agents put chunk numbers into shell commands, so a chunk id is `chunk` and at
# least four ASCII digits, and nothing else counts as a chunk anywhere.
CHUNK_ID_RE = re.compile(r'chunk[0-9]{4,}')
_CHUNK_FILE_KINDS = {
    'source': ('', '.md'),
    'output': ('output_', '.md'),
    'meta': ('output_', '.meta.json'),
}
_MANIFEST_ENTRY_KEYS = {"id", "order", "source_file", "source_hash", "output_file"}

# Selective fingerprints share a schema. Each reader versions its own rules.
EPUB_SELECTION = 3
DOCX_SELECTION = 5
MARKDOWN_SELECTION = 6
PDF_SELECTION = 7
SELECTION_FORMATS = {EPUB_SELECTION: "EPUB", DOCX_SELECTION: "DOCX", MARKDOWN_SELECTION: "Markdown",
                     PDF_SELECTION: "PDF"}


def selection_rules(version):
    if version == DOCX_SELECTION:
        from docx_sections import RULES_VERSION
    elif version == MARKDOWN_SELECTION:
        from markdown_sections import RULES_VERSION
    elif version == PDF_SELECTION:
        from pdf_sections import RULES_VERSION
    else:
        from sections import RULES_VERSION
    return RULES_VERSION


def is_chunk_id(value):
    return isinstance(value, str) and CHUNK_ID_RE.fullmatch(value) is not None


def check_chunk_id(value):
    """Return value if it is a chunk id such as chunk0001; raise ValueError otherwise."""
    if not is_chunk_id(value):
        raise ValueError(f"{value!r} is not a chunk id such as chunk0001")
    return value


def nth_chunk_id(n):
    """The id convert.py gives the n-th chunk it splits off: chunk0001 to chunk9999, then chunk10000."""
    return f"chunk{n:04d}"


def chunk_file_name(chunk_id, kind='source'):
    """chunk0001 -> chunk0001.md ('source'), output_chunk0001.md ('output'),
    output_chunk0001.meta.json ('meta')."""
    prefix, suffix = _CHUNK_FILE_KINDS[kind]
    return f"{prefix}{check_chunk_id(chunk_id)}{suffix}"


def chunk_id_from_file_name(name, kind='source'):
    """Inverse of chunk_file_name(); raises ValueError for any other name."""
    prefix, suffix = _CHUNK_FILE_KINDS[kind]
    if name.startswith(prefix + 'chunk') and name.endswith(suffix):
        chunk_id = name[len(prefix):len(name) - len(suffix)]
        if is_chunk_id(chunk_id):
            return chunk_id
    raise ValueError(f"{name!r} is not a chunk file name such as {chunk_file_name('chunk0001', kind)}")


def _check_regular(temp_dir, name):
    mode = os.lstat(os.path.join(temp_dir, name)).st_mode
    if not stat.S_ISREG(mode):
        raise ValueError(f"{name!r} in {temp_dir} is not a regular file"
                         + (" but a symlink" if stat.S_ISLNK(mode) else ""))


def list_chunk_files(temp_dir, kind='source'):
    """Return the names of temp_dir's chunk files of one kind, in chunk order.

    Every name the glob for that kind would match (chunk*.md, output_chunk*.md
    or output_chunk*.meta.json) must be a chunk file name, a regular file and
    not a symlink, and no two may share a number. Raises ValueError otherwise,
    so a stray name never reaches a plan or a prompt.
    """
    prefix, suffix = _CHUNK_FILE_KINDS[kind]
    numbers = {}
    for name in os.listdir(temp_dir):
        if not (name.startswith(prefix + 'chunk') and name.endswith(suffix)):
            continue
        if kind == 'output' and name.endswith('.meta.json'):
            continue
        try:
            chunk_id = chunk_id_from_file_name(name, kind)
        except ValueError:
            raise ValueError(
                f"unexpected file {name!r} in {temp_dir}: chunk files are named like "
                f"{chunk_file_name('chunk0001', kind)}. Move or rename it outside a shell "
                f"command, since its name may hold shell syntax, and run again."
            ) from None
        _check_regular(temp_dir, name)
        number = int(chunk_id[len('chunk'):])
        if number in numbers:
            raise ValueError(f"{numbers[number]!r} and {name!r} in {temp_dir} have the same chunk number")
        numbers[number] = name
    return [numbers[n] for n in sorted(numbers)]


def file_hash(filepath):
    """Compute SHA-256 hash of a file."""
    h = hashlib.sha256()
    with open(filepath, 'rb') as f:
        for block in iter(lambda: f.read(8192), b''):
            h.update(block)
    return h.hexdigest()


def source_chunk_hash(temp_dir, name):
    """Hash the original bytes only after the same file check as read_source_text."""
    _check_regular(temp_dir, name)
    return file_hash(os.path.join(temp_dir, name))


def read_source_text(temp_dir, name):
    """Read a source chunk. Raises OSError, or ValueError naming the file if it
    is not a regular file with UTF-8 text."""
    _check_regular(temp_dir, name)
    try:
        with open(os.path.join(temp_dir, name), encoding='utf-8') as f:
            return f.read()
    except UnicodeDecodeError as e:
        raise ValueError(f"{name!r} in {temp_dir} is not UTF-8 text: {e}") from None


def read_output_text(filepath):
    """Read a translated output chunk as UTF-8 text.

    Returns None when the file cannot be read or decoded. Callers treat None
    the same as blank content: the chunk has no usable translation.
    """
    try:
        with open(filepath, 'r', encoding='utf-8') as f:
            return f.read()
    except (OSError, UnicodeDecodeError):
        return None


def create_manifest(temp_dir, chunk_files, source_md_path, preservation=None):
    """Create manifest.json after splitting.

    Args:
        temp_dir: temp directory path
        chunk_files: list of chunk filenames (e.g. ['chunk0001.md', ...])
        source_md_path: path to the source input.md
    """
    source_hash = file_hash(source_md_path) if os.path.exists(source_md_path) else ""

    chunks = []
    for order, filename in enumerate(chunk_files, 1):
        filepath = os.path.join(temp_dir, filename)
        chunk_id = chunk_id_from_file_name(filename)
        output_filename = chunk_file_name(chunk_id, 'output')

        chunks.append({
            "id": chunk_id,
            "order": order,
            "source_file": filename,
            "source_hash": file_hash(filepath) if os.path.exists(filepath) else "",
            "output_file": output_filename,
        })

    manifest = {
        "chunk_count": len(chunks),
        "source_hash": source_hash,
        "chunks": chunks,
    }
    if preservation is not None:
        manifest["preservation"] = preservation
        _check_preservation(manifest, None)
    save_manifest(temp_dir, manifest)

    print(f"Created manifest.json ({len(chunks)} chunks)")
    return manifest


def save_manifest(temp_dir, manifest):
    """Write manifest.json into temp_dir, whole or not at all.

    convert.py writes it last, after every chunk, so a manifest.json that
    exists lists a split that finished."""
    manifest_path = os.path.join(temp_dir, "manifest.json")
    part = os.path.join(temp_dir, f".manifest.json.{os.urandom(8).hex()}.part")
    fd = os.open(part, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, 'O_NOFOLLOW', 0), 0o666)
    try:
        with open(fd, 'w', encoding='utf-8') as f:
            json.dump(manifest, f, indent=2, ensure_ascii=False)
        os.replace(part, manifest_path)
    except BaseException:
        try:
            os.unlink(part)
        except OSError:
            pass
        raise


def preservation_digest(manifest, version, *, parser=None):
    """Bind the split to its decisions. Translatable chunks can still be edited."""
    plan = manifest["preservation"]
    order = [(c["id"], c["order"], c["source_hash"] if c["id"] in plan["chunks"] else None)
             for c in manifest["chunks"]]
    payload = [plan, order, manifest["source_hash"]]
    # Rule numbers can coincide across readers. Bind the reader to new plans,
    # keeping the original digest for existing EPUB and DOCX selections.
    if version not in (EPUB_SELECTION, DOCX_SELECTION):
        payload.append(version)
    if version == PDF_SELECTION:
        # Both Calibre and the optional Markdown parsers read the same PDF.
        payload.append(parser)
        # A rule change can leave the plan schema unchanged. Relabeling an
        # old fingerprint must not make its preserved copies safe to reuse.
        rules = selection_rules(version)
        if rules >= 3:
            payload.append(rules)
    data = json.dumps(payload, sort_keys=True)
    return hashlib.sha256(data.encode("utf-8")).hexdigest()


def pdf_ranges(manifest):
    """Group the chunks of each preserved PDF section, including adjacent sections of the same kind."""
    plan = manifest["preservation"]
    starts = plan.get("pdf_range_starts")
    if not isinstance(starts, list) or not starts:
        raise ValueError("manifest.json: missing or invalid PDF range starts")
    groups = []
    previous = None
    for entry in manifest["chunks"]:
        key = entry["id"]
        decision = plan["chunks"].get(key)
        if decision:
            if len(groups) < len(starts) and key == starts[len(groups)]:
                groups.append([])
            elif decision != previous:
                raise ValueError(f"manifest.json: missing PDF range start at {key}")
            groups[-1].append(key)
        previous = decision
    if len(groups) != len(starts):
        raise ValueError("manifest.json: unexpected PDF range starts")
    return groups


def _check_preservation(manifest, identity):
    """A selective run must never fall back to interpreting copies as translations."""
    if identity is not None:
        version = identity["version"]
        format_name = SELECTION_FORMATS[version]
        if "preservation" not in manifest:
            raise ValueError(f"manifest.json lacks the {format_name} preservation plan")
        rules = identity.get("section_rules")
        if type(rules) is not int or rules != selection_rules(version):
            raise ValueError(f"Different {format_name} section rule version. Convert in a new temp_root.")
    elif "preservation" not in manifest:
        return
    from sections import CATEGORIES
    plan = manifest["preservation"]
    keys = {"version", "categories", "chunks"}
    optional = {"cover_image", "ambiguous_page_breaks", "markdown_images", "pdf_range_starts"}
    if (not isinstance(plan, dict) or not keys <= set(plan) <= keys | optional
            or type(plan["version"]) is not int or plan["version"] != 1
            or not isinstance(plan["chunks"], dict) or not plan["categories"]
            or not isinstance(plan["categories"], list)
            or plan["categories"] != [k for k in CATEGORIES if k in plan["categories"]]):
        raise ValueError("manifest.json: invalid preservation plan")
    if "ambiguous_page_breaks" in plan:
        warnings = plan["ambiguous_page_breaks"]
        if (not isinstance(warnings, list) or not warnings
                or warnings != [k for k in ("acknowledgments", "preface")
                                if k in plan["categories"] and k in warnings]
                or identity is not None and identity["version"] != DOCX_SELECTION):
            raise ValueError("manifest.json: invalid DOCX page break warnings")
    hashes = {entry["id"]: entry["source_hash"] for entry in manifest["chunks"]}
    for key, decision in plan["chunks"].items():
        if (not hashes.get(key) or not isinstance(decision, dict)
                or set(decision) != {"category", "reason"}
                or decision["category"] not in plan["categories"]
                or not isinstance(decision["reason"], str) or not decision["reason"].strip()):
            raise ValueError(f"manifest.json: invalid preservation decision for {key!r}")
    if "pdf_range_starts" in plan:
        if identity is not None and (version != PDF_SELECTION or rules < 2):
            raise ValueError("manifest.json: unexpected PDF range starts")
        pdf_ranges(manifest)
    elif identity is not None and version == PDF_SELECTION and rules >= 2 and plan["chunks"]:
        raise ValueError("manifest.json: missing PDF range starts")
    if "cover_image" in plan:
        cover = plan["cover_image"]
        if (not isinstance(cover, dict) or set(cover) != {"name", "sha256"}
                or not _valid_image(cover["name"], cover["sha256"])
                or not any(d["category"] == "cover" for d in plan["chunks"].values())
                or identity is not None and version not in (DOCX_SELECTION, MARKDOWN_SELECTION, PDF_SELECTION)
                or (identity is not None and identity["version"] == DOCX_SELECTION
                    and not re.fullmatch(r"[\w-]+\.[\w-]+", cover["name"]))):
            raise ValueError("manifest.json: invalid preserved cover image")
    if "markdown_images" in plan:
        images = plan["markdown_images"]
        if (not isinstance(images, dict) or not images or not plan["chunks"]
                or not all(_valid_image(name, digest) for name, digest in images.items())
                or plan.get("cover_image", {}).get("name") in images
                or identity is not None and version not in (MARKDOWN_SELECTION, PDF_SELECTION)):
            raise ValueError("manifest.json: invalid preserved Markdown images")
    if identity is not None and (
            plan["categories"] != identity.get("preserve_sections")
            or not manifest.get("source_hash")
            or identity.get("preservation_digest") != preservation_digest(manifest, version,
                                                                          parser=identity.get("parser"))):
        raise ValueError(f"manifest.json: {format_name} preservation plan differs from the source fingerprint")


def _valid_image(name, digest):
    return (isinstance(name, str) and name not in (".", "..") and re.fullmatch(r"[\w.-]+", name)
            and isinstance(digest, str) and re.fullmatch(r"[0-9a-f]{64}", digest))


def missing_preserved_images(temp_dir, plan):
    """A missing image is recoverable. A different file is a conflict."""
    cover = plan.get("cover_image")
    images = dict(plan.get("markdown_images", {}))
    if cover:
        images[cover["name"]] = cover["sha256"]
    if not images:
        return False
    directory = os.path.join(temp_dir, "images")
    if os.path.lexists(directory) and not stat.S_ISDIR(os.lstat(directory).st_mode):
        raise ValueError(f"Invalid preserved image directory: {directory}")
    missing = False
    for name, digest in images.items():
        path = os.path.join(directory, name)
        if not os.path.lexists(path):
            missing = True
        elif not stat.S_ISREG(os.lstat(path).st_mode) or file_hash(path) != digest:
            label = "cover" if cover and name == cover["name"] else "Markdown"
            raise ValueError(f"Changed preserved {label} image: {path}. File left unchanged.")
    return missing


def preserved_ids(temp_dir):
    """Full-translation helpers can work directly from the chunk files."""
    manifest = _load_manifest(temp_dir, preservation_only=True) or {}
    return frozenset(manifest.get("preservation", {}).get("chunks", {}))


def translation_runs(temp_dir):
    """The source files to translate, as lists of files that follow one another
    in the book: preserved sections come between two lists.

    Without a usable manifest these are all chunk files, and list_chunk_files
    raises ValueError for a stray one."""
    manifest = _load_manifest(temp_dir, preservation_only=True)
    if manifest:
        preserved = manifest.get("preservation", {}).get("chunks", {})
        chunks = [(chunk["source_file"], chunk["id"] in preserved)
                  for chunk in sorted(manifest["chunks"], key=lambda c: c["order"])]
    else:
        chunks = [(name, False) for name in list_chunk_files(temp_dir)]
    runs = [[]]
    for name, is_preserved in chunks:
        if is_preserved:
            runs.append([])
        else:
            runs[-1].append(name)
    return [run for run in runs if run]


def _read_fingerprint(temp_dir):
    path = os.path.join(temp_dir, "source_fingerprint.json")
    if not os.path.lexists(path):
        return None
    if not stat.S_ISREG(os.lstat(path).st_mode):
        raise ValueError(f"{path} is not a regular file")
    with open(path, encoding="utf-8") as f:
        data = json.load(f)
    if not isinstance(data, dict):
        raise ValueError(f"{path} is not a source fingerprint")
    return data


def _confirmed_full_run(fingerprint):
    if fingerprint is None:
        return False
    # Reuse the converter's complete schema check only on the recovery path.
    from convert import _fingerprint_problem
    return _fingerprint_problem(fingerprint) is None and fingerprint.get("version") not in SELECTION_FORMATS


def load_manifest(temp_dir):
    """Load manifest.json from temp_dir. Returns None if not found.

    Raises ValueError unless every entry names a chunk id and that chunk's own
    files, so neither a plan nor a merge can be pointed at another file, and
    has exactly the fields create_manifest() writes, with their types: a
    record missing its source_hash would skip the check that the chunk is
    unchanged.
    """
    return _load_manifest(temp_dir, preservation_only=False)


def _load_manifest(temp_dir, *, preservation_only):
    manifest_path = os.path.join(temp_dir, "manifest.json")
    fingerprint = _read_fingerprint(temp_dir)
    identity = None
    if fingerprint:
        version = fingerprint.get("version")
        if type(version) is int and version in SELECTION_FORMATS:
            identity = fingerprint
        elif "preserve_sections" in fingerprint:
            raise ValueError("Unknown source fingerprint version for section preservation")
    if not os.path.lexists(manifest_path):
        if identity is not None:
            format_name = SELECTION_FORMATS[identity["version"]]
            raise ValueError(f"{format_name} preservation requires manifest.json. Run convert.py again.")
        return None
    if not stat.S_ISREG(os.lstat(manifest_path).st_mode):
        raise ValueError(f"{manifest_path} is not a regular file")
    with open(manifest_path, "rb") as f:
        raw = f.read()
    manifest = None
    try:
        manifest = json.loads(raw.decode("utf-8"))
        _validate_entries(manifest)
    except ValueError:
        # Never ignore a preservation plan, even in a truncated manifest or
        # a directory with no fingerprint. Merge and planning stay strict.
        has_plan = "preservation" in manifest if isinstance(manifest, dict) else b"preservation" in raw
        if preservation_only and not has_plan and _confirmed_full_run(fingerprint):
            return None
        raise
    _check_preservation(manifest, identity)
    if identity is None and "preservation" in manifest:
        # A full-run fingerprint cannot validate a selection. For older PDF
        # plans the original input path may be the only surviving format hint.
        # Standalone manifests with no source still support manual workflows.
        from convert import _config_values
        config = os.path.join(temp_dir, "config.txt")
        if os.path.lexists(config) and not stat.S_ISREG(os.lstat(config).st_mode):
            raise ValueError(f"{config} is not a regular file")
        if (fingerprint is not None or "pdf_range_starts" in manifest["preservation"]
                or _config_values(temp_dir).get("input_file", "").lower().endswith(".pdf")):
            raise ValueError("manifest.json: preservation requires a matching selection fingerprint")
    return manifest


def _validate_entries(manifest):
    chunks = manifest.get("chunks") if isinstance(manifest, dict) else None
    if not isinstance(chunks, list):
        raise ValueError("manifest.json: 'chunks' is not a list")
    ids, orders = set(), set()
    for chunk in chunks:
        chunk_id = chunk.get("id") if isinstance(chunk, dict) else None
        if not is_chunk_id(chunk_id):
            raise ValueError(f"manifest.json: {chunk_id!r} is not a chunk id such as chunk0001")
        if (chunk.get("source_file") != chunk_file_name(chunk_id)
                or chunk.get("output_file") != chunk_file_name(chunk_id, 'output')):
            raise ValueError(f"manifest.json: the files of {chunk_id} must be "
                             f"{chunk_file_name(chunk_id)} and {chunk_file_name(chunk_id, 'output')}")
        if set(chunk) != _MANIFEST_ENTRY_KEYS:
            raise ValueError(f"manifest.json: the entry of {chunk_id} has the fields "
                             f"{', '.join(sorted(chunk))}, not {', '.join(sorted(_MANIFEST_ENTRY_KEYS))}")
        order, source_hash = chunk["order"], chunk["source_hash"]
        if type(order) is not int or order < 1 or not isinstance(source_hash, str) \
                or not re.fullmatch(r'(?:[0-9a-f]{64})?', source_hash):
            raise ValueError(f"manifest.json: {chunk_id} needs an order of 1 or more and a "
                             f"source_hash of 64 lowercase hex digits (or empty)")
        if chunk_id in ids or order in orders:
            raise ValueError(f"manifest.json: {chunk_id} or its order {order} is listed twice")
        ids.add(chunk_id)
        orders.add(order)


def validate_for_merge(temp_dir):
    """Validate that all chunks have been translated before merging.

    Returns (ok, ordered_output_files, warnings) where:
        ok: True if merge can proceed
        ordered_output_files: list of output file paths in order
        warnings: list of warning strings
    """
    manifest = load_manifest(temp_dir)
    if manifest is None:
        # No manifest — fall back to legacy glob-based merge
        return True, None, ["No manifest.json found, using legacy merge"]

    if missing_preserved_images(temp_dir, manifest.get("preservation", {})):
        raise ValueError("Missing preserved cover or section image. Re-run convert.py to restore it.")

    errors = []
    warnings = []
    ordered_output_files = []

    for chunk in sorted(manifest["chunks"], key=lambda c: c["order"]):
        output_path = os.path.join(temp_dir, chunk["output_file"])
        source_path = os.path.join(temp_dir, chunk["source_file"])

        if chunk["id"] in manifest.get("preservation", {}).get("chunks", {}):
            for path in (source_path, output_path):
                if (not os.path.lexists(path) or not stat.S_ISREG(os.lstat(path).st_mode)
                        or file_hash(path) != chunk["source_hash"]):
                    raise ValueError(f"Missing or changed preserved original: {path}. "
                                     "Re-run convert.py to restore missing copies; "
                                     "conflicting files will not be overwritten.")

        # Check source file exists — reject outputs without source chunks
        if not os.path.exists(source_path):
            errors.append(
                f"Missing source: {chunk['source_file']} (chunk {chunk['id']}) — "
                f"cannot verify output integrity without source chunk"
            )
            continue

        # Check source hash matches — detect stale outputs from changed sources
        if chunk.get("source_hash"):
            current_hash = file_hash(source_path)
            if current_hash != chunk["source_hash"]:
                errors.append(
                    f"Source changed since splitting: {chunk['source_file']} "
                    f"(chunk {chunk['id']}). "
                    f"Expected hash {chunk['source_hash'][:12]}..., "
                    f"got {current_hash[:12]}... — "
                    f"delete output and re-translate, or re-run convert.py to re-split"
                )
                continue

        # Check output exists
        if not os.path.exists(output_path):
            errors.append(f"Missing output: {chunk['output_file']} (chunk {chunk['id']})")
            continue

        # Check non-empty. Whitespace-only files have bytes on disk but merge
        # to nothing after strip(), silently dropping the chunk's content —
        # treat them exactly like empty files.
        output_size = os.path.getsize(output_path)
        if output_size == 0:
            errors.append(f"Empty output: {chunk['output_file']} (chunk {chunk['id']})")
            continue
        output_text = read_output_text(output_path)
        if output_text is None:
            errors.append(
                f"Unreadable output: {chunk['output_file']} (chunk {chunk['id']}) — "
                f"not valid UTF-8 text"
            )
            continue
        if not output_text.strip():
            errors.append(
                f"Blank output: {chunk['output_file']} (chunk {chunk['id']}) — "
                f"whitespace-only content would be silently dropped on merge"
            )
            continue

        # Check abnormally short
        if os.path.exists(source_path):
            source_size = os.path.getsize(source_path)
            if source_size > 0 and output_size < source_size * 0.1:
                warnings.append(
                    f"Suspiciously short: {chunk['output_file']} "
                    f"({output_size} bytes vs source {source_size} bytes)"
                )

        ordered_output_files.append(output_path)

    if errors:
        for e in errors:
            print(f"ERROR: {e}")
        return False, None, warnings

    for w in warnings:
        print(f"WARNING: {w}")

    return True, ordered_output_files, warnings
