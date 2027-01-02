"""Exercise image enlargement without losing the underlying page or its labels."""


def check_images(browser, folder, capture_page):
    for width, name in ((320, 'book'), (390, 'book_bilingual'), (1440, 'book')):
        mobile = width < 768
        page = browser.new_page(offline=True, is_mobile=mobile, has_touch=mobile,
                                reduced_motion='reduce' if width == 320 else 'no-preference',
                                viewport={'width': width, 'height': 844})
        page.set_default_timeout(3500)
        errors = []
        page.on('pageerror', lambda exc: errors.append(str(exc)))
        page.goto((folder / (name + '.html')).as_uri())
        if width == 390:
            page.evaluate("document.documentElement.dataset.paper = 'night'")
        if width == 320:
            page.add_style_tag(content='html {font-size: 200%}')
        image = page.locator('main img').first
        image.evaluate("el => el.scrollIntoView({block: 'center'})")
        top = image.bounding_box()['y']
        if mobile:
            image.tap()
        else:
            image.press('Enter')
        viewer = page.locator('.tb-image-viewer[open]')
        viewer.wait_for()
        if width == 320:
            assert not page.evaluate('document.getAnimations().length')
        page.wait_for_function('!document.getAnimations().length')
        art = viewer.locator('img')
        start = art.bounding_box()
        assert 0 <= start['x'] and start['x'] + start['width'] <= width + 1
        assert 0 <= start['y'] and start['y'] + start['height'] <= 844
        assert viewer.evaluate("""el => [...el.querySelectorAll('button')].every(btn => {
            const r = btn.getBoundingClientRect();
            return r.left >= 0 && r.right <= innerWidth && r.width >= 44 && r.height >= 44 &&
                   document.elementFromPoint(r.x + r.width/2, r.y + r.height/2) === btn;
        })"""), 'overlapping image tools'
        if width == 390:
            assert art.evaluate("el => getComputedStyle(el).backgroundColor === 'rgb(255, 255, 255)'")
        capture_page(page, folder / f'image-{width}.png')
        if width == 390:
            # Real two-pointer events should zoom around the midpoint.
            session = page.context.new_cdp_session(page)
            for event, points in [('touchStart', (150, 240)), ('touchMove', (90, 300)), ('touchEnd', ())]:
                session.send('Input.dispatchTouchEvent', {'type': event, 'touchPoints': [
                    {'id': index, 'x': x, 'y': 340} for index, x in enumerate(points)]})
            page.wait_for_function("document.querySelector('.tb-image-canvas').hasAttribute('data-zoomed')")
        elif mobile:
            viewer.locator('.tb-image-in').tap()
        else:
            page.keyboard.press('+')
        enlarged = art.bounding_box()
        assert enlarged['width'] > start['width'] * 1.5
        assert viewer.locator('.tb-image-in').evaluate('''btn => {
            const next = btn.nextElementSibling.getBoundingClientRect();
            const box = btn.getBoundingClientRect();
            return box.right <= next.left && next.right <= innerWidth;
        }''')
        page.mouse.move(width / 2, 400)
        page.mouse.down()
        page.mouse.move(width / 2, 470, steps=4)
        page.mouse.up()
        assert art.bounding_box()['y'] > enlarged['y'] + 20
        if mobile:
            viewer.locator('.tb-image-fit').tap()
        else:
            page.keyboard.press('0')
        assert abs(art.bounding_box()['width'] - start['width']) < 1
        if mobile:
            viewer.locator('.tb-image-close').tap()
        else:
            page.keyboard.press('Escape')
        page.wait_for_function("document.activeElement.matches('main img')")
        assert abs(image.bounding_box()['y'] - top) <= 1
        assert not viewer.count() and not errors, errors
        page.close()

    page = browser.new_page(offline=True, viewport={'width': 390, 'height': 844})
    page.goto((folder / 'overlay' / 'book.html').as_uri())
    page.locator('main .tb-stage img').click()
    assert page.locator('.tb-image-viewer .tb-words span:visible').count() == 2
    capture_page(page, folder / 'image-labels-390.png')
    page.emulate_media(media='print')
    assert not page.locator('.tb-image-viewer:visible').count()
    assert page.locator('main img').is_visible()
    page.close()
