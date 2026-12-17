#!/usr/bin/env python3
"""Make the matplotlib-based paper figures and their source-data workbooks.

Reads the compact tables in data/ (written by extract_data.py) and writes, to
output/, for each figure: <name>.pdf, <name>.svg, <name>.png and
<name>_source_data.xlsx.

    Fig. 2   solution space over time and contributions by stage
    Fig. 3   lever sensitivity (GHG emissions)
    Fig. 4   (a) primary production Sankey with highlights, (b) effect of bioethanol capacity
    Fig. 5   lever settings required to reach emissions limits
    Fig. 6   feedstock use under emissions limits
    ED 3     solution space over time: GHG, biomass and fossil feedstock
    ED 4     lever sensitivity: GHG, fossil and biomass feedstock
    ED 5     capacity changes vs polymer production emissions
    ED 6     capacity changes by process
    ED 7     feedstock composition under emissions limits

Usage:  python make_figures.py [fig2 fig3 ...]
"""

from __future__ import annotations

import json
import re
import sys

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402
from matplotlib.lines import Line2D  # noqa: E402
from matplotlib.patches import Patch, Polygon  # noqa: E402

from figlib import (  # noqa: E402
    DATA, DOUBLE_COL, MM, OUTPUT, PALETTE, Sheet, panel_label, save_figure,
    use_style, write_source_data,
)

SCRIPT = "paper-figures/make_figures.py"
ENUM_INPUT = ("Enumerated model results outputs/enumerated_results_{t}.parquet "
              "(Zenodo dataset), reduced by paper-figures/extract_data.py")
DEMANDONLY_INPUT = "outputs/enumerated_results_{t}_demandonly.parquet"
YEARS = list(range(2020, 2051, 5))
RASTER_DPI = 600

# Interpretation of the elementary effects / solution space, used in several READMEs
ENUMERATION_NOTE = (
    "The solution space comprises every combination of the lowest and highest level of each "
    "lever (2^19 = 524,288 combinations), evaluated for each year 2020-2050."
)


# Horizontal box plots: matplotlib >= 3.10 uses `orientation`, earlier versions `vert`
HORIZONTAL = ({"orientation": "horizontal"}
              if tuple(int(v) for v in matplotlib.__version__.split(".")[:2]) >= (3, 10)
              else {"vert": False})


def read(name):
    return pd.read_csv(DATA / f"{name}.csv")


def read_meta(name):
    p = DATA / f"{name}.json"
    return json.loads(p.read_text()) if p.exists() else {}


def lever_levels():
    return read("levers")


# ---------------------------------------------------------------------------
# Ensemble ("solution space over time") panels
# ---------------------------------------------------------------------------


# Histograms in the "solution space over time" panels: opaque, so they are not
# muddied by the dense trajectories drawn underneath
HIST_COLOUR = "#3D86E0"


def draw_trajectories(ax, x, lines, ylim, line_alpha, line_width_frac=0.004, ny=500, nx_per_segment=80,
                      colour=(0, 0, 0)):
    """Draw many faint piecewise-linear trajectories as one density image.

    Drawing thousands of nearly-transparent lines directly doesn't work: at
    alpha ~0.005 each line rounds to zero opacity in an 8-bit raster, so they
    vanish (or come out patchy) depending on the renderer.  Instead, count how
    many trajectories cross each pixel, and give it the opacity that many
    overlapping lines of opacity `line_alpha` would have: 1 - (1 - a)^n.
    The result is a single image that renders the same in PDF, SVG and PNG.

    `lines` is (n_points, n_trajectories), with x positions `x`.  Each line is
    treated as `line_width_frac` of the y range thick.
    """
    y0, y1 = ylim
    nx = nx_per_segment * (len(x) - 1)
    xs = np.linspace(x[0], x[-1], nx + 1)
    # y of every trajectory at every column edge (linear between the yearly points)
    ys = np.vstack([np.interp(xs, x, lines[:, k]) for k in range(lines.shape[1])])  # (n_traj, nx+1)
    lo = np.minimum(ys[:, :-1], ys[:, 1:])
    hi = np.maximum(ys[:, :-1], ys[:, 1:])
    half = line_width_frac * (y1 - y0) / 2
    to_bin = lambda v: np.clip(((v - y0) / (y1 - y0) * ny).astype(int), 0, ny)  # noqa: E731
    i_lo, i_hi = to_bin(lo - half), to_bin(hi + half)
    # Each trajectory covers rows i_lo..i_hi in each column: accumulate with a difference array
    diff = np.zeros((ny + 1, nx), dtype=np.int32)
    cols = np.broadcast_to(np.arange(nx), i_lo.shape)
    np.add.at(diff, (i_lo.ravel(), cols.ravel()), 1)
    np.add.at(diff, (np.minimum(i_hi + 1, ny).ravel(), cols.ravel()), -1)
    counts = np.cumsum(diff, axis=0)[:ny]
    opacity = 1 - (1 - line_alpha) ** counts
    rgba = np.zeros((ny, nx, 4))
    rgba[..., :3] = matplotlib.colors.to_rgb(colour)
    rgba[..., 3] = opacity
    ax.imshow(rgba, extent=(x[0], x[-1], y0, y1), origin="lower", aspect="auto",
              interpolation="bilinear", zorder=1)


def plot_ensemble(ax, traj, hist, summary, ylabel=None, line_alpha=0.01, show_baseline_label=True,
                  lowest=False, jitter=0.0, ylim=None, negative_shading=True, seed=0):
    """Faint trajectories + per-year histograms (as in the original 'scenarios over time' plots).

    x positions: year i is drawn at i/7 (axes run 0..1); each year's histogram
    extends to the right, scaled so its largest bin is 1/10 of the axes width.
    """
    x = np.arange(len(YEARS)) / len(YEARS)
    lines = traj[[str(y) for y in YEARS]].to_numpy().T
    if jitter:
        rng = np.random.default_rng(seed)
        lines = lines.copy()
        lines[1:] += rng.standard_normal(lines[1:].shape) * jitter
    if ylim is None:
        ylim = (np.nanmin(lines), np.nanmax(lines))
    draw_trajectories(ax, x, lines, ylim, line_alpha)

    for i, year in enumerate(YEARS):
        h = hist[hist.year == year]
        if h["count"].max() > 0:
            w = h["count"] / h["count"].max() * 0.1
            ax.barh((h.bin_lower + h.bin_upper) / 2, w, left=x[i], height=(h.bin_upper - h.bin_lower),
                    color=HIST_COLOUR, lw=0, zorder=2)
        s = summary[summary.year == year].iloc[0]
        ax.plot([x[i], x[i]], [s["min"], s["max"]], color=HIST_COLOUR, lw=0.6, marker="_", ms=3, zorder=2)

    ax.plot(x, summary["baseline"], color=PALETTE["red"], lw=1.2, marker="o", ms=2.5, zorder=5)
    if show_baseline_label:
        ax.annotate("Baseline", xy=(x[-1], summary["baseline"].iloc[-1]), xytext=(5, 0),
                    textcoords="offset points", color=PALETTE["red"], va="center", fontsize=6)
    if lowest:
        ax.plot(x, summary["lowest_emissions_scenario"], color=PALETTE["green"], lw=1.2, zorder=5)
    ax.set_xlim(0, 1)
    if ylim:
        ax.set_ylim(*ylim)
    if negative_shading:
        lo = ax.get_ylim()[0]
        if lo < 0:
            ax.axhspan(lo, 0, color=PALETTE["green"], alpha=0.12, lw=0)
    ax.set_xticks(x)
    ax.set_xticklabels([str(y) for y in YEARS], rotation=0)
    ax.grid(axis="x", visible=False)
    if ylabel:
        ax.set_ylabel(ylabel)


ENSEMBLE_COLUMNS_TRAJ = {
    "quantity": "Quantity plotted",
    "subset": "Part of the solution space",
    "solution_index": "Row of the solution in the enumerated results (0 = baseline)",
    **{str(y): f"Value in {y}" for y in YEARS},
}
ENSEMBLE_COLUMNS_HIST = {
    "quantity": "Quantity plotted",
    "subset": "Part of the solution space",
    "year": "Year",
    "bin_lower": "Lower edge of histogram bin",
    "bin_upper": "Upper edge of histogram bin",
    "count": "Number of solutions in the bin",
}
ENSEMBLE_COLUMNS_SUMMARY = {
    "quantity": "Quantity plotted",
    "subset": "Part of the solution space",
    "year": "Year",
    "n_solutions": "Number of solutions",
    "min": "Minimum over solutions",
    "max": "Maximum over solutions",
    "baseline": "Baseline scenario (all levers at level 1)",
}


# ---------------------------------------------------------------------------
# Stacked contributions with non-overlapping end labels
# ---------------------------------------------------------------------------

CONTRIB_COLOURS = {
    "Feedstock": "#9C6B4E",
    "Biomass": "#3CA951",
    "Hydrogen production": "#A463F2",
    "Primary chemicals": "#4269D0",
    "Downstream chemicals": "#97BBF5",
    "Fertiliser production": "#FF725C",
    "Polymer end-of-life": "#EFB118",
    "Fertiliser use": "#FF8AB7",
}


def _spread(ys, min_gap):
    """Move label positions apart to at least `min_gap`, keeping their order and mean."""
    ys = np.array(ys, dtype=float)
    order = np.argsort(ys)
    y = ys[order].copy()
    for _ in range(200):
        moved = False
        for i in range(1, len(y)):
            if y[i] - y[i - 1] < min_gap:
                d = (min_gap - (y[i] - y[i - 1])) / 2
                y[i - 1] -= d
                y[i] += d
                moved = True
        if not moved:
            break
    out = np.empty_like(y)
    out[order] = y
    return out


def plot_contributions(ax, df, min_width=0.0):
    """df: index year, columns stages (GtCO2e).  Stack positive and negative parts separately."""
    years = df.index.to_numpy()
    pos_base = np.zeros(len(years))
    neg_base = np.zeros(len(years))
    label_targets = []
    for stage in df.columns:
        v = df[stage].to_numpy()
        colour = CONTRIB_COLOURS[stage]
        if (v >= 0).all():
            lo, hi = pos_base, pos_base + v
            pos_base = hi
        else:
            lo, hi = neg_base + v, neg_base
            neg_base = lo
        ax.fill_between(years, lo, hi, color=colour, alpha=0.85, lw=0)
        if abs(v[-1]) > min_width:
            label_targets.append((stage, (lo[-1] + hi[-1]) / 2, colour))
    total = df.sum(axis=1).to_numpy()
    ax.plot(years, total, color="k", lw=1.2)
    ax.axhline(0, color="k", lw=0.4)
    ax.set_xlim(years[0], years[-1])

    if label_targets:
        ylim = ax.get_ylim()
        gap = 0.075 * (ylim[1] - ylim[0])
        ys = _spread([t[1] for t in label_targets], gap)
        # keep the labels within the height of the axes (clear of the x tick labels)
        lo_lim, hi_lim = ylim[0] + gap / 2, ylim[1] - gap / 2
        if ys.min() < lo_lim:
            ys = ys + (lo_lim - ys.min())
        if ys.max() > hi_lim:
            ys = ys - (ys.max() - hi_lim)
        for (stage, y0, colour), y in zip(label_targets, ys):
            ax.annotate(stage, xy=(years[-1], y0), xytext=(years[-1] + 1.2, y), textcoords="data",
                        color=colour, fontsize=6, va="center", annotation_clip=False,
                        arrowprops=dict(arrowstyle="-", color=colour, lw=0.5, shrinkA=0, shrinkB=0,
                                        relpos=(0, 0.5)))  # leader joins the left end of the label
    return total


# ---------------------------------------------------------------------------
# Fig. 2
# ---------------------------------------------------------------------------


def fig2():
    traj, hist, summ = read("fig2_trajectories"), read("fig2_histograms"), read("fig2_summary")
    contrib = read("fig2_contributions")
    meta = read_meta("fig2_summary")

    fig = plt.figure(figsize=(DOUBLE_COL, 125 * MM))
    gs = fig.add_gridspec(2, 3, height_ratios=[1, 1], hspace=0.45, wspace=0.18,
                          left=0.07, right=0.985, top=0.95, bottom=0.07)
    titles = {
        "GHG_total": "Total system emissions",
        "GHG_excl_fertiliser_use": "... excluding fertiliser use",
        "GHG_excl_fertiliser_use_eol": "... and excluding end-of-life",
    }
    axes = []
    for j, (q, title) in enumerate(titles.items()):
        ax = fig.add_subplot(gs[0, j], sharey=axes[0] if axes else None)
        sel = lambda d: d[d.quantity == q]  # noqa: E731
        plot_ensemble(ax, sel(traj), sel(hist), sel(summ), lowest=True, show_baseline_label=False,
                      ylim=(-0.5, 6.2),
                      ylabel="GHG emissions (GtCO$_2$e yr$^{-1}$)" if j == 0 else None)
        ax.set_title(title, loc="left")
        ax.set_xlabel("Year")
        if j:
            plt.setp(ax.get_yticklabels(), visible=False)
        panel_label(ax, "abc"[j], x=-0.2 if j == 0 else -0.06)
        axes.append(ax)
    axes[0].set_ylim(-0.5, 6.2)
    axes[2].legend(handles=[
        Line2D([], [], color=PALETTE["red"], marker="o", ms=2.5, lw=1.2, label="Baseline"),
        Line2D([], [], color=PALETTE["green"], lw=1.2, label="Lowest-emissions scenario"),
        Patch(color=HIST_COLOUR, label="Distribution of solutions"),
    ], loc="upper right", frameon=True, facecolor="white", edgecolor="none", framealpha=1)

    ax_d = fig.add_subplot(gs[1, 0:1])
    ax_e = fig.add_subplot(gs[1, 1:2], sharey=ax_d)
    for ax, scen, title in ((ax_d, "baseline", "Contributions: baseline scenario"),
                            (ax_e, "lowest_emissions", "Contributions: lowest-emissions scenario")):
        d = contrib[contrib.scenario == scen].pivot(index="year", columns="stage", values="emissions_GtCO2e")
        d = d[[c for c in CONTRIB_COLOURS if c in d.columns]]
        ax.set_ylim(-0.6, 5.2)
        plot_contributions(ax, d, min_width=0.02)
        ax.set_title(title, loc="left")
        ax.set_xlabel("Year")
        if scen == "lowest_emissions":
            excl = d.drop(columns=["Fertiliser use"]).sum(axis=1)
            ax.plot(d.index, excl, color="k", lw=1.0, ls="--")
            ax.legend(handles=[Line2D([], [], color="k", lw=1.2, label="Net emissions"),
                               Line2D([], [], color="k", lw=1.0, ls="--", label="Net excl. fertiliser use")],
                      loc="upper right")
        else:
            ax.legend(handles=[Line2D([], [], color="k", lw=1.2, label="Net emissions")], loc="upper left")
    ax_d.set_ylabel("GHG emissions (GtCO$_2$e yr$^{-1}$)")
    plt.setp(ax_e.get_yticklabels(), visible=False)
    # Move bottom panels to leave room for the end labels
    pos_d, pos_e = ax_d.get_position(), ax_e.get_position()
    w = pos_d.width * 1.05
    ax_d.set_position([pos_d.x0, pos_d.y0, w, pos_d.height])
    ax_e.set_position([pos_d.x0 + w + 0.17, pos_e.y0, w, pos_e.height])
    panel_label(ax_d, "d", x=-0.2)
    panel_label(ax_e, "e", x=-0.06)
    save_figure(fig, "Fig2")
    plt.close(fig)

    i_min = meta.get("lowest_emissions_solution_index")
    levels = meta.get("lowest_emissions_levels", {})
    lv = lever_levels()
    lowest_desc = pd.DataFrame([
        {"lever_id": k, "lever_label": lv.loc[lv.lever_id == k, "lever_label"].iloc[0],
         "level_id": v,
         "level_label": lv.loc[(lv.lever_id == k) & (lv.level_id.astype(str) == str(v)), "level_label"].iloc[0]}
        for k, v in levels.items()
    ]) if levels else pd.DataFrame(columns=["lever_id", "lever_label", "level_id", "level_label"])

    summ_cols = {**ENSEMBLE_COLUMNS_SUMMARY,
                 "lowest_emissions_scenario": "Scenario with the lowest total emissions in 2050 (green line)"}
    units = " Units: GtCO2e per year."
    write_source_data(
        OUTPUT / "Fig2_source_data.xlsx", "Figure 2", "Range of the solution space over time",
        "(a-c) Distribution of GHG emissions across the solution space, 2020-2050, for three "
        "system boundaries: (a) whole system, (b) excluding fertiliser use, (c) also excluding "
        "polymer end-of-life. Faint lines are every k-th solution (so that about 8,000 are drawn); "
        "histograms show all solutions. (d, e) Contributions to emissions by stage in the baseline "
        "and lowest-emissions scenarios. " + ENUMERATION_NOTE,
        [
            Sheet("a-c summary", summ, "Per-year range, baseline and lowest-emissions scenario." + units,
                  summ_cols),
            Sheet("a-c histograms", hist, "Per-year histograms of all solutions (bin width 0.1 GtCO2e)."
                  + units, ENSEMBLE_COLUMNS_HIST),
            Sheet("a-c trajectories", traj, "Individual solutions drawn as faint lines." + units,
                  ENSEMBLE_COLUMNS_TRAJ),
            Sheet("d-e contributions", contrib, "Emissions by stage." + units,
                  {"scenario": "baseline or lowest_emissions",
                   "year": "Year", "stage": "Stage of the system",
                   "emissions_GtCO2e": "GHG emissions [GtCO2e per year] (negative = net removal)"}),
            Sheet("lowest-emissions levers", lowest_desc,
                  f"Lever settings of the lowest-emissions scenario (solution index {i_min}).",
                  {"lever_id": "Lever id", "lever_label": "Lever", "level_id": "Level",
                   "level_label": "Level description"}),
        ],
        inputs=[ENUM_INPUT], script=SCRIPT,
    )


# ---------------------------------------------------------------------------
# Fig. 3 and ED Fig. 4: lever sensitivity
# ---------------------------------------------------------------------------

SENS_COLUMNS = {
    "output": "Model output",
    "units": "Units of the effect",
    "lever_id": "Lever id",
    "lever_label": "Lever",
    "from_level": "Lever level the change starts from",
    "to_level": "Lever level the change goes to",
    "one_at_a_time": "Effect with all other levers at baseline (dot)",
    "n": "Number of combinations of the other levers",
    "min": "Minimum effect (left whisker)",
    "q1": "25th percentile (box)",
    "median": "Median (line)",
    "q3": "75th percentile (box)",
    "max": "Maximum effect (right whisker)",
    "mean": "Mean effect",
    "mean_abs": "Mean absolute effect (Morris mu*)",
    "std": "Standard deviation of the effect (Morris sigma)",
}


def _bxp(ax, rows, positions, manage_ticks=True):
    stats = [{"label": r.lever_label, "whislo": r["min"], "q1": r["q1"],
              "med": r["median"], "q3": r["q3"], "whishi": r["max"]} for _, r in rows.iterrows()]
    ax.bxp(stats, positions=positions, showfliers=False, **HORIZONTAL, widths=0.6,
           patch_artist=True, manage_ticks=manage_ticks,
           boxprops=dict(facecolor="#DCE3F5", edgecolor="#333333", lw=0.5),
           medianprops=dict(color="#333333", lw=0.8),
           whiskerprops=dict(lw=0.5), capprops=dict(lw=0.5))
    ax.plot(rows.one_at_a_time, positions, "o", color=PALETTE["orange"], ms=2.5, zorder=5,
            label="Effect with all\nother levers at baseline")
    ax.axvline(0, color="k", lw=0.4)
    ax.grid(axis="y", visible=False)


def fig3():
    s = read("sensitivity")
    ghg = s[s.output == "GHG_total"].sort_values("one_at_a_time", ascending=False).reset_index(drop=True)
    fig, ax = plt.subplots(figsize=(120 * MM, 75 * MM), layout="constrained")
    _bxp(ax, ghg, np.arange(1, len(ghg) + 1))
    ax.set_xlabel("Change in 2050 GHG emissions from the lowest to the highest\nlevel of each lever (GtCO$_2$e yr$^{-1}$)")
    # extra room on the right for the legend, clear of the data
    lo, hi = ax.get_xlim()
    ax.set_xlim(lo, hi + 0.25 * (hi - lo))
    ax.xaxis.set_major_locator(matplotlib.ticker.MultipleLocator(0.5))
    ax.legend(loc="upper right", frameon=True, facecolor="white", edgecolor="none", framealpha=1)
    save_figure(fig, "Fig3")
    plt.close(fig)
    write_source_data(
        OUTPUT / "Fig3_source_data.xlsx", "Figure 3", "Sensitivity of 2050 emissions to each lever",
        "For each lever, the change in total 2050 GHG emissions when the lever is moved from its "
        "lowest to its highest level, for every combination of the other levers (elementary "
        "effects). Boxes: interquartile range; line: median; whiskers: full range; dot: effect "
        "with all other levers at baseline. " + ENUMERATION_NOTE,
        [Sheet("data", ghg, "One row per lever, in the order plotted (bottom to top).", SENS_COLUMNS)],
        inputs=[ENUM_INPUT + " (2050)"], script=SCRIPT,
    )


def ed4():
    s = read("sensitivity")
    order = s[s.output == "GHG_total"].sort_values("one_at_a_time", ascending=False).lever_id.tolist()
    pos = {lever: i + 1 for i, lever in enumerate(order)}
    fig, axes = plt.subplots(1, 3, figsize=(DOUBLE_COL, 85 * MM), sharey=True, layout="constrained")
    titles = {"GHG_total": "GHG emissions (GtCO$_2$e yr$^{-1}$)",
              "fossil_feedstock": "Fossil feedstock (Mt yr$^{-1}$)",
              "biomass_feedstock": "Biomass feedstock (Mt yr$^{-1}$)"}
    sheets = []
    for j, (ax, (out, title)) in enumerate(zip(axes, titles.items())):
        d = s[s.output == out].set_index("lever_id").loc[order].reset_index()
        has_effect = (d["min"].abs() > 0) | (d["max"].abs() > 0)
        dd = d[has_effect]
        _bxp(ax, dd, [pos[l] for l in dd.lever_id], manage_ticks=False)
        ax.set_xlabel(title)
        panel_label(ax, "abc"[j], x=-0.05 if j else -0.9)
        sheets.append(Sheet(f"{'abc'[j]} {out}"[:31], d,
                            f"Effect of each lever on 2050 {out.replace('_', ' ')} (levers with no effect "
                            "at all are not drawn).", SENS_COLUMNS))
    # Shared y axis: set the lever labels once, after all panels are drawn
    lab = s[s.output == "GHG_total"].set_index("lever_id").lever_label
    axes[0].set_yticks(range(1, len(order) + 1))
    axes[0].set_yticklabels([lab[l] for l in order])
    axes[0].set_ylim(0.3, len(order) + 0.7)
    fig.supxlabel("Change in 2050 value from the lowest to the highest level of each lever", fontsize=7)
    handles, labels = axes[0].get_legend_handles_labels()
    fig.legend(handles[:1], labels[:1], loc="outside upper right")
    save_figure(fig, "ED_Fig4")
    plt.close(fig)
    write_source_data(
        OUTPUT / "ED_Fig4_source_data.xlsx", "Extended Data Figure 4",
        "Sensitivity of emissions and feedstock use to each lever",
        "Elementary effects of each lever on 2050 (a) GHG emissions, (b) fossil feedstock use and "
        "(c) biomass feedstock use; see Figure 3 for definitions. " + ENUMERATION_NOTE,
        sheets, inputs=[ENUM_INPUT + " (2050)"], script=SCRIPT,
    )


# ---------------------------------------------------------------------------
# Fig. 4: bioethanol interaction effect
# ---------------------------------------------------------------------------

FIG4B_XLABELS = {
    "1": "Baseline\n(no change)",
    "2": "Reference\nprojection",
    "3": "2x greater\nthan reference",
    "4": "4x greater\nthan reference",
}


def fig4b_axes(fig, ax, d):
    from make_sankey_figures import FIG4_COLOURS

    keys = {"Ethanol to ethylene": "ethanol_to_ethylene", "Naphtha to ethylene": "naphtha_to_ethylene",
            "Naphtha to BTX": "naphtha_to_btx"}
    piv = d.pivot(index="bioethanol_level", columns="flow", values="value_Mt")[list(keys)]
    piv.index = piv.index.astype(str)
    x = np.arange(len(piv))
    bottom = np.zeros(len(piv))
    for flow, key in keys.items():
        ax.bar(x, piv[flow], bottom=bottom, color=FIG4_COLOURS[key], width=0.6, label=flow,
               edgecolor="#222222", lw=0.5)
        bottom += piv[flow].to_numpy()
    ax.set_xticks(x)
    ax.set_xticklabels([FIG4B_XLABELS.get(i, i) for i in piv.index])
    ax.set_xlabel("Level of bioethanol capacity growth")
    ax.set_ylabel("Flow in 2050 (Mt yr$^{-1}$)")
    ax.set_xlim(-0.5, len(piv) - 0.5)
    ax.grid(axis="x", visible=False)
    ax.legend(loc="upper left", ncols=3, bbox_to_anchor=(0, 1.12))

    # Brackets on the right of the last bar, from the data
    last = piv.iloc[-1]
    y1 = last["Ethanol to ethylene"] + last["Naphtha to ethylene"]
    y2 = y1 + last["Naphtha to BTX"]
    xb = len(piv) - 0.5 + 0.08
    for (lo, hi, text) in ((0, y1, "Ethanol substitutes naphtha\nfor ethylene production"),
                           (y1, y2, "Additional naphtha needed\nto replace BTX co-products\nfrom steam cracking")):
        pad = 0.01 * y2
        ax.plot([xb, xb + 0.06, xb + 0.06, xb], [lo + pad, lo + pad, hi - pad, hi - pad], color="k", lw=0.6,
                clip_on=False)
        ax.annotate(text, xy=(xb + 0.06, (lo + hi) / 2), xytext=(4, 0), textcoords="offset points",
                    va="center", ha="left", fontsize=6, annotation_clip=False)
    ax.set_ylim(0, y2 * 1.05)
    return piv


def fig4():
    from make_sankey_figures import fig4a_panel, fig4a_sheet, WIDTH_MM
    from svgtools import Placement, compose, matplotlib_panel, write_svg_and_pdf

    d = read("fig4b_bioethanol")
    meta = read_meta("fig4b_bioethanol")
    fig, ax = plt.subplots(figsize=(125 * MM, 62 * MM))
    fig.subplots_adjust(left=0.1, right=0.66, top=0.86, bottom=0.2)
    fig4b_axes(fig, ax, d)
    panel_b = matplotlib_panel(fig)
    plt.close(fig)

    panel_a = fig4a_panel()
    pa = Placement(panel_a, 0, 0, WIDTH_MM, label="a")
    pb = Placement(panel_b, 0, pa.height_mm + 3, 125, label="b")
    root = compose([pa, pb], WIDTH_MM, pb.y_mm + pb.height_mm)
    write_svg_and_pdf(root, OUTPUT / "Fig4")

    write_source_data(
        OUTPUT / "Fig4_source_data.xlsx", "Figure 4",
        "Interaction effect: increasing production of ethylene from bioethanol",
        "(a) Sankey diagram of the primary production stage, baseline scenario in 2020 (base "
        "year); boxes highlight the flows shown in (b). (b) Flows in 2050 with all levers at "
        "baseline except bioethanol capacity, which is set to each of its four levels.",
        [fig4a_sheet(),
            Sheet("b", d, f"Flows plotted in panel (b), year {meta.get('year', 2050)}.",
                  {"bioethanol_level": "Level of the bioethanol capacity lever",
                   "bioethanol_level_label": "Description of the level",
                   "flow": "Flow (bar segment)",
                   "source": "Source object in the model",
                   "target_processes": "Model processes the flow goes to",
                   "value_Mt": "Mass flow [Mt per year]"}),
        ],
        inputs=["data/sankeys/primary.csv (floweaver table of the primary production diagram)",
                "Direct model runs (extract_data.py)"],
        script=SCRIPT,
    )


# ---------------------------------------------------------------------------
# Fig. 5: required levers
# ---------------------------------------------------------------------------


def fig5():
    req = read("fig5_required_levers")
    lv = lever_levels()
    req["required_level"] = req["required_level"].map(lambda v: "" if pd.isna(v) else str(int(v)))
    req["levels_in_solutions_below"] = req["levels_in_solutions_below"].map(
        lambda v: "" if pd.isna(v) else str(int(v)) if isinstance(v, float) else str(v))
    thresholds = sorted(req.threshold_MtCO2e.unique(), reverse=True)
    required = req[req.required_level != ""]
    if required.empty:
        print("  (no lever settings are required at any threshold; nothing to plot)")
        return
    # Order levers by the (highest) threshold at which they first become required
    first = required.groupby("lever_id").threshold_MtCO2e.max().sort_values(ascending=False)
    levers = list(first.index)

    def level_info(lever, level):
        row = lv[(lv.lever_id == lever) & (lv.level_id.astype(str) == level)].iloc[0]
        top = lv[(lv.lever_id == lever) & lv.enumerated].level_id.astype(str).max()
        return row.level_label, level == top

    # Height scales with the number of levers shown: ~4.5 mm per row plus margins
    row_mm, top_mm, bottom_mm = 4.5, 12, 12
    height_mm = row_mm * len(levers) + top_mm + bottom_mm
    fig, ax = plt.subplots(figsize=(DOUBLE_COL, height_mm * MM))
    fig.subplots_adjust(left=0.27, right=0.7, top=1 - top_mm / height_mm, bottom=bottom_mm / height_mm)
    # Solid dark green vs white with orange hatching: distinct in colour and in greyscale
    cell_style = {
        True: dict(facecolor="#1B7837", edgecolor="#1B7837", lw=0.6),
        False: dict(facecolor="white", edgecolor="#D95F02", hatch="//////", lw=0.8),
    }
    # Equal gaps between cells in both directions: a fixed physical gap, converted to
    # data units separately for the (wide) columns and (short) rows
    pos = ax.get_position()
    cell_w_pt = pos.width * fig.get_figwidth() * 72 / len(thresholds)
    cell_h_pt = pos.height * fig.get_figheight() * 72 / len(levers)
    gap_pt = 1.8
    inset_x, inset_y = gap_pt / 2 / cell_w_pt, gap_pt / 2 / cell_h_pt
    # Faint bands behind alternate rows, from the lever name across to the required
    # setting, to help read along each row
    band_tf = matplotlib.transforms.blended_transform_factory(fig.transFigure, ax.transData)
    for i in range(0, len(levers), 2):
        ax.add_patch(plt.Rectangle((0.005, i), 0.99, 1, transform=band_tf, facecolor="#EEEEEE",
                                   edgecolor="none", zorder=0, clip_on=False))
    for i, lever in enumerate(levers):
        settings = set()
        for j, thr in enumerate(thresholds):
            r = req[(req.lever_id == lever) & (req.threshold_MtCO2e == thr)].iloc[0]
            if r.required_level:
                label, is_top = level_info(lever, r.required_level)
                settings.add((r.required_level, label, is_top))
                ax.add_patch(plt.Rectangle((j + inset_x, i + inset_y), 1 - 2 * inset_x, 1 - 2 * inset_y,
                                           zorder=1, **cell_style[is_top]))
        (_, label, _), = settings  # same required setting at every threshold (checked)
        label = label.replace("gCO2", "gCO$_2$")
        ax.text(len(thresholds) + 0.15, i + 0.5, label, va="center", fontsize=6)
    ax.set_xlim(0, len(thresholds))
    ax.set_ylim(len(levers), 0)
    ax.set_xticks(np.arange(len(thresholds)) + 0.5)
    ax.set_xticklabels([f"<{t}" for t in thresholds])
    ax.set_yticks(np.arange(len(levers)) + 0.5)
    ax.set_yticklabels([lv[lv.lever_id == l].lever_label.iloc[0].replace("H2", "H$_2$") for l in levers])
    ax.set_xlabel("Limit on 2050 GHG emissions (MtCO$_2$e yr$^{-1}$)")
    ax.text(len(thresholds) + 0.15, -0.3, "Required setting", fontweight="bold", fontsize=6, va="bottom")
    ax.tick_params(length=0)
    ax.set_facecolor("none")
    ax.grid(False)
    for sp in ax.spines.values():
        sp.set_visible(False)
    ax.legend(handles=[Patch(**cell_style[True], label="Must be at its highest level"),
                       Patch(**cell_style[False], label="Must stay at its baseline level")],
              loc="lower left", bbox_to_anchor=(0, 1.0), ncols=2, handleheight=1.2, handlelength=2.0)
    save_figure(fig, "Fig5")
    plt.close(fig)

    write_source_data(
        OUTPUT / "Fig5_source_data.xlsx", "Figure 5", "Lever settings required to reach emissions limits",
        "For each limit on total 2050 GHG emissions, identify the levers which are always set to a given "
        "level for all solution within the limit. Only the lowest and highest level of each lever is "
        "tested. " + ENUMERATION_NOTE,
        [
            Sheet("all levers x limits", req, "Every lever at every emissions limit.",
                  {"threshold_MtCO2e": "Limit on total 2050 GHG emissions [MtCO2e per year]",
                   "n_solutions_below": "Number of solutions within the limit",
                   "lever_id": "Lever id", "lever_label": "Lever",
                   "levels_enumerated": "Levels of the lever included in the solution space",
                   "levels_in_solutions_below": "Levels of the lever found among solutions within the limit",
                   "required_level": "Level required (blank if not uniquely determined)"}),
        ],
        inputs=[ENUM_INPUT + " (2050)"], script=SCRIPT,
    )


# ---------------------------------------------------------------------------
# Fig. 6: feedstock ranges
# ---------------------------------------------------------------------------

SUBSET_COLOURS = {"no_demand_side": PALETTE["red"], "with_demand_side": PALETTE["blue"]}
SUBSET_TITLES = {"no_demand_side": "No demand-side changes", "with_demand_side": "With demand-side changes"}
NO_SOLUTIONS_TEXT = "No solutions achieve lower\nwhole-system emissions\nwithout demand-side changes"


def fig6():
    d = read("fig6_feedstock_ranges")
    thresholds = sorted(d.threshold_MtCO2e.unique())
    fig, axes = plt.subplots(2, 2, figsize=(DOUBLE_COL * 0.75, 85 * MM), sharex="col", sharey=True,
                             layout="constrained")
    for i, subset in enumerate(SUBSET_COLOURS):
        for j, (feed, xlab, xmax) in enumerate((("biomass", "Biomass feedstock (Mt yr$^{-1}$)", 3500),
                                                 ("fossil", "Fossil feedstock (Mt yr$^{-1}$)", None))):
            ax = axes[i, j]
            c = SUBSET_COLOURS[subset]
            sel = d[(d.feedstock == feed) & (d.subset == subset)].set_index("threshold_MtCO2e").loc[thresholds]
            ok = sel.n > 0
            ys = np.arange(len(thresholds))
            stats = [{"whislo": r["min"], "q1": r["q1"], "med": r["median"], "q3": r["q3"], "whishi": r["max"],
                      "label": ""} for _, r in sel[ok].iterrows()]
            if stats:
                ax.bxp(stats, positions=ys[ok.to_numpy()], showfliers=False, **HORIZONTAL,
                       widths=0.3, manage_ticks=False,
                       boxprops=dict(color=c, lw=0.6), medianprops=dict(color=c, lw=0.8),
                       whiskerprops=dict(color=c, lw=0.6), capprops=dict(color=c, lw=0.6))
            ax.set_ylim(-0.5, len(thresholds) - 0.5)
            okk = ok.to_numpy()
            poly = list(zip(sel["min"][ok], ys[okk])) + list(zip(sel["max"][ok][::-1], ys[okk][::-1]))
            if poly:
                ax.add_patch(Polygon(poly, facecolor=c, alpha=0.1, lw=0, zorder=0))
            base = sel.baseline.iloc[0]
            ax.axvline(base, color="k", alpha=0.3, lw=0.6)
            if i == 0:
                ax.annotate("Baseline", xy=(base, 1.0), xycoords=("data", "axes fraction"), ha="center",
                            va="bottom", fontsize=6, color="0.4")
            if not ok.all():
                n_missing = int((~ok).sum())
                msg = NO_SOLUTIONS_TEXT if subset == "no_demand_side" else "No solutions achieve\nthese emissions limits"
                ax.text(0.5, (n_missing - 1) / 2, msg, transform=ax.get_yaxis_transform(),
                        ha="center", va="center", color=c, fontstyle="italic", fontsize=6)
            ax.set_yticks(ys)
            ax.set_yticklabels([f"<{t:,}" for t in thresholds])
            ax.grid(axis="y", visible=False)
            if xmax:
                ax.set_xlim(-50, xmax)
            if i == 1:
                ax.set_xlabel(xlab)
            ax.set_title(SUBSET_TITLES[subset], color=c, fontsize=6, loc="left", pad=9)
            panel_label(ax, "abcd"[2 * i + j], x=-0.25 if j == 0 else -0.08, y=1.06)
    fig.supylabel("Limit on 2050 whole-system GHG emissions (MtCO$_2$e yr$^{-1}$)", fontsize=7)
    save_figure(fig, "Fig6")
    plt.close(fig)
    write_source_data(
        OUTPUT / "Fig6_source_data.xlsx", "Figure 6", "Feedstock use under limits on emissions",
        "Range of 2050 biomass and fossil feedstock use among solutions whose total 2050 GHG "
        "emissions are below each limit, separately for solutions with no demand-side changes "
        "(all demand-side levers at baseline) and those with some demand-side change. Boxes: "
        "interquartile range; line: median; whiskers and shading: full range. " + ENUMERATION_NOTE,
        [Sheet("data", d, "One row per feedstock, subset and limit.",
               {"feedstock": "biomass or fossil", "subset": "no_demand_side or with_demand_side",
                "threshold_MtCO2e": "Limit on total 2050 GHG emissions [MtCO2e per year]",
                "n": "Number of solutions within the limit (0 = none, nothing drawn)",
                "min": "Minimum feedstock use [Mt per year]", "q1": "25th percentile [Mt per year]",
                "median": "Median [Mt per year]", "q3": "75th percentile [Mt per year]",
                "max": "Maximum [Mt per year]", "baseline": "Baseline scenario feedstock use [Mt per year]"})],
        inputs=[ENUM_INPUT + " (2050)"], script=SCRIPT,
    )


# ---------------------------------------------------------------------------
# ED Fig. 3: solution space over time (GHG, biomass, fossil)
# ---------------------------------------------------------------------------


def ed3():
    traj, hist, summ = read("ed3_trajectories"), read("ed3_histograms"), read("ed3_summary")
    rows = {"GHG_total": ("GHG emissions\n(GtCO$_2$e yr$^{-1}$)", (-0.5, 6.2), 0.0, 0.01),
            "biomass_feedstock": ("Biomass feedstock\n(Mt yr$^{-1}$)", (-20, 3500), 20.0, 0.01),
            "fossil_feedstock": ("Fossil feedstock\n(Mt yr$^{-1}$)", (0, 1650), 0.0, 0.01)}
    cols = {"supply_side_only": "No demand-side changes\n(supply-side changes only)",
            "demand_side_only": "No supply-side changes\n(demand-side changes only)",
            "all": "Whole solution space\n(supply- and demand-side changes)"}
    fig, axes = plt.subplots(3, 3, figsize=(DOUBLE_COL, 165 * MM), sharex=True, sharey="row",
                             gridspec_kw=dict(hspace=0.14, wspace=0.08, left=0.1, right=0.93, top=0.93,
                                              bottom=0.06))
    for i, (q, (ylab, ylim, jitter, alpha)) in enumerate(rows.items()):
        for j, subset in enumerate(cols):
            ax = axes[i, j]
            sel = lambda d: d[(d.quantity == q) & (d.subset == subset)]  # noqa: E731
            n = sel(summ).n_solutions.iloc[0]
            plot_ensemble(ax, sel(traj), sel(hist), sel(summ), ylabel=ylab if j == 0 else None,
                          line_alpha=min(0.3, alpha * 8000 / max(1, min(n, 8000))), jitter=jitter,
                          ylim=ylim, show_baseline_label=(j == 2), negative_shading=(q == "GHG_total"),
                          seed=i * 3 + j)
            if i == 0:
                ax.set_title(cols[subset], fontsize=6)
            if i == 2:
                ax.set_xlabel("Year")
            panel_label(ax, "abcdefghi"[3 * i + j], x=-0.08 if j else -0.3)
    save_figure(fig, "ED_Fig3")
    plt.close(fig)
    sheets = [
        Sheet("summary", summ, "Per-year range and baseline for each panel.", ENSEMBLE_COLUMNS_SUMMARY),
        Sheet("histograms", hist, "Per-year histograms of all solutions in each panel.",
              ENSEMBLE_COLUMNS_HIST),
        Sheet("trajectories", traj, "Individual solutions drawn as faint lines (biomass lines are "
              "drawn with a small random vertical jitter, s.d. 20 Mt, to show overlapping lines; "
              "values here are without jitter).", ENSEMBLE_COLUMNS_TRAJ),
    ]
    write_source_data(
        OUTPUT / "ED_Fig3_source_data.xlsx", "Extended Data Figure 3",
        "Solution space over time: emissions and feedstock use",
        "Rows: (a-c) total GHG emissions [GtCO2e per year]; (d-f) biomass feedstock [Mt per year]; "
        "(g-i) fossil feedstock [Mt per year]. Columns: solutions with no demand-side changes "
        "(subset 'supply_side_only'); solutions with only demand-side changes, including "
        "intermediate lever levels ('demand_side_only'); the whole solution space ('all'). "
        + ENUMERATION_NOTE,
        sheets, inputs=[ENUM_INPUT, DEMANDONLY_INPUT], script=SCRIPT,
    )


# ---------------------------------------------------------------------------
# ED Fig. 5: capacity changes vs emissions
# ---------------------------------------------------------------------------

CAPACITY_INPUT = (ENUM_INPUT + " (process activity levels, all years), converted to mass throughputs "
                  "with the model's process recipes (extract_data.py)")


def ed5():
    d = read("ed5_capacity_vs_emissions")
    cut = 200.0
    low = d.virgin_polymer_production_Mt < cut
    groups = {
        f"Low polymer production ({d.virgin_polymer_production_Mt[low].min():.0f}-{cut:.0f} Mt)": (low, PALETTE["blue"]),
        f"High polymer production ({cut:.0f}-{d.virgin_polymer_production_Mt[~low].max():.0f} Mt)": (~low, PALETTE["orange"]),
    }
    fig, axes = plt.subplots(1, 2, figsize=(DOUBLE_COL, 70 * MM), sharey=True, layout="constrained")
    for ax, col, xlab in ((axes[0], "capacity_gains_Mt", "Cumulative capacity gains 2020-2050 (Mt)"),
                          (axes[1], "capacity_losses_Mt", "Cumulative capacity losses 2020-2050 (Mt)")):
        for label, (mask, c) in groups.items():
            ax.scatter(d[col][mask], d.polymer_production_emissions_GtCO2e[mask], s=0.5, color=c, alpha=0.2,
                       lw=0, rasterized=True, label=label)
        ax.axhline(d.polymer_production_emissions_GtCO2e.iloc[0], color="k", alpha=0.3, lw=0.6)
        ax.axvline(d[col].iloc[0], color="k", alpha=0.3, lw=0.6)
        ax.axhline(0, color=PALETTE["green"], lw=0.8)
        ax.set_xlabel(xlab)
        ax.set_xlim(left=0)
    axes[0].set_ylabel("2050 polymer production emissions (GtCO$_2$e yr$^{-1}$)")
    leg = axes[1].legend(loc="upper right", markerscale=8)
    for h in leg.legend_handles:
        h.set_alpha(1)
    panel_label(axes[0], "a", x=-0.15)
    panel_label(axes[1], "b", x=-0.05)
    save_figure(fig, "ED_Fig5")
    plt.close(fig)
    meta = read_meta("ed5_capacity_vs_emissions")
    lever_cols = {c: f"Level of lever '{c}'" for c in d.columns
                  if c not in ("solution_index", "capacity_gains_Mt", "capacity_losses_Mt",
                               "polymer_production_emissions_GtCO2e", "virgin_polymer_production_Mt")}
    write_source_data(
        OUTPUT / "ED_Fig5_source_data.xlsx", "Extended Data Figure 5",
        "Capacity changes and polymer production emissions",
        "Each point is one solution. Capacity gains (losses) are the sums over all non-fertiliser "
        "processes of year-on-year increases (decreases) in process throughput, max(total mass input, "
        "total mass output), between 2020 and 2050. Emissions are 2050 emissions from polymer "
        "production (feedstocks, hydrogen, biomass, primary production, organic synthesis and "
        "downstream; excluding end-of-life and fertilisers). Levers that do not affect polymer "
        f"production emissions are held at baseline ({', '.join(meta.get('fixed_levers_at_baseline', []))}). "
        "Grey lines: baseline.",
        [Sheet("data", d, "One row per solution.",
               {"solution_index": "Row in this table",
                "capacity_gains_Mt": "Cumulative capacity gains 2020-2050, all processes [Mt]",
                "capacity_losses_Mt": "Cumulative capacity losses 2020-2050, all processes [Mt]",
                "polymer_production_emissions_GtCO2e": "2050 polymer production emissions [GtCO2e per year]",
                "virgin_polymer_production_Mt": "2050 virgin polymer production [Mt per year] (colour)",
                **lever_cols})],
        inputs=[CAPACITY_INPUT, ENUM_INPUT + " (emissions, 2050)"], script=SCRIPT,
    )


# ---------------------------------------------------------------------------
# ED Fig. 6: capacity changes by process
# ---------------------------------------------------------------------------

_ACRONYMS = {"EOL": "end of life", "BTX": "BTX", "PET": "PET"}


def process_label(name):
    words = re.findall(r"[A-Z]+(?![a-z])|[A-Z][a-z]*|\d+", name)
    out = []
    for w in words:
        out.append(_ACRONYMS.get(w, w if w.isupper() and len(w) > 1 else w.lower()))
    s = " ".join(out)
    return s[0].upper() + s[1:]


def ed6():
    st = read("ed6_capacity_by_process")
    vals = read("ed6_capacity_by_process_values")
    procs = st.sort_values("rank").process.unique().tolist()
    fig, ax = plt.subplots(figsize=(DOUBLE_COL * 0.8, 95 * MM), layout="constrained")
    ys = np.arange(len(procs))[::-1]
    for metric, sign, colour in (("gains", 1, PALETTE["blue"]), ("losses", -1, PALETTE["orange"])):
        data = [sign * vals[f"{p}__{metric}"].to_numpy() for p in procs]
        ax.boxplot(data, positions=ys, **HORIZONTAL, widths=0.4, patch_artist=True,
                   boxprops=dict(facecolor=colour, edgecolor="k", lw=0.5),
                   medianprops=dict(color="k", lw=1.2), whiskerprops=dict(lw=0.5), capprops=dict(lw=0.5),
                   flierprops=dict(marker=".", ms=1.5, mec="none", mfc="k", alpha=0.3, rasterized=True))
    ax.axvline(0, color="k", lw=0.6)
    ax.set_yticks(ys)
    ax.set_yticklabels([process_label(p) for p in procs])
    ax.xaxis.set_major_formatter(matplotlib.ticker.FuncFormatter(lambda v, _: f"{abs(v):,.0f}"))
    ax.set_xlabel("Cumulative change in process throughput 2020-2050 (Mt)")
    ax.grid(axis="y", visible=False)
    ax.legend(handles=[Patch(color=PALETTE["orange"], label="Losses"),
                       Patch(color=PALETTE["blue"], label="Gains")], loc="lower right")
    save_figure(fig, "ED_Fig6")
    plt.close(fig)
    meta = read_meta("ed6_capacity_by_process")
    st = st.assign(process_label=st.process.map(process_label))
    write_source_data(
        OUTPUT / "ED_Fig6_source_data.xlsx", "Extended Data Figure 6",
        "Process throughput gains and losses",
        "Process throughput is max(total mass input, total mass output), excluding fertilisers. "
        "For the 15 processes with the largest cumulative throughput gains or losses, the "
        "distribution over solutions of the sum of year-on-year increases (gains, right) and "
        "decreases (losses, left) in throughput 2020-2050. Boxes: interquartile range; line: "
        "median; whiskers: furthest point within 1.5 x IQR; dots: points beyond.",
        [
            Sheet("box statistics", st, "One row per process and metric (rank 1 = top of the plot).",
                  {"rank": "Position from the top", "process": "Model process id",
                   "process_label": "Process label as plotted", "metric": "gains or losses",
                   "n": "Number of solutions", "min": "Minimum [Mt]", "q1": "25th percentile [Mt]",
                   "median": "Median [Mt]", "q3": "75th percentile [Mt]", "max": "Maximum [Mt]",
                   "whisker_low": "Lower whisker [Mt]", "whisker_high": "Upper whisker [Mt]",
                   "n_outliers": "Number of points drawn individually"}),
            Sheet("values", vals, "Per-solution cumulative gains and losses for each process [Mt], "
                  "with the lever settings of each solution.",
                  {"solution_index": "Row in this table",
                   **{c: f"Level of lever '{c}'" for c in vals.columns if "__" not in c and c != "solution_index"},
                   **{c: f"Cumulative {c.split('__')[1]} of {process_label(c.split('__')[0])} [Mt]"
                      for c in vals.columns if "__" in c}}),
        ],
        inputs=[CAPACITY_INPUT], script=SCRIPT,
    )


# ---------------------------------------------------------------------------
# ED Fig. 7: feedstock composition
# ---------------------------------------------------------------------------

def _shade(colour, factor):
    import colorsys

    import matplotlib.colors as mcolors

    h, l, s = colorsys.rgb_to_hls(*mcolors.to_rgb(colour))
    return colorsys.hls_to_rgb(h, max(0, min(1, l * factor)), s)


COMPOSITION_COLOURS = {
    "biomass": dict(zip(
        ["SugarCane", "Maize", "CornStover", "SugarCaneBagasse", "WheatStraw", "RiceStraw"],
        [_shade("#9C6B4E", 0.8), _shade("#EFB118", 1.1), _shade("#3CA951", 0.6), _shade("#3CA951", 0.8),
         _shade("#3CA951", 1.2), _shade("#3CA951", 1.45)])),
    "fossil": dict(zip(
        ["NaturalGas", "Coal", "Naphtha", "Ethane", "Propane", "Butane"],
        [_shade("#6A51A3", 0.8), _shade("#6A51A3", 1.4), _shade("#A50F15", 0.9), _shade("#A50F15", 1.5),
         _shade("#2C7FB8", 0.8), _shade("#2C7FB8", 1.3)])),
}
COMPOSITION_LABELS = {
    "SugarCane": "Sugar cane", "Maize": "Maize", "CornStover": "Corn stover",
    "SugarCaneBagasse": "Sugar cane bagasse", "WheatStraw": "Wheat straw", "RiceStraw": "Rice straw",
    "NaturalGas": "Natural gas", "Coal": "Coal", "Naphtha": "Naphtha", "Ethane": "Ethane",
    "Propane": "Propane", "Butane": "Butane",
}


def ed7():
    d = read("ed7_feedstock_composition")
    thresholds = [100, 300, 500, 1500, 2500]
    fig = plt.figure(figsize=(DOUBLE_COL, 150 * MM))
    outer = fig.add_gridspec(2, 1, hspace=0.25, left=0.12, right=0.82, top=0.95, bottom=0.06)
    sheets = []
    for k, (feed, xmax, xlab) in enumerate((("biomass", 3500, "Biomass feedstock use in 2050 (Mt yr$^{-1}$)"),
                                             ("fossil", 1700, "Fossil feedstock use in 2050 (Mt yr$^{-1}$)"))):
        comps = list(COMPOSITION_COLOURS[feed])
        inner = outer[k].subgridspec(len(thresholds), 2, hspace=0.12, wspace=0.06)
        for j, subset in enumerate(SUBSET_TITLES):
            for i, thr in enumerate(sorted(thresholds, reverse=True)):
                ax = fig.add_subplot(inner[i, j])
                sel = d[(d.feedstock == feed) & (d.subset == subset) & (d.threshold_MtCO2e == thr)]
                sel = sel.sort_values("sample_rank")
                if len(sel):
                    left = np.zeros(len(sel))
                    for c in comps:
                        ax.barh(np.arange(len(sel)), sel[c], left=left, height=1.0, lw=0,
                                color=COMPOSITION_COLOURS[feed][c], label=COMPOSITION_LABELS[c])
                        left += sel[c].to_numpy()
                    ax.set_ylim(-0.5, len(sel) - 0.5)
                else:
                    msg = ("No solutions without demand-side changes" if subset == "no_demand_side"
                           else "No solutions within this limit")
                    ax.text(0.03, 0.5, msg, transform=ax.transAxes, fontsize=5.5,
                            color=SUBSET_COLOURS[subset], fontstyle="italic", va="center")
                ax.set_xlim(0, xmax)
                ax.set_xticks(np.arange(0, xmax, 1000 if xmax > 2000 else 500))
                ax.set_yticks([])
                ax.grid(axis="y", visible=False)
                if i < len(thresholds) - 1:
                    ax.tick_params(labelbottom=False)
                else:
                    ax.set_xlabel(xlab)
                if j == 0:
                    ax.set_ylabel(f"<{thr:,} MtCO$_2$e", rotation=0, ha="right", va="center", fontsize=6)
                if i == 0:
                    ax.set_title(SUBSET_TITLES[subset], fontsize=6)
                    if j == 0:
                        panel_label(ax, "ab"[k], x=-0.3, y=1.15)
                    if j == 1:
                        ax.legend(loc="upper left", bbox_to_anchor=(1.03, 1.0), fontsize=6)
        cols = {"feedstock": "biomass or fossil", "subset": "no_demand_side or with_demand_side",
                "threshold_MtCO2e": "Limit on total 2050 GHG emissions [MtCO2e per year]",
                "n_solutions_below": "Number of solutions within the limit",
                "sample_rank": "Position of the bar from the bottom (solutions sorted by total feedstock use; "
                               "30 evenly spaced solutions shown)",
                "solution_index": "Row of the solution in the 2050 enumerated results",
                "GHG_total_MtCO2e": "Total 2050 GHG emissions of the solution [MtCO2e per year]",
                "total_Mt": "Total feedstock use of this type [Mt per year]",
                **{c: f"{COMPOSITION_LABELS[c]} [Mt per year]" for c in comps}}
        sel = d[d.feedstock == feed].dropna(axis=1, how="all")
        sheets.append(Sheet(f"{'ab'[k]} {feed}", sel, f"Composition of {feed} feedstock use (panel {'ab'[k]}).",
                            {c: v for c, v in cols.items() if c in sel.columns}))
    save_figure(fig, "ED_Fig7")
    plt.close(fig)
    write_source_data(
        OUTPUT / "ED_Fig7_source_data.xlsx", "Extended Data Figure 7",
        "Feedstock requirements under limits on emissions",
        "Composition of 2050 (a) biomass and (b) fossil feedstock use for solutions whose total "
        "2050 GHG emissions are below each limit. In each row the solutions are sorted by total "
        "feedstock use and 30 evenly spaced solutions are shown (or all, if fewer). "
        + ENUMERATION_NOTE,
        sheets, inputs=[ENUM_INPUT + " (2050)"], script=SCRIPT,
    )


# ---------------------------------------------------------------------------

FIGURES = {"fig2": fig2, "fig3": fig3, "fig4": fig4, "fig5": fig5, "fig6": fig6,
           "ed3": ed3, "ed4": ed4, "ed5": ed5, "ed6": ed6, "ed7": ed7}
REQUIRES = {"fig2": "fig2_summary", "fig3": "sensitivity", "fig4": "fig4b_bioethanol",
            "fig5": "fig5_required_levers", "fig6": "fig6_feedstock_ranges", "ed3": "ed3_summary",
            "ed4": "sensitivity", "ed5": "ed5_capacity_vs_emissions", "ed6": "ed6_capacity_by_process",
            "ed7": "ed7_feedstock_composition"}


def main(argv):
    use_style()
    names = argv or list(FIGURES)
    for name in names:
        if not (DATA / f"{REQUIRES[name]}.csv").exists():
            print(f"- {name}: skipped (data/{REQUIRES[name]}.csv missing; run extract_data.py)")
            continue
        print(f"- {name}")
        FIGURES[name]()


if __name__ == "__main__":
    main(sys.argv[1:])
