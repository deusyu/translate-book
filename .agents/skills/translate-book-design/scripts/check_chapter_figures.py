"""Check figures added after the chapter reader has indexed the book."""

import json
import shutil

import convert
import figure_text
import merge_and_build as build
from figure_overlay import FigureOverlay


def check_chapter_figures(browser, folder):
    dest = folder / 'chapter-figures'
    for name in ('images', 'figure_text'):
        shutil.copytree(folder / 'overlay' / name, dest / name)
    # Use one of the two measured labels to exercise the partial-layout warning.
    sidecar, = (dest / 'figure_text').glob('*.json')
    plan = json.loads(sidecar.read_text(encoding='utf-8'))
    plan['boxes'] = plan['boxes'][:1]
    sidecar.write_text(json.dumps(plan), encoding='utf-8')
    md = dest / 'input.md'
    md.write_text('# Chapter 1\n\n![Labels](images/sample.png)\n\nFigure 1. Sample labels\n\n'
                  '# Chapter 2\n\nA chapter without figures.\n', encoding='utf-8')
    convert._do_split_and_manifest(str(dest), str(md), 100000, bilingual=True)
    assert figure_text.inject(str(dest))['blocks'] == 1
    for chunk in dest.glob('chunk*.md'):
        translated = chunk.read_text(encoding='utf-8').replace('- Source', '- 来源').replace('- Result', '- 结果')
        (dest / ('output_' + chunk.name)).write_text(translated, encoding='utf-8')
    (dest / 'config.txt').write_text('input_lang=en\noutput_lang=zh\n', encoding='utf-8')
    cfg, overlay = build.get_lang_config('zh'), FigureOverlay(dest)
    assert build.merge_markdown_files(dest)
    assert build.convert_md_to_html(dest, '图内试译', cfg, overlay=overlay) and build.add_toc(dest)
    assert build.build_bilingual_page(dest, '图内试译', cfg, source_lang='en', overlay=overlay)[0] == build.FORMAT_OK

    for book in ('book', 'book_bilingual'):
        for width in (390, 1440):
            page = browser.new_page(offline=True, reduced_motion='reduce', viewport={'width': width, 'height': 844})
            page.set_default_timeout(3500)
            page.goto((dest / (book + '.html')).as_uri())
            find = page.locator
            find('main .tb-one').click()
            assert find('.tb-warning:visible').count() == 1
            find('.tb-translated').click()
            assert find('.tb-words span:visible').count() == 1
            page.screenshot(path=folder / f'{book}-{width}-chapter-figure.png', animations='disabled')
            find('.tb-next').first.click()
            for reload in (False, True):
                if reload:
                    page.reload()
                page.wait_for_selector('.tb-next:visible', state='detached')
                assert find('main .tb-count').first.text_content() == '2 / 2'
                assert not find('main img:visible, .tb-controls:visible, .tb-warning:visible, .tb-view:visible').count(), (
                    book, width, reload, 'figure controls leaked into the next chapter')
            find('.tb-prev').first.click()
            find('.tb-translated').click()
            assert find('.tb-warning:visible').count() == 1
            assert find('.tb-words span:visible').count() == 1
            find('.tb-original').click()
            assert not find('.tb-words').is_visible()
            find('main .tb-all').click()
            assert find('.tb-controls:visible').count() == 1
            page.close()
