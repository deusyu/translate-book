#!/usr/bin/env python3
"""
run_state.py - Selective re-translation state for translate-book.

The state file records what glossary and source/output hashes were used for
each translated chunk. Future runs can then decide which chunks need actual
re-translation after glossary or source changes, and which existing outputs
only need their state recorded.
"""

import argparse
import json
import os
import re
import sys
import tempfile
import unicodedata
from datetime import datetime, timezone

import glossary as glossary_mod
from figure_text import figure_text_error
from manifest import (check_chunk_id, chunk_file_name, chunk_id_from_file_name, file_hash,
                      list_chunk_files, load_manifest, read_output_text, read_source_text, source_chunk_hash)

if os.name == "nt":
    sys.exit("translate-book runs on macOS and Linux only. "
             "On Windows, run it in WSL (Windows Subsystem for Linux).")


RUN_STATE_VERSION = 1
RUN_STATE_FILE = "run_state.json"


def _run_state_path(temp_dir):
    return os.path.join(temp_dir, RUN_STATE_FILE)


def _empty_state():
    return {"version": RUN_STATE_VERSION, "chunks": {}}


def load_run_state(temp_dir):
    path = _run_state_path(temp_dir)
    if not os.path.exists(path):
        return _empty_state()
    with open(path, 'r', encoding='utf-8') as f:
        data = json.load(f)
    if data.get("version") != RUN_STATE_VERSION:
        raise ValueError(
            f"run_state.json version mismatch: expected {RUN_STATE_VERSION}, "
            f"got {data.get('version')!r}"
        )
    chunks = data.get("chunks")
    if not isinstance(chunks, dict):
        raise ValueError("run_state.json field 'chunks' must be an object")
    return data


def save_run_state(temp_dir, state):
    path = _run_state_path(temp_dir)
    os.makedirs(temp_dir, exist_ok=True)
    fd, tmp_path = tempfile.mkstemp(prefix='.run_state.', suffix='.json', dir=temp_dir)
    try:
        with os.fdopen(fd, 'w', encoding='utf-8') as f:
            json.dump(state, f, ensure_ascii=False, indent=2, sort_keys=True)
            f.write('\n')
        os.replace(tmp_path, path)
    except Exception:
        try:
            os.unlink(tmp_path)
        except OSError:
            pass
        raise


def _chunk_entries_from_manifest(temp_dir):
    manifest = load_manifest(temp_dir)
    if manifest:
        entries = []
        preserved = manifest.get("preservation", {}).get("chunks", {})
        for chunk in sorted(manifest.get("chunks", []), key=lambda c: c.get("order", 0)):
            entries.append({
                "id": chunk["id"],
                "preserved": chunk["id"] in preserved,
                "source_file": chunk["source_file"],
                "output_file": chunk["output_file"],
                "manifest_source_hash": chunk.get("source_hash", ""),
                "order": chunk.get("order", 0),
            })
        return entries

    entries = []
    for i, name in enumerate(list_chunk_files(temp_dir), 1):
        chunk_id = chunk_id_from_file_name(name)
        entries.append({
            "id": chunk_id,
            "source_file": name,
            "output_file": chunk_file_name(chunk_id, 'output'),
            "manifest_source_hash": "",
            "order": i,
        })
    return entries


def _load_glossary(temp_dir):
    path = os.path.join(temp_dir, 'glossary.json')
    if not os.path.exists(path):
        return None, "", [], {}
    glossary = glossary_mod.load_glossary(path)
    glossary_hash = glossary_mod.glossary_hash(glossary)
    terms = glossary.get('terms', [])
    term_by_id = {t.get('id', t.get('source')): t for t in terms}
    return glossary, glossary_hash, terms, term_by_id


def _term_id(term):
    return term.get('id', term.get('source'))


def _term_ids_and_hashes(terms):
    ids = []
    hashes = {}
    for term in terms:
        term_id = _term_id(term)
        ids.append(term_id)
        hashes[term_id] = glossary_mod.term_hash(term)
    return ids, hashes


def _local_terms(glossary, text):
    """The chunk's terms whose source or an alias occurs in it; the book-wide
    top-N terms that do not occur in it are left out."""
    if glossary is None or text is None:
        return []
    return glossary_mod.select_terms_for_chunk(glossary, text, top_n=0)


# Primary language subtags, compared ignoring case: Chinese (and its
# varieties with their own codes), Japanese, Korean.
_CJK_LANGUAGES = frozenset({
    'zh', 'zho', 'chi', 'cmn', 'yue', 'wuu', 'nan', 'hak', 'gan', 'hsn', 'cdo', 'lzh',
    'ja', 'jpn',
    'ko', 'kor',
})


def _target_is_cjk(temp_dir):
    """True when the primary subtag of config.txt's output_lang is in
    _CJK_LANGUAGES. Only there can a rendering be looked up in the output
    reliably; other languages inflect, so a substring can be part of another
    word and a whole word can miss an inflected form. A missing or unreadable
    output_lang counts as another language."""
    try:
        with open(os.path.join(temp_dir, 'config.txt'), 'r', encoding='utf-8') as f:
            for line in f:
                key, _, value = line.partition('=')
                if key.strip() == 'output_lang':
                    tag = value.strip().replace('_', '-').split('-')[0].lower()
                    return tag in _CJK_LANGUAGES
    except (OSError, UnicodeDecodeError):
        pass
    return False


_MAX_ALIASES_TO_PROVE = 10


def _aliases_when_recorded(term, recorded_hash, categories, cache):
    """For a term whose hash changed since the record: the aliases it had then,
    if recorded_hash is the hash of its current target with one of the
    glossary's categories and a subset of its current aliases, which proves
    its target did not change; None when that cannot be shown."""
    key = (_term_id(term), glossary_mod.term_hash(term), recorded_hash)
    if key not in cache:
        cache[key] = None
        aliases = sorted(set(term.get('aliases', []) or []))
        if len(aliases) <= _MAX_ALIASES_TO_PROVE:
            for category in categories:
                for mask in range(1 << len(aliases)):
                    subset = [a for i, a in enumerate(aliases) if mask >> i & 1]
                    candidate = dict(term, category=category, aliases=subset)
                    if glossary_mod.term_hash(candidate) == recorded_hash:
                        cache[key] = subset
                        return subset
    return cache[key]


_UNKNOWN = object()


def _candidate_terms(record, local_terms, text, categories, cache):
    """(term, old target) for each term that occurs in the chunk and is new to
    it or changed its target since the record. The old target is a string when
    it differs from the current one and is known, None when there is none to
    look for, and _UNKNOWN when the record cannot tell."""
    recorded_targets = record.get("local_entity_targets")
    has_targets = isinstance(recorded_targets, dict)
    recorded_ids = set(record.get("entity_ids_used", []))
    recorded_hashes = record.get("entity_hashes_used", {})
    candidates = []
    for term in local_terms:
        term_id = _term_id(term)
        if has_targets and term_id in recorded_targets:
            if recorded_targets[term_id] != term.get('target', ''):
                candidates.append((term, recorded_targets[term_id]))
            continue
        if term_id not in recorded_ids:
            candidates.append((term, None))
            continue
        recorded_hash = recorded_hashes.get(term_id)
        if recorded_hash == glossary_mod.term_hash(term):
            if has_targets:
                candidates.append((term, None))
            continue
        aliases = _aliases_when_recorded(term, recorded_hash, categories, cache)
        if aliases is None:
            candidates.append((term, _UNKNOWN))
        elif has_targets or not glossary_mod._term_appears_in_text(dict(term, aliases=aliases), text):
            candidates.append((term, None))
    return candidates


def _meta_renderings(temp_dir, output_file):
    """Renderings in the chunk's output_chunk<NNNN>.meta.json, by source
    surface: (target proposals for new entities, those plus both sides of
    target conflicts). A missing or malformed meta file gives none."""
    path = os.path.join(temp_dir, os.path.splitext(output_file)[0] + '.meta.json')
    try:
        with open(path, 'r', encoding='utf-8') as f:
            data = json.load(f)
    except (OSError, ValueError):
        return {}, {}
    proposed, named = {}, {}

    def add(found, surface, rendering):
        if isinstance(surface, str) and isinstance(rendering, str) and rendering.strip():
            found.setdefault(glossary_mod.surface_key(surface), set()).add(_nfc(rendering.strip()))

    if isinstance(data, dict):
        for entity in data.get('new_entities') or []:
            if isinstance(entity, dict):
                add(proposed, entity.get('source'), entity.get('target_proposal'))
                add(named, entity.get('source'), entity.get('target_proposal'))
        for conflict in data.get('conflicts') or []:
            if isinstance(conflict, dict) and conflict.get('field') == 'target':
                for field in ('injected', 'observed_better'):
                    add(named, conflict.get('entity_source'), conflict.get(field))
    return proposed, named


def _nfc(text):
    return unicodedata.normalize('NFC', text)


def _unverifiable(rendering):
    """Blank, or a single Chinese character, kana or Hangul syllable: too
    short to look up reliably."""
    rendering = rendering.strip()
    return not rendering or (len(rendering) == 1 and glossary_mod._contains_cjk(rendering))


def _is_word_char(ch):
    return unicodedata.category(ch)[0] in 'LNM' and not glossary_mod._contains_cjk(ch)


def _fold(text):
    return _nfc(text.casefold())


def _mask(text, strings):
    if not strings:
        return text
    pattern = '|'.join(re.escape(s) for s in sorted(strings, key=len, reverse=True))
    return re.sub(pattern, lambda m: '\x00' * len(m.group()), text)


def _rendering_found(rendering, text, shadows, ignore_case=False):
    """True if rendering occurs in text as a whole word: at each end of
    rendering that is not a CJK character, the neighbouring character in text
    must not be a non-CJK letter, digit or combining mark. So C++ is not found
    in C++17 but is in 用C++写, and 鹦鹉 is found in 鹦鹉A.
    Occurrences inside a longer string of shadows that contains it do not
    count, so 吸蜜鹦鹉 does not count as 鹦鹉. With ignore_case, rendering,
    text and the longer shadows are compared casefolded (Straße = STRASSE);
    a shadow that differs from rendering only in case hides it only where it
    occurs with exactly its own case."""
    if ignore_case:
        same = {s for s in shadows if s != rendering and _fold(s) == _fold(rendering)}
        text = _fold(_mask(text, same))
        rendering = _fold(rendering)
        shadows = {_fold(s) for s in shadows}
    text = _mask(text, {s for s in shadows if rendering in s and s != rendering})
    check_start = not glossary_mod._contains_cjk(rendering[0])
    check_end = not glossary_mod._contains_cjk(rendering[-1])
    for m in re.finditer(re.escape(rendering), text):
        if check_start and m.start() > 0 and _is_word_char(text[m.start() - 1]):
            continue
        if check_end and m.end() < len(text) and _is_word_char(text[m.end()]):
            continue
        return True
    return False


def _term_matches_output(term, old_target, output_text, named, other_targets):
    """For a CJK target language: True when the output shows the term's
    current target and none of its known old renderings, the recorded target
    and what the chunk's meta named. Old renderings are looked for ignoring
    case. A rendering _unverifiable() cannot tell is never shown as the
    current target and always possibly there as an old one."""
    current = _nfc(term.get('target', '').strip())
    old = {_nfc(old_target.strip())} if isinstance(old_target, str) else set()
    for surface in glossary_mod.surface_keys(term):
        old |= named.get(surface, set())
    old.discard(current)
    if _unverifiable(current) or not _rendering_found(current, output_text, old | other_targets):
        return False
    for rendering in old:
        if _unverifiable(rendering) or _rendering_found(
                rendering, output_text, {current} | other_targets, ignore_case=True):
            return False
    return True


def _now_utc():
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def _figure_problem(temp_dir, name, texts, output):
    # Glossary lookup folds paragraph wraps and normalizes whitespace. It can
    # rule out a figure block, but only the original lines can validate one.
    if name in texts and '.figure-text' not in texts[name] and '.figure-text' not in output:
        return None
    return figure_text_error(read_source_text(temp_dir, name), output)


def build_chunk_record(temp_dir, chunk_id, texts):
    """texts is glossary.search_texts(temp_dir)."""
    entries = {entry["id"]: entry for entry in _chunk_entries_from_manifest(temp_dir)}
    if chunk_id not in entries:
        raise ValueError(f"Unknown chunk id {chunk_id!r}")

    entry = entries[chunk_id]
    if entry.get("preserved"):
        raise ValueError(f"{chunk_id} is preserved in the original language; "
                         "it cannot be recorded as a translation")
    source_path = os.path.join(temp_dir, entry["source_file"])
    output_path = os.path.join(temp_dir, entry["output_file"])
    if not os.path.exists(source_path):
        raise FileNotFoundError(f"Source chunk not found: {source_path}")
    if not os.path.exists(output_path):
        raise FileNotFoundError(f"Output chunk not found: {output_path}")
    if os.path.getsize(output_path) == 0:
        raise ValueError(f"Output chunk is empty: {output_path}")
    output_text = read_output_text(output_path)
    if output_text is None:
        raise ValueError(f"Output chunk is not readable UTF-8 text: {output_path}")
    if not output_text.strip():
        raise ValueError(f"Output chunk is blank (whitespace-only): {output_path}")

    glossary, glossary_hash, _, _ = _load_glossary(temp_dir)
    if entry["source_file"] not in texts:
        raise ValueError(f"Source chunk is not readable: {source_path}")
    problem = _figure_problem(temp_dir, entry["source_file"], texts, output_text)
    if problem:
        raise ValueError(f"{entry['output_file']}: figure_text_mismatch: {problem}")
    text = texts[entry["source_file"]]
    selected_terms = glossary_mod.select_terms_for_chunk(glossary, text) if glossary else []
    entity_ids, entity_hashes = _term_ids_and_hashes(selected_terms)
    local_targets = {
        _term_id(term): term.get('target', '') for term in _local_terms(glossary, text)
    }

    return {
        "source_file": entry["source_file"],
        "output_file": entry["output_file"],
        "source_hash": file_hash(source_path),
        "output_hash": file_hash(output_path),
        "glossary_version_used": glossary_hash,
        "entity_ids_used": entity_ids,
        "entity_hashes_used": entity_hashes,
        "local_entity_targets": local_targets,
        "updated_at": _now_utc(),
    }


def read_chunk_ids(stream):
    """Chunk ids from a file such as <temp_dir>/record_ids.txt: one per line,
    separated by spaces, or as a JSON list; duplicates dropped. Raises
    ValueError for anything that is not a chunk id, or for an empty list."""
    text = stream.read().lstrip('\ufeff')
    if text.lstrip().startswith('['):
        try:
            tokens = json.loads(text)
        except json.JSONDecodeError as e:
            raise ValueError(f"the chunk id list is not valid JSON: {e.msg}") from None
    else:
        tokens = text.split()
    ids = [check_chunk_id(token) for token in tokens]
    if not ids:
        raise ValueError("no chunk ids given")
    return list(dict.fromkeys(ids))


def record_chunks(temp_dir, chunk_ids):
    state = load_run_state(temp_dir)
    recorded = []
    texts = glossary_mod.search_texts(temp_dir)
    for chunk_id in chunk_ids:
        check_chunk_id(chunk_id)
        state["chunks"][chunk_id] = build_chunk_record(temp_dir, chunk_id, texts)
        recorded.append(chunk_id)
    save_run_state(temp_dir, state)
    return recorded


def _reason(item, code, detail=None):
    if detail is None:
        item["reasons"].append(code)
    else:
        item["reasons"].append({"code": code, "detail": detail})


def plan(temp_dir, retranslate_untracked=False):
    state = load_run_state(temp_dir)
    glossary, glossary_hash, _, _ = _load_glossary(temp_dir)

    result = {
        "temp_dir": temp_dir,
        "glossary_hash": glossary_hash,
        "translation_chunk_ids": [],
        "preserved_chunk_ids": [],
        "invalid_source_chunk_ids": [],
        "record_only_chunk_ids": [],
        "unchanged_chunk_ids": [],
        "chunks": [],
        "decision_rules": [
            "preserved_original",
            "source_not_regular",
            "missing_output_or_empty_output",
            "blank_or_unreadable_output",
            "manifest_source_hash_changed",
            "figure_text_mismatch",
            "untracked_existing_output",
            "source_hash_changed_since_record",
            "glossary_term_changed_or_mismatch",
        ],
        "record_update_rules": [
            "glossary_term_proposed_by_chunk",
            "glossary_term_matches_output",
            "output_hash_changed_since_record",
        ],
    }

    entries = _chunk_entries_from_manifest(temp_dir)
    records = state.get("chunks", {})
    terms = (glossary or {}).get('terms', [])
    all_targets = {_nfc(term.get('target', '')) for term in terms}
    categories = sorted({term.get('category', '') for term in terms})
    target_is_cjk = _target_is_cjk(temp_dir)
    proof_cache = {}
    texts = glossary_mod.search_texts(temp_dir) if glossary else {}

    for entry in entries:
        chunk_id = entry["id"]
        output_path = os.path.join(temp_dir, entry["output_file"])
        item = {
            "chunk_id": chunk_id,
            "source_file": entry["source_file"],
            "output_file": entry["output_file"],
            "action": "unchanged",
            "reasons": [],
        }
        # Conversion restores missing original copies and build checks them.
        # A read-only plan must never queue them for translation.
        if entry.get("preserved"):
            item["action"] = "preserve"
            _reason(item, "preserved_original")
            result["preserved_chunk_ids"].append(chunk_id)
            result["chunks"].append(item)
            continue

        try:
            current_source_hash = source_chunk_hash(temp_dir, entry["source_file"])
        except FileNotFoundError:
            current_source_hash = ""
        except ValueError as e:
            if not glossary:  # Otherwise search_texts already warned about this file.
                print(f"Warning: {e}", file=sys.stderr)
            item["action"] = "repair"
            _reason(item, "source_not_regular")
            result["invalid_source_chunk_ids"].append(chunk_id)
            result["chunks"].append(item)
            continue

        output_text = None

        if not os.path.exists(output_path):
            item["action"] = "translate"
            _reason(item, "missing_output")
        elif os.path.getsize(output_path) == 0:
            item["action"] = "translate"
            _reason(item, "empty_output")
        else:
            output_text = read_output_text(output_path)
            if output_text is None:
                item["action"] = "translate"
                _reason(item, "unreadable_output")
            elif not output_text.strip():
                item["action"] = "translate"
                _reason(item, "blank_output")

        manifest_source_hash = entry.get("manifest_source_hash", "")
        if item["action"] == "unchanged" and manifest_source_hash:
            if current_source_hash != manifest_source_hash:
                item["action"] = "translate"
                _reason(item, "manifest_source_hash_changed")

        # An output that predates injection may have no run_state record.
        # Check it before treating untracked translations as record-only.
        if item["action"] == "unchanged" and current_source_hash:
            problem = _figure_problem(temp_dir, entry["source_file"], texts, output_text)
            if problem:
                item["action"] = "translate"
                _reason(item, "figure_text_mismatch", problem)

        record = records.get(chunk_id)
        if item["action"] == "unchanged" and record is None:
            if retranslate_untracked:
                item["action"] = "translate"
                _reason(item, "untracked_existing_output")
            else:
                item["action"] = "record"
                _reason(item, "untracked_existing_output")

        if item["action"] == "unchanged" and record is not None:
            if record.get("source_hash") != current_source_hash:
                item["action"] = "translate"
                _reason(item, "source_hash_changed_since_record")

        if item["action"] == "unchanged" and record is not None:
            text = texts.get(entry["source_file"])
            candidates = _candidate_terms(record, _local_terms(glossary, text), text,
                                          categories, proof_cache)
            if candidates:
                proposed, named = _meta_renderings(temp_dir, entry["output_file"])
                found = {"glossary_term_changed": [], "glossary_term_mismatch": [],
                         "glossary_term_proposed_by_chunk": [], "glossary_term_matches_output": []}
                for term, old_target in candidates:
                    target = _nfc(term.get('target', ''))
                    if old_target is None and any(
                            target in proposed.get(surface, ()) for surface in glossary_mod.surface_keys(term)):
                        code = "glossary_term_proposed_by_chunk"
                    elif old_target is _UNKNOWN or not target_is_cjk:
                        code = "glossary_term_changed"
                    elif _term_matches_output(term, old_target, _nfc(output_text), named,
                                              all_targets - {target}):
                        code = "glossary_term_matches_output"
                    else:
                        code = "glossary_term_mismatch"
                    found[code].append(_term_id(term))
                if found["glossary_term_changed"] or found["glossary_term_mismatch"]:
                    item["action"] = "translate"
                    codes = ("glossary_term_changed", "glossary_term_mismatch")
                else:
                    item["action"] = "record"
                    codes = ("glossary_term_proposed_by_chunk", "glossary_term_matches_output")
                for code in codes:
                    if found[code]:
                        _reason(item, code, found[code])

        if item["action"] in ("unchanged", "record") and record is not None:
            current_output_hash = file_hash(output_path) if os.path.exists(output_path) else ""
            if record.get("output_hash") != current_output_hash:
                item["action"] = "record"
                _reason(item, "output_hash_changed_since_record")

        if item["action"] == "translate":
            result["translation_chunk_ids"].append(chunk_id)
        elif item["action"] == "record":
            result["record_only_chunk_ids"].append(chunk_id)
        else:
            result["unchanged_chunk_ids"].append(chunk_id)
        result["chunks"].append(item)

    return result


def status(temp_dir):
    state = load_run_state(temp_dir)
    planned = plan(temp_dir)
    preserved = planned["preserved_chunk_ids"]
    return {
        "temp_dir": temp_dir,
        "tracked_chunks": len(set(state["chunks"]).difference(preserved)),
        "source_chunks": len(planned["chunks"]),
        "preserved_chunks": len(preserved),
        "invalid_source_chunks": len(planned["invalid_source_chunk_ids"]),
        "translation_needed": len(planned["translation_chunk_ids"]),
        "record_only_needed": len(planned["record_only_chunk_ids"]),
        "unchanged": len(planned["unchanged_chunk_ids"]),
    }


def _print_json(data):
    print(json.dumps(data, ensure_ascii=False, indent=2, sort_keys=True))


def main():
    parser = argparse.ArgumentParser(description="Track selective re-translation state")
    sub = parser.add_subparsers(dest='cmd', required=True)

    p_plan = sub.add_parser('plan', help="Decide which chunks need translation or state recording")
    p_plan.add_argument('temp_dir')
    p_plan.add_argument(
        '--retranslate-untracked',
        action='store_true',
        help="Treat existing outputs without run_state records as needing translation",
    )

    p_record = sub.add_parser(
        'record',
        help="Record one or more completed output chunks, given as arguments or on standard input",
    )
    p_record.add_argument('temp_dir')
    p_record.add_argument('chunk_ids', nargs='*',
                          help="Chunk ids such as chunk0001; read from standard input when none are given")

    p_record_all = sub.add_parser('record-all', help="Record every complete output chunk")
    p_record_all.add_argument('temp_dir')

    p_status = sub.add_parser('status', help="Show run_state progress summary")
    p_status.add_argument('temp_dir')

    args = parser.parse_args()
    if not os.path.isdir(args.temp_dir):
        print(f"Error: Temp directory not found: {args.temp_dir}", file=sys.stderr)
        sys.exit(1)

    try:
        if args.cmd == 'plan':
            _print_json(plan(args.temp_dir, retranslate_untracked=args.retranslate_untracked))
        elif args.cmd == 'record':
            if args.chunk_ids:
                chunk_ids = [check_chunk_id(chunk_id) for chunk_id in args.chunk_ids]
            elif sys.stdin is None or sys.stdin.isatty():
                raise ValueError("give the chunk ids as arguments or on standard input")
            else:
                chunk_ids = read_chunk_ids(sys.stdin)
            _print_json({"recorded_chunk_ids": record_chunks(args.temp_dir, chunk_ids)})
        elif args.cmd == 'record-all':
            plan_data = plan(args.temp_dir)
            eligible = [
                item["chunk_id"] for item in plan_data["chunks"]
                if item["action"] in ("record", "unchanged")
            ]
            _print_json({"recorded_chunk_ids": record_chunks(args.temp_dir, eligible)})
        elif args.cmd == 'status':
            _print_json(status(args.temp_dir))
    except Exception as e:
        print(f"Error: {e}", file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()
