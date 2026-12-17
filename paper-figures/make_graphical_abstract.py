#!/usr/bin/env python3
"""Graphical abstract: 90 mm x 50 mm, on a white background.

Left: the GHG emissions of every solution, 2020-2050, excluding fertiliser use and
polymer end-of-life (as Fig. 2c), with the full range in 2050 marked.  Right: for
four levers, the change in 2050 emissions from the lowest to the highest level of
the lever, over every combination of the other levers (as Fig. 3).  The right-hand
panel keeps the total system emissions of Fig. 3, so its values match the paper,
although the left-hand panel has the narrower scope.  The right-hand panel sits on
a tinted card, joined to the 2050 range by a wedge, as a "zoom in" on what drives
that spread.

Writes output/Graphical_abstract.{pdf,svg,png}.

Usage:  python make_graphical_abstract.py
"""

from __future__ import annotations

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402
from matplotlib.patches import FancyArrowPatch, FancyBboxPatch, Polygon  # noqa: E402
from matplotlib.patheffects import withStroke  # noqa: E402
from matplotlib.transforms import Affine2D  # noqa: E402

from figlib import MM, PALETTE, save_figure, use_style  # noqa: E402
from make_figures import YEARS, draw_trajectories, read  # noqa: E402

# Levers shown on the right, top to bottom, with their short labels
LEVERS = {
    "product_demand": "Reduce polymer demand",
    "electricity_emission_factor": "Grid decarbonisation",
    "bioethanol_capacity": "More bioethanol",
    "ethylene_methanol_capacity": "More methanol-to-olefins",
}

GREEN, RED = PALETTE["green"], PALETTE["red"]
DARK = "#333333"  # text and lines
FAN_COLOUR = "#3B4A63"  # dark slate: the density of solutions
CARD_COLOUR = tuple(0.93 + 0.07 * c for c in matplotlib.colors.to_rgb(FAN_COLOUR))  # 7% slate on white
SMALL = 5.5  # pt: subtitle, units and axis label

# Emissions shown on the left (Fig. 2), and on the right (Fig. 3)
TRAJECTORY_QUANTITY = "GHG_total"
SENSITIVITY_OUTPUT = "GHG_total"
FAN_YLIM = (0, 6.3)

# Layout, in mm from the bottom-left corner of the figure
WIDTH, HEIGHT = 90, 50
FAN = dict(x0=6.0, x1=38.0, y0=6.0, y1=37.0)  # left-hand axes
CARD = dict(x0=44.0, x1=89.6, y0=0.4, y1=49.6, radius=1.5)  # tinted card behind the right-hand panel
LEVER_AXES = dict(x0=46.0, x1=88.5, y0=9.0, y1=41.0)  # right-hand axes
TITLE_Y = 46.6  # baseline of the panel titles


# ---------------------------------------------------------------------------
# Placing things in mm
# ---------------------------------------------------------------------------


def mm_axes(fig, x0, x1, y0, y1):
    return fig.add_axes((x0 / WIDTH, y0 / HEIGHT, (x1 - x0) / WIDTH, (y1 - y0) / HEIGHT))


def mm_text(fig, x, y, text, bold=False, **kwargs):
    kwargs = {"fontsize": 7 if bold else SMALL, "color": DARK, "va": "baseline", "ha": "left", **kwargs}
    fig.text(x / WIDTH, y / HEIGHT, text, fontweight="bold" if bold else "normal", **kwargs)


def mm_patch(fig, patch):
    """Add a patch to the figure, with its coordinates in mm."""
    patch.set_transform(Affine2D().scale(1 / WIDTH, 1 / HEIGHT) + fig.transFigure)
    fig.patches.append(patch)


# ---------------------------------------------------------------------------
# Left: solution space over time
# ---------------------------------------------------------------------------


def draw_solution_space(ax, summ):
    traj = read("fig2_trajectories")
    traj = traj[traj.quantity == TRAJECTORY_QUANTITY]
    x = np.array(YEARS, dtype=float)
    lines = traj[[str(y) for y in YEARS]].to_numpy().T

    # Full range of the solutions each year (the whiskers of Fig. 2), faintly behind them
    ax.axhspan(FAN_YLIM[0], 0, color=GREEN, alpha=0.12, lw=0, zorder=0)  # net-negative emissions
    ax.axhline(0, color=DARK, lw=0.4, zorder=0.5)
    ax.fill_between(x, summ["min"], summ["max"], color=FAN_COLOUR, alpha=0.07, lw=0, zorder=0)
    for edge in ("min", "max"):
        ax.plot(x, summ[edge], color=FAN_COLOUR, alpha=0.35, lw=0.4, ls=(0, (2, 1.5)), zorder=0.5)
    draw_trajectories(ax, x, lines, FAN_YLIM, line_alpha=0.006, line_width_frac=0.006, colour=FAN_COLOUR)
    ax.plot(x, summ["baseline"], color=RED, lw=1.2, zorder=5, solid_capstyle="round")
    ax.plot(x, summ["lowest_emissions_scenario"], color=GREEN, lw=1.2, zorder=5, solid_capstyle="round")

    halo = [withStroke(linewidth=1.5, foreground="white")]
    ax.text(2034, summ.set_index("year").loc[2035, "baseline"] + 0.35, "Baseline", color=RED,
            fontsize=6, ha="center", va="bottom", path_effects=halo, zorder=6)
    ax.text(2032, 0.3, "Lowest", color=GREEN, fontsize=6, ha="left", va="bottom", path_effects=halo, zorder=6)
    # The scope, in the empty top-left corner
    # ax.text(2021.5, FAN_YLIM[1], "Excluding fertiliser use\nand end-of-life", fontsize=SMALL, color=DARK,
    #         ha="left", va="top", linespacing=1.1)

    ax.set_xlim(x[0], x[-1])
    ax.set_ylim(*FAN_YLIM)
    ax.set_xticks([2020, 2050])
    ax.set_yticks([0, 2, 4, 6])
    # ax.set_yticks([0, 1, 2, 3, 4])
    ax.grid(False)
    ax.tick_params(length=2, pad=1.5)
    ax.get_xticklabels()[0].set_ha("left")
    ax.get_xticklabels()[-1].set_ha("right")


# ---------------------------------------------------------------------------
# Right: effects of the levers
# ---------------------------------------------------------------------------

BAR_HEIGHT = 0.32  # in rows


def split_bar(ax, y, lo, hi, alpha):
    """Horizontal bar from lo to hi: green where it lowers emissions, red where it raises them."""
    if lo < 0:
        ax.barh(y, min(hi, 0) - lo, left=lo, height=BAR_HEIGHT, color=GREEN, alpha=alpha, lw=0)
    if hi > 0:
        ax.barh(y, hi - max(lo, 0), left=max(lo, 0), height=BAR_HEIGHT, color=RED, alpha=alpha, lw=0)


def draw_lever_effects(ax, d):
    """One row per lever: light bar = full range over the other levers, dark bar = interquartile
    range, tick = median, dot = effect with all other levers at baseline."""
    x_left = -2.75  # left end of the axes, where the row labels start
    halo = [withStroke(linewidth=2, foreground=CARD_COLOUR)]
    ys = np.arange(len(d))[::-1].astype(float)  # first lever at the top
    for y, (_, r) in zip(ys, d.iterrows()):
        split_bar(ax, y, r["min"], r["max"], alpha=0.35)
        split_bar(ax, y, r["q1"], r["q3"], alpha=0.9)
        ax.plot([r["median"]] * 2, [y - 0.2, y + 0.2], color=DARK, lw=0.8, zorder=4)
        ax.plot(r["one_at_a_time"], y, "o", ms=3.2, mfc="white", mec=DARK, mew=0.7, zorder=5)
        ax.text(x_left, y + 0.24, LEVERS[r.lever_id], fontsize=6, color=DARK, ha="left", va="bottom",
                path_effects=halo, zorder=6)
    label_row(ax, d.iloc[-1], ys[-1])

    ax.axvline(0, color=DARK, lw=0.5, zorder=3)
    ax.set_facecolor("none")  # show the card behind
    ax.set_xlim(x_left, 1.4)
    ax.set_ylim(-0.45, len(d) - 0.25)
    ax.set_xticks([-2, -1, 0, 1])
    ax.set_xticklabels(["−2", "−1", "0", "+1"])
    ax.set_yticks([])
    ax.spines["left"].set_visible(False)
    ax.grid(False)
    ax.tick_params(length=2, pad=1.5)


def label_row(ax, r, y):
    """Label the dot and the bar of one row directly, in the space right of zero (bottom row)."""
    line = dict(color=DARK, lw=0.4, clip_on=False, solid_capstyle="butt")
    # "alone": a short pin from the top of the dot up to just below the text
    x = r["one_at_a_time"]
    ax.plot([x, x], [y + 0.09, y + 0.27], **line)
    ax.text(x, y + 0.3, "alone", fontsize=6, color=DARK, ha="center", va="baseline")
    # "with other levers": a flag, from the bar up past "alone", with the text hanging to the
    # right of its top (clear of the bar of the row above)
    x, top = r["one_at_a_time"] - 0.62, y + 1.3
    ax.plot([x, x], [y + BAR_HEIGHT / 2, top], **line)
    ax.text(x + 0.05, top, "with other\nlevers", fontsize=6, color=DARK, ha="left", va="top",
            linespacing=0.95)


# ---------------------------------------------------------------------------
# Figure
# ---------------------------------------------------------------------------


def graphical_abstract(summ, levers):
    fig = plt.figure(figsize=(WIDTH * MM, HEIGHT * MM), facecolor="white")

    # Left
    mm_text(fig, 1.5, TITLE_Y, "524,288 system trajectories", bold=True)
    mm_text(fig, 1.5, 43.3, "feedstocks → chemicals → polymers/fertilisers")
    mm_text(fig, 1.5, 39.2, "GtCO$_2$e yr$^{-1}$")
    ax = mm_axes(fig, **FAN)
    draw_solution_space(ax, summ)

    # The range of the solutions in 2050...
    s2050 = summ.set_index("year").loc[2050]
    y0, y1 = ax.get_ylim()
    to_mm = lambda v: FAN["y0"] + (v - y0) / (y1 - y0) * (FAN["y1"] - FAN["y0"])  # noqa: E731
    x, lo, hi = FAN["x1"] + 1.3, to_mm(s2050["min"]), to_mm(s2050["max"])
    mm_patch(fig, FancyArrowPatch((x, lo), (x, hi), arrowstyle="<|-|>", mutation_scale=4, lw=0.6,
                                  color=FAN_COLOUR, shrinkA=0, shrinkB=0))
    # ... opening out into the card behind the right-hand panel
    c = CARD
    mm_patch(fig, Polygon([(x + 0.5, lo), (x + 0.5, hi), (c["x0"] + 0.01, c["y1"] - c["radius"]),
                           (c["x0"] + 0.01, c["y0"] + c["radius"])], fc=CARD_COLOUR, ec="none", zorder=-1))
    mm_patch(fig, FancyBboxPatch((c["x0"], c["y0"]), c["x1"] - c["x0"], c["y1"] - c["y0"],
                                 boxstyle=f"round,pad=0,rounding_size={c['radius']}", fc=CARD_COLOUR,
                                 ec="none", zorder=-1))

    # Right
    a = LEVER_AXES
    mm_text(fig, a["x0"], TITLE_Y, "Levers interact and can flip", bold=True)
    draw_lever_effects(mm_axes(fig, **a), levers)
    mm_text(fig, (a["x0"] + a["x1"]) / 2, 4.6, "Change in 2050 GHG emissions (GtCO$_2$e yr$^{-1}$)",
            ha="center", va="top")

    save_figure(fig, "Graphical_abstract")
    plt.close(fig)


def main():
    use_style()
    summ = read("fig2_summary")
    summ = summ[summ.quantity == TRAJECTORY_QUANTITY].sort_values("year")
    s = read("sensitivity")
    levers = s[s.output == SENSITIVITY_OUTPUT].set_index("lever_id").loc[list(LEVERS)].reset_index()

    graphical_abstract(summ, levers)


if __name__ == "__main__":
    main()
