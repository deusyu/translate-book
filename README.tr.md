# Rainman Translate Book

[![English (İngilizce)](https://img.shields.io/badge/English-1f6b52)](README.md) [![中文 (Çince)](https://img.shields.io/badge/%E4%B8%AD%E6%96%87-1f6b52)](README.zh-CN.md) [![日本語 (Japonca)](https://img.shields.io/badge/%E6%97%A5%E6%9C%AC%E8%AA%9E-1f6b52)](README.ja.md) [![Türkçe (geçerli dil)](https://img.shields.io/badge/T%C3%BCrk%C3%A7e-e9c13f)](#rainman-translate-book) [![Proje sayfası: translate.dyu.sh/en, tek sayfalık rehber](https://img.shields.io/badge/Project_page-translate.dyu.sh%2Fen_%C2%B7_a_one--page_guide-e9c13f?labelColor=1f6b52)](https://translate.dyu.sh/en/)

Claude Code, Codex, Cursor, OpenClaw ve Agent Skills uyumlu diğer ajanlar için paralel alt ajanlar kullanarak tüm kitapları (PDF/DOCX/EPUB) herhangi bir dile çeviren bir Agent Skill.

<p align="center">
  <img src="assets/poster/translate-book-poster-en.jpg" alt="translate-book — paralel olarak çevrilmiş bütün bir kitap: parçalara bölünür, 8 paralel alt ajan tarafından çevrilir, doğrulanır ve eksiksiz bir kitap halinde birleştirilir" width="480">
</p>

> [claude_translater](https://github.com/wizlijun/claude_translater) projesinden esinlenilmiştir. Özgün proje giriş noktası olarak kabuk betiklerini kullanır ve parçalı çeviri gerçekleştirmek için Claude CLI'yi birden çok adım betiğiyle koordine eder. Bu proje iş akışını Claude Code, Codex, Cursor, OpenClaw ve diğer uyumlu ajanlar için bir Agent Skill olarak yeniden yapılandırır; parçaları paralel çevirmek için alt ajanları kullanır ve bildirim (manifest) odaklı bütünlük denetimlerini, devam ettirilebilir çalıştırmaları ve çoklu biçim çıktıyı tek bir işlem hattında birleştirir. Proje yapısı ve uygulaması özgün projeden önemli ölçüde farklı olduğundan, bu bir çatal (fork) değil bağımsız bir projedir.

---

## Nasıl Çalışır

```
Input (PDF/DOCX/EPUB)
  │
  ▼
Calibre ebook-convert → HTMLZ → HTML → Markdown
  (or Markdown from a layout-aware PDF parser, skipping Calibre)
  │
  ▼
Split into chunks (chunk0001.md, chunk0002.md, ...)
  │  manifest.json tracks chunk hashes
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

Her parça, temiz bir bağlam penceresine sahip kendi bağımsız alt ajanını alır. Bu, tek bir oturumda tam bir kitabı çevirirken meydana gelen bağlam birikimini ve çıktı kesilmesini önler.

## Özellikler

- **Paralel alt ajanlar** — her biri yalıtılmış bağlama sahip toplu iş başına 8 eşzamanlı çevirmen
- **Devam ettirilebilir + seçici yeniden çeviri** — sözlüğe duyarlı yeniden çeviriyi izleyen `run_state.json` ile parça düzeyinde devam etme
- **Komşu bağlam** — her parça, zamir ve varlık çözümlemesi için bitişik parçalardan kısa salt okunur alıntılar görebilir
- **Bildirim doğrulaması** — SHA-256 karma izleme, eski veya bozuk çıktıların birleştirilmesini önler
- **Çoklu biçim çıktısı** — HTML (kayan içindekiler tablosuyla), DOCX, EPUB, PDF
- **İsteğe bağlı çıktı denetimleri** — açık EPUB kapağı, özel geçici kök dizin ve kullanıcıya yönelik dışa aktarma takma adları
- **Kabuk açısından güvenli komutlar** — becerinin komutları yalnızca sabit metin içerir; kitabın yolu, başlığı ve diğer kitap metinleri betiklere dosyalar aracılığıyla ulaşır, bu nedenle `$(rm -rf ~).epub` gibi adlandırılmış bir dosya hiçbir şey çalıştıramaz
- **Çok dilli** — herhangi bir dil kodu, ör. zh, en, ja, ko, fr, de, es, it (İtalyanca) veya zh-TW ya da pt-BR gibi bölge içeren bir kod
- **PDF/DOCX/EPUB/Markdown girdisi** — Calibre dönüştürmenin ağır işini üstlenir; formül ve tablo yoğun PDF'ler düzen duyarlı bir ayrıştırıcı ile önceden Markdown'a çıkarılabilir (bkz. [Adım 1](#adım-1-dönüştürme))

## Ön Koşullar

- **macOS veya Linux** — yerel Windows desteklenmez ve betikler orada başlar başlamaz durur. Windows'ta ajanınızı [WSL](https://learn.microsoft.com/windows/wsl/) (Windows Subsystem for Linux) içinde çalıştırın
- **Ajan çalışma zamanı** — Agent Skills'i destekleyen ve bir beceriden alt ajanlar başlatabilen herhangi bir ajan (bkz. [Uyumluluk](#uyumluluk))
- **Calibre** — `ebook-convert` komutu kullanılabilir olmalıdır ([indir](https://calibre-ebook.com/))
- **Pandoc** — HTML↔Markdown dönüştürmesi için ([indir](https://pandoc.org/))
- Şunlarla birlikte **Python 3**:
  - `pypandoc` — isteğe bağlı (`pip install pypandoc`); olmadan `pandoc` ikili dosyası doğrudan çağrılır
  - `beautifulsoup4` — isteğe bağlı, daha iyi içindekiler tablosu oluşturma için (`pip install beautifulsoup4`)
- **Düzen duyarlı bir PDF ayrıştırıcısı** — isteğe bağlı, yalnızca formül ve tablo yoğun PDF'leri önceden Markdown'a çıkarmak için; desteklenen ayrıştırıcılar [Adım 1](#adım-1-dönüştürme) bölümünde listelenmiştir

## Hızlı Başlangıç

### 1. Beceriyi yükleyin

#### Agent Skills uyumlu herhangi bir ajan

```bash
npx skills add deusyu/translate-book
```

Komut, becerinin hangi ajanlar için yükleneceğini sorar. Tek bir ajan için genel olarak yüklemek üzere `-a <agent> -g` geçirin, örneğin `npx skills add deusyu/translate-book -a cursor -g`:

| `-a` | Kurulduğu konum |
|------|--------------|
| `claude-code` | `~/.claude/skills/translate-book` |
| `codex`, `cursor`, `gemini-cli`, `opencode`, `github-copilot` | `~/.agents/skills/translate-book` (ortak) |
| `antigravity` | `~/.gemini/config/skills/translate-book` |
| `openclaw` | `~/.openclaw/skills/translate-book` |

Veya elle yükleyin:

```bash
mkdir -p ~/.agents/skills
git clone https://github.com/deusyu/translate-book.git ~/.agents/skills/translate-book
```

Codex, Cursor, Gemini CLI, OpenCode ve GitHub Copilot `~/.agents/skills/` dizinini okur. Claude Code için bunun yerine `~/.claude/skills/translate-book` içine klonlayın. Yeni yüklenen beceri görünmezse ajanı yeniden başlatın.

#### Eklenti pazar yeri (Claude Code, GitHub Copilot CLI)

Claude Code'da:

```text
/plugin marketplace add deusyu/translate-book
/plugin install translate-book@translate-book
```

GitHub Copilot CLI'da:

```bash
copilot plugin marketplace add deusyu/translate-book
copilot plugin install translate-book@translate-book
```

Beceriyi ya bir eklenti olarak ya da bir beceriler dizinine yükleyin, ikisine birden değil: her iki kopyayı da bulan bir ajan ikisini de yükler. Claude Code'da eklentinin becerisi `/translate-book:translate-book` olarak çağrılır.

#### OpenClaw

```bash
openclaw skills install @deusyu/translate-book
```

### 2. Bir kitabı çevirin

#### Codex

Codex CLI veya IDE uzantısında şunu girin:

```text
$translate-book Translate /path/to/book.pdf into Chinese.
```

Codex ayrıca isteğiniz açıklamasıyla eşleştiğinde beceriyi otomatik olarak seçebilir.

#### Diğer ajanlar

Ajana sorun:

```text
translate /path/to/book.pdf to Chinese
```

Claude Code ve Cursor'da eğik çizgi komutunu da kullanabilirsiniz:

```text
/translate-book translate /path/to/book.pdf to Japanese
```

OpenCode'da istekte `@translate-book` ifadesinden bahsedin.

Beceri tüm işlem hattını otomatik olarak yönetir — dönüştürme, parçalama, paralel çeviri, doğrulama, birleştirme ve tüm çıktı biçimlerini oluşturma.

### 3. Çıktılarınızı bulun

Tüm dosyalar `{book_name}_temp/` geçici dizinindedir; burada `{book_name}` kitabın dosya adının yalnızca harfler, rakamlar, `.`, `_` ve `-` korunmuş halidir: `《三体》（刘慈欣）.epub`, `三体_刘慈欣_temp/` sonucunu verir.

| Dosya | Açıklama |
|------|-------------|
| `output.md` | Birleştirilmiş çevrilmiş Markdown |
| `book.html` | Kayan içindekiler tablosuna sahip web sürümü |
| `book.docx` | Word belgesi |
| `book.epub` | E-kitap |
| `book.pdf` | Baskıya hazır PDF |

## Uyumluluk

Beceri, her parça için bir tane olmak üzere bir beceriden alt ajanlar başlatabilen bir ajana ihtiyaç duyar. Ajan bunu yapamıyorsa, beceri bunu belirtir ve tüm kitabı tek bir bağlamda çevirmek yerine durur.

| Ajan | Durum | Çağırma |
|-------|--------|--------|
| Cursor | Doğrulandı | `/translate-book`, veya görevi tanımlayın |
| Claude Code | Özgün ana bilgisayar; minimal test henüz yeniden çalıştırılmadı | `/translate-book` (eklenti kurulumu: `/translate-book:translate-book`), veya görevi tanımlayın |
| Codex | Doğrulandı | `$translate-book`, veya görevi tanımlayın |
| OpenClaw | Özgün ana bilgisayar; minimal test henüz yeniden çalıştırılmadı | Görevi tanımlayın |
| Antigravity | Kurulabilir, henüz doğrulanmadı | Görevi tanımlayın |
| Gemini CLI | Kurulabilir, henüz doğrulanmadı | Görevi tanımlayın |
| OpenCode | Kurulabilir, henüz doğrulanmadı | `@translate-book`, veya görevi tanımlayın |
| GitHub Copilot | Kurulabilir, henüz doğrulanmadı | Görevi tanımlayın |

"Doğrulandı", ajanın bu minimal testi geçtiği anlamına gelir. Beceriyi yükleyin, ardından birlikte gelen temel bir kitabı dönüştürün:

```bash
S=~/.agents/skills/translate-book   # becerinin kurulum dizini
mkdir -p /tmp/tb-smoke && cd /tmp/tb-smoke
python3 "$S/scripts/convert.py" "$S/tests/baselines/diligent-dick/diligent-dick.epub" --olang zh
```

Ardından ajana şunu sorun:

```text
Use the translate-book skill. Do not convert again; the temp directory is /tmp/tb-smoke/diligent-dick_temp. Only handle chunk0045 and chunk0046, concurrency=2, skip the glossary step, launch one sub-agent per chunk as in Step 4 of SKILL.md to translate them into Chinese, and stop when done.
```

Üç koşulun tümü sağlandığında ajan testi geçer:

1. Döküm `python3 "/absolute/path/scripts/chunk_context.py" …` gösterir, yani `{baseDir}` gerçek bir yola çözümlenmiştir.
2. `diligent-dick_temp/output_chunk0045*` ve `output_chunk0046*` yazma zamanları diğer alt ajanın çalışmasıyla örtüşür, yani parçalar ana ajan tarafından sırayla değil paralel olarak çevrilmiştir.
3. `python3 "$S/scripts/merge_meta.py" status diligent-dick_temp`, `malformed_meta_files: 0` bildirir.

Doğrulandı olarak işaretlenmemiş bir ajanda mı çalıştırdınız? Lütfen ajanı, sürümünü ve üç sonucu içeren bir sorun (issue) açın.

## Depo Test Varlıkları

- Denetlenmiş temel girdiler `tests/baselines/<book-id>/` altındadır.
- Oluşturulan tam işlem hattı çıktıları `tests/.artifacts/` altında yer alır ve commit edilmemelidir.
- `scripts/convert.py` geçerli çalışma dizininin altına `{book_name}_temp/` yazdığı için, oluşturulan dosyaları depo kökünün dışında tutmak amacıyla depo temel testlerini `tests/.artifacts/` içinden çalıştırın.

### Tam İşlem Hattı Temel Örneği

```bash
mkdir -p tests/.artifacts
cd tests/.artifacts
python3 ../../scripts/convert.py ../baselines/standard-alice/standard-alice.epub --olang zh
# ardından çeviriyi beceri aracılığıyla çalıştırın
python3 ../../scripts/merge_and_build.py --temp-dir standard-alice_temp --title "test"
```

## Geri Bildirim ve Katkılar

Lütfen bir pull request ile başlamak yerine ayrıntılı bir GitHub sorunu (issue) açın. Bu proje yapay zekâ destekli bir beceri işlem hattı olarak sürdürülmektedir ve değişikliklerin tek bir bakıcıya ait bağlamda geçerli orkestrasyon kurallarına, parça/bildirim sözleşmelerine, temel varlıklara ve sürüm akışına göre değerlendirilmesi gerekir.

Pull request'ler tercih edilen katkı yolu değildir ve bir sorun lehine kapatılabilir. Zaten bir yamanız varsa fikri, temel farkı (diff), başarısız olan durumu veya doğrulama notlarını soruna ekleyin; bakıcı birleştirmeden önce uygulamayı yeniden düzenleyebilir veya bölebilir.

Yararlı bir sorun şunları içermelidir:

- Mevcut davranış ve beklenen davranış
- PDF/DOCX/EPUB, işletim sistemi, Python, Calibre ve Pandoc sürümleri gibi girdi biçimi ve ortam
- Mümkün olduğunda minimal yeniden üretme adımları veya küçük bir kamu malı örnek
- Hatayı gösteren günlükler, ekran görüntüleri veya oluşturulan dosya adları

## İletişim

Hatalar ve özellik istekleri için lütfen yukarıda açıklandığı şekilde bir [GitHub sorunu](https://github.com/deusyu/translate-book/issues) açın. Sorular, fikirler veya başka herhangi bir şey için bana buradan ulaşabilirsiniz:

| Kanal | Bağlantı |
|---------|------|
| X (Twitter) | [@0xdeusyu](https://x.com/0xdeusyu) |
| Telegram | [@DeusThink](https://t.me/DeusThink) |
| Telegram Grubu (Çince) | [@talkdeusyu](https://t.me/talkdeusyu) |
| Telegram Kanalı (Çince) | [@lovedesuyu](https://t.me/lovedesuyu) |
| E-posta | [rainman.deus@gmail.com](mailto:rainman.deus@gmail.com) |

Ticari sponsorluk için aşağıdaki [Ticari sponsorluk](#ticari-sponsorluk) bölümüne bakın.

Kanal benim yapay zekâ ile birlikte düşünme günlüğümdür; grup onun tartışma alanıdır ve translate-book soruları orada da memnuniyetle karşılanır.

## İşlem Hattı Ayrıntıları

### Adım 1: Dönüştürme

```bash
python3 scripts/convert.py /path/to/book.pdf --olang zh
```

Calibre girdiyi HTMLZ'ye dönüştürür; bu dosya çıkarılıp Markdown'a dönüştürülür, ardından parçalara (her biri ~6000 karakter) bölünür. Bir `manifest.json` daha sonra doğrulama için her kaynak parçasının SHA-256 karmasını kaydeder ve bir `source_fingerprint.json` geçici dizini tam olarak oluşturulduğu kaynak baytlara, ayrıştırıcı ayarlarına ve hedef dile bağlar — değiştirilmiş bir kaynak dosya, farklı ayrıştırıcı ayarları veya başka bir dille yeniden çalıştırmak, eski parçaları sessizce yeniden kullanmak yerine işlemi durdurur. Okunamayan bir `source_fingerprint.json` da durdurur. Parmak izi oluşturmadan önce yaratılmış bir geçici dizin, yalnızca `config.txt` dosyası aynı adda ve aynı hedef dilde bir dosyayı adlandırıyorsa ve çalıştırma hiçbir ayrıştırıcı kullanmıyorsa ilk yeniden çalıştırmada bir uyarıyla benimsenir.

HTML → Markdown adımı ayrıca Calibre'nin biçimlendirmesini yapısal olarak temizler. Metin içinde `<a href="#n1"><sup>1</sup></a>` gibi bir işaretçi bağlantısı ve ona geri dönen bir bağlantıyla açılan bir not paragrafıyla eşleşen EPUB dipnotları, bölüm başına numaralandırmanın birleştirmeden sonra çakışmaması için tüm kitap boyunca numaralandırılmış Pandoc dipnotlarına (`[^1]` metinde, `[^1]: …` paragraftan hemen sonra) dönüşür. Kitap içi bağlantılar metinlerini korur, `{lang="…"}` gibi span öznitelikleri, boş sayfa çapaları ve başlık kimlikleri düşürülür ve tipografik tireler ile tırnaklar `---` veya kaçışlı ASCII tırnakları yerine Unicode olarak kalır. Geri bağlantısı olmayan notlar (örneğin EPUB 3 `<aside>` dipnotları) normal paragraflar olarak kalır.

Varsayılan olarak çalışma dizini geçerli dizin altında `{book_name}_temp/` şeklindedir; burada `{book_name}` dosya adının yalnızca harflerini, rakamlarını, `.`, `_` ve `-` karakterlerini korur, böylece yol bir kabuk komutunda güvenli olur. Aynı yaprak dizin adını farklı bir üst dizin altında tutmak için `--temp-root /path/to/work` kullanın; bu yol yalnızca harfler, rakamlar, `.`, `_`, `-` ve `/` içerebilir. İki dosya adı aynı geçici dizin adına indirgendiğinde, dizin oluşturulur oluşturulmaz yazılan `source_fingerprint.json` kitapları birbirinden ayırır: ikincisi reddedilir ve başka bir `--temp-root` gerektirir. Herhangi bir şey dönüştürmeden önce başarısız olan bir çalıştırma parmak izini yeniden kaldırır, böylece düzeltilmiş ayarlarla yeniden çalıştırma reddedilmez. Daha önceki bir sürümün ham dosya adıyla adlandırdığı bir geçici dizin, doğrulanabilir şekilde aynı kitabı tuttuğunda yeni adla yeniden adlandırılır, aksi takdirde olduğu gibi bırakılır.

Beceri, kitabın yolunu asla bir komuta koymaz. Ajanı `translate-book-request.json` (`input`, `target_lang`, `temp_root`, `cover`, `parser` anahtarları) yazar ve `python3 "{baseDir}/scripts/convert.py" --request translate-book-request.json` komutunu çalıştırır; başarılı bir çalıştırmadan sonra `convert.py` bir kopyasını `<temp_dir>/request.json` olarak saklar ve hâlâ okunanı tutuyorsa istek dosyasını siler. Elle çalıştırıldığında yukarıdaki konumsal biçim eskisi gibi çalışır.

#### Formül ve tablo yoğun PDF'ler: bunun yerine Markdown dönüştürün (isteğe bağlı)

Calibre PDF metnini koordinat sezgisel yöntemleriyle yeniden akıtır. Bu düz metin için işe yarar, ancak akademik ve teknik PDF'ler yapılarını kaybeder: formüller parçalara ayrılır, tablolar satır başına bir hücreye düzleşir ve çok sütunlu sayfalar iç içe geçer. Bu PDF'ler için önce bunları düzen duyarlı bir ayrıştırıcıyla çıkarın ve `convert.py` betiğine yazdığı Markdown'ı verin. `.md` / `.markdown` girdisi Calibre'yi tamamen atlar:

```bash
mineru-kit parse paper.pdf -o paper.md          # veya aşağıdaki tablodan herhangi bir ayrıştırıcı
python3 scripts/convert.py paper.md --olang zh
```

Beceri bunun yerine ayrıştırıcıyı `convert.py` üzerinden çalıştırır: istek dosyasında `parser` değeri `mineru`, `marker` veya `docling` olarak ayarlandığında, `convert.py` ayrıştırıcı başına tek bir sabit komut çalıştırır (`mineru-kit parse <pdf> -o <dir>/book.md`, `marker_single <pdf> --output_dir <dir>`, `docling <pdf> --enrich-formula --output <dir>`), burada `<dir>`, çalıştırma için oluşturduğu ve orada bulunan Markdown'ı dönüştürdükten sonra kaldırdığı `<temp_dir>/parsed/` dizinidir. `parsed/` zaten varsa durur ve olduğu gibi bırakır. Ayrıştırıcı başarısız olduğunda, ayrıştırıcının çıktısının sonunu yazdırır. İstek başka ayrıştırıcı argümanı almaz: ayrıştırıcı sürümünüz bazı argümanlar gerektiriyorsa, ayrıştırıcıyı kendiniz çalıştırın ve yazdığı Markdown'ı yukarıdaki gibi dönüştürün. Modeller ve önbellekler ayrıştırıcının tuttuğu yerde kalır.

Markdown'ı şu kurallara uyuyorsa herhangi bir ayrıştırıcı çalışır:

- `$...$` / `$$...$$` LaTeX olarak **formüller**. Görüntülü matematik blokları asla parçalara bölünmez.
- Markdown boru tabloları veya HTML `<table>` olarak **tablolar**.
- Markdown dosyasının dizinindeki veya alt dizinlerindeki dosyalar olarak ya da base64 veri URI'leri olarak satır içi **görseller**. `convert.py` bunları `{book_name}_temp/images/` içine kopyalar veya çözer, böylece parçalar asla görsel yükü taşımaz. Yolu bu dizinin dışına çıkan (`..`, mutlak bir yol veya sembolik bağlantı yoluyla) bir görsel kopyalanmaz: `convert.py` uyarır ve referansı olduğu gibi bırakır.

| Ayrıştırıcı | Kurulum | Çıkarma | Markdown dosyası | Notlar |
|---|---|---|---|---|
| [MinerU](https://github.com/opendatalab/MinerU) >= 4 | `pip install -U "mineru>=4.0,<5"` | `mineru-kit parse paper.pdf -o paper.md` | `paper.md` | Yalnızca CPU temel katmanı: ~0,8 GB model |
| [Marker](https://github.com/datalab-to/marker) | `pip install marker-pdf` | `marker_single paper.pdf --output_dir out/` | `out/paper/paper.md` | |
| [docling](https://github.com/docling-project/docling) | `pip install docling` | `docling paper.pdf --enrich-formula --output out/` | `out/paper.md` | `--enrich-formula` olmadan her formül `<!-- formula-not-decoded -->` olur. Yalnızca görüntülü formüller tanınır; satır içi matematik düz metin olarak kalır |

Hepsi ilk çalıştırmada ML modelleri indirir, CLI'leri sürümler arasında değişir (bir bayrak reddedilirse `--help` seçeneğini kontrol edin) ve lisansları farklıdır. Markdown hâlâ düşürülmüş bir formül veya görsel için ayrıştırıcının yer tutucusunu (`<!-- formula-not-decoded -->`, `<!-- image -->`) içeriyorsa `convert.py` uyarır: çevirmeden önce uyarının adlandırdığı bayrakla yeniden çıkarın. Satır içi matematik içeren belgeler için MinerU veya Marker kullanın: docling yalnızca görüntülü formülleri korur ve `convert.py` birkaç görüntülü formül bulup satır içi matematik bulamadığında uyarır.

YAML ön maddesi (`title`, `author`, `lang`) `config.txt` dosyasını doldurur ve çeviri için gönderilmez; olmadan, baştaki bir `#` başlığı `original_title` olur. Geçici dizin Markdown dosyasının adını alır, bu nedenle `paper.md`, `paper_temp/` ile eşleşir. Bu dizin `paper.pdf` dosyasından oluşturulduysa `convert.py` kaynak parmak izi uyuşmazlığında durur: başka bir `--temp-root` altında dönüştürün veya artık ihtiyacınız yoksa eski geçici dizini silin. `--strip-page-numbers` ve `--detect-page-numbers` yalnızca Calibre girdisi için geçerlidir.

Derleme zamanında Pandoc `$...$` / `$$...$$` ifadelerini MathML olarak işler, böylece formüller `book.html` ve `book.pdf` dosyalarında ve MathML'i destekleyen okuyucularda `book.epub` içinde dizilir. Calibre'nin DOCX çıktısı MathML dizemez: formüller orada düzleştirilmiş metin ve ardından TeX kaynakları olarak görünür.

### Adım 1.5: Sözlük (parçalar arası terim tutarlılığı)

Her parça temiz bağlamlı bir alt ajan tarafından çevrilir; bu da 100 parçalık bir kitapta aynı özel ismin birden çok çeviri boyunca kayabileceği anlamına gelir. Bunu düzeltmek için beceri çeviriden önce bir sözlük oluşturur:

1. 5 parça örnekleyin (ilk, son, eşit aralıklı 3 orta).
2. Özel isimleri ve yinelenen alan terimlerini çıkarın; kurallı çevirileri seçin.
3. `<temp_dir>/glossary.json` yazın (elle düzenlenebilir şema aşağıdadır).
4. Terim başına sıklıkları doldurmak için `python3 scripts/glossary.py count-frequencies <temp_dir>` çalıştırın (ASCII terimleri, `cat` sözcüğünün `category` ile eşleşmemesi için sözcük sınırı regex'i kullanır; CJK terimleri alt dize kullanır; tek CJK karakterli terimler reddedilir; takma adlar ait oldukları terime sayılır).
5. Her parça için orkestratör `python3 scripts/glossary.py print-terms-for-chunk <temp_dir> chunkNNNN.md` çağırır ve ortaya çıkan 3 sütunlu (`原文 | 别名 | 译文`) markdown tablosunu sert bir kısıtlama olarak o parçanın istemine ekler. Terim seçimi = (kaynağı VEYA herhangi bir takma adı bu parçada geçen terimler) ∪ (kitap genelinde en sık kullanılan ilk N).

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

Mevcut v1 `glossary.json` dosyaları ilk yüklemede otomatik olarak v2'ye yükseltilir. v2 aynı yüzey biçiminin (kaynak veya takma ad) iki farklı terimde görünmesini yasaklar; bir v1 dosyasında çok anlamlı yinelenen kaynaklar varsa yükseltme bir anlam ayrımı iletisiyle durur — dosyayı elle düzeltin ve yeniden yükleyin.

Çevirileri düzeltmek için çalıştırmalar arasında `glossary.json` dosyasını düzenleyin; mevcut `glossary.json` hiçbir zaman üzerine yazılmaz — sıfırdan yeniden oluşturmak için silin. `scripts/run_state.py` her parçanın hangi sözlük terimlerini kullandığını kaydeder, böylece daha sonraki sözlük değişiklikleri (`target`, `category` ve `aliases` düzenlemeleri dahil) durum kaydedildikten sonra yalnızca etkilenen parçaları yeniden çevirir.

### Adım 2: Çeviri (paralel alt ajanlar)

Beceri alt ajanları toplu işler halinde başlatır (varsayılan: 8 eşzamanlı). Her alt ajan:

1. Bir kaynak parçasını okur (ör. `chunk0042.md`)
2. Hedef dile çevirir
3. Parça başına bir terim tablosu ve kısa salt okunur önceki/sonraki alıntılar kullanır
4. Sonucu `output_chunk0042.md` dosyasına yazar
5. Sözlük geri bildirimi için `output_chunk0042.meta.json` gözlemlerini yazar

Alt ajanları başlatmadan önce `scripts/run_state.py plan <temp_dir>` hangi parçaların çeviriye ihtiyacı olduğuna, hangi mevcut çıktıların yalnızca durum kaydına ihtiyacı olduğuna ve hangilerinin değişmediğine karar verir. Yalnızca mevcut çıktıları geçerli sözlükten geçirilmeye zorlanması gereken eski bir geçici dizini benimserken `--retranslate-untracked` kullanın. Bir çalıştırma kesintiye uğrarsa, yeniden çalıştırmak zaten geçerli çıktı dosyalarına ve geçerli duruma sahip olan parçaları atlar. Başarısız olan parçalar otomatik olarak bir kez yeniden denenir.

### Adım 3: Birleştirme ve Derleme

```bash
python3 scripts/merge_and_build.py --temp-dir book_temp --title "translated title"
```

İsteğe bağlı çıktı bayrakları:

```bash
python3 scripts/merge_and_build.py --temp-dir book_temp --title "translated title" --cover cover.jpg --export-name "translated-title"
```

`--title` okuyucuların sayfa üstbilgilerinde gösterdiği meta veri başlığı olur, bu nedenle 书名号 veya tırnak işaretleri olmadan geçirin (sarmalayan bir `《》` çıkarılır). `--cover` EPUB Calibre adımına açık bir görsel geçirir. `--export-name` kurallı `book.*` işlem hattı yapıtlarını korurken `translated-title.epub` gibi takma ad kopyaları oluşturur. `book_doc`, `input` ve `output` adları (büyük/küçük harfe duyarsız) ayrılmıştır ve derlemeden önce reddedilir, çünkü HTML takma adları geçici dizindeki `book_doc.html`, `input.html` veya `output.html` dosyasının üzerine yazacaktır.

Başlıklar ve adlar kitap metni olduğu için beceri bunların hiçbirini komut satırında geçirmez. Ajanı çevrilmiş başlığı, dışa aktarma adını ve bir yazar geçersiz kılmasını geçici dizindeki `title.txt`, `export_name.txt` ve `author.txt` dosyalarına yazar ve bayraklar olmadığında bu dosyaları okuyan `merge_and_build.py --temp-dir <temp_dir>` komutunu çalıştırır. `--cover` olmadan, `<temp_dir>/request.json` dosyasının adlandırdığı kapak görselini kullanır.

Birleştirmeden önce betik şunları doğrular:
- Her kaynak parçasının karşılık gelen bir çıktı dosyası vardır (1:1 eşleşme)
- Kaynak parça karmaları bildirimle eşleşir (eski çıktı yok)
- Hiçbir çıktı dosyası boş, yalnızca boşluk karakterli veya okunamaz değildir — boş bir parça içeriğini sessizce düşürmek yerine birleştirmeyi durdurur
- Hiçbir başvuru veya notun askıda kalmaması için her çıktı parçası kaynak parçasının dipnot işaretçilerini (`[^N]` ve `[^N]:`) korur

Ardından: birleştir → Pandoc HTML → içindekiler tablosu ekle → Calibre DOCX, EPUB, PDF oluşturur.

Ara dosyalar derlemeden sonra geçici dizinde kalır, böylece birkaç kötü pasaj kitabı yeniden çevirmeden düzeltilebilir. Ya etkilenen `output_chunkNNNN.md` dosyasını düzenleyip `python3 scripts/run_state.py record <temp_dir> chunkNNNN` çalıştırın ya da dosyayı silip yeniden çevirmek için beceriyi yeniden çalıştırın. `record` parçayı geçerli sözlük ve kaynakla eşleşiyor olarak işaretler, bu nedenle önce `python3 scripts/run_state.py plan <temp_dir>` çalıştırın: sözlük veya kaynağı değiştiği için o parça yeniden çeviri için sıraya alınmışsa, düzenlemenizde bu değişiklikleri uygulayın veya bunun yerine yeniden çevirin. Kaynak parçanın kendisi düzenlendiyse, `manifest.json` dosyasının değişikliği kaydetmesi için önce `convert.py` betiğini yeniden çalıştırın; aksi takdirde birleştirme "Source changed since splitting" hatasıyla durur. Bu yeniden çalıştırmada `--strip-page-numbers` gibi sayfa numarası bayraklarını dışarıda bırakın: parçalar bir kez var olduğunda bunlar parçaları atmak yerine `convert.py` betiğini durdurur. Bir yeniden çalıştırma, sözlük terimleri çevrildikten sonra değişen diğer parçaları da sıraya alabilir; beceri bunları yeniden çevirmeden önce sorar. Ardından `merge_and_build.py` betiğini yeniden çalıştırın: bir parça `output.md` dosyasından daha yeni olduğunda yeniden birleştirir ve çıktıları yeniden oluşturur. `output.md` dosyasının kendisini düzenlemeyin — sonraki herhangi bir yeniden birleştirme onu parçalardan yeniden oluşturur. `--cleanup` kalıcı olarak `chunk*.md`, `output_chunk*.md`, `input.*` ve `output.html` dosyalarını siler, bu da bu tür düzeltmeleri imkânsız kılar; yalnızca kitapla işiniz bittiğinde kullanın.

**Not:** `{book_name}_temp/` tek bir çeviri çalıştırması için bir çalışma dizinidir. Başlığı, yazarı, şablonu veya görsel varlıkları değiştirirseniz, yeniden çalıştırmadan önce ya temiz bir geçici dizin kullanın ya da `python3 scripts/merge_and_build.py --temp-dir book_temp --delete-outputs` çalıştırın: son yapıtları (`book.html`, `book_doc.html`, `output.html`, `book.docx`, `book.epub`, `book.pdf`) ve `--export-name` kopyalarını siler, parçaları ve çevirileri korur. Farklı bir çıktı dili yeni bir çeviri gerektirir, bu nedenle bunun için temiz bir geçici dizin kullanın.

## Proje Yapısı

| Dosya | Amaç |
|------|---------|
| `SKILL.md` | Ajan beceri tanımı — tüm işlem hattını düzenler |
| `.claude-plugin/marketplace.json` | Claude Code ve GitHub Copilot CLI için eklenti pazar yeri bildirimi (tek eklenti, kaynak `./`) |
| `scripts/convert.py` | Calibre HTMLZ üzerinden PDF/DOCX/EPUB → Markdown parçaları; Markdown girdisi Calibre'yi atlar |
| `scripts/manifest.py` | Parça bildirimi: SHA-256 izleme ve birleştirme doğrulaması |
| `scripts/glossary.py` | Sözlük yönetimi: tutarlı terminoloji için parça başına terim tabloları |
| `scripts/chunk_context.py` | Alt ajan istemleri için salt okunur önceki/sonraki parça alıntıları |
| `scripts/meta.py` | Parça başına alt ajan gözlem dosyası şeması (`output_chunkNNNN.meta.json`) |
| `scripts/merge_meta.py` | Toplu iş sınırı birleştirmesi: alt ajan gözlemleri → kurallı sözlük |
| `scripts/run_state.py` | Seçici yeniden çeviri planlayıcısı ve `run_state.json` kaydedicisi |
| `scripts/merge_and_build.py` | Parçaları birleştir → HTML → DOCX/EPUB/PDF |
| `scripts/calibre_html_publish.py` | Biçim dönüştürmesi için Calibre sarmalayıcısı |
| `scripts/template.html` | Kayan içindekiler tablosuna sahip web HTML şablonu |
| `scripts/template_ebook.html` | E-kitap HTML şablonu |
| `tests/baselines/` | Tam işlem hattı testi için denetlenmiş temel kitap girdileri |
| `tests/.artifacts/` | Yoksayılan tam işlem hattı test çıktıları |

## Sorun Giderme

| Sorun | Çözüm |
|---------|----------|
| `Calibre ebook-convert not found` | Calibre'yi yükleyin ve `ebook-convert` komutunun PATH içinde olduğundan emin olun |
| `Manifest validation failed` | Kaynak parçalar bölündükten sonra değişti — `convert.py` betiğini yeniden çalıştırın |
| `was created from different source bytes` | Geçici dizin farklı bir kaynak dosyaya ait veya başka bir kitabın dosya adı aynı geçici dizin adına indirgeniyor — başka bir `--temp-root` (becerinin istek dosyasındaki `temp_root`) altında dönüştürün |
| `temp_root ...: the part ... has characters other than letters, digits ...` | Geçici dizin yolu kabuk komutlarına girer, bu nedenle yalnızca harfler, rakamlar, `.`, `_`, `-` ve `/` içerebilir. Böyle bir dizin seçin veya `--temp-root` parametresini kullanmayın |
| `... is a symlink, and translate-book never renames a symlink` | Daha önceki bir sürümün bu kitap için oluşturduğu geçici dizin bir sembolik bağlantıdır. İşaret ettiği dizini yeni adın altına kendiniz taşıyın veya başka bir `--temp-root` altında dönüştürün |
| `... already exists and is not known to hold this book's conversion` | Bu kitabın daha önceki çalıştırması eski geçici dizin adının altında ve yeni ad alınmış. Yeni ada sahip dizini yeniden adlandırın veya taşıyın ya da başka bir `--temp-root` altında dönüştürün |
| `unexpected file 'chunk1.md'` (veya parça benzeri başka bir ad) | Geçici dizindeki bir dosya parçaya benziyor ancak `chunk0001.md` gibi adlandırılmamış. Adı kabuk sözdizimi içerebileceğinden kabuk komutu yerine dosya yöneticinizde yeniden adlandırın veya taşıyın |
| `source_fingerprint.json cannot be read`, veya `... is not empty and holds no translate-book conversion` | Geçici dizin `convert.py` betiğinin bu kitaba bağlayamadığı bir şey tutuyor: ayrıştırılamayan veya alanı eksik bir parmak izi ya da kendisinin yazmadığı dosyalar. Orada hiçbir şeyi değiştirmez; başka bir `--temp-root` altında dönüştürün |
| `... parsed already exists` | Bu çalıştırmanın oluşturmadığı bir `parsed/` dizini geçici dizindedir. `convert.py` bunu ne kullanır ne de değiştirir; yeniden adlandırın veya taşıyın, ardından yeniden çalıştırın |
| Dönüştürmeden sonra PDF formülleri/tabloları bozuk | PDF'i [Adım 1](#adım-1-dönüştürme) tablosundaki bir ayrıştırıcıyla çıkarın, eski geçici dizini silin ve `.md` üzerinde `convert.py` çalıştırın |
| `formula(s) were not decoded` / `image(s) were exported as placeholders` | Ayrıştırıcı bu içeriği düşürdü — uyarının adlandırdığı bayrakla yeniden çıkarın, geçici dizini silin ve `convert.py` betiğini yeniden çalıştırın |
| `display formula(s) but no inline math` | Ayrıştırıcı satır içi matematiği düz metne dönüştürdü (docling'in standart işlem hattı bunu yapar) — MinerU veya Marker ile yeniden çıkarın, geçici dizini silin ve `convert.py` betiğini yeniden çalıştırın. Belgede satır içi matematik yoksa yoksayın |
| `pandoc left N formula(s) as raw TeX` | pandoc bu LaTeX'i ayrıştıramadı, bu nedenle formül `$$...$$` metni olarak görünür — uyarının yazdırdığı parçacığı tutan `output_chunk*.md` içinde düzeltin, ardından `merge_and_build.py` betiğini yeniden çalıştırın |
| `Blank output` / `Empty output` | Bir alt ajan yalnızca boşluk içeren veya boş bir parça yazdı — yeniden çevirmek için beceriyi yeniden çalıştırın |
| `Missing source chunk` | Kaynak dosya silindi — yeniden oluşturmak için `convert.py` betiğini yeniden çalıştırın |
| Eksik çeviri | Beceriyi yeniden çalıştırın — durduğu yerden devam eder |
| Derlemeden sonra birkaç pasajın düzeltilmesi gerekiyor | `output.md` yerine etkilenen `output_chunkNNNN.md` dosyasını düzeltin, ardından `merge_and_build.py` betiğini yeniden çalıştırın (bkz. [Adım 3](#adım-3-birleştirme-ve-derleme)) |
| Başlık/şablon/varlıklar değiştirildi ancak çıktı güncellenmedi | `python3 scripts/merge_and_build.py --temp-dir book_temp --delete-outputs` çalıştırın, ardından `merge_and_build.py` betiğini yeniden çalıştırın |
| PDF çıktısından sayfa numarası altbilgilerinin çıkarılması isteniyor | PDF girdisi için monoton sayfa numarası dizileri (ör. `1, 2, 3, ...`) otomatik olarak algılanır ve düşürülürken yıllar (`1984`), bölüm numaraları ve alıntı dizinleri gibi aykırı değerler korunur. EPUB ve DOCX her bağımsız sayıyı korur, çünkü sayfa numaraları metin değildir (EPUB çapaları, DOCX altbilgileri); sayfa numaralarını metin olarak yazdıran bir EPUB için `--detect-page-numbers` geçirin. Algılama durumunuzu kaçırırsa, her bağımsız rakam satırını agresif şekilde silmek için `convert.py` betiğine `--strip-page-numbers` geçirin. Önbelleğe alınmış bir `input.md` veya `chunk*.md` zaten varsa her iki bayrak da `convert.py` betiğini durdurur — bayrağın etkili olması için başka bir `--temp-root` altında dönüştürün. |
| `output.md exists but manifest invalid` | Eski çıktı — betik otomatik olarak siler ve yeniden birleştirir |
| `Glossary upgrade rejected: duplicate source` | v2 iki terimin aynı kaynak/takma ad yüzey biçimini paylaşmasına izin vermez. Anlam ayrımı yapmak için `glossary.json` dosyasını düzenleyin (ör. bir kaynağı `Apple` yerine `Apple (Inc.)` olarak yeniden adlandırın) ve yeniden yükleyin. |
| PDF oluşturma başarısız | Calibre'nin PDF çıktı desteğiyle kurulu olduğundan emin olun |

## Yol Haritası

[Sorun #7](https://github.com/deusyu/translate-book/issues/7) — parçalar arasında ad/terim tutarsızlığı ve zamir/cinsiyet hataları — Haziran 2026'da kapatıldı ve Aşama 1–3 yayınlandı. İşlem hattı artık yüksek sıklıklı varlıkları, takma ad/yazım kaymasını, bitişik parça zamir bağlamını ve sözlük değişikliklerinden sonra seçici yeniden çeviriyi kapsamaktadır. Tam kitap organik doğrulaması gelecekteki bir kalite geçişi olarak kalmaktadır. Plan bağımsız olarak yayınlanabilen dört aşamadan oluşmaktadır.

### Tasarım ilkeleri

- **Betikler muhasebeyi yapar; LLM'ler anlamsal birleştirmeyi yapar.** Durum, şemalar, tekilleştirme, karma, G/Ç deterministik Python'dır. Adlandırma, cinsiyet atfı, takma ad yargısı, çakışma çözümü LLM çağrılarıdır.
- **Paylaşılan durum için tek yazıcı.** Yalnızca ana ajan `glossary.json` ve `run_state.json` dosyalarını yazar; alt ajanlar parça başına meta dosyalarını yazar. Kilitlemeye gerek yoktur.
- **Muhafazakâr birleştirme.** Yeni varlıklar kanıt gerektirir; takma ad birleştirmeleri yalnızca dize benzerliği değil LLM yargısı gerektirir; cinsiyet `unknown` olarak başlar ve yalnızca açık kanıt altında yükselir; kurallı değerler çakışma durumunda sessizce üzerine yazılmaz.
- **Üç katmanlı durum, üç ayrı dosya.** `glossary.json` (kurallı, alt ajanlar okur), `output_chunkNNNN.meta.json` (ham parça başına gözlemler), `run_state.json` (orkestrasyon).

### Aşama 1 — Alt ajan geri bildirimi + sözlük birleştirme (yayınlandı)

Okuma+yazma döngüsünü kapatır. Sözlük v2 `id`, `aliases`, `gender`, `confidence`, `evidence_refs`, `notes` ekler (v1 dosyaları ilk yüklemede otomatik olarak yükseltilir; terim tablosu artık 3 sütunludur ve takma adlar seçime katılır). Alt ajanlar her çevrilen parçanın yanında `output_chunkNNNN.meta.json` üretir. `scripts/merge_meta.py` (`prepare-merge` / `apply-merge` / `status`) muhafazakâr kurallarla toplu iş başına birleştirir: yüzey biçimi benzersizliği zorunlu kılınır, hatalı biçimlendirilmiş meta dosyaları karantinaya alınır (uyarı + atlama + sayım), hem `evidence_chunks` hem de `used_term_sources` yoluyla güven yükseltme, 5 ile FIFO sınırı. Bkz. SKILL.md Adım 4 / Adım 4.5 / Adım 5.

### Aşama 2 — Zamirler için komşu bağlam (yayınlandı)

`scripts/chunk_context.py` salt okunur bağlam olarak her alt ajan istemine `prev_excerpt` (önceki parçanın son ~300 karakteri) ve `next_excerpt` (sonraki parçanın ilk ~300 karakteri) ekler. Yeni durum dosyası eklenmez.

### Aşama 3 — Seçici yeniden çeviri (yayınlandı)

Aşama 1'in toplu iş geri bildirimi yalnızca *ileriye* doğru iyileştirme sağlar. Seçici yeniden çalıştırma, `scripts/run_state.py` ve `run_state.json` ile *geriye* doğru döngüyü kapatır: `glossary_version_used`, `entity_ids_used`, `output_hash`, kaynak karması ve seçili varlık karmalarının parça başına izlenmesi; beş planlama kuralı eksik/boş çıktıyı, bildirim kaynak kaymasını, izlenmeyen çıktıları, kayıttan sonraki kaynak kaymasını ve sözlük terim seçimi/karma değişikliklerini kapsar.

### Aşama 4 — Önyükleme ısınması (deneysel, Aşama 1 verilerine bağlı)

Aşama 1 sözlüğü toplu işler halinde büyütür, bu nedenle ilk toplu iş en küçük sözlüğü görür ve en yüksek kayma riskine sahiptir. Olası yaklaşımlar: sıralı önyükleme, değişken eşzamanlılık veya tamamen atlama. Karar, sistemi gerçek kitaplarda çalıştırmış olan kişiye aittir.

> Aşama 4 gerçek kitap kanıtlarına bağlı kalmaya devam etmektedir. Üretim çalıştırmaları boşlukları ortaya çıkarırsa yayınlanan şemalar uyumluluk odaklı geçişler altında gelişmeye devam edebilir.

### Paralel iz — İşlem hattı / UX birikimi (kısmen yayınlandı, #7 numaralı sorundan ayrı)

Son PR tartışmaları birkaç yararlı iş akışı iyileştirmesini de gündeme getirdi, ancak bunlar tek seferlik yamalardan daha geniştir ve depo sözleşmelerine (yapıt adları, geçici dizin davranışı, temizleme semantiği veya EPUB uyumluluk kapsamı) dokunmaktadır. Güncel durum:

- **Açık EPUB kapağı desteği (yayınlandı).** `merge_and_build.py --cover <image>` görseli HTML -> EPUB Calibre adımından geçirir; beceri kapağı istek dosyasında verir ve derleme onu geçici dizindeki o dosyanın kopyasından okur. `--cover-from <epub>` / EPUB kapağı otomatik çıkarma, proje farklı paket düzenlerinde EPUB ayrıştırma uyumluluğunu üstlenmeye hazır olana kadar kapsam dışı kalmaktadır. (bağlam: kapatılan #3)
- **Yapılandırılabilir geçici çalışma alanı konumu (yayınlandı).** `convert.py --temp-root <dir>` açıkça geçersiz kılınmadıkça varsayılan cwd-yerel `{book_name}_temp/` davranışını korur. (bağlam: kapatılan #4)
- **Daha güvenli Calibre/Pandoc yapıt temizliği (kısmen yayınlandı).** Sayfa numarası ve Calibre işaretçisi temizliği regresyon testinden geçmiştir; yılları, bölüm numaralarını ve monoton olmayan bağımsız sayıları korur. Testler altında temizliği artımlı olarak iyileştirmeye devam edin. (bağlam: kapatılan #5)
- **İsteğe bağlı kullanıcıya yönelik dışa aktarma adları (yayınlandı).** `merge_and_build.py --export-name <stem>` kurallı işlem hattı yapıtlarını `book.html`, `book_doc.html`, `book.docx`, `book.epub` ve `book.pdf` olarak korurken takma ad kopyaları oluşturur. (bağlam: kapatılan #6)

### Sonraki — Şekillerin içindeki metin (sorun #66)

[Sorun #66](https://github.com/deusyu/translate-book/issues/66)'nın ilk parçası olan [PR #68](https://github.com/deusyu/translate-book/pull/68), `scripts/figure_text.py` dosyasını ekledi: tanınmayı bekleyen görselleri listeler, tanıma yan dosyalarını doğrular ve metinlerini gövdeyle birlikte çevrilmesi için parçalara ekler. SKILL.md henüz bunu çağırmıyor.

## Yıldız Geçmişi

Bu projeyi yararlı bulursanız lütfen bir Yıldız ⭐ vermeyi düşünün!

[![Star History Chart](https://api.star-history.com/svg?repos=deusyu/translate-book&type=Date)](https://star-history.com/#deusyu/translate-book&Date)

## Sponsor

Bu proje size zaman kazandırıyorsa, bakımının ve geliştirilmesinin sürdürülmesi için sponsor olmayı düşünün.

[![Sponsor](https://img.shields.io/github/sponsors/deusyu?label=Sponsor&logo=github)](https://github.com/sponsors/deusyu)

### Ticari sponsorluk

Şirketlerin translate-book'a sponsor olması memnuniyetle karşılanır ve koşullar görüşmeye açıktır. E-posta: [rainman.deus@gmail.com](mailto:rainman.deus@gmail.com).

Kabul edilmeyenler:

- README veya belgelerde üçüncü taraf model platformları veya API aktarıcıları için kurulum rehberleri, temel URL'ler veya ortam değişkenleri. translate-book kendi başına herhangi bir model API'si çağırmaz; çeviri kullanıcının kendi ajan ana bilgisayarında (Claude Code, Codex, Cursor, OpenClaw ve diğerleri) çalışır.

## Lisans

[MIT](LICENSE)
