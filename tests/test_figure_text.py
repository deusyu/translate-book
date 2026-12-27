import process_guard  # noqa: F401  first, so it guards every process the tests below start
import contextlib
import hashlib
import html
import io
import json
import os
import re
import struct
import sys
import tempfile
import unittest
import zlib
from pathlib import Path
from unittest import mock


SCRIPT_DIR = Path(__file__).resolve().parents[1] / "scripts"
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

import figure_text  # noqa: E402
from manifest import create_manifest, file_hash, load_manifest  # noqa: E402


def png(width, height, salt=b""):
    """A valid PNG; salt after IEND changes the hash but not the image."""
    raw = b"".join(b"\x00" + b"\xff" * (width * 3) for _ in range(height))

    def chunk(kind, data):
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))

    ihdr = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", ihdr) + chunk(b"IDAT", zlib.compress(raw))
            + chunk(b"IEND", b"") + salt)


def sha256(data):
    return hashlib.sha256(data).hexdigest()


SVG = (
    '<?xml version="1.0"?><svg xmlns="http://www.w3.org/2000/svg">'
    '<text x="0" y="10">Load</text>'
    '<text y="20"><tspan x="0" y="20">Web</tspan><tspan x="0" y="32">server</tspan></text>'
    '<text>42</text></svg>'
)


class ImageInfoTests(unittest.TestCase):
    def test_png(self):
        self.assertEqual(figure_text.image_info(png(400, 300)), ("png", 400, 300))

    def test_gif(self):
        data = b"GIF89a" + struct.pack("<HH", 120, 80) + b"\x00" * 8
        self.assertEqual(figure_text.image_info(data), ("gif", 120, 80))

    def test_jpeg_reads_size_from_the_frame_header(self):
        app0 = b"\xff\xe0" + struct.pack(">H", 16) + b"JFIF\x00" + b"\x00" * 9
        sof0 = b"\xff\xc0" + struct.pack(">HBHH", 17, 8, 90, 160) + b"\x00" * 10
        self.assertEqual(figure_text.image_info(b"\xff\xd8" + app0 + sof0), ("jpeg", 160, 90))

    def test_webp_extended(self):
        payload = b"VP8X" + struct.pack("<I", 10) + b"\x00" * 4 + (639).to_bytes(3, "little") + (479).to_bytes(3, "little")
        data = b"RIFF" + struct.pack("<I", len(payload) + 4) + b"WEBP" + payload
        self.assertEqual(figure_text.image_info(data), ("webp", 640, 480))

    def test_svg_with_byte_order_mark(self):
        self.assertEqual(figure_text.image_info(b"\xef\xbb\xbf" + SVG.encode()), ("svg", None, None))

    def test_unknown_format(self):
        self.assertEqual(figure_text.image_info(b"II*\x00 tiff"), (None, None, None))


class SvgTextTests(unittest.TestCase):
    def test_one_block_per_text_element_with_lines_joined(self):
        self.assertEqual(figure_text.svg_text_blocks(SVG.encode()), ["Load", "Web server", "42"])

    def test_kerning_runs_on_one_line_form_one_word(self):
        data = b'<svg xmlns="http://www.w3.org/2000/svg"><text><tspan x="0" y="0">W</tspan><tspan x="9" y="0">orld</tspan></text></svg>'
        self.assertEqual(figure_text.svg_text_blocks(data), ["World"])

    def test_dy_and_inkscape_lines_start_new_words(self):
        data = (
            b'<svg xmlns="http://www.w3.org/2000/svg" xmlns:sodipodi="http://sodipodi.sourceforge.net/DTD/sodipodi-0.dtd">'
            b'<text><tspan>Data</tspan><tspan x="0" dy="1.2em">store</tspan></text>'
            b'<text y="5"><tspan sodipodi:role="line" y="5">Message</tspan><tspan sodipodi:role="line" y="5">queue</tspan></text>'
            b'</svg>'
        )
        self.assertEqual(figure_text.svg_text_blocks(data), ["Data store", "Message queue"])

    def test_entity_declarations_and_broken_xml_yield_nothing(self):
        bomb = b'<?xml version="1.0"?><!DOCTYPE svg [<!ENTITY a "aaaa">]><svg><text>&a;</text></svg>'
        self.assertEqual(figure_text.svg_text_blocks(bomb), [])
        self.assertEqual(figure_text.svg_text_blocks(b"<svg><text>open"), [])


class EscapeTests(unittest.TestCase):
    CASES = [
        "Client *req* [1] <b> $5 and $10 x_1 a~b~ c^2^ `code`",
        "@doe99 says hi to john@example.com",
        "# not a heading",
        "1. Step one",
        "2023) a year",
        "(a) item",
        "iv. roman",
        "- dash",
        "+ plus",
        ": colon",
        "| pipe",
        "<tag> and [^1] and ![img](x.png)",
        "ends with a backslash \\",
    ]

    def test_escapes_inline_specials_and_leading_markers(self):
        self.assertEqual(figure_text.escape_markdown("a*b_c [d] <e> $f"), r"a\*b\_c \[d\] \<e\> \$f")
        self.assertEqual(figure_text.escape_markdown("# h"), r"\# h")
        self.assertEqual(figure_text.escape_markdown("1. Step"), r"1\. Step")
        self.assertEqual(figure_text.escape_markdown("(a) x"), r"\(a\) x")
        self.assertEqual(figure_text.escape_markdown("@cite me@home"), r"\@cite me@home")
        self.assertEqual(figure_text.escape_markdown("  two\n lines  "), "two lines")
        self.assertEqual(figure_text.escape_markdown("e.g. this"), "e.g. this")

    @process_guard.needs("pandoc")
    def test_pandoc_renders_every_item_literally(self):
        md = "\n".join(f"- {figure_text.escape_markdown(text)}" for text in self.CASES) + "\n"
        result = process_guard.run_tool(
            "pandoc", "--from", "markdown+smart+east_asian_line_breaks", "--to", "html5", "--wrap=none", input=md)
        self.assertEqual(result.returncode, 0, result.stderr)
        rendered = result.stdout
        items = [html.unescape(item) for item in re.findall(r"<li>(.*?)</li>", rendered, re.S)]
        self.assertEqual(items, self.CASES)


class SidecarTests(unittest.TestCase):
    SHA = "a" * 64

    def sidecar(self, **overrides):
        data = {"version": 1, "sha256": self.SHA, "kind": "diagram", "blocks": ["Client"]}
        data.update(overrides)
        return data

    def error(self, data, sha=SHA):
        return figure_text.check_sidecar(data, sha)[1]

    def test_valid(self):
        self.assertIsNone(self.error(self.sidecar()))
        self.assertIsNone(self.error(self.sidecar(kind="photo", blocks=[])))

    def test_overlay_boxes_map_the_raw_blocks_to_rendered_indices(self):
        sidecar = self.sidecar(blocks=["123", "Web  server", "Client", " Web\nserver "], boxes=[
            [1, 0, 0, 50, 20, 15], [2, 50, 0, 100, 20, 20],
            [3, 10, 20, 40, 50, 20], [4, 50, 20, 100, 50, 20], [2, 0, 50, 50, 80, 20],
        ])
        self.assertEqual(figure_text.overlay_boxes(sidecar, (100, 80)), [
            [1, 50, 0, 100, 20, 20], [2, 10, 20, 40, 50, 20],
            [1, 50, 20, 100, 50, 20], [1, 0, 50, 50, 80, 20],
        ])
        self.assertEqual(figure_text.overlay_boxes(dict(sidecar, kind="photo"), (100, 80)), [])

    def test_ignore_only_bad_boxes_without_losing_labels(self):
        good = [1, 10, 20, 120, 90, 15]
        bad = [None, "string", {}, False, [], good[:-1], good + [0]]
        for i, value in ((0, True), (0, 0), (0, 2), (1, -1), (2, -1), (3, 10), (3, 121),
                         (4, 20), (4, 91), (5, 0), (5, 71), (5, 15.0), (5, "15")):
            bad.append(good[:i] + [value] + good[i + 1:])
        sidecar = self.sidecar(boxes=bad + [good])
        self.assertIsNone(self.error(sidecar))
        self.assertEqual(figure_text.overlay_boxes(sidecar, (120, 90)), [good])
        self.assertEqual(figure_text.overlay_boxes(sidecar, (None, None)), [])
        for boxes in (None, "string", {}, [good] * (figure_text.MAX_BOXES + 1)):
            self.assertIsNone(self.error(self.sidecar(boxes=boxes)))
            self.assertEqual(figure_text.overlay_boxes(self.sidecar(boxes=boxes), (120, 90)), [])
        self.assertEqual(figure_text.overlay_boxes(self.sidecar(), (120, 90)), [])

    def test_rejects_schema_violations(self):
        self.assertIn("version", self.error(self.sidecar(version=2)))
        self.assertIn("version", self.error(self.sidecar(version=True)))
        self.assertIn("sha256", self.error(self.sidecar(sha256="b" * 64)))
        self.assertIn("kind", self.error(self.sidecar(kind="poster")))
        self.assertIn("list of strings", self.error(self.sidecar(blocks="Client")))
        self.assertIn("list of strings", self.error(self.sidecar(blocks=["ok", 3])))
        self.assertIn("file name", self.error(self.sidecar(sha256="x"), sha="x"))
        self.assertIn("object", self.error(["Client"]))
        for label in (" ", "\x00", "\ud800"):
            with self.subTest(label=label):
                self.assertIn("block 1", self.error(self.sidecar(blocks=[label])))

    def test_rejects_oversized_text(self):
        self.assertIn("at most", self.error(self.sidecar(blocks=["x"] * (figure_text.MAX_BLOCKS + 1))))
        self.assertIn("block 1", self.error(self.sidecar(blocks=["x" * (figure_text.MAX_BLOCK_CHARS + 1)])))
        many = ["x" * figure_text.MAX_BLOCK_CHARS] * (figure_text.MAX_TOTAL_CHARS // figure_text.MAX_BLOCK_CHARS + 1)
        self.assertIn("in total", self.error(self.sidecar(blocks=many)))

    def test_unreadable_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / f"{self.SHA}.json"
            path.write_text("{not json", encoding="utf-8")
            sidecar, error = figure_text.load_sidecar(path)
        self.assertIsNone(sidecar)
        self.assertIn("cannot read JSON", error)


class FigureBlockTests(unittest.TestCase):
    OPEN = '::: {.figure-text image="images/flow.png"}'
    SOURCE = OPEN + "\n- Client\n- Load \\*balancer\\*\n:::"
    OUTPUT = OPEN + "\n- 客户端\n- 负载均衡器\n:::"

    def test_ranges_keep_markdown_escapes_and_repeated_images(self):
        text = "Text\n\n" + self.SOURCE + "\n\n" + self.SOURCE + "\n"
        items = ["Client", r"Load \*balancer\*"]
        self.assertEqual(figure_text.figure_block_ranges(text),
                         [(2, 6, self.OPEN, items), (7, 11, self.OPEN, items)])
        self.assertEqual(figure_text.figure_blocks(text), [(self.OPEN, items)] * 2)
        self.assertIsNone(figure_text.figure_text_error(text, text.replace(self.SOURCE, self.OUTPUT)))

    def test_missing_extra_reordered_and_empty_labels_fail_validation(self):
        other = self.SOURCE.replace('flow.png', 'other.png')
        for output, message in (
                (self.OUTPUT.replace("- 客户端\n", ""), "expected 2 items, found 1"),
                (self.OUTPUT.replace("- 客户端", "- 客户端\n- 服务器"), "expected 2 items, found 3"),
                (self.OUTPUT.replace("- 客户端", "-  \t"), "nonempty"),
                (self.OUTPUT.replace("- 客户端", "客户端"), "nonempty"),
                (self.OUTPUT.replace("- 客户端", "1. 客户端"), "nonempty"),
                (self.OUTPUT + "\n\n" + self.OUTPUT, "extra   opening lines"),
                (self.OUTPUT[:-3], "without a closing"),
                ("", "missing opening lines")):
            with self.subTest(output=output):
                self.assertIn(message, figure_text.figure_text_error(self.SOURCE, output))
        self.assertIn("out of order", figure_text.figure_text_error(
            self.SOURCE + "\n\n" + other, other + "\n\n" + self.OUTPUT))

    def test_code_and_raw_html_are_untouched(self):
        for example in ("~~~markdown\n" + self.SOURCE + "\n~~~",
                        "    " + self.SOURCE.replace("\n", "\n    "),
                        "<pre>\n" + self.SOURCE + "\n</pre>", "<!--\n" + self.SOURCE + "\n-->"):
            with self.subTest(example=example):
                text = example + "\n\n" + self.SOURCE + "\n"
                self.assertEqual(figure_text.figure_blocks(text), figure_text.figure_blocks(self.SOURCE))
                self.assertEqual(figure_text.without_figure_blocks(text), example + "\n")
                self.assertEqual(figure_text.inject_text(text, lambda ref: None), (example + "\n", 0))
                self.assertIsNone(figure_text.figure_text_error(example, ""))


class WorkspaceMixin:
    FLOW = png(400, 300)
    PHOTO = png(300, 200, salt=b"photo")

    CHUNK1 = (
        "# Chapter 1\n\nIntro text.\n\n"
        "![Figure 1.1: Request flow](images/flow.png)\n\n"
        "Figure 1.1 How a request flows.\n\n"
        "More text.\n\n"
        "![](images/icon.png) inline icon\n\n"
        "```markdown\n![example](images/in-code.png)\n```\n"
    )
    CHUNK2 = (
        "![Photo](images/photo.png)\n\n"
        "![Architecture](images/arch.svg)\n\n"
        "<img src=\"images/copy%20of%20flow.png\" alt=\"Same figure\">\n\n"
        "![Remote](https://example.com/x.png) ![Gone](images/missing.png)\n\n"
        "End.\n"
    )

    def make_workspace(self, tmp):
        temp_dir = Path(tmp)
        images = temp_dir / "images"
        images.mkdir()
        (images / "flow.png").write_bytes(self.FLOW)
        (images / "copy of flow.png").write_bytes(self.FLOW)
        (images / "icon.png").write_bytes(png(16, 16))
        (images / "photo.png").write_bytes(self.PHOTO)
        (images / "arch.svg").write_text(SVG, encoding="utf-8")
        (temp_dir / "chunk0001.md").write_text(self.CHUNK1, encoding="utf-8")
        (temp_dir / "chunk0002.md").write_text(self.CHUNK2, encoding="utf-8")
        (temp_dir / "input.md").write_text(self.CHUNK1 + "\n" + self.CHUNK2, encoding="utf-8")
        with contextlib.redirect_stdout(io.StringIO()):
            create_manifest(str(temp_dir), ["chunk0001.md", "chunk0002.md"], str(temp_dir / "input.md"))
        return temp_dir

    def write_sidecar(self, temp_dir, data, kind="diagram", blocks=("Client", "Load balancer")):
        digest = sha256(data)
        folder = temp_dir / figure_text.SIDECAR_DIR
        folder.mkdir(exist_ok=True)
        path = folder / f"{digest}.json"
        path.write_text(json.dumps({"version": 1, "sha256": digest, "kind": kind, "blocks": list(blocks)}),
                        encoding="utf-8")
        return path

    def snapshot(self, temp_dir):
        return {str(p.relative_to(temp_dir)): p.read_bytes() for p in sorted(temp_dir.rglob("*")) if p.is_file()}


class PlanTests(WorkspaceMixin, unittest.TestCase):
    def test_inline_code_and_hidden_references_do_not_request_vision(self):
        text = ('`![](example.png)` <!-- ![](hidden.png) --> ![](shown.png)\n'
                '`<img src="code.png">` <script>![](script.png)</script>')
        self.assertEqual(list(figure_text._image_lines(text.split("\n"))), [(0, ["shown.png"])])

    def test_queue_excludes_external_unsafe_and_unlisted_images(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = self.make_workspace(tmp)
            (root / "other.png").write_bytes(self.PHOTO)
            (root / "images" / "linked.png").symlink_to("photo.png")
            (root / "images" / "linked").symlink_to(".")
            refs = ("other.png", "images/../other.png", "images/%2e%2e/other.png",
                    "images/%00photo.png", "images/linked.png", "images/linked/photo.png",
                    "%2Fimages/photo.png", "file:images/photo.png", "//example.com/a.png")
            (root / "chunk0001.md").write_text(" ".join(f"![]({ref})" for ref in refs), encoding="utf-8")
            (root / "chunk0002.md").write_text("![](./images/flow.png)", encoding="utf-8")
            (root / "chunk0003.md").write_text("![](images/photo.png)", encoding="utf-8")
            result = figure_text.plan(tmp)
            self.assertEqual([q["paths"] for q in result["queue"]], [["images/flow.png"]])
            self.assertEqual([s["path"] for s in result["skipped"]], list(refs))
            self.write_sidecar(root, self.PHOTO)
            self.assertEqual(figure_text.inject(tmp)["updated_chunks"], [])

    def test_never_follow_links_for_reading_or_writing_sidecars(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = self.make_workspace(tmp)
            sidecar = self.write_sidecar(root, self.FLOW)
            other = sidecar.rename(root / "original.json")
            sidecar.symlink_to(other)
            with self.assertRaisesRegex(ValueError, "link"):
                figure_text.plan(tmp)
            self.assertIn("link", figure_text.validate(tmp)["invalid"][0]["error"])
            self.assertEqual(figure_text.inject(tmp)["blocks"], 1)  # Local SVG only.
            folder = sidecar.parent
            target = folder.rename(root / "other")
            folder.symlink_to(target)
            for operation in (figure_text.plan, figure_text.validate, figure_text.inject):
                with self.assertRaisesRegex(ValueError, "link"):
                    operation(tmp)

    def test_resume_warns_before_removing_blocks_with_a_missing_transcription(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = self.make_workspace(tmp)
            sidecar = self.write_sidecar(root, self.FLOW)
            figure_text.inject(tmp)
            self.assertEqual(figure_text.plan(tmp)["unresolved_blocks"], [])
            sidecar.unlink()
            result = figure_text.plan(tmp)
            self.assertEqual(result["unresolved_blocks"], [
                {"path": "images/flow.png", "chunks": ["chunk0001.md"]},
                {"path": "images/copy of flow.png", "chunks": ["chunk0002.md"]}])
            self.write_sidecar(root, self.FLOW)
            (root / "images" / "arch.svg").unlink()
            self.assertEqual(figure_text.plan(tmp)["unresolved_blocks"],
                             [{"path": "images/arch.svg", "chunks": ["chunk0002.md"]}])

    def test_image_tags_in_labels_are_not_images_on_resume(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = self.make_workspace(tmp)
            chunk = root / "chunk0001.md"
            real_image = "![Screenshot](images/flow.png)"
            original = f"{real_image}\n\nEnd.\n"
            chunk.write_text(original, encoding="utf-8")
            create_manifest(tmp, [chunk.name], root / "input.md")
            self.write_sidecar(root, self.FLOW, kind="screenshot", blocks=[
                '<img src="images/photo.png">', '<img src="images/flow.png">', '<img src="https://example.org/">'])
            figure_text.inject(tmp)
            injected = chunk.read_text(encoding="utf-8")
            self.assertIn(r'\<img src="images/photo.png"\>', injected)
            self.assertEqual(figure_text.without_figure_blocks(injected), original)
            result = figure_text.plan(tmp)
            self.assertEqual(result["counts"], {"queue": 0, "done": 1, "svg": 0, "skipped": 0})
            self.assertEqual(result["unresolved_blocks"], [])
            extra = self.write_sidecar(root, self.PHOTO)
            self.assertEqual(figure_text.validate(tmp)["unused"], [f"figure_text/{extra.name}"])
            self.assertEqual(figure_text.inject(tmp)["updated_chunks"], [])

            # A literal label mentioning the same path cannot keep an orphan
            # block alive once the actual image reference has disappeared.
            chunk.write_text(injected.replace(real_image, "Gone."), encoding="utf-8")
            result = figure_text.plan(tmp)
            self.assertFalse(any(result["counts"].values()))
            self.assertEqual(result["unresolved_blocks"], [{"path": "images/flow.png", "chunks": [chunk.name]}])

    def test_indented_images_in_list_items_are_not_code(self):
        for item in ("a.  Item", "(1) Item", "- Item\n\n  > example", "1. Item\nwrapped", "- a\n    - b\nwrapped",
                     "[^1]: Note\nwrapped"):
            with self.subTest(item=item):
                lines = f"{item}\n\n    ![](diagram.svg)".splitlines()
                self.assertEqual(list(figure_text._image_lines(lines)), [(len(lines) - 1, ["diagram.svg"])])

    def test_an_image_between_tildes_that_pandoc_reads_as_text_is_not_code(self):
        for above in ("~~~ Part One ~~~", "Prose.\n~~~", "> Quote.\n~~~", "[^1]: Note\n~~~"):
            with self.subTest(above=above):
                lines = f"{above}\n![](diagram.svg)\n~~~~~~~~".split("\n")
                self.assertEqual([refs for _, refs in figure_text._image_lines(lines)], [["diagram.svg"]])

    def test_an_example_under_a_link_definition_of_several_lines_is_code(self):
        for above in ('[home]: https://example.org\n  "Homepage"', "[home]:\n  https://example.org"):
            with self.subTest(above=above):
                lines = f"{above}\n~~~markdown\n![](diagram.svg)\n~~~".split("\n")
                self.assertEqual(list(figure_text._image_lines(lines)), [])

    def test_images_in_raw_html_count_only_if_the_page_shows_them(self):
        for text, refs in (
                ("<!--\n```markdown\n![](a.svg)\n```\n-->", []), ("<pre>\n```markdown\n![](a.svg)\n```\n</pre>", []),
                ("Text.\n<!--\n\n![](a.svg)\n<img src=\"b.svg\">\n-->", []), ("<script>\n'<img src=\"a.svg\">'\n</script>", []),
                ("<pre>\n<img src=\"a.svg\">\n\ntext ![](b.svg)\n</pre>", ["a.svg"]),
                ("![](a.svg) <!-- ![](b.svg)\n\nmore -->\ntext", ["a.svg"]),
                ("<!-- ![](a.svg)\n![](b.svg) --> ![](c.svg)", ["c.svg"]),
                ("![](a.svg)\n<!-- a\n\nb -->", ["a.svg"])):
            with self.subTest(text=text):
                found = [ref for _, line_refs in figure_text._image_lines(text.split("\n")) for ref in line_refs]
                self.assertEqual(found, refs)
                injected, count = figure_text.inject_text(f"{text}\n\nEnd.", lambda ref: ["::: note", ref, ":::"])
                self.assertEqual(count, len(refs))
                if refs:
                    self.assertEqual(injected, f"{text}\n\n::: note\n{refs[0]}\n:::\n\nEnd.")

    def test_a_chunk_that_starts_inside_a_list_item_keeps_its_images(self):
        rest = "    ![](a.svg)\n\n    ```md\n    ![](example.svg)\n    ```\n\n    ![](b.svg)\n\n- Next"
        for start in ("", "        - Sub-item\n\n", "wrapped line\n\n", "  - Sub-item\n\n  More.\n\n"):
            with self.subTest(start=start):
                lines = (start + rest).split("\n")
                refs = [ref for _, refs in figure_text._image_lines(lines) for ref in refs]
                self.assertEqual(refs, ["a.svg", "b.svg"])

    def test_svg_after_code_is_planned_and_injected_but_examples_are_ignored(self):
        for sample in (
            "```pip install demo``` installs the package.",
            '```{.python title="use `pip`"}\n![](example.svg)\n```',
            "````md\n```\n![](example.svg)\n````",
            '```md title="a.md"\n![](example.svg)\n```',
            "~~~\n    ~~~\n![](example.svg)\n~~~",
            "- Item\n\n  ```md\n  ![](example.svg)\n    ```",
        ):
            with self.subTest(sample=sample), tempfile.TemporaryDirectory() as tmp:
                (Path(tmp) / "diagram.svg").write_text(SVG, encoding="utf-8")
                chunk = Path(tmp) / "chunk0001.md"
                text = f"{sample}\n\n![](diagram.svg)\n"
                chunk.write_text(text, encoding="utf-8")
                plan = figure_text.plan(tmp)
                self.assertEqual(plan["skipped"], [])
                self.assertEqual([item["path"] for item in plan["svg"]], ["diagram.svg"])
                self.assertEqual(figure_text.inject(tmp)["blocks"], 1)
                injected = chunk.read_text(encoding="utf-8")
                self.assertIn(text + '\n::: {.figure-text image="diagram.svg"}\n- Load\n', injected)

    def test_preserved_figures_are_skipped_but_a_shared_image_still_works_in_the_body(self):
        with tempfile.TemporaryDirectory() as tmp:
            temp_dir = self.make_workspace(tmp)
            create_manifest(tmp, ["chunk0001.md", "chunk0002.md"], temp_dir / "input.md", preservation={
                "version": 1, "categories": ["cover"],
                "chunks": {"chunk0002": {"category": "cover", "reason": "test"}},
            })
            result = figure_text.plan(tmp)
            self.assertEqual(result["counts"], {"queue": 1, "done": 0, "svg": 0, "skipped": 1})
            self.assertEqual(result["queue"][0]["paths"], ["images/flow.png"])
            self.assertEqual(result["queue"][0]["chunks"], ["chunk0001.md"])
            self.write_sidecar(temp_dir, self.FLOW)
            photo = self.write_sidecar(temp_dir, self.PHOTO)
            [position] = figure_text.plan(tmp, overlay=True)["position_queue"]
            self.assertEqual(position["paths"], ["images/flow.png"])
            self.assertEqual(figure_text.validate(tmp)["unused"], [f"figure_text/{photo.name}"])
            manifest = load_manifest(tmp)
            self.assertEqual(figure_text.inject(tmp)["updated_chunks"], ["chunk0001.md"])
            self.assertEqual((temp_dir / "chunk0002.md").read_bytes(), self.CHUNK2.encode("utf-8"))
            updated = load_manifest(tmp)
            self.assertEqual(updated["chunks"][1], manifest["chunks"][1])
            self.assertEqual(updated["preservation"], manifest["preservation"])

    def test_sorts_images_by_what_they_still_need(self):
        with tempfile.TemporaryDirectory() as tmp:
            temp_dir = self.make_workspace(tmp)
            self.write_sidecar(temp_dir, self.PHOTO, kind="photo", blocks=())
            result = figure_text.plan(str(temp_dir))

        self.assertEqual(result["counts"], {"queue": 1, "done": 1, "svg": 1, "skipped": 3})
        [queued] = result["queue"]
        self.assertEqual(queued["sha256"], sha256(self.FLOW))
        self.assertEqual(queued["paths"], ["images/flow.png", "images/copy of flow.png"])
        self.assertEqual(queued["chunks"], ["chunk0001.md", "chunk0002.md"])
        self.assertEqual((queued["format"], queued["width"], queued["height"]), ("png", 400, 300))
        self.assertEqual(queued["sidecar"], f"figure_text/{sha256(self.FLOW)}.json")
        self.assertEqual(result["done"][0]["paths"], ["images/photo.png"])
        self.assertEqual(result["svg"], [{"path": "images/arch.svg", "chunks": ["chunk0002.md"], "blocks": 2}])
        reasons = {entry["path"]: entry["reason"] for entry in result["skipped"]}
        self.assertEqual(reasons, {
            "images/icon.png": "small",
            "images/missing.png": "missing",
            "https://example.com/x.png": "not_local",
        })

    def test_invalid_sidecar_keeps_the_image_queued(self):
        with tempfile.TemporaryDirectory() as tmp:
            temp_dir = self.make_workspace(tmp)
            self.write_sidecar(temp_dir, self.FLOW, kind="poster")
            queue = {entry["sha256"]: entry for entry in figure_text.plan(str(temp_dir))["queue"]}
        self.assertIn("kind must be one of", queue[sha256(self.FLOW)]["sidecar_error"])
        self.assertNotIn("sidecar_error", queue[sha256(self.PHOTO)])

    def test_writes_nothing(self):
        with tempfile.TemporaryDirectory() as tmp:
            temp_dir = self.make_workspace(tmp)
            before = self.snapshot(temp_dir)
            figure_text.plan(str(temp_dir))
            self.assertEqual(self.snapshot(temp_dir), before)

    def test_size_thresholds_are_adjustable(self):
        with tempfile.TemporaryDirectory() as tmp:
            temp_dir = self.make_workspace(tmp)
            result = figure_text.plan(str(temp_dir), min_side=10, min_area=100)
        self.assertEqual(result["counts"]["queue"], 3)


class InjectTests(WorkspaceMixin, unittest.TestCase):
    def inject(self, temp_dir):
        return figure_text.inject(str(temp_dir))

    def test_a_malformed_block_does_not_leave_the_book_half_injected(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = self.make_workspace(tmp)
            self.write_sidecar(root, self.FLOW)
            (root / "chunk0002.md").write_text(FigureBlockTests.SOURCE[:-3] + "\nProse.\n", encoding="utf-8")
            before = self.snapshot(root)
            with self.assertRaisesRegex(ValueError, "without a closing"):
                self.inject(root)
            self.assertEqual(self.snapshot(root), before)

    def test_inserts_text_after_the_caption_and_only_for_rendered_kinds(self):
        with tempfile.TemporaryDirectory() as tmp:
            temp_dir = self.make_workspace(tmp)
            self.write_sidecar(temp_dir, self.FLOW, blocks=["Client", "Load balancer", "Client", "200", "1. Send *it*"])
            self.write_sidecar(temp_dir, self.PHOTO, kind="photo", blocks=["Smile"])
            result = self.inject(temp_dir)
            chunk1 = (temp_dir / "chunk0001.md").read_text(encoding="utf-8")
            chunk2 = (temp_dir / "chunk0002.md").read_text(encoding="utf-8")

        self.assertEqual(result["blocks"], 3)
        self.assertEqual(result["updated_chunks"], ["chunk0001.md", "chunk0002.md"])
        self.assertIn(
            "Figure 1.1 How a request flows.\n\n"
            '::: {.figure-text image="images/flow.png"}\n'
            "- Client\n- Load balancer\n- 1\\. Send \\*it\\*\n:::\n\nMore text.",
            chunk1,
        )
        self.assertIn("![example](images/in-code.png)\n```\n", chunk1)
        self.assertNotIn("Smile", chunk2)
        self.assertIn(
            '![Architecture](images/arch.svg)\n\n::: {.figure-text image="images/arch.svg"}\n- Load\n- Web server\n:::\n',
            chunk2,
        )
        self.assertIn('::: {.figure-text image="images/copy%20of%20flow.png"}', chunk2)

    def test_is_idempotent_and_leaves_images_untouched(self):
        with tempfile.TemporaryDirectory() as tmp:
            temp_dir = self.make_workspace(tmp)
            self.write_sidecar(temp_dir, self.FLOW)
            images_before = {p.name: p.read_bytes() for p in (temp_dir / "images").iterdir()}
            self.inject(temp_dir)
            after_first = self.snapshot(temp_dir)
            second = self.inject(temp_dir)
            self.assertEqual(second["updated_chunks"], [])
            self.assertEqual(self.snapshot(temp_dir), after_first)
            self.assertEqual({p.name: p.read_bytes() for p in (temp_dir / "images").iterdir()}, images_before)

    def test_removing_the_sidecar_restores_the_chunk(self):
        with tempfile.TemporaryDirectory() as tmp:
            temp_dir = self.make_workspace(tmp)
            sidecar = self.write_sidecar(temp_dir, self.FLOW)
            self.inject(temp_dir)
            sidecar.unlink()
            (temp_dir / "images" / "arch.svg").write_text("<svg></svg>", encoding="utf-8")
            self.inject(temp_dir)
            self.assertEqual((temp_dir / "chunk0001.md").read_text(encoding="utf-8"), self.CHUNK1)
            self.assertEqual((temp_dir / "chunk0002.md").read_text(encoding="utf-8"), self.CHUNK2)

    def test_updates_manifest_and_reports_translations_to_redo(self):
        with tempfile.TemporaryDirectory() as tmp:
            temp_dir = self.make_workspace(tmp)
            self.write_sidecar(temp_dir, self.FLOW)
            (temp_dir / "output_chunk0001.md").write_text("已翻译。\n", encoding="utf-8")
            result = self.inject(temp_dir)
            entries = {e["source_file"]: e["source_hash"] for e in load_manifest(str(temp_dir))["chunks"]}
            self.assertEqual(entries["chunk0001.md"], file_hash(temp_dir / "chunk0001.md"))
            self.assertEqual(entries["chunk0002.md"], file_hash(temp_dir / "chunk0002.md"))
        self.assertEqual(result["stale_outputs"], ["output_chunk0001.md"])
        self.assertEqual(result["manifest_left_unchanged"], [])

    def test_leaves_manifest_entry_of_a_chunk_edited_since_splitting(self):
        with tempfile.TemporaryDirectory() as tmp:
            temp_dir = self.make_workspace(tmp)
            self.write_sidecar(temp_dir, self.FLOW)
            recorded = load_manifest(str(temp_dir))["chunks"][0]["source_hash"]
            (temp_dir / "chunk0001.md").write_text(self.CHUNK1 + "\nEdited by hand.\n", encoding="utf-8")
            result = self.inject(temp_dir)
            self.assertEqual(load_manifest(str(temp_dir))["chunks"][0]["source_hash"], recorded)
        self.assertEqual(result["manifest_left_unchanged"], ["chunk0001.md"])

    def test_invalid_sidecar_is_reported_and_skipped(self):
        with tempfile.TemporaryDirectory() as tmp:
            temp_dir = self.make_workspace(tmp)
            self.write_sidecar(temp_dir, self.FLOW, kind="poster")
            result = self.inject(temp_dir)
            chunk1 = (temp_dir / "chunk0001.md").read_text(encoding="utf-8")
        self.assertEqual(chunk1, self.CHUNK1)
        [invalid] = result["invalid_sidecars"]
        self.assertEqual(invalid["file"], f"figure_text/{sha256(self.FLOW)}.json")

    @process_guard.needs("pandoc")
    def test_translated_blocks_render_below_their_figure(self):
        import merge_and_build

        with tempfile.TemporaryDirectory() as tmp:
            temp_dir = self.make_workspace(tmp)
            self.write_sidecar(temp_dir, self.FLOW)
            self.inject(temp_dir)
            for name in ("chunk0001.md", "chunk0002.md"):
                text = (temp_dir / name).read_text(encoding="utf-8")
                (temp_dir / f"output_{name}").write_text(text.replace("- Client", "- 客户端"), encoding="utf-8")
            with contextlib.redirect_stdout(io.StringIO()), process_guard.library_processes("pandoc"):
                self.assertTrue(merge_and_build.merge_markdown_files(str(temp_dir)))
                self.assertTrue(merge_and_build.convert_with_pandoc(
                    str(temp_dir / "output.md"), str(temp_dir / "output.html"), "T", "zh-CN"))
            rendered = (temp_dir / "output.html").read_text(encoding="utf-8")

        self.assertIn('<div class="figure-text" data-image="images/flow.png">', rendered)
        self.assertIn("<li>客户端</li>", rendered)
        self.assertNotIn(":::", rendered)
        self.assertEqual(rendered.count("<img"), 7)


class CliTests(WorkspaceMixin, unittest.TestCase):
    def run_main(self, *argv):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = figure_text.main(list(argv))
        return code, out.getvalue(), err.getvalue()

    def test_plan_prints_json(self):
        with tempfile.TemporaryDirectory() as tmp:
            temp_dir = self.make_workspace(tmp)
            code, out, _ = self.run_main("plan", str(temp_dir))
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(out)["counts"]["queue"], 2)

    def test_overlay_plan_only_revisits_cached_labels_without_positions(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = self.make_workspace(tmp)
            flow = self.write_sidecar(root, self.FLOW, blocks=["1", "Client", "Client"])
            self.write_sidecar(root, (root / "images" / "icon.png").read_bytes())
            self.write_sidecar(root, SVG.encode())
            normal = figure_text.plan(tmp)
            self.assertNotIn("position_queue", normal)
            before = self.snapshot(root)
            code, out, err = self.run_main("plan", tmp, "--overlay")
            self.assertEqual(code, 0, err)
            self.assertEqual(self.snapshot(root), before)
            result = json.loads(out)
            [position] = result.pop("position_queue")
            self.assertEqual(normal, result)
            self.assertEqual(position["blocks"], ["1", "Client", "Client"])
            self.assertEqual(position["paths"], ["images/flow.png", "images/copy of flow.png"])
            self.assertEqual(position["sha256"], sha256(self.FLOW))
            self.assertEqual(position["sidecar"], str(flow.relative_to(root)))
            self.assertEqual((position["width"], position["height"]), (400, 300))
            self.assertEqual(result["queue"][0]["paths"], ["images/photo.png"])
            data = json.loads(flow.read_text(encoding="utf-8"))
            for boxes in ([], [[2, 1, 1, 60, 20, 10]]):
                flow.write_text(json.dumps(dict(data, boxes=boxes)), encoding="utf-8")
                self.assertEqual(figure_text.plan(tmp, overlay=True)["position_queue"], [])
                self.assertNotIn("box_warnings", figure_text.validate(tmp))
            for kind, blocks in (("photo", ["Client"]), ("diagram", ["123"]), ("text", [])):
                self.write_sidecar(root, self.PHOTO, kind=kind, blocks=blocks)
                self.assertEqual(figure_text.plan(tmp, overlay=True)["position_queue"], [])

    def test_validate_reports_bad_positions_without_invalidating_text_or_changing_chunks(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = self.make_workspace(tmp)
            flow = self.write_sidecar(root, self.FLOW)
            figure_text.inject(tmp)
            data = json.loads(flow.read_text(encoding="utf-8"))
            for boxes in (False, [[1, 10, 10, 401, 20, 8]], [[1, 10, 10, 80, 20, 8], [2]]):
                flow.write_text(json.dumps(dict(data, boxes=boxes)), encoding="utf-8")
                before = self.snapshot(root)
                code, out, err = self.run_main("validate", tmp)
                self.assertEqual(code, 0, err)
                result = json.loads(out)
                self.assertEqual(result["invalid"], [])
                self.assertEqual(result["valid"], [str(flow.relative_to(root))])
                self.assertEqual(result["box_warnings"][0]["file"], result["valid"][0])
                self.assertEqual(figure_text.inject(tmp)["updated_chunks"], [])
                self.assertEqual(before, self.snapshot(root))

    def test_validate_fails_on_an_invalid_sidecar(self):
        with tempfile.TemporaryDirectory() as tmp:
            temp_dir = self.make_workspace(tmp)
            self.write_sidecar(temp_dir, self.PHOTO, kind="photo", blocks=())
            self.write_sidecar(temp_dir, b"unreferenced", kind="chart")
            ok_code, ok_out, _ = self.run_main("validate", str(temp_dir))
            self.write_sidecar(temp_dir, self.FLOW, kind="poster")
            bad_code, bad_out, _ = self.run_main("validate", str(temp_dir))
        self.assertEqual(ok_code, 0)
        self.assertEqual(json.loads(ok_out)["unused"], [f"figure_text/{sha256(b'unreferenced')}.json"])
        self.assertEqual(bad_code, 1)
        self.assertEqual(len(json.loads(bad_out)["invalid"]), 1)

    def test_planning_honors_an_explicit_pandoc_even_when_it_is_broken(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'custom-pandoc'
            with mock.patch.dict(os.environ, {'PYPANDOC_PANDOC': str(path)}):
                self.assertFalse(figure_text.plan(tmp)['pandoc_available'])
                path.write_text('#!/bin/sh\nexit 1\n')
                path.chmod(0o700)
                self.assertTrue(figure_text.plan(tmp)['pandoc_available'])

    def test_planning_reports_a_skipped_pandoc_as_unavailable(self):
        with process_guard.library_processes("pandoc"), mock.patch.dict(sys.modules, {"pypandoc": None}):
            Path("pandoc").symlink_to(sys.executable)
            os.environ["PATH"] = "."
            self.assertFalse(figure_text.plan(str(Path.cwd()))["pandoc_available"])

    def test_inject_refuses_without_pandoc(self):
        with tempfile.TemporaryDirectory() as tmp:
            temp_dir = self.make_workspace(tmp)
            self.write_sidecar(temp_dir, self.FLOW)
            with mock.patch.object(figure_text.shutil, "which", return_value=None):
                self.assertFalse(figure_text.plan(str(temp_dir))["pandoc_available"])
                code, _, err = self.run_main("inject", str(temp_dir))
            chunk1 = (temp_dir / "chunk0001.md").read_text(encoding="utf-8")
        self.assertEqual(code, 1)
        self.assertIn("pandoc not found", err)
        self.assertEqual(chunk1, self.CHUNK1)



class ChunkNameValidationTests(unittest.TestCase):
    def test_stray_chunk_file_stops_the_run(self):
        with tempfile.TemporaryDirectory() as tmp:
            Path(tmp, "chunk0001.md").write_text("text\n", encoding="utf-8")
            Path(tmp, "chunk1.md").write_text("text\n", encoding="utf-8")
            out = io.StringIO()
            with contextlib.redirect_stderr(out), contextlib.redirect_stdout(out):
                code = figure_text.main(["plan", tmp])
            self.assertNotEqual(code, 0)
            self.assertIn("unexpected file", out.getvalue())


if __name__ == "__main__":
    unittest.main()
