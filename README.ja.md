# Rainman Translate Book

[![English](https://img.shields.io/badge/English-48698b)](README.md)
[![简体中文](https://img.shields.io/badge/%E7%AE%80%E4%BD%93%E4%B8%AD%E6%96%87-48698b)](README.zh-CN.md)
[![日本語（表示中の言語）](https://img.shields.io/badge/%E6%97%A5%E6%9C%AC%E8%AA%9E-97b8dc)](#rainman-translate-book)
[![한국어](https://img.shields.io/badge/%ED%95%9C%EA%B5%AD%EC%96%B4-48698b)](README.ko.md)
[![Русский](https://img.shields.io/badge/%D0%A0%D1%83%D1%81%D1%81%D0%BA%D0%B8%D0%B9-48698b)](README.ru.md)
[![Español](https://img.shields.io/badge/Espa%C3%B1ol-48698b)](README.es.md)
[![Deutsch](https://img.shields.io/badge/Deutsch-48698b)](README.de.md)
[![Français](https://img.shields.io/badge/Fran%C3%A7ais-48698b)](README.fr.md)
[![Português (BR)](https://img.shields.io/badge/Portugu%C3%AAs%20%28BR%29-48698b)](README.pt-BR.md)<br>
[![公式サイト · translate.dyu.sh/ja](https://img.shields.io/badge/%E5%85%AC%E5%BC%8F%E3%82%B5%E3%82%A4%E3%83%88-translate.dyu.sh%2Fja-97b8dc?labelColor=18263a)](https://translate.dyu.sh/ja/) [![使い方](https://img.shields.io/badge/%E4%BD%BF%E3%81%84%E6%96%B9-48698b)](docs/guide.ja.md)

`translate-book` は、AI で本を一冊丸ごと翻訳するためのオープンソースの Agent Skill と CLI ツールを提供します。<br>
EPUB、MOBI、AZW3、PDF、DOCX、TXT、Markdown などの[入力形式](docs/guide.ja.md#input-formats)に対応。対訳 HTML で原文と訳文を段落ごとに見比べられます。訳文は EPUB、Word、PDF で出力できます。

<p>
<a href="assets/cat/README.md">
  <picture>
    <source media="(max-width: 600px)" srcset="assets/cat/preview-mobile.png">
    <source media="(prefers-reduced-motion: reduce)" srcset="assets/cat/preview.png">
    <img src="assets/cat/cat.gif" alt="『吾輩は猫である』を英日対訳で試し読み。第3章では猫が自分の尻尾を追い、第5章ではその尻尾に鼠がぶら下がります。どちらの章でも tail の訳は「尻尾」です。">
  </picture>
</a>
</p>

**[『吾輩は猫である』を英日対訳で読む](assets/cat/README.md)**　·　[英語のサンプル（Markdown）](assets/cat/cat.md?raw=true)

## クイックスタート

Claude Code、Codex、Cursor、OpenClaw などにスキルをインストールします。自作のエージェントからは [CLI を直接呼び出す](#自作エージェントで使う)こともできます。

```bash
npx skills add deusyu/translate-book
```

[cat.md](assets/cat/cat.md?raw=true) を作業フォルダに保存し、エージェントに次のように依頼します。

```text
translate-book を使って cat.md を日本語に訳してください。
どちらの章でも tail は「尻尾」と訳してください。
原文と訳文を段落ごとに並べた対訳 HTML も作ってください。
```

変換時に段落の境界を記録するため、対訳が必要な場合は最初の依頼で指定してください。翻訳が終わったら `cat_translated/` 内のファイル名が `_bilingual.html` で終わるファイルを開きます。

- [EPUB を一冊まるごと翻訳し、段落ごとに原文と照らし合わせる方法（英語）](https://translate.dyu.sh/en/guides/translate-epub/)
- [本の翻訳に使える AI ツール4種を比較（英語）](https://translate.dyu.sh/en/guides/book-translation-tools/)
- [同じ EPUB を10回翻訳して、所要時間とトークン使用量を実測（英語）](https://translate.dyu.sh/en/notes/sleepy-hollow/)

### 互換性

このスキルを使うには、複数のサブエージェントを並列に起動できるエージェントが必要です。macOS、Linux、または Windows 上の WSL に [Python 3.9 以上、Pandoc、Calibre をインストール](docs/guide.ja.md#requirements)してください。翻訳にはお使いのエージェントで設定したモデルを使うため、利用料がかかる場合があります。

[その他のインストール方法](docs/guide.ja.md#install) · [呼び出し方と最小テスト](docs/guide.ja.md#compatibility) · [出力ファイル](docs/guide.ja.md#outputs) · [トラブルシューティング](docs/guide.ja.md#troubleshooting)

## 漫画を翻訳する

<p>
<a href="https://translate.dyu.sh/demo/comics/">
  <picture>
    <source media="(max-width: 600px)" srcset="assets/comics/preview-mobile.png">
    <source media="(prefers-reduced-motion: reduce)" srcset="assets/comics/in-place.png">
    <img src="assets/comics/tap.gif" alt="赤い傘の下で交わす二人の日本語のせりふが、吹き出しの中で縦書きの中国語に変わります。">
  </picture>
</a>
</p>

**[試し読み · 日本語から中国語へ](https://translate.dyu.sh/demo/comics/)**

吹き出しをタップすると、その場に訳文が表示されます。もう一度タップすると原文に戻ります。

[漫画の翻訳](docs/guide.ja.md#comics)には Pillow と画像を読み取れるサブエージェントが必要です。画像 1 枚、画像フォルダー、CBZ ファイルのいずれかを指定できます。

> translate-book で chapter-1.cbz の漫画を日本語に翻訳してください。

翻訳後はブラウザーで `book.html` を開くとオフラインで読めます。吹き出しをタップして訳文を見るには JavaScript を有効にしてください。

## 自作エージェントで使う

[CLI ツール](scripts/)の `convert.py` で本をチャンクに分割し、`run_state.py plan` で翻訳が必要なチャンクを確認します。自作エージェントが翻訳を管理し、チャンクごとに `output_chunkNNNN.md` と `output_chunkNNNN.meta.json` を書き出します。バッチごとに用語集と進捗を更新し、最後に `merge_and_build.py` で検証と出力を行います。

[チャンク翻訳の手順](SKILL.md#4-parallel-translation-with-sub-agents) · [処理の流れ](docs/guide.ja.md#pipeline)

## 長い本を訳すときに

- **中断したところから再開。** チャンクごとに進捗を記録するので、再開時には有効な訳文をそのまま使えます。
- **人名や地名の訳を統一。** 共通の用語集で訳語を変更したら、影響を受けるチャンクを確認して再翻訳の範囲を決められます。[白ウサギの訳名を変えた例（英語）](https://translate.dyu.sh/en/notes/rename/)
- **一部を原文のまま残す。** 「本文を訳して、著作権表示と索引は英語のまま残して」と依頼できます。[選択翻訳](docs/guide.ja.md#sections)は EPUB、PDF、DOCX、Markdown でのみ使えます。
- **複雑な PDF を訳す。** スキャンした PDF には OCR が必要です。数式や表が多い場合は、レイアウトを解析できるツールで先に [Markdown に変換](docs/guide.ja.md#convert)できます。変換後はレイアウトが変わることがあります。

## 活用事例

- [Shitao Wu さんの事例（中国語）](https://shitao5.org/posts/ai-book-translation-workflow/)では、Codex で翻訳専用モデルを使って 207 個のチャンクを翻訳し、結果を検証して EPUB を再構築した過程を紹介しています。
- [Álex Ochoa さんの解説（スペイン語）](https://artificialmente.substack.com/p/leccion-26-traducir-libros-completos)では、Codex にスキルをインストールし、書籍を翻訳して出力ファイルを確認するまでの手順を紹介しています。

## ロードマップ

現在は macOS アプリを開発中で、次に Windows 向けのネイティブアプリを開発する予定です。スマートフォンで訳文を読んだり、原文と見比べたりする方法も検討しています。[翻訳処理の改善計画](docs/guide.ja.md#roadmap)

## フィードバックとコントリビューション

まず [Issue](https://github.com/deusyu/translate-book/issues) で、期待した動作と実際の結果、入力形式、OS とツールのバージョン、再現手順、ログや公開可能なサンプルをお知らせください。修正案があれば、主な変更点と検証結果も添えてください。事前の相談なしに提出された PR は、いったん閉じてIssue での相談をお願いする場合があります。

[リポジトリのテスト](docs/guide.ja.md#testing) · [X](https://x.com/0xdeusyu) · [Telegram](https://t.me/DeusThink) · [グループ（中国語）](https://t.me/talkdeusyu) · [チャンネル（中国語）](https://t.me/lovedesuyu) · [メール](mailto:rainman.deus@gmail.com)

## Star History

このプロジェクトが役に立ったら、GitHub でスターを付けていただけるとうれしいです。

[![Star History Chart](https://api.star-history.com/svg?repos=deusyu/translate-book&type=Date)](https://star-history.com/#deusyu/translate-book&Date)

<details>
<summary>スポンサー・法人のお問い合わせ</summary>

[GitHub Sponsors](https://github.com/sponsors/deusyu) で開発を支援できます。法人スポンサーのご相談は[メール](mailto:rainman.deus@gmail.com)でお受けします。本プロジェクトはモデル API を直接呼び出しません。外部のモデル提供サービスや API 中継サービスの設定手順、ベース URL、環境変数は README やドキュメントには掲載しません。

[![Sponsor](https://img.shields.io/github/sponsors/deusyu?label=Sponsor&logo=github)](https://github.com/sponsors/deusyu)

</details>

---

[claude_translater](https://github.com/wizlijun/claude_translater) に着想を得て独自に開発 · [MIT ライセンス](LICENSE)
