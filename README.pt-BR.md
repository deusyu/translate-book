# Rainman Translate Book

[![English](https://img.shields.io/badge/English-48698b)](README.md)
[![简体中文](https://img.shields.io/badge/%E7%AE%80%E4%BD%93%E4%B8%AD%E6%96%87-48698b)](README.zh-CN.md)
[![日本語](https://img.shields.io/badge/%E6%97%A5%E6%9C%AC%E8%AA%9E-48698b)](README.ja.md)
[![한국어](https://img.shields.io/badge/%ED%95%9C%EA%B5%AD%EC%96%B4-48698b)](README.ko.md)
[![Русский](https://img.shields.io/badge/%D0%A0%D1%83%D1%81%D1%81%D0%BA%D0%B8%D0%B9-48698b)](README.ru.md)
[![Español](https://img.shields.io/badge/Espa%C3%B1ol-48698b)](README.es.md)
[![Deutsch](https://img.shields.io/badge/Deutsch-48698b)](README.de.md)
[![Français](https://img.shields.io/badge/Fran%C3%A7ais-48698b)](README.fr.md)
[![Português (BR) (idioma atual)](https://img.shields.io/badge/Portugu%C3%AAs%20%28BR%29-97b8dc)](#rainman-translate-book)<br>
[![Site · translate.dyu.sh/pt-br](https://img.shields.io/badge/Site-translate.dyu.sh%2Fpt--br-97b8dc?labelColor=18263a)](https://translate.dyu.sh/pt-br/) [![Guia em inglês](https://img.shields.io/badge/Guia%20em%20ingl%C3%AAs-48698b)](docs/guide.md)

O `translate-book` é um projeto de código aberto que reúne uma Agent Skill e ferramentas de linha de comando (CLI) para traduzir livros inteiros com IA.<br>
Importe um livro em EPUB, MOBI, AZW3, PDF, DOCX, TXT, Markdown ou [outro formato compatível](docs/guide.md#input-formats). Compare a tradução com o original, parágrafo por parágrafo, em uma página HTML bilíngue ou exporte a tradução em EPUB, Word ou PDF.

<p>
<a href="assets/andorinha/README.md">
  <picture>
    <source media="(prefers-color-scheme: dark) and (max-width: 600px)" srcset="assets/andorinha/preview-mobile-dark.png">
    <source media="(max-width: 600px)" srcset="assets/andorinha/preview-mobile.png">
    <source media="(prefers-color-scheme: dark) and (prefers-reduced-motion: reduce)" srcset="assets/andorinha/preview-dark.png">
    <source media="(prefers-reduced-motion: reduce)" srcset="assets/andorinha/preview.png">
    <source media="(prefers-color-scheme: dark)" srcset="assets/andorinha/demo-dark.gif">
    <img src="assets/andorinha/demo.gif" alt="A andorinha leva um rubi à costureira e uma safira ao jovem escritor. O chamado do príncipe mantém o ritmo nas duas noites.">
  </picture>
</a>
</p>

**[Ler O Príncipe Feliz em inglês e português](assets/andorinha/README.md)** · [Amostra em inglês (Markdown)](assets/andorinha/andorinha.md?raw=true)

O chamado vem do conto de Oscar Wilde. Os títulos e as frases que resumem as entregas foram escritos para esta demonstração.

## Primeiros passos

Use a skill no Claude Code, Codex, Cursor, OpenClaw ou em outros agentes compatíveis. Você também pode [usar a CLI com seu próprio agente](#usar-a-cli-com-seu-próprio-agente).

```bash
npx skills add deusyu/translate-book
```

Salve [andorinha.md](assets/andorinha/andorinha.md?raw=true) na pasta de trabalho e envie o pedido abaixo ao agente.

```text
Use translate-book para traduzir andorinha.md para o português do Brasil.
Mantenha as três partes do chamado e a repetição nas duas noites.
Gere também um HTML bilíngue com o original ao lado da tradução.
```

Peça a versão bilíngue já na primeira execução para que o conversor possa marcar os limites de cada parágrafo. Quando o processo terminar, abra na pasta `andorinha_translated/` o arquivo cujo nome termina em `_bilingual.html`.

- [Como traduzir um EPUB inteiro e comparar cada parágrafo com o original (em inglês)](https://translate.dyu.sh/en/guides/translate-epub/)
- [Comparação de quatro ferramentas de IA para traduzir livros (em inglês)](https://translate.dyu.sh/en/guides/book-translation-tools/)
- [Tempo e consumo de tokens em dez traduções do mesmo EPUB (em inglês)](https://translate.dyu.sh/en/notes/sleepy-hollow/)

### Compatibilidade

A skill requer um agente que consiga executar vários subagentes em paralelo. [Instale o Python 3.9 ou superior, o Pandoc e o Calibre](docs/guide.md#requirements) no macOS, no Linux ou, se usar Windows, no WSL. Seu agente faz a tradução. O uso do modelo pode gerar cobranças.

[Outras formas de instalação](docs/guide.md#install) · [Comandos por agente e teste mínimo](docs/guide.md#compatibility) · [Arquivos de saída](docs/guide.md#outputs) · [Solução de problemas](docs/guide.md#troubleshooting)

## Traduzir quadrinhos e mangás

<p>
<a href="https://translate.dyu.sh/demo/comics/">
  <picture>
    <source media="(max-width: 600px)" srcset="assets/comics/preview-mobile.png">
    <source media="(prefers-reduced-motion: reduce)" srcset="assets/comics/in-place.png">
    <img src="assets/comics/tap.gif" alt="Duas pessoas sob um guarda-chuva vermelho. As falas em japonês dão lugar à tradução em chinês na vertical.">
  </picture>
</a>
</p>

**[Experimentar o leitor de quadrinhos · do japonês para o chinês](https://translate.dyu.sh/demo/comics/)**

Toque em um balão para ler a tradução no lugar do texto original. Toque de novo para voltar ao original.

Para [traduzir quadrinhos](docs/guide.md#comics) a partir de uma imagem, de uma pasta de páginas ou de um arquivo CBZ e gerar um HTML interativo, use o Pillow e subagentes que consigam ler imagens.

> Traduza os quadrinhos de chapter-1.cbz para o português brasileiro com o translate-book.

Abra `book.html` no navegador para ler offline. Ative o JavaScript para alternar entre o original e a tradução.

## Usar a CLI com seu próprio agente

Com as [ferramentas de linha de comando](scripts/), você pode dividir o livro em trechos com `convert.py` e identificar quais precisam de tradução com `run_state.py plan`. Seu agente coordena os tradutores e grava os arquivos `output_chunkNNNN.md` e `output_chunkNNNN.meta.json` de cada trecho. Ao fim de cada lote, atualiza o glossário e registra o progresso. Execute `merge_and_build.py` para validar e exportar o livro.

[Instruções para traduzir cada trecho](SKILL.md#4-parallel-translation-with-sub-agents) · [Fluxo de trabalho completo](docs/guide.md#pipeline)

## Como trabalhar com livros longos

- **Continue de onde parou.** O progresso é salvo por trecho. Ao retomar o trabalho, o agente pode reaproveitar as traduções que continuam válidas.
- **Altere um nome em vários capítulos.** Mantenha os nomes e termos em um glossário compartilhado. Ao mudar a tradução de uma entrada, você pode conferir quais trechos serão afetados antes de traduzi-los de novo. [Exemplo com o Coelho Branco (em inglês)](https://translate.dyu.sh/en/notes/rename/)
- **Mantenha algumas seções no idioma original.** Você pode pedir ao agente que traduza o corpo do livro e mantenha a página de direitos autorais e o índice remissivo em inglês. [Esta opção está disponível apenas para EPUB, PDF, DOCX e Markdown](docs/guide.md#sections).
- **Prepare PDFs complexos.** Documentos digitalizados precisam de reconhecimento óptico de caracteres (OCR). Se houver tabelas ou equações complexas, primeiro [converta o PDF para Markdown](docs/guide.md#convert) com uma ferramenta que reconheça a estrutura da página. A diagramação pode mudar.

## Exemplos da comunidade

- [Neste artigo em chinês](https://shitao5.org/posts/ai-book-translation-workflow/), Shitao Wu conta como o Codex coordenou a tradução de 207 trechos com outro modelo, conferiu os resultados e gerou o EPUB novamente.
- [O tutorial de Álex Ochoa em espanhol](https://artificialmente.substack.com/p/leccion-26-traducir-libros-completos) mostra como instalar a skill no Codex, traduzir um livro e conferir os arquivos exportados.

## Próximos passos

Estamos desenvolvendo um aplicativo para macOS. Em seguida, planejamos criar um aplicativo nativo para Windows. Também estamos estudando formas de ler e comparar traduções no celular. [Planos para os recursos de tradução](docs/guide.md#roadmap)

## Comentários e contribuições

Antes de enviar alterações, [abra uma issue](https://github.com/deusyu/translate-book/issues). Descreva o que você esperava e o que aconteceu. Informe o formato do arquivo de entrada, as versões do sistema operacional e das ferramentas e os passos para reproduzir o problema. Anexe os logs ou uma amostra que possa compartilhar. Se já tiver um patch, resuma as principais mudanças e os resultados dos testes na issue. Se você enviar um pull request diretamente, podemos fechá-lo e pedir que abra uma issue.

[Testes do repositório](docs/guide.md#testing) · [X](https://x.com/0xdeusyu) · [Telegram](https://t.me/DeusThink) · [Grupo em chinês](https://t.me/talkdeusyu) · [Canal em chinês](https://t.me/lovedesuyu) · [E-mail](mailto:rainman.deus@gmail.com)

## Star History

Se este projeto foi útil para você, deixe uma estrela no GitHub.

[![Star History Chart](https://api.star-history.com/svg?repos=deusyu/translate-book&type=Date)](https://star-history.com/#deusyu/translate-book&Date)

<details>
<summary>Patrocínio e contato comercial</summary>

Você pode apoiar a manutenção do projeto pelo [GitHub Sponsors](https://github.com/sponsors/deusyu) ou [entrar em contato por e-mail](mailto:rainman.deus@gmail.com) para falar sobre patrocínio comercial. O projeto não faz chamadas diretas às APIs dos modelos. Não publicamos no README nem na documentação guias de configuração, URLs base ou variáveis de ambiente para plataformas de modelos de terceiros ou serviços de intermediação de APIs.

[![Sponsor](https://img.shields.io/github/sponsors/deusyu?label=Sponsor&logo=github)](https://github.com/sponsors/deusyu)

</details>

---

Projeto independente inspirado em [claude_translater](https://github.com/wizlijun/claude_translater) · [Licença MIT](LICENSE)
