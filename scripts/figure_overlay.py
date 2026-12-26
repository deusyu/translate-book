"""Optional, local layout for the two offline readers. No writes to book images."""
import base64
import hashlib
import json
from collections import Counter
from pathlib import Path

from design_tokens import expand_tokens
from figure_layout import MAX_BYTES, layout
from figure_text import (RENDERED_KINDS, _renderable, _sidecar_dir, escape_markdown, image_info,
                         load_sidecar, overlay_boxes, resolve_ref)

ASSETS = Path(__file__).parent
# file: readers cannot reliably download adjacent file: URLs. Keep a bounded
# copy of the original raster bytes for direct downloads in smaller books.
DOWNLOAD_BUDGET = 16 * 1024 * 1024
MARKER = '<script id="tb-figure-layout" type="application/json">'


class FigureOverlay:
    """Only preflight real, recognized labels, never arbitrary text from a book."""

    VISION_MARKER = '<meta name="tb-figure-locator" content="vision">'

    def __init__(self, temp_dir):
        self.root = Path(temp_dir)
        self.results = {}
        self.cache = {}
        self.sources = {}
        self.downloads = {}
        self.remaining = DOWNLOAD_BUDGET

    def register(self, ref, originals):
        fallback = {"regions": [], "reason": "unsafe"}
        if ref in self.results:
            if self.sources[ref] != tuple(originals):
                self.results[ref] = fallback
            return
        self.sources[ref] = tuple(originals)
        try:
            plan = self._locate(ref, originals) or fallback
        except (ValueError, OSError, UnicodeError) as exc:
            print(f"Figure layout unavailable for {ref!r}: {exc}")
            plan = fallback
        self.results[ref] = plan
        print(f"Figure layout {ref!r}: {plan['reason']} "
              f"({len(set(box[0] for box in plan['regions']))}/{len(originals)} labels located)")

    def _locate(self, ref, originals):
        relative = resolve_ref(self.root, ref)
        if relative is None:
            return None
        path = self.root / relative
        if not path.is_file() or path.stat().st_size > MAX_BYTES:
            return None
        data = path.read_bytes()
        digest = hashlib.sha256(data).hexdigest()
        sidecar, error = load_sidecar(_sidecar_dir(self.root) / (digest + '.json'))
        if error or sidecar['kind'] not in RENDERED_KINDS:
            return None
        labels = _renderable(sidecar['blocks'])
        if list(originals) != [escape_markdown(s) for s in labels]:
            return None
        if digest not in self.cache:
            fmt, width, height = image_info(data)
            boxes = overlay_boxes(sidecar, (width, height))
            result = layout(data, labels, boxes)
            if result['regions'] and tuple(result['size']) != (width, height):
                return None
            # A table row can represent several occurrences in the image.
            counts = Counter(' '.join(text.split()) for text in sidecar['blocks'])
            instances = Counter(box[0] for box in boxes)
            repeats = {i: max(counts[text], instances[i]) for i, text in enumerate(labels, 1)
                       if counts[text] > 1 or instances[i] > 1}
            self.cache[digest] = dict(result, kind=sidecar['kind'], repeats=repeats)
            if fmt in ('png', 'jpeg', 'webp', 'gif') and len(data) <= self.remaining:
                self.downloads[digest] = f'data:image/{fmt};base64,' + base64.b64encode(data).decode('ascii')
                self.cache[digest]['download'] = digest
                self.remaining -= len(data)
        return self.cache[digest]

    def template(self, text):
        if not self.results:
            return text
        css = expand_tokens((ASSETS / 'figure_overlay.css').read_text(encoding='utf-8'))
        script = (ASSETS / 'figure_overlay.js').read_text(encoding='utf-8')
        # Image references are URL encoded. Still keep both HTML and template
        # syntax out of the embedded JSON, including literal closing tags.
        data = json.dumps(self.results, separators=(',', ':')).replace('<', r'\u003c').replace('$', r'\u0024')
        text = text.replace('</head>', self.VISION_MARKER + '\n<style>\n' + css + '\n</style>\n</head>', 1)
        downloads = json.dumps(self.downloads, separators=(',', ':'))
        payload = (f'{MARKER}{data}</script>\n'
                   f'<script type="application/json" id="tb-originals">{downloads}</script>\n'
                   f'<script>\n{script}\n</script>\n</body>')
        return text.replace('</body>', payload, 1)
