# Rainman Translate Book

[![English](https://img.shields.io/badge/English-48698b)](README.md)
[![简体中文](https://img.shields.io/badge/%E7%AE%80%E4%BD%93%E4%B8%AD%E6%96%87-48698b)](README.zh-CN.md)
[![日本語](https://img.shields.io/badge/%E6%97%A5%E6%9C%AC%E8%AA%9E-48698b)](README.ja.md)
[![한국어](https://img.shields.io/badge/%ED%95%9C%EA%B5%AD%EC%96%B4-48698b)](README.ko.md)
[![Русский](https://img.shields.io/badge/%D0%A0%D1%83%D1%81%D1%81%D0%BA%D0%B8%D0%B9-48698b)](README.ru.md)
[![Español (idioma actual)](https://img.shields.io/badge/Espa%C3%B1ol-97b8dc)](#rainman-translate-book)
[![Deutsch](https://img.shields.io/badge/Deutsch-48698b)](README.de.md)
[![Français](https://img.shields.io/badge/Fran%C3%A7ais-48698b)](README.fr.md)
[![Português (BR)](https://img.shields.io/badge/Portugu%C3%AAs%20%28BR%29-48698b)](README.pt-BR.md)<br>
[![Sitio web · translate.dyu.sh/es](https://img.shields.io/badge/Sitio%20web-translate.dyu.sh%2Fes-97b8dc?labelColor=18263a)](https://translate.dyu.sh/es/) [![Guía en inglés](https://img.shields.io/badge/Gu%C3%ADa%20en%20ingl%C3%A9s-48698b)](docs/guide.md)

`translate-book` es un proyecto de código abierto que incluye una Agent Skill y herramientas de línea de comandos (CLI) para traducir libros enteros con IA.<br>
Importa un libro en EPUB, MOBI, AZW3, PDF, DOCX, TXT, Markdown u [otro formato compatible](docs/guide.md#input-formats). Puedes comparar cada párrafo con el original en una página HTML bilingüe o exportar la traducción como EPUB, documento de Word o PDF.

<p>
<a href="assets/scrooge/README.md">
  <picture>
    <source media="(prefers-color-scheme: dark) and (max-width: 600px)" srcset="assets/scrooge/preview-mobile-dark.png">
    <source media="(max-width: 600px)" srcset="assets/scrooge/preview-mobile.png">
    <source media="(prefers-color-scheme: dark) and (prefers-reduced-motion: reduce)" srcset="assets/scrooge/preview-dark.png">
    <source media="(prefers-reduced-motion: reduce)" srcset="assets/scrooge/preview.png">
    <source media="(prefers-color-scheme: dark)" srcset="assets/scrooge/demo-dark.gif">
    <img src="assets/scrooge/demo.gif" alt="Antes de la visita de Marley, Scrooge dice «¡Paparruchas!». Después apenas consigue pronunciar la primera sílaba.">
  </picture>
</a>
</p>

**[Leer «Cuento de Navidad» en inglés y español](assets/scrooge/README.md)** · [Original en inglés (Markdown)](assets/scrooge/scrooge.md?raw=true)

Dos pasajes de la primera estrofa. El narrador describe la interrupción. «¡Pa…!» es una recreación visual de ese instante.

## Primeros pasos

Instala la skill en Claude Code, Codex, Cursor, OpenClaw y otros agentes compatibles. También puedes [usar la CLI desde tu propio agente](#usar-la-cli-desde-tu-propio-agente).

```bash
npx skills add deusyu/translate-book
```

Guarda [scrooge.md](assets/scrooge/scrooge.md?raw=true) en tu directorio de trabajo y envía esta petición al agente.

```text
Traduce scrooge.md del inglés al español con translate-book.
Usa «paparruchas» para «humbug» y conserva la interrupción que describe el narrador.
Genera también un HTML bilingüe con el original junto a la traducción.
```

Pide la versión bilingüe desde el primer momento para que el conversor pueda marcar los límites de cada párrafo. Cuando termine el proceso, abre en `scrooge_translated/` el archivo cuyo nombre termina en `_bilingual.html`.

- [Cómo traducir un EPUB completo y cotejar cada párrafo con el original (en inglés)](https://translate.dyu.sh/en/guides/translate-epub/)
- [Comparativa de cuatro herramientas de IA para traducir libros (en inglés)](https://translate.dyu.sh/en/guides/book-translation-tools/)
- [Tiempo y consumo de tokens al traducir el mismo EPUB diez veces (en inglés)](https://translate.dyu.sh/en/notes/sleepy-hollow/)

### Compatibilidad

La skill necesita un agente que pueda ejecutar varios subagentes en paralelo. [Instala Python 3.9 o posterior, Pandoc y Calibre](docs/guide.md#requirements) en macOS, Linux o, si usas Windows, en WSL. Tu agente se encarga de la traducción. El uso del modelo puede generar cargos.

[Otras formas de instalación](docs/guide.md#install) · [Comandos por agente y prueba mínima](docs/guide.md#compatibility) · [Archivos de salida](docs/guide.md#outputs) · [Solución de problemas](docs/guide.md#troubleshooting)

## Traducir cómics y manga

<p>
<a href="https://translate.dyu.sh/demo/comics/">
  <picture>
    <source media="(max-width: 600px)" srcset="assets/comics/preview-mobile.png">
    <source media="(prefers-reduced-motion: reduce)" srcset="assets/comics/in-place.png">
    <img src="assets/comics/tap.gif" alt="Dos personajes bajo un paraguas rojo. El diálogo en japonés se sustituye por la traducción al chino en vertical.">
  </picture>
</a>
</p>

**[Probar el lector de cómics · del japonés al chino](https://translate.dyu.sh/demo/comics/)**

Toca un bocadillo para ver la traducción en su sitio. Vuelve a tocarlo para recuperar el original.

Para [traducir cómics](docs/guide.md#comics) a partir de una imagen, una carpeta de páginas o un archivo CBZ y generar un HTML interactivo, necesitas Pillow y subagentes que puedan leer imágenes.

> Traduce el cómic chapter-1.cbz al español con translate-book.

Abre `book.html` en el navegador para leer sin conexión. Activa JavaScript para alternar entre el original y la traducción.

## Usar la CLI desde tu propio agente

Con las [herramientas de línea de comandos](scripts/), usa `convert.py` para dividir el libro en fragmentos y `run_state.py plan` para identificar los que necesitan traducción. Tu agente coordina a los traductores y escribe los archivos `output_chunkNNNN.md` y `output_chunkNNNN.meta.json` de cada fragmento. Al terminar cada lote, actualiza el glosario y registra el progreso. Ejecuta `merge_and_build.py` para validar y exportar el libro.

[Instrucciones para traducir cada fragmento](SKILL.md#4-parallel-translation-with-sub-agents) · [Proceso completo](docs/guide.md#pipeline)

## Cómo trabajar con libros largos

- **Retoma la traducción donde la dejaste.** El progreso se guarda por fragmento. Al reanudar el trabajo, el agente puede reutilizar las traducciones que siguen siendo válidas.
- **Cambia un nombre en varios capítulos.** Guarda los nombres y términos en un glosario compartido. Si cambias la traducción de una entrada, puedes ver a qué fragmentos afecta antes de volver a traducirlos. [Ejemplo con el Conejo Blanco (en inglés)](https://translate.dyu.sh/en/notes/rename/)
- **Conserva algunas secciones en el idioma original.** Puedes pedirle al agente que traduzca el cuerpo del libro y deje en inglés la página de derechos de autor y el índice alfabético. [Esta opción solo está disponible para EPUB, PDF, DOCX y Markdown](docs/guide.md#sections).
- **Prepara los PDF complejos.** Los documentos escaneados requieren reconocimiento óptico de caracteres (OCR). Si hay tablas o ecuaciones complejas, primero [convierte el PDF a Markdown](docs/guide.md#convert) con una herramienta que reconozca la estructura de la página. La maquetación puede cambiar.

## Ejemplos de la comunidad

- [Shitao Wu cuenta en este artículo en chino](https://shitao5.org/posts/ai-book-translation-workflow/) cómo Codex coordinó la traducción de 207 fragmentos con otro modelo, revisó los resultados y volvió a generar el EPUB.
- [El tutorial de Álex Ochoa en español](https://artificialmente.substack.com/p/leccion-26-traducir-libros-completos) muestra cómo instalar la skill en Codex, traducir un libro y revisar los archivos exportados.

## Próximos pasos

Estamos desarrollando una aplicación para macOS. Después tenemos previsto crear una aplicación nativa para Windows. También estamos explorando formas de leer y comparar traducciones en el móvil. [Planes de desarrollo para la traducción](docs/guide.md#roadmap)

## Comentarios y contribuciones

Antes de enviar cambios, [abre una incidencia](https://github.com/deusyu/translate-book/issues). Explica qué esperabas que ocurriera y qué ocurrió. Indica el formato del archivo de entrada, las versiones del sistema operativo y de las herramientas, y los pasos para reproducir el problema. Adjunta los registros o una muestra que puedas compartir. Si ya tienes un parche, resume en la incidencia los cambios principales y los resultados de las pruebas. Si envías una pull request directamente, es posible que la cerremos y te pidamos que abras una incidencia.

[Pruebas del repositorio](docs/guide.md#testing) · [X](https://x.com/0xdeusyu) · [Telegram](https://t.me/DeusThink) · [Grupo en chino](https://t.me/talkdeusyu) · [Canal en chino](https://t.me/lovedesuyu) · [Correo electrónico](mailto:rainman.deus@gmail.com)

## Star History

Si este proyecto te ha resultado útil, puedes darle una estrella en GitHub.

[![Star History Chart](https://api.star-history.com/svg?repos=deusyu/translate-book&type=Date)](https://star-history.com/#deusyu/translate-book&Date)

<details>
<summary>Patrocinio y consultas comerciales</summary>

Puedes apoyar el mantenimiento del proyecto a través de [GitHub Sponsors](https://github.com/sponsors/deusyu) o [escribirnos](mailto:rainman.deus@gmail.com) para consultar las opciones de patrocinio comercial. El proyecto no llama directamente a las API de los modelos. Ni en el README ni en la documentación publicamos guías de configuración, URL base o variables de entorno para plataformas de modelos de terceros o servicios intermediarios de API.

[![Sponsor](https://img.shields.io/github/sponsors/deusyu?label=Sponsor&logo=github)](https://github.com/sponsors/deusyu)

</details>

---

Proyecto independiente inspirado en [claude_translater](https://github.com/wizlijun/claude_translater) · [Licencia MIT](LICENSE)
