"""One portable HTML reader. Large books use the standard relative images/ export."""
import base64
import json
import unicodedata
from html import escape
from pathlib import Path

from comic_layout import balloon_outlines, layout
from design_tokens import expand_tokens
from merge_and_build import _CHINESE_SERIF_FALLBACKS, _is_traditional_chinese, get_lang_config

ASSETS = Path(__file__).parent


def _tracking(text):
    # A filename or mixed line need not use the target language. Extra
    # spacing can break joins, so opt in only for known non-joining letters.
    safe = ('LATIN ', 'CJK ', 'IDEOGRAPHIC ', 'HIRAGANA ', 'KATAKANA', 'HANGUL ')
    for char in unicodedata.normalize('NFKC', text):
        if char.isalpha() and not unicodedata.name(char, '').startswith(safe):
            return ''
    return ' data-tracking'


def _panel(item, data, target, inline):
    page = item['dialogue']
    entries = page['entries']
    plans = layout(data, entries, target)
    outlines = balloon_outlines(data, entries)
    src = item['file']
    if inline:
        fmt = Path(src).suffix[1:].replace('jpg', 'jpeg')
        src = f'data:image/{fmt};base64,' + base64.b64encode(data).decode('ascii')
    rows = []
    for i, entry in enumerate(entries):
        vertical = entry['vertical'] and target.lower().split('-')[0] in ('ja', 'zh', 'ko')
        attrs = escape(json.dumps(dict(boxes=entry['boxes'], plan=plans.get(i),
                                       outline=outlines.get(i), vertical=vertical)))
        # Kana in the source disambiguates Mincho glyphs for a bilingual row.
        language = ''
        if any('ぁ' <= c <= 'ヿ' for c in entry['source']):
            language = ' lang="ja"' + _tracking(entry['source'])
        rows.append(f'<li data-location="{attrs}"><bdi class="source" dir="auto"{language}>'
                    f'{escape(entry["source"])}</bdi>'
                    f'<bdi class="translated" dir="auto"{_tracking(entry["translation"])}>'
                    f'{escape(entry["translation"])}</bdi></li>')
    unreadable = ''.join(f'<li>{escape(s)}</li>' for s in page['unreadable'])
    missing = f'<aside><strong data-ui="unclear"></strong><ul>{unreadable}</ul></aside>' if unreadable else ''
    title = escape(page['title'])
    orientation = 'tall' if item['height'] > item['width'] else 'wide'
    return f'''<article class="{orientation}" data-name="{Path(item['file']).name}">
<h2{_tracking(page['title'])}>{title}</h2>
<div class="spread">
<div class="art">
<div class="viewport"><div class="sheet"><img alt="{title}"
 width="{item['width']}" height="{item['height']}" src="{src}">
<div class="ink" aria-hidden="true"></div></div></div>
</div>
<section class="dialogue">
<div class="caption">
<h3 class="sr-only" data-ui="pairs"></h3>
<span class="status" aria-live="polite"></span>
<div class="step" hidden>
<button class="prev" data-label="prev"><svg aria-hidden="true"><use href="#left"/></svg></button>
<span class="number"></span>
<button class="next" data-label="next"><svg aria-hidden="true"><use href="#right"/></svg></button>
</div></div>
<span class="announcement" aria-live="polite" aria-atomic="true"></span>
<ol>{''.join(rows)}</ol>{missing}
<p class="credit">{escape(page['credit'])}</p>
</section></div></article>'''


def render(title, target, pages, inline):
    def asset(name):
        return (ASSETS/name).read_text(encoding='utf-8')

    lang = get_lang_config(target)
    template = expand_tokens(asset('comic.html').replace('$styles$', asset('comic.css'))
                             .replace('$script$', asset('comic.js')))
    family = lang['font_family']
    tag = lang['lang_attr']
    primary = tag.split('-')[0].lower()
    region = {'ja': 'JP', 'ko': 'KR'}.get(primary)
    if primary == 'zh':
        script = 'Hant' if _is_traditional_chinese(tag) else 'Hans'
        family = _CHINESE_SERIF_FALLBACKS[script] + ', serif'
        region = 'TC' if script == 'Hant' else 'SC'
    # On Linux a system-ui fallback can give CJK a zero vertical advance
    # next to Latin text. Prefer one local font covering both scripts.
    vertical = 'system-ui, sans-serif'
    if region:
        vertical = f"'Noto Sans CJK {region}', 'Noto Sans {region}', {vertical}"
    template = template.replace('$lang$', tag).replace('$family$', family)
    template = template.replace('$vertical$', vertical)
    template = template.replace('$tracking$', _tracking(title))
    template = template.replace('$japanese$', get_lang_config('ja')['font_family'])
    # Insert book data last, once. Neither titles nor dialogue can expand
    # template markers, introduce markup, or become executable JavaScript.
    head, tail = template.split('$pages$')
    articles = [_panel(item, data, target, inline) for item, data in pages]
    return head.replace('$title$', escape(title)) + '\n'.join(articles) + tail
