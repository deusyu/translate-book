"""Check title and dialogue spacing independently of the target language."""
from io import BytesIO

from PIL import Image, ImageDraw

import comic_reader


def check_comic_titles(browser, folder, capture):
    image = Image.new('L', (480, 100), 'white')
    ImageDraw.Draw(image).text((240, 50), 'Hello!', anchor='mm', fill='black')
    data = BytesIO()
    image.save(data, 'PNG')

    def panel(title):
        entry = dict(source='Hello!', translation=title, vertical=False, keep=False, boxes=[], bubble=False)
        dialogue = dict(title=title, entries=[entry], unreadable=[], credit='')
        return dict(file='hello.png', width=480, height=100, dialogue=dialogue), data.getvalue()

    def check(node, text, tracked):
        assert node.text_content() == text
        spacing, inset = node.evaluate("""el => {
            const s = getComputedStyle(el);
            return [s.letterSpacing, s.paddingInlineStart];
        }""")
        if tracked:
            assert spacing != 'normal', text
        else:
            assert (spacing, inset) == ('normal', '0px'), (text, spacing, inset)

    page = browser.new_page(offline=True, viewport={'width': 1000, 'height': 600})
    plain = browser.new_page(offline=True, java_script_enabled=False)
    for lang, title, other, tracked in [('en', 'السلام عليكم', 'Café 23', False),
                                        ('hi', 'नमस्कार दुनिया', '第23話', False),
                                        ('ja', 'Vol. 1 · السلام', '東京タワー', False),
                                        ('ar', '안녕하세요', 'مَرْحَبًا', True)]:
        path = folder / f'comic-title-{lang}.html'
        html = comic_reader.render(title, lang, [panel(other), panel(title)], True)
        path.write_text(html, encoding='utf-8')
        page.goto(path.as_uri())
        plain.goto(path.as_uri())
        for i, (text, spaced) in enumerate(((other, not tracked), (title, tracked))):
            if i:
                page.locator('#forward').click()
            check(page.locator('h1'), title, tracked)
            check(page.locator('.translated:visible'), text, spaced)
            check(plain.locator('h2').nth(i), text, spaced)
        if lang in ('en', 'hi'):
            capture(page, path.with_suffix('.png'))
    page.close()
    plain.close()
