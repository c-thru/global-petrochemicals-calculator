# Combined Supplementary Information

`build_si.py` puts together the Supplementary Information as one PDF:

| Pages | Content | Source |
|-------|---------|--------|
| i     | Contents | made by the script |
| 1 –   | Supplementary Notes 1, 2, … | PDF exported from the Word document |
| …     | Supplementary Methods 1: Levers and parameters | `docs/` (Quarto) |
| …     | Supplementary Methods 2: System definitions and process recipes | `system-definitions/` (Jupyter Book) |

Page numbers run continuously through the whole PDF. The Word document keeps its own numbering (from 1). The two methods documents are built with the environment variable `SI_FIRST_PAGE` set, so their printed page numbers carry on from the part before. So do the page numbers in their own tables of contents and indexes. The PDF's page labels match the printed numbers, so a PDF viewer's "go to page 57" lands on the page printed 57. The contents page links to each part. Bookmarks list each note and each methods document, with that document's own bookmarks nested under it. Internal links (contents, cross-references, citations, index) still work after merging.

## Usage

With the `cthru-calculator` environment active, and Quarto installed:

```sh
python supplementary-information/build_si.py path/to/Supplementary_Information.pdf
```

The script:

1. reads the Word PDF, counts its pages and finds the "Supplementary Note N: …" headings (large-font text);
2. renders `docs/` to PDF with `SI_FIRST_PAGE` = (pages in the Word PDF) + 1;
3. builds `system-definitions/` to PDF with `SI_FIRST_PAGE` following on from that;
4. checks each methods PDF's first page number, and that its table of contents agrees with its bookmarks;
5. writes `supplementary-information/Supplementary_Information_combined.pdf`, with all internal links checked.

Options:

- `--no-build`: use the methods PDFs already built. The script stops if their page numbers don't start where they should (for example, if the Word document has changed length since they were built).
- `--methods1 PATH`, `--methods2 PATH`: use these PDFs instead.
- `--subtitle "..."`: add a line under "Supplementary Information" on the contents page (e.g. the paper's title).
- `-o PATH`: output file.

Built separately, without `SI_FIRST_PAGE`, each methods document keeps its usual numbering.

## How the page numbering works

- `docs/page-numbering.tex` (included by `docs/_quarto.yml`) reads `SI_FIRST_PAGE` with LuaLaTeX and passes it to KOMA-Script's `\maketitle[<first page>]`.
- `system-definitions/_ext/si_pdf.py` adds LaTeX to the preamble that numbers the title page `SI_FIRST_PAGE` and carries on in arabic numerals. This replaces the usual restarts: roman numerals for the contents, then 1 for the body. The same extension also restores the anchors for process and object definitions, which `sphinx_probs_rdf` drops. Without them the Process and Object indexes showed "??" in place of page numbers.
