#!/usr/bin/env python3
"""Build a fresh bilingual fixture and check the offline readers in Chromium."""

import json
import re
import shutil
import sys
import tempfile
from pathlib import Path
import hashlib

try:
    from playwright.sync_api import Error as BrowserError, TimeoutError as BrowserTimeout, sync_playwright
except ImportError:
    sys.exit("Install Playwright in a development environment and run python -m playwright install chromium.")

ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(ROOT / "scripts"))

import bilingual
import convert
import figure_text
import merge_and_build as build
from design_tokens import expand_tokens
from figure_overlay import FigureOverlay
from check_chapter_figures import check_chapter_figures
from check_chapter_layout import check_chapter_layout
from check_chapter_links import check_chapter_links
from check_chapter_position import check_chapter_position
from check_comic import check_comic
from check_comic_titles import check_comic_titles
from check_motion import check_motion
from check_images import check_images
from check_pairs import check_pairs
from check_preferences import check_preferences


def render_books(folder):
    """Use the sample's parallel paragraphs, then exercise a wide code block and table."""
    alice = ROOT / "assets" / "alice"
    sample = (alice / "README.md").read_text(encoding="utf-8")
    pairs = re.findall(r"^> (.+)\n\n(.+)", sample, re.M)[:3]
    if len(pairs) != 3:
        sys.exit("Expected three English/Chinese paragraph pairs in the Alice sample.")
    (folder / "images").mkdir()
    shutil.copyfile(alice / "images/000000.png", folder / "images/000000.png")
    long_word = "Wonderland" * 10
    extras = ("![白兔](images/000000.png)", f"~~~\n{long_word}\n~~~",
              f"| 1 | 2 |\n|---|---|\n| A | {long_word} |")
    en, zh = zip(*pairs)
    source = "\n\n".join(("## I. Down the Rabbit-Hole", *en, *extras))
    target = "\n\n".join(("## 第一章 掉进兔子洞", *zh, *extras))
    original = folder / "input.md"
    original.write_text(source, encoding="utf-8")
    if convert._do_split_and_manifest(str(folder), str(original), 100000, bilingual=True) != 1:
        sys.exit("Expected one numbered sample chunk.")
    translated, marked = bilingual.number_chunks([target])[0]
    if not marked:
        sys.exit("Could not prepare the translated sample.")
    # Exercise the same injection point as the skill, after numbering.
    entry, = figure_text.plan(str(folder))["queue"]
    sidecar = folder / entry["sidecar"]
    sidecar.parent.mkdir()
    sidecar.write_text(json.dumps({
        "version": 1, "sha256": entry["sha256"], "kind": "diagram",
        "blocks": ["Rabbit", "Watch", "Chain", "Left", "Right", long_word, "Pocket"],
    }), encoding="utf-8")
    labels = ["白兔", "怀表", "表链", "左", "右", "仙境" * 30, "衣袋"]
    injected, count = figure_text.inject_text(translated, lambda ref: figure_text.render_block(ref, labels))
    if count != 1 or figure_text.inject(str(folder))["blocks"] != 1:
        sys.exit("Expected one set of figure labels.")
    (folder / "output_chunk0001.md").write_text(injected, encoding="utf-8")
    (folder / "config.txt").write_text("input_lang=en\noutput_lang=zh\n", encoding="utf-8")

    title, lang = "爱丽丝梦游仙境", build.get_lang_config("zh")
    if not (build.merge_markdown_files(folder) and build.convert_md_to_html(folder, title, lang)
            and build.add_toc(folder)):
        sys.exit("Failed to build the reader fixture.")
    status, why = build.build_bilingual_page(folder, title, lang, source_lang="en")
    if status != build.FORMAT_OK:
        sys.exit(f"Bilingual reader unavailable ({why}).")


CHECK_PAGE = """(bilingual) => {
    const errors = [];
    const check = (ok, what) => { if (!ok) errors.push(what); };
    const rect = el => el.getBoundingClientRect();
    const size = selector => parseFloat(getComputedStyle(document.querySelector(selector)).fontSize);
    const box = rect(document.querySelector('h1'));
    const width = document.documentElement.clientWidth;
    check(width === screen.width, 'viewport differs from available width');
    check(document.documentElement.scrollWidth <= width, 'page overflows horizontally');
    check(box.left >= 12 && Math.abs(box.left + box.right - width) <= 1, 'unbalanced margins');
    check(document.querySelector('pre') && document.querySelector('table'), 'missing code block or table');
    for (const el of document.querySelectorAll('pre, table')) {
        if (el.scrollWidth > el.clientWidth + 1) {
            el.scrollLeft = el.scrollWidth;
            check(['auto', 'scroll'].includes(getComputedStyle(el).overflowX) && el.scrollLeft > 0,
                  'clipped or overflowing ' + el.tagName);
            el.scrollLeft = 0;
        }
    }
    const prefix = bilingual ? '.tgt ' : '';
    check(size('h1') > size(prefix + 'h2') && size(prefix + 'h2') > size(prefix + 'p'),
          'expected title > chapter > paragraph');
    check(rect(document.querySelector(prefix + 'p')).top > rect(document.querySelector(prefix + 'h2')).bottom,
          'no space below chapter heading');
    const images = [...document.images];
    check(images.length === 1 && images[0].naturalWidth > 0, 'missing or duplicate illustration');
    const labels = document.querySelectorAll('.figure-text table');
    check(labels.length === 1, 'missing or duplicate figure labels');
    const items = [...document.querySelectorAll('.figure-text tbody tr')];
    check(items.length === 7 && items[0].cells[0].textContent === 'Rabbit' &&
        items[0].cells[1].textContent === '白兔', 'incorrect label pairs');
    for (const row of items) {
        if (!row.offsetHeight) continue;
        const [left, right] = [...row.cells].map(rect);
        check(Math.abs(left.top - right.top) <= 1 && left.right <= right.left + 1, 'misaligned labels');
        check([...row.cells].every(c => c.scrollWidth <= c.clientWidth + 1), 'label overflow');
    }
    if (bilingual) {
        const rows = document.querySelectorAll('.pair:not(.figure)');
        check(rows.length >= 4 && !document.querySelector('.pair.whole'), 'lost paragraph pairs');
        for (const row of rows) {
            const [src, tgt] = [...row.children].map(rect);
            check(Math.abs(src.width - tgt.width) <= 1, 'unequal column widths');
            if (width <= 768) {
                check(Math.abs(src.left - tgt.left) <= 1 && src.bottom < tgt.top, 'expected stacked pair');
            } else {
                check(Math.abs(src.top - tgt.top) <= 1 && src.right < tgt.left, 'expected aligned columns');
            }
        }
    }
    return [...new Set(errors)];
}"""


def check_toc(page, mobile, side, capture, errors):
    toggle = page.locator("#tocToggle")
    for opened in (False, True):
        if opened:
            if mobile:
                toggle.tap()
            else:
                toggle.press("Enter")
            if page.evaluate("document.getAnimations().length"):
                errors.append("unexpected motion with reduced motion enabled")
            page.wait_for_function("!document.getAnimations().length")
            capture("toc")
        box = toggle.bounding_box()
        if (not box or min(box["width"], box["height"]) < 44
                or any(box[axis] < 0 or box[axis] + box[dim] > page.viewport_size[dim]
                       for axis, dim in (("x", "width"), ("y", "height")))):
            errors.append(f"small or clipped toggle (open={opened})")
        if toggle.get_attribute("aria-expanded") != str(opened).lower():
            errors.append(f"wrong aria-expanded (open={opened})")
        if mobile and not opened:
            bar = page.locator(".toc-bar").bounding_box()
            if (not bar or not box or bar["y"] > box["y"] or bar["width"] < page.viewport_size["width"]
                    or bar["y"] + bar["height"] < box["y"] + box["height"]):
                errors.append("toggle intrudes into the reading area")
            if bar and page.evaluate("parseFloat(getComputedStyle(document.body).paddingBottom)") < bar["height"]:
                errors.append("last line hidden behind the contents bar")
    panel = page.locator("#tocSidebar").bounding_box()
    link = page.locator(".simple-toc a").first
    if (not panel or panel["x"] < 0 or panel["x"] + panel["width"] > page.viewport_size["width"]
            or not link.is_visible()):
        errors.append("missing or clipped contents")
    elif box and box["x"] < panel["x"] + panel["width"]:
        errors.append("close button covers contents")
    elif link.bounding_box()["height"] < 44 or not link.evaluate("el => el === document.activeElement"):
        errors.append("first chapter link too small or missing focus")
    if (page.locator("#tocOverlay").is_visible() == side
            or page.evaluate("getComputedStyle(document.body).overflowY === 'hidden'") == side):
        errors.append("incorrect overlay or scroll lock")
    if side and panel and page.locator(".pair").first.bounding_box()["x"] < panel["x"] + panel["width"]:
        errors.append("side panel obscures text")
    if side and page.viewport_size["width"] == 1100:
        # Resize the open panel across its breakpoint without another click.
        for width, modal in ((1099, True), (1100, False)):
            page.set_viewport_size({"width": width, "height": 900})
            page.wait_for_function("locked => document.querySelector('main').inert === locked", arg=modal)
            if page.locator("#tocOverlay").is_visible() != modal:
                errors.append(f"incorrect overlay after resize to {width}")
    page.keyboard.press("Escape")
    if (toggle.get_attribute("aria-expanded") != "false" or link.is_visible()
            or not toggle.evaluate("el => el === document.activeElement")):
        errors.append("Escape did not close and restore focus")
    toggle.press("Enter")
    link.press("Enter")
    if not page.evaluate("location.hash && !!document.querySelector(':target')"):
        errors.append("contents link did not navigate")
    page.wait_for_selector("main .tb-arrival", state="attached")
    if page.evaluate("document.getAnimations().length"):
        errors.append("reduced motion should use a static target mark")
    if link.is_visible() != side:
        errors.append("contents link left the wrong panel state")
    if side:
        page.locator("main").click(position={"x": 1, "y": 1})
        if link.is_visible():
            errors.append("click outside did not dismiss the side panel")


def capture_page(page, path, *, animations="disabled"):
    """Retry one failed Chromium frame capture without reloading the page."""
    try:
        page.screenshot(path=path, animations=animations)
    except BrowserError as exc:
        if "Protocol error (Page.captureScreenshot): Unable to capture screenshot" not in str(exc):
            raise
        print(f"Chromium could not capture {path.name}. Retrying after the next paint.", flush=True)
        page.wait_for_function("""() => new Promise(resolve =>
            requestAnimationFrame(() => requestAnimationFrame(() => resolve(true))))""")
        page.screenshot(path=path, animations=animations)


def inspect(browser, folder, name, failures):
    dual = name == "book_bilingual"
    for width, height in [(320, 640), (390, 844), (480, 840), (481, 840), (768, 1024), (769, 1024),
                          (1099, 900), (1100, 900), (1440, 900)]:
        mobile = width <= 768
        page = browser.new_page(offline=True, reduced_motion="reduce", is_mobile=mobile,
                                has_touch=mobile, viewport={"width": width, "height": height})
        page.set_default_timeout(3000)
        page.on("pageerror", lambda exc: failures.append(f"{name} {width}px: {exc}"))
        url = (folder / f"{name}.html").as_uri()
        page.goto(url)

        def capture(state):
            if width in (390, 768, 1440):
                capture_page(page, folder / f"{name}-{width}-{state}.png")

        capture("reading")
        errors = page.evaluate(CHECK_PAGE, dual)
        labels = page.locator(".figure-text tbody tr:visible")
        more = page.locator(".figure-toggle")
        if name == 'book_doc':
            if labels.count() != 7 or more.count():
                errors.append("export must show all labels without a button")
        elif more.count() == 1:
            if labels.count() != 5 or more.get_attribute("aria-expanded") != "false":
                errors.append("expected a collapsed label table")
            more.press("Enter")
            if labels.count() != 7 or more.get_attribute("aria-expanded") != "true":
                errors.append("keyboard could not expand all labels")
            errors.extend(page.evaluate(CHECK_PAGE, dual))
            page.locator(".figure-text").evaluate("el => el.scrollIntoView({block: 'center'})")
            capture("labels")
            more.press("Space")
            if labels.count() != 5 or not more.evaluate("el => el === document.activeElement"):
                errors.append("keyboard could not collapse labels or lost focus")
            page.evaluate("scrollTo(0, 0)")
        else:
            errors.append("expected exactly one label toggle")
        if name != "book_doc":
            if page.locator(".tb-one").count():
                errors.append("a single chapter must retain the continuous reader")
            try:
                check_toc(page, mobile, dual and width >= 1100, capture, errors)
            except BrowserTimeout as exc:
                errors.append(str(exc).splitlines()[0])
        # Start the remaining screenshots free of tap effects and :target.
        if name != "book_doc" and (mobile or width == 1440):
            page.goto(url)
            page.reload()
        if mobile:
            if width == 390:
                page.locator("img").first.evaluate("el => el.scrollIntoView({block: 'center'})")
                capture("figure")
            page.evaluate("scrollTo(0, document.documentElement.scrollHeight)")
            if width == 390:
                capture("end")
            if not page.evaluate("""() => {
                const bar = document.querySelector('.toc-bar');
                const limit = bar ? bar.getBoundingClientRect().top : innerHeight;
                const tables = [...document.querySelectorAll('table')];
                const bottom = Math.max(...tables.map(t => t.getBoundingClientRect().bottom));
                return bottom > 0 && bottom <= limit + 1;
            }"""):
                errors.append("end of book is clipped or covered by the contents bar")
            page.evaluate("scrollTo(0, 0)")
        if width == 390:
            page.add_style_tag(content="html { font-size: 200% }")
            capture("large-text")
            if more.count():
                more.press("Enter")
            errors.extend("large text: " + error for error in page.evaluate(CHECK_PAGE, dual))
        if width == 1440:
            page.set_viewport_size({"width": 816, "height": 1056})
            page.emulate_media(media="print")
            capture_page(page, folder / f"{name}-print.png")
            if labels.count() != 7 or more.is_visible():
                errors.append("print must show all labels without a button")
            page.locator(".figure-text").evaluate("el => el.scrollIntoView({block: 'center'})")
            capture_page(page, folder / f"{name}-labels-print.png")
            if name == "book_doc":
                # Calibre can lose the body's inherited wrapping during PDF conversion.
                page.evaluate("document.body.style.overflowWrap = 'normal'")
                if not page.evaluate("""() => [...document.querySelectorAll('pre, table, th, td')]
                        .every(el => el.scrollWidth <= el.clientWidth + 1 &&
                                      el.getBoundingClientRect().right <= innerWidth + 1)"""):
                    failures.append("export clips long table cells or code without inherited wrapping")
            if page.locator("#tocToggle:visible, #tocSidebar:visible, #tocOverlay:visible, .toc-bar:visible").count():
                failures.append(f"{name}: navigation visible in print")
        if errors:
            failures.append(f"{name} {width}px: {', '.join(errors)}")
        page.close()


def check_overlay(browser, folder):
    """Use browser-measured label boxes to exercise the same layout in all three readers."""
    dest = folder / 'overlay'
    (dest / 'images').mkdir(parents=True)
    sample = browser.new_page(offline=True)
    sample.set_content(expand_tokens("""
        <style>article { display:inline-block; padding:$tb-space-8$;
            font: $tb-type-title$ / $tb-leading-reading$ sans-serif; }</style>
        <article><span>Source</span><br><span>Result</span></article>"""))
    boxes = sample.locator('article').evaluate("""article => {
        const area = article.getBoundingClientRect();
        const em = parseFloat(getComputedStyle(article).fontSize);
        return Array.from(article.children).filter(n => n.tagName === 'SPAN').map((n, i) => {
            const r = n.getBoundingClientRect(), y = Math.round(r.top-area.top+(r.height-em)/2);
            return [i+1, Math.floor(r.left-area.left), y, Math.ceil(r.right-area.left), y+em, em];
        });
    }""")
    data = sample.locator('article').screenshot(path=dest / 'images' / 'sample.png')
    sample.close()
    digest = hashlib.sha256(data).hexdigest()
    (dest / 'figure_text').mkdir()
    sidecar = dest / 'figure_text' / (digest + '.json')
    transcription = dict(version=1, sha256=digest, kind='diagram', blocks=['Source', 'Result'])
    sidecar.write_text(json.dumps(dict(transcription, boxes=boxes)), encoding='utf-8')
    md = dest / 'input.md'
    md.write_text('![Labels](images/sample.png)\n\nFigure 1. Sample labels\n', encoding='utf-8')
    # An unnumbered caption stays between the image and its table.
    convert._do_split_and_manifest(str(dest), str(md), 1000, bilingual=False)
    assert figure_text.inject(str(dest))['blocks'] == 1
    src = (dest / 'chunk0001.md').read_text(encoding='utf-8')
    tgt = src.replace('- Source', '- 来源').replace('- Result', '- 结果')
    tgt = tgt.replace('Figure 1. Sample labels', '图 1　示例标签')
    (dest / 'output_chunk0001.md').write_text(tgt, encoding='utf-8')
    (dest / 'config.txt').write_text('input_lang=en\noutput_lang=zh\n', encoding='utf-8')
    cfg, overlay = build.get_lang_config('zh'), FigureOverlay(dest)
    build.preview_figures(dest, '图内试译', cfg, 'en')
    assert build.merge_markdown_files(dest)
    assert build.convert_md_to_html(dest, '图内试译', cfg, overlay=overlay)
    assert build.build_bilingual_page(dest, '图内试译', cfg, source_lang='en', overlay=overlay)[0] == build.FORMAT_OK
    for name in ['figure_preview', 'book', 'book_bilingual']:
        for width in (320, 390, 480, 481, 768, 769, 1099, 1100, 1440):
            page = browser.new_page(offline=True, viewport={'width': width, 'height': 844})
            page.set_default_timeout(3000)
            page.goto((dest / (name + '.html')).as_uri())
            plan = page.locator('#tb-figure-layout').evaluate("s => Object.values(JSON.parse(s.textContent))[0]")
            assert plan == overlay.results['images/sample.png']
            if name != 'figure_preview':
                assert page.locator('figure + p + .figure-text').count() == 1
            assert page.locator('.tb-words span:visible').count() == 2, (name, width, 'expected two labels')
            assert page.evaluate('document.documentElement.scrollWidth <= innerWidth')
            if width in (390, 768, 1440):
                capture_page(page, folder / f'overlay-{name}-{width}.png')
            page.locator('.tb-original').press('Enter')
            assert not page.locator('.tb-words').is_visible()
            page.locator('.tb-translated').press('Space')
            assert page.locator('.tb-words').is_visible()
            page.locator('.tb-magnify').press('Enter')
            assert page.locator('.tb-zoom').count() == 1
            page.keyboard.press('Escape')
            assert not page.locator('.tb-zoom').count()
            if width == 390:
                page.add_style_tag(content='html { font-size: 200% }')
                assert page.evaluate('document.documentElement.scrollWidth <= innerWidth')
            if width == 1440:
                with page.expect_download() as download:
                    page.locator('.tb-save').click()
                assert download.value.path().read_bytes() == data
                page.emulate_media(media='print')
                assert not page.locator('.tb-controls:visible, .tb-words:visible').count()
                assert page.locator('tbody tr:visible').count() == 2
                capture_page(page, folder / f'overlay-{name}-print.png')
            page.close()

    # A repeated label can be missing even if every table row has a placement.
    page = browser.new_page(offline=True, viewport={'width': 390, 'height': 844})
    page.goto((dest / 'book.html').as_uri())
    html = (dest / 'book.html').read_text(encoding='utf-8')
    assert '"repeats":{}' in html
    page.set_content(html.replace('"repeats":{}', '"repeats":{"1":2}'))
    assert page.locator('.tb-warning:visible').count() == 1
    assert not page.locator('.tb-words').is_visible()
    page.locator('.tb-translated').click()
    assert page.locator('.tb-words span:visible').count() == 2
    capture_page(page, folder / 'overlay-repeated-390.png')
    page.close()


def check_chapters(browser, folder):
    """Exercise real Pandoc fragments, paired rows, endnotes and both TOC layouts."""
    dest = folder / "chapters"
    dest.mkdir()
    source = """# Part I

## Chapter 1

A note.[^a] [Part two](#two).

[^a]: Read the reference.

# Part II

An introduction to the second part.

## Chapter 2 {#two}

### Details {#details}

""" + "A paragraph with enough text to scroll on a small screen.\n\n" * 24 + """## Chapter 3

The end.
"""
    def translate(text):
        return (text.replace('Part II', '第二卷').replace('Part I', '第一卷')
              .replace('Chapter 1', '第一章').replace('Chapter 2', '第二章')
              .replace('Chapter 3', '第三章 书中一个非常长的标题，检查换章时的边界和小屏幕')
              .replace('Details', '细节').replace('A note.', '一条注释。')
              .replace('Read the reference.', '参见参考文献。').replace('Part two', '下卷')
              .replace('An introduction to the second part.', '第二卷的导言。')
              .replace('A paragraph with enough text to scroll on a small screen.', '这里是一段可以滚动阅读的正文。')
              .replace('The end.', '全书完。'))
    md = dest / 'input.md'
    md.write_text(source, encoding='utf-8')
    assert convert._do_split_and_manifest(str(dest), str(md), 100000, bilingual=True) > 1
    for chunk in dest.glob('chunk*.md'):
        (dest / ('output_' + chunk.name)).write_text(translate(chunk.read_text(encoding='utf-8')), encoding='utf-8')
    (dest / 'config.txt').write_text('input_lang=en\noutput_lang=zh\n', encoding='utf-8')
    lang = build.get_lang_config('zh')
    assert build.merge_markdown_files(dest)
    assert build.convert_md_to_html(dest, '按章阅读', lang) and build.add_toc(dest)
    assert build.build_bilingual_page(dest, '按章阅读', lang, source_lang='en')[0] == build.FORMAT_OK
    for book in ('book', 'book_bilingual'):
        url = (dest / (book + '.html')).as_uri()
        dual = book == 'book_bilingual'
        for width in (320, 390, 480, 481, 768, 769, 1099, 1100, 1440):
            page = browser.new_page(offline=True, reduced_motion='reduce', viewport={'width': width, 'height': 844})
            page.set_default_timeout(3500)
            if width == 320:
                page.add_init_script("Object.defineProperty(window,'localStorage',{get(){throw Error('off')}})")
            page.goto(url)
            find = page.locator
            assert find('main h2:visible').count() == (6 if dual else 3)
            find('main .tb-one').press('Enter')
            assert not find('.tb-prev:visible').count()
            assert find('main h2:visible').count() == (2 if dual else 1)
            assert not find('main').get_by_text('第二卷', exact=True).is_visible()
            find('.tb-next').last.press('Enter')
            page.wait_for_selector('main h3:visible')
            assert find('main').get_by_text('第二卷', exact=True).is_visible()
            assert find('main .tb-count').first.text_content() == '2 / 3'
            assert page.evaluate('document.documentElement.scrollWidth <= innerWidth && scrollY === 0')
            if width in (390, 768, 1440):
                capture_page(page, folder / f'{book}-{width}-chapter.png')
            find('.tb-contents').first.click()
            assert find('a[aria-current]').text_content() == '第二章'
            if width in (390, 1440):
                capture_page(page, folder / f'{book}-{width}-chapter-toc.png')
            find('#tocSidebar .tb-all').click()
            assert page.evaluate('scrollY > 0')
            find('#tocToggle').click()
            find('#tocSidebar .tb-one').click()
            assert find('main h3').last.is_visible(), (book, width, 'lost chapter when switching modes')
            find('.tb-next').last.press('Enter')
            page.wait_for_selector('.tb-next:visible', state='detached')
            find('#tocToggle').click()
            find('#tocSidebar').get_by_text('细节', exact=True).click()
            page.wait_for_selector('main h3:visible')
            if dual and width >= 1100:
                page.keyboard.press('Escape')
            assert page.evaluate('document.querySelector(":target").getBoundingClientRect().top < innerHeight')
            if width == 390:
                page.evaluate('scrollBy(0, 240)')
                y = page.evaluate('scrollY')
                page.reload()
                assert abs(page.evaluate('scrollY') - y) < 2
                assert find('main h3').last.is_visible()
                page.add_style_tag(content='html {font-size:200%}')
                assert page.evaluate('document.documentElement.scrollWidth <= innerWidth')
                page.evaluate('scrollTo(0,0)')
                capture_page(page, folder / f'{book}-390-chapter-large.png')
            if width == 1440:
                page.go_back()
                page.wait_for_selector('.tb-next:visible', state='detached')
                page.go_forward()
                page.wait_for_selector('main h3:visible')
                find('.tb-prev').first.click()
                find('main a[role="doc-noteref"]').last.click()
                find('main a[role="doc-backlink"]:visible').last.click()
                page.wait_for_selector('main a[role="doc-noteref"]:visible')
            page.emulate_media(media='print')
            assert not find('.tb-reader:visible,.tb-turn:visible').count()
            assert find('main h2:visible').count() == (6 if dual else 3)
            page.close()
        page = browser.new_page(offline=True, java_script_enabled=False)
        page.goto(url)
        assert page.locator('main h2:visible').count() == (6 if dual else 3)
        page.close()


def main():
    if not build.check_pandoc_available():
        sys.exit("Pandoc must be on PATH to build the bilingual sample.")
    base = ROOT / "tests" / ".artifacts"
    base.mkdir(parents=True, exist_ok=True)
    folder = Path(tempfile.mkdtemp(prefix="reader-", dir=base))
    print(f"Visual artifacts in {folder}", flush=True)
    render_books(folder)
    failures = []
    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        for name in ("book", "book_bilingual", "book_doc"):
            inspect(browser, folder, name, failures)
        for name, width in (("book", 769), ("book_bilingual", 390), ("book_bilingual", 1100)):
            check_motion(browser, folder, name, width, failures, capture_page)
        check_preferences(browser, folder, capture_page)
        check_pairs(browser, folder, capture_page)
        check_overlay(browser, folder)
        check_images(browser, folder, capture_page)
        check_chapters(browser, folder)
        check_chapter_figures(browser, folder)
        check_chapter_layout(browser, folder)
        check_chapter_links(browser, folder)
        check_chapter_position(browser, folder)
        check_comic(browser, folder, capture_page)
        check_comic_titles(browser, folder, capture_page)
        browser.close()
    if failures:
        sys.exit("\n".join(failures))
    print(f"Layout checks passed. Review {len(list(folder.glob('*.png')))} screenshots in {folder}")


if __name__ == "__main__":
    main()
