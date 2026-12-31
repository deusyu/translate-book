# Rainman Translate Book

[![English](https://img.shields.io/badge/English-48698b)](README.md)
[![简体中文（当前语言）](https://img.shields.io/badge/%E7%AE%80%E4%BD%93%E4%B8%AD%E6%96%87-97b8dc)](#rainman-translate-book)
[![日本語](https://img.shields.io/badge/%E6%97%A5%E6%9C%AC%E8%AA%9E-48698b)](README.ja.md)
[![한국어](https://img.shields.io/badge/%ED%95%9C%EA%B5%AD%EC%96%B4-48698b)](README.ko.md)
[![Русский](https://img.shields.io/badge/%D0%A0%D1%83%D1%81%D1%81%D0%BA%D0%B8%D0%B9-48698b)](README.ru.md)
[![Español](https://img.shields.io/badge/Espa%C3%B1ol-48698b)](README.es.md)
[![Deutsch](https://img.shields.io/badge/Deutsch-48698b)](README.de.md)
[![Français](https://img.shields.io/badge/Fran%C3%A7ais-48698b)](README.fr.md)
[![Português (BR)](https://img.shields.io/badge/Portugu%C3%AAs%20%28BR%29-48698b)](README.pt-BR.md)<br>
[![官网 · translate.dyu.sh](https://img.shields.io/badge/%E5%AE%98%E7%BD%91-translate.dyu.sh-97b8dc?labelColor=18263a)](https://translate.dyu.sh/) [![使用指南](https://img.shields.io/badge/%E4%BD%BF%E7%94%A8%E6%8C%87%E5%8D%97-48698b)](docs/guide.zh-CN.md)

`translate-book` 提供开源的 Agent Skill 和 CLI 工具，让你用 AI 翻译整本书。<br>
支持 EPUB、MOBI、AZW3、PDF、DOCX、TXT、Markdown 等[输入格式](docs/guide.zh-CN.md#input-formats)。你可以在双语网页里逐段核对原文和译文，也可以把译文导出为 EPUB、Word 或 PDF。

<p>
<a href="https://translate.dyu.sh/demo/alice/">
  <picture>
    <source media="(max-width: 600px)" srcset="assets/alice/preview-mobile.jpg">
    <source media="(prefers-reduced-motion: reduce)" srcset="assets/alice/preview.jpg">
    <img src="assets/alice/white-rabbit.gif" alt="试读《爱丽丝梦游仙境》英中对照版。第一章的 White Rabbit 到了第十二章，依然译作“白兔”。">
  </picture>
</a>
</p>

**[试读《爱丽丝梦游仙境》第一章 · 英中对照](https://translate.dyu.sh/demo/alice/)** · [英文 EPUB](assets/alice/alice-ch01.epub?raw=true)

## 快速开始

在 Claude Code、Codex、Cursor、OpenClaw 等兼容的 Agent 中安装 Skill。你也可以[用自己写的 Agent 调用 CLI](#自建-agent-接入)。

```bash
npx skills add deusyu/translate-book
```

把 [alice-ch01.epub](assets/alice/alice-ch01.epub?raw=true) 保存到工作目录，然后把下面这句话发给 Agent。

```text
用 translate-book 把 alice-ch01.epub 翻成中文，生成逐段双语对照网页。
```

想要双语版，第一次就要告诉 Agent，这样拆书时才能标记每一段的位置。翻译完成后，打开 `alice-ch01_translated/` 里以 `_bilingual.html` 结尾的文件就能对照阅读。

- [怎样翻译整本 EPUB，逐段核对原文和译文？](https://translate.dyu.sh/guides/translate-epub/)
- [翻译整本书，四款 AI 工具怎么选？](https://translate.dyu.sh/guides/book-translation-tools/)
- [翻一本书要多久、用多少 token？《睡谷传奇》10 次实测](https://translate.dyu.sh/notes/sleepy-hollow/)

### 兼容性

使用 Skill 的前提是 Agent 能并行启动多个子代理。请在 macOS、Linux 或 Windows 的 WSL 环境中[安装 Python 3.9 及以上版本、Pandoc 和 Calibre](docs/guide.zh-CN.md#requirements)。翻译时会用到你给 Agent 配置的模型，可能产生费用。

[其他安装方式](docs/guide.zh-CN.md#install) · [各 Agent 的调用命令与最小测试](docs/guide.zh-CN.md#compatibility) · [输出文件](docs/guide.zh-CN.md#outputs) · [常见问题](docs/guide.zh-CN.md#troubleshooting)

## 漫画点读

<p>
<a href="https://translate.dyu.sh/demo/comics/">
  <picture>
    <source media="(max-width: 600px)" srcset="assets/comics/preview-mobile.png">
    <source media="(prefers-reduced-motion: reduce)" srcset="assets/comics/in-place.png">
    <img src="assets/comics/tap.gif" alt="红伞下的两句日文对白在气泡里换成了竖排中文。">
  </picture>
</a>
</p>

**[试读《雨夜问刀》· 日文译中文](https://translate.dyu.sh/demo/comics/)**

点右边的气泡，看她说了什么。点左边，看他怎么回。再点同一个气泡，原文就回来了。

[翻译漫画](docs/guide.zh-CN.md#comics)需要 Pillow 和能看图的子代理。可以用单张图片、图片文件夹或 CBZ。

> 用 translate-book 把 chapter-1.cbz 里的漫画翻成中文。

翻好后用浏览器打开 `book.html` 就能离线读。点读需启用 JavaScript。

## 自建 Agent 接入

[命令行工具](scripts/)负责拆书、校验和导出。先用 `convert.py` 把书拆成小块，再用 `run_state.py plan` 找出需要翻译的部分。你的 Agent 分配翻译任务，把每块的译文和元数据分别写入 `output_chunkNNNN.md` 和 `output_chunkNNNN.meta.json`。每翻完一批，更新术语表和进度。最后运行 `merge_and_build.py` 校验译文文件并导出整本书。

[分块翻译约定](SKILL.md#4-parallel-translation-with-sub-agents) · [完整流程](docs/guide.zh-CN.md#pipeline)

## 翻译长书

- **中断后接着译。** 工具会逐块记录进度。重新运行时，仍然有效的译文可以直接复用。
- **统一全书译名。** 人名和地名可以记在同一份术语表里。改了译名，先看看哪些分块受影响，再决定重译哪些。[给“白兔”改名，要重翻多少？](https://translate.dyu.sh/notes/rename/)
- **保留部分原文。** 可以要求“翻译正文，版权页和索引保留英文”。[选译](docs/guide.zh-CN.md#sections)仅适用于 EPUB、PDF、DOCX 和 Markdown。
- **处理复杂 PDF。** 扫描件需要 OCR，公式或表格密集的书可以先[解析为 Markdown](docs/guide.zh-CN.md#convert)。转换后版式可能变化。

## 社区案例

- [吴诗涛的中文实测](https://shitao5.org/posts/ai-book-translation-workflow/)记录了如何让 Codex 调度专用翻译模型处理 207 个分块，校验译文并重新生成 EPUB。
- [Álex Ochoa 的西语教程](https://artificialmente.substack.com/p/leccion-26-traducir-libros-completos)演示了如何在 Codex 中安装这个 Skill、翻译整本书并检查导出的文件。

## 后续规划

我们正在开发 macOS 客户端，之后计划推出原生 Windows 版。我们也在探索如何在手机上阅读译文、对照原文。[翻译功能改进计划](docs/guide.zh-CN.md#roadmap)

## 反馈与贡献

请先[提交 Issue](https://github.com/deusyu/translate-book/issues)，说明你期待的结果、实际遇到的问题、输入格式、系统和工具版本。请附上复现步骤、日志或可公开分享的样本。如果已经写了补丁，请在 Issue 里贴出关键改动和验证结果。未经讨论直接提交的 PR 可能会被关闭，讨论会转到 Issue 里继续。

[仓库测试](docs/guide.zh-CN.md#testing) · [X](https://x.com/0xdeusyu) · [Telegram](https://t.me/DeusThink) · [中文讨论群](https://t.me/talkdeusyu) · [中文频道](https://t.me/lovedesuyu) · [邮件](mailto:rainman.deus@gmail.com)

## Star History

如果这个项目对你有帮助，欢迎在 GitHub 上点个 Star。

[![Star History Chart](https://api.star-history.com/svg?repos=deusyu/translate-book&type=Date)](https://star-history.com/#deusyu/translate-book&Date)

<details>
<summary>赞助与商业合作</summary>

可以通过 [GitHub Sponsors](https://github.com/sponsors/deusyu) 支持维护，也欢迎[邮件洽谈商业赞助](mailto:rainman.deus@gmail.com)。本项目不直接调用模型 API，不在 README 或文档中刊登第三方模型平台或 API 中转站的配置教程、Base URL 或环境变量。

[![Sponsor](https://img.shields.io/github/sponsors/deusyu?label=Sponsor&logo=github)](https://github.com/sponsors/deusyu)

</details>

---

独立开发，灵感来自 [claude_translater](https://github.com/wizlijun/claude_translater) · [MIT 许可证](LICENSE)
