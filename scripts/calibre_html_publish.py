#!/usr/bin/env python3
"""
HTML Publisher using Calibre
Unified script to convert HTML to DOCX, EPUB, and PDF formats
Usage: calibre_html_publish.py input.html -o output.docx/epub/pdf
"""

import os
import sys
import signal
import argparse
import tempfile
import shutil
from pathlib import Path
from html.parser import HTMLParser
import re
import html as html_lib

if os.name == "nt":
    sys.exit("translate-book runs on macOS and Linux only. "
             "On Windows, run it in WSL (Windows Subsystem for Linux).")

from calibre_runner import CalibreProblem, Terminated, TimedOut, calibre_environment, find_calibre_convert, run_tree
from convert import OwnDir
from design_tokens import PRINT_POINTS, TOKENS
from pdf_fonts import repair_pdf_fonts

# Exit statuses: Calibre is not installed, so the format can only be
# skipped, the conversion timed out, or WebEngine aborted in the macOS
# sandbox. None benefits from retrying the same command immediately.
# Every other failure, Ctrl+C included, exits 1; argparse's
# usage errors exit 2; SIGTERM or SIGHUP during the conversion exits 128 + the
# signal number.
EXIT_NO_CALIBRE = 3
EXIT_TIMED_OUT = 4
EXIT_PDF_BLOCKED = 5
OFFSCREEN_NOTICE = ("PDF rendered with Calibre's offscreen Qt text renderer in the macOS sandbox. "
                    "Pagination may differ and this PDF has no chapter bookmarks.")

# How much of Calibre's output a failure shows.
CALIBRE_OUTPUT_LINES = 25

# Calibre gets TIMEOUT_PER_MB seconds per MB of HTML, at least MIN_TIMEOUT.
# The PDF of a 5.9 MB book took calibre-ebook.com's Calibre 9.19 322 seconds
# on 4 cores, about 55 per MB: room for a machine about four times slower,
# while a Calibre that stalls is still stopped. A slower machine can still
# run out of time.
MIN_TIMEOUT = 600
TIMEOUT_PER_MB = 240


def calibre_timeout(html_file):
    """The seconds Calibre gets to convert html_file, which grow with its size."""
    return max(MIN_TIMEOUT, -(-os.path.getsize(html_file) * TIMEOUT_PER_MB // 1_000_000))


class ConversionTimedOut(Exception):
    """Calibre did not finish within the timeout and was stopped."""


def _print_calibre_output(stdout, stderr):
    """Keep each stream separate: the parent retains a bounded tail of each."""
    for name, output, stream in (("stdout", stdout, sys.stdout), ("stderr", stderr, sys.stderr)):
        lines = output.rstrip().splitlines()[-CALIBRE_OUTPUT_LINES:]
        if lines:
            print(f"Last {len(lines)} lines of Calibre's {name}:", file=stream)
            for line in lines:
                print(f"  {line}", file=stream)


def extract_html_metadata(html_file):
    """Extract title and author from HTML file"""
    try:
        with open(html_file, 'r', encoding='utf-8') as f:
            content = f.read()
        
        # Extract title
        title_match = re.search(r'<title[^>]*>(.*?)</title>', content, re.IGNORECASE | re.DOTALL)
        if title_match:
            title = html_lib.unescape(re.sub(r'<[^>]+>', '', title_match.group(1))).strip()
        else:
            # Try h1 tag
            h1_match = re.search(r'<h1[^>]*>(.*?)</h1>', content, re.IGNORECASE | re.DOTALL)
            if h1_match:
                title = html_lib.unescape(re.sub(r'<[^>]+>', '', h1_match.group(1))).strip()
            else:
                title = os.path.splitext(os.path.basename(html_file))[0]
        
        # Extract author. The value ends at the quote that opened it; the
        # other kind of quote may appear inside, as in content="Flann O'Brien".
        author_match = re.search(
            r'<meta[^>]*name=["\']author["\'][^>]*content=(["\'])(.*?)\1',
            content, re.IGNORECASE | re.DOTALL,
        )
        if author_match:
            author = html_lib.unescape(author_match.group(2)).strip()
        else:
            author = "Unknown Author"
        
        return title, author
        
    except Exception as e:
        print(f"Warning: Could not extract metadata: {e}")
        return os.path.splitext(os.path.basename(html_file))[0], "Unknown Author"

def _primary_language(lang):
    """The primary subtag of a language tag: zh for zh-TW, pt for pt_BR.

    Compare it whole: kok is Konkani and jav is Javanese, not Korean or Japanese.
    """
    return lang.lower().replace('_', '-').split('-')[0]


def _get_font_family_for_lang(lang):
    """Get appropriate font family CSS for the given language."""
    primary = _primary_language(lang)
    if primary == 'zh':
        return '"FangSong", "FangSong_GB2312", "仿宋", "仿宋_GB2312", "STFangSong", "SimSun", serif'
    elif primary == 'ja':
        return '"Hiragino Mincho ProN", "Yu Mincho", "MS Mincho", serif'
    elif primary == 'ko':
        return '"Nanum Myeongjo", "Batang", serif'
    else:
        return 'Georgia, "Times New Roman", Times, serif'


def _get_pdf_font_for_lang(lang):
    """Get PDF font name for the given language."""
    primary = _primary_language(lang)
    if primary == 'zh':
        return 'FangSong'
    elif primary == 'ja':
        return 'Hiragino Mincho ProN'
    elif primary == 'ko':
        return 'Nanum Myeongjo'
    else:
        return 'Georgia'


def prepare_html_for_conversion(input_html, temp_dir, lang="zh-CN"):
    """Prepare HTML file for conversion with font styling"""

    # Create working copy
    work_html = os.path.join(temp_dir, "work.html")
    shutil.copy2(input_html, work_html)

    font_family = _get_font_family_for_lang(lang)

    try:
        with open(work_html, 'r', encoding='utf-8') as f:
            content = f.read()

        # Add font styling CSS
        font_css = f"""
<style>
body {{
    font-family: {font_family};
    font-size: {TOKENS['type-print']};
    line-height: {TOKENS['leading-export']};
    text-decoration: none;
}}
h1, h2, h3, h4, h5, h6 {{
    font-family: {font_family};
    font-weight: bold;
    text-decoration: none;
}}
p {{
    font-family: {font_family};
    text-decoration: none;
}}
a {{
    text-decoration: none;
    color: inherit;
}}
* {{
    text-decoration: none !important;
}}
</style>
"""
        
        # Insert CSS after <head> tag
        if re.search(r'<head[^>]*>', content, re.IGNORECASE):
            content = re.sub(r'(<head[^>]*>)', r'\1\n' + font_css, content, flags=re.IGNORECASE)
        else:
            # If no head tag, add one
            if '<html' in content.lower():
                content = re.sub(r'(<html[^>]*>)', r'\1\n<head>\n' + font_css + '\n</head>', content, flags=re.IGNORECASE)
            else:
                content = '<head>\n' + font_css + '\n</head>\n' + content
        
        # Remove underline styling but preserve links
        content = re.sub(r'text-decoration\s*:\s*underline\s*;?', '', content, flags=re.IGNORECASE)
        content = re.sub(r'style\s*=\s*["\'][^"\']*text-decoration\s*:\s*underline[^"\']*["\']', '', content, flags=re.IGNORECASE)
        
        with open(work_html, 'w', encoding='utf-8') as f:
            f.write(content)
        
        print("Added font styling and removed underlines from HTML")
        return work_html
        
    except Exception as e:
        print(f"Warning: Could not add font styling: {e}")
        return work_html

def copy_images_if_needed(html_file, temp_dir):
    """Copy images directory if it exists alongside HTML"""
    html_dir = os.path.dirname(html_file)
    images_dirs = ['images', 'media', 'image', 'pics']
    
    total_image_count = 0
    
    # Copy all image directories found
    for img_dir_name in images_dirs:
        img_dir = os.path.join(html_dir, img_dir_name)
        if os.path.exists(img_dir):
            target_dir = os.path.join(temp_dir, img_dir_name)
            try:
                shutil.copytree(img_dir, target_dir, dirs_exist_ok=True)
                image_count = len([f for f in os.listdir(target_dir) 
                                 if f.lower().endswith(('.jpg', '.jpeg', '.png', '.gif', '.svg', '.webp', '.bmp'))])
                print(f"Copied {image_count} images from {img_dir_name}/")
                total_image_count += image_count
            except Exception as e:
                print(f"Warning: Could not copy {img_dir_name}/: {e}")
    
    # Also copy any loose image files in the HTML directory
    try:
        for file in os.listdir(html_dir):
            if file.lower().endswith(('.jpg', '.jpeg', '.png', '.gif', '.svg', '.webp', '.bmp')):
                src_file = os.path.join(html_dir, file)
                dst_file = os.path.join(temp_dir, file)
                shutil.copy2(src_file, dst_file)
                total_image_count += 1
                print(f"Copied loose image file: {file}")
    except Exception as e:
        print(f"Warning: Could not copy loose image files: {e}")
    
    if total_image_count == 0:
        print("No images found")
    else:
        print(f"Total images copied: {total_image_count}")
    
    return total_image_count

def get_output_format(output_file):
    """Determine output format from file extension"""
    ext = os.path.splitext(output_file)[1].lower()
    format_map = {
        '.docx': 'docx',
        '.epub': 'epub',
        '.pdf': 'pdf'
    }
    return format_map.get(ext)

def _toc_xpaths(html_file):
    """Return the --level1-toc and --level2-toc XPaths for this book.

    Pandoc's title block puts the book title in an <h1 class="title">. When the
    chapters are h2, `//h:h1` alone makes that title the only top-level entry,
    with every chapter nested under it. Leaving the title out drops the chapters
    too, since Calibre discards level-2 entries with no level-1 entry to sit
    under. So the title shares level 1 with the top content heading level.
    """
    try:
        with open(html_file, encoding='utf-8', errors='replace') as f:
            html = f.read()
    except OSError:
        return "//h:h1", "//h:h2"
    levels = {int(n) for n in re.findall(r'<h([1-6])\b(?![^>]*class="title")', html, re.IGNORECASE)}
    top = min(levels, default=1)
    if top == 1:
        return "//h:h1", "//h:h2"
    return f"//h:h1 | //h:h{top}", f"//h:h{top + 1}"


class PdfSandboxError(Exception):
    """Running the same PDF command again in this sandbox would fail."""


def _conversion_environment(work_dir, sandbox):
    """Keep Calibre's writes in the private conversion directory unless explicitly configured."""
    env = calibre_environment()
    if sandbox:
        env.setdefault("CALIBRE_CONFIG_DIRECTORY", os.path.join(work_dir, ".calibre-config"))
        env.setdefault("CALIBRE_CACHE_DIRECTORY", os.path.join(work_dir, ".calibre-cache"))
        env.setdefault("CALIBRE_TEMP_DIR", work_dir)
    return env


class _TextBookCheck(HTMLParser):
    """Only send ordinary prose to QTextDocument, which handles a subset of HTML."""

    tags = frozenset("""
        html head meta title style body header main section article footer aside nav div span
        h1 h2 h3 h4 h5 h6 p br hr blockquote a strong b em i u s del sub sup code pre
        ul ol li dl dt dd
    """.split())

    def __init__(self):
        super().__init__()
        self.supported = True
        self.in_style = False

    def handle_starttag(self, tag, attrs):
        self.in_style = tag == "style"
        if tag not in self.tags:
            self.supported = False
        self.check_css(dict(attrs).get("style") or "")

    def handle_endtag(self, tag):
        if tag == "style":
            self.in_style = False

    def handle_data(self, data):
        if self.in_style:
            self.check_css(data)

    def check_css(self, css):
        if re.search(r"@import\b|url\s*\(", css, re.IGNORECASE):
            self.supported = False


def _text_renderer(calibre_path, html_file):
    """Only run a helper next to the selected Calibre, never one in the book directory."""
    converter = Path(calibre_path)
    if not converter.is_absolute() or converter.name != "ebook-convert" or not converter.is_file():
        return None
    helper = converter.resolve().with_name("calibre-debug")
    if not helper.is_file() or not os.access(helper, os.X_OK):
        return None
    check = _TextBookCheck()
    check.feed(Path(html_file).read_text(encoding="utf-8"))
    check.close()
    return str(helper) if check.supported else None


def convert_html_with_calibre(html_file, output_file, format_type, timeout=600, lang="zh-CN", cover=None,
                              calibre_path=None):
    """Convert HTML to the format with Calibre; return whether output_file was made.

    Raises ConversionTimedOut if Calibre is still running after timeout seconds,
    or PdfSandboxError if WebEngine aborts under the macOS sandbox.
    Whatever the outcome, every process Calibre started is gone on return.
    """
    calibre_path = calibre_path or find_calibre_convert()
    if not calibre_path:
        raise RuntimeError("Calibre ebook-convert not found. Please install Calibre.")
    
    # Extract metadata
    title, author = extract_html_metadata(html_file)
    
    print(f"Converting HTML to {format_type.upper()} using Calibre...")
    print(f"Title: {title}")
    print(f"Author: {author}")

    level1_toc, level2_toc = _toc_xpaths(html_file)

    # Prepare Calibre command
    cmd = [
        calibre_path,
        html_file,
        output_file,
        "--title", title,
        "--authors", author,
        "--language", lang,
        "--book-producer", "translate-book",
        "--preserve-cover-aspect-ratio",
        "--smarten-punctuation",
        # Build the TOC from heading levels. Calibre's default chapter
        # detection only matches English words (chapter, part, ...), so a
        # translated book otherwise gets no TOC entries for its chapters.
        "--level1-toc", level1_toc,
        "--level2-toc", level2_toc,
    ]
    
    # Add format-specific options
    if format_type == 'docx':
        cmd.extend([
            "--disable-font-rescaling"
        ])
    elif format_type == 'epub':
        cmd.extend([
            "--epub-version", "3"
        ])
        if cover:
            cmd.extend(["--cover", cover])
    elif format_type == 'pdf':
        pdf_font = _get_pdf_font_for_lang(lang)
        cmd.extend([
            "--pdf-page-numbers",
            "--pdf-serif-family", pdf_font,
            "--pdf-sans-family", pdf_font,
            "--pdf-mono-family", pdf_font,
            "--pdf-default-font-size", str(PRINT_POINTS),
            "--pdf-mono-font-size", str(PRINT_POINTS)
        ])
    
    sandbox = sys.platform == "darwin" and os.environ.get("CODEX_SANDBOX") == "seatbelt"
    env = _conversion_environment(os.path.dirname(os.path.abspath(html_file)), sandbox)
    # WebEngine aborts registering with macOS AppKit in a seatbelt sandbox,
    # even with writable preferences and QT_QPA_PLATFORM=offscreen.
    renderer = _text_renderer(calibre_path, html_file) if sandbox and format_type == "pdf" else None
    if renderer:
        env["QT_QPA_PLATFORM"] = "offscreen"
        cmd = [renderer, "-e", str(Path(__file__).with_name("offscreen_pdf.py")), "--",
               html_file, output_file, title, author, pdf_font]

    print(f"Starting conversion (timeout: {timeout}s)...")
    try:
        result = run_tree(cmd, timeout, env=env)
    except (KeyboardInterrupt, Terminated) as e:
        _print_calibre_output(getattr(e, "stdout", ""), getattr(e, "stderr", ""))
        raise
    except TimedOut as e:
        _print_calibre_output(e.stdout, e.stderr)
        print(f"ERROR: Calibre was still converting after {timeout} seconds and was stopped")
        raise ConversionTimedOut(timeout) from None
    except OSError as e:
        print(f"ERROR: Calibre could not be started: {e}")
        return False

    if result.returncode != 0:
        _print_calibre_output(result.stdout, result.stderr)
        print(f"ERROR: Calibre conversion failed with exit status {result.returncode}")
        if renderer:
            print("ERROR: Calibre's offscreen text renderer failed. See its output above.")
        elif sandbox and format_type == "pdf" and result.returncode in (-signal.SIGABRT, 128 + signal.SIGABRT):
            raise PdfSandboxError
        return False
    if not os.path.isfile(output_file):
        _print_calibre_output(result.stdout, result.stderr)
        print(f"ERROR: Calibre exited 0 but did not write the {format_type.upper()} file")
        return False
    if os.path.getsize(output_file) == 0:
        _print_calibre_output(result.stdout, result.stderr)
        print(f"ERROR: Calibre exited 0 but the {format_type.upper()} file it wrote is empty")
        return False
    if renderer:
        # Qt can report a device write failure without raising an exception.
        with open(output_file, "rb") as pdf:
            header = pdf.read(5)
            pdf.seek(-min(1024, os.fstat(pdf.fileno()).st_size), os.SEEK_END)
            if header != b"%PDF-" or not pdf.read().rstrip().endswith(b"%%EOF"):
                print("ERROR: The offscreen renderer did not finish the PDF")
                return False
        print(OFFSCREEN_NOTICE)
    print(f"{format_type.upper()} conversion successful ({os.path.getsize(output_file)} bytes)")
    return True


def _move_into_place(work_dir, name, final_output):
    """Rename name in work_dir over final_output, taking it from work_dir itself."""
    # os.replace and os.rename are the same call, but only rename is listed.
    if os.rename in os.supports_dir_fd:
        os.replace(name, final_output, src_dir_fd=work_dir.fileno())
    else:
        os.replace(os.path.join(work_dir.path, name), final_output)

def main():
    """Main function"""
    parser = argparse.ArgumentParser(description='Convert HTML to DOCX/EPUB/PDF using Calibre')
    parser.add_argument('input_html', help='Input HTML file')
    parser.add_argument('-o', '--output', required=True, help='Output file (.docx, .epub, or .pdf)')
    parser.add_argument('-t', '--timeout', type=int, default=None,
                       help=f'Conversion timeout in seconds (default: {TIMEOUT_PER_MB} per MB of input HTML, '
                            f'at least {MIN_TIMEOUT})')
    parser.add_argument('--lang', default='zh-CN',
                       help='Language code for output metadata (default: zh-CN)')
    parser.add_argument('--cover', default=None,
                       help='Cover image path for EPUB output')
    parser.add_argument('--calibre', default=None,
                       help='The ebook-convert to run, as a caller that already found one passes it; '
                            'without it, this script looks for one')
    
    args = parser.parse_args()
    
    input_html = args.input_html
    output_file = args.output
    
    # Check input file
    if not os.path.exists(input_html):
        print(f"Error: Input file not found: {input_html}")
        sys.exit(1)
    
    timeout = args.timeout if args.timeout is not None else calibre_timeout(input_html)
    if timeout <= 0:
        parser.error("--timeout must be positive")

    # Determine output format
    format_type = get_output_format(output_file)
    if not format_type:
        print(f"Error: Unsupported output format. Use .docx, .epub, or .pdf")
        sys.exit(1)

    if args.cover:
        if format_type != 'epub':
            print("Error: --cover is only supported for EPUB output")
            sys.exit(1)
        if not os.path.isfile(args.cover):
            print(f"Error: Cover image not found: {args.cover}")
            sys.exit(1)
    
    # Always use the exact output path provided - 07_generate_formats.py already handles base_temp logic
    final_output = os.path.abspath(output_file)
    
    # Ensure output directory exists
    output_dir = os.path.dirname(final_output)
    os.makedirs(output_dir, exist_ok=True)
    
    print("=== HTML Publisher (Calibre) ===")
    print(f"Input: {input_html}")
    print(f"Output: {final_output}")
    print(f"Format: {format_type.upper()}")
    print(f"Timeout: {timeout} seconds")
    print()

    try:
        calibre_path = args.calibre or find_calibre_convert()
    except CalibreProblem as e:
        print(f"Error: {e}")
        sys.exit(1)
    if not calibre_path:
        print("Error: Calibre ebook-convert not found. Please install Calibre: https://calibre-ebook.com/")
        sys.exit(EXIT_NO_CALIBRE)

    try:
        # A new directory beside the output, which only this run uses and
        # removes, whether the conversion succeeds or not. Calibre writes the
        # file there under the output's own name, since it picks the format
        # by the extension, and only a finished file is renamed over the
        # output; what a failed conversion leaves goes with the directory.
        base_name = os.path.splitext(os.path.basename(input_html))[0]
        work_dir = OwnDir.make_temp(f"{base_name}_conversion_", dir=output_dir)
        try:
            print(f"Working directory: {work_dir.path}")

            # Copy images into the working dir so Calibre can embed them
            copy_images_if_needed(input_html, work_dir.path)

            # Prepare HTML with styling
            work_html = prepare_html_for_conversion(input_html, work_dir.path, args.lang)

            # Convert to specified format. DOCX/EPUB/PDF embed their images during
            # conversion, so nothing from the working copy needs to be copied back.
            name = os.path.basename(final_output)
            converted = convert_html_with_calibre(work_html, os.path.join(work_dir.path, name), format_type,
                                                  timeout, args.lang, cover=args.cover,
                                                  calibre_path=calibre_path)
            if converted:
                if format_type == 'pdf':
                    repair_pdf_fonts(work_dir, name)
                _move_into_place(work_dir, name, final_output)
        finally:
            work_dir.remove()
        if converted:
            print("\n" + "="*50)
            print("Conversion completed successfully!")
            print(f"File: {final_output}")
            print(f"Size: {os.path.getsize(final_output):,} bytes")
        else:
            print(f"\nERROR: Conversion to {format_type.upper()} failed!")
            sys.exit(1)

    except PdfSandboxError:
        print("ERROR: PDF rendering failed in the macOS sandbox. WebEngine may require access to "
              "macOS graphics services. Retry the build in a permitted desktop session with the same "
              "temp directory. Your translations are preserved.")
        sys.exit(EXIT_PDF_BLOCKED)
    except ConversionTimedOut:
        print(f"\nERROR: Conversion to {format_type.upper()} failed: it timed out")
        sys.exit(EXIT_TIMED_OUT)
    except KeyboardInterrupt:
        print("\nConversion interrupted")
        sys.exit(1)
    except Exception as e:
        print(f"Error: {e}")
        sys.exit(1)

if __name__ == '__main__':
    # Accept the build's cleanup request even if a shell started it with
    # a signal ignored. run_tree installs its handlers for default signals.
    if signal.getsignal(signal.SIGTERM) == signal.SIG_IGN:
        signal.signal(signal.SIGTERM, signal.SIG_DFL)
    if signal.getsignal(signal.SIGINT) == signal.SIG_IGN:
        signal.signal(signal.SIGINT, signal.default_int_handler)
    main()
