import process_guard  # noqa: F401  first, so it guards every process the tests below start
import sys
import unittest
from pathlib import Path
from unittest import mock

SCRIPT_DIR = Path(__file__).resolve().parents[1] / "scripts"
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

import figure_layout as layout  # noqa: E402


WHITE = (255, 255, 255)
BLACK = (0, 0, 0)


def pixel(x, y):
    # Repeating, high-contrast strokes against a flat background.
    if 20 <= y < 30 or 34 <= y < 44:
        if (20 <= x < 55 or 90 <= x < 125) and x % 3 == 0:
            return BLACK
    return WHITE


FIRST = [1, 20, 20, 55, 30, 10]
SECOND = [1, 90, 20, 125, 30, 10]


def place(read):
    return layout._place(['File'], [FIRST], (160, 80), read)


class RegionTests(unittest.TestCase):
    def test_growing_the_label_stops_at_the_edge_of_a_pale_node(self):
        def node(x, y):
            if 15 <= x < 60 and 15 <= y < 35:
                return (240, 240, 240) if pixel(x, y) == WHITE else BLACK
            return WHITE
        region, = place(node)
        self.assertGreaterEqual(region[1], 15)
        self.assertLessEqual(region[1] + region[3], 60)

    def test_two_separate_lines_do_not_lose_the_second_to_unused_padding(self):
        def sample(x, y):
            return pixel(x, y - 23 if y >= 40 else y)
        boxes = layout._place(['One', 'Two'], [FIRST, [2, 20, 43, 55, 53, 10]], (160, 80), sample)
        self.assertEqual([b[0] for b in boxes], [1, 2])

    def test_grown_regions_do_not_collide(self):
        boxes = [FIRST, [2, 20, 34, 55, 44, 10]]
        regions = layout._place(['One', 'Two'], boxes, (160, 80), pixel)
        self.assertEqual([r[0] for r in regions], [1])

    def test_skip_blank_or_nonuniform_regions(self):
        self.assertEqual(place(lambda x, y: WHITE), [])
        self.assertEqual(place(lambda x, y: BLACK if (x+y) % 2 else WHITE), [])

    def test_no_growth_across_lines_and_dark_background_gets_light_text(self):
        def dark(x, y):
            return WHITE if x == 58 or pixel(x, y) == BLACK else BLACK
        region, = place(dark)
        self.assertLessEqual(region[1] + region[3], 58)
        self.assertEqual(region[6:], ['#000000', '#ffffff'])

    def test_capture_antialiased_stem_but_reject_nearby_solid_divider(self):
        def stem(x, y):
            if 20 <= y < 30 and x in (19, 20):
                return (160, 160, 160) if x == 19 else BLACK
            return pixel(x, y)

        region, = place(stem)
        self.assertLessEqual(region[1], 19)
        self.assertEqual(place(lambda x, y: BLACK if x == 19 else stem(x, y)), [])

    def test_transparent_pixels_and_palette_readback(self):
        image = mock.Mock(mode='RGBA')
        image.load.return_value = {(0, 0): (0, 0, 0, 0), (1, 0): (15, 30, 45, 255)}
        sample = layout._read_pixels(image)
        self.assertEqual(sample(0, 0), WHITE)
        self.assertEqual(sample(1, 0), (15, 30, 45))
        image = mock.Mock(mode='P', info={})
        image.load.return_value = {(0, 0): 1}
        image.getpalette.return_value = [0, 0, 0, 3, 4, 5]
        self.assertEqual(layout._read_pixels(image)(0, 0), (3, 4, 5))
        image.info = {'transparency': 1}
        with self.assertRaises(ValueError):
            layout._read_pixels(image)


class LayoutTests(unittest.TestCase):
    def setUp(self):
        image = mock.MagicMock()
        image.__enter__.return_value = image
        image.size = (160, 80)
        image.getexif.return_value = {}
        image.is_animated = False
        self.image = image
        for name, value in (('_raster', image), ('_read_pixels', pixel)):
            patch = mock.patch.object(layout, name, return_value=value)
            patch.start()
            self.addCleanup(patch.stop)

    def test_no_positions_do_not_require_pillow(self):
        result = layout.layout(b'data', ['File'], [])
        self.assertEqual(result['reason'], 'unmatched')
        layout._raster.assert_not_called()

    def test_unavailable_and_invalid_raster_fall_back_locally(self):
        for error, reason in [(ImportError(), 'unavailable'), (ValueError(), 'unsafe'), (OSError(), 'unsafe')]:
            layout._raster.side_effect = error
            result = layout.layout(b'data', ['Name'], [FIRST])
            self.assertEqual(result['regions'], [])
            self.assertEqual(result['reason'], reason)

    def test_rejected_positions_leave_the_label_in_the_table(self):
        for box in ([1, 0, 20, 55, 30, 10], [1, 60, 20, 70, 30, 10], [1, 20, 20, 55, 30, 7]):
            result = layout.layout(b'data', ['File'], [box])
            self.assertEqual(result['regions'], [])
            self.assertEqual(result['reason'], 'unmatched')

    def test_same_label_can_appear_at_distinct_locations_once_each(self):
        result = layout.layout(b'data', ['File'], [FIRST, FIRST, SECOND])
        self.assertEqual([r[0] for r in result['regions']], [1, 1])
        self.assertEqual(result['reason'], 'ok')

    def test_whole_phrase_takes_precedence_over_overlapping_word(self):
        result = layout.layout(b'data', ['File', 'Open file'], [FIRST, [2, *FIRST[1:]]])
        self.assertEqual([r[0] for r in result['regions']], [2])
        self.assertEqual(result['reason'], 'partial')

    def test_visual_indices_disambiguate_similar_labels(self):
        boxes = [[2, *FIRST[1:]], SECOND]
        first, second = layout.layout(b'data', ['File', 'FILE'], boxes)['regions']
        self.assertGreater(first[1], second[1])

    def test_reject_oversized_rotated_and_animated_images_before_sampling(self):
        self.image.size = (4096, 4096)
        self.assertEqual(layout.layout(b'data', ['Name'], [FIRST])['reason'], 'unsafe')
        self.image.size = (100, 100)
        self.image.getexif.return_value = {274: 6}
        self.assertEqual(layout.layout(b'data', ['Name'], [FIRST])['reason'], 'unsafe')
        self.image.getexif.return_value = {}
        self.image.is_animated = True
        self.assertEqual(layout.layout(b'data', ['Name'], [FIRST])['reason'], 'unsafe')
        layout._read_pixels.assert_not_called()


if __name__ == '__main__':
    unittest.main()
