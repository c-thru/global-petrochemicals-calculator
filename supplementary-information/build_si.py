#!/usr/bin/env python3
"""Build the combined Supplementary Information PDF.

The combined PDF is:

    i            Contents page (made here)
    1 ...        Supplementary Notes 1, 2, ... (PDF exported from the Word document)
    ...          Supplementary Methods 1: Levers and parameters (built from docs/)
    ...          Supplementary Methods 2: System definitions and process recipes
                 (built from system-definitions/)

Page numbers run continuously through the whole document: the Word document is
numbered from 1 as usual, and the two methods documents are built with
SI_FIRST_PAGE set so that their printed page numbers (and the page numbers in
their own tables of contents and indexes) carry on from the part before.  The
PDF page labels match the printed numbers, so "go to page 57" in a PDF viewer
lands on the page printed 57.

The Supplementary Note headings and their pages are found in the Word PDF from
the large-font text that starts "Supplementary Note N".

Usage:

    python supplementary-information/build_si.py path/to/Supplementary_Information.pdf

This builds both methods documents (Quarto and Jupyter Book must be on the
PATH, in the cthru-calculator environment) and writes
supplementary-information/Supplementary_Information_combined.pdf.  With
--no-build, the existing PDFs are used, after checking that their page numbers
start where they should.
"""

import argparse
import io
import logging
import os
import re
import shutil
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

from pypdf import PdfReader, PdfWriter
from pypdf.annotations import Link
from pypdf.generic import ArrayObject, NameObject
from reportlab.lib.colors import Color
from reportlab.lib.pagesizes import A4
from reportlab.lib.utils import simpleSplit
from reportlab.pdfgen.canvas import Canvas

HERE = Path(__file__).resolve().parent
REPO = HERE.parent
DOCS = REPO / "docs"
SYSTEM_DEFINITIONS = REPO / "system-definitions"
DEFAULT_OUTPUT = HERE / "Supplementary_Information_combined.pdf"

# Headings in the Word document are about 20 pt; body text is 12 pt.
HEADING_MIN_FONT_SIZE = 16

# Matches the heading colour in the Word document.
HEADING_COLOUR = Color(15 / 255, 71 / 255, 97 / 255)


@dataclass
class Entry:
    label: str  # e.g. "Supplementary Note 1"
    title: str  # e.g. "Additional literature review"
    page_index: int  # 0-based index of the first page in the combined PDF


# ---------------------------------------------------------------------------
# Supplementary Notes: find the headings in the Word PDF
# ---------------------------------------------------------------------------


def _squash(text):
    return re.sub(r"\s+", "", text)


def find_notes(reader):
    """Return [(number, title, page_index)] for each "Supplementary Note N: ..." heading."""
    notes = []
    for page_index, page in enumerate(reader.pages):
        heading_parts = []

        def visit(text, cm, tm, font_dict, font_size):
            size = font_size * abs(tm[3]) * abs(cm[3]) if tm and cm else font_size
            if size >= HEADING_MIN_FONT_SIZE:
                heading_parts.append(text)

        text = page.extract_text(visitor_text=visit)
        heading_text = _squash("".join(heading_parts))
        if "SupplementaryNote" not in heading_text:
            continue

        # The visitor's fragments lose some spaces, so take the words from the
        # plain text lines, keeping the lines that make up the large-font text.
        pos = 0
        headings = []
        for line in text.splitlines():
            squashed = _squash(line)
            if squashed and heading_text.startswith(squashed, pos):
                pos += len(squashed)
                if line.strip().startswith("Supplementary Note") or not headings:
                    headings.append(line.strip())
                else:
                    headings[-1] += " " + line.strip()
            elif headings and pos >= len(heading_text):
                break

        for heading in headings:
            match = re.match(r"Supplementary Note\s+(\d+)\s*[:.]?\s*(.*)$", heading)
            if match:
                notes.append((int(match.group(1)), match.group(2).strip(), page_index))
    return notes


# ---------------------------------------------------------------------------
# Building the methods documents
# ---------------------------------------------------------------------------


def run_build(cmd, cwd, first_page):
    exe = shutil.which(cmd[0])
    if exe is None:
        sys.exit(f"Cannot find {cmd[0]!r} on the PATH (activate the cthru-calculator environment?)")
    print(f"\n$ SI_FIRST_PAGE={first_page} {' '.join(cmd)}   (in {cwd.relative_to(REPO)}/)", flush=True)
    env = dict(os.environ, SI_FIRST_PAGE=str(first_page))
    subprocess.run([exe] + cmd[1:], cwd=cwd, env=env, check=True)


def methods1_pdf():
    pdfs = sorted((DOCS / "_book").glob("*.pdf"), key=lambda p: p.stat().st_mtime)
    if not pdfs:
        sys.exit("No PDF found in docs/_book/")
    return pdfs[-1]


def methods2_pdf():
    return SYSTEM_DEFINITIONS / "_build" / "latex" / "book.pdf"


def check_first_page(reader, expected, name):
    first_label = reader.page_labels[0] if len(reader.pages) else None
    if first_label != str(expected):
        sys.exit(
            f"{name} is numbered from page {first_label}, but in the combined PDF it "
            f"starts on page {expected}.  Rebuild it with SI_FIRST_PAGE={expected} "
            f"(or run this script without --no-build)."
        )


def check_contents_numbers(reader, name):
    """Check that the document's own table of contents matches where its bookmarks go.

    A LaTeX table of contents can be left one pass behind when it changes
    length.  Returns (entries checked, list of mismatches).
    """
    bookmarks = []

    def walk(items):
        for item in items:
            if isinstance(item, list):
                walk(item)
            else:
                page = reader.get_destination_page_number(item)
                if page is not None:
                    bookmarks.append((str(item.title).strip(), page))

    walk(reader.outline)
    if not bookmarks:
        return 0, []
    first_body_page = min(page for _, page in bookmarks)
    contents_text = "\n".join(reader.pages[i].extract_text() for i in range(first_body_page))
    lines = [re.sub(r"\s+", " ", line).strip() for line in contents_text.splitlines()]

    # Both are in document order, so move forward through the contents lines
    # (titles such as "Parameter data" repeat).
    checked, mismatches, cursor = 0, [], 0
    for title, page in bookmarks:
        pattern = re.compile(re.escape(title) + r"[\s.]*?(\d+)$", re.IGNORECASE)
        for i in range(cursor, len(lines)):
            match = pattern.search(lines[i])
            if match:
                cursor = i + 1
                checked += 1
                actual = reader.page_labels[page]
                if match.group(1) != actual:
                    mismatches.append(f"{title!r}: contents says {match.group(1)}, actually {actual}")
                break
    return checked, mismatches


def document_title(reader, fallback):
    title = (reader.metadata or {}).get("/Title") or fallback
    return str(title).strip()


def split_title(title, default_label):
    """'Supplementary Methods 1: Levers...' -> ('Supplementary Methods 1', 'Levers...')"""
    match = re.match(r"(Supplementary Methods \d+)\s*:\s*(.*)$", title)
    if match:
        return match.group(1), match.group(2)
    return default_label, title


# ---------------------------------------------------------------------------
# Contents page
# ---------------------------------------------------------------------------


def make_contents_page(groups, page_number, title, subtitle):
    """Draw the contents page.

    groups: lists of Entry, with extra space between groups.
    page_number: function from page index to printed page number.

    Returns (pdf bytes, [(rect, page_index)] for the links to add).
    """
    width, height = A4
    left, right = 72, width - 72
    number_width = 36
    text_right = right - number_width - 6
    size, leading = 11, 15

    buffer = io.BytesIO()
    c = Canvas(buffer, pagesize=A4)
    c.setTitle(title)

    y = height - 110
    c.setFillColor(HEADING_COLOUR)
    c.setFont("Helvetica", 24)
    c.drawString(left, y, title)
    if subtitle:
        c.setFont("Helvetica", 13)
        for line in simpleSplit(subtitle, "Helvetica", 13, right - left):
            y -= 20
            c.drawString(left, y, line)

    y -= 48
    c.setFont("Helvetica-Bold", 14)
    c.drawString(left, y, "Contents")
    y -= 10

    links = []
    for group in groups:
        y -= 14
        for entry in group:
            label = entry.label + ": "
            label_width = c.stringWidth(label, "Helvetica-Bold", size)
            # Wrap the title; the first line follows the bold label.
            words = entry.title.split()
            lines, current, available = [], "", text_right - left - label_width
            for word in words:
                candidate = (current + " " + word).strip()
                if current and c.stringWidth(candidate, "Helvetica", size) > available:
                    lines.append(current)
                    current, available = word, text_right - left - 18
                else:
                    current = candidate
            lines.append(current)

            top = y
            y -= leading
            c.setFillColor(Color(0, 0, 0))
            c.setFont("Helvetica-Bold", size)
            c.drawString(left, y, label)
            c.setFont("Helvetica", size)
            x = left + label_width
            for i, line in enumerate(lines):
                if i > 0:
                    y -= leading
                    x = left + 18
                c.drawString(x, y, line)
            end_x = x + c.stringWidth(lines[-1], "Helvetica", size)

            # Dot leaders and page number on the last line
            number = str(page_number(entry.page_index))
            c.setFillColor(Color(0.55, 0.55, 0.55))
            dot_x = end_x + 6
            while dot_x < right - number_width:
                c.drawString(dot_x, y, ".")
                dot_x += 4
            c.setFillColor(Color(0, 0, 0))
            c.drawRightString(right, y, number)

            links.append(((left, y - 4, right, top - 2), entry.page_index))
            y -= 5

    y -= 30
    c.setFillColor(Color(0.35, 0.35, 0.35))
    c.setFont("Helvetica-Oblique", 9.5)
    note = (
        "Supplementary Methods 1 and 2 each begin with their own detailed table of contents."
    )
    for line in simpleSplit(note, "Helvetica-Oblique", 9.5, right - left):
        c.drawString(left, y, line)
        y -= 13

    c.showPage()
    c.save()
    return buffer.getvalue(), links


# ---------------------------------------------------------------------------
# Merging
# ---------------------------------------------------------------------------


def make_links_explicit(reader):
    """Point internal links at pages directly rather than by name.

    Both LaTeX documents use the same destination names (chapter.1,
    section.2.1, ...), so named destinations would clash once merged.  Returns
    the number of links that could not be resolved.
    """
    named = reader.named_destinations
    unresolved = 0

    def resolve(dest):
        nonlocal unresolved
        if isinstance(dest, ArrayObject):
            return None  # already explicit
        target = named.get(str(dest))
        if target is None:
            unresolved += 1
            return None
        return target.dest_array

    for page in reader.pages:
        for ref in page.get("/Annots") or []:
            annot = ref.get_object()
            if annot.get("/Subtype") != "/Link":
                continue
            if "/Dest" in annot:
                explicit = resolve(annot["/Dest"])
                if explicit is not None:
                    annot[NameObject("/Dest")] = explicit
            action = annot.get("/A")
            if action is not None:
                action = action.get_object()
                if action.get("/S") == "/GoTo":
                    explicit = resolve(action["/D"])
                    if explicit is not None:
                        action[NameObject("/D")] = explicit
    return unresolved


def copy_outline(writer, reader, items, offset, parent):
    last = None
    for item in items:
        if isinstance(item, list):
            if last is not None:
                copy_outline(writer, reader, item, offset, last)
            continue
        page = reader.get_destination_page_number(item)
        if page is None:
            continue
        last = writer.add_outline_item(title=str(item.title), page_number=offset + page, parent=parent, is_open=False)


def check_links(writer, parts):
    """Check that every internal link in the merged PDF lands inside its own part."""
    page_index = {page.indirect_reference.idnum: i for i, page in enumerate(writer.pages)}
    total = bad = 0
    for name, start, end in parts:
        for i in range(start, end):
            for ref in writer.pages[i].get("/Annots") or []:
                annot = ref.get_object()
                if annot.get("/Subtype") != "/Link":
                    continue
                dest = annot.get("/Dest")
                action = annot.get("/A")
                if dest is None and action is not None:
                    action = action.get_object()
                    if action.get("/S") != "/GoTo":
                        continue  # external URL
                    dest = action.get("/D")
                if dest is None:
                    continue
                total += 1
                target = None
                if isinstance(dest, ArrayObject) and dest and hasattr(dest[0], "idnum"):
                    target = page_index.get(dest[0].idnum)
                if target is None or not (start <= target < end):
                    bad += 1
    return total, bad


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("notes_pdf", type=Path, help="PDF of the Supplementary Notes, exported from Word")
    parser.add_argument("-o", "--output", type=Path, default=DEFAULT_OUTPUT)
    parser.add_argument("--no-build", action="store_true", help="use the methods PDFs that are already built")
    parser.add_argument("--methods1", type=Path, help="Supplementary Methods 1 PDF (default: from docs/_book/)")
    parser.add_argument("--methods2", type=Path, help="Supplementary Methods 2 PDF (default: from system-definitions/_build/)")
    parser.add_argument("--title", default="Supplementary Information")
    parser.add_argument("--subtitle", default="", help="e.g. the title of the paper")
    args = parser.parse_args()

    logging.getLogger("pypdf").setLevel(logging.ERROR)

    # --- Supplementary Notes ---
    notes_reader = PdfReader(args.notes_pdf)
    n_notes_pages = len(notes_reader.pages)
    notes = find_notes(notes_reader)
    if not notes:
        sys.exit(f"No 'Supplementary Note N' headings found in {args.notes_pdf}")
    numbers = [n for n, _, _ in notes]
    if numbers != list(range(1, len(numbers) + 1)):
        print(f"Warning: Supplementary Notes found are numbered {numbers}", file=sys.stderr)
    print(f"{args.notes_pdf.name}: {n_notes_pages} pages")
    for number, title, page in notes:
        print(f"  Supplementary Note {number}: {title}  (page {page + 1})")

    # --- Methods documents, numbered to follow on ---
    first1 = n_notes_pages + 1
    if not args.no_build and not args.methods1:
        run_build(["quarto", "render", "--to", "pdf"], DOCS, first1)
    path1 = args.methods1 or methods1_pdf()
    reader1 = PdfReader(path1)
    check_first_page(reader1, first1, path1.name)

    first2 = first1 + len(reader1.pages)
    if not args.no_build and not args.methods2:
        run_build(["jupyter-book", "build", "--builder", "pdflatex", "."], SYSTEM_DEFINITIONS, first2)
    path2 = args.methods2 or methods2_pdf()
    reader2 = PdfReader(path2)
    check_first_page(reader2, first2, path2.name)

    for path, reader in [(path1, reader1), (path2, reader2)]:
        checked, mismatches = check_contents_numbers(reader, path.name)
        print(f"{path.name}: {len(reader.pages)} pages; {checked} contents entries match its bookmarks")
        if mismatches:
            print(
                f"Warning: the table of contents in {path.name} is out of date "
                f"(needs another LaTeX pass?):\n  " + "\n  ".join(mismatches),
                file=sys.stderr,
            )

    # --- Contents page ---
    # Combined PDF: index 0 is the contents page; index k >= 1 is printed page k.
    entries_notes = [Entry(f"Supplementary Note {n}", title, 1 + page) for n, title, page in notes]
    label1, title1 = split_title(document_title(reader1, "Levers and parameters"), "Supplementary Methods 1")
    label2, title2 = split_title(
        document_title(reader2, "System definitions and process recipes"), "Supplementary Methods 2"
    )
    entries_methods = [Entry(label1, title1, first1), Entry(label2, title2, first2)]
    contents_pdf, contents_links = make_contents_page(
        [entries_notes, entries_methods], page_number=lambda i: i, title=args.title, subtitle=args.subtitle
    )

    # --- Merge ---
    writer = PdfWriter()
    writer.append(PdfReader(io.BytesIO(contents_pdf)), import_outline=False)
    parts = []
    for name, reader in [("Supplementary Notes", notes_reader), (label1, reader1), (label2, reader2)]:
        unresolved = make_links_explicit(reader)
        if unresolved:
            print(f"Warning: {unresolved} internal links in {name} point to undefined destinations", file=sys.stderr)
        start = len(writer.pages)
        writer.append(reader, import_outline=False)
        parts.append((name, start, len(writer.pages)))

    for rect, target in contents_links:
        writer.add_annotation(page_number=0, annotation=Link(rect=rect, target_page_index=target))

    # Bookmarks: contents, each note, and each methods document with its own
    # bookmarks nested underneath.
    writer.add_outline_item(title="Contents", page_number=0)
    for entry in entries_notes:
        writer.add_outline_item(title=f"{entry.label}: {entry.title}", page_number=entry.page_index)
    for entry, reader, (_, start, _) in zip(entries_methods, [reader1, reader2], parts[1:]):
        parent = writer.add_outline_item(title=f"{entry.label}: {entry.title}", page_number=start, is_open=False)
        copy_outline(writer, reader, reader.outline, start, parent)

    # Page labels match the printed numbers.
    writer.set_page_label(0, 0, style="/r", start=1)
    writer.set_page_label(1, len(writer.pages) - 1, style="/D", start=1)

    writer.add_metadata({"/Title": args.title + (f": {args.subtitle}" if args.subtitle else "")})
    writer.page_mode = "/UseOutlines"

    total, bad = check_links(writer, parts)
    if bad:
        print(f"Warning: {bad} of {total} internal links do not land inside their own part", file=sys.stderr)

    args.output.parent.mkdir(parents=True, exist_ok=True)
    with open(args.output, "wb") as f:
        writer.write(f)

    print(f"\nWrote {args.output} ({len(writer.pages)} pages; {total} internal links checked)")
    print(f"  Contents                 page i")
    for entry in entries_notes + entries_methods:
        print(f"  {entry.label:<24} page {entry.page_index}")


if __name__ == "__main__":
    main()
