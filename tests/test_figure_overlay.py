import process_guard  # noqa: F401  guard imports as well as the build
import contextlib
import hashlib
import io
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from compat import enter_context
from test_figure_text import png

import bilingual
import figure_overlay
import figure_text
import manifest
import merge_and_build as build


class FigureOverlayTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(enter_context(self, tempfile.TemporaryDirectory()))
        (self.root / 'images').mkdir()
        (self.root / 'figure_text').mkdir()
        (self.root / 'config.txt').write_text('input_lang=en\noutput_lang=zh\n', encoding='utf-8')
        self.preview = self.root / 'figure_preview.html'
        self.log = enter_context(self, contextlib.redirect_stdout(io.StringIO()))
        self.layout = enter_context(self, mock.patch.object(figure_overlay, 'layout', return_value={
            'size': [300, 200], 'reason': 'ok',
            'regions': [[1, 30, 40, 70, 24, 15, '#ffffff', '#000000']],
        }))
        self.formats = enter_context(self, mock.patch.object(build, 'generate_formats', return_value={}))
        self.overlay = figure_overlay.FigureOverlay(self.root)

    def image(self, name, labels=('Server',), salt=None):
        data = png(300, 200, salt=(name if salt is None else salt).encode())
        (self.root / 'images' / name).write_bytes(data)
        digest = hashlib.sha256(data).hexdigest()
        sidecar = self.root / 'figure_text' / (digest + '.json')
        sidecar.write_text(json.dumps(dict(version=1, kind='diagram', sha256=digest, blocks=labels)),
                           encoding='utf-8')
        return sidecar

    def chunk(self, number, name, source='Server', target='服务器'):
        path = 'images/' + name
        for prefix, label in [('', source), ('output_', target)]:
            body = (f'<!-- tb:{number:04d}.001 -->\n![Figure]({path})\n\n' +
                    '\n'.join(figure_text.render_block(path, [label])) + '\n')
            (self.root / f'{prefix}chunk{number:04d}.md').write_text(body, encoding='utf-8')

    def cli(self, *args, error=None):
        with mock.patch.object(sys, 'argv', ['merge_and_build.py', '--temp-dir', str(self.root), *args]):
            if error is None:
                build.main()
            else:
                with self.assertRaises(SystemExit) as raised:
                    build.main()
                self.assertEqual(raised.exception.code, error, self.log.getvalue())

    def test_unsafe_missing_or_linked_images_do_not_reach_layout(self):
        self.image('file.png')
        (self.root / 'images/link.png').symlink_to('file.png')
        for ref in ['https://site.example/a', 'images/%2E%2E/images/file.png', 'images/link.png',
                    'images/missing.png', str(self.root / 'images/file.png')]:
            with self.subTest(ref=ref):
                self.overlay.register(ref, ['Server'])
                self.assertEqual(self.overlay.results[ref]['regions'], [])
        with mock.patch.object(figure_overlay, 'MAX_BYTES', 1):
            self.overlay.register('images/file.png', ['Server'])
        self.layout.assert_not_called()

    def test_bad_sidecars_or_reordered_labels_do_not_reach_layout(self):
        self.image('a.png').write_text('{', encoding='utf-8')
        path = self.image('b.png')
        path.write_text(path.read_text().replace(path.stem, '0' * 64), encoding='utf-8')
        self.image('c.png').unlink()
        self.image('d.png', ['Server', 'Client'])
        link = self.image('e.png')
        link.rename(self.root / 'linked.json')
        link.symlink_to(self.root / 'linked.json')
        for name in 'abcde':
            ref = f'images/{name}.png'
            self.overlay.register(ref, ['Client', 'Server'] if name == 'd' else ['Server'])
            self.assertEqual(self.overlay.results[ref]['regions'], [])
        self.layout.assert_not_called()

    def test_identical_bytes_are_located_once_after_filtering_and_validating_the_labels(self):
        for name in ['a.png', 'b.png', 'c.png']:
            self.image(name, ['100%', 'X_1', 'X_1'], salt='same')
        for name in ['a.png', 'b.png', 'a.png']:
            self.overlay.register('images/' + name, [r'X\_1'])
        self.overlay.register('images/c.png', ['Y'])
        self.layout.assert_called_once_with((self.root / 'images/a.png').read_bytes(), ['X_1'], [])
        self.assertEqual(self.overlay.results['images/a.png'], self.overlay.results['images/b.png'])
        self.assertTrue(self.overlay.results['images/a.png']['regions'])
        self.assertFalse(self.overlay.results['images/c.png']['regions'])

    def test_repeated_image_with_conflicting_labels_cannot_reuse_a_stale_layout(self):
        self.image('a.png')
        for labels in [['Server'], ['Other'], ['Server']]:
            self.overlay.register('images/a.png', labels)
        self.assertFalse(self.overlay.results['images/a.png']['regions'])

    def test_wrong_raster_dimensions_fall_back_to_the_table(self):
        self.image('a.png')
        self.layout.return_value['size'] = [200, 300]
        self.overlay.register('images/a.png', ['Server'])
        self.assertFalse(self.overlay.results['images/a.png']['regions'])

    def test_pillow_unavailable_still_produces_an_intact_preview(self):
        self.image('a.png')
        self.chunk(1, 'a.png')
        self.layout.return_value = {'size': [300, 200], 'regions': [], 'reason': 'unavailable'}
        self.cli('--figure-preview')
        page = self.preview.read_text(encoding='utf-8')
        data = page.split(figure_overlay.MARKER, 1)[1].split('</script>', 1)[0]
        self.assertEqual(json.loads(data)['images/a.png']['reason'], 'unavailable')
        self.assertIn('src="images/a.png"', page)
        self.assertIn('>Server</td>', page)
        self.assertIn('>服务器</td>', page)

    def test_visual_coordinates_reach_preview_and_are_mapped_to_rendered_labels(self):
        path = self.image('a.png', ['100', 'Server', 'Server'])
        self.chunk(1, 'a.png')
        sidecar = json.loads(path.read_text())
        sidecar['boxes'] = [[3, 30, 40, 100, 60, 15], [2, -1, 5, 30, 22, 12]]
        path.write_text(json.dumps(sidecar), encoding='utf-8')
        self.cli('--figure-preview')
        self.assertEqual(self.layout.call_args.args[2], [[1, 30, 40, 100, 60, 15]])
        self.assertIn(self.overlay.VISION_MARKER, self.preview.read_text(encoding='utf-8'))
        payload = self.preview.read_text().split(figure_overlay.MARKER, 1)[1].split('</script>', 1)[0]
        self.assertEqual(json.loads(payload)['images/a.png']['repeats'], {'1': 2})

    def test_embedded_layout_cannot_close_the_json_script_or_substitute_template_fields(self):
        ref = 'images/</script><script>$title$</script>'
        self.overlay.register(ref, ['Server'])
        page = self.overlay.template('<head></head><body></body>')
        data = page.split(figure_overlay.MARKER, 1)[1].split('</script>', 1)[0]
        self.assertNotIn('$title$', data)
        self.assertIn(ref, json.loads(data))

    def test_preview_stops_at_three_distinct_figures_and_ignores_preserved_chapters(self):
        for n, name in enumerate(['cover', 'one', 'copy', 'two', 'three', 'four'], 1):
            label = 'one' if name == 'copy' else name
            self.image(name + '.png', [label], salt=label)
            self.chunk(n, name + '.png', label, f'译文 {n}')
        manifest.create_manifest(str(self.root), sorted(p.name for p in self.root.glob('chunk*.md')),
                                 self.root / 'input.md', preservation={
                                     'version': 1, 'categories': ['cover'],
                                     'chunks': {'chunk0001': {'category': 'cover', 'reason': 'test'}}})
        self.cli('--figure-preview')
        self.assertEqual([call.args[1] for call in self.layout.call_args_list], [['one'], ['two'], ['three']])
        page = self.preview.read_text(encoding='utf-8')
        self.assertEqual(page.count('<figure>'), 3)
        for n, name in [(2, 'one'), (4, 'two'), (5, 'three')]:
            self.assertIn(f'src="images/{name}.png"', page)
            self.assertIn(f'>{name}</td><td lang="zh-CN" dir="auto">译文 {n}</td>', page)
        self.assertFalse((self.root / 'output.md').exists())
        self.assertFalse((self.root / 'book.html').exists())
        self.formats.assert_not_called()

    def test_preview_refuses_unpaired_rows_before_running_layout(self):
        self.image('a.png')
        self.chunk(1, 'a.png')
        (self.root / 'output_chunk0001.md').write_text('Translation without labels.', encoding='utf-8')
        self.cli('--figure-preview', error=1)
        self.assertFalse(self.preview.exists())
        self.layout.assert_not_called()

    def test_preview_record_controls_replacement_and_deletion(self):
        self.image('a.png')
        self.chunk(1, 'a.png')
        self.cli('--figure-preview')
        self.cli('--figure-preview', '--title', 'New title')
        self.assertIn('New title', self.preview.read_text(encoding='utf-8'))
        self.assertEqual(build._read_outputs_record(self.root)[self.preview.name],
                         {'size': self.preview.stat().st_size,
                          'sha256': hashlib.sha256(self.preview.read_bytes()).hexdigest()})
        self.cli('--delete-outputs')
        self.assertFalse(self.preview.exists())
        self.assertTrue((self.root / 'images/a.png').exists())
        for recorded in [False, True]:
            if recorded:
                self.preview.unlink()
                self.cli('--figure-preview')
            self.preview.write_bytes(b'personal file')
            self.cli('--figure-preview', error=1)
            self.cli('--delete-outputs', error=1)
            self.assertEqual(self.preview.read_bytes(), b'personal file')

    def test_export_alias_cannot_take_the_preview_name(self):
        self.cli('--figure-preview', '--export-name', 'Figure_Preview', error=1)
        self.assertIn('figure_preview.html', self.log.getvalue())

    def test_cached_reader_from_a_different_mode_is_not_silently_reused(self):
        (self.root / 'output.md').write_text('Body', encoding='utf-8')
        cached = self.root / 'book.html'
        doc = self.root / 'book_doc.html'
        doc.write_text('<html><body>Text</body></html>', encoding='utf-8')
        os.utime(self.root / 'output.md', (1, 1))
        table = '<div class="figure-text"></div>'
        old_layout = table + figure_overlay.MARKER + '{}</script>'
        current = self.overlay.VISION_MARKER + old_layout
        for html, overlay in [(table, self.overlay), (old_layout, self.overlay), (current, None)]:
            with self.subTest(html=html):
                cached.write_text(html, encoding='utf-8')
                before = self.log.tell()
                self.assertFalse(build.convert_md_to_html(self.root, 'T', build.get_lang_config('zh'),
                                                          overlay=overlay))
                self.assertIn('--delete-outputs', self.log.getvalue()[before:])
                self.assertEqual(cached.read_text(encoding='utf-8'), html)
        cached.write_text(current, encoding='utf-8')
        self.assertTrue(build.convert_md_to_html(self.root, 'T', build.get_lang_config('zh'),
                                                 overlay=self.overlay))
        self.layout.assert_not_called()

    @process_guard.needs('pandoc')
    def test_only_the_two_interactive_readers_opt_in_and_they_share_one_lookup(self):
        self.image('a.png')
        self.chunk(1, 'a.png')
        bilingual.save_record(self.root, ['chunk0001.md'])
        with process_guard.library_processes('pandoc'):
            for enabled in [False, True]:
                self.cli(*(['--figure-overlay'] if enabled else []))
                for name in ['book.html', 'book_bilingual.html', 'book_doc.html']:
                    text = (self.root / name).read_text(encoding='utf-8')
                    self.assertIn('>Server</td>', text)
                    self.assertIn('>服务器</td>', text)
                    self.assertEqual(figure_overlay.MARKER in text, enabled and name != 'book_doc.html', name)
                self.assertEqual(self.layout.call_count, int(enabled))
                self.cli('--delete-outputs')


if __name__ == '__main__':
    unittest.main()
