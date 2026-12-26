---
name: translate-book-design
description: Design and visually verify translate-book frontend changes, including offline HTML readers, bilingual layout, contents navigation, typography, shared styles and ebook templates. Use for creating, changing or reviewing pages in this repository. Ordinary book translation does not need this workflow.
---

# Translate Book Design

Work from the repository root. Read [DESIGN.md](../../../DESIGN.md) before
changing any frontend. Check the exact source of the affected output.

- Single-language and parallel HTML share `scripts/template.html`. The latter
  adds pair rules and language styles in `scripts/merge_and_build.py`.
- `scripts/template_ebook.html` feeds Calibre. Keep the shared stylesheet and
  [tokens](../../../scripts/design_tokens.py) compatible with static export.
- Use the registry for spacing, type, radii and control measurements. Preserve
  headings, anchor targets, per-column language and pair ordering. Treat the
  checked-in Alice chapter as a published example. Test fresh builds separately.

## Render and correct

From the root, use a Python 3.9+ interpreter with Playwright, Chromium, Pandoc
and Pillow. The overlay checks use the sample's known label positions.
Keep development dependencies out of the default translation
runtime. If needed, install them in a local virtual environment with
`python3 -m pip install playwright pillow` and `python3 -m playwright install chromium`.

```bash
python3 -m unittest discover -s tests -p 'test_design*.py'
python3 -B .agents/skills/translate-book-design/scripts/visual_check.py
```

Use the same interpreter for installation and rendering. On macOS check
`/usr/bin/python3` as well as the Python on PATH before installing anything.
The checker covers 320, 390, 480, 481, 768, 769, 1099, 1100 and 1440 CSS
pixels, a 200% text sample and print media. Each check must
exercise the current source. Add new pages, new component states or a relevant
language fixture to the checker if the existing examples do not exercise them.
For shared styles or export changes, also build a small book through Calibre in
a fresh working directory and verify the affected output files. Check that the
sample's table and code block each retain all ten repetitions of "Wonderland"
after conversion. Inspect the PDF at the right margin.

Open the actual PNGs from the new run. Compare narrow and wide layouts, the
contents panel and print. Check text contrast, gutter symmetry, row alignment,
whitespace around headings and paragraphs, and whether navigation covers
anything a reader needs. Inspect zoomed text, long strings, illustrations,
tables or code when affected. Test keyboard focus and navigation.

Correct failures and visual defects at the token, template or layout source.
Render again and inspect the affected screenshots. Keep the checks sensitive
to the original defect. In a review-only task, report defects without editing.
Finish with the tested sizes, evidence paths and any concrete gaps in coverage.
