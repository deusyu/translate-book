#!/usr/bin/env python3
"""Build a fresh bilingual fixture and check the offline readers in Chromium."""

import re
import shutil
import sys
import tempfile
from pathlib import Path

try:
    from playwright.sync_api import TimeoutError as BrowserTimeout, sync_playwright
except ImportError:
    sys.exit("Install Playwright in a development environment and run python -m playwright install chromium.")

ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(ROOT / "scripts"))

import bilingual
import convert
import merge_and_build as build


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
    (folder / "output_chunk0001.md").write_text(translated, encoding="utf-8")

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
    if link.is_visible() != side:
        errors.append("contents link left the wrong panel state")
    if side:
        page.locator("main").click(position={"x": 1, "y": 1})
        if link.is_visible():
            errors.append("click outside did not dismiss the side panel")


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
                page.screenshot(path=folder / f"{name}-{width}-{state}.png", animations="disabled")

        capture("reading")
        errors = page.evaluate(CHECK_PAGE, dual)
        if name != "book_doc":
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
            errors.extend("large text: " + error for error in page.evaluate(CHECK_PAGE, dual))
        if errors:
            failures.append(f"{name} {width}px: {', '.join(errors)}")
        if width == 1440:
            page.set_viewport_size({"width": 816, "height": 1056})
            page.emulate_media(media="print")
            page.screenshot(path=folder / f"{name}-print.png", animations="disabled")
            if name == "book_doc":
                # Calibre can lose the body's inherited wrapping during PDF conversion.
                page.evaluate("document.body.style.overflowWrap = 'normal'")
                if not page.evaluate("""() => [...document.querySelectorAll('pre, table, th, td')]
                        .every(el => el.scrollWidth <= el.clientWidth + 1 &&
                                      el.getBoundingClientRect().right <= innerWidth + 1)"""):
                    failures.append("export clips long table cells or code without inherited wrapping")
            if page.locator("#tocToggle:visible, #tocSidebar:visible, #tocOverlay:visible, .toc-bar:visible").count():
                failures.append(f"{name}: navigation visible in print")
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
        browser.close()
    if failures:
        sys.exit("\n".join(failures))
    print(f"Layout checks passed. Review {len(list(folder.glob('*.png')))} screenshots in {folder}")


if __name__ == "__main__":
    main()
