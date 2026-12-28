# CLAUDE.md

## Project

translate-book is an Agent Skill for Claude Code, Codex, Cursor, OpenClaw, and other Agent Skills–compatible agents that translates [books and documents](docs/guide.md#input-formats) into any language using parallel subagents. Published on ClawHub as `translate-book` and on GitHub as `deusyu/translate-book`.

## Frontend changes

Before creating or changing any frontend page, reader template, generated HTML,
navigation, or export styling, read [DESIGN.md](DESIGN.md) and follow the
[translate-book-design skill](.agents/skills/translate-book-design/SKILL.md).
Use the shared tokens. Render fresh pages, run the skill's screenshot checks
and inspect the images for alignment, whitespace, hierarchy and mobile fit.
Fix defects and repeat before reporting completion. Include any new page in
the checks. This development workflow is separate from translating a book.

## Structure

- `SKILL.md` — Skill definition, the orchestration logic that the host agent follows
- `.claude-plugin/marketplace.json` — Plugin-marketplace manifest for Claude Code / GitHub Copilot CLI / Cursor (single plugin, source `./`)
- `scripts/convert.py` — Books and documents (including MOBI and AZW3) → Markdown chunks via Calibre HTMLZ. Markdown input skips Calibre. Only PDF, DOCX, EPUB and Markdown support section preservation.
- `scripts/manifest.py` — SHA-256 chunk tracking and merge validation
- `scripts/sections.py` — EPUB section detection and shared Markdown boundary checks. Keep decisions in the manifest so preserved originals never enter translation or glossary work.
- `scripts/docx_sections.py` and `scripts/docx_input.py` — Recognize Word styles and page breaks, then mark selected ranges in a temporary DOCX before Calibre conversion.
- `scripts/markdown_sections.py` — Identify sections in imported Markdown without invoking Calibre or Pandoc. Share heading and entry checks with PDF selection.
- `scripts/pdf_sections.py` — Read Calibre's PDF headings and page anchors before Pandoc drops them. Check parser Markdown for chapter boundaries lost during extraction.
- `scripts/glossary.py` — Term-consistency glossary; per-chunk term tables injected into sub-agent prompts
- `scripts/chunk_context.py` — Read-only previous/next chunk excerpts injected into sub-agent prompts
- `scripts/meta.py` — Per-chunk sub-agent observation file schema
- `scripts/merge_meta.py` — Batch-boundary merge of sub-agent observations into the canonical glossary
- `scripts/run_state.py` — Selective re-translation planner and run_state.json recorder
- `scripts/figure_text.py` — Text inside figures: lists images awaiting recognition, validates the recognition sidecars, injects their text into chunks so it is translated with the body
- `scripts/comic.py`, `comic_input.py`, `comic_layout.py`, `comic_reader.py` — Import images or CBZ, validate per-page dialogue and build the standalone comic reader from `comic.html`, `comic.css` and `comic.js`. Keep the original bytes and each occurrence in reading order.
- `scripts/bilingual.py` — Paragraph markers (`<!-- tb:NNNN.KKK -->`) that `convert.py --bilingual` puts between the top-level blocks of chunks and records in `<temp_dir>/bilingual.json`, and pairing source and translation by them
- `scripts/merge_and_build.py` — Merge translated chunks → HTML/DOCX/EPUB/PDF; also `book_bilingual.html` when the temp dir has `bilingual.json`; without it the merge removes nothing from the chunks
- `scripts/calibre_html_publish.py` — Calibre format conversion wrapper
- `scripts/calibre_runner.py` — Finds Calibre's `ebook-convert`; runs programs in a session of their own and ends the whole process group when the call ends, except when a signal lands in the few instructions right after an unexpected error
- `scripts/design_tokens.py`, `scripts/reader.css` — Build-time tokens and shared offline reader styles
- `scripts/template.html`, `scripts/template_ebook.html` — HTML templates; the bilingual page's template is `template.html` with the styles `merge_and_build.py` adds when it builds the page

## Prerequisites

- **macOS or Linux.** Native Windows is not supported: every script in `scripts/` that has a
  command line, and `tests/process_guard.py`, stops at once with a message that points to WSL
  (Windows Subsystem for Linux). `tests/test_platform.py` and `tests/test_process_guard.py`
  check this.
- **Python 3.9+** — the oldest version CI runs, as the `/usr/bin/python3` of macOS (3.9.6,
  from Xcode's Command Line Tools). CI has four jobs: Linux with Python 3.12; Linux with
  Python 3.15, python-markdown and beautifulsoup4; macOS with Python 3.15; macOS with that
  system Python.
- **Unit tests need nothing else.** Every third-party import in `scripts/` is guarded
  (`try/except ImportError` or function-local), so the suite runs on a bare stdlib.
  Tests that need Pandoc or zsh skip without them; every CI job has both and sets
  `TRANSLATE_BOOK_REQUIRED_TOOLS="pandoc zsh"`, which makes those tests fail instead. The job
  that installs python-markdown and beautifulsoup4 adds `python-markdown beautifulsoup4` to that
  list, so their tests fail instead of skipping too.
- **The full pipeline additionally needs** Calibre (`ebook-convert`) and Pandoc binaries,
  plus the `beautifulsoup4` and `markdown` packages. Missing pieces degrade
  individual output formats rather than failing the run: without Calibre, the DOCX, EPUB and
  PDF that have to be made are SKIPPED and `merge_and_build.py` exits 0. A format that Calibre
  is installed for but cannot make is FAILED, and `merge_and_build.py` exits 3 once it has
  built the rest.

## Testing changes

Unit tests (what CI runs — fast, no setup):

```bash
python3 -m unittest discover -s tests -p 'test_*.py' -v
python3 -m compileall scripts tests
```

Then test with a small PDF to verify the full pipeline:

```bash
python3 scripts/convert.py /path/to/small.pdf --olang zh
# then run translation via the skill
python3 scripts/merge_and_build.py --temp-dir <name>_temp --title "test"
```

Verify: all output_chunk*.md files exist, manifest validation passes, output formats generate.

## Conventions

- Only `chunk*.md` naming — no `page*` legacy support
- Pipeline output artifacts use the canonical names `book.html`, `book_doc.html`, `book.docx`, `book.epub`, `book.pdf`, and `book_bilingual.html` for a bilingual build. Internal scripts and skip/cache logic depend on these names; if title-based filenames are added later they must be optional aliases/copies, not silent replacements
- `--delete-outputs` deletes only the files a build recorded in `build_outputs.json` (size and SHA-256), and only while they are unchanged; it never deletes by name. Code that writes an output or copy must call `merge_and_build._record_outputs` once the write has succeeded, and not for a file a step skipped; `--delete-outputs` leaves every file that is not recorded
- SKILL.md frontmatter must stay single-line per field (OpenClaw parser requirement)
- Script paths in SKILL.md use `"{baseDir}"` (quoted) not hardcoded paths
- SKILL.md commands hold only fixed text and the placeholders `"{baseDir}"`, `<temp_dir>` and `<NNNN>`; book paths, titles and other external text reach the scripts through files (the Step 2 request file, fixed files in the temp dir). `tests/test_packaging.py` fails on any other command shape and on Markdown outside the plain subset it reads. Fences open with ```` ```bash ````, each line a command, or ```` ```json ````, one object whose fields are in `JSON_FIELDS` and whose strings are in `JSON_STRINGS` or hold no shell syntax; inline code with a space is a command unless it is listed in `PROSE_SPANS`
- Every test module's first statement is `import process_guard` (`tests/process_guard.py`): from then on a test can start a process only through its runners (`run_skill_command`, `run_script`, `run_tool`, `library_processes`), which give the process its own `HOME`, `TMPDIR` and working directory under a temporary root; any other way that Python code or an audit event can take fails the test, and the guard's docstring lists what it cannot see, such as code that turns it off on purpose. `tests/test_process_guard.py` checks this. A test that runs Pandoc or zsh asks for it with `process_guard.needs()` or `process_guard.installed()`, so that it fails instead of skipping where `TRANSLATE_BOOK_REQUIRED_TOOLS` names the tool
- SKILL.md defines `{baseDir}` right under its title (the directory containing SKILL.md); only OpenClaw substitutes it, other hosts rely on that definition
- When the host cannot spawn sub-agents, SKILL.md tells the user and stops; it never falls back to translating chunks sequentially in the main context
- `.claude-plugin/marketplace.json` has no `version` field, so hosts use the commit SHA as the version and releases need no manifest bump
- The host tables in `docs/guide*.md` mark an agent "Verified" only after it passes the minimal test in the guide’s compatibility section
- Subagent instructions in SKILL.md must be platform-neutral (work on Codex, Claude Code, OpenClaw)
- Checked-in baseline inputs live under `tests/baselines/<book-id>/`; generated full-pipeline outputs live under `tests/.artifacts/`
- `scripts/` and `tests/` must run on Python 3.9: no syntax or standard-library API added after it, such as `match`, `X | Y` types, `zip(strict=True)`, `tomllib`, `contextlib.chdir` or `TestCase.enterContext` (`tests/compat.py` stands in for the last two). The CI job "macOS, system Python" runs everything on the `/usr/bin/python3` of macOS (3.9.6)
- Keep the README versions linked at the top of `README.md` in sync. The detailed guides are `docs/guide.md`, `docs/guide.zh-CN.md` and `docs/guide.ja.md`.
- The package published to ClawHub contains only `SKILL.md`, `LICENSE` and `scripts/`; new docs, assets and tests must also be added to `.clawhubignore`
- Releases follow `.claude/commands/release.md`; agents that cannot run it as a slash command (Codex, Cursor, OpenClaw) read the file directly and follow it, replacing `$1` with the version number

## Do not

- Do not reintroduce `page*` file support — it was intentionally removed
- Do not hardcode `~/.claude/skills/` paths in SKILL.md — use `{baseDir}`
- Do not put platform-specific tool names (Agent, sessions_spawn) in `allowed-tools` as the only option — keep the whitelist cross-platform
- Do not add mtime-based incremental rebuild for HTML/format generation — the current skip logic is intentionally simple (existence check). Metadata/template changes require manual cleanup. This is documented in the README.
