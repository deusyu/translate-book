"""Reach the selected balloon and its zoom control on long strips and short screens."""
import json
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

import comic


def _panel(folder, size, centers):
    path = folder / f'Stops-{size[0]}.png'
    sheet = Image.new('L', size, 'white')
    draw = ImageDraw.Draw(sheet)
    font = ImageFont.load_default(size=24)
    boxes = []
    for i, (x, y) in enumerate(centers, 1):
        draw.ellipse((x-130, y-45, x+130, y+45), outline='black', width=3)
        draw.text((x, y), f'Stop {i}', font=font, anchor='mm', fill='black')
        boxes.append([i, x-70, y-20, x+70, y+20, 24])
    sheet.save(path)
    plan = comic.prepare(dict(input=str(path), target_lang='zh', temp_root=str(folder)))
    root = Path(plan['temp_dir'])
    item = plan['pages'][0]
    ids = list(range(1, len(boxes)+1))
    side = dict(blocks=[f'Stop {i}' for i in ids], translations=[f'第{i}站' for i in ids],
                boxes=boxes, bubbles=ids, sha256=item['sha256'])
    (root / item['sidecar']).write_text(json.dumps(side), encoding='utf-8')
    return Path(comic.build(root)['reader']).as_uri()


def _tap(page, control):
    # A locator tap could scroll an unreachable control into view.
    box = control.bounding_box()
    width, height = page.viewport_size['width'], page.viewport_size['height']
    assert box and 0 <= box['x'] <= width-box['width'] and 0 <= box['y'] <= height-box['height'], (
        width, 'control off screen', box)
    page.touchscreen.tap(box['x'] + box['width']/2, box['y'] + box['height']/2)


def _in_view(node):
    return node.evaluate("""el => {
        const rect = el.getBoundingClientRect();
        const view = el.closest('.viewport')?.getBoundingClientRect();
        const bottom = document.querySelector('footer').getBoundingClientRect().top;
        return rect.top >= Math.max(0, view?.top ?? 0)-1 &&
               rect.bottom <= Math.min(bottom, view?.bottom ?? bottom)+1 &&
               rect.left >= (view?.left ?? 0)-1 && rect.right <= (view?.right ?? innerWidth)+1;
    }""")


def _check_page(browser, folder, capture, url, width, height, wide):
    page = browser.new_page(offline=True, is_mobile=True, has_touch=True, reduced_motion='reduce',
                            viewport={'width': width, 'height': height})
    page.set_default_timeout(3500)
    page.goto(url)
    img = page.locator('img')
    img.evaluate('el => el.decode()')
    page.evaluate('document.fonts.ready')
    if wide:
        row = page.locator('.pair').nth(14)
        row.evaluate('el => el.scrollIntoView({block:"center"})')
        assert img.evaluate("""el => {
            const art = el.getBoundingClientRect();
            const row = document.querySelector('li:nth-child(15)').getBoundingClientRect();
            return art.right <= row.left && art.top < row.bottom && art.bottom > row.top;
        }"""), (width, 'art scrolled away from the transcript')
        _tap(page, row)
        assert row.get_attribute('aria-current') == 'true'
        assert _in_view(row), (width, 'selecting a balloon lost the row')
    else:
        # The balloon is halfway down the strip, far from both ends.
        img.evaluate('el => el.scrollIntoView({block:"center"})')
        box = img.bounding_box()
        page.touchscreen.tap(width/2, box['y'] + box['height']/2)
        assert img.bounding_box() == box, (width, 'tap moved the strip')
    label = page.locator('.label:visible')
    assert label.text_content() == ('第15站' if wide else '第1站')
    assert _in_view(label), (width, 'selected balloon out of view')
    capture(page, folder / f'comic-spread-{width}.png')
    before = label.bounding_box()['height']
    _tap(page, page.locator('.focus-line'))
    assert _in_view(label) and label.bounding_box()['height'] > before, (width, 'cannot enlarge the line')
    page.close()


def check_comic_spread(browser, folder, capture):
    source = folder / 'Stops'
    source.mkdir()
    for width, height, size in ((390, 844, (1000, 9000)), (768, 1024, (1600, 2400))):
        url = _panel(source, size, [(size[0]//2, size[1]//2)])
        _check_page(browser, folder, capture, url, width, height, False)
    centers = [(x, y) for y in range(70, 800, 110) for x in (200, 600, 1000)]
    url = _panel(source, (1200, 800), centers)
    for width, height in ((844, 390), (1024, 460)):
        _check_page(browser, folder, capture, url, width, height, True)
