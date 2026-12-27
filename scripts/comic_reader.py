"""One portable HTML reader. Large books use the standard relative images/ export."""
import base64
import json
from html import escape
from pathlib import Path

from comic_layout import layout
from design_tokens import expand_tokens
from merge_and_build import get_lang_config

ASSETS = Path(__file__).parent


def _panel(item, data, target, inline):
    page = item['dialogue']
    entries = page['entries']
    plans = layout(data, entries, target)
    src = item['file']
    if inline:
        fmt = Path(src).suffix[1:].replace('jpg', 'jpeg')
        src = f'data:image/{fmt};base64,' + base64.b64encode(data).decode('ascii')
    rows = []
    for i, entry in enumerate(entries):
        attrs = escape(json.dumps(dict(boxes=entry['boxes'], plan=plans.get(i))))
        rows.append(f'<li data-location="{attrs}"><bdi class="source" dir="auto">'
                    f'{escape(entry["source"])}</bdi><bdi class="translated" dir="auto">'
                    f'{escape(entry["translation"])}</bdi></li>')
    unreadable = ''.join(f'<li>{escape(s)}</li>' for s in page['unreadable'])
    missing = f'<aside><strong data-ui="unclear"></strong><ul>{unreadable}</ul></aside>' if unreadable else ''
    title = escape(page['title'])
    return f'''<article>
<h2>{title}</h2>
<div class="spread">
<div class="art">
<div class="viewport"><div class="sheet"><img alt="{title}" loading="lazy"
 width="{item['width']}" height="{item['height']}" src="{src}">
<div class="ink" aria-hidden="true"></div><div class="markers" aria-hidden="true"></div></div></div>
<div class="tools"><span class="status" aria-live="polite"></span>
<button class="zoom" data-ui="zoom"></button><a class="save" data-name="{Path(item['file']).name}" data-ui="save"></a></div>
</div>
<section class="dialogue">
<div class="line" hidden><div class="step"><button class="prev" data-ui="prev"></button>
<span class="number"></span><button class="next" data-ui="next"></button></div>
<div class="active" aria-live="polite" aria-atomic="true"></div></div>
<div class="caption"><h3 data-ui="pairs"></h3><span class="hint" data-ui="hint"></span></div>
<ol>{''.join(rows)}</ol>{missing}
<p class="credit">{escape(page['credit'])}</p>
</section></div></article>'''


def render(title, target, pages, inline):
    def asset(name):
        return (ASSETS/name).read_text(encoding='utf-8')

    lang = get_lang_config(target)
    template = expand_tokens(asset('comic.html').replace('$styles$', asset('comic.css'))
                             .replace('$script$', asset('comic.js')))
    template = template.replace('$lang$', lang['lang_attr']).replace('$family$', lang['font_family'])
    # Insert book data last, once. Neither titles nor dialogue can expand
    # template markers, introduce markup, or become executable JavaScript.
    head, tail = template.split('$pages$')
    articles = [_panel(item, data, target, inline) for item, data in pages]
    return head.replace('$title$', escape(title)) + '\n'.join(articles) + tail
