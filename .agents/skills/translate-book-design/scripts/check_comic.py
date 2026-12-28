"""Check the exported comic reader with small, original test panels."""
import json
import re
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

import comic
from check_comic_spread import check_comic_spread
from check_comic_type import check_comic_type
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
    opened = folder / 'Open.png'
    draw.rectangle((20, 84, 55, 117), fill='white')
    page.save(opened)
    draw.rectangle((0, 0, 600, 400), fill='white', outline='black', width=8)
    draw.line([(20, 380), (300, 26), (580, 380)], fill='black', width=6)
    page.save(source / '2.png')

    # A long announcement needs a temporary translation on tap.
    data = [dict(title='站台', blocks=['Ready?', 'WAIT', 'STOP'], vertical=[2], bubbles=[1],
                 boxes=[[1, 122, 70, 274, 130, 38], [2, 468, 96, 528, 304, 38], [3, 136, 270, 260, 330, 38]],
                 translations=['准备好了？', '等等！', '列车尚未停稳，请站在安全线内等候，等车门完全打开再上车。']),
            dict(title='远方', blocks=[], boxes=[], translations=[], credit='TestPanel' * 12)]

    def build(path):
        plan = comic.prepare(dict(input=str(path), target_lang='zh', temp_root=str(folder)))
        root = Path(plan['temp_dir'])
        for item, side in zip(plan['pages'], data):
            sidecar = root / item['sidecar']
            sidecar.write_text(json.dumps(dict(side, sha256=item['sha256'])), encoding='utf-8')
        return Path(comic.build(root)['reader']).as_uri()

    first = source / '1.png'
    return build(source), build(first), first.read_bytes(), build(opened)


def _check_single(browser, folder, capture, url, opened):
    page = browser.new_page(offline=True, is_mobile=True, has_touch=True,
                            viewport={'width': 390, 'height': 844})
    page.set_default_timeout(3500)
    page.goto(url + '#overlay')
    find = page.locator
    page.wait_for_selector('.label.vertical')
    assert find('footer .modes').is_visible() and not find('nav:visible').count()
    top = find('img').bounding_box()['y']
    assert 0 <= top <= 144, ('single page header', top)
    _geometry(page, 100)
    capture(page, folder / 'comic-single-390.png')

    # Hit the number gutter relative to the row, not the button inside it.
    find('ol li').nth(1).tap(position={'x': 8, 'y': 20})
    assert find('li.line.active .translated').inner_text() == '等等！'
    assert find('.translated:visible').all_text_contents().count('等等！') == 1
    assert not find('#tap:focus').count()
    _selection_in_view(page)
    capture(page, folder / 'comic-single-390-tap.png')
    find('#overlay').press('Enter')
    find('.pair').first.press('Enter')
    assert find('li.active .pair:focus .source').inner_text() == 'Ready?'
    page.set_viewport_size({'width': 893, 'height': 955})
    page.wait_for_selector('.sheet .label')
    box = find('img').bounding_box()
    assert 810 < box['width'] < 840 and 100 < box['y'] < 130, box
    assert find('.source').first.bounding_box()['x'] < find('.translated').first.bounding_box()['x']
    _selection_in_view(page)
    capture(page, folder / 'comic-single-893-tap.png')
    # Blank paper inside a known bubble, outside the text box.
    find('.pair').nth(1).press('Enter')
    find('img').tap(position={'x': box['width'] * 58 / 600, 'y': box['height'] / 4})
    assert find('.active .source').inner_text() == 'Ready?'
    assert find('.trace polygon').count() == 1
    _selection_in_view(page)
    # The same panel with a gap in the balloon. A tap in its far corner
    # must not light up the whole panel, but the original words still work.
    page.goto(opened)
    img = find('img')
    img.evaluate('i => i.decode()')
    scale = img.bounding_box()['width'] / 600
    img.tap(position={'x': 360*scale, 'y': 166*scale})
    assert not find('.active, .trace, .tap-note').count()
    img.tap(position={'x': 198*scale, 'y': 100*scale})
    assert find('.active .source').inner_text() == 'Ready?'
    assert find('.trace.rect').count() == 1
    _selection_in_view(page)
    capture(page, folder / 'comic-open-balloon.png')
    page.close()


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
    second = dict(blocks=['HALT'], translations=['Stop!'], boxes=[[1, 290, 870, 410, 910, 38]])
    empty = dict(blocks=[], translations=[], boxes=[])
    for item, side in zip(plan['pages'], (first, second, empty)):
        (root / item['sidecar']).write_text(json.dumps(dict(side, sha256=item['sha256'])), encoding='utf-8')
    return Path(comic.build(root)['reader']).as_uri()


def _selection_in_view(page):
    # Reading a bubble must never require seeing the transcript.
    visible = page.locator('.sheet .label:visible, .sheet .tap-note:visible')
    assert visible.count() == 1
    assert visible.text_content() == page.locator('.active .translated').text_content()
    assert visible.evaluate("""node => {
        const view = node.closest('.viewport').getBoundingClientRect();
        const box = node.getBoundingClientRect();
        const bottom = document.querySelector('footer').getBoundingClientRect().top;
        return box.top >= Math.max(view.top,0)-1 && box.bottom <= Math.min(view.bottom,bottom,innerHeight)+1 &&
               box.left >= Math.max(view.left,0)-1 && box.right <= Math.min(view.right,innerWidth)+1 &&
               node.scrollWidth <= node.clientWidth+1 && node.scrollHeight <= node.clientHeight+1;
    }"""), (page.viewport_size, 'in-image translation clipped', visible.bounding_box())
    if page.locator('.tap-note:visible').count():
        assert not page.locator('.trace:visible').count()
        assert visible.evaluate("n => getComputedStyle(n).borderStyle === 'solid'")
    else:
        assert page.locator('.trace:visible').count() == 1, 'missing selection outline'


def _check_tap_edges(browser, folder, capture, url):
    page = browser.new_page(offline=True, is_mobile=True, has_touch=True,
                            viewport={'width': 390, 'height': 400})
    page.set_default_timeout(3500)
    page.goto(url)
    img = page.locator('img:visible')
    img.evaluate('i => i.decode()')
    box = img.bounding_box()
    scale = box['width'] / 600
    # The long announcement only fits in a note. Once placed, it must
    # stay anchored to STOP even if a toolbar resizes the window mid-scroll.
    y = box['y'] + 300*scale
    page.touchscreen.tap(box['x'] + 198*scale, y)
    note = page.locator('.tap-note')
    _selection_in_view(page)
    start = note.bounding_box()
    page.evaluate('y => scrollTo(0,y)', y - 4)
    assert note.bounding_box()['y'] < 0
    page.set_viewport_size({'width': 390, 'height': 420})
    _settle(page)
    page.evaluate('scrollTo(0,0)')
    _settle(page)
    end = note.bounding_box()
    assert all(abs(start[k] - end[k]) <= 1 for k in start), ('note drifted', start, end)
    _selection_in_view(page)
    capture(page, folder / 'comic-tap-return.png')
    page.keyboard.press('Escape')
    page.set_viewport_size({'width': 390, 'height': 400})
    _settle(page)

    # Only the bottom margin of the first balloon is visible. A locator
    # tap would scroll the source back into view and conceal the bug.
    page.evaluate('y => scrollTo(0,y)', box['y'] + 148*scale)
    before = img.bounding_box()
    page.touchscreen.tap(before['x'] + 198*scale, before['y'] + 162*scale)
    assert page.locator('.tap-note').inner_text() == '准备好了？'
    _selection_in_view(page)
    assert img.bounding_box() == before
    page.keyboard.press('Escape')

    # Use the available width before resorting to scrolling inside the note.
    page.evaluate('y => scrollTo(0,y)', box['y'] + 280*scale)
    before = img.bounding_box()
    page.touchscreen.tap(before['x'] + 198*scale, before['y'] + 300*scale)
    _selection_in_view(page)
    assert img.bounding_box() == before
    capture(page, folder / 'comic-tap-edge.png')
    page.keyboard.press('Escape')

    # Even the wider note cannot fit the last sliver of the panel.
    page.evaluate('y => scrollTo(0,y)', box['y'] + 321*scale)
    before = img.bounding_box()
    page.touchscreen.tap(before['x'] + 198*scale, before['y'] + 328*scale)
    note = page.locator('.tap-note')
    assert note.inner_text().startswith('列车')
    assert note.evaluate("""n => {
        const rect = n.getBoundingClientRect();
        const bottom = n.closest('.sheet').getBoundingClientRect().bottom;
        if (rect.top < -1 || rect.bottom > bottom+1 || n.scrollTop !== 0 ||
            n.scrollHeight <= n.clientHeight || getComputedStyle(n).overflowY !== 'auto') return false;
        n.scrollTop = n.scrollHeight;
        return Math.abs(n.scrollTop + n.clientHeight - n.scrollHeight) <= 1;
    }""")
    assert img.bounding_box() == before
    capture(page, folder / 'comic-tap-scroll-end.png')
    page.close()


def _check_small_type(browser, folder, capture):
    """A vertical speech balloon at phone scale should keep its own lettering size."""
    path = folder / 'Signal.png'
    sheet = Image.new('L', (1200, 1600), 'white')
    draw = ImageDraw.Draw(sheet)
    draw.rectangle((70, 75, 1140, 840), outline='black', width=3)
    draw.ellipse((820, 100, 1100, 490), outline='black', width=3)
    font = ImageFont.load_default(size=26)
    boxes = []
    for x, column in zip((1000, 960, 920), ('PLATFORM', '23', 'BOARDING')):
        for i, ch in enumerate(column):
            draw.text((x, 180+30*i), ch, font=font, anchor='mm', fill='black')
        boxes.append([1, x-14, 165, x+14, 165+len(column)*30, 28])
    sheet.save(path)
    plan = comic.prepare(dict(input=str(path), target_lang='zh', temp_root=str(folder)))
    root = Path(plan['temp_dir'])
    item = plan['pages'][0]
    side = dict(blocks=['PLATFORM 23 BOARDING'], translations=['第23站台的列车已经开始检票。'],
                boxes=boxes, bubbles=[1], vertical=[1], sha256=item['sha256'])
    (root / item['sidecar']).write_text(json.dumps(side), encoding='utf-8')
    url = Path(comic.build(root)['reader']).as_uri()
    page = browser.new_page(offline=True, is_mobile=True, has_touch=True,
                            viewport={'width': 390, 'height': 844})
    page.set_default_timeout(3500)
    page.goto(url)
    find = page.locator
    img = find('img')
    img.evaluate('i => i.decode()')
    box = img.bounding_box()
    point = {'x': box['width'] * 960/1200, 'y': box['height'] * 280/1600}
    img.tap(position=point)
    _selection_in_view(page)
    assert find('.label.vertical:visible').count() == 1 and not find('.tap-note').count()
    assert find('.trace polygon').count() == 1
    assert find('.digits').text_content() == '23'
    assert find('.digits').evaluate("n=>getComputedStyle(n).textCombineUpright") == 'all'
    assert img.bounding_box() == box
    size = find('.label b').evaluate('n=>parseFloat(getComputedStyle(n).fontSize)')
    assert size == 28 and size * box['width']/1200 < 14
    capture(page, folder / 'comic-small-type.png')
    find('.focus-line').press('Enter')
    assert find('.focus-line:focus').count() == 1
    page.keyboard.press('Enter')
    assert not find('.big').count() and find('.focus-line:focus').count() == 1
    find('.focus-line').tap()
    _selection_in_view(page)
    assert size * img.bounding_box()['width']/1200 >= 15
    capture(page, folder / 'comic-small-type-zoom.png')
    # A height-only change must leave the reader's horizontal pan intact.
    find('.viewport').evaluate('el => el.scrollLeft = 0')
    page.set_viewport_size({'width': 390, 'height': 760})
    _settle(page)
    assert find('.viewport').evaluate('el => el.scrollLeft') == 0
    page.set_viewport_size({'width': 844, 'height': 390})
    page.wait_for_function("() => innerWidth === 844 && document.querySelector('img').width >= 900")
    _selection_in_view(page)
    capture(page, folder / 'comic-small-type-rotated.png')
    page.set_viewport_size({'width': 390, 'height': 844})
    page.wait_for_function("() => innerWidth === 390 && document.querySelector('img').width < 900")
    find('.focus-line').press('Enter')
    assert img.bounding_box() == box
    img.tap(position=point)
    assert not find('.trace:visible, .label:visible, .focus-line:visible').count()
    # A fitted line that scrolls past the edge is still typeset in the
    # balloon on return. Resizing while it is clipped is not another tap.
    page.set_viewport_size({'width': 390, 'height': 400})
    _settle(page)
    img.tap(position=point)
    assert find('.label:visible').count() == 1
    page.evaluate('y => scrollTo(0,y)', box['y'] + point['y'])
    assert find('.label:visible').bounding_box()['y'] < 0
    page.set_viewport_size({'width': 390, 'height': 380})
    _settle(page)
    page.evaluate('scrollTo(0,0)')
    _settle(page)
    assert find('.label:visible').count() == 1 and not find('.tap-note').count()
    _selection_in_view(page)
    page.keyboard.press('Escape')
    # A clipped vertical translation groups Chinese words and upright digits.
    # The finished note must still cover the tapped column after reflow.
    page.set_viewport_size({'width': 390, 'height': 400})
    page.evaluate('y => scrollTo(0,y)', box['y'] + box['height'] * 190/1600)
    before = img.bounding_box()
    x = before['x'] + point['x']
    page.touchscreen.tap(x, before['y'] + point['y'])
    for width in (390, 391):
        if width != 390:
            page.set_viewport_size({'width': width, 'height': 400})
            _settle(page)
        note = find('.tap-note.upright')
        assert note.count() == 1 and note.evaluate("""(n,x) => {
            const r = n.getBoundingClientRect();
            return r.left <= x && x <= r.right;
        }""", x), ('vertical note missed the source', width)
        _selection_in_view(page)
    capture(page, folder / 'comic-vertical-edge.png')
    page.close()


def _settle(page):
    page.evaluate("""() => new Promise(done =>
        requestAnimationFrame(() => requestAnimationFrame(done)))""")


def _check_navigation(browser, url, portrait):
    page = browser.new_page(offline=True, viewport={'width': 390, 'height': 844})
    page.set_default_timeout(3500)
    page.goto(url)
    for i in range(3):
        page.keyboard.press('ArrowRight')
        assert page.locator('.number:visible').inner_text() == f'{i+1} / 3'
    page.keyboard.press('ArrowRight')
    assert page.locator('#count').inner_text() == '2 / 2'
    page.keyboard.press('ArrowLeft')
    assert page.locator('#count').inner_text() == '1 / 2'
    page.goto(portrait)
    page.set_viewport_size({'width': 844, 'height': 390})
    _settle(page)
    for mode in ('overlay', 'original', 'tap'):
        page.locator('#' + mode).press('Enter')
        assert page.evaluate('scrollY') == 0, 'focusing the sticky controls moved the page'
    page.set_viewport_size({'width': 390, 'height': 844})
    _settle(page)
    for selected in (False, True):
        page.locator('#forward').click()
        if selected:
            page.keyboard.press('ArrowRight')
            assert page.locator('.active .source').inner_text() == 'HALT'
        page.keyboard.press('ArrowLeft')
        assert page.locator('#count').inner_text() == '1 / 3'

    # Reading the transcript after enlarging a balloon. A height change
    # may move both the image and text, but should never return to the top.
    page.locator('.pair:visible').nth(1).press('Enter')
    page.locator('.zoom').click()
    page.evaluate('scrollTo(0,900)')
    _settle(page)
    page.set_viewport_size({'width': 390, 'height': 760})
    _settle(page)
    assert page.evaluate('scrollY') >= 800
    page.close()

    for width in (390, 1440):
        page = browser.new_page(offline=True, viewport={'width': width, 'height': 844})
        page.goto(portrait)
        page.locator('img:visible').evaluate('el => el.decode()')
        _settle(page)
        # Follow the browser's own Tab order without scrolling the target.
        pairs = page.locator('.pair:visible')
        pairs.first.focus()
        for i in range(pairs.count()):
            if i:
                page.keyboard.press('Tab')
            assert pairs.nth(i).evaluate("""el => {
                const rect = el.getBoundingClientRect();
                return el === document.activeElement && rect.top >= -1 &&
                       rect.bottom <= document.querySelector('footer').getBoundingClientRect().top+1;
            }"""), (width, i, 'focus behind footer')
        page.close()


def _check_portrait(browser, folder, capture, url):
    # Unlocated lines have only a transcript. Follow explicit navigation
    # past the sticky footer, then return to an in-image translation.
    page = browser.new_page(offline=True, viewport={'width': 390, 'height': 844})
    page.set_default_timeout(3500)
    page.goto(url)
    page.locator('.pair:visible').first.press('Enter')
    for i in range(2, 8):
        page.keyboard.press('ArrowRight')
        if i >= 4:
            active = page.locator('.active .pair:focus')
            assert active.locator('.translated').inner_text() == f'Line {i}'
            assert active.evaluate("""button => {
                const box = button.getBoundingClientRect();
                return box.top >= -1 && box.bottom <= document.querySelector('footer').getBoundingClientRect().top+1;
            }"""), ('missing line outside the viewport', i)
    capture(page, folder / 'comic-unlocated.png')
    for _ in range(4):
        page.keyboard.press('ArrowLeft')
    _selection_in_view(page)
    page.close()

    page = browser.new_page(offline=True, viewport={'width': 1440, 'height': 844})
    page.set_default_timeout(3500)
    page.goto(url + '#overlay')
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
        return bottom('img') > 0 && bottom('img') <= document.querySelector('footer').getBoundingClientRect().top+1 && bottom('.dialogue') > innerHeight;
    }""")
    capture(page, folder / 'comic-portrait-1440-scrolled.png')

    image = find('img:visible')
    before = image.bounding_box()['width']
    find('#tap').press('Enter')
    after = image.bounding_box()['width']
    assert abs(after - before) <= 1, ('portrait resized in tap mode', before, after)
    page.keyboard.press('ArrowRight')
    assert find('.tap-note').text_content() == 'Unbelievable!'
    box = image.bounding_box()
    assert box['y'] + box['height'] * 60/1000 >= 0, 'first balloon clipped'
    _selection_in_view(page)
    capture(page, folder / 'comic-portrait-1440-tap.png')

    # Screen size limits must not apply to paper, which may be narrow or wide.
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
    page.goto(url + '#overlay')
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
        _selection_in_view(page)
        if width == 844:
            capture(page, folder / 'comic-landscape-tap.png')
        page.close()


def _geometry(page, scale):
    width = page.viewport_size['width']
    errors = page.evaluate("""touch => {
        const errors = [];
        if (document.documentElement.scrollWidth > innerWidth) errors.push('page overflows');
        const article = document.querySelector('article:not([hidden])');
        const art = article.querySelector('.art').getBoundingClientRect();
        const text = article.querySelector('.dialogue').getBoundingClientRect();
        if (art.bottom > text.top && art.right > text.left) errors.push('overlapping columns');
        if (article.classList.contains('wide') && innerHeight >= 844 && art.width < Math.min(innerWidth, 900)*.78)
            errors.push('landscape panel is too narrow');
        for (const node of document.querySelectorAll('button, select, .save, ol li, .credit, .active, .label')) {
            const box = node.getBoundingClientRect();
            if (!box.width || !box.height) continue;
            if (node.scrollWidth > node.clientWidth + 1 || node.scrollHeight > node.clientHeight + 1)
                errors.push('overflow in ' + (node.id || node.className || node.tagName));
            if (node.matches('button, select, .save') && Math.min(box.width,box.height) < touch)
                errors.push('small control ' + (node.id || node.className));
        }
        return errors;
    }""", int(TOKENS['touch'].removesuffix('px')))
    assert not errors, ('comic', width, scale, errors)


def check_comic(browser, folder, capture):
    url, single, original, opened = _fixture(folder)
    portrait = _portrait(folder)
    _check_navigation(browser, url, portrait)
    check_comic_type(browser, folder, capture)
    check_comic_spread(browser, folder, capture)
    _check_single(browser, folder, capture, single, opened)
    _check_tap_edges(browser, folder, capture, url)
    _check_small_type(browser, folder, capture)
    for width in (320, 390, 480, 481, 768, 769, 893, 1099, 1100, 1440):
        mobile = width <= STACK_LIMIT
        page = browser.new_page(offline=True, reduced_motion='reduce', is_mobile=mobile, has_touch=mobile,
                                viewport={'width': width, 'height': 844})
        page.set_default_timeout(3500)
        errors = []
        page.on('pageerror', lambda error: errors.append(str(error)))
        page.goto(url)
        find = page.locator
        assert find('#tap').get_attribute('aria-pressed') == 'true'
        assert not find('.label:visible, .tap-note:visible, .ink i:visible, .trace:visible, .focus-line:visible').count()
        find('#overlay').press('Enter')
        page.wait_for_selector('.label.vertical')
        assert find('nav #back:visible, nav #index:visible, nav #forward:visible').count() == 3
        assert find('.label b').all_text_contents() == ['准备好了？', '等等！']
        assert not find('.trace:visible, .focus-line:visible').count()
        assert find('.vertical b').evaluate('b => getComputedStyle(b).writingMode') == 'vertical-rl'
        assert find('li.placed').count() == 2 and find('ol li:visible').count() == 3
        _geometry(page, 100)
        if width in (390, 768, 1440):
            capture(page, folder / f'comic-{width}-overlay.png')
        find('#original').press('Enter')
        assert not find('.label:visible,.tap-note:visible,.line:visible').count()
        if width == 390:
            capture(page, folder / 'comic-390-original.png')
        if width == 1440:
            with page.expect_download() as download:
                find('.save:visible').click()
            assert download.value.path().read_bytes() == original

        # Tap the centre of the vertical word in scaled image coordinates.
        image = find('img:visible')
        box = image.bounding_box()
        hit = image.tap if mobile else image.click
        position = {'x': box['width'] * 498/600, 'y': box['height']/2}
        hit(position=position)
        assert image.bounding_box() == box
        _selection_in_view(page)
        assert find('.active .translated:visible').text_content() == '等等！'
        assert find('#tap').get_attribute('aria-pressed') == 'true'
        _geometry(page, 100)
        if width == 390:
            capture(page, folder / 'comic-390-tap.png')
        hit(position=position)
        assert not find('.label:visible, .tap-note:visible, .ink i:visible, .trace:visible, .focus-line:visible').count()
        assert image.bounding_box() == box
        hit(position=position)
        page.keyboard.press('ArrowRight')
        _selection_in_view(page)
        assert '列车' in find('.sheet .tap-note').text_content()
        if width == 390:
            capture(page, folder / 'comic-390-tap-long.png')
            # The whole temporary translation takes taps, even if another
            # source is directly under its visible text.
            note = find('.tap-note')
            assert note.evaluate('''n => {
                const r = n.getBoundingClientRect();
                return document.elementFromPoint(r.x+r.width/2, r.y+r.height/2) === n;
            }''')
            note.tap()
            assert not find('.tap-note:visible, .active:visible').count()
            find('#forward').tap()
            assert find('#tap').is_disabled() and find('#original').get_attribute('aria-pressed') == 'true'
            find('#back').tap()
            assert find('#tap').get_attribute('aria-pressed') == 'true'
            find('.pair').nth(2).press('Enter')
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
            assert find('.modes button').evaluate_all('''buttons => buttons.every(button => {
                const range = document.createRange();
                range.selectNodeContents(button);
                return range.getClientRects().length === 1;
            })'''), 'short mode labels wrapped at double text size'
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
    _check_portrait(browser, folder, capture, portrait)
