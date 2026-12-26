"""Check chapter navigation with a long localized contents label."""

from pathlib import Path

import merge_and_build as build
from design_tokens import TOKENS


def check_chapter_layout(browser, folder):
    """Measure both rows on a middle chapter, with all three controls present."""
    dest = folder / 'chapters-fr.html'
    template = Path(build.SCRIPT_DIR, 'template.html')
    body = ''.join(f'<h1>Chapitre {n}</h1><p>Une page du livre.</p>' for n in (1, 2, 3))
    assert build.apply_template_to_html(body, template, dest, 'Lecture', build.get_lang_config('fr'))
    assert build.insert_toc_with_regex(dest)
    page = browser.new_page(offline=True, reduced_motion='reduce')
    page.set_default_timeout(3500)
    page.goto(dest.as_uri())
    page.locator('main .tb-one').click()
    page.locator('.tb-next').first.click()
    page.wait_for_function("document.querySelector('.tb-count').textContent === '2 / 3'")
    assert 'Table des matières' in page.locator('.tb-contents').first.text_content()
    for width in (320, 390, 480, 481, 768, 769, 1099, 1100, 1440):
        page.set_viewport_size({'width': width, 'height': 844})
        for scale in (100, 200):
            page.evaluate("size => document.documentElement.style.fontSize = size", f'{scale}%')
            if width in (320, 481) and scale == 200:
                page.screenshot(path=folder / f'chapter-fr-{width}-large.png', animations='disabled')
            errors = page.evaluate("""touch => {
                const errors = [];
                if (document.documentElement.scrollWidth > innerWidth) errors.push('page overflows');
                const controls = document.querySelectorAll('.tb-turn > *');
                if (controls.length !== 6) errors.push('missing controls');
                for (const control of controls) {
                    const box = control.getBoundingClientRect();
                    if (box.width < touch || box.height < touch || box.left < 0 || box.right > innerWidth)
                        errors.push([control.className, box.width, box.height]);
                    if (control.scrollWidth > control.clientWidth + 1)
                        errors.push(control.className + ' overflows');
                    if (control.matches('button')) continue;
                    const label = [...control.children].find(span => span.clientWidth && span.clientHeight);
                    if (!label || (label.matches('.tb-short') && label.scrollWidth > label.clientWidth + 1))
                        errors.push(control.className + ' has no readable label');
                }
                return errors;
            }""", int(TOKENS['touch'].removesuffix('px')))
            assert not errors, (width, scale, errors)
    page.close()
