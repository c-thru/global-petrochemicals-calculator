#!/usr/bin/env python3
"""Build the Sankey-based figures and their source data.

    Fig. 1            (a) system diagram, (b) overall Sankey
    Fig. 4a           primary-production Sankey with highlight boxes (panel; Fig. 4 is
                      assembled in make_figures.py together with panel b)
    Extended Data 1   detailed Sankeys: overview, feedstock, primary production
    Extended Data 2   detailed Sankeys: organic synthesis, lifecycle, end of life

The graphics are the hand-formatted SVGs in inputs/sankeys/.  The source data
are the tables of flows in data/sankeys/<name>.csv, made by floweaver from the
same definitions and flows (make_sankey_data.py).  All Sankeys show the
baseline scenario in the base year (2020; `time_index=0` in "Convert to JS.ipynb").

Usage:  python make_sankey_figures.py
"""

from __future__ import annotations

import pandas as pd

from figlib import DATA, OUTPUT, Sheet, write_source_data
from svgtools import (
    NODE_TITLE_PX, Placement, add_highlight_box, compose, load_sankey, load_system_diagram,
    outgoing_links,
    text_width_px, write_svg_and_pdf, _q,
)

WIDTH_MM = 183
GAP_MM = 4
SANKEYS = ["overall", "feedstock", "primary", "synthesis", "lifecycle", "eol"]
SANKEY_TITLES = {
    "overall": "Overview of the full system",
    "feedstock": "Feedstock preparation stage",
    "primary": "Primary chemical production stage",
    "synthesis": "Organic chemical synthesis stage",
    "lifecycle": "Polymer lifecycle (production, use and stock)",
    "eol": "End-of-life stage",
}
SCRIPT = "paper-figures/make_sankey_figures.py"
INPUTS_NOTE = ("Baseline 2020 flows from the model (data/sankeys/flows_2020.csv), tabulated by "
               "floweaver from the diagram definitions (data/sankeys/<diagram>.csv)")
SANKEY_NOTE = (
    "One row for each route flows take through the diagram: source, via any labelled "
    "waypoints, to the target. Baseline scenario, base year 2020."
)
TABLE_COLUMNS = {
    "source": "Where the flows start: a node of the diagram (as labelled), or (elsewhere)",
    "via": "Labelled waypoints the flows pass through, in order, separated by '; '",
    "target": "Where the flows end: a node of the diagram (as labelled), or (elsewhere)",
    "material": "Type of flow (link colour)",
    "value [Mt/yr]": "Mass flow [Mt per year]",
}

# Colours shared with Fig. 4b (make_figures.py) so boxes and bars correspond
# Ethanol: the Sankey's ethyl alcohol colour; naphtha flows: dark and light shades of
# the Sankey's fossil feedstock colour (#c29a3b).  CIE L* = 54, 34, 83, so the
# stacked bars stay distinguishable in greyscale.
FIG4_COLOURS = {
    "ethanol_to_ethylene": "#1b8f8e",
    "naphtha_to_ethylene": "#614d1d",
    "naphtha_to_btx": "#e1cd9c",
}
# The rows of the table (source, target prefix) in each Fig. 4a box
FIG4_HIGHLIGHT_ROWS = {
    "ethanol_to_ethylene": ("Ethanol", "Dehydration"),
    "naphtha_to_ethylene": ("Paraffins: Naphtha", "Steam cracking"),
    "naphtha_to_btx": ("Paraffins: Naphtha", "Reforming to BTX"),
}


def sankey_table(name):
    """The table of flows a diagram shows, from data/sankeys/ (values in Mt per year)."""
    t = pd.read_csv(DATA / "sankeys" / f"{name}.csv", keep_default_na=False)
    return t.assign(value=t["value"] / 1e6).rename(columns={"value": "value [Mt/yr]"})


def sankey_sheet(name, letter, table=None, columns=None):
    return Sheet(f"{letter}" if letter else name, sankey_table(name) if table is None else table,
                 f"{SANKEY_TITLES[name]}. {SANKEY_NOTE}", columns or TABLE_COLUMNS,
                 float_format="0.000")


# ---------------------------------------------------------------------------


def _node_title_bbox(panel, title):
    """Bounding box of a node's title text in the Sankey SVG (user units)."""
    for g in panel.root.iter(_q("g")):
        if g.get("class") != "node":
            continue
        t = g.find(_q("title"))
        if t is None or t.text != title:
            continue
        gx, gy = [float(v) for v in g.get("transform")[len("translate("):-1].split(",")]
        text = [el for el in g.iter(_q("text")) if "node-title" in el.get("class", "")][0]
        tx, ty = [float(v) for v in text.get("transform")[len("translate("):-1].split(",")]
        w = text_width_px(title, NODE_TITLE_PX)
        anchor = text.get("text-anchor", "start")
        x0 = gx + tx - {"start": 0, "middle": w / 2, "end": w}[anchor]
        y_mid = gy + ty
        return x0, y_mid - NODE_TITLE_PX * 0.55, w, NODE_TITLE_PX * 1.1
    raise KeyError(title)


def fig4a_panel():
    """Primary-production Sankey with the three Fig. 4 highlight boxes."""
    panel = load_sankey("primary")

    # Turquoise: the ethanol route (box around the "Ethanol" node label)
    x, y, w, h = _node_title_bbox(panel, "Ethanol")
    add_highlight_box(panel, x - 5, y - 4, w + 10, h + 8, FIG4_COLOURS["ethanol_to_ethylene"],
                      label="box_ethanol_to_ethylene")
    # Dark / light brown: naphtha going to steam cracking / to reforming, at the naphtha
    # split: its outputs from top to bottom are to steam cracking, then the two to
    # reforming (to toluene, to xylenes).  Outset on the outer edges; inset where the
    # two boxes meet, so their 5.5 px-wide strokes don't overlap.
    cracking, *reforming = outgoing_links(panel, "Naphtha →")
    assert len(reforming) == 2, "expected three bands out of the naphtha split"
    for key, bands, (top_pad, bottom_pad) in [("naphtha_to_ethylene", [cracking], (3, -3.5)),
                                              ("naphtha_to_btx", reforming, (-3.5, 3))]:
        x0 = bands[0]["x_source"]
        y0 = min(b["y_source_top"] for b in bands)
        y1 = max(b["y_source_bottom"] for b in bands)
        add_highlight_box(panel, x0 + 3, y0 - top_pad, 34, (y1 - y0) + top_pad + bottom_pad,
                          FIG4_COLOURS[key], label=f"box_{key}")
    return panel


def fig4a_sheet():
    t = sankey_table("primary")
    box = pd.Series("", index=t.index)
    for key, (source, target) in FIG4_HIGHLIGHT_ROWS.items():
        rows = (t["source"] == source) & t["target"].str.startswith(target)
        assert rows.any(), f"no rows for Fig. 4a box {key}"
        box[rows] = key
    t["highlight_box"] = box
    columns = {**TABLE_COLUMNS, "highlight_box": "Highlight box containing these flows (blank if none)"}
    return sankey_sheet("primary", "a", table=t, columns=columns)


# ---------------------------------------------------------------------------


def stack_sankeys(names, letters, width_mm=WIDTH_MM, max_height_mm=235):
    """Stack Sankeys vertically at a common scale (so the 200 Mt scale bars agree)."""
    panels = [load_sankey(n) for n in names]
    unit_mm = width_mm / max(p.width for p in panels)
    total_h = sum(p.height for p in panels) * unit_mm + GAP_MM * (len(panels) - 1)
    if total_h > max_height_mm:
        unit_mm *= (max_height_mm - GAP_MM * (len(panels) - 1)) / (total_h - GAP_MM * (len(panels) - 1))
    placements, y = [], 0.0
    for p, letter in zip(panels, letters):
        pl = Placement(p, x_mm=0, y_mm=y, width_mm=p.width * unit_mm, label=letter)
        placements.append(pl)
        y += pl.height_mm + GAP_MM
    return compose(placements, width_mm, y - GAP_MM), unit_mm


def fig1():
    system = load_system_diagram()
    overall = load_sankey("overall")
    w_a = 112  # system diagram width: keeps its text at ~7 pt
    pa = Placement(system, x_mm=(WIDTH_MM - w_a) / 2, y_mm=0, width_mm=w_a, label="a",
                   label_dx_mm=-(WIDTH_MM - w_a) / 2)
    pb = Placement(overall, x_mm=0, y_mm=pa.height_mm + GAP_MM, width_mm=WIDTH_MM, label="b")
    root = compose([pa, pb], WIDTH_MM, pb.y_mm + pb.height_mm)
    write_svg_and_pdf(root, OUTPUT / "Fig1")
    write_source_data(
        OUTPUT / "Fig1_source_data.xlsx", "Figure 1",
        "System definition and overall material flows",
        "(a) Schematic of the modelled system (no underlying data). "
        "(b) Sankey diagram of the full system, baseline scenario in 2020.",
        [sankey_sheet("overall", "b")],
        inputs=[INPUTS_NOTE], script=SCRIPT,
    )
    print(f"Fig1: system diagram text ~{45.8 * w_a / system.width / 25.4 * 72:.1f} pt; "
          f"Sankey node titles ~{NODE_TITLE_PX * WIDTH_MM / overall.width / 25.4 * 72:.1f} pt")


def extended_data(num, names, letters):
    root, unit_mm = stack_sankeys(names, letters)
    write_svg_and_pdf(root, OUTPUT / f"ED_Fig{num}")
    sheets = [sankey_sheet(n, l) for n, l in zip(names, letters)]
    write_source_data(
        OUTPUT / f"ED_Fig{num}_source_data.xlsx", f"Extended Data Figure {num}",
        "Detailed Sankey diagrams (baseline, 2020)",
        "; ".join(f"({l}) {SANKEY_TITLES[n]}" for n, l in zip(names, letters))
        + ". Baseline scenario in 2020; mass flows in Mt per year.",
        sheets, inputs=[INPUTS_NOTE], script=SCRIPT,
    )
    print(f"ED Fig {num}: node titles ~{NODE_TITLE_PX * unit_mm / 25.4 * 72:.1f} pt")


def main():
    fig1()
    extended_data(1, ["overall", "feedstock", "primary"], "abc")
    extended_data(2, ["synthesis", "lifecycle", "eol"], "abc")
    # Panel preview of Fig. 4a on its own (the full Fig. 4 is built by make_figures.py)
    panel = fig4a_panel()
    write_svg_and_pdf(compose([Placement(panel, 0, 0, WIDTH_MM)], WIDTH_MM,
                              WIDTH_MM * panel.aspect), OUTPUT / "panels" / "Fig4a")


if __name__ == "__main__":
    main()
