"""Exercise the settings panel and directional phone bar in local HTML."""


def check_preferences(browser, folder, capture_page):
    for width in (320, 390, 480, 481, 768, 769, 1099, 1100, 1440):
        mobile = width <= 768
        reduced = width == 320
        page = browser.new_page(offline=True, has_touch=mobile, is_mobile=mobile,
                                viewport={'width': width, 'height': 844},
                                reduced_motion='reduce' if reduced else 'no-preference')
        page.set_default_timeout(4000)
        errors = []
        page.on('pageerror', lambda error: errors.append(str(error)))
        page.goto((folder / 'book_bilingual.html').as_uri())
        find = page.locator

        def tap(selector):
            if mobile:
                find(selector).tap()
            else:
                find(selector).press('Enter')

        launcher = find('#tbSettings')
        panel = find('#tbPreferences')
        box = launcher.bounding_box()
        toc = find('#tocToggle').bounding_box()
        assert box['width'] >= 44 and box['height'] >= 44
        if mobile:
            assert box['y'] == toc['y'] and box['x'] + box['width'] <= toc['x'], width
        else:
            assert box['x'] == toc['x'] and box['y'] >= toc['y'] + toc['height'], width
        if width in (320, 390):
            _check_bar(page, width, folder, capture_page)
        row = find('#p3')
        row.evaluate('el => scrollBy(0, el.getBoundingClientRect().top - 80)')
        before = row.bounding_box()['y']
        tap('#tbSettings')
        assert panel.is_visible() and panel.evaluate('el => el.contains(document.activeElement)')
        assert panel.evaluate('el => el.scrollWidth <= el.clientWidth')
        if reduced:
            assert not page.evaluate('document.getAnimations().length')
        tap('#tbMoreSize')
        tap('#tbMoreLine')
        tap('#tbWarm')
        if width in (390, 768, 1440):
            capture_page(page, folder / f'preferences-{width}.png')
        tap('#tbNight')
        tap('#tbOnDemand')
        page.keyboard.press('Escape')
        page.wait_for_function("document.activeElement.id === 'tbSettings'")
        assert abs(row.bounding_box()['y'] - before) < 2, (width, before, row.bounding_box())
        page.reload()
        assert page.evaluate("""() => {
            const main = document.querySelector('main');
            const size = parseFloat(getComputedStyle(main).fontSize);
            return document.documentElement.dataset.paper === 'night' &&
                Math.abs(size / parseFloat(getComputedStyle(document.body).fontSize) - 1.12) < .01 &&
                Math.abs(parseFloat(getComputedStyle(main).lineHeight) / size - 2) < .01 &&
                main.classList.contains('tb-demand');
        }""")
        if width == 390:
            capture_page(page, folder / 'preferences-night.png')
            page.emulate_media(media='print')
            assert not launcher.is_visible()
            assert find('#p3 .src').is_visible()
            assert page.evaluate("getComputedStyle(document.body).backgroundColor === 'rgb(255, 255, 255)'")
            page.emulate_media(media='screen')
        tap('#tbSettings')
        tap('#tbReset')
        tap('#tbDone')
        assert find('#p3 .src').is_visible() and not panel.is_visible()
        assert page.evaluate("document.documentElement.dataset.paper === 'white'")
        if reduced:
            page.add_style_tag(content='html { font-size: 200% }')
            tap('#tbSettings')
            assert panel.evaluate('el => el.scrollWidth <= el.clientWidth')
            for row in find('.tb-adjust').all():
                less, more = row.locator('button').all()
                assert abs(less.bounding_box()['y'] - more.bounding_box()['y']) < 1
            capture_page(page, folder / 'preferences-large.png')
            tap('#tbDone')
        assert not errors, errors
        page.close()

    page = browser.new_page(offline=True, viewport={'width': 390, 'height': 844})
    page.add_init_script("""Object.defineProperty(window, 'localStorage', {
        get() { throw new DOMException('Storage unavailable', 'SecurityError'); }
    });""")
    page.goto((folder / 'book.html').as_uri())
    page.locator('#tbSettings').click()
    assert not page.locator('#tbOnDemand').count()
    page.locator('#tbNight').click()
    page.locator('#tbDone').click()
    assert page.evaluate("document.documentElement.dataset.paper === 'night'")
    page.close()


def _check_bar(page, width, folder, capture_page):
    session = page.context.new_cdp_session(page)

    def swipe(step):
        for i in range(7):
            session.send('Input.dispatchTouchEvent', {
                'type': 'touchMove' if i else 'touchStart',
                'touchPoints': [{'id': 1, 'x': 158, 'y': 460 - step * i}]
            })
        # Finish at rest so inertia cannot consume the reversal.
        page.wait_for_timeout(120)
        session.send('Input.dispatchTouchEvent', {'type': 'touchEnd', 'touchPoints': []})

    swipe(55)
    page.wait_for_function("document.body.classList.contains('tb-immersed')")
    page.wait_for_function('!document.getAnimations().length')
    buttons = page.locator('.toc-bar,#tbSettings,#tocToggle')
    assert buttons.evaluate_all('els => els.every(el => el.getBoundingClientRect().top >= innerHeight)')
    if width == 390:
        capture_page(page, folder / 'immersive-390.png')
    swipe(-14)
    page.wait_for_function("!document.body.classList.contains('tb-immersed')")
    page.wait_for_function('!document.getAnimations().length')
    assert buttons.evaluate_all('els => els.every(el => el.getBoundingClientRect().bottom <= innerHeight)')
