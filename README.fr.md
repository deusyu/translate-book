# Rainman Translate Book

[![English](https://img.shields.io/badge/English-48698b)](README.md)
[![简体中文](https://img.shields.io/badge/%E7%AE%80%E4%BD%93%E4%B8%AD%E6%96%87-48698b)](README.zh-CN.md)
[![日本語](https://img.shields.io/badge/%E6%97%A5%E6%9C%AC%E8%AA%9E-48698b)](README.ja.md)
[![한국어](https://img.shields.io/badge/%ED%95%9C%EA%B5%AD%EC%96%B4-48698b)](README.ko.md)
[![Русский](https://img.shields.io/badge/%D0%A0%D1%83%D1%81%D1%81%D0%BA%D0%B8%D0%B9-48698b)](README.ru.md)
[![Español](https://img.shields.io/badge/Espa%C3%B1ol-48698b)](README.es.md)
[![Deutsch](https://img.shields.io/badge/Deutsch-48698b)](README.de.md)
[![Français (langue actuelle)](https://img.shields.io/badge/Fran%C3%A7ais-97b8dc)](#rainman-translate-book)
[![Português (BR)](https://img.shields.io/badge/Portugu%C3%AAs%20%28BR%29-48698b)](README.pt-BR.md)<br>
[![Site web · translate.dyu.sh/fr](https://img.shields.io/badge/Site%20web-translate.dyu.sh%2Ffr-97b8dc?labelColor=18263a)](https://translate.dyu.sh/fr/) [![Guide en anglais](https://img.shields.io/badge/Guide%20en%20anglais-48698b)](docs/guide.md)

`translate-book` est un projet open source qui propose un Agent Skill et des outils en ligne de commande (CLI) pour traduire des livres entiers avec l’IA.<br>
Importez un livre au format EPUB, MOBI, AZW3, PDF, DOCX, TXT, Markdown ou dans un [autre format pris en charge](docs/guide.md#input-formats). Comparez chaque paragraphe à l’original sur une page HTML bilingue ou exportez la traduction au format EPUB, Word ou PDF.

<p>
<a href="assets/souris/README.md">
  <picture>
    <source media="(prefers-color-scheme: dark) and (max-width: 600px)" srcset="assets/souris/preview-mobile-dark.png">
    <source media="(max-width: 600px)" srcset="assets/souris/preview-mobile.png">
    <source media="(prefers-color-scheme: dark) and (prefers-reduced-motion: reduce)" srcset="assets/souris/preview-dark.png">
    <source media="(prefers-reduced-motion: reduce)" srcset="assets/souris/preview.png">
    <source media="(prefers-color-scheme: dark)" srcset="assets/souris/demo-dark.gif">
    <img src="assets/souris/demo.gif" alt="La Souris raconte une histoire, mais Alice regarde sa queue. En anglais, tale et tail se prononcent de la même façon.">
  </picture>
</a>
</p>

**[Lire Alice au pays des merveilles en anglais et en français](assets/souris/README.md)** · [Original anglais (Markdown)](assets/souris/souris.md?raw=true)

Deux répliques du chapitre III. Le texte en forme de queue et l’explication du jeu de mots font partie de l’illustration. La lecture bilingue permet de retrouver les deux mots anglais.

## Démarrage rapide

Installez le skill dans Claude Code, Codex, Cursor, OpenClaw ou tout autre agent compatible. Vous pouvez aussi [utiliser les outils en ligne de commande avec votre propre agent](#utiliser-son-propre-agent).

```bash
npx skills add deusyu/translate-book
```

Enregistrez [souris.md](assets/souris/souris.md?raw=true) dans votre dossier de travail, puis envoyez cette demande à votre agent.

```text
Traduis souris.md de l’anglais vers le français avec translate-book.
Distingue « tale » (histoire) de « tail » (queue) dans le dialogue.
Crée aussi une page HTML bilingue avec les deux textes en regard.
```

Demandez la version bilingue dès la première conversion pour que l’outil repère les limites de chaque paragraphe. Une fois la traduction terminée, ouvrez dans `souris_translated/` le fichier dont le nom se termine par `_bilingual.html`.

- [Traduire un EPUB entier et comparer chaque paragraphe à l’original (en anglais)](https://translate.dyu.sh/en/guides/translate-epub/)
- [Comparatif de quatre outils d’IA pour traduire des livres (en anglais)](https://translate.dyu.sh/en/guides/book-translation-tools/)
- [Temps et nombre de tokens pour dix traductions du même EPUB (en anglais)](https://translate.dyu.sh/en/notes/sleepy-hollow/)

### Compatibilité

Votre agent doit pouvoir lancer plusieurs sous-agents en parallèle. [Installez Python 3.9 ou une version ultérieure, Pandoc et Calibre](docs/guide.md#requirements) sous macOS, Linux ou WSL sous Windows. La traduction utilise le modèle de votre agent, ce qui peut entraîner des frais.

[Autres méthodes d’installation](docs/guide.md#install) · [Commandes par agent et test rapide](docs/guide.md#compatibility) · [Fichiers produits](docs/guide.md#outputs) · [Dépannage](docs/guide.md#troubleshooting)

## Traduire des BD et des mangas

<p>
<a href="https://translate.dyu.sh/demo/comics/">
  <picture>
    <source media="(max-width: 600px)" srcset="assets/comics/preview-mobile.png">
    <source media="(prefers-reduced-motion: reduce)" srcset="assets/comics/in-place.png">
    <img src="assets/comics/tap.gif" alt="Sous un parapluie rouge, deux répliques en japonais laissent place à leur traduction en chinois, écrite à la verticale.">
  </picture>
</a>
</p>

**[Essayer la liseuse de BD · du japonais vers le chinois](https://translate.dyu.sh/demo/comics/)**

Touchez une bulle pour y lire la traduction. Touchez-la à nouveau pour retrouver le texte original.

Pour [traduire une BD](docs/guide.md#comics) à partir d’une image, d’un dossier de pages ou d’un fichier CBZ et obtenir un fichier HTML interactif, utilisez Pillow et des sous-agents capables de lire les images.

> Traduis la BD chapter-1.cbz en français avec translate-book.

Ouvrez `book.html` dans votre navigateur pour lire hors ligne. Activez JavaScript pour passer de l’original à la traduction.

## Utiliser son propre agent

Parmi les [outils en ligne de commande](scripts/), `convert.py` découpe le livre en segments et `run_state.py plan` indique lesquels traduire. Votre agent répartit le travail et enregistre, pour chaque segment, la traduction dans `output_chunkNNNN.md` et les métadonnées dans `output_chunkNNNN.meta.json`. Après chaque lot, il met à jour le glossaire et l’état d’avancement. Lancez ensuite `merge_and_build.py` pour vérifier et exporter le livre.

[Consignes de traduction par segment](SKILL.md#4-parallel-translation-with-sub-agents) · [Toutes les étapes](docs/guide.md#pipeline)

## Traduire un livre long

- **Reprendre après une interruption.** L’outil suit la progression segment par segment. À la reprise, il peut réutiliser les traductions encore valides.
- **Harmoniser les noms d’un chapitre à l’autre.** Les noms et les termes sont réunis dans un glossaire commun. Si vous modifiez une entrée, vous pouvez voir quels segments sont concernés avant de les retraduire. [Exemple du Lapin blanc (en anglais)](https://translate.dyu.sh/en/notes/rename/)
- **Garder certaines sections dans la langue d’origine.** Vous pouvez demander de traduire le corps du texte et de laisser la page de copyright et l’index en anglais. [Cette option est réservée aux formats EPUB, PDF, DOCX et Markdown](docs/guide.md#sections).
- **Traiter les PDF complexes.** Les documents numérisés nécessitent une reconnaissance optique de caractères (OCR). Si le livre contient beaucoup de tableaux ou de formules, vous pouvez d’abord le [convertir en Markdown](docs/guide.md#convert) avec un outil qui analyse la mise en page. Celle-ci peut changer lors de la conversion.

## Exemples de la communauté

- [Shitao Wu (en chinois)](https://shitao5.org/posts/ai-book-translation-workflow/) explique comment il a utilisé Codex pour confier 207 segments à un modèle de traduction spécialisé, vérifier le résultat et recréer l’EPUB.
- [Le tutoriel d’Álex Ochoa (en espagnol)](https://artificialmente.substack.com/p/leccion-26-traducir-libros-completos) montre comment installer le skill dans Codex, traduire un livre et vérifier les fichiers exportés.

## Feuille de route

Nous développons une application pour macOS et prévoyons ensuite une version native pour Windows. Nous étudions aussi la possibilité de lire et de comparer les deux textes sur téléphone. [Améliorations prévues pour la traduction](docs/guide.md#roadmap)

## Retours et contributions

Commencez par [ouvrir une issue](https://github.com/deusyu/translate-book/issues). Décrivez le résultat attendu, le résultat obtenu et les étapes pour reproduire le problème. Précisez le format du fichier, le système et la version des outils. Joignez les journaux ou un extrait que vous pouvez partager. Si vous avez déjà un correctif, ajoutez les principales modifications et les résultats des tests à l’issue. Les pull requests envoyées sans discussion préalable peuvent être fermées pour poursuivre les échanges dans une issue.

[Tests du projet](docs/guide.md#testing) · [X](https://x.com/0xdeusyu) · [Telegram](https://t.me/DeusThink) · [Groupe en chinois](https://t.me/talkdeusyu) · [Chaîne en chinois](https://t.me/lovedesuyu) · [E-mail](mailto:rainman.deus@gmail.com)

## Star History

Si ce projet vous est utile, vous pouvez lui donner une étoile sur GitHub.

[![Star History Chart](https://api.star-history.com/svg?repos=deusyu/translate-book&type=Date)](https://star-history.com/#deusyu/translate-book&Date)

<details>
<summary>Soutien financier et partenariats</summary>

Vous pouvez soutenir la maintenance du projet sur [GitHub Sponsors](https://github.com/sponsors/deusyu) ou [nous écrire](mailto:rainman.deus@gmail.com) pour discuter d’un partenariat commercial. Le projet n’appelle directement aucune API de modèle. Le README et la documentation ne publient ni instructions de configuration, ni URL de base, ni variables d’environnement pour les plateformes de modèles ou les relais d’API tiers.

[![Sponsor](https://img.shields.io/github/sponsors/deusyu?label=Sponsor&logo=github)](https://github.com/sponsors/deusyu)

</details>

---

Projet indépendant inspiré de [claude_translater](https://github.com/wizlijun/claude_translater) · [Licence MIT](LICENSE)
