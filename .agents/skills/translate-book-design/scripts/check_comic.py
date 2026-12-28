"""Check the exported comic reader with small, original test panels."""
import json
import re
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

import comic
from design_tokens import STACK_LIMIT, TOKENS


def _fixture(folder):
    source = folder / '末班车'
    source.mkdir()
    page = Image.new('L', (600, 400), 'white')
    draw = ImageDraw.Draw(page)
    font = ImageFont.load_default(size=38)
    draw.rectangle((8, 8, 388, 192), outline='black', width=4)
    draw.ellipse((26, 24, 370, 176), outline='black', width=3)
    draw.text((198, 100), 'Ready?', font=font, anchor='mm', fill='black')
    draw.rectangle((404, 8, 592, 392), fill='black')
    for i, ch in enumerate('WAIT'):
        draw.text((498, 125 + i * 50), ch, font=font, anchor='mm', fill='white')
    draw.rectangle((8, 208, 388, 392), outline='black', width=4)
    draw.text((198, 300), 'STOP', font=font, anchor='mm', fill='black')
    page.save(source / '1.png')
    draw.rectangle((0, 0, 600, 400), fill='white', outline='black', width=8)
    draw.line([(20, 380), (300, 26), (580, 380)], fill='black', width=6)
    page.save(source / '2.png')

    plan = comic.prepare(dict(input=str(source), target_lang='zh', temp_root=str(folder)))
    root = Path(plan['temp_dir'])
    # A long announcement cannot fit its box. Keep it in the transcript.
    data = [dict(title='站台', blocks=['Ready?', 'WAIT', 'STOP'], vertical=[2], bubbles=[1],
                 boxes=[[1, 122, 70, 274, 130, 38], [2, 468, 96, 528, 304, 38], [3, 136, 270, 260, 330, 38]],
                 translations=['准备好了？', '等等！', '列车尚未停稳，请站在安全线内等候，等车门完全打开再上车。']),
            dict(title='远方', blocks=[], boxes=[], translations=[], credit='TestPanel' * 12)]
    for item, side in zip(plan['pages'], data):
        path = root / item['sidecar']
        path.write_text(json.dumps(dict(side, sha256=item['sha256'])), encoding='utf-8')
    return Path(comic.build(root)['reader']).as_uri(), (source / '1.png').read_bytes()


def _portrait(folder):
    """Portrait pages for a language written with spaces, with more lines than fit beside them."""
    source = folder / 'Volume 1.5'
    source.mkdir()
    page = Image.new('L', (700, 1000), 'white')
    draw = ImageDraw.Draw(page)
    font = ImageFont.load_default(size=38)
    draw.rectangle((8, 8, 692, 992), outline='black', width=4)
    for top, text in ((420, 'STOP'), (820, 'HALT')):
        draw.ellipse((180, top, 520, top + 140), outline='black', width=3)
        draw.text((350, top + 70), text, font=font, anchor='mm', fill='black')
    draw.ellipse((260, 60, 440, 370), outline='black', width=3)
    for i, ch in enumerate('WAIT'):
        draw.text((350, 140 + i * 50), ch, font=font, anchor='mm', fill='black')
    page.save(source / '1.png')
    # Distinct pictures, so that the PDF cannot share one between pages.
    for n in (2, 3):
        draw.rectangle((40, 40, 660, 300 * n), fill='black')
        page.save(source / f'{n}.png')

    plan = comic.prepare(dict(input=str(source), target_lang='en', temp_root=str(folder)))
    assert plan['title'] == 'Volume 1.5'
    root = Path(plan['temp_dir'])
    # The long word is wider than its column. The last label checks punctuation.
    more = [f'Line {n}' for n in range(4, 30)]
    first = dict(blocks=['WAIT', 'STOP', 'HALT'] + more,
                 translations=['Unbelievable!', 'Not one more step!', 'עצור!'] + more,
                 boxes=[[1, 320, 118, 380, 312, 38], [2, 290, 470, 410, 510, 38], [3, 290, 870, 410, 910, 38]],
                 bubbles=[1, 2, 3], vertical=[1])
    empty = dict(blocks=[], translations=[], boxes=[])
    for item, side in zip(plan['pages'], (first, empty, empty)):
        (root / item['sidecar']).write_text(json.dumps(dict(side, sha256=item['sha256'])), encoding='utf-8')
    return Path(comic.build(root)['reader']).as_uri()


def _check_portrait(browser, folder, capture):
    url = _portrait(folder)
    page = browser.new_page(offline=True, viewport={'width': 1440, 'height': 844})
    page.set_default_timeout(3500)
    page.goto(url)
    find = page.locator
    page.wait_for_selector('.label')
    # Keep the lettering when a word is too long. Never split it.
    assert find('.label b').all_text_contents() == ['Not one more step!', 'עצור!']
    assert page.evaluate("""() => [...document.querySelectorAll('.label b')].every(b => {
        const text = b.firstChild, range = document.createRange();
        return [...text.data.matchAll(/\\S+/g)].every(word => {
            range.setStart(text, word.index);
            range.setEnd(text, word.index + word[0].length);
            return new Set([...range.getClientRects()].map(r => r.top)).size === 1;
        });
    })"""), 'split word'
    directions = find('.label b').evaluate_all('all => all.map(b => getComputedStyle(b).direction)')
    assert directions == ['ltr', 'rtl']
    capture(page, folder / 'comic-portrait-1440.png')

    # The art is taller than the window. Its last row and the controls stay
    # visible while the reader scrolls through the lines beside it.
    assert find('.art:visible').bounding_box()['height'] > 844
    page.evaluate('scrollTo(0, document.documentElement.scrollHeight / 3)')
    page.wait_for_function("""() => {
        const bottom = selector => document.querySelector('article:not([hidden]) ' + selector)
            .getBoundingClientRect().bottom;
        return bottom('img') > 0 && bottom('.tools') <= innerHeight && bottom('.dialogue') > innerHeight;
    }""")
    capture(page, folder / 'comic-portrait-1440-scrolled.png')

    # Screen size limits must not apply to paper, which may be narrow or wide.
    find('#tap').press('Enter')
    page.emulate_media(media='print')
    for width in (700, 816):
        page.set_viewport_size({'width': width, 'height': 1056})
        assert page.evaluate("""() => {
            const box = selector => document.querySelector('article ' + selector).getBoundingClientRect();
            return box('img').height > 400 && box('img').bottom <= box('.dialogue').top;
        }"""), (width, 'art covers the text in print')
    capture(page, folder / 'comic-portrait-print.png')
    page.emulate_media(media='screen')
    page.close()

    page = browser.new_page(offline=True, viewport={'width': 1440, 'height': 844})
    page.goto(url)
    page.wait_for_selector('.label')
    assert len(re.findall(rb'/Subtype\s*/Image', page.pdf())) == 3, 'the PDF lacks pages the reader has not opened'
    page.close()

    # A phone in landscape uses two columns. The header can push the last
    # balloon below the screen even when the translation is fully visible.
    for width, height in ((812, 375), (844, 390), (915, 412)):
        page = browser.new_page(offline=True, is_mobile=True, has_touch=True,
                                viewport={'width': width, 'height': height})
        page.goto(url)
        page.locator('.pair').nth(2).tap()
        assert page.locator('.active .source').inner_text() == 'HALT'
        for selector in ('.line:visible', '.mark:visible'):
            box = page.locator(selector).bounding_box()
            assert 0 <= box['y'] and box['y'] + box['height'] <= height, (width, selector, box)
        if width == 844:
            capture(page, folder / 'comic-landscape-tap.png')
        page.close()


def _geometry(page, scale):
    width = page.viewport_size['width']
    errors = page.evaluate("""([stacked, touch]) => {
        const errors = [];
        if (document.documentElement.scrollWidth > innerWidth) errors.push('page overflows');
        const article = document.querySelector('article:not([hidden])');
        const art = article.querySelector('.art').getBoundingClientRect();
        const text = article.querySelector('.dialogue').getBoundingClientRect();
        if (stacked ? art.bottom > text.top : art.right > text.left) errors.push('overlapping columns');
        for (const node of document.querySelectorAll('button, select, .save, ol li, .credit, .active, .label')) {
            const box = node.getBoundingClientRect();
            if (!box.width || !box.height) continue;
            if (node.scrollWidth > node.clientWidth + 1 || node.scrollHeight > node.clientHeight + 1)
                errors.push('overflow in ' + (node.id || node.className || node.tagName));
            if (node.matches('button, select, .save') && Math.min(box.width,box.height) < touch)
                errors.push('small control ' + (node.id || node.className));
        }
        return errors;
    }""", [width <= STACK_LIMIT, int(TOKENS['touch'].removesuffix('px'))])
    assert not errors, ('comic', width, scale, errors)


def check_comic(browser, folder, capture):
    url, original = _fixture(folder)
    for width in (320, 390, 480, 481, 768, 769, 1099, 1100, 1440):
        mobile = width <= STACK_LIMIT
        page = browser.new_page(offline=True, reduced_motion='reduce', is_mobile=mobile, has_touch=mobile,
                                viewport={'width': width, 'height': 844})
        page.set_default_timeout(3500)
        errors = []
        page.on('pageerror', lambda error: errors.append(str(error)))
        page.goto(url)
        find = page.locator
        page.wait_for_selector('.label.vertical')
        assert find('.label b').all_text_contents() == ['准备好了？', '等等！']
        assert find('.vertical b').evaluate('b => getComputedStyle(b).writingMode') == 'vertical-rl'
        assert find('li.placed').count() == 2 and find('ol li:visible').count() == 3
        _geometry(page, 100)
        if width in (390, 768, 1440):
            capture(page, folder / f'comic-{width}-overlay.png')
        find('#original').press('Enter')
        assert not find('.label:visible,.mark:visible,.line:visible').count()
        if width == 390:
            capture(page, folder / 'comic-390-original.png')
        if width == 1440:
            with page.expect_download() as download:
                find('.save:visible').click()
            assert download.value.path().read_bytes() == original

        # Tap the centre of the vertical word in scaled image coordinates.
        image = find('img:visible')
        box = image.bounding_box()
        (image.tap if mobile else image.click)(position={'x': box['width'] * 498/600, 'y': box['height']/2})
        assert find('.active .translated:visible').text_content() == '等等！'
        assert find('.mark:visible').count() == 1 and find('#tap').get_attribute('aria-pressed') == 'true'
        _geometry(page, 100)
        if width == 390:
            capture(page, folder / 'comic-390-tap.png')
        page.keyboard.press('ArrowRight')
        assert '列车' in find('.active .translated:visible').text_content()
        find('.zoom:visible').press('Enter')
        assert find('.viewport.big').evaluate('el => el.scrollWidth > el.clientWidth')
        page.keyboard.press('Escape')
        assert not find('.viewport.big').count()
        find('#overlay').press('Space')
        page.add_style_tag(content='html { font-size: 200% }')
        page.evaluate('scrollTo(0, 0)')
        _geometry(page, 200)
        if width == 390:
            capture(page, folder / 'comic-390-large.png')
        find('#tap').press('Enter')
        _geometry(page, 200)
        find('#overlay').press('Space')
        find('#forward').press('Enter')
        assert find('#forward').is_disabled() and find('#tap').is_disabled()
        assert not find('.label:visible, .line:visible, ol li:visible').count()
        _geometry(page, 200)
        find('#index').select_option(index=0)
        page.wait_for_selector('.label.vertical')
        assert find('#back').is_disabled()
        if width == 1440:
            page.evaluate("document.documentElement.style.fontSize = '100%'")
            page.set_viewport_size({'width': 816, 'height': 1056})
            page.emulate_media(media='print')
            assert find('article:visible').count() == 2 and find('ol li:visible').count() == 3
            assert not find('header:visible, .modes:visible, .tools:visible, .ink:visible, .line:visible').count()
            capture(page, folder / 'comic-print.png')
        assert not errors, (width, errors)
        page.close()

    page = browser.new_page(offline=True, java_script_enabled=False, viewport={'width': 390, 'height': 844})
    page.goto(url)
    assert page.locator('img:visible').count() == 2 and page.locator('ol .translated:visible').count() == 3
    assert not page.locator('button:visible, select:visible').count()
    capture(page, folder / 'comic-390-noscript.png')
    page.close()
    _check_portrait(browser, folder, capture)
