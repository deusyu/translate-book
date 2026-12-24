# Edition comparisons for issue triage

[editions.tsv](editions.tsv) pins 63 inputs in 24 groups and 5 supporting files. An input is one file. A translation, a second printing or a different format can test a different feature of the same work.

These are opt-in comparisons alongside the [three checked-in books](README.md). The [L9 matrix](TEST-STRATEGY.md#外部样本如何配合-l9) lists which groups to try for each row. A comparison can isolate a single feature without covering the row's language pair, format and genre. Only the catalogue and observations belong in Git. CI does not download the inputs. See the rights notes below before choosing a group. Issue numbers identify related checks, including closed issues. They do not assert that the exact defect is present.

Use **`tier=review`** in [editions.tsv](editions.tsv) to identify every input that must stay local pending a rights review. This includes the three `forallx` PDFs at the root, the four files under `local/` and 29 of the additions below. To cache a verified file, append its `path` to [`tests/.artifacts/corpus/inputs/`](README.md#where-to-keep-books). The path has no bearing on permissions.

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
| `hefty` · L9 row 3 | Ruby annotations and switch fallback | Counting strings in Markdown gave a false positive. Four literal `<ruby>` examples survived as code. A Pandoc readback found zero live annotations. |
| `shell`, `rust` · [#69](https://github.com/deusyu/translate-book/issues/69), [#92](https://github.com/deusyu/translate-book/issues/92) | Fenced shell comments and Cyrillic headings with inline code | On an unchanged copy of the shell chunks, 33 lines start with `#` but `--headings` lists 15. Russian unit testing moves from 4 headings and 8 code fences (pairs) to 5 and 9. Relative chapter links need the rest of the book. |
| `tall` · [#99](https://github.com/deusyu/translate-book/issues/99), [#102](https://github.com/deusyu/translate-book/issues/102) | Same story in six layouts | The 13-page Chinese reader and 8-page imposed booklet have different reading order. The Japanese reader and placeholder edition each yield 20 image files, with 17 vs. 7 distinct hashes. Arabic and English share pages. The wordless edition still has credits. |
| `scrum` · [#7](https://github.com/deusyu/translate-book/issues/7) | English, Simplified Chinese, Traditional Chinese and Arabic | English and Simplified Chinese split. The other two fail in Calibre's `pdf/reflow.py:find_header_footer` with `IndexError: list index out of range`, also with direct `ebook-convert`. The translations are terminology references, not paragraph-aligned answers. |
| `forallx` · [#46](https://github.com/deusyu/translate-book/issues/46) | Screen, accessible and print layouts of revision `fcdb224` | 428 / 721 / 428 pages yield 399 / 669 / 133 chunks. Inspect truth tables and logic symbols before spending translation tokens. |
| `scan` · [#65](https://github.com/deusyu/translate-book/issues/65) | Vertical Chinese facsimile | All 22 pages are images. The sole chunk contains only image references. A successful split supplies no prose without OCR. |

## L9 source checks at `b6c4898`

On 2026-12-22 we screened 41 candidates. Five were controls already covered here or in the repository (the three baseline books, Cai and the published HESS article). The `stable` pymorphy2 export differed from 0.9.1 only in OPF dates. Five files were generated locally. The remaining **30** downloads form the following nine groups.

In the initial screen with `--bilingual`, 14 downloads produced 301 verified source chunks. Four stopped during page-number detection. Twelve had only their original structure checked. The [recheck](#import-regression-checks) below records what changed.

| L9 row | Group and check | First observation |
|---|---|---|
| 2 | `pymorphy2` · `--olang ar` | Russian manual, 68 Cyrillic headings and 85 preformatted blocks with 16 lines beginning with `#`. Inspect `chunk0035`. The OPF says `en`. |
| 3 | `sora` · `--olang de` | Terada's four vertical essays (002342, 002343, 002358, 043077) had 26, 31, 137 and 24 ruby annotations. Base text and readings ran together on import. No semantic endnotes. |
| 5 | `onegin` · OCR control | The 1837 scan contains 316 pages. Text extraction yielded no Cyrillic letters. Use a text edition for page-number checks. |
| 6 | `qgis` · `--olang zh` | Manuals 02, 04, 06 and 07 yielded 31, 39, 49 and 36 images. Standalone ❶ or ❷ caused a `ValueError` during page-number detection in all four. Manuals 06 and 07 also contain four and one tagged tables respectively. |
| 7 | `statistics` and `code-controls` · `--olang de` | The preview lesson retained 11 headings. Its 28-line Source Code paragraph became prose in `chunk0012`. Compare C++ includes, Python comments and the R course's 126 headings. |
| 8 | `ru-notes` and `ru-controls` · `--olang zh` | All 18 Word note references in 22311887 became ordinary superscripts with zero Markdown definitions. It has no Word heading styles or TOC. The eight controls lack native notes. Try 7929614 for Cyrillic heading text. |
| 9 | `accessreading` and `sora` | Three Japanese stories in DOCX and EPUB. All three DOCX files split with `--olang ar`, the AccessReading EPUB of 舞姫 with `--olang de`. The Sora EPUB of 舞姫 has 159 ruby annotations and was checked only at source. |

### Import regression checks

On 2026-12-22 we reran the affected imports in fresh directories on macOS with Python 3.14.6, Calibre 9.5.0, Pandoc 3.9, the default 6,000-character target and `--bilingual`. The new rows in the TSV record the latest verified split (`converted`, 27 files and 675 chunks across both runs) or source inspection alone (`source-only`, the Onegin scan and two AccessReading EPUBs). The original 33 rows retain their historical counts. Compare the input and chunk hashes with the manifest, then read both `input.md` and the ordered chunks back with `pandoc -f markdown -t json`.

| L9 row | What to check after import | Result |
|---|---|---|
| 3 | Count live `ruby` tags separately from code examples and compare base text and readings in order. | All 218 annotations in the four essays survived, with 221 `rt` elements. The essays split into 2, 2, 6 and 1 chunks. The Sora edition of 舞姫 retained 159 annotations. Hefty retained 4 live annotations and the 4 examples. |
| 6 | Run the default PDF import, without an external layout parser. | All four QGIS manuals split into 2, 2, 3 and 2 chunks. They retained 20, 36, 37 and 54 standalone circled step labels respectively. The image counts stayed the same. |
| 7 | Compare the Word Source Code paragraph with the Pandoc `CodeBlock` text. | All 28 lines matched in one block. The lesson retained 11 headings and one table. All three control imports gave byte-identical Markdown to their earlier runs. |
| 8 | Follow each native Word footnote ID to its body and compare the letters and digits in citation order. | All 18 notes in the Russian article and all 14 in each RO-Crate DOCX matched. Each RO-Crate edition now yields 57 chunks, including 8 intact code blocks. All 8 Russian controls yielded zero notes. |

We also copied the source chunks to the output slots for essay 002342, QGIS 07, the statistics lesson and the Russian article. All four produced HTML, bilingual HTML, DOCX, EPUB and PDF. HTML and EPUB retained the essay's 26 annotations, the lesson's code block and 18 resolvable note links and backlinks in the article. The bilingual article contained 36 pairs of note links and backlinks. Calibre's DOCX writer used bookmark links for the notes and flattened the ruby readings. These checks cover import and selected output structures. Translation quality, vertical layout and PDF appearance remain unverified.

For a fresh comparison, set `--temp-root` to a new directory. Resuming a completed conversion keeps its existing chunks. After cleanup the converter can recover an older import only when its recorded hashes and any section plan still match.

### Local derivatives

These five local comparisons stay outside the download list because the URLs supply source text. A freshly generated file needs its own checksum. Keep the same local review precautions as for `tier=review`.

- Row 5 used 12 stanzas of 14 lines from the [Wikisource transcription](https://ru.wikisource.org/w/index.php?oldid=5064711), typeset locally with headers and page numbers. One chunk retained the year 1837. Review transcription credits and terms separately from the scan.
- Row 9 converted Aozora XHTML for [羅生門](https://www.aozora.gr.jp/cards/000879/files/127_15260.html), [檸檬](https://www.aozora.gr.jp/cards/000074/files/424_19826.html), [舞姫](https://www.aozora.gr.jp/cards/000129/files/682_15414.html) and [蜘蛛の糸](https://www.aozora.gr.jp/cards/000879/files/92_14545.html) to DOCX with Pandoc. The local preparation restored JIS X 0213 characters, put readings in parentheses and kept transcription credits. The files yielded 2, 1, 3 and 4 chunks respectively.

## Reproduce a comparison

From the repository root, choose one group. This example downloads the two Altair inputs and their three companion files to a fresh ignored directory. Stop on any size or digest mismatch and review the new edition separately. Keep the paths, as the Markdown uses relative links.

```bash
(
  set -eu
  group=altair
  mkdir -p tests/.artifacts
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

The first 33 inputs (through `scan`) were measured on 2026-12-21, commit `edf30bf`, macOS, Python 3.14.6, Calibre 9.5.0, Pandoc 3.9, default 6,000 characters and `--bilingual`. The default Calibre route and direct Markdown import produced 31 manifests with 2,210 verified source chunks in total. Two inputs failed before splitting. `images` counts files in the extracted directory, including duplicates and logos. A dash means unavailable. These counts are observations for these bytes and tools, not version-independent pass criteria.

Two independent translation runs completed, including glossary, meta merge, run state, HTML, DOCX, EPUB, PDF and bilingual HTML. All four chunks had meta consumed and unchanged run state. Both PDFs used desktop WebEngine.

- `altair/paper.md` → Russian. Three chunks, 11 bilingual pairs, one chart. The EPUB declares `ru` and all four navigation links reach distinct matching documents. This exercises [#90](https://github.com/deusyu/translate-book/issues/90) and Cyrillic labels, but not the same-file fragment case of #92.
- `zh-0001_tall.pdf` → English. One chunk, 49 pairs, 20 image references retained in the EPUB. The source extraction already duplicated the title and placed pictures inside two sentences. The generated English is a test translation of the Chinese edition, not the published English text.

### Expected target (unverified)

Run the challenging PDFs through a layout-aware parser and compare column order, equation numbers, table rows and figure labels against the originals. The two Guide EPUBs still need a separate fix for linked notes. The other inputs have no full translation verdict. Neither the figure recognition step nor the Python 3.9 cleanup path was exercised in the original comparison.

### Drift indicators

Look for changes in clause boundaries around pictures, Russian case endings, and the rendering of recurring Scrum terms. Avoid using exact translation strings as assertions.

## Rights and attribution by group

The catalogue describes selected editions. No underlying work is relicensed by the repository's MIT licence. `terms` is shorthand, including combinations and exceptions. Preserve original credits, prior changes, notices, source URLs and applicable licence links. Identify translation, extraction or other changes when sharing. Check separately credited material, logos and the intended jurisdiction before publication. A paper's external corpus, linked software and datasets are outside this selection.

**Core · 22 inputs.** Prefer these for routine comparisons. Follow [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/legalcode.en) unless specified below. Keep all five `support` rows with their respective inputs.

- `altair` — [Altair: Interactive Statistical Visualizations for Python](https://joss.theoj.org/papers/10.21105/joss.01057), 2018, © Jacob VanderPlas, Brian E. Granger, Jeffrey Heer, Dominik Moritz, Kanit Wongsuphasawat, Arvind Satyanarayan, Eitan Lees, Ilia Timofeev, Ben Welsh, Scott Sievert. [JOSS terms](https://joss.theoj.org/about#content_license) and [submission components](https://joss.readthedocs.io/en/latest/submitting.html#submission-requirements). The [source snapshot](https://github.com/vega/altair/tree/14fcc8893d86703945c58bacb6a398499a8479c1/paper) lists all ten authors. Keep the repository BSD notice. The earlier software archive has a nine-author draft.
- `cai` — Deng Cai, Hai Zhao, Zhisong Zhang, Yuan Xin, Yongjian Wu and Feiyue Huang, [Fast and Accurate Neural Word Segmentation for Chinese](https://aclanthology.org/P17-2096/), © 2017 Association for Computational Linguistics.
- `lid` — Laurie Burchell, Alexandra Birch, Nikolay Bogoychev and Kenneth Heafield, [An Open Dataset and Model for Language Identification](https://aclanthology.org/2023.acl-short.75/), ACL 2023. [ACL's post-2015 policy](https://aclanthology.org/faq/copyright/) covers these ACL publications. Check other publishers separately.
- `ccl` — 郭梦溪、李梦、靳泽莹、吴晓靖、饶高琦、唐共波、荀恩东，[CCL24-Eval 任务 2 总结报告](https://aclanthology.org/2024.ccl-3.9.pdf#page=2). Preserve both 2024 notices for 中国中文信息学会计算语言学专业委员会 and 中国计算语言学大会. The second PDF page specifies CC BY 4.0.
- `crate` — Stian Soiland-Reyes et al., [Packaging research artefacts with RO-Crate](https://doi.org/10.3233/DS-210053). Author-generated manuscripts. [Repository terms](https://github.com/stain/ro-crate-paper#license) cover both formats. Keep the full byline and DOI or repository link.
- `hess` — © 2022 Remko C. Nijzink and Stanislaus J. Schymanski, *Do different projections matter for the Budyko framework?* Both the [preprint](https://doi.org/10.5194/hess-2022-134) and [published article](https://doi.org/10.5194/hess-26-4575-2022) carry the licence on page 1. Preserve the SciPy credit for Table 1.
- `shell` — *The Unix Shell*, episode 6, © [The Carpentries](https://carpentries.org/). [Instructional text CC BY 4.0, example software MIT](https://swcarpentry.github.io/shell-novice/LICENSE.html). Include the supplied licence.
- `rust` — [Rust на примерах](https://github.com/rust-lang-ru/rust-by-example) and [archived translation](https://github.com/rust-lang-ru/rust-by-example-ru), Russian community, © 2014 Jorge Aparicio. Use the MIT option and retain the full identical MIT notice.
- `tall` — *A very tall man*, African Storybook / Storybooks Canada. Cornelius Gulere, illustrations by Catherine Groenewald. [Chinese](https://www.storybookscanada.ca/stories/zh/0001/) by dohliam, [Japanese](https://www.storybookscanada.ca/stories/ja/0001/) by Tomoyo Okuda, [Arabic](https://www.storybookscanada.ca/stories/ar/0001/) by Hanadi Traifeh and Maaouia Haj Mabrouk. Retain the edition's title, illustration and translation credits under [CC BY 3.0](https://creativecommons.org/licenses/by/3.0/). The Japanese PDF title differs slightly from today's website.
- `statistics` — © 2026 Nicholas Elliott Karlson. The [Zenodo record](https://doi.org/10.5281/zenodo.25043378) and the DOCX both specify CC BY 4.0 for the *Applied Statistics with Python and R* preview lesson. The full book is outside this selection.

**Share-alike · 5 inputs.** Retain attribution and use the same applicable licence when sharing adaptations.

- `scrum` — [The Scrum Guide](https://scrumguides.org/download.html), © November 2020 Ken Schwaber and Jeff Sutherland. [CC BY-SA 4.0](https://creativecommons.org/licenses/by-sa/4.0/). Retain the Chinese translation team credits in each edition and Yasser Marey and Zakaria Gaizi for Arabic.
- `hefty` — [IDPF, Hefty Water](https://idpf.github.io/epub3-samples/30/samples.html), 2012, 20230704 release. A feature test for ruby and switch fallback. The collection default is [CC BY-SA 3.0](https://creativecommons.org/licenses/by-sa/3.0/) unless the individual sample states otherwise.

**Review · 36 inputs.** Keep these local for evaluation. Review rights for the specific material and territory before any redistribution, translation publication or external processing. A `+review` suffix flags an outstanding check in this catalogue.

- `forallx` — [forall x: Calgary](https://forallx.openlogicproject.org/), Fall 2021+, P. D. Magnus and Tim Button, additions by J. Robert Loftis and Robert Trueman, adapted by Aaron Thomas-Bolduc and Richard Zach. Keep the full credit chain including Cathal Woods and cover designer Mark Lyall. The book says CC BY 4.0 and identifies material used with permission.
- `guide` — Lauri M. Aesoph, BCcampus Open Education, [Self-Publishing Guide](https://openlibrary-repo.ecampusontario.ca/jspui/handle/123456789/517?mode=full), 2018. The [copyright page](https://openlibrary-repo.ecampusontario.ca/jspui/bitstream/123456789/517/6/Self-Publishing-Guide-1539354469.html) specifies attribution and a free-download notice on every digital page. The book includes separately licensed material, including BY-SA sections.
- `children` — Charles Madison Curry and Erle Elsworth Clippinger, [Children's Literature](https://www.gutenberg.org/ebooks/25545), IDPF excerpt. The OPF specifies US public domain. Check [territorial scope and trademark terms](https://www.gutenberg.org/policy/permission.html).
- `scan` — [三字經, Qing woodblock edition, attributed to 王應麟](https://commons.wikimedia.org/wiki/File:NLC892-312002092952-327946_%E4%B8%89%E5%AD%97%E7%B6%93.pdf), National Library of China. Commons records a mechanical scan of a public domain work. A [public domain mark](https://creativecommons.org/publicdomain/mark/1.0/) is not a worldwide licence.
- `pymorphy2` — Check coverage of the [project's MIT licence](https://github.com/pymorphy2/pymorphy2) for the [0.9.1 manual](https://pymorphy2.readthedocs.io/en/0.9.1/user/guide.html) and its bundled assets.
- `sora` — Four essays by 寺田寅彦 and 舞姫 by 森鴎外. [そらの本棚](https://soranohondana.com/about) refers to the [Aozora guidelines](https://www.aozora.gr.jp/guide/kijyunn.html). Check each text in the target territory and any bundled fonts. Preserve the edition, input and proofreading credits.
- `onegin` — Александр Пушкин, [Евгений Онегин, 1837](https://commons.wikimedia.org/wiki/File:Пушкин._Евгений_Онегин_%281837%29.pdf). Check the Commons public domain statement for the intended territory.
- `qgis` — Japan's 国土交通省 specifies CC BY 4.0 on page 2 of [02](https://nlftp.mlit.go.jp/ksj/manual/QGIS_manual_02.pdf#page=2), [04](https://nlftp.mlit.go.jp/ksj/manual/QGIS_manual_04.pdf#page=2), [06](https://nlftp.mlit.go.jp/ksj/manual/QGIS_manual_06.pdf#page=2) and [07](https://nlftp.mlit.go.jp/ksj/manual/QGIS_manual_07.pdf#page=2). Check third-party basemaps and screenshots separately.
- `code-controls` — The Zenodo records for [C++](https://doi.org/10.5281/zenodo.18374967) and [Python](https://doi.org/10.5281/zenodo.16983754) say CC BY 4.0. Check embedded pictures and the submitted editions. The [R course](https://doi.org/10.5281/zenodo.11209185) specifies CC BY 4.0 and identifies data under [CC BY 2.5 South Africa](https://creativecommons.org/licenses/by/2.5/za/).
- `ru-notes` and `ru-controls` — All nine Zenodo records say CC BY 4.0. Check the original article or book credits against each deposit, including publisher and design credits in [7929614](https://zenodo.org/records/7929614). [Kirill Solovev's manuscript](https://zenodo.org/records/22311887) has no licence statement in its body. Record IDs are in the file names.
- `accessreading` — [AccessReading](https://accessreading.org/ar/about/arsample.html) supplies paired accessibility samples for 芥川龍之介's 蜘蛛の糸, 森鴎外's 舞姫 and the first chapter of 夏目漱石's 吾輩は猫である. Check eligibility and the edition's colophon before use. General redistribution permission remains unverified.

**Excluded from this set.** The [Japanese Kusamakura package](https://raw.githubusercontent.com/IDPF/epub3-samples/20230704/30/kusamakura-japanese-vertical-writing/OPS/package.opf) includes noncommercial audio despite the CC0 text. The [Camosun B1](https://openlibrary-repo.ecampusontario.ca/jspui/handle/123456789/318) and related B2, B3 and E1 PDFs include NC-SA exceptions despite the catalogue label. Free access alone, including an [arXiv deposit](https://info.arxiv.org/help/license/index.html), does not establish rights to redistribute translations.
