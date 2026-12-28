"""Find a clear margin around model-located comic text. Never change source pixels."""
from collections import Counter
from statistics import median

from figure_layout import _raster, _read_pixels


def _union(boxes):
    return (min(b[0] for b in boxes), min(b[1] for b in boxes),
            max(b[2] for b in boxes), max(b[3] for b in boxes))


def _overlap(a, b):
    return a[0] < b[2] and a[1] < b[3] and b[0] < a[2] and b[1] < a[3]


def _connected(ink, seeds, stride):
    """Consume the connected strokes touched by seeds (8 neighbours)."""
    found = set()
    todo = list(seeds)
    offsets = (-1, 1, -stride, stride, 1-stride, -1-stride, 1+stride, stride-1)
    while todo:
        v = todo.pop()
        if v in ink:
            ink.remove(v)
            found.add(v)
            todo.extend(v + delta for delta in offsets if v + delta in ink)
    return found


def _reach(clear, seeds, stride):
    """Collect the clear pixels connected to seeds (4 neighbours)."""
    found = set()
    todo = list(seeds)
    while todo:
        v = todo.pop()
        if v in clear and v not in found:
            found.add(v)
            todo.extend((v-1, v+1, v-stride, v+stride))
    return found


def _encloses(stroke, box, em, stride):
    """Whether a stroke is a balloon outline that closes around the text."""
    l, t, r, b = box
    xs = [v % stride for v in stroke]
    left, right, top, bottom = min(xs), max(xs), min(stroke)//stride, max(stroke)//stride
    # Glyphs such as 口 are closed too, but no larger than their type size.
    if (max(right-left, bottom-top) <= 1.25*em
            or right-left < .8*(r-l) or bottom-top < .8*(b-t)):
        return False
    clear = {y*stride+x for y in range(top-1, bottom+2) for x in range(left-1, right+2)} - stroke
    around = _reach(clear, [(top-1)*stride+left-1], stride)
    return len(clear) - len(around) > .5*(r-l)*(b-t)


def _glyph_on_outline(outline, letters, boxes, em, ink, window, stride):
    """Find glyphs that touch the balloon outline and would stay uncovered.

    One side of an outline faces out of the balloon. A glyph attached to it
    has the balloon's paper on both sides, across or down. Ignore lines that
    only enter an empty corner of a box, away from the other letters.
    """
    # A final glyph can be separated by a space or merge flush with the
    # border (e.g. 一). Check the middle of each column or row all the way
    # to its ends, even where there is no paper between glyph and border.
    for l, t, r, b, size in boxes:
        dx, dy = ((r-l)/4, 0) if r-l < b-t else (0, (b-t)/4)
        if sum(l+dx <= v % stride+.5 < r-dx and t+dy <= v // stride+.5 < b-dy
               for v in outline) > size/4:
            return True

    cell, inset, limit = max(1, em//2), em*.1, em*em*.025
    near = {(v % stride // cell, v // stride // cell) for v in letters}
    strokes = []
    for v in outline:
        y, x = divmod(v, stride)
        if (any(l+inset <= x < r-inset and t+inset <= y < b-inset for l, t, r, b, _ in boxes)
                and any((x//cell+i, y//cell+j) in near for i in (-1, 0, 1) for j in (-1, 0, 1))):
            strokes.append(v)
    if len(strokes) <= limit:
        return False
    x0, y0, x1, y1 = window
    clear = {y*stride+x for y in range(y0, y1) for x in range(x0, x1)} - ink
    paper = _reach(clear, letters, stride)

    def between(v, step):
        a = z = v
        while a in outline:
            a -= step
        while z in outline:
            z += step
        return a in paper and z in paper

    return sum(between(v, 1) or between(v, stride) for v in strokes) > limit


def _margin(box, em, pixel, size, bubble, boxes):
    """Separate the letters from the balloon outline in a bounded patch.

    A rectangular model box can cut through a letter or include the corners
    of a curved frame. Keep strokes connected to the exterior. Only cover
    isolated ink inside the proposal. Grow the typesetting area over paper.
    """
    l, t, r, b = box
    width, height = size
    pad = min(48, em)
    x0, y0, x1, y1 = max(0,l-pad), max(0,t-pad), min(width,r+pad), min(height,b+pad)
    if (min(r-l, b-t) < 5 or not 6 <= em <= 160
            or (x1-x0)*(y1-y0) > 512*1024 or max(r-l, b-t) > 4096):
        return None
    step = max(1, (r-l)//80, (b-t)//80)
    samples = [pixel(x,y) for y in range(t,b,step) for x in range(l,r,step)]
    paper, count = Counter(samples).most_common(1)[0]
    if max(paper)-min(paper) > 52 or 48 < min(paper) < 192 or count < .008 * len(samples):
        return None
    white = min(paper) >= 192
    # Allow for compression around the ink and slightly yellowed paper.
    tolerance = 33 if count > len(samples)*.20 else 56
    red, green, blue = paper
    stride = width+2
    ink, perimeter, seeds = set(), [], []
    for y in range(y0,y1):
        for x in range(x0,x1):
            cr, cg, cb = pixel(x,y)
            if max(abs(cr-red), abs(cg-green), abs(cb-blue)) <= tolerance:
                continue
            v = y*stride+x
            ink.add(v)
            if x in (x0,x1-1) or y in (y0,y1-1):
                perimeter.append(v)
            # One pixel beyond each exclusive edge catches detached dots
            # and scan speckles without extending the model's tap targets.
            if l-1 <= x <= r and t-1 <= y <= b:
                seeds.append(v)
    if not .012 <= len(seeds)/((r-l)*(b-t)) <= .65:
        return None
    outside = _connected(ink, perimeter, stride)
    letters = set()
    for seed in seeds:
        if seed not in ink:
            continue
        stroke = _connected(ink, [seed], stride)
        # Speech tails and gesture lines sometimes just enter the proposal,
        # and a small balloon can fit in it whole. They are neither glyphs
        # nor available space for translated words.
        inside = sum(l <= v % stride < r and t <= v // stride < b for v in stroke)
        if len(stroke) > 2 and (2*inside < len(stroke) or _encloses(stroke, box, em, stride)):
            outside.update(stroke)
        else:
            letters.update(stroke)
    if not letters or len(letters) < .65*len(seeds):
        return None
    # Never treat a frame crossing the dialogue as clean paper.
    ink.update(outside)
    if _glyph_on_outline(outside, letters, boxes, em, ink, (x0, y0, x1, y1), stride):
        return None
    left = min(v % stride for v in letters)
    right = max(v % stride for v in letters)+1
    top = min(letters)//stride
    bottom = max(letters)//stride+1
    if max(l-left, right-r, t-top, bottom-b) > .75*em:
        return None
    # Allowing a margin either side of a column avoids leaving half an
    # antialiased stroke, even when the last mark is far from the others.
    obstacles = [(v%stride, v//stride) for v in ink
                 if left <= v%stride < right and top <= v//stride < bottom]
    core = [left, top, right, bottom]
    patches = []
    if obstacles:
        # A speech bubble may narrow sharply at the corners. Reserve an
        # inner rectangle for the translation. Mask the original in short
        # bands following the line endings, leaving all frame pixels intact.
        mx, my = (left+right)/2, (top+bottom)/2
        for x,y in obstacles:
            if abs(x+.5-mx)/(right-left) + abs(y+.5-my)/(bottom-top) < .60:
                return None
        for y in range(max(top-2, y0), min(bottom+2, y1)):
            # Include the soft outer pixels of the glyphs above and below a
            # scanline. Never bridge any stroke belonging to the outline.
            xs = [x for x in range(left,right)
                  if any(v*stride+x in letters for v in range(y-2,y+3)) and y*stride+x not in ink]
            if not xs:
                continue
            a,z = xs[0],xs[-1]+1
            if any(y*stride+x in ink for x in range(a,z)):
                line = [x for x in xs if y*stride+x in letters]
                if not line:
                    continue
                a, z = line[0], line[-1]+1
                if any(y*stride+x in ink for x in range(a,z)):
                    return None
            for _ in range(2):
                if a>x0 and y*stride+a-1 not in ink:
                    a -= 1
                if z<x1 and y*stride+z not in ink:
                    z += 1
            if patches and patches[-1][3] == y and patches[-1][0]==a and patches[-1][2]==z:
                patches[-1][3] += 1
            else:
                patches.append([a,y,z,y+1])
        for x,y in sorted(obstacles, key=lambda point: abs(point[0]-mx)+abs(point[1]-my)):
            if left <= x < right and top <= y < bottom:
                if abs(x+.5-mx)/(right-left) >= abs(y+.5-my)/(bottom-top):
                    if x < mx:
                        left = x+1
                    else:
                        right = x
                elif y < my:
                    top = y+1
                else:
                    bottom = y
        if (right-left)*(bottom-top) < (r-l)*(b-t)*.38:
            return None
    else:
        for i in range(round(em*(.70 if bubble else .36))):
            if left>x0 and all(y*stride+left-1 not in ink for y in range(top,bottom)):
                left -= 1
            if right<x1 and all(y*stride+right not in ink for y in range(top,bottom)):
                right += 1
            if top>y0 and all((top-1)*stride+x not in ink for x in range(left,right)):
                top -= 1
            if bottom<y1 and all(bottom*stride+x not in ink for x in range(left,right)):
                bottom += 1
            if i == 1:
                core = [left, top, right, bottom]
    return [left, top, right, bottom], '#%02x%02x%02x' % paper, white, core, patches


def layout(data, entries, target):
    """Each entry is an utterance, even when multiple rows/columns share it."""
    candidates = {}
    with _raster(data) as raster:
        # Source dimensions, orientation, format and frame count were checked
        # on import. Pixel access also handles indexed scans and transparency.
        if raster.mode.startswith('I'):
            # Pillow clips 16-bit greys when converting. Read the high byte.
            image, deep = raster, raster.load()

            def pixel(x, y):
                return (deep[x, y] >> 8,) * 3
        else:
            image = raster if raster.mode in ('L', 'RGB', 'RGBA') else raster.convert('RGBA')
            pixel = _read_pixels(image)
        for i, entry in enumerate(entries):
            boxes = entry['boxes']
            if not boxes or entry['keep'] or entry['source'] == entry['translation']:
                continue
            box = _union(boxes)
            em = int(median(b[4] for b in boxes))
            # Distinct speech balloons must never become one big opaque patch.
            area = (box[2]-box[0]) * (box[3]-box[1])
            if area > 1.8 * sum((r-l)*(b-t) for l, t, r, b, _ in boxes):
                continue
            region = _margin(box, em, pixel, image.size, entry['bubble'], boxes)
            if region is None:
                continue
            rect, bg, white, core, patches = region
            adjacent = [other for j, peer in enumerate(entries) if i != j for other in peer['boxes']]
            if any(_overlap(core, other) for other in adjacent):
                continue
            if not patches and any(_overlap(rect, other) for other in adjacent):
                rect = core
            vertical = entry['vertical'] and target.lower().split('-')[0] in ('ja', 'zh', 'ko')
            candidates[i] = dict(rect=rect, core=core, em=em, bg=bg, light=white, vertical=vertical, patches=patches)
    crowded = {i for i, plan in candidates.items()
               if any(i != j and _overlap(plan['rect'], peer['rect']) for j, peer in candidates.items())}
    for i, plan in candidates.items():
        core = plan.pop('core')
        if i in crowded and not plan['patches']:
            plan['rect'] = core
    return {i: plan for i, plan in candidates.items()
            if not any(i != j and _overlap(plan['rect'], peer['rect'])
                       for j, peer in candidates.items())}


def _trace(mask, x, y):
    """Walk pixel edges clockwise, keeping the balloon's paper on the right."""
    start = x, y
    dx, dy = 1, 0
    pixels = mask.load()
    chain = []
    for _ in range(4 * (mask.width + mask.height)):
        chain.append((x, y))
        x, y = x + dx, y + dy
        # A path reaching our crop might be an open balloon or a panel.
        if not (0 < x < mask.width and 0 < y < mask.height):
            break
        a, b = x + (dx-dy)//2, y + (dx+dy)//2  # pixel ahead to the right
        if not pixels[a, b]:
            dx, dy = -dy, dx
        elif pixels[a+dy, b-dx]:
            dx, dy = dy, -dx
        if (x, y) == start and (dx, dy) == (1, 0):
            return chain
    return []


def _balloon(crop, origin, boxes, others, em):
    """Look above the text for a closed contour. Retry on a reduced mask
    to bridge small breaks in a scanned line. Never change the source."""
    from PIL import Image, ImageDraw

    x0, y0 = origin
    l, t, r, b = _union(boxes)
    for scale, cutoff in ((1, 215), (max(2, round(em/12)), 240)):
        mask = crop.reduce(scale).point(lambda v: 255 if v >= cutoff else 0)
        x = ((l+r)//2-x0)//scale
        top = min(mask.height-1, (t+em//4-y0)//scale)
        starts = [y for y in range(top, 0, -1)
                  if mask.getpixel((x, y)) and not mask.getpixel((x, y-1))]
        for y in starts[:6]:
            chain = _trace(mask, x, y)
            if not chain:
                continue
            # Exclude glyph holes, entire panels and paths following letters.
            xs, ys = zip(*chain)
            w, h = max(xs)-min(xs), max(ys)-min(ys)
            if (max(w, h)*scale <= 1.25*em or w*scale < .95*(r-l) or h*scale < .95*(b-t)
                    or w*h*scale*scale > 8*(r-l)*(b-t) or len(chain) > 2.8*(w+h)):
                continue
            # Only accept clockwise loops with a substantial paper interior.
            area2 = sum(px*qy - qx*py for (px, py), (qx, qy) in zip(chain, chain[1:]+chain[:1]))
            if area2 < w*h:
                continue
            shape = Image.new('L', mask.size)
            ImageDraw.Draw(shape).polygon(chain, fill=255)

            def inside(box):
                left, top, right, bottom, _ = box
                u = ((left+right)//2-x0)//scale
                v = ((top+bottom)//2-y0)//scale
                return 0 <= u < mask.width and 0 <= v < mask.height and shape.getpixel((u, v))

            if not all(map(inside, boxes)) or any(map(inside, others)):
                continue
            # A broken balloon can sit inside a closed panel. Probe from the
            # text towards the contour, excluding the contour itself. Ink on
            # two sides suggests an intervening outline, not a stray speck.
            ImageDraw.Draw(shape).polygon(chain, outline=0)

            def blocked(u, v, du, dv):
                while 0 <= u < mask.width and 0 <= v < mask.height and shape.getpixel((u, v)):
                    if not mask.getpixel((u, v)):
                        return True
                    u, v = u+du, v+dv
                return False

            mid = ((t+b)//2-y0)//scale
            if sum((blocked((l-x0)//scale-1, mid, -1, 0),
                    blocked((r-x0+scale-1)//scale, mid, 1, 0),
                    blocked(x, (t-y0)//scale-1, 0, -1),
                    blocked(x, (b-y0+scale-1)//scale, 0, 1))) >= 2:
                continue
            # Average short arcs to smooth stair-steps and bound the HTML size.
            step = max(2, (len(chain)+127)//128)
            path = []
            for n in range(0, len(chain), step):
                xx, yy = zip(*chain[n:n+step])
                path.append([x0 + round(scale*sum(xx)/len(xx)), y0 + round(scale*sum(yy)/len(yy))])
            return path


def balloon_outlines(data, entries):
    """Optional tap targets indexed by utterance, in original image pixels."""
    outlines = {}
    budget = 12*1024*1024
    if not any(e['bubble'] and e['boxes'] for e in entries):
        return outlines
    with _raster(data) as raster:
        if raster.mode not in ('L', 'RGB') or 'transparency' in raster.info:
            return outlines
        for i, entry in enumerate(entries):
            boxes = entry['boxes']
            if not entry['bubble'] or not boxes:
                continue
            em = int(median(q[4] for q in boxes))
            l, t, r, b = _union(boxes)
            pad = 4*em
            x0, y0 = max(0, l-pad), max(0, t-pad)
            x1, y1 = min(raster.width, r+pad), min(raster.height, b+pad)
            size = (x1-x0)*(y1-y0)
            if (not 6 <= em <= 160 or max(x1-x0, y1-y0) > 2048
                    or size > min(budget, 2*1024*1024)):
                continue
            budget -= size
            others = [q for j, peer in enumerate(entries) if i != j for q in peer['boxes']]
            crop = raster.crop((x0, y0, x1, y1)).convert('L')
            path = _balloon(crop, (x0, y0), boxes, others, em)
            if path:
                outlines[i] = path
    return outlines
