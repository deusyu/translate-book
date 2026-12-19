"""Print text books with Calibre's bundled Qt, without starting WebEngine.

Run by calibre-debug -e in the macOS sandbox. All inputs are data arguments.
"""

import os
import sys
from pathlib import Path

if os.name == "nt":
    sys.exit("translate-book runs on macOS and Linux only. "
             "On Windows, run it in WSL (Windows Subsystem for Linux).")


def render(source, output, title, author, font):
    from qt.core import QFont, QGuiApplication, QPageSize, QPdfWriter, QTextDocument

    class TextBook(QTextDocument):
        def loadResource(self, kind, url):
            # The text renderer has no reason to open files or fetch URLs.
            return None

    app = QGuiApplication([])  # Keep the application alive until printing finishes.
    doc = TextBook()
    doc.setDefaultFont(QFont(font, 12))
    doc.setHtml(Path(source).read_text(encoding="utf-8"))
    if doc.isEmpty():
        raise ValueError("The offscreen renderer found no text to print")

    writer = QPdfWriter(output)
    writer.setTitle(title)
    if hasattr(writer, "setAuthor"):
        writer.setAuthor(author)
    writer.setCreator("translate-book (Calibre Qt)")
    writer.setPageSize(QPageSize(QPageSize.PageSizeId.A4))
    writer.setResolution(96)
    doc.print(writer)


if __name__ == "__main__":
    render(*sys.argv[1:])
