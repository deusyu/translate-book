# Edition comparisons for issue triage

[editions.tsv](editions.tsv) pins 33 inputs in 15 groups and 5 supporting files. Six papers account for 11 inputs. The other 22 include books, chapters, guides and one EPUB feature sample. Counting a translation, a second printing or a new file format as a separate **work** would inflate coverage.

These are opt-in comparisons alongside the [three checked-in books](README.md). The [L9 matrix](TEST-STRATEGY.md#33-份样本如何配合-l9) lists which groups to try for each row. A comparison can isolate a single feature without covering the row's language pair, format and genre. Only the catalogue and observations belong in Git. CI does not download the inputs. See the rights notes below before choosing a group. Issue numbers identify related checks, including closed issues. They do not assert that the exact defect is present.

Use **`tier=review`** in [editions.tsv](editions.tsv) to identify every input that must stay local pending a rights review. The `path` column only tells you where to store the file. This rule covers all three `forallx` PDFs at the root as well as the four files under `local/`.

## Choose a pair

| Start with | What to inspect | Observed at `edf30bf` |
|---|---|---|
| `altair` · [#46](https://github.com/deusyu/translate-book/issues/46), [#66](https://github.com/deusyu/translate-book/issues/66), [#102](https://github.com/deusyu/translate-book/issues/102) | Two-page journal PDF vs. Markdown, relative PNG and BibTeX | In the PDF extraction the submission date and licence interrupt the abstract. Markdown keeps the chart and section boundaries. The citation keys remain literal and the references heading has no generated bibliography. |
| `hess` · [#46](https://github.com/deusyu/translate-book/issues/46), [#65](https://github.com/deusyu/translate-book/issues/65) | Hydrology discussion paper vs. article of record | 15 pages, single column with line numbers → 11 pages, two columns. The introduction heading enters the abstract in the final PDF extraction. Figure 2 was revised. Compare reading order and formulae, not byte equality. |
| `cai`, `ccl` · [#66](https://github.com/deusyu/translate-book/issues/66) | Vector figures vs. labelled raster diagrams | Cai has four figures and five tables but yields zero image files. CCL yields two, including Chinese labels and JSON. Check the repeated title characters and the continuation of Table 2. Image recognition cannot recover an absent file. |
| `lid` · [#51](https://github.com/deusyu/translate-book/issues/51), [#102](https://github.com/deusyu/translate-book/issues/102) | ACL v1 and v2, same DOI | Table 3 spans PDF pages 10–13 vs. 11–14. Only v1 ends with the checklist. Use distinct paths, check preserved appendices and source fingerprinting. |
| `crate` · [#49](https://github.com/deusyu/translate-book/issues/49), [#50](https://github.com/deusyu/translate-book/issues/50) | Compare `ro-crate-4f1ce87.docx` with `ro-crate-pdf.pdf` | Both say 8 January 2022, source `4f1ce87`. The DOCX has 14 note references, 630 hyperlinks and 7 SVG assets. In Markdown all 14 references are superscripts, with separate Notes and no Pandoc footnote definitions. `ro-crate-word.docx` is the 10 January revision `c31b82c`, despite sharing an output commit with the PDF. |
| `guide` · [#50](https://github.com/deusyu/translate-book/issues/50), [#88](https://github.com/deusyu/translate-book/issues/88), [#91](https://github.com/deusyu/translate-book/issues/91) | Same Pressbooks export in EPUB 2 and 3 | Both contain 55 linked superscript references and 55 targets. Both yield identical `input.md` with 55 `^\[1\]^`-style markers and zero `[^1]:`-style definitions. The note bodies survive as lists. Keep the synthetic tests for the exact rearnote markup in #88. |
| `children` · [#89](https://github.com/deusyu/translate-book/issues/89) | EPUB 3 navigation in the spine | The hidden 92-entry page list and its heading do not leak as a navigation section. Standalone print numbers such as 169 and 170 remain in the body. |
| `hefty` · L9 row 3 | Ruby annotations and switch fallback | The English EPUB and its Markdown both contain four `ruby` elements, four `rt` elements and one `switch`. Japanese vertical layout needs a separate check. |
| `shell`, `rust` · [#69](https://github.com/deusyu/translate-book/issues/69), [#92](https://github.com/deusyu/translate-book/issues/92) | Fenced shell comments and Cyrillic headings with inline code | On an unchanged copy of the shell chunks, 33 lines start with `#` but `--headings` lists 15. Russian unit testing moves from 4 headings and 8 code fences (pairs) to 5 and 9. Relative chapter links need the rest of the book. |
| `tall` · [#99](https://github.com/deusyu/translate-book/issues/99), [#102](https://github.com/deusyu/translate-book/issues/102) | Same story in six layouts | The 13-page Chinese reader and 8-page imposed booklet have different reading order. The Japanese reader and placeholder edition each yield 20 image files, with 17 vs. 7 distinct hashes. Arabic and English share pages. The wordless edition still has credits. |
| `scrum` · [#7](https://github.com/deusyu/translate-book/issues/7) | English, Simplified Chinese, Traditional Chinese and Arabic | English and Simplified Chinese split. The other two fail in Calibre's `pdf/reflow.py:find_header_footer` with `IndexError: list index out of range`, also with direct `ebook-convert`. The translations are terminology references, not paragraph-aligned answers. |
| `forallx` · [#46](https://github.com/deusyu/translate-book/issues/46) | Screen, accessible and print layouts of revision `fcdb224` | 428 / 721 / 428 pages yield 399 / 669 / 133 chunks. Inspect truth tables and logic symbols before spending translation tokens. |
| `scan` · [#65](https://github.com/deusyu/translate-book/issues/65) | Vertical Chinese facsimile | All 22 pages are images. The sole chunk contains only image references. A successful split supplies no prose without OCR. |

## Reproduce a comparison

From the repository root, choose one group. This example downloads the two Altair inputs and their three companion files to a fresh ignored directory. Stop on any size or digest mismatch and review the new edition separately. Keep the paths, as the Markdown uses relative links.

```bash
(
  set -eu
  group=altair
  dest=$(mktemp -d tests/.artifacts/editions.XXXXXXXX)
  printf 'Inputs in %s\n' "$dest"
  while IFS="$(printf '\t')" read -r key tier lang issues terms rel bytes hash url rest; do
    [ "$key" = "$group" ] || continue
    mkdir -p "$dest/$(dirname "$rel")"
    curl -fsSL --proto '=https' --proto-redir '=https' --max-filesize "$bytes" --max-time 120 "$url" -o "$dest/$rel"
    test "$(wc -c < "$dest/$rel")" -eq "$bytes"
    printf '%s  %s\n' "$hash" "$dest/$rel" | shasum -a 256 -c -
  done < tests/baselines/editions.tsv
  python3 scripts/convert.py "$dest/altair/paper.md" --olang ru --bilingual --temp-root "$dest"
  python3 scripts/convert.py "$dest/joss.01057.pdf" --olang zh --bilingual --temp-root "$dest"
)
```

For a different group, replace the two conversion lines with its paths. Use a fresh temp root for a different parser or target. If comparing extraction, inspect `input.md` before translating. Never run commands embedded in the books.

### Recheck linked notes

For the [footnote comparison](TEST-STRATEGY.md#脚注实测与验收) at `731e9dd`, use the same download loop for `crate` and, after local rights review, `guide`. Replace the two Altair commands with the following inside the subshell.

```bash
case "$group" in
  crate) set -- "$dest/ro-crate-4f1ce87.docx" ;;
  guide) set -- "$dest"/local/Self-Publishing-Guide-*.epub ;;
esac
for book in "$@"; do
  python3 scripts/convert.py "$book" --olang zh --bilingual --temp-root "$dest"
done
```

Match each DOCX `w:footnoteReference` in `word/document.xml` to its ID in `word/footnotes.xml`. In each EPUB resolve the `#footnote-` links within their XHTML files. Compare these pairs with the references and definitions in each `*_temp/input.md`. Check the note text separately. Plain superscripts can survive even when links disappear.

### Measured

On 2026-12-21, commit `edf30bf`, macOS, Python 3.14.6, Calibre 9.5.0, Pandoc 3.9, default 6,000 characters and `--bilingual`. The default Calibre route and direct Markdown import produced 31 manifests with 2,210 verified source chunks in total. Two inputs failed before splitting. `images` counts files in the extracted directory, including duplicates and logos. A dash means unavailable. These counts are observations for these bytes and tools, not version-independent pass criteria.

Two independent translation runs completed, including glossary, meta merge, run state, HTML, DOCX, EPUB, PDF and bilingual HTML. All four chunks had meta consumed and unchanged run state. Both PDFs used desktop WebEngine.

- `altair/paper.md` → Russian. Three chunks, 11 bilingual pairs, one chart. The EPUB declares `ru` and all four navigation links reach distinct matching documents. This exercises [#90](https://github.com/deusyu/translate-book/issues/90) and Cyrillic labels, but not the same-file fragment case of #92.
- `zh-0001_tall.pdf` → English. One chunk, 49 pairs, 20 image references retained in the EPUB. The source extraction already duplicated the title and placed pictures inside two sentences. The generated English is a test translation of the Chinese edition, not the published English text.

### Expected target (unverified)

Run the challenging PDFs through a layout-aware parser and compare column order, equation numbers, table rows and figure labels against the originals. Recheck linked footnotes in the final EPUB when the two superscript cases are handled. The other inputs have no full translation verdict. Neither the figure recognition step nor the Python 3.9 cleanup path was exercised here.

### Drift indicators

Look for changes in clause boundaries around pictures, Russian case endings, and the rendering of recurring Scrum terms. Avoid using exact translation strings as assertions.

## Rights and attribution by group

The catalogue describes selected editions. No underlying work is relicensed by the repository's MIT licence. `terms` is shorthand, including combinations and exceptions. Preserve original credits, prior changes, notices, source URLs and applicable licence links. Identify translation, extraction or other changes when sharing. Check separately credited material, logos and the intended jurisdiction before publication. A paper's external corpus, linked software and datasets are outside this selection.

**Core · 21 inputs.** Prefer these for routine comparisons. Follow [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/legalcode.en) unless specified below. Keep all five `support` rows with their respective inputs.

- `altair` — [Altair: Interactive Statistical Visualizations for Python](https://joss.theoj.org/papers/10.21105/joss.01057), 2018, © Jacob VanderPlas, Brian E. Granger, Jeffrey Heer, Dominik Moritz, Kanit Wongsuphasawat, Arvind Satyanarayan, Eitan Lees, Ilia Timofeev, Ben Welsh, Scott Sievert. [JOSS terms](https://joss.theoj.org/about#content_license) and [submission components](https://joss.readthedocs.io/en/latest/submitting.html#submission-requirements). The [source snapshot](https://github.com/vega/altair/tree/14fcc8893d86703945c58bacb6a398499a8479c1/paper) lists all ten authors. Keep the repository BSD notice. The earlier software archive has a nine-author draft.
- `cai` — Deng Cai, Hai Zhao, Zhisong Zhang, Yuan Xin, Yongjian Wu and Feiyue Huang, [Fast and Accurate Neural Word Segmentation for Chinese](https://aclanthology.org/P17-2096/), © 2017 Association for Computational Linguistics.
- `lid` — Laurie Burchell, Alexandra Birch, Nikolay Bogoychev and Kenneth Heafield, [An Open Dataset and Model for Language Identification](https://aclanthology.org/2023.acl-short.75/), ACL 2023. [ACL's post-2015 policy](https://aclanthology.org/faq/copyright/) covers these ACL publications. Check other publishers separately.
- `ccl` — 郭梦溪、李梦、靳泽莹、吴晓靖、饶高琦、唐共波、荀恩东，[CCL24-Eval 任务 2 总结报告](https://aclanthology.org/2024.ccl-3.9.pdf#page=2). Preserve both 2024 notices for 中国中文信息学会计算语言学专业委员会 and 中国计算语言学大会. The second PDF page specifies CC BY 4.0.
- `crate` — Stian Soiland-Reyes et al., [Packaging research artefacts with RO-Crate](https://doi.org/10.3233/DS-210053). Author-generated manuscripts. [Repository terms](https://github.com/stain/ro-crate-paper#license) cover both formats. Keep the full byline and DOI or repository link.
- `hess` — © 2022 Remko C. Nijzink and Stanislaus J. Schymanski, *Do different projections matter for the Budyko framework?* Both the [preprint](https://doi.org/10.5194/hess-2022-134) and [published article](https://doi.org/10.5194/hess-26-4575-2022) carry the licence on page 1. Preserve the SciPy credit for Table 1.
- `shell` — *The Unix Shell*, episode 6, © [The Carpentries](https://carpentries.org/). [Instructional text CC BY 4.0, example software MIT](https://swcarpentry.github.io/shell-novice/LICENSE.html). Include the supplied licence.
- `rust` — [Rust на примерах](https://github.com/rust-lang-ru/rust-by-example) and [archived translation](https://github.com/rust-lang-ru/rust-by-example-ru), Russian community, © 2014 Jorge Aparicio. Use the MIT option and retain the full identical MIT notice.
- `tall` — *A very tall man*, African Storybook / Storybooks Canada. Cornelius Gulere, illustrations by Catherine Groenewald. [Chinese](https://www.storybookscanada.ca/stories/zh/0001/) by dohliam, [Japanese](https://www.storybookscanada.ca/stories/ja/0001/) by Tomoyo Okuda, [Arabic](https://www.storybookscanada.ca/stories/ar/0001/) by Hanadi Traifeh and Maaouia Haj Mabrouk. Retain the edition's title, illustration and translation credits under [CC BY 3.0](https://creativecommons.org/licenses/by/3.0/). The Japanese PDF title differs slightly from today's website.

**Share-alike · 5 inputs.** Retain attribution and use the same applicable licence when sharing adaptations.

- `scrum` — [The Scrum Guide](https://scrumguides.org/download.html), © November 2020 Ken Schwaber and Jeff Sutherland. [CC BY-SA 4.0](https://creativecommons.org/licenses/by-sa/4.0/). Retain the Chinese translation team credits in each edition and Yasser Marey and Zakaria Gaizi for Arabic.
- `hefty` — [IDPF, Hefty Water](https://idpf.github.io/epub3-samples/30/samples.html), 2012, 20230704 release. A feature test for ruby and switch fallback. The collection default is [CC BY-SA 3.0](https://creativecommons.org/licenses/by-sa/3.0/) unless the individual sample states otherwise.

**Review · 7 inputs.** Keep these local for evaluation. Review rights for the specific material and territory before any redistribution, translation publication or external processing.

- `forallx` — [forall x: Calgary](https://forallx.openlogicproject.org/), Fall 2021+, P. D. Magnus and Tim Button, additions by J. Robert Loftis and Robert Trueman, adapted by Aaron Thomas-Bolduc and Richard Zach. Keep the full credit chain including Cathal Woods and cover designer Mark Lyall. The book says CC BY 4.0 and identifies material used with permission.
- `guide` — Lauri M. Aesoph, BCcampus Open Education, [Self-Publishing Guide](https://openlibrary-repo.ecampusontario.ca/jspui/handle/123456789/517?mode=full), 2018. The [copyright page](https://openlibrary-repo.ecampusontario.ca/jspui/bitstream/123456789/517/6/Self-Publishing-Guide-1539354469.html) specifies attribution and a free-download notice on every digital page. The book includes separately licensed material, including BY-SA sections.
- `children` — Charles Madison Curry and Erle Elsworth Clippinger, [Children's Literature](https://www.gutenberg.org/ebooks/25545), IDPF excerpt. The OPF specifies US public domain. Check [territorial scope and trademark terms](https://www.gutenberg.org/policy/permission.html).
- `scan` — [三字經, Qing woodblock edition, attributed to 王應麟](https://commons.wikimedia.org/wiki/File:NLC892-312002092952-327946_%E4%B8%89%E5%AD%97%E7%B6%93.pdf), National Library of China. Commons records a mechanical scan of a public domain work. A [public domain mark](https://creativecommons.org/publicdomain/mark/1.0/) is not a worldwide licence.

**Excluded from this set.** The [Japanese Kusamakura package](https://raw.githubusercontent.com/IDPF/epub3-samples/20230704/30/kusamakura-japanese-vertical-writing/OPS/package.opf) includes noncommercial audio despite the CC0 text. The [Camosun B1](https://openlibrary-repo.ecampusontario.ca/jspui/handle/123456789/318) and related B2, B3 and E1 PDFs include NC-SA exceptions despite the catalogue label. Free access alone, including an [arXiv deposit](https://info.arxiv.org/help/license/index.html), does not establish rights to redistribute translations.
