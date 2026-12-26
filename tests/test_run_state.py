import process_guard  # noqa: F401  first, so it guards every process the tests below start
import io
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path


SCRIPT_DIR = Path(__file__).resolve().parents[1] / "scripts"
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

import glossary  # noqa: E402
import run_state  # noqa: E402
from manifest import create_manifest  # noqa: E402


def glossary_doc(target="太一", aliases=None):
    return {
        "version": 2,
        "terms": [
            {
                "id": "Tai",
                "source": "Tai",
                "target": target,
                "category": "person",
                "aliases": aliases or [],
                "gender": "unknown",
                "confidence": "medium",
                "frequency": 1,
                "evidence_refs": [],
                "notes": "",
            }
        ],
        "high_frequency_top_n": 0,
        "applied_meta_hashes": {},
    }


class RunStateTests(unittest.TestCase):
    def _write(self, path, content):
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        Path(path).write_text(content, encoding="utf-8")

    def _workspace(self, preserve_first=False):
        tmp = tempfile.TemporaryDirectory()
        temp_dir = Path(tmp.name)
        self._write(temp_dir / "input.md", "Tai went home.\n")
        self._write(temp_dir / "chunk0001.md", "Tai went home.\n")
        self._write(temp_dir / "chunk0002.md", "No glossary hit.\n")
        self._write(temp_dir / "output_chunk0001.md", "Tai went home.\n" if preserve_first else "太一回家了。\n")
        self._write(temp_dir / "output_chunk0002.md", "没有术语。\n")
        create_manifest(
            str(temp_dir),
            ["chunk0001.md", "chunk0002.md"],
            str(temp_dir / "input.md"),
            preservation={"version": 1, "categories": ["cover"], "chunks": {
                "chunk0001": {"category": "cover", "reason": "test"},
            }} if preserve_first else None,
        )
        self._write(temp_dir / "glossary.json", json.dumps(glossary_doc(), ensure_ascii=False))
        return tmp, temp_dir

    def test_preserved_copy_never_needs_a_translator_or_a_record(self):
        tmp, temp_dir = self._workspace(preserve_first=True)
        with tmp:
            for force in (False, True):
                plan = run_state.plan(str(temp_dir), retranslate_untracked=force)
                self.assertEqual(plan["preserved_chunk_ids"], ["chunk0001"])
                self.assertEqual(plan["chunks"][0]["action"], "preserve")
                self.assertEqual(plan["translation_chunk_ids"], ["chunk0002"] if force else [])
                self.assertEqual(plan["record_only_chunk_ids"], [] if force else ["chunk0002"])
                self.assertEqual(plan["unchanged_chunk_ids"], [])

            with self.assertRaisesRegex(ValueError, "chunk0001.*preserved"):
                run_state.record_chunks(str(temp_dir), ["chunk0002", "chunk0001"])
            self.assertFalse((temp_dir / "run_state.json").exists())
            result = process_guard.run_script("run_state.py", "record-all", str(temp_dir))
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(json.loads(result.stdout)["recorded_chunk_ids"], ["chunk0002"])
            self._write(temp_dir / "glossary.json", json.dumps(glossary_doc(target="泰")))
            status = run_state.status(str(temp_dir))
            self.assertEqual(status["source_chunks"], 2)
            self.assertEqual(status["tracked_chunks"], 1)
            self.assertEqual(status["preserved_chunks"], 1)
            self.assertEqual(status["translation_needed"], 0)
            self.assertEqual(status["unchanged"], 1)

    def test_read_only_plan_never_queues_or_writes_a_missing_original_copy(self):
        tmp, temp_dir = self._workspace(preserve_first=True)
        with tmp:
            copy = temp_dir / "output_chunk0001.md"
            copy.unlink()
            plan = run_state.plan(str(temp_dir), retranslate_untracked=True)
            self.assertEqual(plan["preserved_chunk_ids"], ["chunk0001"])
            self.assertEqual(plan["translation_chunk_ids"], ["chunk0002"])
            self.assertFalse(copy.exists())

    def test_untracked_outputs_are_record_only_by_default(self):
        tmp, temp_dir = self._workspace()
        with tmp:
            plan = run_state.plan(str(temp_dir))

        self.assertEqual(plan["translation_chunk_ids"], [])
        self.assertEqual(plan["record_only_chunk_ids"], ["chunk0001", "chunk0002"])

    def test_figure_labels_are_checked_before_reusing_or_recording_outputs(self):
        source = '![Flow](images/a.png)\n\n::: {.figure-text image="images/a.png"}\n- Tai\n- Client\n:::\n'
        translated = source.replace("Tai", "太一").replace("Client", "客户端")
        for glossary_enabled in (True, False):
            tmp, root = self._workspace()
            with tmp, self.subTest(glossary=glossary_enabled):
                if not glossary_enabled:
                    (root / "glossary.json").unlink()
                self._write(root / "chunk0001.md", source)
                create_manifest(tmp.name, ["chunk0001.md", "chunk0002.md"], root / "input.md")
                output = root / "output_chunk0001.md"
                self._write(output, "![流程](images/a.png)\n")
                plan = run_state.plan(tmp.name)
                self.assertEqual(plan["translation_chunk_ids"], ["chunk0001"])
                self.assertEqual(plan["record_only_chunk_ids"], ["chunk0002"])
                self.assertEqual(plan["chunks"][0]["reasons"][0]["code"], "figure_text_mismatch")
                with self.assertRaisesRegex(ValueError, "figure_text_mismatch"):
                    run_state.record_chunks(tmp.name, ["chunk0001"])
                self.assertFalse((root / "run_state.json").exists())

                self._write(output, translated)
                run_state.record_chunks(tmp.name, ["chunk0001"])
                self.assertEqual(run_state.plan(tmp.name)["unchanged_chunk_ids"], ["chunk0001"])
                record = run_state.load_run_state(tmp.name)["chunks"]["chunk0001"]
                self.assertEqual(record["entity_ids_used"], ["Tai"] if glossary_enabled else [])

                self._write(output, translated.replace("- 太一\n", ""))
                plan = run_state.plan(tmp.name)
                self.assertEqual(plan["translation_chunk_ids"], ["chunk0001"])
                self.assertIn("expected 2 items, found 1", plan["chunks"][0]["reasons"][0]["detail"])
                self.assertEqual(run_state.status(tmp.name)["translation_needed"], 1)

    def test_preserved_figure_blocks_are_not_planned_even_if_the_copy_is_missing(self):
        tmp, root = self._workspace(preserve_first=True)
        with tmp:
            self._write(root / "chunk0001.md", '::: {.figure-text image="a.png"}\n- Tai\n:::\n')
            (root / "output_chunk0001.md").unlink()
            plan = run_state.plan(tmp.name)
            self.assertEqual(plan["preserved_chunk_ids"], ["chunk0001"])
            self.assertEqual(plan["translation_chunk_ids"], [])

    def test_retranslate_untracked_flag_marks_existing_outputs_for_translation(self):
        tmp, temp_dir = self._workspace()
        with tmp:
            plan = run_state.plan(str(temp_dir), retranslate_untracked=True)

        self.assertEqual(plan["translation_chunk_ids"], ["chunk0001", "chunk0002"])

    def test_record_then_plan_is_unchanged(self):
        tmp, temp_dir = self._workspace()
        with tmp:
            run_state.record_chunks(str(temp_dir), ["chunk0001", "chunk0002"])
            plan = run_state.plan(str(temp_dir))

        self.assertEqual(plan["translation_chunk_ids"], [])
        self.assertEqual(plan["record_only_chunk_ids"], [])
        self.assertEqual(plan["unchanged_chunk_ids"], ["chunk0001", "chunk0002"])

    def test_missing_output_needs_translation(self):
        tmp, temp_dir = self._workspace()
        with tmp:
            os.remove(temp_dir / "output_chunk0002.md")
            plan = run_state.plan(str(temp_dir))

        self.assertIn("chunk0002", plan["translation_chunk_ids"])

    def test_blank_output_needs_translation(self):
        # Whitespace-only output has bytes on disk but no usable translation;
        # planning must treat it like a missing output, not record it.
        tmp, temp_dir = self._workspace()
        with tmp:
            self._write(temp_dir / "output_chunk0002.md", "\n   \n\t\n")
            plan = run_state.plan(str(temp_dir))
            reasons = {
                item["chunk_id"]: item["reasons"] for item in plan["chunks"]
            }

        self.assertIn("chunk0002", plan["translation_chunk_ids"])
        self.assertIn("blank_output", reasons["chunk0002"])

    def test_recorded_output_written_empty_is_translated_again(self):
        # SKILL.md re-translates a chunk by having the agent write its output
        # empty rather than delete it.
        tmp, temp_dir = self._workspace()
        with tmp:
            run_state.record_chunks(str(temp_dir), ["chunk0001", "chunk0002"])
            (temp_dir / "output_chunk0001.md").write_bytes(b"")
            plan = run_state.plan(str(temp_dir))
            reasons = {item["chunk_id"]: item["reasons"] for item in plan["chunks"]}

        self.assertEqual(plan["translation_chunk_ids"], ["chunk0001"])
        self.assertIn("empty_output", reasons["chunk0001"])
        self.assertEqual(plan["unchanged_chunk_ids"], ["chunk0002"])

    def test_record_rejects_blank_output(self):
        tmp, temp_dir = self._workspace()
        with tmp:
            self._write(temp_dir / "output_chunk0001.md", "   \n")
            with self.assertRaises(ValueError):
                run_state.record_chunks(str(temp_dir), ["chunk0001"])

    def test_source_hash_change_needs_translation_after_record(self):
        tmp, temp_dir = self._workspace()
        with tmp:
            run_state.record_chunks(str(temp_dir), ["chunk0001", "chunk0002"])
            self._write(temp_dir / "chunk0001.md", "Tai changed.\n")
            plan = run_state.plan(str(temp_dir))

        self.assertIn("chunk0001", plan["translation_chunk_ids"])

    def test_glossary_target_change_needs_translation_for_affected_chunk_only(self):
        tmp, temp_dir = self._workspace()
        with tmp:
            run_state.record_chunks(str(temp_dir), ["chunk0001", "chunk0002"])
            self._write(
                temp_dir / "glossary.json",
                json.dumps(glossary_doc(target="泰"), ensure_ascii=False),
            )
            plan = run_state.plan(str(temp_dir))

        self.assertIn("chunk0001", plan["translation_chunk_ids"])
        self.assertNotIn("chunk0002", plan["translation_chunk_ids"])

    def test_alias_change_on_a_term_whose_target_is_in_the_output_is_unchanged(self):
        tmp, temp_dir = self._workspace()
        with tmp:
            run_state.record_chunks(str(temp_dir), ["chunk0001", "chunk0002"])
            self._write(
                temp_dir / "glossary.json",
                json.dumps(glossary_doc(aliases=["Taig"]), ensure_ascii=False),
            )
            plan = run_state.plan(str(temp_dir))

        self.assertEqual(plan["translation_chunk_ids"], [])
        self.assertEqual(plan["unchanged_chunk_ids"], ["chunk0001", "chunk0002"])

    def test_new_alias_that_hits_chunk_changes_term_selection(self):
        tmp = tempfile.TemporaryDirectory()
        with tmp:
            temp_dir = Path(tmp.name)
            self._write(temp_dir / "input.md", "Taig appears.\n")
            self._write(temp_dir / "chunk0001.md", "Taig appears.\n")
            self._write(temp_dir / "output_chunk0001.md", "泰格出现。\n")
            create_manifest(str(temp_dir), ["chunk0001.md"], str(temp_dir / "input.md"))
            self._write(temp_dir / "glossary.json", json.dumps(glossary_doc(), ensure_ascii=False))
            run_state.record_chunks(str(temp_dir), ["chunk0001"])

            self._write(
                temp_dir / "glossary.json",
                json.dumps(glossary_doc(aliases=["Taig"]), ensure_ascii=False),
            )
            plan = run_state.plan(str(temp_dir))

        self.assertEqual(plan["translation_chunk_ids"], ["chunk0001"])

    def test_output_hash_change_is_record_only(self):
        tmp, temp_dir = self._workspace()
        with tmp:
            run_state.record_chunks(str(temp_dir), ["chunk0001"])
            self._write(temp_dir / "output_chunk0001.md", "手工编辑。\n")
            plan = run_state.plan(str(temp_dir))

        self.assertIn("chunk0001", plan["record_only_chunk_ids"])
        self.assertNotIn("chunk0001", plan["translation_chunk_ids"])

    def test_record_writes_required_fields(self):
        tmp, temp_dir = self._workspace()
        with tmp:
            run_state.record_chunks(str(temp_dir), ["chunk0001"])
            data = run_state.load_run_state(str(temp_dir))
            record = data["chunks"]["chunk0001"]

        self.assertIn("glossary_version_used", record)
        self.assertEqual(record["entity_ids_used"], ["Tai"])
        self.assertEqual(record["local_entity_targets"], {"Tai": "太一"})
        self.assertIn("output_hash", record)


def term(source, target, frequency=1, aliases=None, category="person"):
    return {
        "id": source, "source": source, "target": target, "category": category,
        "aliases": aliases or [], "gender": "unknown", "confidence": "medium",
        "frequency": frequency, "evidence_refs": [], "notes": "",
    }


class TermRetranslationTests(unittest.TestCase):
    """The invariants I1-I9 of handoff.md: only terms that occur in a chunk and
    are new to it or changed their target since the record can queue it. For
    Chinese, Japanese and Korean the output decides; for other languages such a
    term queues the chunk unless the chunk proposed it and it was adopted as is."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.dir = None

    def write(self, name, content):
        (self.dir / name).write_text(content, encoding="utf-8")

    def book(self, chunks, lang="zh"):
        """chunks: {chunk_id: (source, output)}; lang None writes no config.txt."""
        self.dir = Path(tempfile.mkdtemp(dir=self.root))
        names = []
        for chunk_id, (source, output) in chunks.items():
            self.write(f"{chunk_id}.md", source)
            self.write(f"output_{chunk_id}.md", output)
            names.append(f"{chunk_id}.md")
        self.write("input.md", "".join(source for source, _ in chunks.values()))
        if lang is not None:
            self.write("config.txt", f"input_lang=auto\noutput_lang={lang}\n")
        create_manifest(str(self.dir), names, str(self.dir / "input.md"))

    def glossary(self, terms, top_n=0):
        self.write("glossary.json", json.dumps({
            "version": 2, "terms": terms, "high_frequency_top_n": top_n,
            "applied_meta_hashes": {},
        }, ensure_ascii=False))

    def meta(self, chunk_id, new_entities=(), conflicts=()):
        self.write(f"output_{chunk_id}.meta.json", json.dumps({
            "schema_version": 1, "new_entities": list(new_entities),
            "alias_hypotheses": [], "attribute_hypotheses": [],
            "used_term_sources": [], "conflicts": list(conflicts),
        }, ensure_ascii=False))

    def propose(self, chunk_id, *pairs):
        self.meta(chunk_id, new_entities=[
            {"source": s, "target_proposal": t, "category": "person", "evidence": s}
            for s, t in pairs])

    def record(self, *chunk_ids):
        run_state.record_chunks(str(self.dir), list(chunk_ids))

    def legacy(self):
        """Strip the records down to what run_state.py wrote before
        local_entity_targets existed."""
        state = run_state.load_run_state(str(self.dir))
        for record in state["chunks"].values():
            record.pop("local_entity_targets", None)
        run_state.save_run_state(str(self.dir), state)

    def plan(self):
        return {item["chunk_id"]: item for item in run_state.plan(str(self.dir))["chunks"]}

    def assertPlanned(self, chunk_id, action, *reasons):
        item = self.plan()[chunk_id]
        self.assertEqual((item["action"], item["reasons"]), (action, list(reasons)))

    def assertUnchanged(self, chunk_id):
        self.assertPlanned(chunk_id, "unchanged")

    @staticmethod
    def why(code, *ids):
        return {"code": code, "detail": list(ids)}

    def changed(self, *ids):
        return self.why("glossary_term_changed", *ids)

    def mismatch(self, *ids):
        return self.why("glossary_term_mismatch", *ids)

    def matches(self, *ids):
        return self.why("glossary_term_matches_output", *ids)

    def proposed(self, *ids):
        return self.why("glossary_term_proposed_by_chunk", *ids)

    # I1
    def test_terms_absent_from_the_chunk_never_queue_it(self):
        for lang, output in (("zh", "爱丽丝见到了王后。\n"), ("de", "Alice traf die Königin.\n")):
            with self.subTest(lang=lang):
                self.book({"chunk0001": ("Alice met the Queen.\n", output)}, lang)
                self.glossary([term("Alice", "爱丽丝", 5), term("Hatter", "帽匠", 9),
                               term("Duchess", "公爵夫人", 8)], top_n=1)
                self.record("chunk0001")
                # Hatter leaves the top 1 and gets a new target, Duchess gets an
                # alias, a new target and a new category, two new terms come in.
                self.glossary([term("Alice", "爱丽丝", 5), term("Hatter", "疯帽子", 1),
                               term("Duchess", "女公爵", 8, aliases=["Duch"], category="title"),
                               term("Dodo", "渡渡鸟", 20), term("Two", "二", 30)], top_n=2)
                self.assertUnchanged("chunk0001")

    def test_only_a_real_wrap_queues_a_previous_translation(self):
        self.book({'chunk0001': ('# New\nYork is in England.', '# 新\n约克在英国。'),
                   'chunk0002': ('    New\n    York', '    New\n    York'),
                   'chunk0003': ('> Near New\n> York.\n\n- Item', '> 靠近新约克。\n\n- 项目'),
                   'chunk0004': ('    Near New\n    York.', '    靠近新约克。')})
        self.glossary([])
        self.record('chunk0001', 'chunk0002', 'chunk0003', 'chunk0004')
        self.glossary([term('NYC', '纽约', aliases=['New\u00a0York'])])
        self.assertUnchanged('chunk0001')
        self.assertUnchanged('chunk0002')
        self.assertPlanned('chunk0003', 'translate', self.mismatch('NYC'))
        self.assertPlanned('chunk0004', 'translate', self.mismatch('NYC'))

    def test_only_prose_after_a_split_table_queues_and_records_a_wrapped_term(self):
        chunks = {
            'chunk0001': 'City   Town\n----   ----\nACME   New\nYork   City',
            'chunk0002': '       Hold\n       Hold\nACME   New\nYork   City',
            'chunk0003': '\n    New\n    York\n',
            'chunk0004': 'Near New\nYork.',
        }
        self.book({key: (text, text) for key, text in chunks.items()})
        self.glossary([])
        self.record(*chunks)
        self.glossary([term('New York', '纽约')])
        self.assertEqual(run_state.plan(str(self.dir))['translation_chunk_ids'], ['chunk0004'])
        self.record(*chunks)
        records = run_state.load_run_state(str(self.dir))['chunks']
        self.assertEqual([records[key]['local_entity_targets'] for key in chunks],
                         [{}, {}, {}, {'New York': '纽约'}])

    def found(self, chunk_id):
        """Whether the count, the prompt and the plan find New York, added after the translation."""
        self.glossary([])
        self.record(chunk_id)
        self.glossary([term('New York', '纽约')])
        path = self.dir / 'glossary.json'
        glossary.count_frequencies(str(path), str(self.dir))
        table = process_guard.run_script('glossary.py', 'print-terms-for-chunk', str(self.dir), f'{chunk_id}.md')
        return (json.loads(path.read_text(encoding='utf-8'))['terms'][0]['frequency'], 'New York' in table.stdout,
                self.plan()[chunk_id]['action'])

    def test_a_chunk_that_is_not_in_the_manifest_changes_nothing(self):
        text = '~~~\n\n# The Book\n\nNear New\nYork.'
        self.book({'chunk0001': (text, text)})
        self.write('chunk9999.md', '~~~\nNew York')
        self.assertEqual(self.found('chunk0001'), (1, True, 'translate'))

    def test_a_preserved_section_is_no_context_for_the_chunk_after_it(self):
        text = '    Near New\n    York.'
        for before, preserved, expected in (('- Entry', True, (0, False, 'unchanged')),
                                            ('Prose.', True, (0, False, 'unchanged')),
                                            ('- Entry', False, (1, True, 'translate'))):
            with self.subTest(before=before, preserved=preserved):
                self.book({'chunk0001': (before, before), 'chunk0002': (text, text)})
                if preserved:
                    create_manifest(str(self.dir), ['chunk0001.md', 'chunk0002.md'], str(self.dir / 'input.md'),
                                    preservation={'version': 1, 'categories': ['cover'], 'chunks': {
                                        'chunk0001': {'category': 'cover', 'reason': 'original'}}})
                self.assertEqual(self.found('chunk0002'), expected)

    def test_a_missing_chunk_is_no_context_for_the_chunk_after_it(self):
        text = '    Near New\n    York.'
        self.book({'chunk0001': ('- List', '- List'), 'chunk0002': ('End of list.', 'End.'), 'chunk0003': (text, text)})
        for _ in range(2):
            self.assertEqual(self.found('chunk0003'), (0, False, 'unchanged'))
            (self.dir / 'chunk0002.md').unlink(missing_ok=True)
        self.assertPlanned('chunk0002', 'translate', 'manifest_source_hash_changed')

    def test_without_a_glossary_the_plan_does_not_open_a_source_link_for_hashing(self):
        self.book({'chunk0001': ('Text.', 'Text.'), 'chunk0002': ('Other.', 'Other.')})
        source = self.dir / 'chunk0001.md'
        source.unlink()
        source.symlink_to('.')  # Opening the target would raise IsADirectoryError.
        (self.dir / 'output_chunk0001.md').unlink()
        result = process_guard.run_script('run_state.py', 'plan', str(self.dir))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn('symlink', result.stderr)
        plan = json.loads(result.stdout)
        self.assertEqual(plan['invalid_source_chunk_ids'], ['chunk0001'])
        self.assertEqual(plan['translation_chunk_ids'], [])
        self.assertEqual(plan['record_only_chunk_ids'], ['chunk0002'])

    def test_a_source_symlink_needs_repair_even_when_its_target_has_the_recorded_hash(self):
        self.book({'chunk0001': ('Near New York.', 'Near New York.'),
                   'chunk0002': ('Other text.', 'Other text.')})
        self.glossary([])
        self.record('chunk0001', 'chunk0002')
        self.glossary([term('New York', '纽约')])
        before = run_state.plan(str(self.dir))
        self.assertEqual(before['translation_chunk_ids'], ['chunk0001'])

        source = self.dir / 'chunk0001.md'
        target = source.rename(self.dir / 'notes.md')
        source.symlink_to(target.name)

        def run(action):
            result = process_guard.run_script('run_state.py', action, str(self.dir))
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn('chunk0001.md', result.stderr)
            self.assertIn('symlink', result.stderr)
            return json.loads(result.stdout)

        plan = run('plan')
        self.assertEqual([item['action'] for item in plan['chunks']], ['repair', 'unchanged'])
        self.assertEqual(plan['chunks'][0]['reasons'], ['source_not_regular'])
        self.assertEqual(plan['invalid_source_chunk_ids'], ['chunk0001'])
        self.assertEqual(plan['unchanged_chunk_ids'], ['chunk0002'])
        self.assertEqual(plan['translation_chunk_ids'], [])
        self.assertEqual(plan['record_only_chunk_ids'], [])
        status = run('status')
        self.assertEqual((status['invalid_source_chunks'], status['unchanged'],
                          status['translation_needed'], status['record_only_needed']), (1, 1, 0, 0))
        self.assertEqual(run('record-all')['recorded_chunk_ids'], ['chunk0002'])

        source.unlink()
        target.rename(source)
        self.assertEqual(run_state.plan(str(self.dir)), before)

    def test_a_damaged_chunk_is_an_error_only_where_it_is_needed(self):
        text = '    Near New\n    York.'

        def link(path):
            (self.dir / 'notes.md').write_text('- Item', encoding='utf-8')
            path.unlink()
            path.symlink_to('notes.md')

        for damage, message, expected in ((link, 'not a regular file but a symlink', 'repair'),
                                          (lambda path: path.write_bytes(b'\xff'), 'not UTF-8 text', 'translate')):
            with self.subTest(message=message):
                self.book({'chunk0001': ('- List', '- List'), 'chunk0002': (text, text)})
                self.glossary([])
                self.record('chunk0002')
                self.glossary([term('New York', '纽约')])
                damage(self.dir / 'chunk0001.md')
                saved = (self.dir / 'glossary.json').read_bytes()
                for script, action, *args in (
                        ('glossary.py', 'print-terms-for-chunk', 'chunk0002.md'), ('run_state.py', 'plan'),
                        ('run_state.py', 'record', 'chunk0002'), ('glossary.py', 'print-terms-for-chunk', 'chunk0001.md'),
                        ('run_state.py', 'record', 'chunk0001'), ('glossary.py', 'count-frequencies')):
                    result = process_guard.run_script(script, action, str(self.dir), *args)
                    needs_it = 'chunk0001' in ''.join(args) or action == 'count-frequencies'
                    self.assertEqual(result.returncode, int(needs_it), (action, args, result.stderr))
                    self.assertIn(message, result.stderr)
                    self.assertIn('chunk0001.md', result.stderr)
                    self.assertNotIn('Traceback', result.stderr)
                    self.assertNotIn('New York', result.stdout)
                    if action == 'plan':
                        chunks = json.loads(result.stdout)['chunks']
                        self.assertEqual([c['action'] for c in chunks], [expected, 'unchanged'])
                self.assertEqual((self.dir / 'glossary.json').read_bytes(), saved)
                (self.dir / 'chunk0001.md').unlink()

    def test_a_file_not_named_like_a_chunk_stops_nothing(self):
        self.book({'chunk0001': ('New York.', '纽约。')})
        self.glossary([term('New York', '纽约')])
        (self.dir / 'chunk0001 copy.md').write_text('x', encoding='utf-8')
        self.record('chunk0001')
        self.assertUnchanged('chunk0001')
        result = process_guard.run_script('glossary.py', 'print-terms-for-chunk', str(self.dir), 'chunk0001.md')
        self.assertIn('| New York |', result.stdout, result.stderr)

    # I2
    def test_alias_or_category_edits_of_a_term_in_the_chunk_are_not_a_change(self):
        for lang in ("zh", "de"):
            with self.subTest(lang=lang):
                # The output does not even show the target, and the new alias's
                # occurrence was rendered otherwise: neither is looked at.
                self.book({"chunk0001": ("Tai met Taig.\n", "老泰见到了泰格。\n")}, lang)
                self.glossary([term("Tai", "太一")])
                self.record("chunk0001")
                self.glossary([term("Tai", "太一", aliases=["Taig"], category="item")])
                self.assertUnchanged("chunk0001")

    def test_a_new_alias_that_brings_a_term_into_the_chunk_makes_it_new(self):
        self.book({"chunk0001": ("Taig appears.\n", "泰格出现。\n")})
        self.glossary([term("Tai", "太一")])
        self.record("chunk0001")
        self.glossary([term("Tai", "太一", aliases=["Taig"])])
        self.assertPlanned("chunk0001", "translate", self.mismatch("Tai"))
        self.write("output_chunk0001.md", "太一出现。\n")
        self.assertPlanned("chunk0001", "record", self.matches("Tai"),
                           "output_hash_changed_since_record")

        self.book({"chunk0001": ("Taig appears.\n", "Tai erscheint.\n")}, "de")
        self.glossary([term("Tai", "Tai")])
        self.record("chunk0001")
        self.glossary([term("Tai", "Tai", aliases=["Taig"])])
        self.assertPlanned("chunk0001", "translate", self.changed("Tai"))

    # I3
    def test_an_adopted_proposal_with_different_spacing_is_only_recorded(self):
        self.book({"chunk0001": ("In New\nYork.", "In New York.")}, "de")
        self.glossary([])
        self.propose("chunk0001", ("New\u00a0York", "New York"))
        self.record("chunk0001")
        self.glossary([term("New York", "New York")])
        self.assertPlanned("chunk0001", "record", self.proposed("New York"))

    def test_a_term_the_chunk_proposed_and_adopted_as_is_is_only_recorded(self):
        for lang, output, target in (("zh", "「五！」七说。\n", "五"), ("de", "Der Hund bellt.\n", "Hund"),
                                     ("ru", "Кот улыбнулся.\n", "Кот")):
            with self.subTest(lang=lang):
                self.book({"chunk0001": ("The Dog said.\n", output)}, lang)
                self.glossary([])
                self.propose("chunk0001", ("Dog", target))
                self.record("chunk0001")
                self.glossary([term("Dog", target)])
                self.assertPlanned("chunk0001", "record", self.proposed("Dog"))
                self.record("chunk0001")
                self.assertUnchanged("chunk0001")

    def test_a_proposal_adopted_in_another_form_or_changed_later_is_not_exempt(self):
        self.book({"chunk0001": ("The Dog said.\n", "Der Hund sagte.\n")}, "de")
        self.glossary([])
        self.propose("chunk0001", ("Dog", "Hund"))
        self.record("chunk0001")
        self.glossary([term("Dog", "Rüde")])
        self.assertPlanned("chunk0001", "translate", self.changed("Dog"))
        self.glossary([term("Dog", "Hund")])
        self.record("chunk0001")
        self.glossary([term("Dog", "Rüde")])
        self.assertPlanned("chunk0001", "translate", self.changed("Dog"))

    def test_a_queued_chunk_lists_only_the_terms_that_queue_it(self):
        self.book({"chunk0001": ("The Dog met Tai.\n", "狗见到了太一。\n")})
        self.glossary([term("Tai", "太一")])
        self.propose("chunk0001", ("Dog", "狗"))
        self.record("chunk0001")
        self.glossary([term("Tai", "泰伊"), term("Dog", "狗")])
        self.assertPlanned("chunk0001", "translate", self.mismatch("Tai"))

    def test_a_proposal_for_a_term_the_record_already_had_is_not_exempt(self):
        self.book({"chunk0001": ("Tai left.\n", "太一离开了。\n")})
        self.glossary([term("Tai", "太一")])
        self.propose("chunk0001", ("Tai", "泰伊"))
        self.record("chunk0001")
        self.glossary([term("Tai", "泰伊")])
        self.assertPlanned("chunk0001", "translate", self.mismatch("Tai"))

    # I4
    def test_cjk_output_with_the_old_target_is_queued_and_with_the_new_one_recorded(self):
        for lang, old, new in (("zh", "太一", "泰伊"), ("ja", "タイチ", "タイ"), ("ko", "타이치", "타이")):
            with self.subTest(lang=lang):
                self.book({"chunk0001": ("Tai went home.\n", f"{old}。\n"),
                           "chunk0002": ("Tai left.\n", f"{new}。\n"),
                           "chunk0003": ("Tai and Tai.\n", f"{new}{old}。\n")}, lang)
                self.glossary([term("Tai", old)])
                self.record("chunk0001", "chunk0002", "chunk0003")
                self.glossary([term("Tai", new)])
                self.assertPlanned("chunk0001", "translate", self.mismatch("Tai"))
                self.assertPlanned("chunk0002", "record", self.matches("Tai"))
                self.assertPlanned("chunk0003", "translate", self.mismatch("Tai"))

    def test_an_old_rendering_containing_the_new_target_is_found(self):
        # The bilingual chunk0008 of the Alice baseline: the sub-agent wrote
        # 吸蜜鹦鹉 and proposed it in its meta; the merge chose 鹦鹉.
        self.book({"chunk0008": ("The Lory sulked. said the Lory.\n",
                                 "吸蜜鹦鹉生气了。吸蜜鹦鹉说。\n")})
        self.glossary([term("Alice", "爱丽丝")])
        self.propose("chunk0008", ("Lory", "吸蜜鹦鹉"))
        self.record("chunk0008")
        self.glossary([term("Alice", "爱丽丝"), term("Lory", "鹦鹉")])
        self.assertPlanned("chunk0008", "translate", self.mismatch("Lory"))
        self.write("output_chunk0008.md", "鹦鹉生气了。鹦鹉说。\n")
        self.assertPlanned("chunk0008", "record", self.matches("Lory"),
                           "output_hash_changed_since_record")

    def test_a_recorded_target_inside_the_new_one_is_masked(self):
        self.book({"chunk0001": ("The Lory sulked.\n", "吸蜜鹦鹉生气了。\n"),
                   "chunk0002": ("The Lory sulked.\n", "鹦鹉生气了。\n")})
        self.glossary([term("Lory", "鹦鹉")])
        self.record("chunk0001", "chunk0002")
        self.glossary([term("Lory", "吸蜜鹦鹉")])
        self.assertPlanned("chunk0001", "record", self.matches("Lory"))
        self.assertPlanned("chunk0002", "translate", self.mismatch("Lory"))

    def test_only_target_conflicts_in_the_meta_are_old_renderings(self):
        self.book({"chunk0001": ("The Lory sulked.\n", "鹦鹉生气了，吸蜜鹦鹉说。她是雌的。\n")})
        self.glossary([])
        conflict = {"entity_source": "Lory", "field": "target", "injected": "鹦鹉",
                    "observed_better": "吸蜜鹦鹉", "evidence": "the Lory"}
        self.meta("chunk0001", conflicts=[conflict])
        self.record("chunk0001")
        self.glossary([term("Lory", "鹦鹉")])
        self.assertPlanned("chunk0001", "translate", self.mismatch("Lory"))
        self.meta("chunk0001", conflicts=[dict(conflict, field="gender", injected="unknown",
                                               observed_better="雌")])
        self.write("output_chunk0001.md", "鹦鹉生气了。她是雌的。\n")
        self.assertPlanned("chunk0001", "record", self.matches("Lory"),
                           "output_hash_changed_since_record")

    def test_a_single_character_or_blank_target_is_never_found(self):
        for lang, output, target in (("zh", "五接着说。\n", "五"), ("ja", "アと言った。\n", "ア"),
                                     ("ko", "가 말했다.\n", "가"), ("zh", "猫 笑了。\n", " "),
                                     ("zh", "五接着说。\n", " 五 ")):
            with self.subTest(lang=lang, target=target):
                self.book({"chunk0001": ("Five went on.\n", output)}, lang)
                self.glossary([])
                self.record("chunk0001")
                self.glossary([term("Five", target)])
                self.assertPlanned("chunk0001", "translate", self.mismatch("Five"))

    def test_an_empty_old_target_always_counts_as_still_there(self):
        for old in ("", " "):
            with self.subTest(old=old):
                self.book({"chunk0001": ("The Lory sulked.\n", "鹦鹉生气了。\n")})
                self.glossary([term("Lory", old)])
                self.record("chunk0001")
                self.glossary([term("Lory", "鹦鹉")])
                self.assertPlanned("chunk0001", "translate", self.mismatch("Lory"))

    def test_whole_words_are_checked_only_at_ends_that_are_not_cjk(self):
        self.book({"chunk0001": ("Cpp ran.\n", "C++17跑了。\n"),
                   "chunk0002": ("Cpp ran.\n", "用C++写。\n"),
                   "chunk0003": ("The Lory sulked.\n", "鹦鹉A生气了。\n"),
                   "chunk0004": ("The Lory sulked.\n", "吸蜜鹦鹉和鹦鹉A。\n")})
        self.glossary([term("Lory", "鹦鹉")])
        self.record("chunk0004")
        self.glossary([])
        self.record("chunk0001", "chunk0002", "chunk0003")
        self.glossary([term("Cpp", "C++"), term("Lory", "吸蜜鹦鹉")])
        self.assertPlanned("chunk0001", "translate", self.mismatch("Cpp"))
        self.assertPlanned("chunk0002", "record", self.matches("Cpp"))
        self.glossary([term("Cpp", "C++"), term("Lory", "鹦鹉")])
        self.assertPlanned("chunk0003", "record", self.matches("Lory"))
        # The old rendering 鹦鹉 shows only as 鹦鹉A: it is still there.
        self.glossary([term("Cpp", "C++"), term("Lory", "吸蜜鹦鹉")])
        self.assertPlanned("chunk0004", "translate", self.mismatch("Lory"))

    def test_a_single_character_old_target_always_counts_as_still_there(self):
        self.book({"chunk0001": ("Five went on.\n", "鹦鹉说了。\n")})
        self.glossary([term("Five", "五")])
        self.record("chunk0001")
        self.glossary([term("Five", "鹦鹉")])
        self.assertPlanned("chunk0001", "translate", self.mismatch("Five"))

    def test_latin_targets_in_cjk_output(self):
        self.book({"chunk0001": ("Alice ran.\n", "alice跑了。\n"),
                   "chunk0002": ("The Cat ran.\n", "Catherine跑了。\n"),
                   "chunk0003": ("The Cat ran.\n", "Cat跑了。\n"),
                   "chunk0004": ("Ann ran.\n", "Cafe\u0301跑了。\n"),
                   "chunk0005": ("Cpp ran.\n", "C++17跑了。\n"),
                   "chunk0006": ("Cpp ran.\n", "用C++写。\n")})
        self.glossary([])
        self.record(*["chunk000%d" % i for i in range(1, 7)])
        self.glossary([term("Alice", "Alice"), term("Cat", "Cat"), term("Ann", "Caf\u00e9"),
                       term("Cpp", "C++")])
        self.assertPlanned("chunk0001", "translate", self.mismatch("Alice"))
        self.assertPlanned("chunk0002", "translate", self.mismatch("Cat"))
        self.assertPlanned("chunk0003", "record", self.matches("Cat"))
        self.assertPlanned("chunk0004", "record", self.matches("Ann"))
        self.assertPlanned("chunk0005", "translate", self.mismatch("Cpp"))
        self.assertPlanned("chunk0006", "record", self.matches("Cpp"))

    def test_latin_old_renderings_are_found_whatever_their_case(self):
        self.book({"chunk0001": ("The Queen came.\n", "女王来了，QUEEN说。\n"),
                   "chunk0002": ("The Queen came.\n", "女王来了。\n"),
                   "chunk0003": ("The Rabbit came.\n", "White Rabbit来了，white rabbit说。\n"),
                   "chunk0004": ("The Rabbit came.\n", "White Rabbit来了。\n")})
        self.glossary([term("Queen", "Queen"), term("Rabbit", "white rabbit")])
        self.record("chunk0001", "chunk0002", "chunk0003", "chunk0004")
        self.glossary([term("Queen", "女王"), term("Rabbit", "White Rabbit")])
        self.assertPlanned("chunk0001", "translate", self.mismatch("Queen"))
        self.assertPlanned("chunk0002", "record", self.matches("Queen"))
        self.assertPlanned("chunk0003", "translate", self.mismatch("Rabbit"))
        self.assertPlanned("chunk0004", "record", self.matches("Rabbit"))

    def test_old_renderings_are_compared_casefolded(self):
        # Straße and STRASSE fold to the same; a longer known rendering hides
        # an old one in any case.
        self.book({"chunk0001": ("The Street.\n", "街道；STRASSE。\n"),
                   "chunk0002": ("The Queen came.\n", "女王和QUEEN MOTHER来了。\n")})
        self.glossary([term("Street", "Straße"), term("Queen", "Queen"),
                       term("Mother", "Queen Mother")])
        self.record("chunk0001", "chunk0002")
        self.glossary([term("Street", "街道"), term("Queen", "女王"), term("Mother", "Queen Mother")])
        self.assertPlanned("chunk0001", "translate", self.mismatch("Street"))
        self.assertPlanned("chunk0002", "record", self.matches("Queen"))

    def test_the_target_language_is_the_primary_subtag_of_output_lang(self):
        cjk = ("zh", "zh-CN", "zh-Hant-TW", "ZH_tw", "zho", "cmn-Hans", "yue", "wuu", "lzh",
               "ja", "ja-JP", "jpn", "ko", "ko-KR", "KOR")
        other = ("de", "pt-BR", "ru", "vi", "zz", "", None)
        for lang in cjk + other:
            with self.subTest(lang=lang):
                self.book({"chunk0001": ("Tai left.\n", "泰伊离开了。\n")}, lang)
                self.glossary([term("Tai", "太一")])
                self.record("chunk0001")
                self.glossary([term("Tai", "泰伊")])
                expected = self.matches("Tai") if lang in cjk else self.changed("Tai")
                self.assertPlanned("chunk0001", "translate" if lang not in cjk else "record", expected)

    # I5
    def test_other_languages_never_read_the_output(self):
        cases = [("ru", "Человек, который улыбнулся.\n"), ("ru", "Он увидел кота.\n"),
                 ("ru", "Кот улыбнулся.\n"), ("de", "Die Katze lächelte.\n"),
                 (None, "кот\n"), ("pt-BR", "кот\n")]
        for lang, output in cases:
            with self.subTest(lang=lang, output=output):
                self.book({"chunk0001": ("The Cat smiled.\n", output)}, lang)
                self.glossary([term("Smile", "улыбка")])
                self.record("chunk0001")
                self.glossary([term("Smile", "улыбка"), term("Cat", "кот")])
                self.assertPlanned("chunk0001", "translate", self.changed("Cat"))

    # I6
    def test_a_term_translated_by_context_is_queued_once_then_left(self):
        for lang, output, target in (("zh", "两天之后。\n", "二"), ("de", "Zwei Tage später.\n", "zwei")):
            with self.subTest(lang=lang):
                self.book({"chunk0001": ("Two days later.\n", output)}, lang)
                self.glossary([])
                self.record("chunk0001")
                self.glossary([term("Two", target)])
                self.assertEqual(self.plan()["chunk0001"]["action"], "translate")
                # Translated again with the term in its table, the sub-agent
                # keeps its wording; recorded, the chunk stays put.
                self.record("chunk0001")
                for _ in range(2):
                    self.assertUnchanged("chunk0001")

    # I7
    def test_old_records_plan_what_they_can(self):
        chunks = {"chunk0001": ("Alice met Tai.\n", "爱丽丝见到了太一。\n"),
                  "chunk0002": ("Alice met Dodo.\n", "爱丽丝见到了渡渡鸟。\n"),
                  "chunk0003": ("Alice met the Lory.\n", "爱丽丝见到了一只鸟。\n"),
                  "chunk0004": ("Taig met Bill.\n", "太一见到了比尔。\n")}
        base = [term("Alice", "爱丽丝", 3), term("Tai", "太一", 1), term("Hatter", "帽匠", 2)]
        self.book(chunks)
        self.glossary(base, top_n=1)
        self.propose("chunk0002", ("Dodo", "渡渡鸟"))
        self.record(*chunks)
        self.legacy()
        self.glossary(base, top_n=1)
        for chunk_id in chunks:
            self.assertUnchanged(chunk_id)
        # Top-N churn; an alias on Alice, already in the chunks; an alias
        # bringing Tai into chunk0004; a target change of a term in no chunk;
        # Dodo as chunk0002 proposed it; Lory, which chunk0003 does not show.
        self.glossary([term("Alice", "爱丽丝", 3, aliases=["Al"]), term("Tai", "太一", 9, aliases=["Taig"]),
                       term("Hatter", "疯帽子", 2), term("Dodo", "渡渡鸟", 1),
                       term("Lory", "鹦鹉", 1)], top_n=1)
        self.assertUnchanged("chunk0001")
        self.assertPlanned("chunk0002", "record", self.proposed("Dodo"))
        self.assertPlanned("chunk0003", "translate", self.mismatch("Lory"))
        self.assertPlanned("chunk0004", "record", self.matches("Tai"))

    def test_old_records_that_cannot_tell_the_old_target_queue_the_chunk(self):
        many = [f"T{i}" for i in range(11)]
        edits = {
            "a changed target, already in the output": (term("Tai", "泰伊", aliases=["Ty"]), "泰伊走了。\n"),
            "a category not in the glossary": (term("Tai", "太一", aliases=["Ty"], category="new"), "太一走了。\n"),
            "a removed alias": (term("Tai", "太一"), "太一走了。\n"),
            "more than ten aliases": (term("Tai", "太一", aliases=["Ty"] + many), "太一走了。\n"),
        }
        for name, (edited, output) in edits.items():
            with self.subTest(name):
                self.book({"chunk0001": ("Tai went.\n", output)})
                self.glossary([term("Tai", "太一", aliases=["Ty"]), term("Bill", "比尔", category="pet")])
                self.record("chunk0001")
                self.legacy()
                self.glossary([edited, term("Bill", "比尔", category="pet")])
                self.assertPlanned("chunk0001", "translate", self.changed("Tai"))
        # A category the glossary has, and ten aliases, can still be told.
        self.book({"chunk0001": ("Tai went.\n", "老泰走了。\n")})
        self.glossary([term("Tai", "太一", aliases=["Ty"]), term("Bill", "比尔", category="pet")])
        self.record("chunk0001")
        self.legacy()
        self.glossary([term("Tai", "太一", aliases=["Ty"] + many[:9], category="pet"),
                       term("Bill", "比尔")])
        self.assertUnchanged("chunk0001")

    def test_a_term_that_was_only_in_the_top_terms_has_an_unknown_old_target(self):
        self.book({"chunk0001": ("Taig appears.\n", "泰伊出现。\n")})
        self.glossary([term("Tai", "太一", 5)], top_n=1)
        self.record("chunk0001")
        self.glossary([term("Tai", "泰伊", 5, aliases=["Taig"])], top_n=1)
        self.assertPlanned("chunk0001", "translate", self.changed("Tai"))

    # I8
    def test_other_reasons_come_first(self):
        self.book({"chunk0001": ("Tai went home.\n", "太一回家了。\n"),
                   "chunk0002": ("Tai left.\n", "太一离开了。\n")})
        self.glossary([term("Tai", "太一")])
        self.record("chunk0001", "chunk0002")
        self.glossary([term("Tai", "泰伊")])
        self.write("chunk0001.md", "Tai went out.\n")
        self.write("output_chunk0002.md", "")
        self.assertPlanned("chunk0001", "translate", "manifest_source_hash_changed")
        self.assertPlanned("chunk0002", "translate", "empty_output")

    def test_a_changed_output_is_noted_after_the_term_reasons_and_only_when_recording(self):
        self.book({"chunk0001": ("Tai went home.\n", "太一回家了。\n"),
                   "chunk0002": ("Tai left.\n", "太一离开了。\n")})
        self.glossary([term("Tai", "太一")])
        self.record("chunk0001", "chunk0002")
        self.glossary([term("Tai", "泰伊")])
        self.write("output_chunk0001.md", "泰伊回家了。\n")
        self.write("output_chunk0002.md", "太一走了。\n")
        self.assertPlanned("chunk0001", "record", self.matches("Tai"), "output_hash_changed_since_record")
        self.assertPlanned("chunk0002", "translate", self.mismatch("Tai"))

    # I9
    def test_status_and_record_all_follow_the_plan(self):
        self.book({"chunk0001": ("Tai went home.\n", "太一回家了。\n"),
                   "chunk0002": ("Tai left.\n", "泰伊离开了。\n"),
                   "chunk0003": ("Nobody.\n", "没有人。\n")})
        self.glossary([term("Tai", "太一")])
        self.record("chunk0001", "chunk0002", "chunk0003")
        self.glossary([term("Tai", "泰伊")])
        status = run_state.status(str(self.dir))
        self.assertEqual((status["translation_needed"], status["record_only_needed"],
                          status["unchanged"]), (1, 1, 1))
        result = process_guard.run_script("run_state.py", "record-all", str(self.dir))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout)["recorded_chunk_ids"],
                         ["chunk0002", "chunk0003"])
        self.assertPlanned("chunk0001", "translate", self.mismatch("Tai"))
        self.assertUnchanged("chunk0002")


class ChunkIdInputTests(unittest.TestCase):
    def make_temp_dir(self, tmp, with_manifest=True):
        for n in (1, 2):
            Path(tmp, f"chunk000{n}.md").write_text(f"source {n}\n", encoding="utf-8")
            Path(tmp, f"output_chunk000{n}.md").write_text(f"译文 {n}\n", encoding="utf-8")
        if with_manifest:
            Path(tmp, "input.md").write_text("source 1\n\nsource 2\n", encoding="utf-8")
            create_manifest(tmp, ["chunk0001.md", "chunk0002.md"], str(Path(tmp, "input.md")))

    def record(self, tmp, *args, stdin=""):
        return process_guard.run_script("run_state.py", "record", tmp, *args, input=stdin)

    def recorded(self, tmp):
        return sorted(json.loads(Path(tmp, "run_state.json").read_text(encoding="utf-8"))["chunks"])

    def test_reads_chunk_ids_from_standard_input(self):
        for stdin in ("chunk0001\n\nchunk0002 chunk0001\n", '["chunk0001", "chunk0002"]\n',
                      "\ufeffchunk0001\r\nchunk0002\r\n"):
            with self.subTest(stdin=stdin), tempfile.TemporaryDirectory() as tmp:
                self.make_temp_dir(tmp)
                result = self.record(tmp, stdin=stdin)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(json.loads(result.stdout)["recorded_chunk_ids"], ["chunk0001", "chunk0002"])
                self.assertEqual(self.recorded(tmp), ["chunk0001", "chunk0002"])

    def test_rejects_anything_but_chunk_ids(self):
        cases = [((), "chunk0001\n../../etc/passwd\n", "is not a chunk id"),
                 ((), "chunk1\n", "is not a chunk id"),
                 ((), '["chunk0001", 2]', "is not a chunk id"),
                 ((), '["chunk0001"', "not valid JSON"),
                 ((), "\n \n", "no chunk ids given"),
                 (("chunk1",), "", "is not a chunk id"),
                 (("$(touch x)",), "", "is not a chunk id")]
        for args, stdin, needle in cases:
            with self.subTest(args=args, stdin=stdin), tempfile.TemporaryDirectory() as tmp:
                self.make_temp_dir(tmp)
                result = self.record(tmp, *args, stdin=stdin)
                self.assertEqual(result.returncode, 1)
                self.assertIn(needle, result.stderr)
                self.assertFalse(Path(tmp, "run_state.json").exists())

    def test_read_chunk_ids_checks_every_id(self):
        for text in ("chunk0001\nchunk1\n", '["chunk0001", "chunk$(x)"]', "chunk0001 ../chunk0002"):
            with self.subTest(text=text), self.assertRaisesRegex(ValueError, "is not a chunk id"):
                run_state.read_chunk_ids(io.StringIO(text))
        self.assertEqual(run_state.read_chunk_ids(io.StringIO("chunk0002 chunk0001 chunk0002")),
                         ["chunk0002", "chunk0001"])

    def test_arguments_still_work(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.make_temp_dir(tmp)
            result = self.record(tmp, "chunk0002")
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(self.recorded(tmp), ["chunk0002"])

    def test_plan_without_manifest_checks_chunk_file_names(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.make_temp_dir(tmp, with_manifest=False)
            ids = [item["chunk_id"] for item in run_state.plan(tmp)["chunks"]]
            self.assertEqual(ids, ["chunk0001", "chunk0002"])
            Path(tmp, "chunk$(touch x).md").write_text("x", encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "unexpected file"):
                run_state.plan(tmp)


if __name__ == "__main__":
    unittest.main()
