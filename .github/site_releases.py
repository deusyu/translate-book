"""Build the public website feed from GitHub Releases. No code from release tags runs."""
import datetime as dt
import json
import os
import re
import sys
from pathlib import Path


TAG = re.compile(r"v[0-9]+\.[0-9]+\.[0-9]+")
SHANGHAI = dt.timezone(dt.timedelta(hours=8))


def summary(tag, body):
    """The first two paragraphs are the website copy, before GitHub's generated notes."""
    paragraphs = [line.strip() for line in body.splitlines() if line.strip()]
    if len(paragraphs) >= 2:
        pair = [re.fullmatch(r"\*\*([^*]{1,100})\*\*\s+(.{1,600})", p)
                for p in paragraphs[:2]]
        if all(pair):
            return {"zh": list(pair[0].groups()), "en": list(pair[1].groups()),
                    "milestone": paragraphs[2:3] == ["<!-- milestone -->"]}
    # A release made outside the usual process still gets a working link in both languages.
    return {"zh": [tag + " 正式发布", "在 GitHub 查看这个版本的完整更新说明。"],
            "en": [tag + " released", "See the full release notes on GitHub."]}


def build(pages, notes, expected=""):
    versions = {}
    for page in pages:
        for release in page:
            if release["draft"] or release["prerelease"]:
                continue
            tag = release["tag_name"]
            if not TAG.fullmatch(tag):
                continue
            if tag in versions:
                raise ValueError("Duplicate GitHub release")
            published = dt.datetime.fromisoformat(release["published_at"].replace("Z", "+00:00"))
            if not published.tzinfo:
                raise ValueError("Missing publication time zone")
            copy = notes.get(tag) or summary(tag, release["body"] or "")
            for lang in ("zh", "en"):
                pair = copy[lang]
                if not (isinstance(pair, list) and len(pair) == 2
                        and all(isinstance(s, str) and s.strip() for s in pair)):
                    raise ValueError("Incomplete summary for " + tag)
            versions[tag] = {"tag": tag, "date": published.astimezone(SHANGHAI).date().isoformat(),
                             "zh": copy["zh"], "en": copy["en"],
                             "milestone": copy.get("milestone") is True}
    if not versions or notes.keys() - versions.keys() or (expected and expected not in versions):
        raise ValueError("Missing published releases. Refusing to replace the feed.")
    ordered = sorted(versions, key=lambda v: tuple(map(int, v[1:].split("."))), reverse=True)
    return {"schema": 1, "releases": [versions[tag] for tag in ordered]}


if __name__ == "__main__":
    notes = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
    data = build(json.load(sys.stdin), notes, os.environ.get("EXPECTED_TAG", ""))
    print(json.dumps(data, ensure_ascii=False, indent=2))
