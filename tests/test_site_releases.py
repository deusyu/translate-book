import process_guard  # noqa: F401
import runpy
import unittest
from pathlib import Path


build = runpy.run_path(str(Path(__file__).resolve().parents[1] / ".github/site_releases.py"))["build"]


def release(tag, **fields):
    return dict({"tag_name": tag, "published_at": "2026-12-12T16:30:00Z",
                 "draft": False, "prerelease": False, "body": None}, **fields)


class WebsiteReleases(unittest.TestCase):
    def test_public_versions_and_curated_history(self):
        pages = [[release("v2.9.0"), release("v2.11.0", draft=True)],
                 [release("v2.10.0"), release("v3.0.0", prerelease=True), release("nightly")]]
        notes = {"v2.9.0": {"zh": ["标题", "说明"], "en": ["Title", "Detail"]}}
        feed = build(pages, notes, "v2.10.0")
        self.assertEqual(feed["schema"], 1)
        first, second = feed["releases"]
        self.assertEqual(first["tag"], "v2.10.0")
        self.assertEqual(first["date"], "2026-12-13")
        self.assertEqual(first["zh"][0], "v2.10.0 正式发布")
        self.assertEqual(second["en"], ["Title", "Detail"])
        self.assertFalse(second["milestone"])

    def test_release_copy_and_optional_milestone(self):
        body = ("**中文标题** 中文说明。\r\n\r\n**Title** Detail.\r\n\r\n"
                "<!-- milestone -->\r\n\r\n## What's Changed\n* PR details")
        row, = build([[release("v1.0.0", body=body)]], {})["releases"]
        self.assertEqual(row["zh"], ["中文标题", "中文说明。"])
        self.assertEqual(row["en"], ["Title", "Detail."])
        self.assertTrue(row["milestone"])

    def test_incomplete_results_fail_closed(self):
        with self.assertRaises(ValueError):
            build([], {})
        pages = [[release("v1.0.0")]]
        with self.assertRaises(ValueError):
            build(pages, {}, "v2.0.0")
        with self.assertRaises(ValueError):
            build(pages, {"v0.1.0": {}})
        with self.assertRaises(ValueError):
            build(pages * 2, {})
        with self.assertRaises(ValueError):
            build([[release("v1.0.0", published_at="2026-12-12")]], {})
