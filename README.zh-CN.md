# Rainman Translate Book

[![英文版 README（English）](https://img.shields.io/badge/English-1f6b52)](README.md) [![中文（当前语言）](https://img.shields.io/badge/%E4%B8%AD%E6%96%87-e9c13f)](#rainman-translate-book) [![日文版 README（日本語）](https://img.shields.io/badge/%E6%97%A5%E6%9C%AC%E8%AA%9E-1f6b52)](README.ja.md) [![项目页：translate.dyu.sh，一页中文导读](https://img.shields.io/badge/%E9%A1%B9%E7%9B%AE%E9%A1%B5-translate.dyu.sh_%C2%B7_%E4%B8%80%E9%A1%B5%E4%B8%AD%E6%96%87%E5%AF%BC%E8%AF%BB-e9c13f?labelColor=1f6b52)](https://translate.dyu.sh/)

面向 Claude Code、Codex、Cursor、OpenClaw 等支持 Agent Skills 的 agent，使用并行 subagent 将整本书（PDF/DOCX/EPUB/Markdown）翻译成任意语言。

<p align="center">
  <img src="assets/poster/translate-book-poster.jpg" alt="translate-book 项目海报——一整本书,并行翻译:拆块后由 8 个并行子代理同时翻译,校验合并成完整译本" width="480">
</p>

> 本项目受 [claude_translater](https://github.com/wizlijun/claude_translater) 启发。原项目以 shell 脚本为入口，配合 Claude CLI 和多个步骤脚本完成分块翻译；本项目则将流程重构为可在 Claude Code、Codex、Cursor、OpenClaw 等 agent 中使用的 Agent Skill，使用 subagent 按 chunk 并行翻译，并引入 manifest 驱动的完整性校验，将续跑和多格式输出整合为更统一的流水线。由于项目结构和实现方式均与原项目不同，本项目为独立实现，而非 fork。

---

## 工作原理

```
输入文件 (PDF/DOCX/EPUB/Markdown)
  │
  ▼
Calibre ebook-convert → HTMLZ → HTML → Markdown
  （直接输入 Markdown 时跳过 Calibre，也适用于从 PDF 提取的 Markdown）
  │
  ▼
拆分为 chunk（chunk0001.md, chunk0002.md, ...）
  │  manifest.json 记录每个 chunk 的 SHA-256 hash 和保留原文的范围
  ▼
并行 subagent 翻译（默认 8 路并发）
  │  每个 subagent：读取 1 个 chunk → 翻译 → 写入 output_chunk*.md
  │  分批执行，控制 API 速率
  ▼
校验（manifest hash 比对，源文件↔输出文件 1:1 匹配）
  │
  ▼
合并 → Pandoc → HTML（含目录）→ Calibre → DOCX / EPUB / PDF
```

每个待译 chunk 由独立的 subagent 翻译，拥有全新的上下文窗口。这避免了单次会话翻译整本书时的上下文堆积和输出截断问题。

## 功能特性

- **并行 subagent** — 每批 8 个并发翻译器，各自独立上下文
- **可续跑 + 精确重译** — chunk 级续跑，并用 `run_state.json` 追踪受术语表影响的重译范围
- **邻居上下文** — 每个 chunk 可读取相邻 chunk 的短只读摘录，用于代词和实体判断
- **Manifest 校验** — SHA-256 hash 追踪，防止过时或损坏的输出被合并
- **多格式输出** — HTML（含浮动目录）、DOCX、EPUB、PDF
- **可选输出控制** — 显式 EPUB 封面、自定义 temp root、面向用户的导出别名
- **双语对照页（可选）** — 要求双语或对照版时，构建会另外生成 `book_bilingual.html`，原文每一段旁边就是它的译文
- **命令不经手外部文本** — Skill 的命令只含固定文本；书的路径、书名和其他书中文字都经文件交给脚本，所以 `$(rm -rf ~).epub` 这样的文件名也执行不了任何东西
- **多语言** — 任意语言代码，例如 zh、en、ja、ko、fr、de、es、意大利语 it，也可以带地区，例如 zh-TW、pt-BR
- **多格式输入** — PDF/DOCX/EPUB/Markdown，Calibre 负责格式转换；公式、表格密集的 PDF 可先用版面感知解析器转成 Markdown（见[第一步](#第一步转换)）

## 前置要求

- **macOS 或 Linux** — 不支持原生 Windows，脚本在那里一启动就会停下。Windows 上请在 [WSL](https://learn.microsoft.com/windows/wsl/)（适用于 Linux 的 Windows 子系统）里运行 agent
- **Agent 运行环境** — 任何支持 Agent Skills、能从 Skill 里派出子 agent 的 agent（见[兼容性](#兼容性)）
- **Calibre** — `ebook-convert` 命令可用（[下载](https://calibre-ebook.com/)）
- **Pandoc** — 用于 HTML↔Markdown 转换（[下载](https://pandoc.org/)）
- **Python 3.9 及以上**（macOS 上 Xcode 命令行工具自带的 `/usr/bin/python3`，即 3.9.6，就能用），需要：
  - `pypandoc` — 可选（`pip install pypandoc`）；没有时直接调用 `pandoc` 命令
  - `beautifulsoup4` — 可选，用于更好的目录生成（`pip install beautifulsoup4`）
- **版面感知 PDF 解析器** — 可选，可用于从公式、表格密集的 PDF 或扫描件中提取 Markdown。支持的解析器见[第一步](#第一步转换)中的表格。

## 快速开始

### 1. 安装 Skill

#### 任何支持 Agent Skills 的 agent

```bash
npx skills add deusyu/translate-book
```

命令会询问要装给哪些 agent。只给某一个 agent 全局安装时加 `-a <agent> -g`，例如 `npx skills add deusyu/translate-book -a cursor -g`：

| `-a` | 安装目录 |
|------|----------|
| `claude-code` | `~/.claude/skills/translate-book` |
| `codex`、`cursor`、`gemini-cli`、`opencode`、`github-copilot` | `~/.agents/skills/translate-book`（共用） |
| `antigravity` | `~/.gemini/config/skills/translate-book` |
| `openclaw` | `~/.openclaw/skills/translate-book` |

或手动安装：

```bash
mkdir -p ~/.agents/skills
git clone https://github.com/deusyu/translate-book.git ~/.agents/skills/translate-book
```

Codex、Cursor、Gemini CLI、OpenCode 和 GitHub Copilot 都读 `~/.agents/skills/`。Claude Code 要改为 clone 到 `~/.claude/skills/translate-book`。如果新安装的 Skill 没有出现，请重启 agent。

#### 插件市场（Claude Code、GitHub Copilot CLI）

在 Claude Code 中：

```text
/plugin marketplace add deusyu/translate-book
/plugin install translate-book@translate-book
```

在 GitHub Copilot CLI 中：

```bash
copilot plugin marketplace add deusyu/translate-book
copilot plugin install translate-book@translate-book
```

插件安装和 skills 目录安装二选一：agent 找到两份时会同时加载。在 Claude Code 中，插件里的 Skill 用 `/translate-book:translate-book` 调用。

#### OpenClaw

```bash
openclaw skills install @deusyu/translate-book
```

### 2. 翻译一本书

#### Codex

在 Codex CLI 或 IDE 扩展中输入：

```text
$translate-book Translate /path/to/book.pdf into Chinese.
```

当请求与 Skill 描述匹配时，Codex 也可以自动选择该 Skill。

**社区使用案例**

- [Álex Ochoa 的西语教程](https://artificialmente.substack.com/p/leccion-26-traducir-libros-completos)演示了如何在 Codex 中安装这个 Skill、翻译整本书并检查导出的文件。
- [吴诗涛的中文实测](https://shitao5.org/posts/ai-book-translation-workflow/)记录了如何让 Codex 调度专用翻译模型处理 207 个分块，校验译文并重新生成 EPUB。

#### 其他 agent

直接告诉 Agent：

```text
translate /path/to/book.pdf to Chinese
```

在 Claude Code 和 Cursor 中也可以使用斜杠命令：

```text
/translate-book translate /path/to/book.pdf to Japanese
```

在 OpenCode 中，在请求里写上 `@translate-book`。

Skill 自动处理完整流程 — 转换、拆分、并行翻译、校验、合并、生成所有输出格式。

#### PDF、EPUB、DOCX 和 Markdown 选择性翻译

> 把 `book.docx` 翻成中文，封面、扉页、版权页和索引留原文，前言照翻。先让我看一下范围。

默认仍然全译。可以点名要保留的部分，也可以说“书籍信息留原文”，包含封面、扉页和出版说明。预览会列出待译和本地复制的块数、保留范围以及未可靠识别的类别。边界不清的内容仍会翻译。印刷目录和索引里的页码可能仍对应原版，阅读器的导航目录会按成品标题重建。

保留块按原顺序进入成品，保留提取到的图片，不参与翻译、术语采样、相邻上下文和图中文字识别。双语页在不影响链接和脚注时只显示一次原文。转换过程可能重排版式或遗漏页面。给导出的 EPUB 单独指定封面图仍用原有的封面选项。

**EPUB 的识别规则。** 新建全译和选译任务都会提取有标记的扉页和半扉页，包括单独成段的书名。默认翻译这些文字，选择 `titlepage` 可保留原文。扉页混有其他内容时，仍可单独保留其中标记明确的版权页。

没有目录标记时，脚本会查找“目录”“目錄”“目次”或“Contents”等标题。标题下只能有章节链接，且要指向后文至少三个不同的位置，支持“第一章”“第2章”“Chapter I”等写法。包含脚注定义的区块仍会整块送译。提取出的 HTML 如果有重复属性、标签未闭合或嵌套错乱，选译会停止，全译仍可交给 Pandoc 容错处理。

**DOCX 的识别规则。** 脚本会读取 Word 段落样式（含继承的样式）、大纲级别、分页符和分节符，不能按排版后的页码选译。若文件采用 Strict Open XML 格式，请先在 Word 中另存为普通的 Word 文档（.docx）。选译时，即使没有匹配到任何区块，开篇图片也会留在文中。

| 保留类别 | Word 中的识别依据 |
|---|---|
| 封面（`cover`） | 文档开头只有一张图片，后面有明确分页，或下一节另起一页 |
| 扉页（`titlepage`） | 开篇使用 `Title` 样式的书名，以及同页紧随的 `Subtitle`（副标题）、`Author`（作者）或 `Date`（日期）段落 |
| 目录（`contents`）和索引（`index`） | 连续使用 `TOC 1` 至 `TOC 9` 或 `Index 1` 至 `Index 9` 样式的条目，也能识别 Word 目录控件内带目录样式的条目 |
| 前言（`preface`）、致谢（`acknowledgments`）和版权页（`copyright`） | 匹配“序言”“致谢”“Copyright”等中英文顶层标题及其后的文字。下一个顶层标题、另起一页的新节，或使用专用样式的目录、索引、版权条目都可标明结束位置。版权页也可以在分页处结束。使用 `Copyright` 样式的段落可单独保留 |

“下一页”“奇数页”和“偶数页”分节符表示另起一页，“连续”和“下一栏”不算分页。前言或致谢中若有手动分页，且下一页紧接着普通段落，预览会提示该部分将整段送译。正文之后的书末致谢可直接以文档结尾为界。

Word 自动目录和索引只提取保存时可见的条目，不会自动更新域。如需更新条目，请先在 Word 中更新域并保存。普通段落里写着“前言”或“索引”不足以识别对应部分，请在预览中确认哪些内容仍会送译。

**Markdown 的识别规则（`.md` 或 `.markdown`）。** 选译按导入后的文本划分范围，源文件保持不变。与全译一样，导入时会读取文首的 YAML 元数据，从正文中移除这段 YAML，并改写本地图片路径。识别选译范围无需 Calibre 或 Pandoc。

> 把 `book.md` 翻成中文，封面、扉页、目录和前言留英文。先让我看一下范围。

- 封面图应在开篇独占一行，例如 `![Cover](cover.jpg)`。图片须能复制到本地，替代文字或文件名（不含扩展名）为“Cover”或“封面”。开篇一级标题与 YAML 的 `title` 一致时，只保留这行书名。若要连同署名一起保留，可用“Title Page”或“扉页”作开篇标题，把署名放在该标题和下一个同级标题之间。
- 中英文标题前留一行空白，标题顶格写，可用 `#` 标记或在下一行用 `=`、`-` 加下划线。全书只有书名用一级标题时，各章可以用二级标题。前言、序言和版权说明以下一个同级标题为界，正文之后的致谢和索引可直接延伸到文末。
- 目录至少列出三个不同的条目，可用普通列表或在每行末尾标出页码。如果用链接，每个条目都应链接到后文不同的标题，且每个标题都要显式标注唯一的 ID。例如，`[第一章](#chapter1)` 指向 `## 第一章 {#chapter1}`。翻译时保留 ID 和链接目标。索引条目需带页码或指向标题的链接。
- 目录和索引中的页码用逗号、制表符、省略号或连续的点与条目名称隔开，例如 `河流，12`、`序章……3`。使用英文逗号时，建议在逗号后加空格。仅用空格或单个点分隔的数字不算页码，以免把 `Chapter 3` 或 `3.2` 误当成带页码的条目。
- 代码、独立公式、引用、HTML 块或缩进文本中的标题不作为分界。边界不清或含脚注定义的区块仍会送译，请在预览中核对。

手动预览相同的选译范围，可在仓库根目录运行以下命令。

```bash
python3 scripts/convert.py book.md --olang zh --preserve-sections cover titlepage contents preface
```

**PDF 的识别规则。** 默认根据 Calibre 转换成 HTMLZ 后仍保留的标题或页首锚点，识别中文和英文的短区段。请先看预览，边界不清的内容仍会送译。不能按物理页码选译，也无法保留原版排版。保留印刷目录不会复制 PDF 原生书签，成品导航取决于提取后仍是标题的内容。

开篇的独立图片须有 `Cover` 或 `封面` 替代文本。替代文本为空时，图片须单独占一页且下一页能确认为扉页。扉页的识别依据是 `Title Page` 或 `扉页` 等标题及其后的署名等信息。没有这类标题时，书名须与 PDF 元数据相符，如有作者署名也须匹配。仅凭文件名无法确认扉页。

翻译前请核对预览。首次转换和续跑都会逐段列出保留区段的分块编号、整理空白后的文本字符数，以及开头和结尾的短摘录。只有图片时显示 `[image]`。终端日志会包含这些原文片段。

- 版权页上成对出现的版次或再版年份、文字与插图版权声明（含 ©）、编目资料、出版社网址和访问提示都可以保留。转换器会核对 “Reprinted” 后的年份，以及 “Names” 或 “Title” 字段是否符合编目格式，避免把普通正文误当成出版信息。
- 扉页书名与元数据一致时，可以保留 “a novel by rowan lee.” 或 “A novel by 林一.” 这样的简短署名。若书名后跟着 “For my parents.” 这样的献辞，整段会送译。
- 注意转换后失去格式的标题。普通句子中的 “Preface writers” 可以保留，遇到 “Foreword by A. Lee.”、“A Note on the Text”、附录或独立的“序”则可能已经进入下一节。转换器还会检查省略号后的标题，以及冒号、分号后的带编号章节。检测到这些边界时，整个候选区段都会送译。单独成行且末尾没有标点的短署名也可能触发这一保护。
- 跨页长前言仍可能只保留到分页处。若分页处疑似有句子尚未结束，整个候选区段都会送译，避免一句话前后两种语言。
- PDF 目录和索引也接受带空格的引导点，例如 `冬天 . . . . 5`，前提是标题和条目仍能可靠识别。比对扉页与元数据时，会忽略末尾独占一行的一个页码。成品仍保留提取到的数字。

```bash
python3 scripts/convert.py guide.pdf --olang zh --preserve-sections cover titlepage contents preface
```

如果 Calibre 提取不到可读文本，默认选译会报错并提示使用 OCR。纯图片扫描件需先做 OCR，或选用能提取文字的解析器。用 `--request` 时，可在 `preserve_sections` 之外指定 `parser` 为 `mineru`、`marker` 或 `docling`，对解析结果应用上面的 Markdown 规则。将以下示例保存为 `translate-book-request.json`，运行 `python3 scripts/convert.py --request translate-book-request.json`。

```json
{
  "input": "guide.pdf",
  "target_lang": "zh",
  "temp_root": "marker-work",
  "parser": "marker",
  "preserve_sections": ["cover", "titlepage", "contents", "preface"]
}
```

### 3. 查看输出

所有文件在 temp 目录 `{book_name}_temp/` 下，其中 `{book_name}` 是书的文件名只保留字母、数字、`.`、`_` 和 `-` 后的结果：`《三体》（刘慈欣）.epub` 对应 `三体_刘慈欣_temp/`。

| 文件 | 说明 |
|------|------|
| `output.md` | 合并后的翻译 Markdown |
| `book.html` | 网页版，含浮动目录 |
| `book.docx` | Word 文档 |
| `book.epub` | 电子书 |
| `book.pdf` | 可打印 PDF |
| `book_bilingual.html` | 原文与译文逐段对照（只在 temp 目录有 `bilingual.json` 时生成，要求双语或对照版时会写这个文件） |

## 兼容性

这个 Skill 需要 agent 能从 Skill 里派出子 agent，每个 chunk 一个。agent 做不到时，Skill 会说明原因并停下，不会在一个上下文里把整本书翻完。

| Agent | 状态 | 调用方式 |
|-------|------|----------|
| Cursor | 已验证 | `/translate-book`，或直接描述需求 |
| Claude Code | 原有宿主，尚未补跑最小实测 | `/translate-book`（插件安装时为 `/translate-book:translate-book`），或直接描述需求 |
| Codex | 已验证 | `$translate-book`，或直接描述需求 |
| OpenClaw | 原有宿主，尚未补跑最小实测 | 直接描述需求 |
| Antigravity | 可安装、待验证 | 直接描述需求 |
| Gemini CLI | 可安装、待验证 | 直接描述需求 |
| OpenCode | 可安装、待验证 | `@translate-book`，或直接描述需求 |
| GitHub Copilot | 可安装、待验证 | 直接描述需求 |

「已验证」指该 agent 通过了下面的最小实测。先安装 Skill，再转换随 Skill 一起装上的基准书：

```bash
S=~/.agents/skills/translate-book   # Skill 的安装目录
mkdir -p /tmp/tb-smoke && cd /tmp/tb-smoke
python3 "$S/scripts/convert.py" "$S/tests/baselines/diligent-dick/diligent-dick.epub" --olang zh
```

然后在 agent 里输入：

```text
用 translate-book skill。不要重新转换，临时目录已经是 /tmp/tb-smoke/diligent-dick_temp。只处理 chunk0045 和 chunk0046，concurrency=2，跳过术语表步骤，按 SKILL.md 第 4 步各派一个子代理翻成中文，完成后停下。
```

三条都满足才算通过：

1. 对话记录里出现过 `python3 "/绝对路径/scripts/chunk_context.py" …`，说明 `{baseDir}` 被解析成了真实路径。
2. `diligent-dick_temp/output_chunk0045*` 和 `output_chunk0046*` 的写入时间落在另一个子 agent 的运行期间，说明两个 chunk 是并行翻译的，不是主 agent 自己挨个翻。
3. `python3 "$S/scripts/merge_meta.py" status diligent-dick_temp` 输出 `malformed_meta_files: 0`。

在没标「已验证」的 agent 上跑过？欢迎开 issue，写明 agent、版本和三条结果。

## 仓库测试资产

- 需要纳入仓库的基准书输入，统一放在 `tests/baselines/<book-id>/`。
- 完整流水线跑出来的产物统一放在 `tests/.artifacts/`，不提交到版本库。
- 由于 `scripts/convert.py` 会把 `{book_name}_temp/` 写到**当前工作目录**下，仓库内的 baseline 测试应从 `tests/.artifacts/` 目录里启动，这样生成文件不会散落到仓库根目录。

### 完整基准测试示例

```bash
mkdir -p tests/.artifacts
cd tests/.artifacts
python3 ../../scripts/convert.py ../baselines/standard-alice/standard-alice.epub --olang zh
# 然后通过 skill 完成翻译
python3 ../../scripts/merge_and_build.py --temp-dir standard-alice_temp --title "test"
```

## 反馈与贡献

请优先提交详细的 GitHub issue，而不是直接从 pull request 开始。本项目按 AI 辅助的 skill pipeline 维护，任何变更都需要放在同一个由维护者掌握的上下文里，结合当前编排规则、chunk/manifest 契约、baseline 资产和发布流程一起评估。

Pull request 不是首选贡献入口，可能会被关闭并转为 issue 继续讨论。如果你已经有 patch，可以把思路、关键 diff、失败用例或验证结果写进 issue；维护者可能会据此重写或拆分实现，再决定是否合入。

一个有用的 issue 应包含：

- 当前行为与期望行为
- 输入格式和运行环境，例如 PDF/DOCX/EPUB/Markdown、操作系统、Python、Calibre、Pandoc 版本
- 尽量小的复现步骤，或可公开使用的小样本文件
- 能说明问题的日志、截图或生成文件名

## 联系方式

Bug 和功能需求请按上一节的要求提 [GitHub issue](https://github.com/deusyu/translate-book/issues)。使用上的疑问、想法或其他事情，可以通过下面这些方式找到我：

| 渠道 | 链接 |
|------|------|
| X (Twitter) | [@0xdeusyu](https://x.com/0xdeusyu) |
| Telegram | [@DeusThink](https://t.me/DeusThink) |
| Telegram 交流群 | [@talkdeusyu](https://t.me/talkdeusyu) |
| Telegram 频道 | [@lovedesuyu](https://t.me/lovedesuyu) |
| Email | [rainman.deus@gmail.com](mailto:rainman.deus@gmail.com) |

商业赞助的说明见下方[「商业赞助」](#商业赞助)一节。

频道「婴宁」记录我的见闻，以及和 AI 碰撞出的思考；交流群是它的讨论区，也欢迎来聊 translate-book。

## 流程详解

### 第一步：转换

```bash
python3 scripts/convert.py /path/to/book.pdf --olang zh
```

Calibre 将输入文件转为 HTMLZ，解压后转为 Markdown，再拆分为 chunk（每个约 6000 字符）。`manifest.json` 记录每个源 chunk 的 SHA-256 hash，用于后续校验；`source_fingerprint.json` 则把 temp 目录与生成它的源文件字节、解析器设置和目标语言绑定 — 换了源文件、解析器设置或目标语言后重跑，会直接报错中止，而不是静默复用过时的 chunk。`source_fingerprint.json` 读不出来时同样中止。指纹机制之前创建的 temp 目录，只有在其 `config.txt` 记录的文件名和目标语言都与本次相同、且本次不用解析器时，才会在首次重跑时打印警告并被接管。chunk 文件名下只会出现完整的 chunk，`manifest.json` 在最后一个 chunk 之后才写，所以只要有 `manifest.json`，就说明那次拆分已经完成。每次运行都拿 chunk 和它比对；没有它时（转换中途停下：被打断、被 kill、磁盘满），就和在内存里重新拆分 `input.md` 的结果比对。丢失、为空或全是 NUL 字节的 chunk 里没有任何人的工作，只要重新拆分得到的正是 `manifest.json` 记录的那个 chunk（没有 `manifest.json` 时一律如此），就重新写出，否则报错停下。没有 `manifest.json` 时，和重新拆分结果不同的 chunk 会让运行停下；有它时，chunk 按原样保留（包括手工修改）。`manifest.json` 没列出的 `chunk*.md`，或没有它时重新拆分得不到的 `chunk*.md`，也会让运行停下：它不会成为书的一部分。停下时会说明原因，什么都不改。被 kill 的运行可能留下 `.chunkNNNN.md.<随机串>.part` 文件，没有任何步骤读它，可以删掉。断电或系统崩溃后，请换一个新的 temp 目录重新转换：只丢了部分内容的 chunk 或 `input.md` 检测不出来。

HTML → Markdown 这一步还会按结构清理 Calibre 的标记。EPUB 脚注（正文里的标记链接如 `<a href="#n1"><sup>1</sup></a>`，配上开头带回链指向它的注释段落）会转成 Pandoc 脚注（正文 `[^1]`，定义 `[^1]: …` 紧跟在该段之后），编号全书连续，合并后不会因每章从 1 重新编号而撞号。书内链接只保留文字，`{lang="…"}` 之类的 span 属性、空的页码锚点和标题 id 会被去掉，弯引号和破折号保持 Unicode 原样，而不是变成 `---` 或转义的 ASCII 引号。没有回链的注释（例如 EPUB 3 的 `<aside>` 脚注）仍保持普通段落。

默认工作目录是当前目录下的 `{book_name}_temp/`，其中 `{book_name}` 只保留文件名里的字母、数字、`.`、`_` 和 `-`，因此这个路径放进 shell 命令也安全。如果要换父目录，可使用 `--temp-root /path/to/work`；叶子目录名仍保持 `{book_name}_temp/`，父目录路径只能含字母、数字、`.`、`_`、`-` 和 `/`。两个文件名化简后得到同一个 temp 目录名时，靠目录一创建就写入的 `source_fingerprint.json` 区分两本书：后一本会被拒绝，需要换一个 `--temp-root`。还没转换出任何东西就失败的运行会撤回这份指纹，所以改正设置后重跑不会被拒绝。旧版本按原始文件名命名的 temp 目录，能确认是同一本书时会改名为新名称，否则原样保留。

Skill 从不把书的路径写进命令。agent 先写好 `translate-book-request.json`（键为 `input`、`target_lang`、`temp_root`、`cover`、`parser`、`bilingual`、`preserve_sections`），再运行 `python3 "{baseDir}/scripts/convert.py" --request translate-book-request.json`；转换成功后 `convert.py` 在 `<temp_dir>/request.json` 保留一份副本（`bilingual` 只在为 true 时写入，没有这个字段就是 false），请求文件内容仍与读取时相同才删除它。手动运行时，上面的位置参数写法照常可用。

手动运行时，在 PDF、EPUB、DOCX 或 Markdown 输入路径后加 `--preserve-sections cover titlepage copyright contents preface acknowledgments index`，只列出要保留的类别。请求文件用数组，例如 `"preserve_sections": ["contents", "index"]`。在 EPUB 中，封面包含有标记的封底，扉页包含半扉页，版权页包含出版及许可说明，前言包含序言，不含导论。选译不能与删除页码的选项同时使用。

**续跑选译。** 更换源文件、解析器、目标语言、保留范围或分块大小，或在全译和选译之间切换时，请换一个 `temp_root`。缓存完整时，PDF 续跑无需重新解析。保留副本、DOCX 封面图或 PDF、Markdown 保留区段中的本地图片缺失时，可重跑转换从原件恢复。执行 `--cleanup` 后，重建的 Markdown、保留计划和保留图片须与原记录一致。手动修改保留块、输出副本或缓存中的保留图片会让转换和合并停止，修改不会被覆盖。

**早期试用版 PDF 选译任务。** PDF 选译规则第 1 至 4 版可能漏译正文，或误将出版信息和原本要保留的段落送译。第 5 版会阻止这些旧选译任务续跑、生成翻译计划和合并，执行过 `--cleanup` 的任务也一样。请换一个新的 `temp_root` 重新转换并核对预览，保留原目录、译稿和指纹文件，不要改写。旧版 PDF 全译任务仍可正常续跑。

**早期试用版 Markdown 和 DOCX 选译任务。** 使用旧识别规则的任务请换一个 `temp_root` 重新转换。旧版 Markdown 规则可能把句末数字误当成页码，导致正文漏译。原目录中的译稿会保留。全译和 EPUB 缓存仍可复用。

**旧版 EPUB 任务。** v2.3.1 的全译任务沿用已有分块。执行 `--cleanup` 后，只有重建的 Markdown 与 `manifest.json` 记录的哈希一致才会恢复。要补回旧版漏掉的扉页，或从早期试用版的选译规则切换到新规则，请换一个 `temp_root`。

#### 公式、表格密集的 PDF：改为转换 Markdown（可选）

Calibre 靠坐标启发式重排 PDF 文本，对普通正文够用，但学术、技术类 PDF 会丢失结构：公式被拆成碎片，表格被拍平成一行一个单元格，多栏版面相互交错。对这类 PDF，先用版面感知解析器转出 Markdown，再把 Markdown 交给 `convert.py`。`.md` / `.markdown` 输入完全不经过 Calibre：

```bash
mineru-kit parse paper.pdf -o paper.md          # 换成下表中任一解析器均可
python3 scripts/convert.py paper.md --olang zh
```

Skill 则通过 `convert.py` 运行解析器：请求文件里把 `parser` 设为 `mineru`、`marker` 或 `docling`，`convert.py` 就对每种解析器运行一条固定命令（`mineru-kit parse <pdf> -o <dir>/book.md`、`marker_single <pdf> --output_dir <dir>`、`docling <pdf> --enrich-formula --output <dir>`），其中 `<dir>` 是 `<temp_dir>/parsed/`：这个目录由本次运行创建，转换完其中的 Markdown 后删除。`parsed/` 已经存在时，它会停下，不动这个目录。解析器失败时，它会打印解析器输出的末尾。请求不接受其他解析器参数：如果你的解析器版本需要额外参数，就自己运行解析器，再按上文转换它生成的 Markdown。模型和缓存照常放在解析器自己的位置。

只要输出的 Markdown 符合以下约定，用哪个解析器都可以：

- **公式**：`$...$` / `$$...$$` LaTeX。公式块不会被拆到两个 chunk 中。
- **表格**：Markdown 管道表格或 HTML `<table>`。
- **图片**：放在 Markdown 文件所在目录或其子目录中，或以 base64 data URI 内嵌。`convert.py` 会把它们复制或解码到 `{book_name}_temp/images/`，chunk 中不会夹带图片数据。路径指向该目录之外的图片（经由 `..`、绝对路径或符号链接）不会被复制：`convert.py` 给出警告，引用保持原样。

| 解析器 | 安装 | 提取命令 | Markdown 文件 | 备注 |
|---|---|---|---|---|
| [MinerU](https://github.com/opendatalab/MinerU) >= 4 | `pip install -U "mineru>=4.0,<5"` | `mineru-kit parse paper.pdf -o paper.md` | `paper.md` | 纯 CPU 的 basic 档约需 0.8 GB 模型 |
| [Marker](https://github.com/datalab-to/marker) | `pip install marker-pdf` | `marker_single paper.pdf --output_dir out/` | `out/paper/paper.md` | |
| [docling](https://github.com/docling-project/docling) | `pip install docling` | `docling paper.pdf --enrich-formula --output out/` | `out/paper.md` | 不加 `--enrich-formula` 时，每个公式都会变成 `<!-- formula-not-decoded -->`。只识别独立成行的公式，行内公式会变成普通文字 |

这些解析器首次运行都会下载模型，命令行参数随版本变化（参数被拒时查看 `--help`），许可证也各不相同。如果 Markdown 里还留着解析器为丢弃的公式或图片写下的占位符（`<!-- formula-not-decoded -->`、`<!-- image -->`），`convert.py` 会给出警告：翻译前请按警告里的参数重新提取。有行内公式的文档请用 MinerU 或 Marker：docling 只保留独立成行的公式；Markdown 里有好几个独立成行的公式、却没有一个行内公式时，`convert.py` 也会给出警告。

YAML front matter（`title`、`author`、`lang`）会写入 `config.txt`，不会送去翻译；没有 front matter 时，开头的 `#` 标题作为 `original_title`。temp 目录按 Markdown 文件名命名，`paper.md` 对应 `paper_temp/`；如果该目录之前由 `paper.pdf` 生成，`convert.py` 会因源文件指纹不一致而停下：换一个 `--temp-root` 转换，或者在不再需要时删除旧 temp 目录。`--strip-page-numbers` 和 `--detect-page-numbers` 仅可用于通过 Calibre 转换的全译任务。

生成成品时，Pandoc 会把 `$...$` / `$$...$$` 渲染为 MathML，因此 `book.html`、`book.pdf` 中的公式会被正确排版，`book.epub` 在支持 MathML 的阅读器中同样如此。Calibre 生成的 DOCX 无法排版 MathML，其中的公式会显示为压平的文本加上对应的 TeX 源码。

### 第一步半：术语表（保证全书译名一致）

每个 chunk 由独立的 fresh-context subagent 翻译 — 这意味着同一个专有名词在 100 个 chunk 之间可能出现多种译法。为此，skill 在翻译前会先构建术语表：

1. 抽样 5 个 chunk（首章、末章、3 个均匀分布的中间章节）。
2. 提取专有名词和反复出现的领域术语，给每个术语确定一个标准译法。
3. 写入 `<temp_dir>/glossary.json`（schema 见下，可手动编辑）。
4. 运行 `python3 scripts/glossary.py count-frequencies <temp_dir>`，统计每个术语在全书的出现次数（ASCII 术语用单词边界正则，避免 `cat` 误匹配 `category`；中日韩术语用子串匹配；单字汉字术语会被拒绝以防过度匹配；别名也计入所属术语的频次）。
5. 翻译每个 chunk 之前，主 agent 调用 `python3 scripts/glossary.py print-terms-for-chunk <temp_dir> chunkNNNN.md`，将输出的 3 列（`原文 | 别名 | 译文`）markdown 表格作为硬性约束注入到该 chunk 的 prompt。术语选取 = (本 chunk 中出现原文或任一别名的术语) ∪ (全书出现频率 top-N 的术语)。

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

已有的 v1 `glossary.json` 会在首次加载时自动升级为 v2。v2 禁止同一个表面词（原文或别名）同时归属于两个不同术语；如果 v1 文件存在同名（polysemous）的重复 source，升级会终止并给出消歧提示 — 手工修复后重新加载即可。

可在两次运行之间编辑 `glossary.json` 修正译法。已存在的 `glossary.json` 不会被覆盖 — 删除它才会重建。`scripts/run_state.py` 会记录每个 chunk 用到的术语及其 `target`，所以之后修改术语表，重译的主要是出现了改动术语的 chunk。译成中文、日文、韩文时（按 `output_lang` 的主子标签判断），会拿这些 chunk 的译文和改动的术语对照；`target` 是空白或单个汉字、假名、韩文音节的没法对照，直接重译。译成其他语言，或读不到 `output_lang` 时，不对照，直接重译这些 chunk。新增别名、大小写、旧版本写入的记录等细则见 SKILL.md 的 Step 3.7 之前。

### 第二步：翻译（并行 subagent）

Skill 分批启动 subagent（默认 8 路并发）。每个 subagent：

1. 读取一个源 chunk（如 `chunk0042.md`）
2. 翻译为目标语言
3. 使用该 chunk 的术语表和相邻 chunk 的短只读上下文
4. 将结果写入 `output_chunk0042.md`
5. 写入 `output_chunk0042.meta.json`，供术语表反馈合并

启动 subagent 前，`scripts/run_state.py plan <temp_dir>` 会判断哪些 chunk 需要翻译、哪些已有输出只需记录状态、哪些无需处理。只有在接管旧 temp 目录且明确希望现有输出按当前术语表重译时，才使用 `--retranslate-untracked`。如果运行中断，重新运行会跳过已有合法输出且状态仍有效的 chunk。翻译失败的 chunk 会自动重试一次。

### 第三步：合并与构建

```bash
python3 scripts/merge_and_build.py --temp-dir book_temp --title "译后书名"
```

可选输出参数：

```bash
python3 scripts/merge_and_build.py --temp-dir book_temp --title "译后书名" --cover cover.jpg --export-name "译后书名"
```

`--title` 会成为阅读器页眉里显示的元数据书名，传入时不要加书名号或引号（外层的 `《》` 会被去掉）。`--cover` 会把显式封面图传给 EPUB 的 Calibre 步骤。`--export-name` 会额外生成如 `译后书名.epub` 的别名副本，同时保留内部 canonical 的 `book.*` 产物。`book_doc`、`book_bilingual`、`input`、`output` 是保留名称（不区分大小写），会在构建前被拒绝，因为它们的 HTML 别名会覆盖 temp 目录里的 `book_doc.html`、`book_bilingual.html`、`input.html` 或 `output.html`。

Skill 不在命令行上传这些值，因为书名和文件名都属于书中文字。agent 把译后书名、导出名和要覆盖的作者分别写进 temp 目录里的 `title.txt`、`export_name.txt` 和 `author.txt`，再运行 `merge_and_build.py --temp-dir <temp_dir>`；没有对应参数时，脚本会读取这些文件。没有 `--cover` 时，它使用 `<temp_dir>/request.json` 里写的封面图片。

合并前校验：
- 每个源 chunk 都有对应的输出文件（1:1 匹配）
- 源 chunk hash 与 manifest 一致（无过时输出）
- 输出文件不为空、非纯空白（whitespace-only）、可正常读取 — 空白 chunk 会中止合并，而不是静默丢失该段内容
- 每个输出 chunk 保留源 chunk 中的全部脚注标记（`[^N]` 和 `[^N]:`），不会留下悬空的引用或注释

校验通过后：合并 → Pandoc 生成 HTML → 注入目录 → Calibre 生成 DOCX、EPUB、PDF。

**双语对照页。** 要求双语或对照版时，skill 在请求里写 `"bilingual": true`（命令行上是 `convert.py --bilingual`），`convert.py` 会在 chunk 的每个顶层块（段落、标题、列表、表格、代码块；绝不在代码块、`:::` 围栏 div、HTML 块或多行表格内部；分隔线和以横线行开头的表格不单独加标记，归入前一块）上方加一行 `<!-- tb:0001.002 -->` 这样的标记，并把打了标记的 chunk 记在 `<temp_dir>/bilingual.json` 里；去掉标记行后，chunk 和不加标记时切出来的完全相同。译者把每个标记留在它那一段译文的上方；有 `bilingual.json` 的 temp 目录每次构建都会按标记把原文和译文配对，生成 `book_bilingual.html`：宽屏左右两栏，窄屏原文在上、译文在下，并带有章节目录。没有 `bilingual.json` 的 temp 目录照旧构建，chunk 里一个字节都不去，书里本来就有的标记样文字也不动。两边都只有同一张图的块只显示一次，横跨两栏，alt 文字用译文那边的。译文丢失、多出或挪动了标记的 chunk 会整块对照；代码块、围栏 div、表格或 HTML 元素跨过了几对的 chunk 也整块对照（跨进下一个 chunk 时和它并成一块）；构建会列出它们和原因。标记行前面带行号的，比如 `30|<!-- tb:0001.002 -->`，照常配对，合并时连行号整行去掉；构建会列出这样的 chunk，因为照抄了行号的译者可能在别的行也留下了行号。合并时只去掉 `bilingual.json` 列出的 chunk 里的标记，所以 `output.md` 和其他所有产物都和不加标记时一样。只有原文侧包含全部原文 chunk、译文侧包含整份 `output.md`、而且标签都配平时，对照页才是 OK；否则为 FAILED 并写明原因，之前生成的对照页保持原样。对照页需要 Pandoc，没有 Pandoc 时为 SKIPPED；每次构建都会从 chunk 重新生成，所以和定点修正一样，`--cleanup` 之后就无法再生成。temp 目录保持它切分时的样子：不带标记切分的，之后再要双语也保留原有 chunk，对照页按整块配对；带标记切分的会一直保留标记。只要要求过一次双语，temp 目录里就有 `bilingual.json`，之后的请求怎么写，构建都会生成对照页。没有双语版的 DOCX、EPUB 或 PDF。

构建最后会列出各格式的结果。OK 表示本次构建生成了该格式，或者它的文件已经存在、且不比生成它所用的 HTML、图片和封面旧，这时文件原样保留。SKIPPED 表示该格式需要生成但没装它所需的程序（DOCX、EPUB、PDF 需要 Calibre，对照页需要 Pandoc），或者对照页没有可用的 chunk；各格式都是 OK 或 SKIPPED 时，构建以 0 退出。FAILED 表示没能生成该格式：构建会打印原因（Calibre 生成的格式，最后是 Calibre 输出的末尾部分），保留已生成的格式，并以状态 3 退出。每次转换的时限按 `book_doc.html` 的大小算，每 MB 240 秒，至少 10 分钟（一本 1216 个 chunk 的测试书约 24 分钟，它的 PDF 实际用了约 5 分钟），构建在开始转换前会打印这个时限；机器慢得多时，转换仍可能超时。PDF 生成失败后会重试一次。超时、收到 SIGTERM 或 SIGHUP、WebEngine 在 macOS 沙箱里中止时均不重试。Calibre 先在工作目录里写出每个格式，写完整后才改名到正式位置，所以失败的转换既不会新建、截断，也不会替换 `book.*` 文件。放弃一次转换时（超时、失败，或用 Ctrl+C 中断构建），构建会先结束 Calibre 启动的所有进程，再删除工作目录、开始下一个格式；只有信号恰好落在一次意外错误之后的极短瞬间，这些进程才可能留在后台。先按 PATH 顺序尝试 PATH 上的每个 `ebook-convert`，再看 Calibre 的常见安装位置；每次构建只找一次。

构建完成后中间文件会保留在 temp 目录里，因此少量译文有问题时不必整本重译：可以直接修改对应的 `output_chunkNNNN.md`，再运行 `python3 scripts/run_state.py record <temp_dir> chunkNNNN`；也可以删除该文件后重新运行 Skill 重译它。`record` 会把这个 chunk 标记为与当前术语表和源文一致，所以先运行 `python3 scripts/run_state.py plan <temp_dir>` 看一下：如果这个 chunk 因为术语表或源文有改动而被列入重译，就在修改时一并改掉，或者改为重译。如果改动的是源 chunk 本身，要先重跑 `convert.py`，让 `manifest.json` 记下新内容，否则合并会报“Source changed since splitting”。这次重跑不要带 `--strip-page-numbers` 这类页码参数：chunk 已存在时它们会让 `convert.py` 停下，而不是丢掉 chunk。重新运行 Skill 时，计划里还可能列出翻译之后术语有变动的其他 chunk，Skill 会先询问再重译。然后重跑 `merge_and_build.py`：只要有 chunk 比 `output.md` 新，它就会重新合并并重新生成各格式成品。不要直接改 `output.md` — 之后任何一次重新合并都会用 chunk 重建它。`--cleanup` 会永久删除 `chunk*.md`、`output_chunk*.md`、`input.*` 和 `output.html`，之后就无法再做这类局部修订；只在整本书定稿后使用。

**注意：** `{book_name}_temp/` 是单次翻译运行的工作目录。如果修改了标题、作者、模板或图片资源，建议使用新的 temp 目录，或在重跑前运行 `python3 scripts/merge_and_build.py --temp-dir book_temp --delete-outputs`：它会删除之前的构建在 `build_outputs.json` 里记下、此后没有改动过的最终产物（`book.html`、`book_doc.html`、`output.html`、`book.docx`、`book.epub`、`book.pdf`、`book_bilingual.html`）和 `--export-name` 副本，chunk 和译文都会保留。这些名字下的其他文件，比如不做记录的旧版本生成的产物，或之后改过的文件，它会留下并逐个说明原因，然后以错误退出；请自己删除或移走这些文件，再运行一次。改输出语言需要重新翻译，请使用新的 temp 目录。

## 项目结构

| 文件 | 用途 |
|------|------|
| `SKILL.md` | Agent Skill 定义 — 编排完整流程 |
| `.claude-plugin/marketplace.json` | Claude Code 和 GitHub Copilot CLI 的插件市场清单（单个插件，source 为 `./`） |
| `scripts/convert.py` | 经 Calibre HTMLZ、PDF 解析器或直接导入 Markdown 生成 Markdown 分块 |
| `scripts/manifest.py` | Chunk manifest：SHA-256 追踪与合并校验 |
| `scripts/glossary.py` | 术语表管理：为每个 chunk 生成专属术语对照表，保证全书译名一致 |
| `scripts/chunk_context.py` | 为 subagent prompt 提供上一/下一 chunk 的只读摘录 |
| `scripts/meta.py` | 子 agent 单 chunk 观察文件 schema（`output_chunkNNNN.meta.json`） |
| `scripts/merge_meta.py` | 批次边界合并：子 agent 观察 → canonical 术语表 |
| `scripts/run_state.py` | 精确重译规划器和 `run_state.json` 记录器 |
| `scripts/sections.py` | 识别 EPUB 区块，校验 EPUB 和 DOCX 的选译边界 |
| `scripts/docx_sections.py` | 根据 Word 样式、标题、分页符和分节符识别 DOCX 区块 |
| `scripts/docx_input.py` | 在 DOCX 临时副本中标记区块边界，供 Calibre 转换 |
| `scripts/markdown_sections.py` | 在导入的 Markdown 中识别封面、扉页、章节边界和目录链接 |
| `scripts/pdf_sections.py` | 根据 Calibre HTMLZ 中的标题和页首锚点识别 PDF 区段 |
| `scripts/bilingual.py` | 双语对照页的段落标记，以及按标记配对原文和译文 |
| `scripts/merge_and_build.py` | 合并 chunks → HTML → DOCX/EPUB/PDF |
| `scripts/calibre_html_publish.py` | Calibre 格式转换封装 |
| `scripts/calibre_runner.py` | 查找 Calibre 的 `ebook-convert`；运行它，并在超时、失败或中断后结束它启动的所有进程 |
| `scripts/template.html` | 网页 HTML 模板，含浮动目录 |
| `scripts/template_ebook.html` | 电子书 HTML 模板 |
| `tests/baselines/` | 纳入仓库的完整链路 baseline 输入 |
| `tests/.artifacts/` | 被忽略的完整链路测试产物 |

## 常见问题

| 问题 | 解决方案 |
|------|----------|
| `Calibre ebook-convert not found` | 安装 Calibre，确保 `ebook-convert` 在 PATH 中 |
| `Calibre's ebook-convert is installed but does not run` | `ebook-convert --version` 出错，或 10 秒内没有响应；报错会列出找到的每个 `ebook-convert` 和出了什么问题。自己运行这条命令看原因，或者重装 Calibre |
| 大书出现 `.pdf: FAILED (timed out)` | 一些 Linux 发行版自带的 Calibre（例如 Ubuntu 24.04 的 Calibre 7.6.0）在大约一千个 chunk 的书上会耗尽渲染进程的内存，一直卡到超时。从 [calibre-ebook.com](https://calibre-ebook.com/download_linux) 安装 Calibre，让它的 `ebook-convert` 排在 PATH 最前面，再运行一次 `merge_and_build.py`。它很吃内存：一本 1216 个 chunk 的测试书用了约 9 GB |
| `Manifest validation failed` | 源 chunk 在拆分后被修改 — 重新运行 `convert.py` |
| `was created from different source bytes` | temp 目录属于另一个源文件，或另一本书的文件名化简后得到了同一个 temp 目录名 — 换一个 `--temp-root`（Skill 请求文件里的 `temp_root`）再转换 |
| `temp_root ...: the part ... has characters other than letters, digits ...` | temp 目录路径会放进 shell 命令，只能含字母、数字、`.`、`_`、`-` 和 `/`。换一个这样的目录，或者不设 `--temp-root` |
| `... is a symlink, and translate-book never renames a symlink` | 旧版本为这本书建的 temp 目录是个符号链接。自己把它指向的目录移到新名称下，或者换一个 `--temp-root` 转换 |
| `... already exists and is not known to hold this book's conversion` | 这本书之前的运行在旧 temp 目录名下，而新名称已被占用。把占用新名称的目录改名或移走，或者换一个 `--temp-root` 转换 |
| `unexpected file 'chunk1.md'`（或其他像 chunk 的文件名） | temp 目录里有个文件看着像 chunk，却不是 `chunk0001.md` 这样的名字。用文件管理器改名或移走它，不要用 shell 命令，因为它的名字里可能带有 shell 语法 |
| `source_fingerprint.json cannot be read`，或 `... is not empty and holds no translate-book conversion` | temp 目录里有 `convert.py` 无法确认属于这本书的内容：解析不了或缺字段的指纹，或者不是它写的文件。它不会改动那里的任何东西；换一个 `--temp-root` 来转换 |
| `... parsed already exists` | temp 目录里有一个不是本次运行创建的 `parsed/` 目录。`convert.py` 既不使用也不改动它；把它改名或移走后再运行 |
| PDF 转换后公式、表格错乱 | 从[第一步](#第一步转换)的表格中选用解析器，换一个 `temp_root`。也可自行提取 Markdown，再用新的 `--temp-root` 转换 `.md` 文件。 |
| `formula(s) were not decoded` / `image(s) were exported as placeholders` | 解析器丢弃了这些内容 — 按警告里的参数重新提取，删除 temp 目录，再运行 `convert.py` |
| `display formula(s) but no inline math` | 解析器把行内公式压成了普通文字（docling 的标准流程就会这样）— 改用 MinerU 或 Marker 重新提取，删除 temp 目录，再运行 `convert.py`。如果文档本来就没有行内公式，忽略即可 |
| `pandoc left N formula(s) as raw TeX` | pandoc 解析不了这段 LaTeX，公式会以 `$$...$$` 原文显示 — 用警告打印的片段找到对应的 `output_chunk*.md` 改正，再运行 `merge_and_build.py` |
| `Blank output` / `Empty output` | 某个 subagent 写出了空白或空的 chunk — 重新运行 skill 让它重译 |
| `Missing source chunk` | 源文件被删除 — 重新运行 `convert.py`：只要这个 chunk 拆分后没被修改过，就会重新写出 |
| `chunkNNNN.md ... is not the chunk of that name that this run splits off ...` | 没有 `manifest.json`，而这个 chunk 和 `input.md` 重新拆分的结果不同（被修改过、被截断，或用别的 chunk 大小拆的）。文件不是你的，就把它移出 temp 目录再运行 `convert.py`；否则换一个 `--temp-root` 转换 |
| `chunkNNNN.md ... is not a chunk of ... input.md: this run splits it into N chunks` | 没有 `manifest.json`，而 `input.md` 重新拆分的结果里没有这个名字的 chunk。把文件移出 temp 目录再运行 `convert.py`；如果它来自这本书更早的一次拆分，换一个 `--temp-root` 转换 |
| `chunkNNNN.md ... is not listed in manifest.json` | 已完成的拆分没有写过这个 chunk，而 `merge_and_build.py` 只合并 `manifest.json` 列出的 chunk，它不会进入书里。把它移出 temp 目录再运行 `convert.py` |
| `chunkNNNN.md ... cannot be written again` | `manifest.json` 列出的某个 chunk 丢失、为空或全是 NUL 字节，而它在拆分后被修改过，重新拆分给不回来。把它放回去，或换一个 `--temp-root` 转换 |
| `manifest.json is not a regular file` / `manifest.json lists no chunks` | 没有哪次拆分会写出这样的 `manifest.json`。把它移出 temp 目录再运行 `convert.py` |
| 翻译不完整 | 重新运行 Skill，会从中断处继续 |
| 构建后发现少量译文需要修改 | 改对应的 `output_chunkNNNN.md` 而不是 `output.md`，再重跑 `merge_and_build.py`（见[第三步](#第三步合并与构建)） |
| 修改标题、模板或图片后输出未更新 | 先运行 `python3 scripts/merge_and_build.py --temp-dir book_temp --delete-outputs`，再重跑 `merge_and_build.py` |
| `--delete-outputs` 留下了文件并以错误退出 | 它只删构建记录过、而且此后没改过的成品，留下的每个文件都会说明原因。请自己删除或移走这些文件，再运行一次 |
| 想去掉 PDF 正文中的页码 | 用 Calibre 全译 PDF 时，会自动删除递增的页码序列，保留年份等零散数字。EPUB 和 DOCX 默认保留独立数字行。用 Calibre 全译时，`--detect-page-numbers` 可为 EPUB 或 DOCX 开启页码检测，`--strip-page-numbers` 会删除所有纯数字行，包括年份和章节编号。使用任一参数时请换一个 `--temp-root`。选译禁用这两个参数，保留提取结果中的独立数字行。Calibre 在提取时可能已删去部分页码。 |
| `output.md exists but manifest invalid` | 旧输出已过时 — 脚本会自动删除并重新合并 |
| `Glossary upgrade rejected: duplicate source` | v2 不允许两个术语共用同一个 source/alias 表面词。手工编辑 `glossary.json` 消歧（例如把一个 source 从 `Apple` 改为 `Apple (Inc.)`）后重新加载。 |
| 在 macOS 的 Codex 沙箱里导出 PDF | 构建默认把 Calibre 配置留在临时工作目录，保留你显式指定的路径。纯文字书可用同一套 Calibre 自带的 `calibre-debug` 和 Qt 离屏排版，分页可能不同，PDF 不带章节书签。含图片、表格或 MathML 的书仍需 WebEngine。如果看到 `.pdf: FAILED (macOS sandbox)`，在允许访问图形服务的桌面环境中沿用原临时目录重新构建即可，无需重新翻译。 |
| PDF 生成失败 | 确认 Calibre 已安装且支持 PDF 输出 |

## 后续规划

[issue #7](https://github.com/deusyu/translate-book/issues/7)（chunk 之间的人名/术语不一致以及代词/性别错误）已于 2026 年 6 月关闭，Phase 1–3 均已发布。当前流水线已覆盖高频实体、别名/拼写漂移、相邻 chunk 的代词上下文，以及术语表变更后的精确重译。整书自然度校验仍是后续质量阶段。整体方案分为四个可独立交付的阶段。

### 设计原则

- **脚本做记账，LLM 做语义合并**。状态管理、schema 校验、去重、hash、IO 是确定性的 Python；命名、性别归属、别名判定、冲突解决交给 LLM。
- **共享状态单写者**。`glossary.json` 和 `run_state.json` 仅由主 agent 写入；子 agent 只读共享状态，并写入各自的 chunk meta 文件。无需加锁。
- **保守合并**。新实体必须有证据；别名合并需要 LLM 判断,不能仅靠字符串相似度；性别默认 `unknown`,仅在显式证据下才升级；canonical 值在冲突时不会被静默覆盖。
- **三层状态,三个独立文件**。`glossary.json`（canonical,子 agent 读取）、`output_chunkNNNN.meta.json`（子 agent 原始观察）、`run_state.json`（编排状态）。

### Phase 1 — 子 agent 反馈 + 术语表合并（已发布）

闭合读写回路。术语表 v2 新增 `id`、`aliases`、`gender`、`confidence`、`evidence_refs`、`notes`（v1 文件首次加载时自动升级；术语表现在是 3 列，`aliases` 参与选词链路）。子 agent 在输出译文的同时生成 `output_chunkNNNN.meta.json`。新增 `scripts/merge_meta.py`（`prepare-merge` / `apply-merge` / `status`）按批次执行保守合并：跨术语 surface form 唯一性、坏 meta 隔离（warn + skip + count）、`evidence_chunks` 与 `used_term_sources` 双路 confidence 升级、FIFO 上限 5。详见 SKILL.md Step 4 / Step 4.5 / Step 5。

### Phase 2 — 代词的邻居上下文（已发布）

`scripts/chunk_context.py` 为每个子 agent prompt 注入 `prev_excerpt`（上一个 chunk 末尾约 300 字）和 `next_excerpt`（下一个 chunk 开头约 300 字），仅作只读上下文参考。不新增状态文件。

### Phase 3 — 精确重译（已发布）

Phase 1 的批次反馈只能向前优化。精确重译通过 `scripts/run_state.py` 和 `run_state.json` 闭合向后的回路：按 chunk 跟踪 `glossary_version_used`、`entity_ids_used`、`output_hash`、源 hash、选中实体的 hash，以及本 chunk 出现的每个术语的 `target`；五条规划规则覆盖缺失/空输出、manifest 源文件漂移、未记录输出、记录后的源文件漂移，以及本 chunk 出现、且新加入或改了 `target` 的术语（中文、日文、韩文对照译文，其他语言不对照直接重译；细则见 SKILL.md）。没在本 chunk 出现的术语，改了也不会让它重译。

### Phase 4 — 冷启动预热（实验性,依赖 Phase 1 的实际数据）

Phase 1 让术语表按批次增长,因此第一批看到的术语表最小,drift 风险最高。可能的方案:顺序冷启动、可变并发、或跳过预热。决策权属于实际跑过完整书的人。

> Phase 4 仍取决于真实书籍运行数据。已发布的 schema 后续如果暴露问题，也应通过兼容性迁移继续演进。

### 平行线路 — Pipeline / UX backlog（部分已发布,独立于 issue #7）

最近几轮 PR 讨论也暴露出一些有价值的工作流改进,但它们都不属于“一次性小补丁”：会触及仓库契约（产物命名、temp-dir 行为、清理语义、或 EPUB 兼容性边界）。当前状态：

- **显式 EPUB 封面支持（已发布）**。`merge_and_build.py --cover <image>` 会在 HTML -> EPUB 的 Calibre 步骤透传封面图；Skill 在请求文件里给出封面，构建时从 temp 目录里那份请求副本读取。`--cover-from <epub>` / EPUB 封面自动提取仍不纳入当前范围,等项目准备好承担不同 EPUB 包布局的解析兼容性后再考虑。(context: closed #3)
- **可配置的 temp 工作目录位置（已发布）**。`convert.py --temp-root <dir>` 保留默认 cwd-local `{book_name}_temp/` 行为，只有显式传参时才改变父目录。(context: closed #4)
- **更安全的 Calibre/Pandoc 噪声清理（部分已发布）**。页码和 Calibre marker 清理已有回归测试保护，保留年份、章节编号和非单调独立数字。后续清理规则继续在测试下增量增加。(context: closed #5)
- **可选的面向用户导出文件名（已发布）**。`merge_and_build.py --export-name <stem>` 生成 alias/copy，同时流水线内部 canonical 产物仍保持 `book.html`、`book_doc.html`、`book.docx`、`book.epub`、`book.pdf`。(context: closed #6)

### 下一步 — 图内文字（issue #66）

[PR #68](https://github.com/deusyu/translate-book/pull/68) 是 [issue #66](https://github.com/deusyu/translate-book/issues/66) 的第一部分，新增了 `scripts/figure_text.py`：列出待识别的图片、校验识别结果的 sidecar 文件、把识别出的文字注入 chunk，让它和正文一起翻译。SKILL.md 目前还没有调用它。

## Star History

如果这个项目对您有帮助，请考虑为其点亮一颗 Star ⭐！

[![Star History Chart](https://api.star-history.com/svg?repos=deusyu/translate-book&type=Date)](https://star-history.com/#deusyu/translate-book&Date)

## 赞助

如果这个项目帮你节省了时间，欢迎赞助支持后续维护和改进。

[![Sponsor](https://img.shields.io/github/sponsors/deusyu?label=Sponsor&logo=github)](https://github.com/sponsors/deusyu)

### 商业赞助

欢迎企业赞助 translate-book，合作方式可以商量，请发邮件至 [rainman.deus@gmail.com](mailto:rainman.deus@gmail.com)。

不接受：

- 在 README 或文档中加入第三方模型平台 / API 中转站的配置教程、Base URL 或环境变量。translate-book 本身不调用任何模型 API，翻译在用户自己的 agent 宿主（Claude Code、Codex、Cursor、OpenClaw 等）里完成。

## License

[MIT](LICENSE)
