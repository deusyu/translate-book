"""Check visual label positions against the original raster without modifying it.

Boxes use original pixels with exclusive right and bottom edges. Pillow is
needed only for inspecting the margins and colours around proposed labels.
"""
from collections import Counter
from io import BytesIO
from typing import NamedTuple

from figure_text import MAX_BLOCKS, MAX_BOXES

MAX_BYTES = 32 * 1024 * 1024


class _Box(NamedTuple):
    left: int
    top: int
    right: int
    bottom: int


def _raster(data):
    from PIL import Image

    # Decode only trusted *formats*, even when bytes come from a renamed file.
    try:
        return Image.open(BytesIO(data), formats=['PNG', 'JPEG', 'GIF', 'WEBP'])
    except Image.DecompressionBombError as exc:
        raise ValueError('excessive image dimensions') from exc


def _read_pixels(image):
    pixels = image.load()
    if image.mode == 'P':
        palette = image.getpalette()
        if not palette or 'transparency' in image.info:
            raise ValueError('unsupported palette')
        colors = list(zip(palette[::3], palette[1::3], palette[2::3]))
        return lambda x, y: colors[pixels[x, y]]
    if image.mode == 'L':
        return lambda x, y: (pixels[x, y],) * 3
    if image.mode == 'RGB':
        return lambda x, y: pixels[x, y]
    if image.mode != 'RGBA':
        raise ValueError('unsupported pixel format')

    def on_paper(x, y):
        r, g, b, a = pixels[x, y]
        # A fully transparent background shows the white page. Sample a
        # partially covered shape at its own color, including the last
        # antialiased pixel of its edge.
        return (r, g, b) if a >= 128 else (255, 255, 255)
    return on_paper


def _region(index, box, em, pixel, size):
    """Require a closed, flat border around the ink, then grow only over empty space."""
    width, height = size
    left, top, right, bottom = box
    if not (0 < left < right < width and 0 < top < bottom < height):
        return None
    corners = [pixel(x, y) for y in (top-1, bottom) for x in (left-1, right)]
    bg = Counter(corners).most_common(1)[0][0]

    def contrast(x, y):
        return max(abs(a - b) for a, b in zip(pixel(x, y), bg))

    def clear(x, y):
        return contrast(x, y) <= 0.10 * 255

    # Boxes sometimes omit antialiasing at only one edge. Never
    # extend the overlay across a border line in search of blank space.
    for _ in range(3):
        if left <= 0 or top <= 0 or right >= width or bottom >= height:
            return None
        edges = (
            ([(left - 1, y) for y in range(top - 1, bottom + 1)], 1, 0),
            ([(x, top - 1) for x in range(left - 1, right + 1)], 0, 1),
            ([(right, y) for y in range(top - 1, bottom + 1)], -1, 0),
            ([(x, bottom) for x in range(left - 1, right + 1)], 0, -1),
        )
        grow = []
        for edge, dx, dy in edges:
            ink = [(x, y) for x, y in edge if not clear(x, y)]
            # A long stem at a word's edge can cover almost an entire
            # column. Only follow it if contrast increases toward the word.
            if len(ink) > len(edge) / 2:
                fades = sum(contrast(x, y) < contrast(x + dx, y + dy) for x, y in ink)
                if len(ink) == len(edge) or fades <= len(ink) / 2:
                    return None
            grow.append(bool(ink))
        if not any(grow):
            break
        left -= grow[0]
        top -= grow[1]
        right += grow[2]
        bottom += grow[3]
    else:
        return None
    # Very irregular textures should never be painted over, even inside a solid frame.
    stride = max(1, min(em // 6, (right-left) // 6))
    samples = [clear(x, y) for y in range(top, bottom, stride) for x in range(left, right, stride)]
    if not 0.32 <= sum(samples) / len(samples) <= 0.98:
        return None
    # A box may include extra vertical space. Measure the ink before sizing.
    while top < bottom and all(clear(x, top) for x in range(left, right)):
        top += 1
    while top < bottom and all(clear(x, bottom-1) for x in range(left, right)):
        bottom -= 1
    em = min(em, bottom - top)
    if em < 8:
        return None
    # Only grow over *uniform* colour. The tolerance for finding antialiased
    # ink is too generous here: a pale node may sit on a white background.
    def blank(x, y, distance):
        # Include the ink's soft edge and a small buffer for browser scaling.
        return contrast(x, y) <= (25 if distance < 2 else 4)

    for distance in range(em):
        if left > 0 and all(blank(left-1, y, distance) for y in range(top, bottom)):
            left -= 1
        if right < width and all(blank(right, y, distance) for y in range(top, bottom)):
            right += 1
    # Enough for two compact lines without a full extra line on either side.
    for distance in range(round(em * 0.62)):
        if top > 0 and all(blank(x, top-1, distance) for x in range(left, right)):
            top -= 1
        if bottom < height and all(blank(x, bottom, distance) for x in range(left, right)):
            bottom += 1
    fg = '#000000' if sum(c*w for c, w in zip(bg, (299, 587, 114))) >= 150000 else '#ffffff'
    return [index, left, top, right-left, bottom-top, min(round(em*1.2), bottom-top),
            '#%02x%02x%02x' % bg, fg]


def _overlap(first, second):
    return (first.left < second.right and second.left < first.right and
            first.top < second.bottom and second.top < first.bottom)


def _place(labels, boxes, size, pixel):
    regions = []
    used = []
    # Prefer a whole phrase to an overlapping word. Repeated labels can
    # still use the same translation at distinct locations.
    lengths = [len(''.join(label.split())) for label in labels]
    for index, left, top, right, bottom, em in sorted(
            boxes, key=lambda row: (-lengths[row[0] - 1], row[0], row[5])):
        if not (8 <= em <= 128 and right - left <= 2000 and em <= bottom - top <= 4 * em):
            continue
        box = _Box(left, top, right, bottom)
        if any(_overlap(box, other) for other in used):
            continue
        region = _region(index, box, em, pixel, size)
        if not region:
            continue
        _, x, y, w, h = region[:5]
        area = _Box(x, y, x + w, y + h)
        if not any(_overlap(area, other) for other in used):
            used.append(area)
            regions.append(region)
    return sorted(regions)


def layout(data: bytes, labels: list[str], boxes: list) -> dict:
    """Fit validated, one-based positions returned by figure_text.overlay_boxes."""
    result = {'size': [0, 0], 'regions': [], 'reason': 'unsafe'}
    if len(data) > MAX_BYTES or not 0 < len(labels) <= MAX_BLOCKS or len(boxes) > MAX_BOXES:
        return result
    if not boxes:
        result['reason'] = 'unmatched'
        return result
    try:
        with _raster(data) as image:
            w, h = image.size
            result['size'] = [w, h]
            if (w * h > 16_000_000 or max(w, h) > 10000 or image.getexif().get(274, 1) != 1
                    or getattr(image, 'is_animated', False)):
                return result
            regions = _place(labels, boxes, image.size, _read_pixels(image))
            matched = {r[0] for r in regions}
            result.update(regions=regions, reason=('unmatched' if not regions else
                                                   'ok' if len(matched) == len(labels) else 'partial'))
    except ImportError:
        result['reason'] = 'unavailable'
    except (OSError, ValueError, IndexError, SyntaxError, OverflowError):
        pass
    return result
