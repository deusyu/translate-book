"""Build-time reader styles shared by the browser and Calibre templates."""

import re
from pathlib import Path


# Space suffixes count quarter-rem steps. Keep fixed geometry in CSS pixels so
# zooming text alone cannot push the contents button out of its rail.
STACK_LIMIT = 768
PRINT_POINTS = 12
TOKENS = {
    **{f"space-{n}": f"{n / 4:g}rem" for n in (1, 2, 3, 4, 5, 6, 8, 9, 10, 12)},
    "indent": "2em",
    "compact-indent": "1.5em",
    "radius-inline": "4px",
    "radius-block": "8px",
    "hairline": "1px",
    "focus-ring": "2px",
    "type-small": "0.875rem",
    "type-secondary": "0.9375rem",
    "type-base": "1rem",
    "type-reading": "1.125rem",
    "type-subhead": "1.25rem",
    "type-section": "1.5rem",
    "type-compact-title": "1.75rem",
    "type-title": "2rem",
    "type-print": f"{PRINT_POINTS}pt",
    "leading-heading": "1.4",
    "leading-diagram": "1.1",
    "leading-balloon": "1.28",
    "balloon-tracking": "0.04em",
    "leading-reading": "1.8",
    "leading-export": "1.6",
    "leading-print": "1.5",
    "paper": "#ffffff",
    "print-ink": "#000",
    "ink": "#262b33",
    "heading": "#182333",
    "secondary": "#4a586b",
    "muted": "#f4f6f8",
    "line": "#d6dce3",
    "accent": "#205b8f",
    "highlight": "#fff4cd",
    "scrim": "rgba(19, 32, 49, 0.32)",
    "shadow": "0 2px 8px rgba(19, 32, 49, 0.12)",
    "press": "80ms",
    "feedback": "120ms",
    "panel-in": "180ms",
    "panel-out": "140ms",
    "ease-inward": "cubic-bezier(.2, 0, 0, 1)",
    "near-jump": "200ms",
    "arrival": "1200ms",
    "preferences": "22rem",
    "image-paper": "#ffffff",
    "warm-paper": "#fbf5e9",
    "warm-ink": "#392f26",
    "warm-heading": "#2c2118",
    "warm-secondary": "#695844",
    "warm-line": "#ded3be",
    "warm-muted": "#f1e8d7",
    "warm-accent": "#7b4522",
    "warm-highlight": "#ffe5a8",
    "night-paper": "#191e26",
    "night-ink": "#dce2ea",
    "night-heading": "#f3f5f8",
    "night-secondary": "#b3bece",
    "night-line": "#434e60",
    "night-muted": "#28313d",
    "night-accent": "#9acbff",
    "night-highlight": "#493d21",
    "folio-paper": "#fbf8f2",
    "folio-ink": "#241e1a",
    "folio-secondary": "#6e6159",
    "folio-line": "#d3c5b8",
    "folio-accent": "#b23719",
    "folio-width": "900px",
    "folio-actions": "48rem",
    "folio-tracking": "0.22em",
    "folio-dot": "8px",
    "page": "700px",
    "spread": "1280px",
    "document": "800px",
    "rail": "80px",
    "icon": "24px",
    "bar": "60px",
    "bar-inset": "8px",
    "control": "48px",
    "touch": "44px",
    "control-inset": "12px",
    "panel": "300px",
    "panel-offset": "320px",
    "panel-medium": "280px",
    "panel-small": "256px",
    "compact": "480px",
    "chapter-reflow": "18rem",
    "stack": f"{STACK_LIMIT}px",
    "columns": f"{STACK_LIMIT + 1}px",
    "side": "1100px",
}

_TOKEN = re.compile(r"\$tb-([a-z0-9-]+)\$")


_PALETTE = {"paper", "ink", "heading", "secondary", "line", "muted", "accent", "highlight"}


def expand_tokens(text, *, themed=False):
    """Resolve trusted template text only, before interpolating book data."""
    def replace(match):
        name = match[1]
        if name not in TOKENS:
            raise ValueError(f"Unknown reader token: {name}")
        if themed and name in _PALETTE:
            return f"var(--tb-{name}, {TOKENS[name]})"
        return TOKENS[name]

    return _TOKEN.sub(replace, text)


def reader_template(text):
    """Inline trusted assets before any book content enters the template."""
    browser = "$preferences_script$" in text
    for key, asset in (("$reader_styles$", "reader.css"), ("$chapter_styles$", "chapters.css"),
                       ("$chapter_script$", "chapters.js"),
                       ("$preferences_styles$", "reader_preferences.css"),
                       ("$preferences_script$", "reader_preferences.js"),
                       ("$pairs_styles$", "reader_pairs.css"), ("$pairs_script$", "reader_pairs.js"),
                       ("$image_styles$", "reader_images.css"), ("$image_script$", "reader_images.js")):
        if key in text:
            text = text.replace(key, Path(__file__).with_name(asset).read_text(encoding="utf-8"))
    return expand_tokens(text, themed=browser)
