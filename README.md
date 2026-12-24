# Rainman Translate Book

**English** · [简体中文](README.zh-CN.md) · [日本語](README.ja.md) · [한국어](README.ko.md) · [Русский](README.ru.md) · [Español](README.es.md) · [Deutsch](README.de.md) · [Français](README.fr.md) · [Português (BR)](README.pt-BR.md)　|　[Website](https://translate.dyu.sh/en/) · [Guide](docs/guide.md)

`translate-book` is an open-source Agent Skill and CLI toolkit for translating entire books with AI.<br>
Import EPUB, MOBI, AZW3, PDF, DOCX, TXT, Markdown or [another supported format](docs/guide.md#input-formats). Compare the original and translation paragraph by paragraph in bilingual HTML, or export the translation as an EPUB, Word document or PDF.

<p>
<a href="assets/alice/README.md">
  <picture>
    <source media="(max-width: 600px)" srcset="assets/alice/preview-mobile.jpg">
    <img src="assets/alice/preview.jpg" alt="Alice’s Adventures in Wonderland, Chapter I, in English and Simplified Chinese">
  </picture>
</a>
</p>

**[Read Alice’s Adventures in Wonderland · Chapter I (EN / 中文)](assets/alice/README.md)** · [English EPUB](assets/alice/alice-ch01.epub?raw=true)

## Quick Start

Install the skill in Claude Code, Codex, Cursor, OpenClaw or another compatible agent. You can also [use the CLI with your own agent](#bring-your-own-agent).

```bash
npx skills add deusyu/translate-book
```

Save [alice-ch01.epub](assets/alice/alice-ch01.epub?raw=true) in your working directory and send this request to your agent.

```text
Use translate-book to translate alice-ch01.epub into Chinese.
Include a bilingual HTML page with each paragraph next to its translation.
```

Ask for bilingual output on the first run so the converter can mark paragraph boundaries. When the translation is ready, open `alice-ch01_temp/book_bilingual.html`.

### Compatibility

Your agent must be able to run subagents in parallel. [Install Python 3.9 or later, Pandoc and Calibre](docs/guide.md#requirements) on macOS, Linux or Windows with WSL. Your agent’s model provider may charge for the translation.

[Other installation options](docs/guide.md#install) · [Agent commands and minimal test](docs/guide.md#compatibility) · [Output files](docs/guide.md#outputs) · [Troubleshooting](docs/guide.md#troubleshooting)

## Bring your own agent

Use the [CLI tools](scripts/) to split the book with `convert.py` and identify chunks to translate with `run_state.py plan`. Your agent assigns the work, saves each translation in `output_chunkNNNN.md` and its metadata in `output_chunkNNNN.meta.json`, and updates the glossary and progress after each batch. Run `merge_and_build.py` to validate and export the book.

[Chunk translation instructions](SKILL.md#4-parallel-translation-with-sub-agents) · [Full workflow](docs/guide.md#pipeline)

## Working with long books

- **Pick up where you left off.** Progress is saved per chunk. A new run can reuse translations that are still valid.
- **Revise a name across chapters.** Keep names and terms in a shared glossary. When you change an entry, you can see which chunks it affects before translating them again.
- **Keep selected sections in the original language.** Ask to translate the main text and leave the copyright page and index in English. [Available for EPUB, PDF, DOCX and Markdown](docs/guide.md#sections).
- **Handle complex PDFs.** Scans need OCR. For dense tables or equations, [convert to Markdown](docs/guide.md#convert) with a layout-aware parser first. Page layout can change.

## Community examples

- [Shitao Wu’s write-up in Chinese](https://shitao5.org/posts/ai-book-translation-workflow/) describes how Codex coordinated a 207-chunk translation with a separate translation model, checked the results and rebuilt the EPUB.
- [Álex Ochoa’s walkthrough in Spanish](https://artificialmente.substack.com/p/leccion-26-traducir-libros-completos) shows how to install the skill in Codex, translate a book and check the exported files.

## Roadmap

We’re developing a macOS app and plan to build a native Windows app next. We’re also exploring ways to read a translation alongside the original on a phone. [Translation roadmap](docs/guide.md#roadmap)

## Feedback and contributions

Please [open an issue](https://github.com/deusyu/translate-book/issues) first. Include expected and actual behavior, input format, OS and tool versions, steps to reproduce, and logs or a shareable sample. If you have a patch, include the key changes and test results in the issue. Direct pull requests may be closed in favor of an issue.

[Repository tests](docs/guide.md#testing) · [X](https://x.com/0xdeusyu) · [Telegram](https://t.me/DeusThink) · [Group in Chinese](https://t.me/talkdeusyu) · [Channel in Chinese](https://t.me/lovedesuyu) · [Email](mailto:rainman.deus@gmail.com)

## Star History

If this project helps you translate a book, consider giving it a star on GitHub.

[![Star History Chart](https://api.star-history.com/svg?repos=deusyu/translate-book&type=Date)](https://star-history.com/#deusyu/translate-book&Date)

<details>
<summary>Sponsorship and commercial inquiries</summary>

Support maintenance through [GitHub Sponsors](https://github.com/sponsors/deusyu) or [email us](mailto:rainman.deus@gmail.com) about commercial sponsorship. The project makes no direct model API calls. We do not publish setup guides, base URLs or environment variables for third-party model platforms or API relays in the README or docs.

</details>

---

An independent project inspired by [claude_translater](https://github.com/wizlijun/claude_translater) · [MIT license](LICENSE)
