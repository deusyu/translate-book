"""Exercise chapter destinations and keyboard navigation in the offline readers."""

from pathlib import Path

import merge_and_build as build


def check_chapter_links(browser, folder):
    path = folder / 'volumes.html'
    paragraphs = '<p>A paragraph long enough to separate the two destinations.</p>' * 24
    body = f"""
        <h1 id="preface">Preface</h1>{paragraphs}
        <h1 id="part-one">Part I</h1><p id="intro">About this part.</p>
        <h2 id="one">Chapter 1</h2><p><a href="#two">See Chapter 2</a></p>{paragraphs}
        <h1 id="part-two">Part II</h1>{paragraphs}
        <h2 id="two">Chapter 2</h2>{paragraphs}
        <h2 id="50%">Chapter 3</h2><p>The end.</p>
    """
    lang = build.get_lang_config('en')
    assert build.apply_template_to_html(body, Path(build.SCRIPT_DIR, 'template.html'), path, 'Parts', lang)
    assert build.insert_toc_with_regex(path)
    page = browser.new_page(offline=True, reduced_motion='reduce', viewport={'width': 390, 'height': 844})
    page.set_default_timeout(3500)
    page.goto(path.as_uri())
    find = page.locator
    find('main .tb-one').press('Enter')
    assert find('#preface').is_visible() and not find('#part-one:visible,#intro:visible').count()
    find('.tb-next').last.press('Enter')
    page.wait_for_selector('#one')
    assert find('#part-one').is_visible() and find('#intro').is_visible()
    assert not find('#preface:visible,#part-two:visible').count()
    page.keyboard.press('Tab')
    assert find('.tb-turn').first.locator(':focus').count(), 'Tab skipped to the end of Chapter 1'

    def check_buttons(state):
        controls = find('#tocToggle,.tb-contents')
        assert find('#tocSidebar').is_visible() == (state == 'true')
        assert controls.count() == 3
        for button in controls.all():
            assert button.get_attribute('aria-controls') == 'tocSidebar'
            assert button.get_attribute('aria-expanded') == state

    check_buttons('false')
    for button in find('.tb-contents').all():
        button.press('Enter')
        check_buttons('true')
        page.keyboard.press('Escape')
        check_buttons('false')
        assert button.evaluate('el => document.activeElement === el')

    # Links land on the named heading. Turning the page includes the part introduction.
    for origin in ('main p', '#tocSidebar'):
        if origin == '#tocSidebar':
            find('#tocToggle').click()
        find(f'{origin} a[href="#two"]').click()
        page.wait_for_selector('#two')
        assert find('#two').evaluate("""heading => {
            const box = heading.getBoundingClientRect();
            return box.top >= -1 && box.bottom <= innerHeight;
        }"""), origin
        find('.tb-prev').first.click()
        page.wait_for_selector('#one')
    find('.tb-next').last.press('Enter')
    page.wait_for_selector('#two')
    assert find('#part-two').is_visible()
    assert find('#part-two').evaluate('h => h.getBoundingClientRect().bottom <= innerHeight && !scrollY')
    assert find('#two').evaluate('h => h.getBoundingClientRect().top > innerHeight')
    find('.tb-next').last.press('Enter')
    page.wait_for_selector('main [id="50%"]')
    page.close()
    _check_long_outline(browser, folder)


def _check_long_outline(browser, folder):
    """Back should bring the current chapter into view inside the open sidebar."""
    path = folder / 'many-chapters.html'
    lang = build.get_lang_config('en')
    chapters = range(1, 51)
    toc = [{'id': f'p{n}', 'text': f'Chapter {n}', 'level': 1} for n in chapters]
    rows = ''.join(f'<div class="pair" id="p{n}"><div class="src" lang="fr"><h1>Chapitre {n}</h1></div>'
                   f'<div class="tgt" lang="en"><h1>Chapter {n}</h1></div></div>' for n in chapters)
    assert build.apply_template_to_html(rows, None, path, 'Parallel edition', lang,
                                        toc_html=build.generate_simple_toc_html(toc),
                                        template_text=build.bilingual_template())
    page = browser.new_page(offline=True, reduced_motion='reduce', viewport={'width': 1200, 'height': 500})
    page.set_default_timeout(3500)
    page.goto(path.as_uri())
    page.locator('main .tb-one').click()
    page.locator('#tocToggle').click()
    page.locator('#tocSidebar a[href="#p40"]').click()
    page.wait_for_selector('#p40')
    page.mouse.move(0, 0)
    assert not page.locator('#p1').is_visible()
    assert page.locator('#tocSidebar.active').evaluate('panel => panel.scrollTop > 0')
    page.go_back()
    page.wait_for_selector('#p1')
    assert page.locator('#tocSidebar.active a[aria-current][href="#p1"]').evaluate("""link => {
        const panel = link.closest('#tocSidebar').getBoundingClientRect();
        const box = link.getBoundingClientRect();
        return box.top >= panel.top && box.bottom <= panel.bottom;
    }""")
    page.screenshot(path=folder / 'chapter-back-1200.png', animations='disabled')
    page.close()
