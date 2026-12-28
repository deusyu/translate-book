"""Exercise the exported comic typography with real language tags."""
from io import BytesIO

from PIL import Image, ImageDraw, ImageFont

import comic_reader


def _check_first_glyph(label, path):
    # The text range can be correct even when a fallback font paints the
    # first character one cell too low, on top of the two upright digits.
    x, y, radius = label.evaluate("""el => {
        const range = document.createRange();
        const first = document.createTreeWalker(el, NodeFilter.SHOW_TEXT).nextNode();
        range.setStart(first, 0);
        range.setEnd(first, 1);
        const r = range.getBoundingClientRect();
        return [r.left+r.width/2, r.top+r.height/2, Math.min(r.width, r.height)*0.3];
    }""")
    assert radius > 1, (path, 'collapsed first vertical cell')
    with Image.open(path) as shot:
        cell = shot.crop((x-radius, y-radius, x+radius, y+radius))
        assert cell.convert('L').getextrema()[0] < 128, (path, 'missing ink in first vertical cell')


def check_comic_type(browser, folder, capture):
    image = Image.new('L', (800, 360), 'white')
    draw = ImageDraw.Draw(image)
    draw.rectangle((8, 8, 792, 352), outline='black', width=3)
    draw.ellipse((215, 20, 585, 340), outline='black', width=3)
    source = 'EPISODE\n23\n12,000 YEN\n3.14 C\nB29'
    draw.multiline_text((400, 180), source, anchor='mm', align='center',
                        font=ImageFont.load_default(size=26), fill='black', spacing=14)
    data = BytesIO()
    image.save(data, 'PNG')
    page = browser.new_page(offline=True, viewport={'width': 1000, 'height': 844})
    page.set_default_timeout(3500)

    def show(lang, title, translation, vertical=False):
        entry = dict(source=source.replace('\n', ' '), translation=translation, vertical=vertical, keep=False,
                     boxes=[[310, 72, 490, 288, 26]], bubble=True)
        dialogue = dict(title=title, entries=[entry], unreadable=[], credit='')
        item = dict(file='sample.png', width=800, height=360, dialogue=dialogue)
        html = comic_reader.render(title, lang, [(item, data.getvalue())], True)
        path = folder / f'comic-type-{lang}.html'
        path.write_text(html, encoding='utf-8')
        page.goto(path.as_uri() + '#overlay')
        page.evaluate('document.fonts.ready')

    # Chromium suppresses the visual effect on joining scripts. Check the
    # declared spacing as well so the same export stays connected in WebKit.
    for lang, text in [('ar', 'الحلقة 23، 12,000 ين، 3.14 درجة، B29'),
                       ('fa', 'قسمت 23، 12,000 ین، 3.14 درجه، B29'),
                       ('ur', 'قسط 23، 12,000 ین، 3.14 ڈگری، B29')]:
        show(lang, 'السلام عليكم', text)
        for selector in ('h1', 'h2', '.translated'):
            assert page.locator(selector).evaluate("""el => {
                const style = getComputedStyle(el);
                return style.letterSpacing === 'normal' && style.paddingInlineStart === '0px';
            }"""), (lang, selector)
        if lang == 'ar':
            capture(page, folder / 'comic-type-ar.png')

    for lang, text in [('ja', '第23話、12,000円、3.14度、B29'),
                       ('zh', '第23话，12,000日元，3.14度，B29'),
                       ('ko', '제23화 12,000엔 3.14도 B29')]:
        show(lang, 'B29', text, vertical=True)
        for selector in ('h1', '.translated'):
            assert page.locator(selector).evaluate("el => getComputedStyle(el).letterSpacing !== 'normal'")
        label = page.locator('.label.vertical:visible')
        assert label.text_content() == text
        assert label.locator('.digits').all_text_contents() == ['23'], lang
        assert label.locator('.digits').evaluate('e => getComputedStyle(e).textCombineUpright') == 'all'
        path = folder / f'comic-type-{lang}.png'
        capture(page, path)
        _check_first_glyph(label, path)
        # The same window has room for a reset label at normal size, but
        # needs the icon alone when the reader doubles the text size.
        page.locator('.zoom').click()
        reset = page.locator('.focus-line')
        assert reset.locator('span').is_visible()
        page.evaluate("document.documentElement.style.fontSize = '200%'")
        for width in (800, 1000):
            page.set_viewport_size({'width': width, 'height': 1000})
            assert reset.locator('span').is_hidden() and reset.get_attribute('aria-label')
            assert reset.evaluate("""el => {
                const box = el.getBoundingClientRect();
                return box.width > 0 && box.right <= innerWidth &&
                       box.left >= document.querySelector('#tap').getBoundingClientRect().right;
            }"""), (lang, width, 'zoom control overlaps reading modes')
            assert page.locator('.modes button').evaluate_all("""buttons => buttons.every(button => {
                const range = document.createRange();
                range.selectNodeContents(button);
                return range.getClientRects().length === 1;
            })"""), (lang, width, 'mode label wraps with enlarged text')
            if width == 800 and lang == 'ja':
                capture(page, folder / 'comic-modes-large.png')
        page.set_viewport_size({'width': 1000, 'height': 844})
    page.close()
