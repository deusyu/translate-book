# Rainman Translate Book

[![English](https://img.shields.io/badge/English-48698b)](README.md)
[![简体中文](https://img.shields.io/badge/%E7%AE%80%E4%BD%93%E4%B8%AD%E6%96%87-48698b)](README.zh-CN.md)
[![日本語](https://img.shields.io/badge/%E6%97%A5%E6%9C%AC%E8%AA%9E-48698b)](README.ja.md)
[![한국어 (현재 언어)](https://img.shields.io/badge/%ED%95%9C%EA%B5%AD%EC%96%B4-97b8dc)](#rainman-translate-book)
[![Русский](https://img.shields.io/badge/%D0%A0%D1%83%D1%81%D1%81%D0%BA%D0%B8%D0%B9-48698b)](README.ru.md)
[![Español](https://img.shields.io/badge/Espa%C3%B1ol-48698b)](README.es.md)
[![Deutsch](https://img.shields.io/badge/Deutsch-48698b)](README.de.md)
[![Français](https://img.shields.io/badge/Fran%C3%A7ais-48698b)](README.fr.md)
[![Português (BR)](https://img.shields.io/badge/Portugu%C3%AAs%20%28BR%29-48698b)](README.pt-BR.md)<br>
[![공식 사이트 · translate.dyu.sh/ko](https://img.shields.io/badge/%EA%B3%B5%EC%8B%9D%20%EC%82%AC%EC%9D%B4%ED%8A%B8-translate.dyu.sh%2Fko-97b8dc?labelColor=18263a)](https://translate.dyu.sh/ko/) [![사용 가이드(영어)](https://img.shields.io/badge/%EC%82%AC%EC%9A%A9%20%EA%B0%80%EC%9D%B4%EB%93%9C%28%EC%98%81%EC%96%B4%29-48698b)](docs/guide.md)

`translate-book`은 AI로 책 한 권을 통째로 번역할 수 있는 에이전트 스킬(Agent Skill)과 CLI 도구를 제공하는 오픈 소스 프로젝트입니다.<br>
EPUB, MOBI, AZW3, PDF, DOCX, TXT, Markdown 등 [다양한 형식](docs/guide.md#input-formats)의 책을 불러와 HTML 페이지에서 원문과 번역문을 문단별로 나란히 읽거나 번역문을 EPUB, Word 문서, PDF로 내보낼 수 있습니다.

<p>
<a href="assets/watson/README.md">
  <picture>
    <source media="(prefers-color-scheme: dark) and (max-width: 600px)" srcset="assets/watson/preview-mobile-dark.png">
    <source media="(max-width: 600px)" srcset="assets/watson/preview-mobile.png">
    <source media="(prefers-color-scheme: dark) and (prefers-reduced-motion: reduce)" srcset="assets/watson/preview-dark.png">
    <source media="(prefers-reduced-motion: reduce)" srcset="assets/watson/preview.png">
    <source media="(prefers-color-scheme: dark)" srcset="assets/watson/demo-dark.gif">
    <img src="assets/watson/demo.gif" alt="1장에서는 홈즈가 왓슨에게, 12장에서는 왓슨이 홈즈에게 묻는다. 두 사람은 서로 하오체를 쓴다.">
  </picture>
</a>
</p>

**[『바스커빌 가의 개』 영어·한국어 대역본 읽기](assets/watson/README.md)** · [영어 원문 (Markdown)](assets/watson/watson.md?raw=true)

1장과 12장에서 두 친구가 서로에게 던지는 질문을 한 대목씩 골랐습니다. 이번 번역에서는 두 사람이 서로 하오체를 쓰도록 했습니다.

## 빠른 시작

Claude Code, Codex, Cursor, OpenClaw 등 호환되는 에이전트에 스킬을 설치하세요. [직접 만든 에이전트에서 CLI를 호출](#직접-만든-에이전트에서-사용하기)할 수도 있습니다.

```bash
npx skills add deusyu/translate-book
```

[watson.md](assets/watson/watson.md?raw=true)를 작업 폴더에 저장하고 에이전트에 다음과 같이 요청하세요.

```text
translate-book으로 watson.md를 영어에서 한국어로 번역해 주세요.
홈즈와 왓슨이 서로 하오체로 말하도록 하고 두 사람의 말투 차이를 살려 주세요.
영어 원문과 한국어 번역문을 문단별로 나란히 보여 주는 HTML 파일도 만들어 주세요.
```

원문과 번역문을 함께 읽으려면 처음부터 대역 HTML을 요청하세요. 파일을 변환할 때 문단의 경계를 표시해야 하기 때문입니다. 번역이 끝나면 `watson_translated/` 폴더에서 이름이 `_bilingual.html`로 끝나는 파일을 여세요.

- [EPUB 한 권을 번역하고 문단별로 원문과 대조하는 방법(영어)](https://translate.dyu.sh/en/guides/translate-epub/)
- [책 번역용 AI 도구 4종 비교(영어)](https://translate.dyu.sh/en/guides/book-translation-tools/)
- [같은 EPUB을 10번 번역해 측정한 소요 시간과 토큰 사용량(영어)](https://translate.dyu.sh/en/notes/sleepy-hollow/)

### 호환성

이 스킬을 사용하려면 에이전트가 여러 하위 에이전트를 병렬로 실행할 수 있어야 합니다. macOS, Linux 또는 Windows의 WSL 환경에 [Python 3.9 이상, Pandoc, Calibre를 설치](docs/guide.md#requirements)하세요. 번역에는 에이전트에 설정된 모델을 사용하므로 사용료가 발생할 수 있습니다.

[다른 설치 방법](docs/guide.md#install) · [에이전트별 실행 명령과 최소 테스트](docs/guide.md#compatibility) · [출력 파일](docs/guide.md#outputs) · [문제 해결](docs/guide.md#troubleshooting)

## 만화 번역하기

<p>
<a href="https://translate.dyu.sh/demo/comics/">
  <picture>
    <source media="(max-width: 600px)" srcset="assets/comics/preview-mobile.png">
    <source media="(prefers-reduced-motion: reduce)" srcset="assets/comics/in-place.png">
    <img src="assets/comics/tap.gif" alt="빨간 우산 아래 두 사람의 일본어 대사가 말풍선 안에서 세로쓰기 중국어로 바뀝니다.">
  </picture>
</a>
</p>

**[만화 미리 읽기 · 일본어에서 중국어로](https://translate.dyu.sh/demo/comics/)**

말풍선을 누르면 그 자리에 번역문이 나타납니다. 다시 누르면 원문으로 돌아갑니다.

이미지 한 장, 이미지 폴더 또는 CBZ 파일의 [만화를 번역](docs/guide.md#comics)해 대화형 HTML로 읽으려면 Pillow와 이미지를 읽을 수 있는 하위 에이전트가 필요합니다.

> translate-book으로 chapter-1.cbz에 있는 만화를 한국어로 번역해 줘.

브라우저에서 `book.html`을 열면 오프라인에서도 읽을 수 있습니다. 말풍선을 눌러 번역을 보려면 JavaScript를 켜세요.

## 직접 만든 에이전트에서 사용하기

[CLI 도구](scripts/) 중 `convert.py`를 실행해 책을 청크로 나누고 `run_state.py plan`으로 번역이 필요한 청크를 확인합니다. 직접 만든 에이전트가 번역 작업을 배분하고 청크마다 `output_chunkNNNN.md`와 `output_chunkNNNN.meta.json`을 저장합니다. 배치가 끝날 때마다 용어집과 진행 상황을 갱신합니다. 마지막으로 `merge_and_build.py`를 실행해 번역 결과를 검증하고 책을 내보냅니다.

[청크별 번역 지침](SKILL.md#4-parallel-translation-with-sub-agents) · [전체 작업 과정](docs/guide.md#pipeline)

## 분량이 많은 책을 번역할 때

- **중단한 곳부터 이어서 번역하기.** 청크별로 진행 상황을 저장하므로 다시 실행해도 여전히 유효한 번역문은 그대로 쓸 수 있습니다.
- **여러 장에 걸쳐 이름 표기 통일하기.** 인명과 지명, 전문 용어를 공통 용어집에 정리합니다. 번역어를 바꾸면 어떤 청크에 영향을 주는지 확인한 뒤 다시 번역할 범위를 정할 수 있습니다. [흰 토끼의 이름을 바꾼 예시(영어)](https://translate.dyu.sh/en/notes/rename/)
- **일부는 원문으로 남기기.** “본문은 번역하되 저작권 표시 페이지와 색인은 영어로 남겨 주세요”라고 요청할 수 있습니다. [선택 번역](docs/guide.md#sections)은 EPUB, PDF, DOCX, Markdown에서만 지원됩니다.
- **복잡한 PDF 번역하기.** 스캔한 PDF는 문자 인식(OCR)이 필요합니다. 표나 수식이 많다면 페이지 구성을 분석하는 도구를 사용해 먼저 [Markdown으로 변환](docs/guide.md#convert)하세요. 변환 과정에서 페이지 레이아웃이 달라질 수 있습니다.

## 사용자 사례

- [Shitao Wu의 사용기(중국어)](https://shitao5.org/posts/ai-book-translation-workflow/)에서는 Codex가 번역 전용 모델에 청크 207개를 맡기고 결과를 검증한 뒤 EPUB을 다시 만든 과정을 소개합니다.
- [Álex Ochoa의 튜토리얼(스페인어)](https://artificialmente.substack.com/p/leccion-26-traducir-libros-completos)에서는 Codex에 스킬을 설치하고 책을 번역한 뒤 출력 파일을 확인하는 방법을 단계별로 설명합니다.

## 개발 계획

현재 macOS 앱을 개발하고 있습니다. 다음으로 Windows용 네이티브 앱을 개발할 계획입니다. 스마트폰에서 번역문을 읽고 원문과 대조할 수 있는 방법도 검토하고 있습니다. [번역 과정 개선 계획](docs/guide.md#roadmap)

## 피드백과 기여

먼저 [이슈를 등록](https://github.com/deusyu/translate-book/issues)해 주세요. 예상한 동작과 실제 결과, 입력 파일 형식, 운영 체제와 도구 버전, 문제를 재현하는 방법을 적고 로그나 공개 가능한 샘플을 첨부해 주세요. 수정한 코드가 있다면 주요 변경 사항과 테스트 결과도 이슈에 적어 주세요. 이슈 없이 바로 제출한 PR은 닫고 이슈에서 논의를 이어 가자고 요청할 수 있습니다.

[저장소 테스트](docs/guide.md#testing) · [X](https://x.com/0xdeusyu) · [Telegram](https://t.me/DeusThink) · [중국어 그룹](https://t.me/talkdeusyu) · [중국어 채널](https://t.me/lovedesuyu) · [이메일](mailto:rainman.deus@gmail.com)

## Star History

이 프로젝트가 도움이 되었다면 GitHub에서 별표를 눌러 주세요.

[![Star History Chart](https://api.star-history.com/svg?repos=deusyu/translate-book&type=Date)](https://star-history.com/#deusyu/translate-book&Date)

<details>
<summary>후원 및 기업 문의</summary>

[GitHub Sponsors](https://github.com/sponsors/deusyu)를 통해 프로젝트 유지보수를 후원할 수 있습니다. 기업 후원은 [이메일](mailto:rainman.deus@gmail.com)로 문의해 주세요. 이 프로젝트는 모델 API를 직접 호출하지 않습니다. README와 문서에는 외부 모델 플랫폼이나 API 중계 서비스의 설정 방법, 기본 URL, 환경 변수를 게시하지 않습니다.

[![Sponsor](https://img.shields.io/github/sponsors/deusyu?label=Sponsor&logo=github)](https://github.com/sponsors/deusyu)

</details>

---

[claude_translater](https://github.com/wizlijun/claude_translater)에서 영감을 받아 독립적으로 개발한 프로젝트입니다. · [MIT 라이선스](LICENSE)
