"""Check both ways to compare a translation with its source."""


def check_pairs(browser, folder, capture_page):
    url = (folder / 'book_bilingual.html').as_uri()
    for width in (320, 390, 480, 481, 768, 769, 1099, 1100, 1440):
        mobile = width <= 768
        page = browser.new_page(offline=True, is_mobile=mobile, has_touch=mobile,
                                reduced_motion='reduce' if width == 320 else 'no-preference',
                                viewport={'width': width, 'height': 844})
        page.set_default_timeout(4000)
        page.goto(url)
        find = page.locator
        first = find('#p2 .src')
        translated = find('#p2 .tgt p')
        button = find('#p2 .tb-show-original')

        def choose(mode):
            find('#tbSettings').click()
            find(mode).click()
            find('#tbDone').click()

        if not mobile:
            first.hover()
            page.wait_for_function('!document.getAnimations().length')
            assert find('#p2').evaluate("""row =>
                getComputedStyle(row).backgroundColor !==
                getComputedStyle(row.nextElementSibling).backgroundColor"""), width
            if width == 1440:
                capture_page(page, folder / 'pairs-linked.png')
        choose('#tbOnDemand')
        assert not first.is_visible() and translated.is_visible()
        assert find('#p1 .src h2').is_visible() and find('.pair.figure img').first.is_visible()
        assert find('.pair pre').first.is_visible() and find('table').first.is_visible()
        assert page.evaluate('document.documentElement.scrollWidth <= innerWidth')
        before = translated.bounding_box()['y']
        if mobile:
            translated.tap()
        else:
            translated.click()
        assert first.is_visible() and not find('#p3 .src').is_visible(), width
        assert button.get_attribute('aria-expanded') == 'true'
        assert abs(translated.bounding_box()['y'] - before) < 2, width
        assert first.bounding_box()['y'] > before + translated.bounding_box()['height']
        if width in (320, 390, 768, 1440):
            capture_page(page, folder / f'pairs-revealed-{width}.png')
        button.press('Enter')
        assert not first.is_visible()
        translated.evaluate("""p => {
            getSelection().selectAllChildren(p);
            p.click();
            getSelection().removeAllRanges();
        }""")
        assert not first.is_visible(), 'selecting text toggled its source'
        if width == 390:
            # A note may point back into a source paragraph. Simulate a
            # fragment requested by the address bar and a return link.
            first.evaluate("el => el.firstElementChild.id = 'source-note'")
            page.evaluate("location.hash = 'source-note'")
            page.wait_for_selector('#source-note:visible')
            button.press('Space')
            assert not first.is_visible()
            translated.evaluate("""p => {
                const link = document.createElement('a');
                link.href = '#source-note';
                link.textContent = '1';
                p.append(link);
                link.click();
            }""")
            assert first.is_visible()
            page.emulate_media(media='print')
            assert find('#p3 .src').is_visible() and not button.is_visible()
            assert first.bounding_box()['y'] < translated.bounding_box()['y']
            page.emulate_media(media='screen')
        choose('#tbParallel')
        assert first.is_visible() and find('#p3 .src').is_visible() and not button.count()
        page.close()
