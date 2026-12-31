# Rainman Translate Book

[![English](https://img.shields.io/badge/English-48698b)](README.md)
[![简体中文](https://img.shields.io/badge/%E7%AE%80%E4%BD%93%E4%B8%AD%E6%96%87-48698b)](README.zh-CN.md)
[![日本語](https://img.shields.io/badge/%E6%97%A5%E6%9C%AC%E8%AA%9E-48698b)](README.ja.md)
[![한국어](https://img.shields.io/badge/%ED%95%9C%EA%B5%AD%EC%96%B4-48698b)](README.ko.md)
[![Русский](https://img.shields.io/badge/%D0%A0%D1%83%D1%81%D1%81%D0%BA%D0%B8%D0%B9-48698b)](README.ru.md)
[![Español](https://img.shields.io/badge/Espa%C3%B1ol-48698b)](README.es.md)
[![Deutsch (aktuelle Sprache)](https://img.shields.io/badge/Deutsch-97b8dc)](#rainman-translate-book)
[![Français](https://img.shields.io/badge/Fran%C3%A7ais-48698b)](README.fr.md)
[![Português (BR)](https://img.shields.io/badge/Portugu%C3%AAs%20%28BR%29-48698b)](README.pt-BR.md)<br>
[![Website · translate.dyu.sh/de](https://img.shields.io/badge/Website-translate.dyu.sh%2Fde-97b8dc?labelColor=18263a)](https://translate.dyu.sh/de/) [![Anleitung auf Englisch](https://img.shields.io/badge/Anleitung%20auf%20Englisch-48698b)](docs/guide.md)

Das Open-Source-Projekt `translate-book` bietet einen Agent Skill und CLI-Tools, mit denen du ganze Bücher mit KI übersetzen kannst.<br>
Importiere ein Buch im Format EPUB, MOBI, AZW3, PDF, DOCX, TXT, Markdown oder in einem [weiteren unterstützten Format](docs/guide.md#input-formats). Vergleiche die Übersetzung Absatz für Absatz mit dem Original auf einer zweisprachigen HTML-Seite oder exportiere sie als EPUB, Word-Dokument oder PDF.

<p>
<a href="assets/reise/README.md">
  <picture>
    <source media="(prefers-color-scheme: dark) and (max-width: 600px)" srcset="assets/reise/preview-mobile-dark.png">
    <source media="(max-width: 600px)" srcset="assets/reise/preview-mobile.png">
    <source media="(prefers-color-scheme: dark) and (prefers-reduced-motion: reduce)" srcset="assets/reise/preview-dark.png">
    <source media="(prefers-reduced-motion: reduce)" srcset="assets/reise/preview.png">
    <source media="(prefers-color-scheme: dark)" srcset="assets/reise/demo-dark.gif">
    <img src="assets/reise/demo.gif" alt="In Jules Vernes „In 80 Tagen um die Welt“ wird Calcutta im Fahrplan in Kapitel III und bei der Ankunft in Kapitel XIV mit Kalkutta übersetzt.">
  </picture>
</a>
</p>

**[In 80 Tagen um die Welt · Französisch und Deutsch im Vergleich](assets/reise/README.md)** · [Französischer Text (Markdown)](assets/reise/reise.md?raw=true)

## Schnellstart

Du kannst den Skill in Claude Code, Codex, Cursor, OpenClaw und anderen kompatiblen Agenten installieren oder [die CLI mit deinem eigenen Agenten nutzen](#die-cli-mit-dem-eigenen-agenten-nutzen).

```bash
npx skills add deusyu/translate-book
```

Speichere [reise.md](assets/reise/reise.md?raw=true) in deinem Arbeitsverzeichnis und schicke deinem Agenten folgende Anfrage.

```text
Übersetze reise.md mit translate-book aus dem Französischen ins Deutsche.
Verwende für „Calcutta“ im Fahrplan und im Fließtext einheitlich „Kalkutta“.
Behalte die Tabellenstruktur bei und erstelle zusätzlich eine zweisprachige HTML-Seite mit Original und Übersetzung.
```

Fordere die zweisprachige Ausgabe gleich beim ersten Durchlauf an, damit der Konverter die Absatzgrenzen markieren kann. Öffne nach der Übersetzung im Ordner `reise_translated/` die Datei, deren Name auf `_bilingual.html` endet.

- [Ein ganzes EPUB übersetzen und Absatz für Absatz mit dem Original vergleichen (auf Englisch)](https://translate.dyu.sh/en/guides/translate-epub/)
- [Vier KI-Tools für die Buchübersetzung im Vergleich (auf Englisch)](https://translate.dyu.sh/en/guides/book-translation-tools/)
- [Zehn Übersetzungen desselben EPUBs im Test – Zeitaufwand und Tokenverbrauch (auf Englisch)](https://translate.dyu.sh/en/notes/sleepy-hollow/)

### Kompatibilität

Für den Skill muss dein Agent mehrere Unteragenten parallel starten können. [Installiere Python ab Version 3.9, Pandoc und Calibre](docs/guide.md#requirements) unter macOS, Linux oder unter Windows mit WSL. Dein Agent übernimmt die Übersetzung. Für die Nutzung des Modells können Kosten anfallen.

Abschnitte im englischsprachigen Handbuch<br>
[Weitere Installationsmöglichkeiten](docs/guide.md#install) · [Befehle für die einzelnen Agenten und Kurztest](docs/guide.md#compatibility) · [Ausgabedateien](docs/guide.md#outputs) · [Fehlerbehebung](docs/guide.md#troubleshooting)

## Comics und Manga übersetzen

<p>
<a href="https://translate.dyu.sh/demo/comics/">
  <picture>
    <source media="(max-width: 600px)" srcset="assets/comics/preview-mobile.png">
    <source media="(prefers-reduced-motion: reduce)" srcset="assets/comics/in-place.png">
    <img src="assets/comics/tap.gif" alt="Zwei Menschen unter einem roten Schirm. In den Sprechblasen wechselt der japanische Text zu senkrecht gesetztem Chinesisch.">
  </picture>
</a>
</p>

**[Comic ausprobieren · vom Japanischen ins Chinesische](https://translate.dyu.sh/demo/comics/)**

Tippe auf eine Sprechblase, um die Übersetzung direkt darin zu lesen. Tippe erneut darauf, um den Originaltext zu sehen.

Für die [Comicübersetzung](docs/guide.md#comics) aus einem Bild, einem Bilderordner oder einer CBZ-Datei in interaktives HTML brauchst du Pillow und Unteragenten, die Bilder lesen können.

> Übersetze den Comic chapter-1.cbz mit translate-book ins Deutsche.

Öffne `book.html` im Browser, um offline zu lesen. Aktiviere JavaScript, um zwischen Original und Übersetzung zu wechseln.

## Die CLI mit dem eigenen Agenten nutzen

Nutze die [CLI-Werkzeuge](scripts/), um das Buch mit `convert.py` in Textblöcke zu zerlegen. Mit `run_state.py plan` ermittelst du, welche Blöcke noch zu übersetzen sind. Dein Agent verteilt die Übersetzungsaufträge und schreibt für jeden Block die Dateien `output_chunkNNNN.md` und `output_chunkNNNN.meta.json`. Nach jedem Stapel aktualisiert er das Glossar und den Bearbeitungsstand. Führe zum Schluss `merge_and_build.py` aus, um das Buch zu prüfen und zu exportieren.

[Anleitung zum Übersetzen der Textblöcke](SKILL.md#4-parallel-translation-with-sub-agents) · [Gesamter Ablauf](docs/guide.md#pipeline)

## Lange Bücher übersetzen

- **Nach einer Pause weiterarbeiten.** Der Fortschritt wird für jeden Textblock einzeln gespeichert. Beim nächsten Durchlauf lassen sich noch gültige Übersetzungen wiederverwenden.
- **Namen kapitelübergreifend ändern.** Halte Namen und Fachbegriffe in einem gemeinsamen Glossar fest. Wenn du einen Eintrag änderst, kannst du vor der erneuten Übersetzung prüfen, welche Textblöcke betroffen sind. [Beispiel mit dem Weißen Kaninchen (auf Englisch)](https://translate.dyu.sh/en/notes/rename/)
- **Einzelne Abschnitte im Original belassen.** Bitte den Agenten zum Beispiel, den Haupttext zu übersetzen und die Seite mit den Urheberrechtshinweisen sowie das Register auf Englisch zu belassen. [Diese Funktion ist nur für EPUB, PDF, DOCX und Markdown verfügbar](docs/guide.md#sections).
- **Komplexe PDFs vorbereiten.** Für Scans brauchst du eine Texterkennung (OCR). Bei umfangreichen Tabellen oder vielen Formeln solltest du die Datei zuerst mit einem Parser, der das Seitenlayout berücksichtigt, [in Markdown umwandeln](docs/guide.md#convert). Dabei kann sich das Layout ändern.

## Beispiele aus der Community

- [Shitao Wu beschreibt auf Chinesisch](https://shitao5.org/posts/ai-book-translation-workflow/), wie Codex die Übersetzung von 207 Textblöcken mit einem separaten Übersetzungsmodell koordinierte, die Ergebnisse prüfte und das EPUB neu erstellte.
- [Álex Ochoa zeigt in seiner spanischsprachigen Anleitung](https://artificialmente.substack.com/p/leccion-26-traducir-libros-completos), wie du den Skill in Codex installierst, ein Buch übersetzt und die exportierten Dateien prüfst.

## Ausblick

Wir entwickeln derzeit eine App für macOS. Als Nächstes planen wir eine native Windows-App. Außerdem untersuchen wir, wie sich Übersetzungen auf dem Smartphone lesen und mit dem Original vergleichen lassen. [Pläne für den Übersetzungsprozess](docs/guide.md#roadmap)

## Feedback und Beiträge

Bitte [eröffne zuerst ein Issue](https://github.com/deusyu/translate-book/issues). Beschreibe, was du erwartet hast und was tatsächlich passiert ist. Gib das Eingabeformat, die Versionen deines Betriebssystems und der verwendeten Werkzeuge sowie die Schritte zum Reproduzieren des Problems an. Füge Protokolle oder ein Beispiel bei, das du öffentlich teilen kannst. Falls du schon einen Patch hast, ergänze im Issue die wichtigsten Änderungen und die Testergebnisse. Reichst du direkt einen Pull Request ein, schließen wir ihn eventuell und besprechen die Änderungen zuerst in einem Issue.

[Tests im Repository](docs/guide.md#testing) · [X](https://x.com/0xdeusyu) · [Telegram](https://t.me/DeusThink) · [Chinesischsprachige Gruppe](https://t.me/talkdeusyu) · [Chinesischsprachiger Kanal](https://t.me/lovedesuyu) · [E-Mail](mailto:rainman.deus@gmail.com)

## Star History

Wenn dir das Projekt hilft, freuen wir uns über einen Stern auf GitHub.

[![Star History Chart](https://api.star-history.com/svg?repos=deusyu/translate-book&type=Date)](https://star-history.com/#deusyu/translate-book&Date)

<details>
<summary>Sponsoring und geschäftliche Anfragen</summary>

Über [GitHub Sponsors](https://github.com/sponsors/deusyu) kannst du die Pflege des Projekts unterstützen. Für kommerzielles Sponsoring [schreib uns eine E-Mail](mailto:rainman.deus@gmail.com). Das Projekt ruft keine Modell-APIs direkt auf. In der README und der Dokumentation veröffentlichen wir keine Einrichtungsanleitungen, Basis-URLs oder Umgebungsvariablen für Modellplattformen oder API-Proxys von Drittanbietern.

[![Sponsor](https://img.shields.io/github/sponsors/deusyu?label=Sponsor&logo=github)](https://github.com/sponsors/deusyu)

</details>

---

Ein unabhängiges Projekt, inspiriert von [claude_translater](https://github.com/wizlijun/claude_translater) · [MIT-Lizenz](LICENSE)
