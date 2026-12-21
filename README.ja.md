# Rainman Translate Book

[![英語版 README（English）](https://img.shields.io/badge/English-1f6b52)](README.md) [![中国語版 README（中文）](https://img.shields.io/badge/%E4%B8%AD%E6%96%87-1f6b52)](README.zh-CN.md) [![日本語（表示中の言語）](https://img.shields.io/badge/%E6%97%A5%E6%9C%AC%E8%AA%9E-e9c13f)](#rainman-translate-book) [![プロジェクトページ：translate.dyu.sh/en（英語で書かれた 1 ページの紹介）](https://img.shields.io/badge/%E3%83%97%E3%83%AD%E3%82%B8%E3%82%A7%E3%82%AF%E3%83%88%E3%83%9A%E3%83%BC%E3%82%B8-translate.dyu.sh%2Fen_%C2%B7_%E8%8B%B1%E8%AA%9E%E3%81%AE_1_%E3%83%9A%E3%83%BC%E3%82%B8%E7%B4%B9%E4%BB%8B-e9c13f?labelColor=1f6b52)](https://translate.dyu.sh/en/)

Claude Code、Codex、Cursor、OpenClaw をはじめ、Agent Skills に対応したエージェント向けのスキルです。並列サブエージェントを使い、書籍全体（PDF/DOCX/EPUB/Markdown）を任意の言語に翻訳します。

<p align="center">
  <img src="assets/poster/translate-book-poster-en.jpg" alt="translate-book — 書籍まるごとを並列翻訳：チャンクに分割し、8 つの並列サブエージェントで翻訳、検証してから 1 冊の訳書にマージ" width="480">
</p>

> [claude_translater](https://github.com/wizlijun/claude_translater) に着想を得ています。元のプロジェクトはシェルスクリプトをエントリポイントとし、Claude CLI と複数のステップスクリプトを組み合わせてチャンク単位の翻訳を行います。本プロジェクトはそのワークフローを Claude Code、Codex、Cursor、OpenClaw などに対応したエージェントスキルとして再構成し、サブエージェントによるチャンクの並列翻訳、manifest に基づく整合性チェック、再開可能な実行、複数フォーマット出力を 1 本のパイプラインにまとめています。構成も実装も元のプロジェクトと大きく異なるため、fork ではなく独立したプロジェクトです。

---

## 仕組み

```
Input (PDF/DOCX/EPUB/Markdown)
  │
  ▼
Calibre ebook-convert → HTMLZ → HTML → Markdown
  (Markdown input skips Calibre, including files extracted from a PDF)
  │
  ▼
Split into chunks (chunk0001.md, chunk0002.md, ...)
  │  manifest.json tracks chunk hashes and sections copied locally
  ▼
Parallel subagents (8 concurrent by default)
  │  each subagent: read 1 chunk → translate → write output_chunk*.md
  │  batched to respect API rate limits
  ▼
Validate (manifest hash check, 1:1 source↔output match)
  │
  ▼
Merge → Pandoc → HTML (with TOC) → Calibre → DOCX / EPUB / PDF
```

翻訳対象のチャンクごとに、新しいコンテキストウィンドウを持つ独立したサブエージェントが割り当てられます。1 つのセッションで書籍全体を翻訳するときに起きるコンテキストの蓄積や出力の途切れを防ぐためです。

## 特長

- **並列サブエージェント** — バッチごとに 8 つの翻訳エージェントが同時に動き、それぞれのコンテキストは分離されています
- **再開と選択的な再翻訳** — チャンク単位で再開でき、`run_state.json` が用語集の変更に応じた再翻訳を追跡します
- **隣接コンテキスト** — 各チャンクは前後のチャンクの短い読み取り専用の抜粋を参照でき、代名詞や固有名詞の解決に使えます
- **manifest による検証** — SHA-256 ハッシュの追跡により、古い出力や壊れた出力がマージされるのを防ぎます
- **複数フォーマット出力** — HTML（フローティング目次付き）、DOCX、EPUB、PDF
- **オプションの出力設定** — EPUB 表紙の明示指定、一時ディレクトリの親ディレクトリ変更、ユーザー向けのエクスポート別名
- **対訳ページ（オプション）** — 対訳版を頼むと、ビルドは `book_bilingual.html` も作ります。原文の各段落の隣にその訳文が並びます
- **シェルに外部テキストを渡さないコマンド** — スキルのコマンドは固定のテキストだけでできています。書籍のパス、タイトル、その他の本文はファイル経由でスクリプトに渡るため、`$(rm -rf ~).epub` のような名前のファイルでも何も実行されません
- **多言語対応** — 任意の言語コードを指定できます。例：zh、en、ja、ko、fr、de、es、イタリア語の it、地域付きの zh-TW や pt-BR
- **PDF/DOCX/EPUB/Markdown 入力** — 変換の重い処理は Calibre が担います。数式や表の多い PDF は、レイアウトを理解するパーサーで先に Markdown へ抽出できます（[ステップ 1](#ステップ-1変換) を参照）

## 前提条件

- **macOS または Linux** — ネイティブの Windows には対応しておらず、スクリプトは起動するとすぐに停止します。Windows では [WSL](https://learn.microsoft.com/windows/wsl/)（Windows Subsystem for Linux）の中でエージェントを実行してください
- **エージェント実行環境** — Agent Skills に対応し、スキルからサブエージェントを起動できるエージェント（[互換性](#互換性) を参照）
- **Calibre** — `ebook-convert` コマンドが使えること（[ダウンロード](https://calibre-ebook.com/)）
- **Pandoc** — HTML↔Markdown 変換に使用（[ダウンロード](https://pandoc.org/)）
- **Python 3.9 以上**（macOS の Xcode コマンドラインツールに付属する `/usr/bin/python3`（3.9.6）で動きます）と以下のパッケージ:
  - `pypandoc` — 任意（`pip install pypandoc`）。ない場合は `pandoc` コマンドを直接呼び出します
  - `beautifulsoup4` — 任意。目次生成の精度が上がります（`pip install beautifulsoup4`）
- **レイアウトを解析する PDF パーサー** — 任意。数式や表の多い PDF やスキャン画像から Markdown を抽出する際に使えます。対応パーサーは [ステップ 1](#ステップ-1変換) の表を参照してください。

## クイックスタート

### 1. スキルをインストールする

#### Agent Skills に対応した任意のエージェント

```bash
npx skills add deusyu/translate-book
```

どのエージェントにインストールするかを対話形式で尋ねられます。1 つのエージェントにグローバルでインストールするには `-a <agent> -g` を付けます（例: `npx skills add deusyu/translate-book -a cursor -g`）:

| `-a` | インストール先 |
|------|----------------|
| `claude-code` | `~/.claude/skills/translate-book` |
| `codex`、`cursor`、`gemini-cli`、`opencode`、`github-copilot` | `~/.agents/skills/translate-book`（共用） |
| `antigravity` | `~/.gemini/config/skills/translate-book` |
| `openclaw` | `~/.openclaw/skills/translate-book` |

手動でインストールする場合:

```bash
mkdir -p ~/.agents/skills
git clone https://github.com/deusyu/translate-book.git ~/.agents/skills/translate-book
```

Codex、Cursor、Gemini CLI、OpenCode、GitHub Copilot は `~/.agents/skills/` を読み込みます。Claude Code の場合は `~/.claude/skills/translate-book` に clone してください。インストールしたスキルが表示されない場合は、エージェントを再起動してください。

#### プラグインマーケットプレイス（Claude Code、GitHub Copilot CLI）

Claude Code では:

```text
/plugin marketplace add deusyu/translate-book
/plugin install translate-book@translate-book
```

GitHub Copilot CLI では:

```bash
copilot plugin marketplace add deusyu/translate-book
copilot plugin install translate-book@translate-book
```

プラグインとしてのインストールと skills ディレクトリへのインストールは、どちらか一方にしてください。両方あると、エージェントは両方を読み込みます。Claude Code では、プラグインのスキルは `/translate-book:translate-book` で呼び出します。

#### OpenClaw

```bash
openclaw skills install @deusyu/translate-book
```

### 2. 書籍を翻訳する

#### Codex

Codex CLI または IDE 拡張機能で次のように入力します:

```text
$translate-book Translate /path/to/book.pdf into Chinese.
```

依頼内容がスキルの説明に合致すれば、Codex が自動的にスキルを選ぶこともあります。

**コミュニティの活用例**

- [Álex Ochoa さんの解説（スペイン語）](https://artificialmente.substack.com/p/leccion-26-traducir-libros-completos)では、Codex にスキルをインストールし、書籍を翻訳して出力ファイルを確認するまでの手順を紹介しています。
- [Shitao Wu さんの事例（中国語）](https://shitao5.org/posts/ai-book-translation-workflow/)では、Codex で翻訳専用モデルを使って 207 個のチャンクを翻訳し、結果を検証して EPUB を再構築した過程を紹介しています。

#### その他のエージェント

エージェントにこう依頼します:

```text
translate /path/to/book.pdf to Chinese
```

Claude Code と Cursor ではスラッシュコマンドも使えます:

```text
/translate-book translate /path/to/book.pdf to Japanese
```

OpenCode では、依頼文に `@translate-book` を含めます。

変換、分割、並列翻訳、検証、マージ、全出力フォーマットの生成まで、スキルがパイプライン全体を自動で処理します。

#### PDF、EPUB、DOCX、Markdown の一部を原文のまま残す

> `book.docx` を日本語に訳して。表紙、扉、著作権表示、索引は原文のままにして、序文は訳してほしい。まず翻訳範囲を見せて。

既定では全文を翻訳します。個別に指定するほか、「書誌情報は原文のまま」と頼むと、表紙、扉、出版情報を残せます。プレビューには翻訳するチャンク数、ローカルでコピーする範囲と数、確実に識別できなかった項目が表示されます。境界が不明な部分は翻訳します。紙面の目次と索引には原版のページ番号が残ることがあります。リーダーの目次は完成後の見出しから生成します。

原文を残すチャンクは抽出した画像と一緒に元の位置に入り、翻訳、用語の抽出、隣接チャンクの抜粋、図中文字の認識から除外されます。対訳ページではリンクや脚注に影響がなければ原文を一度だけ表示します。変換でレイアウトが変わったり、ページが抜けたりする場合があります。出力 EPUB の表紙画像を別途指定する場合は従来の表紙オプションを使います。

**EPUB での判定。** 新規の全文翻訳と選択翻訳では、扉や中扉としてマークされた箇所を、単独の段落も含めて抽出します。既定では翻訳し、`titlepage` を選ぶと原文を残します。扉に他の内容が混在していても、その中で著作権表示が明示されていれば個別に残せます。

目次の指定がない場合は、「目次」「目录」「目錄」「Contents」などの見出しに章へのリンクだけが続き、リンク先が後続の異なる 3 か所以上にある場合に目次と判定します。「第一章」「第2章」「Chapter I」などに対応します。脚注の定義を含む区画は全体を翻訳します。抽出した HTML に属性の重複、閉じタグの欠落、入れ子の不整合があると選択翻訳は停止します。全文翻訳では Pandoc のエラー回復機能を利用できます。

**DOCX での判定。** Word の段落スタイル（継承元を含む）、アウトラインレベル、改ページ、セクション区切りを参照します。レイアウト上のページ番号では指定できません。Strict Open XML 形式の場合は、先に Word で通常の Word 文書（.docx）として別名で保存してください。選択翻訳では、該当する箇所が見つからなくても冒頭の画像を文書内に残します。

| 原文を残す項目 | Word での判定基準 |
|---|---|
| 表紙（`cover`） | 冒頭に画像が 1 枚だけあり、その直後に明示的な改ページがあるか、次のセクションが新しいページから始まる |
| 扉（`titlepage`） | 冒頭の `Title` と、同じページで直後に続く `Subtitle`、`Author`、`Date` スタイルの段落 |
| 目次（`contents`）と索引（`index`） | `TOC 1`～`TOC 9` または `Index 1`～`Index 9` のスタイルが連続する項目。Word の目次コンテンツコントロール内の目次スタイルの項目も対象 |
| 序文（`preface`）、謝辞（`acknowledgments`）、著作権表示（`copyright`） | 「Foreword」「致谢」などの英語または中国語の最上位見出しに本文が続く箇所。次の最上位見出し、新しいページから始まるセクション、目次・索引・著作権表示の専用スタイルの項目が区切りになります。著作権表示は改ページでも区切れます。`Copyright` スタイルの段落も単独で対象になります |

セクションが次のページ、奇数ページ、偶数ページから始まる場合は改ページとして扱います。現在の位置や次の段から始まる場合は改ページに含めません。序文や謝辞の途中に手動の改ページがあり、直後に通常の段落が続く場合は、プレビューに警告を表示し、その序文や謝辞を丸ごと翻訳します。本文の後にある巻末の謝辞は、文書の末尾まで原文を残せます。

Word の自動目次と索引は、保存時に表示されていた項目のみを取り込みます。フィールドは更新しないため、必要に応じて Word で更新してから保存してください。通常の段落に「Preface」「Index」と書くだけでは認識されません。翻訳対象に残った部分をプレビューで確認してください。

**Markdown（`.md` または `.markdown`）での判定。** 取り込んだテキストを基に範囲を選びます。元のファイルは変更しません。全文翻訳と同じく、冒頭の YAML はメタデータとして読み取って本文から除き、ローカル画像のパスを書き換えます。範囲の判定に Calibre や Pandoc は不要です。

> `book.md` を日本語に訳して。表紙、扉、目次、序文は英語のままにして、まず翻訳範囲を見せて。

判定に使うのは原文の英語・中国語の見出しです。日本語の「まえがき」「あとがき」「謝辞」という見出しや、画像の代替テキストやファイル名にある「表紙」は自動判定の対象外です。

- 表紙画像は冒頭に `![Cover](cover.jpg)` のように単独で置きます。ローカルにコピーできる画像を使い、代替テキストか拡張子を除いたファイル名を「Cover」または「封面」にします。冒頭のレベル 1 見出しが YAML の `title` と一致する場合は、その書名だけを残します。著者名も残すには、冒頭に「Title Page」か「扉页」の見出しを置き、次の同じレベルの見出しまでに著者名を書きます。
- 英語または中国語の見出しの前に空行を入れ、行頭から書きます。先頭に `#` を付けるか、次の行に `=` または `-` を並べます。書名だけがレベル 1 の場合は、各章にレベル 2 を使えます。序文、推薦の辞、著作権表示の終わりは次の同じレベルの見出しで判定します。本文の後にある謝辞と索引は文末まで残せます。
- 目次には異なる項目を 3 つ以上載せ、通常のリストにするか、各行の末尾にページ番号を付けます。リンクを使う場合は、後続の異なる見出しにそれぞれ一意の ID を指定し、すべての項目からリンクします。たとえば `[Chapter 1](#chapter1)` は `## Chapter 1 {#chapter1}` にリンクします。翻訳時も ID とリンク先を維持します。索引の各項目にはページ番号か見出しへのリンクを付けます。
- 目次や索引では、`River, 12` や `序章……3` のように、項目名とページ番号をコンマ、タブ、三点リーダー、または連続する点で区切ります。半角コンマの後には空白を入れてください。`Chapter 3` や `3.2` のように、空白やピリオド 1 つだけで区切った数字はページ番号とみなしません。
- コード、別行立ての数式、引用、HTML ブロック、字下げしたテキスト内の見出しは区切りとして扱いません。境界が曖昧な箇所や脚注の定義を含む箇所は翻訳対象に残るので、プレビューで確認してください。

同じ翻訳範囲を手動で確認するには、リポジトリのルートで次のコマンドを実行します。

```bash
python3 scripts/convert.py book.md --olang ja --preserve-sections cover titlepage contents preface
```

**PDF での判定。** 既定では、Calibre で HTMLZ に変換した後も残る見出しやページ先頭のアンカーを手がかりに、英語または中国語の短い区画を識別します。境界が不明な部分は翻訳するので、プレビューで確認してください。物理ページ番号での範囲指定や元のレイアウトの維持はできません。紙面の目次を残しても PDF のしおりは引き継がれません。リーダーの目次には抽出後も見出しとして残った内容が使われます。

冒頭の独立した画像は、代替テキストが `Cover` または `封面` の場合に表紙と判定します。代替テキストが空の場合は、画像だけのページの直後に扉と識別できるページが必要です。扉の目印は `Title Page` や `扉页` などの見出しとそれに続く著者名などの情報です。書名から判定する場合は、書名と、著者名がある場合はその名前も PDF のメタデータと一致する必要があります。ファイル名だけでは判定しません。

翻訳前にプレビューを確認してください。初回変換時と再開時に、原文を残す範囲ごとにチャンク番号、空白を整理した後の文字数、冒頭と末尾の短い抜粋を表示します。画像だけの場合は `[image]` と表示します。端末のログには原文の抜粋が含まれます。

- 奥付では、版や重版の発行年、本文と挿絵の著作権表示（© を含む）、図書目録のデータ、出版社の URL とサイトの案内など、対になった出版情報を原文のまま残せます。「Reprinted」の後に年が続くか、「Names」や「Title」の欄が目録の形式に合うかを確認し、本文との混同を防ぎます。
- 扉の書名がメタデータと一致すれば、「a novel by rowan lee.」や「A novel by 林一.」のような短い著者表示を原文で残せます。書名の後に「For my parents.」のような献辞が続く場合は、範囲全体を翻訳します。
- 変換時に書式を失った見出しに注意してください。文中の「Preface writers」は残せますが、「Foreword by A. Lee.」「A Note on the Text」、付録、単独の「序」などは次の節の始まりを示すことがあります。三点リーダーの後の見出しや、コロンやセミコロンの後の番号付きの章も確認します。節の境界を検出した場合は候補の範囲全体を翻訳します。句読点のない短い署名が単独の行にある場合も同様です。
- 複数ページにわたる序文は、改ページまでしか原文で残せないことがあります。文の途中でページが変わったと判断した場合は、一文の途中で言語が切り替わらないよう、候補の範囲全体を翻訳します。
- PDF の目次と索引では、`Winter . . . . 5` のように点の間に空白がある形式も認識します。見出しと各項目を識別できることが条件です。扉の書名をメタデータと照合するときは、末尾の独立したページ番号を一つだけ除外します。抽出した数字は出力に残ります。

```bash
python3 scripts/convert.py guide.pdf --olang ja --preserve-sections cover titlepage contents preface
```

Calibre で読み取れるテキストが得られない場合、既定の選択翻訳はエラーで停止し、OCR を勧めます。画像だけの PDF は先に OCR を行うか、文字を読み取れるパーサーを使ってください。`--request` では `preserve_sections` とともに `parser` に `mineru`、`marker`、`docling` のいずれかを指定できます。抽出結果には上記の Markdown の規則が適用されます。次の例を `translate-book-request.json` として保存し、`python3 scripts/convert.py --request translate-book-request.json` を実行してください。

```json
{
  "input": "guide.pdf",
  "target_lang": "ja",
  "temp_root": "marker-work",
  "parser": "marker",
  "preserve_sections": ["cover", "titlepage", "contents", "preface"]
}
```

### 3. 出力を確認する

すべてのファイルは一時ディレクトリ `{book_name}_temp/` にあります。`{book_name}` は書籍のファイル名から英字、数字、`.`、`_`、`-` だけを残したものです（`《三体》（刘慈欣）.epub` なら `三体_刘慈欣_temp/`）:

| ファイル | 説明 |
|------|-------------|
| `output.md` | マージ済みの翻訳 Markdown |
| `book.html` | フローティング目次付きの Web 版 |
| `book.docx` | Word 文書 |
| `book.epub` | 電子書籍 |
| `book.pdf` | 印刷向け PDF |
| `book_bilingual.html` | 原文と訳文を段落ごとに並べた対訳ページ（一時ディレクトリに `bilingual.json` があるときだけ。対訳版を頼むとこのファイルが書かれます） |

## 互換性

このスキルには、スキルからサブエージェントを（チャンクごとに 1 つ）起動できるエージェントが必要です。起動できない場合、スキルはその旨を伝えて停止し、1 つのコンテキストで書籍全体を翻訳することはしません。

| エージェント | 状態 | 呼び出し方 |
|--------------|------|------------|
| Cursor | 検証済み | `/translate-book`、または依頼内容を伝える |
| Claude Code | 従来の対応環境（最小テストは未実施） | `/translate-book`（プラグインの場合は `/translate-book:translate-book`）、または依頼内容を伝える |
| Codex | 検証済み | `$translate-book`、または依頼内容を伝える |
| OpenClaw | 従来の対応環境（最小テストは未実施） | 依頼内容を伝える |
| Antigravity | インストール可、未検証 | 依頼内容を伝える |
| Gemini CLI | インストール可、未検証 | 依頼内容を伝える |
| OpenCode | インストール可、未検証 | `@translate-book`、または依頼内容を伝える |
| GitHub Copilot | インストール可、未検証 | 依頼内容を伝える |

「検証済み」は、そのエージェントが次の最小テストに合格したことを意味します。スキルをインストールし、同梱のベースライン書籍を変換します:

```bash
S=~/.agents/skills/translate-book   # スキルのインストール先
mkdir -p /tmp/tb-smoke && cd /tmp/tb-smoke
python3 "$S/scripts/convert.py" "$S/tests/baselines/diligent-dick/diligent-dick.epub" --olang zh
```

続いてエージェントに次のように依頼します:

```text
Use the translate-book skill. Do not convert again; the temp directory is /tmp/tb-smoke/diligent-dick_temp. Only handle chunk0045 and chunk0046, concurrency=2, skip the glossary step, launch one sub-agent per chunk as in Step 4 of SKILL.md to translate them into Chinese, and stop when done.
```

次の 3 点をすべて満たせば合格です:

1. 対話ログに `python3 "/絶対パス/scripts/chunk_context.py" …` が現れる。`{baseDir}` が実際のパスに解決されたことを示します。
2. `diligent-dick_temp/output_chunk0045*` と `output_chunk0046*` の書き込み時刻が、もう一方のサブエージェントの実行中に収まっている。メインエージェントが順番に翻訳したのではなく、並列に翻訳されたことを示します。
3. `python3 "$S/scripts/merge_meta.py" status diligent-dick_temp` が `malformed_meta_files: 0` を出力する。

「検証済み」でないエージェントで試した方は、エージェント名、バージョン、3 点の結果を添えて issue を開いてください。

## リポジトリのテスト資産

- リポジトリに含まれるベースライン入力は `tests/baselines/<book-id>/` にあります。
- パイプライン全体のテストで生成される出力は `tests/.artifacts/` に置き、コミットしません。
- `scripts/convert.py` はカレントディレクトリの下に `{book_name}_temp/` を書き出すため、生成物がリポジトリのルートに散らからないよう、ベースラインテストは `tests/.artifacts/` の中で実行してください。

### パイプライン全体のベースライン例

```bash
mkdir -p tests/.artifacts
cd tests/.artifacts
python3 ../../scripts/convert.py ../baselines/standard-alice/standard-alice.epub --olang zh
# then run translation via the skill
python3 ../../scripts/merge_and_build.py --temp-dir standard-alice_temp --title "test"
```

## フィードバックとコントリビューション

いきなり pull request を送るのではなく、詳しい GitHub issue を作成してください。本プロジェクトは AI 支援のスキルパイプラインとして保守されており、変更は現在のオーケストレーションルール、chunk/manifest の契約、ベースライン資産、リリース手順と照らし合わせて、メンテナーが把握する 1 つのコンテキストの中で評価する必要があります。

pull request は推奨される貢献方法ではなく、issue に切り替えるために close されることがあります。すでにパッチがある場合は、アイデア、主要な diff、失敗するケース、検証結果を issue に書いてください。メンテナーが実装を書き直したり分割したりしてからマージすることがあります。

役に立つ issue には次の内容を含めてください:

- 現在の動作と期待する動作
- 入力フォーマットと環境（PDF/DOCX/EPUB/Markdown、OS、Python、Calibre、Pandoc のバージョンなど）
- 最小限の再現手順。可能であれば小さなパブリックドメインのサンプル
- 失敗を示すログ、スクリーンショット、生成されたファイル名

## 連絡先

バグ報告や機能要望は、上記のとおり [GitHub issue](https://github.com/deusyu/translate-book/issues) を作成してください。質問やアイデア、その他の話題はこちらからどうぞ:

| チャネル | リンク |
|---------|------|
| X (Twitter) | [@0xdeusyu](https://x.com/0xdeusyu) |
| Telegram | [@DeusThink](https://t.me/DeusThink) |
| Telegram グループ（中国語） | [@talkdeusyu](https://t.me/talkdeusyu) |
| Telegram チャンネル（中国語） | [@lovedesuyu](https://t.me/lovedesuyu) |
| メール | [rainman.deus@gmail.com](mailto:rainman.deus@gmail.com) |

商用スポンサーについては、下の[商用スポンサー](#商用スポンサー)を参照してください。

チャンネルは AI とともに考えたことを記録している場所で、グループはその議論の場です。translate-book に関する質問も歓迎します。

## パイプラインの詳細

### ステップ 1：変換

```bash
python3 scripts/convert.py /path/to/book.pdf --olang zh
```

Calibre が入力を HTMLZ に変換し、それを展開して Markdown に変換したうえで、チャンク（1 つあたり約 6000 文字）に分割します。`manifest.json` には各ソースチャンクの SHA-256 ハッシュが記録され、後の検証に使われます。`source_fingerprint.json` は一時ディレクトリを、それを生成した元ファイルのバイト列、パーサーの設定、翻訳先の言語に結び付けます。元ファイル、パーサーの設定、言語のいずれかを変えて再実行すると、古いチャンクを黙って再利用するのではなく中断します。`source_fingerprint.json` が読めない場合も中断します。フィンガープリント導入以前に作られた一時ディレクトリは、その `config.txt` が同じ名前のファイルと同じ翻訳先の言語を記録していて、今回の実行がパーサーを使わない場合に限り、最初の再実行時に警告付きで引き継がれます。チャンクファイルの名前の下には完全なチャンクしか現れず、`manifest.json` は最後のチャンクの後に書かれます。そのため `manifest.json` があれば、その分割は完了しています。実行のたびにチャンクをこれと照合し、ない場合（変換が途中で止まった場合：中断、kill、ディスクの空き不足）は `input.md` をメモリ上で分割し直した結果と照合します。欠けている、空である、または NUL バイトだけのチャンクには誰の作業も含まれないので、分割し直した結果が `manifest.json` の記録どおりのチャンクであれば（`manifest.json` がなければ常に）書き直し、そうでなければ止まります。`manifest.json` がない場合、分割し直した結果と異なるチャンクがあれば止まります。ある場合、チャンクは手での編集も含めてそのまま使われます。`manifest.json` に載っていない `chunk*.md`、または `manifest.json` がないときに分割し直しても得られない `chunk*.md` があっても止まります。それは本の一部にならないからです。止まるときは理由を示し、何も変更しません。kill された実行は `.chunkNNNN.md.<ランダム文字列>.part` というファイルを残すことがありますが、どの処理も読まないので削除してかまいません。停電やシステムクラッシュの後は、新しい一時ディレクトリで変換し直してください。内容の一部だけを失ったチャンクや `input.md` は検出できません。

HTML → Markdown の段階では、Calibre のマークアップも構造的に整理します。EPUB の脚注（本文中の `<a href="#n1"><sup>1</sup></a>` のようなマーカーリンクと、そこへ戻るリンクで始まる注釈段落の組み合わせ）は Pandoc の脚注（本文に `[^1]`、段落の直後に `[^1]: …`）に変換されます。番号は書籍全体で通しになるため、章ごとの番号がマージ後に衝突することはありません。書籍内リンクはテキストだけが残り、`{lang="…"}` のような span 属性、空のページアンカー、見出しの id は削除されます。ダッシュや引用符は `---` やエスケープされた ASCII 引用符にならず、Unicode のまま残ります。戻りリンクのない注釈（EPUB 3 の `<aside>` 脚注など）は通常の段落のままです。

デフォルトの作業ディレクトリは、カレントディレクトリの下の `{book_name}_temp/` です。`{book_name}` はファイル名の英字、数字、`.`、`_`、`-` だけを残したものなので、このパスはシェルのコマンドに入れても安全です。`--temp-root /path/to/work` を使うと、同じ名前のディレクトリを別の親ディレクトリの下に作れます。このパスに使えるのは英字、数字、`.`、`_`、`-`、`/` だけです。2 つのファイル名が同じ一時ディレクトリ名になる場合は、ディレクトリを作った直後に書き込まれる `source_fingerprint.json` で書籍を見分け、2 冊目は拒否されます。別の `--temp-root` を使ってください。何も変換しないうちに失敗した実行はこのフィンガープリントを取り消すので、設定を直して再実行しても拒否されません。以前のバージョンが元のファイル名のまま付けた一時ディレクトリは、同じ書籍のものと確認できた場合に新しい名前へ変更され、そうでなければそのまま残ります。

スキルは書籍のパスをコマンドに入れません。エージェントが `translate-book-request.json`（キーは `input`、`target_lang`、`temp_root`、`cover`、`parser`、`bilingual`、`preserve_sections`）を書き、`python3 "{baseDir}/scripts/convert.py" --request translate-book-request.json` を実行します。変換に成功すると、`convert.py` はコピーを `<temp_dir>/request.json` に残し（`bilingual` は true のときだけ書き、このフィールドがなければ false です）、リクエストファイルの内容が読み込んだときのままならそれを削除します。手動で実行する場合は、上の位置引数の形がこれまでどおり使えます。

手動で実行する場合は PDF、EPUB、DOCX または Markdown のパスの後に `--preserve-sections cover titlepage copyright contents preface acknowledgments index` を追加し、必要な項目だけを指定します。リクエストファイルには `"preserve_sections": ["contents", "index"]` のように配列で書きます。EPUB では、表紙には裏表紙として明示された箇所、扉には中扉、著作権表示には出版情報とライセンス、序文には推薦の辞も含まれます。導入章は翻訳します。選択翻訳ではページ番号を削除するオプションを併用できません。

**選択翻訳の再開。** 元のファイル、パーサー、翻訳先の言語、選択範囲、チャンクサイズを変更する場合や、全文翻訳と選択翻訳を切り替える場合は、別の `temp_root` を使ってください。キャッシュが揃っていれば、PDF を再解析せずに再開できます。原文のコピー、DOCX の表紙画像、PDF や Markdown で原文を残した区画のローカル画像が欠けた場合は、再変換で元のファイルから復元できます。`--cleanup` 後は再生成した Markdown、選択範囲、保持した画像が保存済みの記録と一致する必要があります。原文を残すチャンク、出力コピー、キャッシュ内の保持画像を編集すると、変換とマージは停止し、編集内容は上書きされません。

**試用版での PDF 選択翻訳。** PDF 選択ルール第 1～4 版では、本文が未翻訳のまま残ったり、出版情報や原文を残すはずの段落が誤って翻訳対象になったりすることがありました。第 5 版では、旧ルールで作成した選択翻訳の再開、翻訳計画の作成、マージを停止します。`--cleanup` の実行後も同様です。新しい `temp_root` で再変換し、プレビューを確認してください。元のディレクトリ、訳文、フィンガープリントは変更せずに残してください。以前の PDF 全文翻訳は引き続き再開できます。

**試用版での Markdown・DOCX 選択翻訳。** 旧ルールで開始した場合は、新しい `temp_root` で再変換してください。Markdown の旧ルールでは、文末の数字をページ番号と誤認して本文を原文のまま残すことがありました。以前の作業ファイルはそのまま残ります。全文翻訳と EPUB のキャッシュは引き続き使えます。

**旧版の EPUB の再開。** v2.3.1 の全文翻訳では、旧版で扉が抜けていても元のチャンクを維持します。`--cleanup` 後は、再生成した Markdown のハッシュが `manifest.json` の記録と一致した場合に限り復元します。抜けていた扉を含める場合や、試用版の古い選択ルールから切り替える場合は、新しい `temp_root` を使ってください。

#### 数式や表の多い PDF：代わりに Markdown を変換する（任意）

Calibre は座標のヒューリスティクスで PDF のテキストを再構成します。普通の文章ならそれで十分ですが、学術書や技術書の PDF では構造が崩れます。数式は断片に分かれ、表は 1 行 1 セルに平坦化され、段組みのページは行が入り混じります。そうした PDF は、まずレイアウトを理解するパーサーで抽出し、出力された Markdown を `convert.py` に渡してください。`.md` / `.markdown` の入力は Calibre を完全にスキップします:

```bash
mineru-kit parse paper.pdf -o paper.md          # 下の表のどのパーサーでも可
python3 scripts/convert.py paper.md --olang zh
```

スキルはパーサーを `convert.py` 経由で実行します。リクエストファイルで `parser` を `mineru`、`marker`、`docling` のいずれかにすると、`convert.py` はパーサーごとに決まった 1 つのコマンド（`mineru-kit parse <pdf> -o <dir>/book.md`、`marker_single <pdf> --output_dir <dir>`、`docling <pdf> --enrich-formula --output <dir>`）を実行します。`<dir>` は `<temp_dir>/parsed/` で、今回の実行が作成し、中の Markdown を変換し終えたら削除するディレクトリです。`parsed/` がすでにある場合は、それに手を付けずに停止します。パーサーが失敗すると、その出力の末尾を表示します。リクエストはほかのパーサー引数を受け付けません。お使いのパーサーのバージョンで追加の引数が必要な場合は、パーサーを自分で実行し、出力された Markdown を上の手順で変換してください。モデルやキャッシュはパーサーが通常置く場所に置かれます。

出力される Markdown が次の規約に沿っていれば、どのパーサーでも使えます:

- **数式**: `$...$` / `$$...$$` の LaTeX。ディスプレイ数式のブロックがチャンクをまたいで分割されることはありません。
- **表**: Markdown のパイプテーブル、または HTML の `<table>`。
- **画像**: Markdown ファイルと同じディレクトリかそのサブディレクトリにあるファイル、または base64 の data URI としてインライン化されたもの。`convert.py` はこれらを `{book_name}_temp/images/` にコピーまたはデコードするため、チャンクに画像データが含まれることはありません。パスがそのディレクトリの外を指す画像（`..`、絶対パス、シンボリックリンクを経由するもの）はコピーされず、`convert.py` は警告を出して参照をそのまま残します。

| パーサー | インストール | 抽出コマンド | Markdown ファイル | 備考 |
|---|---|---|---|---|
| [MinerU](https://github.com/opendatalab/MinerU) >= 4 | `pip install -U "mineru>=4.0,<5"` | `mineru-kit parse paper.pdf -o paper.md` | `paper.md` | CPU のみの basic 構成で約 0.8 GB のモデル |
| [Marker](https://github.com/datalab-to/marker) | `pip install marker-pdf` | `marker_single paper.pdf --output_dir out/` | `out/paper/paper.md` | |
| [docling](https://github.com/docling-project/docling) | `pip install docling` | `docling paper.pdf --enrich-formula --output out/` | `out/paper.md` | `--enrich-formula` を付けないと、数式はすべて `<!-- formula-not-decoded -->` になります。認識されるのは独立した行の数式だけで、インライン数式はプレーンテキストのままです |

どのパーサーも初回実行時に ML モデルをダウンロードし、CLI はバージョンによって変わり（フラグが拒否されたら `--help` を確認してください）、ライセンスもそれぞれ異なります。パーサーが落とした数式や画像のプレースホルダー（`<!-- formula-not-decoded -->`、`<!-- image -->`）が Markdown に残っていると、`convert.py` は警告を出します。翻訳の前に、警告が示すフラグを付けて抽出し直してください。インライン数式を含む文書には MinerU か Marker を使ってください。docling が残すのは独立した行の数式だけです。独立した行の数式がいくつもあるのにインライン数式が一つもない場合も、`convert.py` は警告を出します。

YAML フロントマター（`title`、`author`、`lang`）は `config.txt` に反映され、翻訳には送られません。フロントマターがない場合は、先頭の `#` 見出しが `original_title` になります。一時ディレクトリは Markdown ファイル名にちなんで命名されるため、`paper.md` なら `paper_temp/` です。そのディレクトリが `paper.pdf` から作られたものであれば、`convert.py` はソースのフィンガープリント不一致で止まります。別の `--temp-root` で変換するか、不要になった古い一時ディレクトリを削除してください。`--strip-page-numbers` と `--detect-page-numbers` は Calibre 経由で全文翻訳する場合のみ使えます。

ビルド時、Pandoc は `$...$` / `$$...$$` を MathML としてレンダリングします。そのため数式は `book.html` と `book.pdf` で組版され、`book.epub` でも MathML に対応したリーダーなら組版されます。Calibre の DOCX 出力は MathML を組版できないため、DOCX では数式が平坦なテキストとして表示され、その後に TeX のソースが続きます。

### ステップ 1.5：用語集（チャンク間の用語の一貫性）

各チャンクは新しいコンテキストのサブエージェントが翻訳するため、100 チャンクの書籍では同じ固有名詞の訳が複数に揺れることがあります。これを防ぐため、スキルは翻訳の前に用語集を作ります:

1. 5 つのチャンク（最初、最後、中間から等間隔に 3 つ）をサンプリングします。
2. 固有名詞と繰り返し登場する専門用語を抽出し、正規の訳語を決めます。
3. `<temp_dir>/glossary.json` に書き出します（手で編集できるスキーマは以下のとおり）。
4. `python3 scripts/glossary.py count-frequencies <temp_dir>` を実行して用語ごとの出現頻度を埋めます（ASCII の用語は単語境界の正規表現を使うため `cat` が `category` にマッチすることはありません。CJK の用語は部分文字列で照合し、CJK 1 文字だけの用語は拒否されます。別名の出現は、それが属する用語にカウントされます）。
5. オーケストレーターはチャンクごとに `python3 scripts/glossary.py print-terms-for-chunk <temp_dir> chunkNNNN.md` を呼び出し、得られた 3 列（`原文 | 别名 | 译文`）の Markdown 表を、そのチャンクのプロンプトに守るべき制約として注入します。選ばれる用語 =（そのチャンクに原語またはいずれかの別名が登場する用語）∪（書籍全体で出現頻度上位 N 件）。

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

既存の v1 の `glossary.json` は、最初の読み込み時に自動で v2 にアップグレードされます。v2 では、同じ表記（原語または別名）が 2 つの異なる用語に現れることを禁止しています。v1 のファイルに多義的な重複原語がある場合、アップグレードは曖昧さ解消を求めるメッセージとともに中断します。ファイルを手で修正してから再読み込みしてください。

訳語を直したいときは、実行の合間に `glossary.json` を編集します。既存の `glossary.json` が上書きされることはないので、一から作り直したい場合は削除してください。`scripts/run_state.py` は各チャンクがどの用語を使ったかとその `target` を記録するため、後の実行で用語集を編集したときに再翻訳されるのは、主に編集した用語が現れるチャンクです。中国語・日本語・韓国語（`output_lang` の主サブタグで判定）では、それらのチャンクの出力を編集した用語と照合します。`target` が空白か、漢字・仮名・ハングル音節の 1 文字だけのものは照合できないので再翻訳します。その他の言語、または `output_lang` が読めない場合は、照合せずにそれらのチャンクを再翻訳します。新しい別名、大文字小文字、旧バージョンで書かれた記録などの細則は SKILL.md の Step 3.7 の前にあります。

### ステップ 2：翻訳（並列サブエージェント）

スキルはサブエージェントをバッチ単位で起動します（デフォルトは同時 8 つ）。各サブエージェントは:

1. ソースチャンクを 1 つ読み込みます（例: `chunk0042.md`）
2. 対象言語に翻訳します
3. チャンクごとの用語表と、前後のチャンクの短い読み取り専用の抜粋を使います
4. 結果を `output_chunk0042.md` に書き出します
5. 用語集へのフィードバック用に、観察結果を `output_chunk0042.meta.json` に書き出します

サブエージェントを起動する前に、`scripts/run_state.py plan <temp_dir>` が、翻訳が必要なチャンク、状態の記録だけが必要な既存出力、変更のないチャンクを判定します。`--retranslate-untracked` は、既存の出力を現在の用語集で強制的に処理し直したい古い一時ディレクトリを引き継ぐときにだけ使ってください。実行が中断された場合、再実行すると有効な出力ファイルがあり状態も最新のチャンクはスキップされます。失敗したチャンクは自動的に 1 回だけ再試行されます。

### ステップ 3：マージとビルド

```bash
python3 scripts/merge_and_build.py --temp-dir book_temp --title "translated title"
```

オプションの出力フラグ:

```bash
python3 scripts/merge_and_build.py --temp-dir book_temp --title "translated title" --cover cover.jpg --export-name "translated-title"
```

`--title` はリーダーのページヘッダーに表示されるメタデータのタイトルになるため、書名号（`《》`）や引用符を付けずに渡してください（外側の `《》` は取り除かれます）。`--cover` は、指定した画像を EPUB を生成する Calibre のステップに渡します。`--export-name` は、パイプラインの正規の成果物 `book.*` を残したまま、`translated-title.epub` のような別名のコピーを作ります。`book_doc`、`book_bilingual`、`input`、`output` という名前（大文字小文字を区別しない）は予約されており、HTML の別名が一時ディレクトリ内の `book_doc.html`、`book_bilingual.html`、`input.html`、`output.html` を上書きしてしまうため、ビルド前に拒否されます。

スキルはこれらをコマンドラインで渡しません。タイトルや名前は本文と同じ扱いだからです。エージェントは翻訳後のタイトル、エクスポート名、上書きする著者を一時ディレクトリの `title.txt`、`export_name.txt`、`author.txt` に書き、`merge_and_build.py --temp-dir <temp_dir>` を実行します。フラグがなければスクリプトがこれらのファイルを読みます。`--cover` がなければ、`<temp_dir>/request.json` に書かれた表紙画像を使います。

マージの前に、スクリプトは次の点を検証します:
- すべてのソースチャンクに対応する出力ファイルがあること（1:1 の対応）
- ソースチャンクのハッシュが manifest と一致すること（古い出力がないこと）
- 空、空白のみ、または読み取れない出力ファイルがないこと。空白だけのチャンクがあると、その内容を黙って落とすのではなくマージを中断します
- すべての出力チャンクが、ソースチャンクの脚注マーカー（`[^N]` と `[^N]:`）を保持していること。参照や注釈が宙に浮くことはありません

その後: マージ → Pandoc で HTML → 目次を挿入 → Calibre で DOCX、EPUB、PDF を生成。

**対訳ページ。** 対訳版を頼むと、スキルはリクエストに `"bilingual": true` を書き（コマンドラインでは `convert.py --bilingual`）、`convert.py` はチャンクのトップレベルの各ブロック（段落、見出し、リスト、表、コードブロック。コードブロック、`:::` のフェンス div、HTML ブロック、複数行の表の内側には決して入れません。水平線と、罫線の行で始まる表には独自のマーカーを入れず、前のブロックに含めます）の上に `<!-- tb:0001.002 -->` のようなマーカー行を入れ、マーカーを入れたチャンクを `<temp_dir>/bilingual.json` に記録します。マーカー行を除くと、チャンクはマーカーなしで分割したものとまったく同じです。翻訳者は各マーカーをその段落の訳文の上に残し、`bilingual.json` のある一時ディレクトリはビルドのたびにマーカーで原文と訳文を組にして `book_bilingual.html` を作ります。広い画面では 2 段組、狭い画面では原文の下に訳文が並び、章の目次が付きます。`bilingual.json` のない一時ディレクトリはこれまでどおりビルドし、チャンクから何も取り除きません。書籍にもともとあるマーカーのような文字列もそのままです。両側とも同じ画像だけのブロックは 2 段にまたがって 1 回だけ表示し、alt テキストは訳文側のものを使います。訳文でマーカーが失われた、増えた、または動いたチャンクは丸ごと 1 組になります。コードブロック、フェンス div、表、HTML 要素が複数の組にまたがるチャンクも丸ごと 1 組になり（次のチャンクにまたがる場合はそれとまとめて 1 組）、ビルドはそれらを理由とともに一覧にします。`30|<!-- tb:0001.002 -->` のように行番号の付いたマーカー行もそのまま組にし、マージでは行番号ごと行全体を取り除きます。行番号を写した翻訳者はほかの行にも残しているかもしれないので、ビルドはそのようなチャンクを一覧にします。マージでは `bilingual.json` にあるチャンクのマーカーだけを取り除くので、`output.md` とほかのすべての成果物はマーカーなしのときと同じです。対訳ページが OK になるのは、原文側がすべての原文チャンクを、訳文側が `output.md` 全体を含み、タグがすべて閉じているときだけです。そうでなければ理由を添えて FAILED になり、以前の対訳ページはそのまま残ります。対訳ページには Pandoc が必要で、ない場合は SKIPPED になります。ビルドのたびにチャンクから作り直すため、部分修正と同じく `--cleanup` の後は作れません。一時ディレクトリは分割したときの形を保ちます。マーカーなしで分割したものは、あとで対訳を頼んでもチャンクを保ち、対訳ページはチャンク単位で組にします。マーカー付きで分割したものはマーカーを保ちます。一度対訳を頼むと一時ディレクトリに `bilingual.json` ができ、その後のリクエストの内容にかかわらずビルドは対訳ページを作ります。対訳版の DOCX、EPUB、PDF はありません。

ビルドの最後に形式ごとの結果が一覧表示されます。OK は、そのビルドで生成した形式か、ファイルがすでにあり、生成元の HTML、画像、カバーより古くない形式です。後者のファイルはそのまま残します。SKIPPED は、生成が必要なのに必要なプログラム（DOCX、EPUB、PDF には Calibre、対訳ページには Pandoc）がインストールされていない形式か、組にするチャンクがない対訳ページです。すべての形式が OK か SKIPPED なら、ビルドは 0 で終了します。FAILED は、その形式を生成できなかったことを示します。ビルドは理由を表示し（Calibre で作る形式では最後に Calibre の出力の末尾）、生成できた形式は残したまま、状態 3 で終了します。各変換の制限時間は `book_doc.html` の大きさで決まり、1 MB あたり 240 秒、最短 10 分です（1216 チャンクのテスト用書籍では約 24 分で、その PDF の生成には実際には約 5 分かかりました）。ビルドは変換を始める前にこの制限時間を表示します。ずっと遅いマシンでは、それでもタイムアウトすることがあります。PDF の生成に失敗すると一度だけ再試行します。タイムアウト、SIGTERM、SIGHUP、macOS のサンドボックス内での WebEngine の異常終了は再試行の対象外です。Calibre は各形式を作業ディレクトリに書き出し、完成してから正式な名前に変更されるため、変換に失敗しても `book.*` ファイルが新しく作られたり、途中まで書かれたり、置き換えられたりすることはありません。変換を断念するとき（タイムアウト、失敗、Ctrl+C によるビルドの中断）は、Calibre が起動したプロセスをすべて終了させてから、作業ディレクトリを削除し、次の形式に進みます。予期しないエラーの直後のごく短い瞬間にシグナルが届いた場合に限り、それらのプロセスがバックグラウンドに残ることがあります。`ebook-convert` は PATH 上のものを PATH の順にすべて試し、次に Calibre の一般的なインストール先を探します。探すのはビルドごとに 1 回だけです。

ビルド後も中間ファイルは一時ディレクトリに残るため、問題のある数か所を直すのに書籍全体を再翻訳する必要はありません。該当する `output_chunkNNNN.md` を編集して `python3 scripts/run_state.py record <temp_dir> chunkNNNN` を実行するか、そのファイルを削除してスキルを再実行し、再翻訳させます。`record` はそのチャンクを現在の用語集とソースに一致するものとして記録するので、先に `python3 scripts/run_state.py plan <temp_dir>` を実行してください。用語集やソースの変更によってそのチャンクが再翻訳の対象になっている場合は、その変更も編集に反映するか、代わりに再翻訳します。ソースチャンク自体を編集した場合は、`manifest.json` に変更が記録されるよう先に `convert.py` を再実行してください。そうしないとマージは "Source changed since splitting" で停止します。この再実行では `--strip-page-numbers` などのページ番号フラグを付けないでください。チャンクが存在すると、それらのフラグはチャンクを捨てる代わりに `convert.py` を止めます。再実行では、翻訳後に用語が変わった他のチャンクが再翻訳の対象に並ぶこともあります。その場合、スキルは再翻訳する前に確認します。最後に `merge_and_build.py` を再実行します。`output.md` より新しいチャンクがあれば再マージし、出力を作り直します。`output.md` 自体は編集しないでください。以降の再マージでチャンクから作り直されます。`--cleanup` は `chunk*.md`、`output_chunk*.md`、`input.*`、`output.html` を完全に削除するため、こうした修正はできなくなります。書籍を仕上げ終えたときだけ使ってください。

**注意:** `{book_name}_temp/` は 1 回の翻訳実行のための作業ディレクトリです。タイトル、著者、テンプレート、画像アセットを変更する場合は、新しい一時ディレクトリを使うか、再実行の前に `python3 scripts/merge_and_build.py --temp-dir book_temp --delete-outputs` を実行してください（以前のビルドが `build_outputs.json` に記録し、その後変更されていない最終成果物 `book.html`、`book_doc.html`、`output.html`、`book.docx`、`book.epub`、`book.pdf`、`book_bilingual.html` と `--export-name` のコピーを削除し、チャンクと翻訳は残します。これらの名前のほかのファイル、たとえば記録を残さない旧バージョンが作った成果物や、その後編集したファイルは、理由を示して残し、エラーで終了します。それらを自分で削除または移動してから、もう一度実行してください）。出力言語を変える場合は翻訳し直しになるため、新しい一時ディレクトリを使ってください。

## プロジェクト構成

| ファイル | 役割 |
|------|---------|
| `SKILL.md` | エージェントスキルの定義 — パイプライン全体をオーケストレーションします |
| `.claude-plugin/marketplace.json` | Claude Code と GitHub Copilot CLI 向けのプラグインマーケットプレイス定義（単一プラグイン、source は `./`） |
| `scripts/convert.py` | Calibre の HTMLZ 変換、PDF パーサー、Markdown の直接取り込みで Markdown チャンクを作成 |
| `scripts/manifest.py` | チャンクの manifest: SHA-256 の追跡とマージ時の検証 |
| `scripts/glossary.py` | 用語集の管理: 用語を統一するためのチャンクごとの用語表 |
| `scripts/chunk_context.py` | サブエージェントのプロンプト用の、前後チャンクの読み取り専用抜粋 |
| `scripts/meta.py` | チャンクごとのサブエージェント観察ファイル（`output_chunkNNNN.meta.json`）のスキーマ |
| `scripts/merge_meta.py` | バッチ境界でのマージ: サブエージェントの観察結果 → 正規の用語集 |
| `scripts/run_state.py` | 選択的再翻訳のプランナーと `run_state.json` の記録 |
| `scripts/sections.py` | EPUB の区画検出と選択翻訳に共通の境界チェック |
| `scripts/docx_sections.py` | Word のスタイル、見出し、改ページ、セクション区切りを基に DOCX の区画を検出 |
| `scripts/docx_input.py` | Calibre での変換用に DOCX の一時コピーに区画の境界を記入 |
| `scripts/markdown_sections.py` | 取り込んだ Markdown から表紙、扉、章の境界、目次リンクを検出 |
| `scripts/pdf_sections.py` | Calibre の HTMLZ に残る見出しとページ先頭のアンカーから PDF の区画を識別 |
| `scripts/bilingual.py` | 対訳ページ用の段落マーカーと、それによる原文と訳文の組み合わせ |
| `scripts/merge_and_build.py` | チャンクのマージ → HTML → DOCX/EPUB/PDF |
| `scripts/calibre_html_publish.py` | フォーマット変換用の Calibre ラッパー |
| `scripts/calibre_runner.py` | Calibre の `ebook-convert` を探し、実行し、タイムアウト、失敗、中断のあとに Calibre が起動したプロセスをすべて終了させる |
| `scripts/template.html` | フローティング目次付きの Web 用 HTML テンプレート |
| `scripts/template_ebook.html` | 電子書籍用 HTML テンプレート |
| `tests/baselines/` | パイプライン全体のテスト用にリポジトリに含めたベースライン書籍 |
| `tests/.artifacts/` | パイプライン全体のテスト出力（git 管理外） |

## トラブルシューティング

| 問題 | 対処 |
|---------|----------|
| `Calibre ebook-convert not found` | Calibre をインストールし、`ebook-convert` が PATH に含まれていることを確認してください |
| `Calibre's ebook-convert is installed but does not run` | `ebook-convert --version` がエラーになったか、10 秒以内に応答しませんでした。メッセージには見つかった各 `ebook-convert` と問題の内容が示されます。このコマンドを自分で実行して原因を確認するか、Calibre を再インストールしてください |
| 大きな書籍で `.pdf: FAILED (timed out)` | 一部の Linux ディストリビューションの Calibre パッケージ（Ubuntu 24.04 の Calibre 7.6.0 など）は、約 1000 チャンクの書籍でレンダラーのメモリが尽き、タイムアウトまで止まったままになります。[calibre-ebook.com](https://calibre-ebook.com/download_linux) から Calibre をインストールし、その `ebook-convert` を PATH の先頭に置いて、`merge_and_build.py` をもう一度実行してください。メモリを多く使います。1216 チャンクのテスト用書籍では約 9 GB でした |
| `Manifest validation failed` | 分割後にソースチャンクが変更されています — `convert.py` を再実行してください |
| `was created from different source bytes` | 一時ディレクトリが別のソースファイルのものか、別の書籍のファイル名が同じ一時ディレクトリ名になっています — 別の `--temp-root`（スキルのリクエストファイルでは `temp_root`）で変換してください |
| `temp_root ...: the part ... has characters other than letters, digits ...` | 一時ディレクトリのパスはシェルのコマンドに入るため、英字、数字、`.`、`_`、`-`、`/` しか使えません。そうしたディレクトリを選ぶか、`--temp-root` を指定しないでください |
| `... is a symlink, and translate-book never renames a symlink` | 以前のバージョンがこの書籍用に作った一時ディレクトリがシンボリックリンクです。リンク先のディレクトリを新しい名前へ自分で移すか、別の `--temp-root` で変換してください |
| `... already exists and is not known to hold this book's conversion` | この書籍の以前の実行は古い一時ディレクトリ名の下にあり、新しい名前はすでに使われています。新しい名前のディレクトリの名前を変えるか移動するか、別の `--temp-root` で変換してください |
| `unexpected file 'chunk1.md'`（または他のチャンクに似た名前） | 一時ディレクトリに、チャンクに見えるのに `chunk0001.md` の形の名前ではないファイルがあります。名前にシェルの構文が含まれている可能性があるため、シェルのコマンドではなくファイルマネージャーで名前を変えるか移動してください |
| `source_fingerprint.json cannot be read`、または `... is not empty and holds no translate-book conversion` | 一時ディレクトリに、`convert.py` がこの本のものと確認できない内容があります。解析できないかフィールドが欠けたフィンガープリント、または `convert.py` が書いていないファイルです。そこは何も変更されません。別の `--temp-root` で変換してください |
| `... parsed already exists` | 今回の実行が作成したのではない `parsed/` ディレクトリが一時ディレクトリにあります。`convert.py` はそれを使いも変更もしません。名前を変えるか移動してから、もう一度実行してください |
| 変換後に PDF の数式や表が崩れる | [ステップ 1](#ステップ-1変換) の表からパーサーを選び、別の `temp_root` を使ってください。自分で Markdown を抽出し、新しい `--temp-root` で `.md` ファイルを変換することもできます。 |
| `formula(s) were not decoded` / `image(s) were exported as placeholders` | パーサーがその内容を落としています — 警告が示すフラグを付けて抽出し直し、一時ディレクトリを削除してから `convert.py` を再実行してください |
| `display formula(s) but no inline math` | パーサーがインライン数式をプレーンテキストにしています（docling の標準パイプラインはそうなります）— MinerU か Marker で抽出し直し、一時ディレクトリを削除してから `convert.py` を再実行してください。文書にもともとインライン数式がなければ無視してかまいません |
| `pandoc left N formula(s) as raw TeX` | pandoc がその LaTeX を解析できず、数式が `$$...$$` のまま表示されます — 警告に表示された断片を含む `output_chunk*.md` を修正し、`merge_and_build.py` を再実行してください |
| `Blank output` / `Empty output` | サブエージェントが空白のみ、または空のチャンクを書き出しました — スキルを再実行して再翻訳してください |
| `Missing source chunk` | ソースファイルが削除されています — `convert.py` を再実行してください。分割後に編集されていないチャンクなら書き直されます |
| `chunkNNNN.md ... is not the chunk of that name that this run splits off ...` | `manifest.json` がなく、そのチャンクが `input.md` を分割し直した結果と異なります（編集された、途中で切れている、別のチャンクサイズで分割された）。自分のファイルでなければ一時ディレクトリの外へ移して `convert.py` を再実行し、そうでなければ別の `--temp-root` で変換してください |
| `chunkNNNN.md ... is not a chunk of ... input.md: this run splits it into N chunks` | `manifest.json` がなく、`input.md` を分割し直した結果にその名前のチャンクがありません。ファイルを一時ディレクトリの外へ移して `convert.py` を再実行してください。この本の以前の分割で作られたものなら、別の `--temp-root` で変換してください |
| `chunkNNNN.md ... is not listed in manifest.json` | 完了した分割はそのチャンクを書いておらず、`merge_and_build.py` は `manifest.json` に載っているチャンクだけをマージするので、本には含まれません。一時ディレクトリの外へ移して `convert.py` を再実行してください |
| `chunkNNNN.md ... cannot be written again` | `manifest.json` に載っているチャンクが欠けている、空である、または NUL バイトだけで、分割後に編集されていたため、分割し直しても元に戻せません。ファイルを戻すか、別の `--temp-root` で変換してください |
| `manifest.json is not a regular file` / `manifest.json lists no chunks` | このような `manifest.json` を書く分割はありません。一時ディレクトリの外へ移して `convert.py` を再実行してください |
| 翻訳が途中で終わっている | スキルを再実行してください — 止まったところから再開します |
| ビルド後に数か所だけ直したい | `output.md` ではなく該当する `output_chunkNNNN.md` を直し、`merge_and_build.py` を再実行してください（[ステップ 3](#ステップ-3マージとビルド) を参照） |
| タイトル、テンプレート、アセットを変えたのに出力が更新されない | `python3 scripts/merge_and_build.py --temp-dir book_temp --delete-outputs` を実行してから、`merge_and_build.py` を再実行してください |
| `--delete-outputs` がファイルを残してエラーで終了した | ビルドが記録し、その後変更されていない成果物だけを削除します。残したファイルとその理由はすべて表示されます。それらを自分で削除または移動してから、もう一度実行してください |
| PDF 本文中のページ番号を取り除きたい | Calibre 経由の PDF 全文翻訳では、昇順に並ぶページ番号を自動で削除し、西暦などの単独の数字は残します。EPUB と DOCX では既定で数字だけの行を残します。Calibre 経由の全文翻訳では `--detect-page-numbers` で EPUB や DOCX のページ番号を検出でき、`--strip-page-numbers` で西暦や章番号も含めて数字だけの行をすべて削除できます。いずれも新しい `--temp-root` を使ってください。選択翻訳では両方の指定を禁止し、抽出後に残った数字だけの行を維持します。Calibre が抽出時に一部のページ番号を削除している場合があります。 |
| `output.md exists but manifest invalid` | 古い出力です — スクリプトが自動で削除して再マージします |
| `Glossary upgrade rejected: duplicate source` | v2 では、2 つの用語が同じ原語や別名の表記を共有できません。`glossary.json` を編集して曖昧さを解消し（例: 一方の原語を `Apple` から `Apple (Inc.)` に変える）、再読み込みしてください。 |
| macOS の Codex サンドボックスで PDF を出力する | Calibre の設定先を指定していない場合は、作業ディレクトリを使います。テキスト中心の本は同じ Calibre に付属の `calibre-debug` と Qt でオフスクリーン出力できます。改ページ位置が変わる場合があり、章のしおりは付きません。画像、表、MathML を含む本には WebEngine が必要です。`.pdf: FAILED (macOS sandbox)` と表示されたら、グラフィックサービスへのアクセスが許可されたデスクトップ環境で、同じ一時ディレクトリを指定してビルドを再実行します。翻訳はそのまま使えます。 |
| PDF の生成に失敗する | Calibre が PDF 出力に対応した状態でインストールされていることを確認してください |

## ロードマップ

[issue #7](https://github.com/deusyu/translate-book/issues/7)（チャンク間での名前や用語の不一致、代名詞や性別の誤り）は 2026 年 6 月にクローズし、フェーズ 1〜3 はリリース済みです。現在のパイプラインは、高頻度の固有名詞、別名や綴りの揺れ、隣接チャンクの代名詞コンテキスト、用語集変更後の選択的再翻訳に対応しています。書籍全体を使った実地検証は、今後の品質チェックとして残っています。計画は、それぞれ独立してリリースできる 4 つのフェーズです。

### 設計原則

- **帳簿付けはスクリプト、意味的なマージは LLM。** 状態、スキーマ、重複排除、ハッシュ、IO は決定的な Python で処理します。命名、性別の判定、別名の判断、衝突の解決は LLM が行います。
- **共有状態の書き手は 1 つだけ。** `glossary.json` と `run_state.json` を書くのはメインエージェントだけで、サブエージェントはチャンクごとの meta ファイルを書きます。ロックは不要です。
- **保守的なマージ。** 新しい固有名詞には根拠が必要です。別名の統合には文字列の類似度だけでなく LLM の判断が必要です。性別は `unknown` から始まり、明確な根拠があるときだけ確定方向へ動きます。衝突があっても正規の値が黙って上書きされることはありません。
- **3 層の状態を 3 つの別ファイルに。** `glossary.json`（正規データ、サブエージェントが読む）、`output_chunkNNNN.meta.json`（チャンクごとの生の観察結果）、`run_state.json`（オーケストレーション）。

### フェーズ 1 — サブエージェントのフィードバックと用語集のマージ（リリース済み）

読み取りと書き込みのループを閉じます。用語集 v2 では `id`、`aliases`、`gender`、`confidence`、`evidence_refs`、`notes` が追加されました（v1 のファイルは最初の読み込み時に自動アップグレードされます。用語表は 3 列になり、別名も選択の対象になります）。サブエージェントは翻訳したチャンクごとに `output_chunkNNNN.meta.json` を出力します。`scripts/merge_meta.py`（`prepare-merge` / `apply-merge` / `status`）が、保守的なルールでバッチごとにマージします。表記の一意性を強制し、不正な meta は隔離（警告、スキップ、カウント）し、`evidence_chunks` と `used_term_sources` の両方で確信度を引き上げ、上限 5 件の FIFO で保持します。SKILL.md の Step 4 / Step 4.5 / Step 5 を参照してください。

### フェーズ 2 — 代名詞のための隣接コンテキスト（リリース済み）

`scripts/chunk_context.py` は、各サブエージェントのプロンプトに `prev_excerpt`（前のチャンクの末尾約 300 文字）と `next_excerpt`（次のチャンクの先頭約 300 文字）を読み取り専用のコンテキストとして注入します。新しい状態ファイルは増えません。

### フェーズ 3 — 選択的再翻訳（リリース済み）

フェーズ 1 のバッチフィードバックは*前向き*にしか改善しません。選択的再実行は `scripts/run_state.py` と `run_state.json` で*後ろ向き*のループを閉じます。チャンクごとに `glossary_version_used`、`entity_ids_used`、`output_hash`、ソースのハッシュ、選択された固有名詞のハッシュ、そのチャンクに現れる各用語の `target` を追跡し、5 つの計画ルールで、出力の欠落や空、manifest 上のソースの変化、未記録の出力、記録後のソースの変化、そしてチャンクに現れ、新たに加わったか `target` が変わった用語（中国語・日本語・韓国語は出力と照合し、その他の言語は照合せずに再翻訳。細則は SKILL.md）を扱います。チャンクに現れない用語を編集しても、そのチャンクは再翻訳されません。

### フェーズ 4 — ブートストラップのウォームアップ（実験的、フェーズ 1 のデータ次第）

フェーズ 1 では用語集がバッチごとに育つため、最初のバッチは最も小さい用語集しか参照できず、揺れのリスクが最も高くなります。考えられる方法は、逐次ブートストラップ、並列数の可変化、あるいは何もしないことです。判断は、実際の書籍でこのシステムを動かした人に委ねます。

> フェーズ 4 は、実際の書籍での根拠が得られるまで保留です。本番の実行で不足が見つかれば、リリース済みのスキーマも互換性に配慮したマイグレーションで変わる可能性があります。

### 並行トラック — パイプライン / UX のバックログ（一部リリース済み、issue #7 とは別）

最近の PR での議論から、有用なワークフロー改善もいくつか見えてきました。ただしこれらは単発のパッチより広く、リポジトリの契約（成果物の名前、一時ディレクトリの挙動、クリーンアップの意味、EPUB 互換性の範囲）に関わります。現状:

- **EPUB 表紙の明示指定（リリース済み）。** `merge_and_build.py --cover <image>` は、指定した画像を HTML -> EPUB の Calibre ステップに渡します。スキルはリクエストファイルで表紙を指定し、ビルドは一時ディレクトリにあるそのファイルのコピーから表紙を読みます。`--cover-from <epub>` や EPUB 表紙の自動抽出は、さまざまなパッケージ構成にわたる EPUB 解析の互換性を本プロジェクトが引き受けられるようになるまで、対象外です。（context: closed #3）
- **一時作業ディレクトリの場所の設定（リリース済み）。** `convert.py --temp-root <dir>` を明示しない限り、カレントディレクトリに `{book_name}_temp/` を作るデフォルトの挙動は変わりません。（context: closed #4）
- **Calibre/Pandoc の生成物の、より安全なクリーンアップ（一部リリース済み）。** ページ番号と Calibre マーカーの除去は回帰テストで守られており、年、章番号、単調でない単独の数字は残ります。テストを伴いながら、クリーンアップを段階的に改善していきます。（context: closed #5）
- **ユーザー向けエクスポート名のオプション（リリース済み）。** `merge_and_build.py --export-name <stem>` は、パイプラインの正規の成果物 `book.html`、`book_doc.html`、`book.docx`、`book.epub`、`book.pdf` を残したまま、別名のコピーを作ります。（context: closed #6）

### 次のステップ — 画像内のテキスト（issue #66）

[issue #66](https://github.com/deusyu/translate-book/issues/66) の最初の部分として、[PR #68](https://github.com/deusyu/translate-book/pull/68) で `scripts/figure_text.py` が追加されました。このスクリプトは、認識待ちの画像を一覧にし、認識結果の sidecar ファイルを検証し、そのテキストをチャンクに挿入して、本文と一緒に翻訳されるようにします。SKILL.md からはまだ呼び出されていません。

## Star History

このプロジェクトが役に立ったら、ぜひ Star ⭐ をお願いします！

[![Star History Chart](https://api.star-history.com/svg?repos=deusyu/translate-book&type=Date)](https://star-history.com/#deusyu/translate-book&Date)

## スポンサー

このプロジェクトで時間を節約できたなら、保守と改善を続けるためにスポンサーをご検討ください。

[![Sponsor](https://img.shields.io/github/sponsors/deusyu?label=Sponsor&logo=github)](https://github.com/sponsors/deusyu)

### 商用スポンサー

企業による translate-book のスポンサーを歓迎します。条件はご相談に応じます。[rainman.deus@gmail.com](mailto:rainman.deus@gmail.com) までメールでご連絡ください。

お受けできないもの:

- README やドキュメントに、サードパーティのモデルプラットフォームや API 中継サービスのセットアップ手順、base URL、環境変数を掲載すること。translate-book 自体はモデル API を一切呼び出しません。翻訳はユーザー自身のエージェント実行環境（Claude Code、Codex、Cursor、OpenClaw など）の中で行われます。

## ライセンス

[MIT](LICENSE)
