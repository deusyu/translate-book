"""Check reading positions across layout changes and browser history."""

import merge_and_build as build


def check_chapter_position(browser, folder):
    # Opening the sidebar reflows several screens of text. The final
    # chapter itself cannot fill one screen.
    path = folder / 'positions.html'
    toc = [{'id': f'c{n}', 'text': f'Chapter {n}', 'level': 1} for n in range(1, 5)]
    rows = []
    for n, chapter in enumerate(toc, 1):
        rows.append(f'<div class="pair" id="c{n}"><div class="src"><h1>Partie {n}</h1></div>'
                    f'<div class="tgt"><h1>{chapter["text"]}</h1></div></div>')
        for k in range(0 if n == 4 else 12):
            text = 'A few words on a line of the paragraph. ' * 5
            rows.append(f'<div class="pair" id="r{n}-{k}"><div class="src"><p>{text}</p></div>'
                        f'<div class="tgt"><p>{text}</p></div></div>')
    assert build.apply_template_to_html(''.join(rows), None, path, 'Positions', build.get_lang_config('en'),
                                        toc_html=build.generate_simple_toc_html(toc),
                                        template_text=build.bilingual_template())

    def open_book(book, width):
        page = browser.new_page(offline=True, reduced_motion='reduce', viewport={'width': width, 'height': 844})
        page.set_default_timeout(3500)
        page.goto(book.as_uri())
        return page

    def choose(page, selector):
        if not page.locator('#tocSidebar.active').count():
            page.locator('#tocToggle').click()
        page.locator('#tocSidebar ' + selector).click()

    for width in (390, 1440):
        page = open_book(path, width)
        choose(page, 'a[href="#c2"]')
        page.wait_for_function("""() => {
            const target = document.querySelector('#c2:target');
            return target && Math.abs(target.getBoundingClientRect().top -
                   parseFloat(getComputedStyle(target).scrollMarginTop)) < 1;
        }""")
        before = page.locator('#c2').bounding_box()['y']
        choose(page, '.tb-one')
        assert page.locator('#c2').is_visible() and page.locator('a[aria-current]').get_attribute('href') == '#c2'
        assert abs(page.locator('#c2').bounding_box()['y'] - before) < 2
        choose(page, 'a[href="#c4"]')
        page.wait_for_selector('#c4')
        choose(page, '.tb-all')
        assert page.locator('#c4').bounding_box()['y'] > 0
        choose(page, '.tb-one')
        assert page.locator('#c4').is_visible() and not page.locator('#c3').is_visible()
        page.close()

    # With normal motion preferences a long native scroll can still be in
    # progress when the reader immediately selects the second menu button.
    for target in ('c3', 'c2'):
        page = open_book(path, 1100)
        page.emulate_media(reduced_motion='no-preference')
        if target == 'c2':
            page.evaluate("scrollTo({top: document.documentElement.scrollHeight, behavior: 'instant'})")
        choose(page, f'a[href="#{target}"]')
        choose(page, '.tb-one')
        heading = page.locator(f'#{target}:target')
        assert heading.is_visible() and 0 <= heading.bounding_box()['y'] < page.viewport_size['height']
        page.close()

    page = open_book(path, 1100)
    page.evaluate('scrollTo(0, document.documentElement.scrollHeight)')
    row = page.evaluate("""() => [...document.querySelectorAll('.pair')].find(
        el => el.getBoundingClientRect().bottom > 1).id""")
    assert row.startswith('r3-')
    before = page.locator('#' + row).bounding_box()['y']
    page.locator('#tocToggle').click()
    assert abs(page.locator('#' + row).bounding_box()['y'] - before) < 2
    choose(page, '.tb-one')
    assert page.locator('#c3').is_visible()
    # Removing Chapter 4 can shorten the page more than the bottom
    # navigation adds. In that case the same row must remain in view
    # at the closest reachable scroll position.
    assert page.locator('#' + row).evaluate("""(el, before) => {
        const box = el.getBoundingClientRect();
        const remaining = document.documentElement.scrollHeight - innerHeight - scrollY;
        return box.top < innerHeight && box.bottom > 0 &&
               (Math.abs(box.top - before) < 2 || (box.top > before && remaining < 2));
    }""", before)
    page.close()

    # Start without a URL fragment, then switch modes in the middle of
    # chapter 2 of the Pandoc sample built by check_chapters.
    for filename in ('book.html', 'book_bilingual.html'):
        page = open_book(folder / 'chapters' / filename, 390)
        page.locator('main h3').last.evaluate('h => scrollTo(0, h.getBoundingClientRect().top + 120)')
        choose(page, '.tb-one')
        y = page.evaluate('scrollY')
        assert y > 0 and not page.evaluate('location.hash')
        page.locator('.tb-next').first.click()
        page.wait_for_selector('.tb-next:visible', state='detached')
        page.go_back()
        page.wait_for_selector('main h3:visible')
        assert abs(page.evaluate('scrollY') - y) < 2
        page.go_forward()
        page.wait_for_selector('.tb-next:visible', state='detached')
        assert page.evaluate('scrollY') == 0
        page.close()

    page = open_book(path, 390)
    page.evaluate('scrollTo(0, 1300)')
    page.reload()
    assert page.evaluate('scrollY') == 1300
    choose(page, 'a[href="#c2"]')
    page.wait_for_function('scrollY > 1500')
    page.go_back()
    page.wait_for_function('scrollY === 1300')
    page.close()
