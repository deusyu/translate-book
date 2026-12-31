# Rainman Translate Book

[![English](https://img.shields.io/badge/English-48698b)](README.md)
[![简体中文](https://img.shields.io/badge/%E7%AE%80%E4%BD%93%E4%B8%AD%E6%96%87-48698b)](README.zh-CN.md)
[![日本語](https://img.shields.io/badge/%E6%97%A5%E6%9C%AC%E8%AA%9E-48698b)](README.ja.md)
[![한국어](https://img.shields.io/badge/%ED%95%9C%EA%B5%AD%EC%96%B4-48698b)](README.ko.md)
[![Русский (текущий язык)](https://img.shields.io/badge/%D0%A0%D1%83%D1%81%D1%81%D0%BA%D0%B8%D0%B9-97b8dc)](#rainman-translate-book)
[![Español](https://img.shields.io/badge/Espa%C3%B1ol-48698b)](README.es.md)
[![Deutsch](https://img.shields.io/badge/Deutsch-48698b)](README.de.md)
[![Français](https://img.shields.io/badge/Fran%C3%A7ais-48698b)](README.fr.md)
[![Português (BR)](https://img.shields.io/badge/Portugu%C3%AAs%20%28BR%29-48698b)](README.pt-BR.md)<br>
[![Сайт · translate.dyu.sh/ru](https://img.shields.io/badge/%D0%A1%D0%B0%D0%B9%D1%82-translate.dyu.sh%2Fru-97b8dc?labelColor=18263a)](https://translate.dyu.sh/ru/) [![Руководство на английском](https://img.shields.io/badge/%D0%A0%D1%83%D0%BA%D0%BE%D0%B2%D0%BE%D0%B4%D1%81%D1%82%D0%B2%D0%BE%20%D0%BD%D0%B0%20%D0%B0%D0%BD%D0%B3%D0%BB%D0%B8%D0%B9%D1%81%D0%BA%D0%BE%D0%BC-48698b)](docs/guide.md)

`translate-book` — проект с открытым исходным кодом для перевода целых книг с помощью ИИ. В него входят навык для агента (Agent Skill) и утилиты командной строки (CLI).<br>
Загрузите книгу в формате EPUB, MOBI, AZW3, PDF, DOCX, TXT, Markdown или [другом поддерживаемом формате](docs/guide.md#input-formats). На двуязычной HTML-странице можно сверить перевод с оригиналом абзац за абзацем. Перевод можно сохранить в формате EPUB, Word или PDF.

<p>
<a href="assets/edmond/README.md">
  <picture>
    <source media="(prefers-color-scheme: dark) and (max-width: 600px)" srcset="assets/edmond/preview-mobile-dark.png">
    <source media="(max-width: 600px)" srcset="assets/edmond/preview-mobile.png">
    <source media="(prefers-color-scheme: dark) and (prefers-reduced-motion: reduce)" srcset="assets/edmond/preview-dark.png">
    <source media="(prefers-reduced-motion: reduce)" srcset="assets/edmond/preview.png">
    <source media="(prefers-color-scheme: dark)" srcset="assets/edmond/demo-dark.gif">
    <img src="assets/edmond/demo.gif" alt="Мерседес обращается к графу по имени. В подписи к письму сохранены и полное имя, и титул.">
  </picture>
</a>
</p>

**[«Граф Монте-Кристо» на французском и русском языках](assets/edmond/README.md)** · [Оригинал на французском (Markdown)](assets/edmond/edmond.md?raw=true)

Второй отрывок раскрывает финал романа. В первом отрывке Мерседес обращается к герою по имени. В последней главе он подписывает письмо и именем, и титулом.

## Быстрый старт

Установите навык в Claude Code, Codex, Cursor, OpenClaw или другом совместимом агенте. Можно также [подключить своего агента через CLI](#как-подключить-своего-агента-через-cli).

```bash
npx skills add deusyu/translate-book
```

Сохраните [edmond.md](assets/edmond/edmond.md?raw=true) в рабочей папке и отправьте агенту такой запрос.

```text
Переведи edmond.md с французского на русский с помощью translate-book.
Сохрани различие между личным именем и титулом, а также две строки подписи.
Создай двуязычную HTML-страницу с оригиналом и переводом рядом.
```

Попросите о двуязычной версии при первом запуске, чтобы конвертер отметил границы абзацев. Когда перевод будет готов, откройте в папке `edmond_translated/` файл, имя которого заканчивается на `_bilingual.html`.

- [Как перевести целую книгу в формате EPUB и сверить перевод с оригиналом по абзацам (на английском)](https://translate.dyu.sh/en/guides/translate-epub/)
- [Сравнение четырёх ИИ-инструментов для перевода книг (на английском)](https://translate.dyu.sh/en/guides/book-translation-tools/)
- [Затраты времени и токенов на десять переводов одной книги в формате EPUB (на английском)](https://translate.dyu.sh/en/notes/sleepy-hollow/)

### Совместимость

Для работы с навыком агент должен уметь запускать несколько субагентов параллельно. В macOS, Linux или WSL под Windows [установите Python 3.9 или новее, Pandoc и Calibre](docs/guide.md#requirements). Перевод выполняет ваш агент. За использование модели может взиматься плата.

Разделы руководства на английском языке<br>
[Другие способы установки](docs/guide.md#install) · [Команды для разных агентов и минимальный тест](docs/guide.md#compatibility) · [Выходные файлы](docs/guide.md#outputs) · [Устранение неполадок](docs/guide.md#troubleshooting)

## Перевод комиксов и манги

<p>
<a href="https://translate.dyu.sh/demo/comics/">
  <picture>
    <source media="(max-width: 600px)" srcset="assets/comics/preview-mobile.png">
    <source media="(prefers-reduced-motion: reduce)" srcset="assets/comics/in-place.png">
    <img src="assets/comics/tap.gif" alt="Двое под красным зонтом. На месте японских реплик появляется вертикальный текст на китайском.">
  </picture>
</a>
</p>

**[Открыть комикс · с японского на китайский](https://translate.dyu.sh/demo/comics/)**

Нажмите на реплику, чтобы увидеть перевод на её месте. Нажмите ещё раз, чтобы вернуть оригинал.

Чтобы [перевести комикс](docs/guide.md#comics) из одного изображения, папки со страницами или файла CBZ и получить интерактивный HTML, нужны Pillow и субагенты, умеющие читать изображения.

> Переведи комикс chapter-1.cbz на русский с помощью translate-book.

Откройте `book.html` в браузере, чтобы читать без интернета. Для переключения между оригиналом и переводом включите JavaScript.

## Как подключить своего агента через CLI

С помощью [утилит командной строки](scripts/) разбейте книгу на фрагменты (`convert.py`) и определите, какие из них нужно перевести (`run_state.py plan`). Ваш агент распределяет работу между переводчиками, сохраняет для каждого фрагмента файлы `output_chunkNNNN.md` и `output_chunkNNNN.meta.json`, а после каждой партии фрагментов обновляет глоссарий и данные о ходе перевода. Для проверки и экспорта книги запустите `merge_and_build.py`.

[Инструкции по переводу фрагментов](SKILL.md#4-parallel-translation-with-sub-agents) · [Все этапы работы](docs/guide.md#pipeline)

## Работа с большими книгами

- **Продолжайте с того места, где остановились.** Прогресс сохраняется отдельно для каждого фрагмента. При повторном запуске можно использовать готовые переводы, если они по-прежнему актуальны.
- **Меняйте перевод имени сразу в нескольких главах.** Ведите общий глоссарий имён и терминов. Если вы изменили перевод, перед повторным запуском проверьте, какие фрагменты затронет правка. [Пример с Белым Кроликом (на английском)](https://translate.dyu.sh/en/notes/rename/)
- **Оставляйте отдельные разделы на языке оригинала.** Например, попросите перевести основной текст, а страницу с информацией об авторских правах и предметный указатель оставить на английском. [Эта функция доступна только для EPUB, PDF, DOCX и Markdown](docs/guide.md#sections).
- **Учитывайте особенности сложных PDF.** Для сканов требуется распознавание текста (OCR). Если в книге много таблиц или формул, сначала [преобразуйте её в Markdown](docs/guide.md#convert) с помощью инструмента, который учитывает расположение элементов на странице. Вёрстка может измениться.

## Примеры от пользователей

- [В статье на китайском языке](https://shitao5.org/posts/ai-book-translation-workflow/) Shitao Wu рассказывает, как Codex поручил специализированной модели перевести 207 фрагментов книги, проверил результат и заново собрал EPUB.
- [В руководстве на испанском языке](https://artificialmente.substack.com/p/leccion-26-traducir-libros-completos) Álex Ochoa показывает, как установить навык в Codex, перевести книгу и проверить файлы после экспорта.

## Планы развития

Мы разрабатываем приложение для macOS, а затем планируем создать нативное приложение для Windows. Ещё мы изучаем, как удобнее читать перевод на телефоне и сверять его с оригиналом. [Планы по улучшению процесса перевода](docs/guide.md#roadmap)

## Обратная связь и участие в проекте

Сначала [создайте задачу на GitHub](https://github.com/deusyu/translate-book/issues). Опишите, что вы ожидали и что произошло, укажите формат исходного файла, версии ОС и инструментов, а также шаги для воспроизведения проблемы. Приложите логи или пример, который можно опубликовать. Если у вас уже есть патч, укажите в задаче основные изменения и результаты тестов. Если вы сразу отправите пул-реквест, мы можем закрыть его и перенести обсуждение в задачу.

[Тесты проекта](docs/guide.md#testing) · [X](https://x.com/0xdeusyu) · [Telegram](https://t.me/DeusThink) · [Группа на китайском](https://t.me/talkdeusyu) · [Канал на китайском](https://t.me/lovedesuyu) · [Электронная почта](mailto:rainman.deus@gmail.com)

## Star History

Если проект оказался вам полезен, поставьте ему звезду на GitHub.

[![Star History Chart](https://api.star-history.com/svg?repos=deusyu/translate-book&type=Date)](https://star-history.com/#deusyu/translate-book&Date)

<details>
<summary>Спонсорство и коммерческое сотрудничество</summary>

Поддержать проект можно через [GitHub Sponsors](https://github.com/sponsors/deusyu). По вопросам коммерческого спонсорства [напишите нам](mailto:rainman.deus@gmail.com). Проект не обращается к API моделей напрямую. В README и документации мы не публикуем инструкции по настройке сторонних платформ для работы с моделями и API-прокси, их базовые URL и переменные окружения.

[![Sponsor](https://img.shields.io/github/sponsors/deusyu?label=Sponsor&logo=github)](https://github.com/sponsors/deusyu)

</details>

---

Независимый проект, вдохновлённый [claude_translater](https://github.com/wizlijun/claude_translater) · [Лицензия MIT](LICENSE)
