#!/usr/bin/env python3
"""Weave the Sankey diagrams and tabulate the flows they show (needs floweaver 3).

Reads the baseline 2020 flows (data/sankeys/flows_2020.csv, written by
`extract_data.py --only sankey_flows`) and the diagram definitions in
model/sankey_definitions.py, and writes, for each diagram, to data/sankeys/:

    <name>.json   the woven diagram (a sankey-diagram document)
    <name>.csv    its table of flows: one row per route through the diagram
                  (source, via, target, material, value [t/yr]), labelled as drawn

These committed files are what make_sankey_figures.py turns into source data,
so this script is only needed to regenerate them.  It needs floweaver 3, which
is in development (not yet released).  Nothing else in paper-figures/ imports
floweaver.

Usage:  python make_sankey_data.py
"""

from __future__ import annotations

import json
import sys
import warnings
from pathlib import Path

import pandas as pd

HERE = Path(__file__).resolve().parent
MODEL_DIR = HERE.parent / "model"
OUT = HERE / "data" / "sankeys"

DIAGRAMS = {
    "overall": "sdd_overall",
    "feedstock": "sdd_feedstock",
    "primary": "sdd_primary",
    "synthesis": "sdd_chemical_synthesis",
    "lifecycle": "sdd_lifecycle",
    "eol": "sdd_eol",
}


def floweaver_3():
    try:
        import floweaver
    except ImportError:
        floweaver = None
    if floweaver is None or not floweaver.__version__.startswith("3"):
        found = "not installed" if floweaver is None else f"version {floweaver.__version__}"
        sys.exit(
            f"make_sankey_data.py needs floweaver 3 (found: {found})."
        )
    return floweaver


def main():
    floweaver = floweaver_3()
    sys.path.insert(0, str(MODEL_DIR))
    with warnings.catch_warnings():
        # floweaver 3 reads floweaver 2 definitions, with deprecation warnings
        warnings.simplefilter("ignore", DeprecationWarning)
        import sankey_definitions as defs

        flows = pd.read_csv(OUT / "flows_2020.csv")
        for name, attr in DIAGRAMS.items():
            diagram = floweaver.weave(getattr(defs, attr), flows, palette=defs.palette)
            doc = diagram.to_json()
            (OUT / f"{name}.json").write_text(json.dumps(doc, indent=1) + "\n")
            table = floweaver.table(diagram)
            table.to_csv(OUT / f"{name}.csv", index=False, float_format="%.12g")
            print(f"  {name:10s} {len(doc['links']):4d} links, table {len(table):4d} rows")


if __name__ == "__main__":
    main()
