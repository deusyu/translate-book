# Rainman Translate Book · Technical guide

[← README](../README.md) · **English** · [简体中文](guide.zh-CN.md) · [日本語](guide.ja.md)

- [How it works](#overview) · [Features](#features) · [Input formats](#input-formats) · [Requirements](#requirements) · [Installation](#install)
- [Translating a book](#usage) · [Comics](#comics) · [Keeping sections in the original language](#sections) · [Outputs](#outputs) · [Compatibility](#compatibility) · [Testing](#testing)
- [Pipeline](#pipeline) · [Project structure](#structure) · [Troubleshooting](#troubleshooting) · [Roadmap](#roadmap)

<a id="overview"></a>

## How It Works

```
Input (e-book, document, plain text or Markdown)
  │
  ▼
Calibre ebook-convert → HTMLZ → HTML → Markdown
  (Markdown input skips Calibre, including files extracted from a PDF)
  │
  ▼
Split into chunks (chunk0001.md, chunk0002.md, ...)
  │  manifest.json tracks chunk hashes and sections copied locally
  ▼
Parallel subagents (up to 8 concurrent by default)
  │  each subagent: read 1 chunk → translate → write output_chunk*.md
  │  batched to respect API rate limits
  ▼
Validate (manifest hash check, 1:1 source↔output match)
  │
  ▼
Merge → Pandoc → HTML (with TOC) → Calibre → DOCX / EPUB / PDF
```

Each chunk goes to a separate subagent with a fresh context window. This limits the amount of text each subagent must handle and reduces the risk of truncated output.

<a id="features"></a>

## Feature details

- **Parallel subagents** — up to 8 translators per batch by default, each with its own context. The host may impose a lower limit.
- **Resume and retranslate selectively** — progress is saved per chunk. After a glossary change, the records in `run_state.json` help identify which chunks to translate again.
- **Context from nearby paragraphs** — subagents can read short, read-only excerpts from adjacent chunks to work out who or what a pronoun or name refers to.
- **Manifest validation** — SHA-256 hash tracking prevents stale or corrupt outputs from being merged
- **Multi-format output** — HTML (with floating TOC), DOCX, EPUB, PDF
- **Optional output controls** — explicit EPUB cover, custom temp root, and user-facing export aliases
- **Bilingual page (optional)** — request a bilingual edition on the first run to get `book_bilingual.html` with each paragraph alongside its translation.
- **[Text inside figures](#figure-text)** — ask for a list of original labels and translations below each figure. The image stays intact.
- **Shell commands** — the skill passes file paths, titles and other book text to the scripts through files, keeping that text out of the commands.
- **Multi-language** — any language code, e.g. zh, en, ja, ko, fr, de, es, it (Italian), or one with a region such as zh-TW or pt-BR

<a id="input-formats"></a>

## Input formats

All formats below support full translation and [bilingual HTML](#outputs). Only EPUB, PDF, DOCX and Markdown support [keeping selected sections in the original language](#sections).

| Source | File extensions |
|---|---|
| Kindle and Mobipocket | `.mobi`, `.azw`, `.azw3`, `.prc` (Mobipocket books only) |
| Other e-books | `.epub`, `.kepub`, `.fb2`, `.fbz`, `.lit`, `.lrf` |
| Documents | `.pdf`, `.docx`, `.odt`, `.rtf` |
| Plain text | `.txt` (UTF-8) |
| Markdown | `.md`, `.markdown` |

Use DRM-free files. KFX is unsupported. Markdown imports directly. Other formats use Calibre and Pandoc, so your installed version of Calibre must be able to read the file. For PDFs with complex formulas or tables, you can instead use a [layout-aware PDF parser](#convert).

For illustrated RTF files, save the original document as DOCX and import that copy if possible. Even when an RTF import succeeds, Calibre can omit images or replace them with a placeholder saying WMF is unsupported. Check the illustrations against the original before translating.

If you need a navigable table of contents, check the headings in `input.md` before translating. Some older MOBI books retain the printed contents page but lose chapter heading levels during conversion.

> Translate `book.mobi` into Chinese and include a bilingual HTML page.

<a id="comics"></a>

## Translate a comic or manga

> Use translate-book to translate the comic in `chapter-1.cbz` into English.

Use a single JPEG, PNG or WebP, a folder of pages or a CBZ archive. Supply upright still images with any EXIF rotation already applied. Folder and archive entries sort by path in natural order, so `2.png` precedes `10.png`.

Install Pillow for Python 3.9+ (`python3 -m pip install Pillow`). Your subagents must be able to view local images directly. They read each page in context without OCR and flag illegible text. [The comic workflow](../SKILL.md#comics) uses `comic.py` independently of the [figure preview](#figure-text). It runs without calling Calibre or Pandoc.

Open `book.html` in the exported folder, for example `chapter-1_comic_translated/`. Keep the folder together with any images. Comics export to HTML only.

With JavaScript enabled, the reader opens in **Tap to read** mode. Tap a bubble to translate it in place. Tap again to restore the original. For small lettering, choose the magnifier (**Enlarge line**) in the bottom bar to zoom in on the bubble and surrounding artwork. If the translation cannot fit safely, it appears temporarily over the source. Use the left and right arrow keys to step through lines or turn the page at either end.

Choose **In image** to show all translations that fit on clear, flat backgrounds at once, or **Original** to see the untouched page. Chinese, Japanese and Korean translations support vertical lettering. The list pairs each line with its translation. For lines without a known position, the translation appears only in the list.

<a id="requirements"></a>

## Prerequisites

- **macOS or Linux** — native Windows is not supported, and the scripts stop as soon as they start there. On Windows, run your agent inside [WSL](https://learn.microsoft.com/windows/wsl/) (Windows Subsystem for Linux)
- **Agent runtime** — any agent that supports Agent Skills and can launch sub-agents from a skill (see [Compatibility](#compatibility))
- **Calibre** — `ebook-convert` command must be available ([download](https://calibre-ebook.com/))
- **Pandoc** — for HTML↔Markdown conversion ([download](https://pandoc.org/))
- **Python 3.9+** (the `/usr/bin/python3` that comes with Xcode's Command Line Tools on macOS, 3.9.6, works) with:
  - `beautifulsoup4` — optional, for better TOC generation (`pip install beautifulsoup4`)
- **A layout-aware PDF parser** — optional for extracting Markdown from PDFs with complex tables, formulas or scans. See [Step 1](#convert) for supported parsers.

Use trusted installations of Pandoc, Calibre and any PDF parsers. The scripts skip
empty and relative entries in `PATH` and the current directory. To select a particular
Pandoc, set `PYPANDOC_PANDOC` to an absolute path or a command name on that search path.
With this setting, the scripts only use the specified Pandoc. If the version check
or conversion fails, the build stops before a fallback renderer can cache a page
with missing formatting. Correct the setting and rerun the build.
Without this setting the scripts search `PATH`, then check for a bundled copy in pypandoc.
If the build cannot generate HTML with Pandoc and the search skipped another copy,
the build shows its path and stops before a fallback renderer can drop formulas.
If you trust that copy, set `PYPANDOC_PANDOC` to its path and rerun the build.
A broken command or failed version check makes the bilingual page fail. Only a missing
installation lets the build skip the page when it has chunks to process.

Pandoc reads Calibre HTML from standard input with [`--sandbox`](https://pandoc.org/MANUAL.html#option--sandbox).
Use a version that supports this option. The sandbox applies only to this conversion.
When you export a reading folder, the build warns about HTML pages that load remote media,
frames, stylesheets or scripts. Opening those pages can contact external sites.
The check reads HTML and CSS. It does not see requests made by scripts or by linked files.

Conversion tools inherit only selected environment variables. PDF parsers may download
models. They get `HF_HUB_DISABLE_IMPLICIT_TOKEN=1` by default so Hugging Face Hub
avoids sending a cached token with public downloads. A nonempty user setting takes
precedence. The scripts also preserve `HF_HUB_OFFLINE`, `HF_HUB_DISABLE_TELEMETRY`
and `DO_NOT_TRACK`. For a model that needs credentials, you can run the parser
separately and import its Markdown output.

Pandoc has 10 seconds to report its version and 10 minutes per conversion.
Optional PDF parsers have one hour including model downloads.
Each diagnostic stream retains its last 64 KiB. Pandoc output read into memory
(JSON, Markdown or bilingual HTML) fails above 512 MiB to avoid saving an incomplete book.

## Quick Start

Choose one installation method. The skill requires a host that can launch subagents. Check the [compatibility table](#compatibility) for test results.

<a id="install"></a>

### 1. Install the skill

#### Install with the Skills CLI or Git

```bash
npx skills add deusyu/translate-book
```

The command asks which agents to install the skill for. To install it globally for one agent, pass `-a <agent> -g`, for example `npx skills add deusyu/translate-book -a cursor -g`:

| `-a` | Installed to |
|------|--------------|
| `claude-code` | `~/.claude/skills/translate-book` |
| `codex`, `cursor`, `gemini-cli`, `opencode`, `github-copilot` | `~/.agents/skills/translate-book` (shared) |
| `antigravity` | `~/.gemini/config/skills/translate-book` |
| `openclaw` | `~/.openclaw/skills/translate-book` |

Or install it manually:

```bash
mkdir -p ~/.agents/skills
git clone https://github.com/deusyu/translate-book.git ~/.agents/skills/translate-book
```

Codex, Cursor, Gemini CLI, OpenCode, and GitHub Copilot read `~/.agents/skills/`. For Claude Code, clone into `~/.claude/skills/translate-book` instead. Restart the agent if the newly installed skill does not appear.

#### Plugin marketplace (Claude Code, GitHub Copilot CLI)

In Claude Code:

```text
/plugin marketplace add deusyu/translate-book
/plugin install translate-book@translate-book
```

In GitHub Copilot CLI:

```bash
copilot plugin marketplace add deusyu/translate-book
copilot plugin install translate-book@translate-book
```

Install the skill either as a plugin or into a skills directory, not both: an agent that finds both copies loads both. In Claude Code, the plugin's skill is invoked as `/translate-book:translate-book`.

#### OpenClaw

```bash
openclaw skills install @deusyu/translate-book
```

<a id="usage"></a>

### 2. Translate a book

#### Codex

In the Codex CLI or IDE extension, enter:

```text
$translate-book Translate /path/to/book.pdf into Chinese.
```

Codex can also select the skill automatically when your request matches its description.

#### Other agents

Ask the agent:

```text
translate /path/to/book.pdf to Chinese
```

In Claude Code and Cursor, you can also use the slash command:

```text
/translate-book translate /path/to/book.pdf to Japanese
```

In OpenCode, mention `@translate-book` in the request.

On a host that can launch subagents, the skill coordinates conversion, splitting, parallel translation, validation and export. See [Compatibility](#compatibility) for the hosts tested so far.

<a id="figure-text"></a>

#### Translate text inside figures

> Translate `manual.epub` into Chinese. Include the text inside diagrams, charts and screenshots.

By default, the skill translates captions and alt text without calling a vision model. When you explicitly request [figure text](https://github.com/deusyu/translate-book/issues/66), the agent first reports how many distinct images need recognition. Each can cost an extra model call. The skill reads SVG text locally and reuses saved transcriptions for identical images. It skips preserved sections. On resume, existing labels stay in place even if you don’t request another recognition pass.

The agent tries one local image before processing the rest in batches. If subagents cannot read images, translation continues with the available SVG text and saved transcriptions. The agent reports skipped images, including small or unreadable ones. Figure text requires Pandoc. Without it, the agent skips new recognition. A book that already has figure text needs Pandoc to rebuild.

Each label uses the same glossary as the surrounding text. Under the original image, `book.html` shows the source and translation together, for example **Load balancer → 负载均衡器**. Expand long lists to see all labels. The ebook and print versions show the complete list. Recognition leaves the extracted image files untouched. Calibre can re-encode images when importing a book or exporting DOCX, EPUB or PDF, so the embedded bytes can differ.

**Show translations on the image (experimental).** Asking to translate figure text gives you the table below each image. To place translations over the original labels, ask explicitly.

> Translate `manual.epub` into Chinese. Put the translated labels back on the diagrams and show me a preview first.

The agent runs `python3 scripts/figure_text.py plan book_temp --overlay` before translation. The vision model reports label positions while it reads each image. For images already transcribed without positions, it adds only the positions. The agent saves them in `boxes` alongside the original labels. Pillow checks the background and margins locally. The reader places translations on the image only where the model’s coordinates pass these checks. Without Pillow, the reader shows the original image and the table. Check alignment against the original.

After translation, run `python3 scripts/merge_and_build.py --temp-dir book_temp --figure-preview`. Open `figure_preview.html` to see the first three distinct local images with translated labels, or fewer if the book has fewer. To apply the overlay to the whole book, run `python3 scripts/merge_and_build.py --temp-dir book_temp --figure-overlay`. If you ask for an automatic full run, the agent proceeds without pausing for review.

In `book.html` and `book_bilingual.html`, you can switch to the original, zoom in and save the image. Select “Partial translation” to see incomplete overlays. Each page embeds up to 16 MiB of original images for offline downloads. Use “Open original” to save larger files. Keep the adjacent `images/` directory. Print, browsers without JavaScript, DOCX, EPUB and PDF keep the original image and the table. If you change positions or overlay options, [rebuild with `--delete-outputs`](#build).

<a id="sections"></a>

#### Keep parts of a PDF, EPUB, DOCX or Markdown book in the original language

> Translate `book.docx` into Chinese. Keep the cover, title page, copyright page and index in English. Translate the preface too. Show me the selection first.

Full translation remains the default. Ask for specific sections or keep the book information (cover, title page and publication notices). The preview reports how many chunks will be translated, which will be copied locally, and any categories without a reliable match. Unrecognized text stays in the translation queue. A printed contents page and an index may retain the original page numbers. The reader's navigation is rebuilt from the final headings.

Preserved chunks stay in order, with their extracted images. They bypass translation, glossary sampling, neighboring excerpts and figure recognition. The bilingual page shows shared originals once where links and footnotes allow it. Conversion can reflow the layout or omit pages. A separate cover image for EPUB export still uses the cover option.

**EPUB.** Full and selective conversions both extract marked title pages and half titles, including single paragraphs. By default their text is translated. Select `titlepage` to keep it in the original language. A mixed page can still have a clearly marked inner section, such as a copyright notice, that can be preserved separately.

For an unmarked printed contents page, look for a heading such as “Contents”, “目录”, “目錄” or “目次” followed only by chapter links to at least three distinct later targets. Labels such as “Chapter I”, “第一章” and “第2章” work. Sections containing footnote definitions stay in the translation queue. If the extracted HTML has duplicate attributes or unclosed or mismatched tags, selection stops. Full translation can still use Pandoc’s tolerant reader.

**DOCX.** The converter reads Word paragraph styles (including inherited styles), outline levels, page breaks and section breaks. You cannot select by page number. For Strict Open XML files, first save a copy as a standard Word document (.docx). Selective conversion keeps the opening image in the document even if no section matches.

| Section | What the converter looks for in Word |
|---|---|
| Cover (`cover`) | One image alone at the start, followed by an explicit page break or a section starting on a new page |
| Title page (`titlepage`) | An opening `Title` and any consecutive `Subtitle`, `Author` or `Date` paragraphs on the same page |
| Contents (`contents`) and index (`index`) | Consecutive entries styled `TOC 1`–`TOC 9` or `Index 1`–`Index 9`, including styled entries in a Word contents control |
| Preface (`preface`), acknowledgments (`acknowledgments`) and copyright (`copyright`) | An English or Chinese top-level heading such as “Foreword” or “致谢” followed by text. The next top-level heading, a section starting on a new page or the first styled contents, index or copyright entry can mark the end. A copyright page can also end at a page break. Paragraphs styled `Copyright` qualify on their own. |

Word’s Next Page, Odd Page and Even Page section breaks start a new page. Continuous and Next Column breaks do not. If ordinary text follows a manual page break in a preface or acknowledgments, the preview warns you and the whole section stays in the translation queue. Acknowledgments after a body chapter can run to the end of the document.

Word’s automatic table of contents and index retain only their saved, visible entries. The converter does not refresh fields. To pick up changes, update the fields in Word and save the document first. Plain text that just says “Preface” or “Index” is insufficient. Check the preview for any sections that are still queued for translation.

**Markdown (`.md` or `.markdown`).** Selection works on the imported text. The original file stays unchanged. As with a full translation, the importer reads YAML front matter as metadata, removes it from the body and rewrites local image paths. Selection itself needs neither Calibre nor Pandoc.

> Translate `book.md` into Chinese. Keep the cover, title page, contents and preface in English. Show me the selection first.

- For a cover, start with a standalone image such as `![Cover](cover.jpg)`. The importer must be able to copy it locally. Use “Cover” or “封面” as the alt text or filename stem. An opening H1 that matches the YAML `title` preserves the heading alone. To include credits, put them under “Title Page” or “扉页” before the next heading of the same level.
- Start English or Chinese headings at the left margin after a blank line. Use leading `#` marks or an underline of `=` or `-`. A single H1 book title can be followed by H2 sections. A preface, foreword or copyright notice needs a following heading at the same level. Acknowledgments and an index after the body can run to the end.
- Use at least three distinct contents entries. Use plain list items or lines ending in page numbers, or link every entry to a different later heading with a unique, explicit ID. For example, `[Chapter 1](#chapter1)` points to `## Chapter 1 {#chapter1}`. Keep the IDs and link targets unchanged when translating. Index entries need page numbers or links to headings.
- In a printed contents list or index, separate the page number from the label with a comma and a space, a tab, an ellipsis or a row of dots, as in `River, 12` or `Opening ... 3`. A space or a single period alone does not mark a page number. This keeps numbers such as `Chapter 3` and `3.2` from being mistaken for page references.
- Headings inside code, display math, quotes, HTML blocks or indented text do not start sections. Check the preview for uncertain boundaries and sections with footnote definitions, which stay in the translation queue.

To preview the same selection manually, run the converter from the repository root.

```bash
python3 scripts/convert.py book.md --olang zh --preserve-sections cover titlepage contents preface
```

**PDF.** By default, the converter uses headings or page-start anchors that survive Calibre’s HTMLZ conversion to identify short sections in English or Chinese. Check the preview. Text with uncertain boundaries stays in the translation queue. You cannot select physical page numbers or retain the original layout. Keeping a printed contents page does not copy PDF bookmarks. Reader navigation depends on which headings survive extraction.

An opening image must stand alone and have `Cover` or `封面` as its alt text. If the alt text is empty, the image must occupy a separate page followed by a recognized title page. A title page needs a heading such as `Title Page` or `扉页` followed by credits, or a book title and any author credit that match the PDF metadata. The filename alone is insufficient.

Check the preview before translating. On the first run and on resume, each preserved range shows its chunk IDs, a character count and short excerpts from both ends. The count uses the displayed text after whitespace cleanup. An image on its own appears as `[image]`. The excerpts contain source text and appear in the console log.

- A copyright page can keep paired edition or reprint dates, text and illustration credits (including ©), catalog entries and publisher website notices. A year must follow “Reprinted”, and a “Names” or “Title” field must fit the catalog record. A keyword alone can’t turn prose into a credit.
- When the title matches the metadata, a short byline such as “a novel by rowan lee.” or “A novel by 林一.” can stay on the title page. A dedication such as “For my parents.” sends the whole range to translation.
- Check for headings that lost their formatting. “Preface writers” in a sentence can stay in the original. “Foreword by A. Lee.”, “A Note on the Text”, an appendix or a standalone “序” can signal another section. The converter also checks after ellipses and looks for numbered chapters after colons and semicolons. If it detects a boundary, it queues the whole range. A short signature without punctuation can have the same effect.
- A long preface can still stop at a page break. If the last sentence appears unfinished, the converter queues the entire candidate so that a single sentence does not switch languages halfway through.
- PDF contents and indexes also accept spaced dot leaders such as `Winter . . . . 5`. The heading and entries must still be identifiable. One trailing page number on its own line is ignored when comparing a title page with the metadata. The extracted numbers remain in the book.

```bash
python3 scripts/convert.py guide.pdf --olang zh --preserve-sections cover titlepage contents preface
```

If Calibre extracts no readable text, selective conversion stops and suggests OCR. For image-only scans, use OCR first or choose a parser that can extract text. With `--request`, set `parser` to `mineru`, `marker` or `docling` alongside `preserve_sections`. The Markdown rules above apply to the result. Save this example as `translate-book-request.json` and run `python3 scripts/convert.py --request translate-book-request.json`.

```json
{
  "input": "guide.pdf",
  "target_lang": "zh",
  "temp_root": "marker-work",
  "parser": "marker",
  "preserve_sections": ["cover", "titlepage", "contents", "preface"]
}
```

<a id="outputs"></a>

### 3. Find your outputs

For reading or sharing, use the folder the agent reports. By default the skill creates `{book_name}_translated/` next to `{book_name}_temp/`. Later exports add `-2`, `-3`, and so on to keep earlier editions intact. To keep everything in the working directory, ask the agent to skip the separate folder.

The folder contains the HTML reader and the local files its pages use, including images, `srcset` variants and embedded PDFs. These files keep their relative paths. The bilingual page, DOCX, EPUB and PDF are included only if marked `OK` in this build. Share the whole folder so the images still load. The preview (`figure_preview.html`) and `book_doc.html` stay in the working directory.

`build_outputs.json` records the reading copies. Its `assets` field lists the relative path, size and SHA-256 hash of each local media file. Use `--delete-outputs` only on the working directory. The script rejects a reading folder and leaves its contents intact.

**Reading by chapter.** Both HTML readers open in continuous mode. When the outline has multiple chapter headings at the same level, choose **Chapters** at the top of the page or in the contents panel. Turn pages at either end of a chapter, or select a subsection in the contents to open its chapter. Both languages move together in the bilingual reader. Each reader still uses one HTML file.

If the browser allows local storage, it remembers your mode and place for each file. Missing or inconsistent headings can affect chapter detection. Switch to **Continuous** to search the entire book. Printing and reading without JavaScript always show the full text.

The table lists the working files in `{book_name}_temp/`. The converter removes the extension and replaces spaces and most punctuation with underscores. For example, `《三体》（刘慈欣）.epub` gives `三体_刘慈欣_temp/` and `三体_刘慈欣_translated/`.

| File | Description |
|------|-------------|
| `output.md` | Merged translated Markdown |
| `book.html` | Web version with floating TOC |
| `book.docx` | Word document |
| `book.epub` | E-book |
| `book.pdf` | Print-ready PDF |
| `book_bilingual.html` | Source and translation side by side, paragraph by paragraph. The build requires `bilingual.json` in the temporary directory. The converter creates it when you request a bilingual edition on the first run. |

<a id="compatibility"></a>

## Agent compatibility

The skill asks the host to launch one subagent per chunk. If the host cannot do this, the skill explains why and stops. The main agent never takes over the entire translation.

| Agent | Status | Invoke |
|-------|--------|--------|
| Cursor | Verified | `/translate-book`, or describe the task |
| Claude Code | Original host; minimal test not yet re-run | `/translate-book` (plugin install: `/translate-book:translate-book`), or describe the task |
| Codex | Verified | `$translate-book`, or describe the task |
| OpenClaw | Original host; minimal test not yet re-run | Describe the task |
| Antigravity | Installable, not yet verified | Describe the task |
| Gemini CLI | Installable, not yet verified | Describe the task |
| OpenCode | Installable, not yet verified | `@translate-book`, or describe the task |
| GitHub Copilot | Installable, not yet verified | Describe the task |

“Verified” means the agent passed the following minimal test. Install the skill and start in the root of a repository checkout. The [sample EPUB](../tests/baselines/diligent-dick/diligent-dick.epub) is in the repository and excluded from the ClawHub package. Set `S` to the skill’s actual install directory. Use a fresh test directory.

```bash
S=~/.agents/skills/translate-book
BOOK="$PWD/tests/baselines/diligent-dick/diligent-dick.epub"
mkdir /tmp/tb-smoke && cd /tmp/tb-smoke && \
  python3 "$S/scripts/convert.py" "$BOOK" --olang zh
```

Then ask the agent:

```text
Use the translate-book skill. The converted book is already in /tmp/tb-smoke/diligent-dick_temp. Skip conversion and the glossary. Translate only chunk0045 and chunk0046 into Chinese. Follow Step 4 of SKILL.md and launch one subagent per chunk with concurrency=2. Stop after these two chunks.
```

The agent passes when all three hold:

1. The transcript shows `python3 "/absolute/path/scripts/chunk_context.py" …`, so `{baseDir}` was resolved to a real path.
2. The write times of `diligent-dick_temp/output_chunk0045*` and `output_chunk0046*` overlap with the other sub-agent's run, so the chunks were translated in parallel rather than one after another by the main agent.
3. `python3 "$S/scripts/merge_meta.py" status diligent-dick_temp` reports `"malformed_meta_files": 0`. Also check that both chunks have a translation and a metadata file.

<a id="testing"></a>

## Repository Test Assets

Run the unit tests from the repository root.

```bash
python3 -m unittest discover -s tests -p 'test_*.py' -v
```

- Checked-in baseline inputs live under `tests/baselines/<book-id>/`.
- Generated full-pipeline outputs live under `tests/.artifacts/` and should not be committed.
- Because `scripts/convert.py` writes `{book_name}_temp/` under the current working directory, run repository baseline tests from inside `tests/.artifacts/` to keep generated files out of the repo root.

### Full-Pipeline Baseline Example

```bash
mkdir -p tests/.artifacts
cd tests/.artifacts
python3 ../../scripts/convert.py ../baselines/standard-alice/standard-alice.epub --olang zh
# then run translation via the skill
python3 ../../scripts/merge_and_build.py --temp-dir standard-alice_temp --title "test"
```

<a id="pipeline"></a>

## Pipeline Details

<a id="convert"></a>

### Step 1: Convert

```bash
python3 scripts/convert.py /path/to/book.pdf --olang zh
```

Calibre converts the input to HTMLZ, which is extracted and converted to Markdown, then split into chunks (~6000 chars each). A `manifest.json` records the SHA-256 hash of each source chunk for later validation, and a `source_fingerprint.json` ties the temp dir to the exact source bytes, parser settings and target language it was built for — re-running with a replaced source file, other parser settings or another language aborts instead of silently reusing stale chunks. An unreadable `source_fingerprint.json` aborts too. A temp dir created before fingerprinting is adopted with a warning on the first re-run only when its `config.txt` names a file of the same name and the same target language, and the run uses no parser. A chunk file only ever holds a whole chunk, and `manifest.json` is written after the last one, so a `manifest.json` that is there lists a split that finished. Each run checks the chunks against it, or, when there is none (a conversion that stopped part way: interrupted, killed, out of disk space), against `input.md` split again in memory. A chunk that is missing, empty or all NUL bytes holds no one's work, so it is written again when the new split gives the chunk `manifest.json` records (without `manifest.json`, always); otherwise the run stops. Without `manifest.json`, a chunk that differs from the new split stops the run; with it, the chunks are kept as they are, edits included. A `chunk*.md` that `manifest.json` does not list, or without one that the new split does not give, stops the run too: it would not be part of the book. A run that stops says why and changes nothing. A killed run can leave a `.chunkNNNN.md.<random>.part` file, which nothing reads and you may delete. After a power cut or system crash, convert the book into a new temp dir: a chunk or `input.md` that lost only part of its content is not detected.

The HTML → Markdown step also cleans Calibre's markup structurally. EPUB footnotes — a marker link such as `<a href="#n1"><sup>1</sup></a>` in the text, paired with a note paragraph that opens with a link back to it — become Pandoc footnotes (`[^1]` in the text, `[^1]: …` right after the paragraph), numbered across the whole book so that per-chapter numbering cannot collide after merging. In-book links keep their text, span attributes such as `{lang="…"}`, empty page anchors, and heading ids are dropped, and typographic dashes and quotes stay as Unicode instead of `---` or escaped ASCII quotes. Notes without a back-link (for example EPUB 3 `<aside>` footnotes) stay ordinary paragraphs.

By default the working directory is `{book_name}_temp/` under the current directory, where `{book_name}` keeps only the letters, digits, `.`, `_` and `-` of the file name, so the path is safe in a shell command. Use `--temp-root /path/to/work` to keep the same leaf directory name under a different parent; that path may contain only letters, digits, `.`, `_`, `-` and `/`. When two file names reduce to the same temp dir name, `source_fingerprint.json`, written as soon as the directory is created, tells the books apart: the second is refused and needs another `--temp-root`. A run that fails before converting anything removes the fingerprint again, so a re-run with corrected settings is not refused. A temp dir that an earlier version named after the raw file name is renamed to the new name when it verifiably holds the same book, and left alone otherwise.

Use separate `--temp-root` directories for `book.txt` and `book.md`, even if their contents are identical. TXT treats Markdown syntax as plain text.

The skill never puts the book's path in a command. Its agent writes `translate-book-request.json` (keys `input`, `target_lang`, `temp_root`, `cover`, `parser`, `bilingual`, `preserve_sections`) and runs `python3 "{baseDir}/scripts/convert.py" --request translate-book-request.json`; after a successful run `convert.py` keeps a copy as `<temp_dir>/request.json` (with `bilingual` only when it is true; a copy without it means false) and deletes the request file if it still holds what was read. Run by hand, the positional form above works as before.

For PDF, EPUB, DOCX or Markdown, add `--preserve-sections cover titlepage copyright contents preface acknowledgments index` after the input path, listing only the categories you want. In the request file use an array such as `"preserve_sections": ["contents", "index"]`. For EPUB, a marked back cover belongs to `cover`, a half title to `titlepage`, publication and license notices to `copyright`, and a foreword to `preface`. Introductions are translated. Preservation cannot be combined with page-number removal flags.

**Resuming a selection.** Use a new `temp_root` if you change the source, parser, target language, selection or chunk size, or switch between full and selective translation. With a complete cache, resuming a PDF needs no new extraction. Rerun conversion to restore missing copies, DOCX covers or local images in preserved PDF or Markdown sections from the original. After `--cleanup`, the rebuilt Markdown, selection plan and preserved images must match the saved records. Edits to preserved chunks, their copies or cached images stop conversion and merge without overwriting the edits.

**Earlier PDF selections.** PDF selection rules 1–4 could leave body text untranslated or send publication details and ordinary prose to translation. Rule 5 blocks resume, translation planning and merge for those selections, even after `--cleanup`. Convert again in a new `temp_root` and check the preview. Leave the old directory, translations and fingerprint intact. Existing full PDF translations can resume as before.

**Earlier Markdown and DOCX selections.** Use a new `temp_root` to convert a book selected under the earlier experimental rules. The old Markdown rules could mistake a number at the end of a sentence for a page number and leave that text untranslated. Your previous translations stay in the original directory. Full translations and EPUB runs can reuse their caches.

**Older EPUB runs.** Full translations from v2.3.1 keep their existing chunks, even if the old reader omitted a title page. After `--cleanup`, the rebuilt Markdown must match the hash in `manifest.json`. Use a new `temp_root` to pick up missing titles or to switch from an earlier draft’s selection rules.

#### Formula- and table-heavy PDFs: convert Markdown instead (optional)

Calibre reflows PDF text by coordinate heuristics. That works for plain prose, but academic and technical PDFs lose their structure: formulas break into fragments, tables flatten into one cell per line, and multi-column pages interleave. For those PDFs, extract them with a layout-aware parser first and give `convert.py` the Markdown it writes. `.md` / `.markdown` input skips Calibre entirely:

```bash
mineru-kit parse paper.pdf -o paper.md          # or any parser from the table below
python3 scripts/convert.py paper.md --olang zh
```

The skill runs the parser through `convert.py` instead: with `parser` set to `mineru`, `marker` or `docling` in the request file, `convert.py` runs one fixed command per parser (`mineru-kit parse <pdf> -o <dir>/book.md`, `marker_single <pdf> --output_dir <dir>`, `docling <pdf> --enrich-formula --output <dir>`), where `<dir>` is `<temp_dir>/parsed/`, a directory it creates for the run and removes once it has converted the Markdown found there. If `parsed/` already exists, it stops and leaves it alone. When the parser fails, it prints the end of the parser's output. The request takes no other parser arguments: if your parser version needs some, run the parser yourself and convert the Markdown it writes, as above. Models and caches stay wherever the parser keeps them.

Any parser works if its Markdown follows these conventions:

- **Formulas** as `$...$` / `$$...$$` LaTeX. Display-math blocks are never split across chunks.
- **Tables** as Markdown pipe tables or HTML `<table>`.
- **Images** as files in the Markdown file's directory or its subdirectories, or inlined as base64 data URIs. `convert.py` copies or decodes them into `{book_name}_temp/images/`, so chunks never carry image payloads. An image whose path leads outside that directory (through `..`, an absolute path, or a symlink) is not copied: `convert.py` warns and leaves the reference as it is.

| Parser | Install | Extract | Markdown file | Notes |
|---|---|---|---|---|
| [MinerU](https://github.com/opendatalab/MinerU) >= 4 | `pip install -U "mineru>=4.0,<5"` | `mineru-kit parse paper.pdf -o paper.md` | `paper.md` | CPU-only basic tier: ~0.8 GB of models |
| [Marker](https://github.com/datalab-to/marker) | `pip install marker-pdf` | `marker_single paper.pdf --output_dir out/` | `out/paper/paper.md` | |
| [docling](https://github.com/docling-project/docling) | `pip install docling` | `docling paper.pdf --enrich-formula --output out/` | `out/paper.md` | Without `--enrich-formula`, every formula becomes `<!-- formula-not-decoded -->`. Only display formulas are recognized; inline math stays plain text |

All of them download ML models on first run, their CLIs change between versions (check `--help` if a flag is rejected), and their licenses differ. If the Markdown still contains a parser's placeholder for a dropped formula or image (`<!-- formula-not-decoded -->`, `<!-- image -->`), `convert.py` warns: re-extract with the flag the warning names before translating. For documents with inline math, use MinerU or Marker: docling keeps display formulas only, and `convert.py` warns when it finds several display formulas but no inline math.

YAML front matter (`title`, `author`, `lang`) fills `config.txt` and is not sent for translation; without it, a leading `#` heading becomes `original_title`. The temp dir is named after the Markdown file, so `paper.md` maps to `paper_temp/`. If that dir was built from `paper.pdf`, `convert.py` stops on the source-fingerprint mismatch: convert under another `--temp-root`, or delete the old temp dir if you no longer need it. `--strip-page-numbers` and `--detect-page-numbers` only apply to full translations with Calibre.

At build time Pandoc renders `$...$` / `$$...$$` as MathML, so formulas are typeset in `book.html` and `book.pdf`, and in `book.epub` on readers that support MathML. Calibre's DOCX output cannot typeset MathML: formulas appear there as flattened text followed by their TeX source.

### Step 1.5: Glossary (term consistency across chunks)

Each chunk is translated by a fresh-context sub-agent, which means the same proper noun can drift across multiple translations on a 100-chunk book. To fix this, the skill builds a glossary before translation:

1. Sample the first and last chunks queued for translation and three evenly spaced chunks in between. If fewer than five are queued, sample them all.
2. Extract proper nouns and recurring domain terms; pick canonical translations.
3. Write `<temp_dir>/glossary.json` (hand-editable schema below).
4. Run `python3 scripts/glossary.py count-frequencies <temp_dir>` to populate per-term frequencies (ASCII terms use word-boundary regex so `cat` doesn't match `category`; CJK terms use substring; single-CJK-char terms are rejected; aliases count toward the term they belong to).
5. For each chunk, the orchestrator calls `python3 scripts/glossary.py print-terms-for-chunk <temp_dir> chunkNNNN.md` and injects the resulting 3-column (`原文 | 别名 | 译文`) markdown table into that chunk's prompt as a hard constraint. Term selection = (terms whose source OR any alias appears in this chunk) ∪ (top-N most-frequent book-wide).

```json
{
  "version": 2,
  "terms": [
    {"id": "Manhattan", "source": "Manhattan", "target": "曼哈顿",
     "category": "place", "aliases": [], "gender": "unknown",
     "confidence": "medium", "frequency": 12,
     "evidence_refs": [], "notes": ""}
  ],
  "high_frequency_top_n": 20,
  "applied_meta_hashes": {}
}
```

The glossary matches `New York` even when the words are separated by extra spaces, a nonbreaking space or a soft line break within a paragraph. Aliases that differ only in whitespace count once per occurrence. The glossary keeps the original spelling.

Existing v1 `glossary.json` files upgrade to v2 on first load. If two entries share a source or alias after whitespace is normalized, loading stops and leaves the file unchanged. Merge the entries or give them distinct names and reload.

Edit `glossary.json` between runs to fix translations; existing `glossary.json` is never overwritten — delete it to rebuild from scratch. `scripts/run_state.py` records which glossary terms each chunk used and their `target`s, so a glossary edit on a later run re-translates mainly the chunks where an edited term occurs. For Chinese, Japanese and Korean (going by the primary subtag of `output_lang`), the planner compares those chunks' output with the edited terms; a `target` that is blank or a single Chinese character, kana or Hangul syllable cannot be compared, so it re-translates the chunk. For other languages, or when `output_lang` cannot be read, it re-translates those chunks without comparing. The exact rules, including new aliases, letter case and chunks recorded by older versions, are in SKILL.md before Step 3.7.

We tried [changing two names in Chapter I of *Alice’s Adventures in Wonderland*](https://translate.dyu.sh/en/notes/rename/), one at a time. Changing the White Rabbit’s Chinese name queued only the first chunk for retranslation. Changing Alice’s name queued all three.

### Step 2: Translate (parallel subagents)

The skill launches subagents in batches (default: 8 concurrent). Each subagent:

1. Reads one source chunk (e.g. `chunk0042.md`)
2. Translates to the target language
3. Uses a per-chunk term table and short read-only previous/next excerpts
4. Writes the result to `output_chunk0042.md`
5. Writes `output_chunk0042.meta.json` observations for glossary feedback

Before launching subagents, `scripts/run_state.py plan <temp_dir>` decides which chunks need translation, which existing outputs only need state recording, and which are unchanged. Use `--retranslate-untracked` only when adopting an old temp dir whose existing outputs should be forced through the current glossary. If a run is interrupted, re-running skips chunks that already have valid output files and current state. Failed chunks are retried once automatically.

For chunks marked for translation in the manifest, `plan` lists symlinks and other non-regular source files under `invalid_source_chunk_ids` (action `repair`). `status` counts them in `invalid_source_chunks`. They stay out of the translation and recording queues, including `record-all`. Restore the original chunks as regular files and rerun the plan before building.

<a id="build"></a>

### Step 3: Merge & Build

```bash
python3 scripts/merge_and_build.py --temp-dir book_temp --title "translated title"
```

When running the script directly, add `--export-folder` to create the [reading folder](#outputs). It works with `--figure-overlay` on a full build. Omit it for `--figure-preview`, `--headings` and `--delete-outputs`. The script exits with status 3 if a required local file is missing or unsafe, if a copy fails or if it cannot write the export record. It leaves the working files intact and publishes no incomplete folder.

```bash
python3 scripts/merge_and_build.py --temp-dir book_temp --title "translated title" --cover cover.jpg --export-folder --export-name "translated-title"
```

`--title` becomes the metadata title that readers show in page headers, so pass it without 书名号 or quotes (a wrapping `《》` is stripped). `--cover` passes an explicit image to the EPUB Calibre step.

`--export-name` sets the filenames in the reading folder (for example, `translated-title.epub`). The working directory keeps the canonical `book.*` files. Without `--export-folder`, `--export-name` creates extra copies alongside `book.*` only if all formats are `OK`. The names `book_doc`, `book_bilingual`, `figure_preview`, `input` and `output` (case-insensitive) are reserved and rejected before building, because their HTML alias would overwrite `book_doc.html`, `book_bilingual.html`, `figure_preview.html`, `input.html` or `output.html` in the temp dir.

By default the skill enables `--export-folder` and uses the translated title as the export name. The agent writes the translated title, export name and any author override to `title.txt`, `export_name.txt` and `author.txt` in the working directory. The script reads each file when the corresponding flag is absent. With no export name it uses `book.html`, `book_bilingual.html` and the other working filenames. Without `--cover`, it uses the cover image named in `<temp_dir>/request.json`.

For cleanup alone, use `--cleanup` without `--export-folder` or `--export-name`. The script ignores `export_name.txt` in this case, so it creates no named copies and leaves existing copies untouched. Explicit export flags still apply during cleanup.

Before merging, the script validates:
- Every source chunk has a corresponding output file (1:1 match)
- Source chunk hashes match the manifest (no stale outputs)
- No output files are empty, blank (whitespace-only), or unreadable — a blank chunk aborts the merge instead of silently dropping its content
- Every output chunk keeps its source chunk's footnote markers (`[^N]` and `[^N]:`), so no reference or note is left dangling

Then: merge → Pandoc HTML → inject TOC → Calibre generates DOCX, EPUB, PDF.

**Bilingual page.** When you ask for a bilingual or parallel-text edition, the skill sets `"bilingual": true` in its request (`convert.py --bilingual` on the command line), and `convert.py` puts a marker line such as `<!-- tb:0001.002 -->` above each top-level block of the chunks (a paragraph, heading, list, table or code block, never inside a code block, fenced div, HTML block or multiline table; a horizontal rule, or a table that starts with a rule line, has none of its own and goes with the block before it) and records the chunks it marked in `<temp_dir>/bilingual.json`; without the marker lines the chunks are exactly those of a split without them. The translators keep each marker above the paragraph it translates, and every build of a temp dir that has `bilingual.json` pairs source and translation by the markers into `book_bilingual.html`: two columns on a wide screen, the source above the translation on a narrow one, with a table of contents of the chapters. A temp dir without `bilingual.json` is built as before, and nothing is removed from its chunks, not even text of the book's own that looks like a marker. A block that is only an image, the same on both sides, is shown once across both columns, with the translation's alt text. A chunk whose translation lost, added or moved a marker is paired as a whole, and so is a chunk where a code block, fenced div, table or HTML element runs across its pairs (together with the next chunk when it runs into that one); the build lists them with the reason. A marker line with a line number in front of it, such as `30|<!-- tb:0001.002 -->`, still pairs, and the merge removes the whole line; the build lists such chunks, since a translator that copied line numbers may have left them on other lines too. The merge removes the markers of the chunks `bilingual.json` lists, so `output.md` and every other output are the same as without them. The page is OK only when its source side holds every source chunk and its translation side all of `output.md`, with every tag closed; otherwise it is FAILED with the reason, and an earlier page is left as it was. It needs Pandoc, and is SKIPPED without it; it is made again from the chunks on every build, so `--cleanup` rules it out like spot fixes. A temp dir keeps the way it was split: one split without markers keeps its chunks when bilingual is asked for later, and its page pairs whole chunks; one split with them keeps them. Once bilingual has been asked for, the temp dir has `bilingual.json`, and its builds make the page whatever a later request says. There is no bilingual DOCX, EPUB or PDF.

The build ends with a list of format results. A format is OK when this build made it, or when its file was already there and is not older than the HTML, images and cover it is made from; that file is then kept as it is. It is SKIPPED when it had to be made and the program it needs is not installed (Calibre for DOCX, EPUB and PDF, Pandoc for the bilingual page), or when the bilingual page has no chunks to be made from. The build exits 0 only if all formats are OK or SKIPPED and any requested reading folder was exported successfully. It is FAILED when the format could not be made: the build prints the reason (for a Calibre format, ending with the end of Calibre's output), keeps the formats that were made, and exits with status 3. Calibre’s conversion limit is 240 seconds per MB of `book_doc.html`, at least 10 minutes (about 24 minutes for a 1216-chunk test book whose PDF took about 5). The publisher has 60 seconds more for the entire attempt, including preparation and cleanup. Slow preparation can leave less than the full conversion time. The build prints both limits before each attempt. The build retries a failed PDF once, except after a timeout, SIGTERM, SIGHUP or a WebEngine abort in the macOS sandbox. The build stages each format in a private directory. Only after the publisher exits successfully does the parent process move the completed file into place. A failed or timed-out publisher leaves the final `book.*` file untouched. When a conversion is given up (it timed out or failed, or the build was interrupted with Ctrl+C), the build ends every process Calibre started before it removes the working directory and starts the next format; only a signal that lands at one narrow moment right after an unexpected error can leave them running. Each `ebook-convert` on PATH is tried first, in PATH order, then Calibre's usual install locations; a build looks only once.

Intermediate files stay in the temp dir after the build, so a few bad passages can be fixed without re-translating the book. Either edit the affected `output_chunkNNNN.md` and run `python3 scripts/run_state.py record <temp_dir> chunkNNNN`, or delete the file and re-run the skill to re-translate it. `record` marks the chunk as matching the current glossary and source, so run `python3 scripts/run_state.py plan <temp_dir>` first: if that chunk is queued for re-translation because the glossary or its source changed, apply those changes in your edit or re-translate it instead. If the source chunk itself was edited, re-run `convert.py` first so `manifest.json` records the change; otherwise the merge stops with "Source changed since splitting". Leave out page-number flags such as `--strip-page-numbers` on that re-run: once chunks exist they make `convert.py` stop rather than discard the chunks. A re-run may also queue other chunks with a glossary term that changed after they were translated; the skill asks before re-translating those. Then re-run `merge_and_build.py`: it re-merges when a chunk is newer than `output.md` and regenerates the outputs. Do not edit `output.md` itself — any later re-merge rebuilds it from the chunks. `--cleanup` permanently deletes `chunk*.md`, `output_chunk*.md`, `input.*` and `output.html`, which rules such fixes out; use it only when you are done with the book.

**Note:** `{book_name}_temp/` is a working directory for a single translation run. Clearing its outputs leaves earlier reading folders intact. If you change the title, author, template, or image assets, either use a fresh temp directory or run `python3 scripts/merge_and_build.py --temp-dir book_temp --delete-outputs` before re-running: it deletes the final artifacts (`book.html`, `book_doc.html`, `output.html`, `book.docx`, `book.epub`, `book.pdf`, `book_bilingual.html`, `figure_preview.html`) and the `--export-name` copies that earlier builds recorded in `build_outputs.json`, if they are unchanged since, and keeps the chunks and translations. Any other file under those names, such as an output of a version that kept no record or one edited since, it leaves and lists with the reason, and exits with an error; delete or move those files yourself, then run it again. A different output language needs a new translation, so use a fresh temp directory for it.

<a id="structure"></a>

## Project Structure

| File | Purpose |
|------|---------|
| [`SKILL.md`](../SKILL.md) | Agent skill definition — orchestrates the full pipeline |
| [`.claude-plugin/marketplace.json`](../.claude-plugin/marketplace.json) | Plugin marketplace manifest for Claude Code and GitHub Copilot CLI (single plugin, source `./`) |
| [`scripts/convert.py`](../scripts/convert.py) | Split books into Markdown chunks via Calibre HTMLZ, a PDF parser or direct Markdown import |
| [`scripts/manifest.py`](../scripts/manifest.py) | Chunk manifest: SHA-256 tracking and merge validation |
| [`scripts/glossary.py`](../scripts/glossary.py) | Glossary management: per-chunk term tables for consistent terminology |
| [`scripts/chunk_context.py`](../scripts/chunk_context.py) | Read-only previous/next chunk excerpts for sub-agent prompts |
| [`scripts/meta.py`](../scripts/meta.py) | Per-chunk sub-agent observation file schema (`output_chunkNNNN.meta.json`) |
| [`scripts/merge_meta.py`](../scripts/merge_meta.py) | Batch-boundary merge: sub-agent observations → canonical glossary |
| [`scripts/run_state.py`](../scripts/run_state.py) | Selective re-translation planner and `run_state.json` recorder |
| [`scripts/sections.py`](../scripts/sections.py) | EPUB section detection and shared checks on section boundaries |
| [`scripts/docx_sections.py`](../scripts/docx_sections.py) | Detect DOCX sections from Word styles, headings, page breaks and section breaks |
| [`scripts/docx_input.py`](../scripts/docx_input.py) | Mark section boundaries in a temporary DOCX copy for Calibre |
| [`scripts/markdown_sections.py`](../scripts/markdown_sections.py) | Detect covers, titles, section boundaries and contents links in imported Markdown |
| [`scripts/pdf_sections.py`](../scripts/pdf_sections.py) | Identify PDF sections from headings and page anchors in Calibre HTMLZ |
| [`scripts/comic.py`](../scripts/comic.py) | Prepare comic pages and build an HTML reader from per-page translations |
| [`scripts/figure_text.py`](../scripts/figure_text.py) | On request, lists images, checks transcriptions in `figure_text/<sha256>.json` and inserts source labels into chunks before glossary sampling. |
| [`scripts/bilingual.py`](../scripts/bilingual.py) | Paragraph markers for the bilingual page, and pairing source and translation by them |
| [`scripts/merge_and_build.py`](../scripts/merge_and_build.py) | Merge chunks → HTML → DOCX/EPUB/PDF |
| [`scripts/calibre_html_publish.py`](../scripts/calibre_html_publish.py) | Calibre wrapper for format conversion |
| [`scripts/calibre_runner.py`](../scripts/calibre_runner.py) | Finds Calibre's `ebook-convert`; runs it and, after a timeout, failure or interrupt, ends every process it started |
| [`scripts/template.html`](../scripts/template.html) | Web HTML template with floating TOC |
| [`scripts/template_ebook.html`](../scripts/template_ebook.html) | Ebook HTML template |
| [`tests/baselines/`](../tests/baselines/) | Checked-in baseline book inputs for full-pipeline testing |
| `tests/.artifacts/` | Ignored full-pipeline test outputs |

<a id="troubleshooting"></a>

## Troubleshooting common problems

| Problem | Solution |
|---------|----------|
| `Calibre ebook-convert not found` | Install Calibre and ensure `ebook-convert` is in PATH |
| `Calibre's ebook-convert is installed but does not run` | `ebook-convert --version` failed or did not answer within 10 seconds; the message names each `ebook-convert` found and what went wrong. Run that command yourself to see why, or reinstall Calibre |
| `.pdf: FAILED (timed out)` on a large book | Some Linux distributions' Calibre packages, such as Calibre 7.6.0 on Ubuntu 24.04, run out of renderer memory on a book of about a thousand chunks and stall until the timeout. Install Calibre from [calibre-ebook.com](https://calibre-ebook.com/download_linux), put its `ebook-convert` first on PATH, and run `merge_and_build.py` again. It needs memory: a 1216-chunk test book took about 9 GB |
| `Manifest validation failed` | Source chunks changed since splitting — re-run `convert.py` |
| `was created from different source bytes` | The temp dir belongs to a different source file, or another book's file name reduces to the same temp dir name — convert under another `--temp-root` (`temp_root` in the skill's request file) |
| `temp_root ...: the part ... has characters other than letters, digits ...` | The temp dir path goes into shell commands, so it may contain only letters, digits, `.`, `_`, `-` and `/`. Choose such a directory, or leave `--temp-root` out |
| `... is a symlink, and translate-book never renames a symlink` | The temp dir an earlier version made for this book is a symlink. Move the directory it points to under the new name yourself, or convert under another `--temp-root` |
| `... already exists and is not known to hold this book's conversion` | This book's earlier run is under its old temp dir name, and the new name is taken. Rename or move the directory that has the new name, or convert under another `--temp-root` |
| `unexpected file 'chunk1.md'` (or another chunk-like name) | A file in the temp dir looks like a chunk but is not named like `chunk0001.md`. Rename or move it in your file manager rather than in a shell command, since its name may hold shell syntax |
| `source_fingerprint.json cannot be read`, or `... is not empty and holds no translate-book conversion` | The temp dir holds something `convert.py` cannot tie to this book: a fingerprint that does not parse or lacks a field, or files it did not write. It changes nothing there; convert under another `--temp-root` |
| `... parsed already exists` | A `parsed/` directory that this run did not create is in the temp dir. `convert.py` neither uses nor changes it; rename or move it, then run again |
| PDF formulas or tables look garbled | Choose a parser from [Step 1](#convert) and use a new `temp_root`. You can also extract Markdown yourself and convert the `.md` file under a new `--temp-root`. |
| `formula(s) were not decoded` / `image(s) were exported as placeholders` | The parser dropped that content — re-extract with the flag the warning names, and run `convert.py` again with a fresh `--temp-root` |
| `display formula(s) but no inline math` | The parser turned inline math into plain text (docling's standard pipeline does) — re-extract with MinerU or Marker, and run `convert.py` again with a fresh `--temp-root`. If the document has no inline math, ignore it |
| `pandoc left N formula(s) as raw TeX` | pandoc could not parse that LaTeX, so the formula shows as `$$...$$` text — fix it in the `output_chunk*.md` holding the snippet the warning prints, then run `merge_and_build.py` again |
| `Blank output` / `Empty output` | A subagent wrote a whitespace-only or empty chunk — re-run the skill to re-translate it |
| `Missing source chunk` | Source file deleted — re-run `convert.py`: it writes the chunk again unless the chunk was edited after splitting |
| `chunkNNNN.md ... is not the chunk of that name that this run splits off ...` | There is no `manifest.json`, and that chunk differs from a new split of `input.md` (it was edited, cut short, or split with another chunk size). If the file is not yours, move it out of the temp dir and re-run `convert.py`; otherwise convert under another `--temp-root` |
| `chunkNNNN.md ... is not a chunk of ... input.md: this run splits it into N chunks` | There is no `manifest.json`, and a new split of `input.md` has no chunk of that name. Move the file out of the temp dir and re-run `convert.py`; if it is from an earlier split of this book, convert under another `--temp-root` |
| `chunkNNNN.md ... is not listed in manifest.json` | The finished split did not write that chunk, and `merge_and_build.py` merges only the chunks `manifest.json` lists, so it would be left out of the book. Move it out of the temp dir and re-run `convert.py` |
| `chunkNNNN.md ... cannot be written again` | A chunk `manifest.json` lists is missing, empty or all NUL bytes, and it was edited after splitting, so a new split cannot give it back. Put it back, or convert under another `--temp-root` |
| `manifest.json is not a regular file` / `manifest.json lists no chunks` | No split writes such a `manifest.json`. Move it out of the temp dir and re-run `convert.py` |
| Incomplete translation | Re-run the skill — it resumes from where it stopped |
| A few passages need fixing after the build | Fix the affected `output_chunkNNNN.md` instead of `output.md`, then re-run `merge_and_build.py` (see [Step 3](#build)) |
| Changed title/template/assets but output didn't update | Run `python3 scripts/merge_and_build.py --temp-dir book_temp --delete-outputs`, then re-run `merge_and_build.py` |
| `--delete-outputs` left files and exited with an error | It deletes only the outputs a build recorded, and only while they are unchanged; it names every file it left and why. Delete or move those files yourself, then run it again |
| Remove page numbers from PDF text | Only full PDF translation with Calibre automatically drops increasing page-number sequences and keeps isolated numbers such as years. Other formats keep standalone numbers by default. For full translations with Calibre, `--detect-page-numbers` enables detection on other formats and `--strip-page-numbers` removes every digits-only line, including years and chapter numbers. Use a new `--temp-root` for either flag. Selective translation rejects both flags and keeps standalone numbers present after extraction. Calibre may already have removed some. |
| `output.md exists but manifest invalid` | Stale output — the script auto-deletes and re-merges |
| `Glossary upgrade rejected: duplicate source` | v2 disallows two terms sharing a source/alias surface form. Edit `glossary.json` to disambiguate (e.g., rename one source from `Apple` to `Apple (Inc.)`) and reload. |
| PDF export in the Codex sandbox on macOS | The build keeps Calibre settings in its working directory unless you supplied them. For text books it can print with the same installation’s `calibre-debug` and offscreen Qt. Pagination can change and there are no chapter bookmarks. Images, tables and MathML still need WebEngine. If the build reports `.pdf: FAILED (macOS sandbox)`, rerun the build in a permitted desktop session with the same temp directory to reuse your translations. |
| PDF generation fails | Ensure Calibre is installed with PDF output support |

<a id="roadmap"></a>

## Technical roadmap

[Issue #7](https://github.com/deusyu/translate-book/issues/7) covered inconsistent names and terms across chunks, along with pronoun and gender errors. It closed in June 2026. The plan has four phases that can ship independently. Phases 1–3 have shipped. The pipeline tracks recurring names and terms, aliases and spelling variants. Translators can use context from adjacent chunks to resolve pronouns and rerun selected chunks after glossary changes. We still need to check how well these features work on entire books in everyday use.

### Design principles

- **Scripts handle recordkeeping and validation. Models interpret the text.** Python manages state, validates schemas, removes duplicates, calculates hashes and handles file I/O. The model decides how to translate names, infer gender, match aliases and resolve conflicts.
- **Single writer for shared state.** Only the main agent writes `glossary.json` and `run_state.json`; sub-agents write per-chunk meta files. No locking needed.
- **Conservative merge.** New entities require evidence; alias merges need LLM judgment, not just string similarity; gender starts at `unknown` and only moves up under explicit evidence; canonical values aren't silently overwritten on conflict.
- **Three-layer state, three separate files.** `glossary.json` (canonical, sub-agents read), `output_chunkNNNN.meta.json` (raw per-chunk observations), `run_state.json` (orchestration).

### Phase 1 — Sub-agent feedback + glossary merge (shipped)

After each batch, the main agent updates the glossary with the subagents’ observations. Glossary v2 adds `id`, `aliases`, `gender`, `confidence`, `evidence_refs`, `notes` (v1 files auto-upgrade on first load; the term table is now three columns wide and aliases participate in selection). Sub-agents emit `output_chunkNNNN.meta.json` alongside each translated chunk. `scripts/merge_meta.py` (`prepare-merge` / `apply-merge` / `status`) merges per-batch with conservative rules: surface-form uniqueness enforced, malformed metas quarantined (warn + skip + count), confidence escalation via both `evidence_chunks` and `used_term_sources`, FIFO-cap at 5. See SKILL.md Step 4 / Step 4.5 / Step 5.

### Phase 2 — Neighbor context for pronouns (shipped)

`scripts/chunk_context.py` injects `prev_excerpt` (last ~300 chars of previous chunk) and `next_excerpt` (first ~300 chars of next chunk) into each sub-agent prompt as read-only context. No new state files are introduced.

### Phase 3 — Selective re-translation (shipped)

Glossary updates in Phase 1 help with subsequent batches. To find earlier translations that may need revising, `scripts/run_state.py` checks the records in `run_state.json`. For each chunk, it tracks `glossary_version_used`, `entity_ids_used`, `output_hash`, source hash, selected entity hashes, and the `target` of each term that occurs in the chunk; five planning rules cover missing/empty output, manifest source drift, untracked outputs, source drift since record, and glossary terms that occur in the chunk and are new to it or changed their `target` (compared with the output for Chinese, Japanese and Korean, re-translated without comparing for other languages; SKILL.md has the details). Edits of terms that do not occur in a chunk do not queue it.

### Phase 4 — Bootstrap warm-up (experimental, gated on Phase 1 data)

Phase 1 grows the glossary batch-by-batch, so the first batch sees the smallest glossary and has the highest drift risk. Possible approaches: sequential bootstrap, variable concurrency, or skip entirely. Decision belongs to whoever has run the system on real books.

> Phase 4 remains gated on real-book evidence. The shipped schemas can still evolve under compatibility-aware migrations if production runs expose gaps.

### Parallel track — Pipeline / UX backlog (partly shipped, separate from issue #7)

Recent PR discussions also surfaced several useful workflow improvements, but these are broader than one-off patches and touch repo contracts (artifact names, temp-dir behavior, cleanup semantics, or EPUB compatibility scope). Current status:

- **Explicit EPUB cover support (shipped).** `merge_and_build.py --cover <image>` passes the image through the HTML -> EPUB Calibre step; the skill gives the cover in its request file, and the build reads it from the copy of that file in the temp dir. `--cover-from <epub>` / EPUB cover auto-extraction remains out of scope until the project is ready to own EPUB parsing compatibility across different package layouts. (context: closed #3)
- **Configurable temp workspace location (shipped).** `convert.py --temp-root <dir>` keeps the default cwd-local `{book_name}_temp/` behavior unless explicitly overridden. (context: closed #4)
- **Safer Calibre/Pandoc artifact cleanup (partly shipped).** Page-number and Calibre-marker cleanup is regression-tested, preserving years, chapter numbers, and non-monotonic standalone numbers. Continue improving cleanup incrementally under tests. (context: closed #5)
- **Optional user-facing export names (shipped).** `merge_and_build.py --export-name <stem>` on its own creates alias copies while preserving canonical pipeline artifacts as `book.html`, `book_doc.html`, `book.docx`, `book.epub`, and `book.pdf`. (context: closed #6)
