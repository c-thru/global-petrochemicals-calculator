"""Shared helpers for the paper figures: style, sizes, provenance, and source-data workbooks.

Figures are sized to the Nature column widths, use Arial/Helvetica (falling back
to the metrically-identical Liberation Sans where Arial is not installed), and
keep text editable in PDF/SVG output.

"""

from __future__ import annotations

import datetime
import os
import subprocess
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
REPO = HERE.parent
INPUTS = HERE / "inputs"
# Overridable, e.g. to test the scripts on a reduced enumeration without
# touching the committed data/outputs
DATA = Path(os.environ.get("PAPER_FIGURES_DATA", HERE / "data"))
OUTPUT = Path(os.environ.get("PAPER_FIGURES_OUTPUT", HERE / "output"))

MM = 1 / 25.4  # inches per mm
SINGLE_COL = 89 * MM
DOUBLE_COL = 183 * MM
MAX_HEIGHT = 170 * MM  # leaves room for the legend on a full page

FONT_STACK = ["Arial", "Helvetica", "Liberation Sans", "DejaVu Sans"]
CSS_FONT_STACK = "Arial, Helvetica, 'Liberation Sans', sans-serif"


def git_commit() -> str:
    """Short hash of HEAD, with a '+dirty' suffix if there are uncommitted changes."""
    try:
        rev = subprocess.check_output(
            ["git", "rev-parse", "--short", "HEAD"], cwd=REPO, text=True
        ).strip()
        dirty = subprocess.run(
            ["git", "diff", "--quiet", "HEAD", "--", "model", "paper-figures/inputs"],
            cwd=REPO,
        ).returncode
        return rev + ("+dirty" if dirty else "")
    except Exception:  # noqa: BLE001 - provenance is best-effort
        return "unknown"


# ---------------------------------------------------------------------------
# Matplotlib style
# ---------------------------------------------------------------------------

PALETTE = {
    "blue": "#4269D0",
    "orange": "#EF8A17",
    "green": "#3CA951",
    "red": "#D62728",
    "grey": "#7F7F7F",
    "purple": "#A463F2",
    "brown": "#9C6B4E",
}


def available_font():
    """First font of FONT_STACK that matplotlib can find."""
    from matplotlib import font_manager

    names = {f.name for f in font_manager.fontManager.ttflist}
    return next(f for f in FONT_STACK if f in names)


def use_style():
    import matplotlib as mpl

    font = available_font()
    mpl.rcParams.update(
        {
            # Superscripts etc. (e.g. "yr$^{-1}$") in the same font as other text
            "mathtext.fontset": "custom",
            "mathtext.rm": font,
            "mathtext.it": f"{font}:italic",
            "mathtext.bf": f"{font}:bold",
            "mathtext.sf": font,
            "mathtext.cal": font,
            "mathtext.default": "regular",
        }
    )
    mpl.rcParams.update(
        {
            "font.family": "sans-serif",
            "font.sans-serif": FONT_STACK,
            "font.size": 7,
            "axes.titlesize": 7,
            "axes.labelsize": 7,
            "xtick.labelsize": 6,
            "ytick.labelsize": 6,
            "legend.fontsize": 6,
            "legend.frameon": False,
            "axes.linewidth": 0.5,
            "axes.edgecolor": "#333333",
            "axes.spines.top": False,
            "axes.spines.right": False,
            "axes.grid": True,
            "grid.color": "#E5E5E5",
            "grid.linewidth": 0.4,
            "axes.axisbelow": True,
            "xtick.major.width": 0.5,
            "ytick.major.width": 0.5,
            "xtick.major.size": 2.5,
            "ytick.major.size": 2.5,
            "lines.linewidth": 1.0,
            "patch.linewidth": 0.5,
            "savefig.dpi": 300,
            "figure.dpi": 150,
            # Keep text as text (editable) in vector output
            "pdf.fonttype": 42,
            "ps.fonttype": 42,
            "svg.fonttype": "none",
            "svg.hashsalt": "cthru",  # deterministic SVG ids
        }
    )


def panel_label(ax, letter, x=-0.12, y=1.02, **kwargs):
    """Nature-style bold lower-case panel label at the top-left of an axes."""
    ax.text(
        x, y, letter, transform=ax.transAxes, fontsize=8, fontweight="bold",
        va="bottom", ha="left", **kwargs,
    )


def save_figure(fig, name, formats=("pdf", "svg", "png")):
    OUTPUT.mkdir(parents=True, exist_ok=True)
    paths = []
    for fmt in formats:
        path = OUTPUT / f"{name}.{fmt}"
        kwargs = {"metadata": {"CreationDate": None}} if fmt == "pdf" else {}
        if fmt == "svg":
            kwargs = {"metadata": {"Date": None}}
        fig.savefig(path, **kwargs)
        paths.append(path)
    return paths


# ---------------------------------------------------------------------------
# Source data workbooks
# ---------------------------------------------------------------------------


@dataclass
class Sheet:
    """One sheet (normally one panel) of a source-data workbook."""

    name: str
    data: pd.DataFrame
    description: str
    columns: dict[str, str] = field(default_factory=dict)  # column -> meaning (incl. units)
    float_format: str = "0.000"


def _excel_safe(df: pd.DataFrame) -> pd.DataFrame:
    df = df.copy()
    if any(n is not None for n in df.index.names):
        df = df.reset_index()  # named index levels become columns
    else:
        df = df.reset_index(drop=True)
    df.columns = [str(c) for c in df.columns]
    return df


def write_source_data(
    path: Path | str,
    figure: str,
    title: str,
    description: str,
    sheets: list[Sheet],
    inputs: list[str] | None = None,
    script: str | None = None,
):
    """Write a simple, clearly-formatted source-data workbook.

    The first sheet ("README") describes the figure, its provenance, and every
    data sheet and column.  Each subsequent sheet is a plain rectangular table
    with a single bold header row (frozen), no merged cells, and units in the
    column descriptions.
    """
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font, PatternFill
    from openpyxl.utils import get_column_letter

    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)

    wb = Workbook()
    ws = wb.active
    ws.title = "README"
    bold = Font(bold=True)
    head_fill = PatternFill("solid", fgColor="DDDDDD")
    wrap = Alignment(wrap_text=True, vertical="top")

    rows = [
        ("Figure", figure),
        ("Title", title),
        ("Description", description),
        ("Generated by", script or ""),
        ("Model code version (git commit)", git_commit()),
        ("Input data", "; ".join(inputs or [])),
        ("Generated on", datetime.date.today().isoformat()),
    ]
    for r, (k, v) in enumerate(rows, start=1):
        ws.cell(r, 1, k).font = bold
        ws.cell(r, 2, v).alignment = wrap

    r = len(rows) + 2
    ws.cell(r, 1, "Sheets").font = Font(bold=True, size=12)
    r += 1
    for sheet in sheets:
        ws.cell(r, 1, sheet.name).font = bold
        ws.cell(r, 2, sheet.description).alignment = wrap
        r += 1
        for col, meaning in sheet.columns.items():
            ws.cell(r, 1, f"    {col}")
            ws.cell(r, 2, meaning).alignment = wrap
            r += 1
        r += 1
    ws.column_dimensions["A"].width = 38
    ws.column_dimensions["B"].width = 110

    for sheet in sheets:
        if len(sheet.name) > 31:
            raise ValueError(f"Sheet name too long for Excel: {sheet.name!r}")
        df = _excel_safe(sheet.data)
        missing = [c for c in df.columns if c not in sheet.columns]
        if missing:
            raise ValueError(f"Sheet {sheet.name!r}: undocumented columns {missing}")
        ws = wb.create_sheet(sheet.name)
        for j, col in enumerate(df.columns, start=1):
            c = ws.cell(1, j, col)
            c.font = bold
            c.fill = head_fill
            c.alignment = Alignment(wrap_text=True, vertical="top")
        for i, row in enumerate(df.itertuples(index=False), start=2):
            for j, v in enumerate(row, start=1):
                if isinstance(v, (np.floating, float)):
                    v = None if np.isnan(v) else float(v)
                elif isinstance(v, np.integer):
                    v = int(v)
                elif isinstance(v, np.bool_):
                    v = bool(v)
                cell = ws.cell(i, j, v)
                if isinstance(v, float):
                    cell.number_format = sheet.float_format
        ws.freeze_panes = "A2"
        for j, col in enumerate(df.columns, start=1):
            sample = [str(col)] + [str(x) for x in df.iloc[:200, j - 1].tolist()]
            width = min(60, max(8, max(len(s) for s in sample) + 2))
            ws.column_dimensions[get_column_letter(j)].width = width

    wb.save(path)
    return path
