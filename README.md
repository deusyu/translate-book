# Rainman Translate Book

[![English (current language)](https://img.shields.io/badge/English-97b8dc)](#rainman-translate-book)
[![简体中文](https://img.shields.io/badge/%E7%AE%80%E4%BD%93%E4%B8%AD%E6%96%87-48698b)](README.zh-CN.md)
[![日本語](https://img.shields.io/badge/%E6%97%A5%E6%9C%AC%E8%AA%9E-48698b)](README.ja.md)
[![한국어](https://img.shields.io/badge/%ED%95%9C%EA%B5%AD%EC%96%B4-48698b)](README.ko.md)
[![Русский](https://img.shields.io/badge/%D0%A0%D1%83%D1%81%D1%81%D0%BA%D0%B8%D0%B9-48698b)](README.ru.md)
[![Español](https://img.shields.io/badge/Espa%C3%B1ol-48698b)](README.es.md)
[![Deutsch](https://img.shields.io/badge/Deutsch-48698b)](README.de.md)
[![Français](https://img.shields.io/badge/Fran%C3%A7ais-48698b)](README.fr.md)
[![Português (BR)](https://img.shields.io/badge/Portugu%C3%AAs%20%28BR%29-48698b)](README.pt-BR.md)<br>
[![Website · translate.dyu.sh/en](https://img.shields.io/badge/Website-translate.dyu.sh%2Fen-97b8dc?labelColor=18263a)](https://translate.dyu.sh/en/) [![Guide](https://img.shields.io/badge/Guide-48698b)](docs/guide.md)

`translate-book` is an open-source Agent Skill and CLI toolkit for translating entire books with AI.<br>
Import EPUB, MOBI, AZW3, PDF, DOCX, TXT, Markdown or [another supported format](docs/guide.md#input-formats). Compare the original and translation paragraph by paragraph in bilingual HTML, or export the translation as an EPUB, Word document or PDF.

<p>
<a href="assets/journey/README.md">
  <picture>
    <source media="(max-width: 600px)" srcset="assets/journey/preview-mobile.png">
    <source media="(prefers-reduced-motion: reduce)" srcset="assets/journey/preview.png">
    <img src="assets/journey/staff.gif" alt="Read two passages from Journey to the West. The Monkey King’s staff changes size, but 金箍棒 is the Gold-Banded Staff in both chapters 6 and 88.">
  </picture>
</a>
</p>

**[Read two excerpts from Journey to the West · Chinese to English](assets/journey/README.md)** · [Chinese sample (Markdown)](assets/journey/journey.md?raw=true)

## Quick Start

Install the skill in Claude Code, Codex, Cursor, OpenClaw or another compatible agent. You can also [use the CLI with your own agent](#bring-your-own-agent).

```bash
npx skills add deusyu/translate-book
```

Save [journey.md](assets/journey/journey.md?raw=true) in your working directory and send this request to your agent.

```text
Use translate-book to translate journey.md into English.
Translate 金箍棒 as “Gold-Banded Staff” in both passages.
Include a bilingual HTML page with each paragraph next to its translation.
```

Ask for bilingual output on the first run so the converter can mark paragraph boundaries. When the translation is ready, open the file ending in `_bilingual.html` in `journey_translated/`.

- [How to translate a whole EPUB and check it paragraph by paragraph](https://translate.dyu.sh/en/guides/translate-epub/)
- [Compare four AI tools for translating books](https://translate.dyu.sh/en/guides/book-translation-tools/)
- [How long does a full translation take? Time and token counts for ten runs on one EPUB](https://translate.dyu.sh/en/notes/sleepy-hollow/)

### Compatibility

Your agent must be able to run subagents in parallel. [Install Python 3.9 or later, Pandoc and Calibre](docs/guide.md#requirements) on macOS, Linux or Windows with WSL. Your agent’s model provider may charge for the translation.

[Other installation options](docs/guide.md#install) · [Agent commands and minimal test](docs/guide.md#compatibility) · [Output files](docs/guide.md#outputs) · [Troubleshooting](docs/guide.md#troubleshooting)

## Translate comics and manga

<p>
<a href="https://translate.dyu.sh/demo/comics/">
  <picture>
    <source media="(max-width: 600px)" srcset="assets/comics/preview-mobile.png">
    <source media="(prefers-reduced-motion: reduce)" srcset="assets/comics/in-place.png">
    <img src="assets/comics/tap.gif" alt="Two Japanese speech balloons under a red umbrella, translated into vertical Chinese.">
  </picture>
</a>
</p>

**[Try it · Japanese to Chinese](https://translate.dyu.sh/demo/comics/)**

Tap a speech balloon to read the translation in place. Tap it again to see the original.

[Comic translation](docs/guide.md#comics) requires Pillow and subagents that can read images. Start with a single image, a folder of pages or a CBZ file.

> Use translate-book to translate chapter-1.cbz into English.

Open `book.html` in your browser to read offline. Enable JavaScript to tap the balloons.

## Bring your own agent

Use the [CLI tools](scripts/) to split the book with `convert.py` and identify chunks to translate with `run_state.py plan`. Your agent assigns the work, saves each translation in `output_chunkNNNN.md` and its metadata in `output_chunkNNNN.meta.json`, and updates the glossary and progress after each batch. Run `merge_and_build.py` to validate and export the book.

[Chunk translation instructions](SKILL.md#4-parallel-translation-with-sub-agents) · [Full workflow](docs/guide.md#pipeline)

## Working with long books

- **Pick up where you left off.** Progress is saved per chunk. A new run can reuse translations that are still valid.
- **Revise a name across chapters.** Keep names and terms in a shared glossary. When you change an entry, you can see which chunks it affects before translating them again. See [which chunks need retranslation when you rename the White Rabbit](https://translate.dyu.sh/en/notes/rename/).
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

[![Sponsor](https://img.shields.io/github/sponsors/deusyu?label=Sponsor&logo=github)](https://github.com/sponsors/deusyu)

</details>

---

An independent project inspired by [claude_translater](https://github.com/wizlijun/claude_translater) · [MIT license](LICENSE)
