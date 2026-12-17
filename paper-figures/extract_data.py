#!/usr/bin/env python3
"""Reduce the enumerated model results to the compact tables plotted in the paper figures.

This is the slow step.  It reads the large enumerated-results files

    outputs/enumerated_results_{0..6}.parquet             (all 2-level combinations; t = 2020..2050)
    outputs/enumerated_results_{0..6}_demandonly.parquet  (all levels of the demand-side levers only)

(produced by model/enumerate_solutions.py, archived on Zenodo) and writes
small CSV tables to paper-figures/data/.  These tables are exactly what is
plotted, and are what make_figures.py turns into figures and source-data
workbooks, so the figures can be regenerated without the large files.

Three steps also load the model itself: Fig. 4b runs it for intermediate
levels of the bioethanol lever, which are not enumerated; the Sankey step runs
it for the baseline 2020 flows (data/sankeys/flows_2020.csv, used by
make_sankey_data.py); and the capacity changes for Extended Data Figs 5 and 6
read the recipes, to convert the enumerated process activity levels to mass
throughputs.  These need the full model environment (environment.yml) and the
built system definitions; use --skip-model to skip them.

Usage:
    python extract_data.py [--outputs ../outputs] [--only fig2,ed3,...] [--skip-model]
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
from contextlib import contextmanager
from pathlib import Path

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
MODEL_DIR = HERE.parent / "model"
sys.path.insert(0, str(MODEL_DIR))

from shared_defs import c_biomass, c_fossil, demand_side_levers, nice_labels  # noqa: E402

from figlib import DATA  # noqa: E402  (data/, or $PAPER_FIGURES_DATA)
YEARS = list(range(2020, 2051, 5))

KG_PER_GT = 1e12
KG_PER_MT = 1e9
T_PER_MT = 1e6

# Number of individual trajectories drawn in the "scenarios over time" plots
# (every k-th solution in enumeration order, so they are spread evenly through
# the solution space).
NUM_TRAJECTORIES = 8000

EMISSION_DEFINITIONS = {
    # name: (description, columns summed)
    "total": ("Total system GHG emissions", ["GHG_total"]),
    "excl_fertiliser_use": (
        "Total GHG emissions excluding fertiliser use",
        ["GHG_biomass_nonfertiliser", "GHG_production_nonfertiliser",
         "GHG_eol_nonfertiliser", "GHG_production_fertiliser"],
    ),
    "excl_fertiliser_use_eol": (
        "Total GHG emissions excluding fertiliser use and polymer end-of-life",
        ["GHG_biomass_nonfertiliser", "GHG_production_nonfertiliser", "GHG_production_fertiliser"],
    ),
}

# Stage contributions plotted in Fig. 2d,e (label: columns)
CONTRIBUTIONS = {
    "Feedstock": ["EmissionsByStage_feedstocks"],
    "Biomass": ["EmissionsByStage_biomass"],
    "Hydrogen production": ["EmissionsByStage_hydrogen"],
    "Primary chemicals": ["EmissionsByStage_primary_production"],
    "Downstream chemicals": ["EmissionsByStage_downstream", "EmissionsByStage_organic_synthesis"],
    "Fertiliser production": ["GHG_production_fertiliser"],
    "Polymer end-of-life": ["EmissionsByStage_end_of_life"],
    "Fertiliser use": ["GHG_use_fertiliser"],
}

POLYMER_PRODUCTION_EMISSIONS = [
    "EmissionsByStage_feedstocks",
    "EmissionsByStage_hydrogen",
    "EmissionsByStage_primary_production",
    "EmissionsByStage_organic_synthesis",
    "EmissionsByStage_downstream",
    "EmissionsByStage_biomass",
]

# Levers held at baseline for the capacity-change analysis (ED Figs 5, 6).
# Fertiliser levers don't affect polymer-system capacity; the others
# change emission factors but not mass flows.
CAPACITY_FIXED_LEVERS = [
    "fertiliser_demand", "fertiliser_use_phase", "fertiliser_production",
    "electricity_emission_factor", "natural_gas_emission_factor",
    "ccs_incineration", "ccs_process_emissions", "ccs_utility_combustion",
]
# ED Fig. 5 fixes only the levers that don't affect polymer production
# emissions, so the other emission-factor levers still spread the points.
ED5_FIXED_LEVERS = ["ccs_incineration", "fertiliser_production", "fertiliser_demand", "fertiliser_use_phase"]

FEEDSTOCK_THRESHOLDS_MT = [100, 300, 500, 700, 1000, 1500, 2000, 2500]   # Fig. 6
COMPOSITION_THRESHOLDS_MT = [100, 300, 500, 1500, 2500]                  # ED Fig. 7
COMPOSITION_SAMPLES = 30                                                 # bars per row in ED Fig. 7
REQUIRED_LEVER_THRESHOLDS_MT = [600, 500, 400, 300, 200, 100]            # Fig. 5
N_TOP_PROCESSES = 15                                                     # ED Fig. 6


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


@contextmanager
def step(msg):
    t0 = time.time()
    print(f"* {msg} ...", flush=True)
    yield
    print(f"  done ({time.time() - t0:.0f} s)", flush=True)


class Results:
    """Lazy access to the enumerated results files."""

    def __init__(self, outputs: Path):
        self.outputs = outputs
        self._index = None

    def path(self, t, demandonly=False):
        suffix = "_demandonly" if demandonly else ""
        return self.outputs / f"enumerated_results_{t}{suffix}.parquet"

    def read(self, t, columns, demandonly=False, filters=None):
        df = pd.read_parquet(self.path(t, demandonly), columns=columns, filters=filters)
        return df

    def sum_over_time(self, columns, demandonly=False, filters=None):
        """DataFrame (solutions x years) of the sum of `columns`, checking all years align."""
        series = []
        index = None
        for t in range(len(YEARS)):
            df = self.read(t, columns, demandonly, filters)
            if index is None:
                index = df.index
            elif not df.index.equals(index):
                raise ValueError(f"Rows of {self.path(t, demandonly)} don't match year 0")
            series.append(df[columns].sum(axis=1).to_numpy())
        return pd.DataFrame(np.column_stack(series), index=index, columns=YEARS)

    def lever_names(self):
        return list(self.read(0, ["GHG_total"]).index.names)


def write(df: pd.DataFrame, name: str, meta: dict | None = None):
    DATA.mkdir(parents=True, exist_ok=True)
    df.to_csv(DATA / f"{name}.csv", index=False, float_format="%.6g")
    if meta:
        (DATA / f"{name}.json").write_text(json.dumps(meta, indent=2, default=str) + "\n")
    print(f"  wrote data/{name}.csv ({len(df)} rows)")


def idx_baseline_levels(index: pd.MultiIndex, levers) -> np.ndarray:
    mask = np.ones(len(index), dtype=bool)
    for lever in levers:
        if lever in index.names:
            mask &= index.get_level_values(lever) == "1"
    return mask


def ensemble_tables(values: pd.DataFrame, quantity: str, subset: str, scale: float, bin_width: float,
                    extra_lines: dict[str, int] | None = None):
    """Summarise an ensemble of trajectories (solutions x years) as plotted.

    Returns (trajectories, histograms, summary):
      trajectories -- every k-th solution (as drawn as faint lines)
      histograms   -- per-year counts of all solutions in fixed-width bins
      summary      -- per-year n, min, max, baseline (and any extra named lines)
    """
    v = values.to_numpy() / scale
    n = v.shape[0]
    k_thin = max(1, n // NUM_TRAJECTORIES)
    pos = np.arange(0, n, k_thin)
    traj = pd.DataFrame(v[pos], columns=[str(y) for y in YEARS])
    traj.insert(0, "solution_index", pos)
    traj.insert(0, "subset", subset)
    traj.insert(0, "quantity", quantity)

    lo = np.floor(np.nanmin(v) / bin_width) * bin_width
    hi = np.ceil(np.nanmax(v) / bin_width) * bin_width + bin_width
    edges = np.round(np.arange(lo, hi + bin_width / 2, bin_width), 10)
    hist_rows = []
    for j, year in enumerate(YEARS):
        counts, _ = np.histogram(v[:, j], bins=edges)
        for c, a, b in zip(counts, edges[:-1], edges[1:]):
            hist_rows.append((quantity, subset, year, a, b, int(c)))
    hist = pd.DataFrame(hist_rows, columns=["quantity", "subset", "year", "bin_lower", "bin_upper", "count"])

    summary = pd.DataFrame({
        "quantity": quantity, "subset": subset, "year": YEARS,
        "n_solutions": n, "min": v.min(axis=0), "max": v.max(axis=0),
        "baseline": v[0],
    })
    for name, i in (extra_lines or {}).items():
        summary[name] = v[i]
    return traj, hist, summary


def box_stats(x: np.ndarray) -> dict:
    """Box-plot statistics with whiskers at the full range (as plotted)."""
    x = np.asarray(x, dtype=float)
    return {
        "n": len(x),
        "min": x.min() if len(x) else np.nan,
        "q1": np.quantile(x, 0.25) if len(x) else np.nan,
        "median": np.quantile(x, 0.5) if len(x) else np.nan,
        "q3": np.quantile(x, 0.75) if len(x) else np.nan,
        "max": x.max() if len(x) else np.nan,
    }


# ---------------------------------------------------------------------------
# Lever metadata
# ---------------------------------------------------------------------------


def extract_levers():
    from load_levers import read_levers

    levers = read_levers(str(MODEL_DIR / "levers.xlsx"))
    rows = []
    for lever in levers.levers:
        for level in lever.levels:
            rows.append({
                "lever_id": lever.lever_id,
                "lever_label": nice_labels.get(lever.lever_id, lever.label),
                "lever_description": lever.label,
                "level_id": level.level_id,
                "level_label": level.label,
                "n_levels": len(lever.levels),
                "enumerated": level.level_id in (lever.levels[0].level_id, lever.levels[-1].level_id),
                "demand_side": lever.lever_id in demand_side_levers,
            })
    write(pd.DataFrame(rows), "levers")


# ---------------------------------------------------------------------------
# Fig. 2 and Extended Data Fig. 3: solution space over time
# ---------------------------------------------------------------------------


def extract_fig2(res: Results):
    trajs, hists, summaries = [], [], []
    ghg = {}
    with step("Fig 2: emissions over time for three system boundaries"):
        for name, (_desc, cols) in EMISSION_DEFINITIONS.items():
            ghg[name] = res.sum_over_time(cols)
        i_min = int(np.argmin(ghg["total"][2050].to_numpy()))
        min_levels = dict(zip(ghg["total"].index.names, ghg["total"].index[i_min]))
        for name in EMISSION_DEFINITIONS:
            t, h, s = ensemble_tables(ghg[name], f"GHG_{name}", "all", KG_PER_GT, 0.1,
                                      extra_lines={"lowest_emissions_scenario": i_min})
            trajs.append(t); hists.append(h); summaries.append(s)
    write(pd.concat(trajs), "fig2_trajectories")
    write(pd.concat(hists), "fig2_histograms")
    write(pd.concat(summaries), "fig2_summary",
          meta={"lowest_emissions_solution_index": i_min, "lowest_emissions_levels": min_levels,
                "units": "GtCO2e per year"})

    with step("Fig 2d,e: contributions by stage (baseline and lowest-emissions scenarios)"):
        cols = sorted({c for cs in CONTRIBUTIONS.values() for c in cs})
        rows = []
        for t, year in enumerate(YEARS):
            df = res.read(t, cols)
            for scen, i in (("baseline", 0), ("lowest_emissions", i_min)):
                r = df.iloc[i]
                for label, cs in CONTRIBUTIONS.items():
                    rows.append((scen, year, label, sum(r[c] for c in cs) / KG_PER_GT))
        contrib = pd.DataFrame(rows, columns=["scenario", "year", "stage", "emissions_GtCO2e"])
    write(contrib, "fig2_contributions", meta={"lowest_emissions_solution_index": i_min})
    return ghg


def extract_ed3(res: Results, ghg_total: pd.DataFrame | None = None):
    """Three rows (GHG, biomass, fossil) x three columns (supply-side only, demand-side only, all)."""
    quantities = {
        "GHG_total": (["GHG_total"], KG_PER_GT, 0.1),
        "biomass_feedstock": (c_biomass, T_PER_MT, 50),
        "fossil_feedstock": (c_fossil, T_PER_MT, 30),
    }
    trajs, hists, summaries = [], [], []
    with step("ED Fig 3: solution space over time"):
        for q, (cols, scale, bw) in quantities.items():
            full = ghg_total if (q == "GHG_total" and ghg_total is not None) else res.sum_over_time(cols)
            demandonly = res.sum_over_time(cols, demandonly=True)
            supply_only = full[idx_baseline_levels(full.index, demand_side_levers)]
            for subset, d in (("supply_side_only", supply_only), ("demand_side_only", demandonly),
                              ("all", full)):
                assert np.allclose(d.iloc[0].to_numpy(), full.iloc[0].to_numpy()), \
                    f"{q}/{subset}: first row is not the baseline"
                t, h, s = ensemble_tables(d, q, subset, scale, bw)
                trajs.append(t); hists.append(h); summaries.append(s)
    write(pd.concat(trajs), "ed3_trajectories")
    write(pd.concat(hists), "ed3_histograms")
    write(pd.concat(summaries), "ed3_summary",
          meta={"units": {"GHG_total": "GtCO2e per year", "biomass_feedstock": "Mt per year",
                          "fossil_feedstock": "Mt per year"}})


# ---------------------------------------------------------------------------
# Fig. 3 and Extended Data Fig. 4: lever sensitivity (elementary effects, 2050)
# ---------------------------------------------------------------------------


def elementary_effects(series: pd.Series, lever: str) -> pd.Series:
    """Change in `series` from the lowest to the highest enumerated level of `lever`,
    for every combination of the other levers."""
    levels = sorted(series.index.get_level_values(lever).unique())
    a = series.xs(levels[0], level=lever)
    b = series.xs(levels[-1], level=lever)
    return (b - a).dropna()


def extract_sensitivity(res: Results):
    outputs = {
        "GHG_total": (["GHG_total"], KG_PER_GT, "GtCO2e"),
        "fossil_feedstock": (c_fossil, T_PER_MT, "Mt"),
        "biomass_feedstock": (c_biomass, T_PER_MT, "Mt"),
    }
    rows = []
    with step("Fig 3 / ED Fig 4: elementary effects of each lever in 2050"):
        for out, (cols, scale, unit) in outputs.items():
            s = res.read(6, cols)[cols].sum(axis=1) / scale
            for lever in s.index.names:
                if s.index.get_level_values(lever).nunique() < 2:
                    continue
                ee = elementary_effects(s, lever)
                levels = sorted(s.index.get_level_values(lever).unique())
                rows.append({
                    "output": out, "units": unit, "lever_id": lever,
                    "lever_label": nice_labels.get(lever, lever),
                    "from_level": levels[0], "to_level": levels[-1],
                    "one_at_a_time": ee.iloc[0],  # all other levers at baseline
                    **box_stats(ee.to_numpy()),
                    "mean": ee.mean(), "mean_abs": ee.abs().mean(), "std": ee.std(),
                })
    write(pd.DataFrame(rows), "sensitivity")


# ---------------------------------------------------------------------------
# Fig. 5: levers required to reach emissions thresholds (2050)
# ---------------------------------------------------------------------------


def extract_required_levers(res: Results):
    with step("Fig 5: lever settings required below each emissions threshold"):
        ghg = res.read(6, ["GHG_total"])["GHG_total"] / KG_PER_MT
        levels = ghg.index.to_frame(index=False)
        values = ghg.to_numpy()
        rows = []
        for thr in REQUIRED_LEVER_THRESHOLDS_MT:
            below = values < thr
            n_below = int(below.sum())
            for lever in levels.columns:
                all_levels = sorted(levels[lever].unique())
                if len(all_levels) < 2:
                    continue
                low_levels = sorted(levels.loc[below, lever].unique())
                required = low_levels[0] if (n_below and len(low_levels) == 1) else None
                rows.append({
                    "threshold_MtCO2e": thr, "n_solutions_below": n_below,
                    "lever_id": lever, "lever_label": nice_labels.get(lever, lever),
                    "levels_enumerated": "/".join(all_levels),
                    "levels_in_solutions_below": "/".join(low_levels),
                    "required_level": required,
                })
        df = pd.DataFrame(rows)
    write(df, "fig5_required_levers", meta={"n_solutions_total": int(len(values))})


# ---------------------------------------------------------------------------
# Fig. 6 and Extended Data Fig. 7: feedstock use under emissions limits (2050)
# ---------------------------------------------------------------------------


def extract_feedstocks(res: Results):
    with step("Fig 6 / ED Fig 7: feedstock use below emissions thresholds"):
        df = res.read(6, ["GHG_total"] + c_biomass + c_fossil)
        ghg = (df["GHG_total"] / KG_PER_MT).to_numpy()
        totals = {
            "biomass": (df[c_biomass].sum(axis=1) / T_PER_MT).to_numpy(),
            "fossil": (df[c_fossil].sum(axis=1) / T_PER_MT).to_numpy(),
        }
        no_demand = idx_baseline_levels(df.index, demand_side_levers)
        subsets = {"no_demand_side": no_demand, "with_demand_side": ~no_demand}

        rows = []
        for feed, tot in totals.items():
            for subset, mask in subsets.items():
                for thr in FEEDSTOCK_THRESHOLDS_MT:
                    sel = mask & (ghg < thr)
                    rows.append({"feedstock": feed, "subset": subset, "threshold_MtCO2e": thr,
                                 **box_stats(tot[sel]), "baseline": tot[0]})
        write(pd.DataFrame(rows), "fig6_feedstock_ranges")

        # ED Fig. 7: composition of evenly-spaced samples, sorted by total feedstock use
        comp_rows = []
        for feed, cols in (("biomass", c_biomass), ("fossil", c_fossil)):
            comp = df[cols].to_numpy() / T_PER_MT
            for subset, mask in subsets.items():
                for thr in COMPOSITION_THRESHOLDS_MT:
                    idx = np.nonzero(mask & (ghg < thr))[0]
                    if len(idx) == 0:
                        continue
                    order = idx[np.argsort(totals[feed][idx], kind="stable")]
                    pick = order[np.linspace(0, len(order) - 1, min(COMPOSITION_SAMPLES, len(order)), dtype=int)]
                    for rank, i in enumerate(pick):
                        comp_rows.append({
                            "feedstock": feed, "subset": subset, "threshold_MtCO2e": thr,
                            "n_solutions_below": len(idx), "sample_rank": rank, "solution_index": int(i),
                            "GHG_total_MtCO2e": ghg[i], "total_Mt": totals[feed][i],
                            **{c.replace("FeedstockInput_", ""): comp[i, j] for j, c in enumerate(cols)},
                        })
        write(pd.DataFrame(comp_rows), "ed7_feedstock_composition")


# ---------------------------------------------------------------------------
# Extended Data Figs 5 and 6: capacity changes
# ---------------------------------------------------------------------------


def process_mass_factors() -> pd.Series:
    """Mass throughput per unit of process activity, for each process (index: process id).

    The enumerated results store each process's activity, `ProcessThroughput_<id>`
    = max(X_j, Y_j), in its recipe's own reference units.  The recipes are fixed,
    so the process's mass throughput, max(total input, total output), is that
    activity times max(sum_i U_ij, sum_i S_ij).  (Checked against the mass
    throughputs from the individual model flows: equal to rounding error for
    every process, over a sample of lever settings and years.)
    """
    from collections import defaultdict

    cwd = os.getcwd()
    os.chdir(MODEL_DIR)  # load_model uses paths relative to model/
    try:
        import load_model
        from load_levers import read_levers

        model, recipe_data = load_model.build_model(load_model.load_model())
        load_model.define_model(model, recipe_data, read_levers("levers.xlsx"))
    finally:
        os.chdir(cwd)
    sums = defaultdict(lambda: {"U": 0.0, "S": 0.0})
    for key, value in recipe_data.items():  # keys are U[object, process] / S[object, process]
        sums[model.processes[int(key.indices[1])].id][str(key.base)] += float(value)
    return pd.Series({p: max(v["U"], v["S"]) for p, v in sums.items()})


def mass_throughputs(res: Results, factors: pd.Series, fixed_levers) -> tuple[pd.MultiIndex, list, np.ndarray]:
    """Process mass throughput [Mt] for each enumerated solution with `fixed_levers` at baseline.

    Returns (index, processes, array[solution, year, process]).
    """
    prefix = "ProcessThroughput_"
    procs = list(factors.index)
    columns = [prefix + p for p in procs]
    filters = [(lever, "==", "1") for lever in fixed_levers]
    index, thr = None, []
    for t in range(len(YEARS)):
        df = res.read(t, columns, filters=filters)
        if index is None:
            index = df.index
        elif not df.index.equals(index):
            raise ValueError(f"Rows of {res.path(t)} don't match year 0")
        thr.append(df[columns].to_numpy() * factors.to_numpy() / T_PER_MT)
    return index, procs, np.stack(thr, axis=1)


def capacity_gains_losses(index, procs, thr):
    """Cumulative year-on-year gains and losses in throughput of every process [Mt]."""
    d = np.diff(thr, axis=1)
    gains = pd.DataFrame(np.clip(d, 0, None).sum(axis=1), index=index, columns=procs)
    losses = pd.DataFrame(np.clip(-d, 0, None).sum(axis=1), index=index, columns=procs)
    return gains, losses


def extract_capacity(res: Results):
    with step("ED Figs 5, 6: process mass throughputs (activity x recipe mass factors)"):
        factors = process_mass_factors()
        print(f"  mass factors for {len(factors)} processes")

    with step("ED Fig 5: capacity changes vs 2050 polymer production emissions"):
        index, procs, thr = mass_throughputs(res, factors, ED5_FIXED_LEVERS)
        g, l = capacity_gains_losses(index, procs, thr)
        em = res.read(6, POLYMER_PRODUCTION_EMISSIONS + ["Production_polymers_virgin"],
                      filters=[(lever, "==", "1") for lever in ED5_FIXED_LEVERS])
        if not em.index.equals(index):
            raise ValueError("Rows of emissions and throughputs don't match")
        ed5 = pd.DataFrame({
            "solution_index": np.arange(len(em)),
            "capacity_gains_Mt": g.sum(axis=1).to_numpy(),
            "capacity_losses_Mt": l.sum(axis=1).to_numpy(),
            "polymer_production_emissions_GtCO2e":
                em[POLYMER_PRODUCTION_EMISSIONS].sum(axis=1).to_numpy() / KG_PER_GT,
            "virgin_polymer_production_Mt": em["Production_polymers_virgin"].to_numpy() / T_PER_MT,
        })
        levels = em.index.to_frame(index=False)
        for lever in levels.columns:
            if levels[lever].nunique() > 1:
                ed5[lever] = levels[lever].to_numpy()
        write(ed5, "ed5_capacity_vs_emissions",
              meta={"fixed_levers_at_baseline": ED5_FIXED_LEVERS, "year_of_emissions": 2050})

    with step("ED Fig 6: capacity changes by process"):
        index, procs, thr = mass_throughputs(res, factors, CAPACITY_FIXED_LEVERS)
        g, l = capacity_gains_losses(index, procs, thr)
        top = pd.concat([g.max(), l.max()], axis=1).max(axis=1).sort_values(ascending=False)
        top = list(top.index[:N_TOP_PROCESSES])
        stats_rows = []
        for rank, proc in enumerate(top):
            for metric, d in (("gains", g), ("losses", l)):
                x = d[proc].to_numpy()
                q1, q3 = np.quantile(x, [0.25, 0.75])
                iqr = q3 - q1
                inside = x[(x >= q1 - 1.5 * iqr) & (x <= q3 + 1.5 * iqr)]
                stats_rows.append({
                    "rank": rank + 1, "process": proc, "metric": metric, **box_stats(x),
                    "whisker_low": inside.min(), "whisker_high": inside.max(),
                    "n_outliers": int(((x < q1 - 1.5 * iqr) | (x > q3 + 1.5 * iqr)).sum()),
                })
        write(pd.DataFrame(stats_rows), "ed6_capacity_by_process",
              meta={"fixed_levers_at_baseline": CAPACITY_FIXED_LEVERS, "n_solutions": len(g)})
        per_solution = pd.concat({"gains": g[top], "losses": l[top]}, axis=1)
        per_solution.columns = [f"{proc}__{metric}" for metric, proc in per_solution.columns]
        lv = g.index.to_frame(index=False)
        lv = lv[[c for c in lv.columns if lv[c].nunique() > 1]]
        per_solution = pd.concat([lv, per_solution.reset_index(drop=True)], axis=1)
        per_solution.insert(0, "solution_index", np.arange(len(per_solution)))
        write(per_solution, "ed6_capacity_by_process_values")


# ---------------------------------------------------------------------------
# Fig. 4b: effect of bioethanol capacity on primary production routes (model runs)
# ---------------------------------------------------------------------------

FIG4B_FLOWS = {
    # label: (source object, target process prefix)
    "Ethanol to ethylene": ("EthylAlcohol", "DehydrationOfEthylAlcohol"),
    "Naphtha to ethylene": ("Naphtha", "SteamCrackingOfNaphtha"),
    "Naphtha to BTX": ("Naphtha", "CatalyticReformingOfNaphtha"),
}


def extract_fig4b(time_index=6):
    with step("Fig 4b: model runs at each bioethanol capacity level (2050)"):
        cwd = os.getcwd()
        os.chdir(MODEL_DIR)  # load_model uses paths relative to model/
        try:
            from load_levers import read_levers
            import load_model

            levers = read_levers("levers.xlsx")
            model, recipe_data = load_model.build_model(load_model.load_model())
            load_model.define_model(model, recipe_data, levers)
            flows = model.to_flows(recipe_data, flow_ids=True).set_index("id")
            func = model.lambdify(recipe_data)
            baseline = {lv.lever_id: lv.levels[0].level_id for lv in levers.levers}
            lever = next(lv for lv in levers.levers if lv.lever_id == "bioethanol_capacity")
            rows = []
            for level in lever.levels:
                params = levers.get_params({**baseline, lever.lever_id: level.level_id}, time_index)
                with np.errstate(invalid="ignore"):
                    values = func(params)
                for label, (src, tgt) in FIG4B_FLOWS.items():
                    ids = flows.index[(flows.source == src) & flows.target.str.startswith(tgt)]
                    rows.append({
                        "bioethanol_level": level.level_id, "bioethanol_level_label": level.label,
                        "flow": label, "source": src, "target_processes": "; ".join(sorted(flows.loc[ids, "target"])),
                        "value_Mt": sum(float(values[i]) for i in ids) / T_PER_MT,
                    })
        finally:
            os.chdir(cwd)
    write(pd.DataFrame(rows), "fig4b_bioethanol", meta={"year": YEARS[time_index]})


def extract_sankey_flows(time_index=0):
    """The model's flows in the baseline scenario, as drawn in the Sankey diagrams (2020)."""
    with step("Sankey diagrams: baseline flows in 2020 (model run)"):
        cwd = os.getcwd()
        os.chdir(MODEL_DIR)  # load_model uses paths relative to model/
        try:
            from load_levers import read_levers
            import load_model

            levers = read_levers("levers.xlsx")
            model, recipe_data = load_model.build_model(load_model.load_model())
            load_model.define_model(model, recipe_data, levers)
            flows = model.to_flows(recipe_data, flow_ids=True)
            func = model.lambdify(recipe_data)
            baseline = {lv.lever_id: lv.levels[0].level_id for lv in levers.levers}
            with np.errstate(invalid="ignore"):
                values = func(levers.get_params(baseline, time_index))
        finally:
            os.chdir(cwd)
        flows = pd.DataFrame({
            "id": flows["id"],
            "source": flows["source"],
            "target": flows["target"],
            "material": flows["material"],
            "value": [float(values[i]) for i in flows["id"]],
        })
    out = DATA / "sankeys"
    out.mkdir(parents=True, exist_ok=True)
    # Full precision: this is the input to make_sankey_data.py, not a plotted summary
    flows.to_csv(out / "flows_2020.csv", index=False, float_format="%.12g")
    from load_model_fertilisers import fertiliser_names

    (out / "flows_2020.json").write_text(json.dumps(
        {"year": YEARS[time_index], "scenario": "baseline (all levers at level 1)", "units": "t/yr",
         "units_note": "except the fertiliser flows (materials " + ", ".join(fertiliser_names) +
                       "), which are in kt of nitrogen per year (ktN/yr); they are not drawn in the Sankeys"},
        indent=2) + "\n")
    print(f"  wrote data/sankeys/flows_2020.csv ({len(flows)} rows)")


# ---------------------------------------------------------------------------


STEPS = ["levers", "fig2", "ed3", "fig3", "fig5", "fig6", "capacity", "fig4b", "sankey_flows"]


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--outputs", type=Path, default=HERE.parent / "outputs",
                   help="directory containing enumerated_results_*.parquet")
    p.add_argument("--only", default=",".join(STEPS), help=f"comma-separated subset of {STEPS}")
    p.add_argument("--skip-model", action="store_true",
                   help="skip the steps that load the model (Fig 4b, capacity changes, Sankey flows)")
    args = p.parse_args(argv)
    only = set(args.only.split(","))
    unknown = only - set(STEPS)
    if unknown:
        p.error(f"unknown steps {unknown}")

    res = Results(args.outputs)
    ghg = None
    if "levers" in only:
        extract_levers()
    if "fig2" in only:
        ghg = extract_fig2(res)
    if "ed3" in only:
        extract_ed3(res, ghg_total=ghg["total"] if ghg else None)
    if "fig3" in only:
        extract_sensitivity(res)
    if "fig5" in only:
        extract_required_levers(res)
    if "fig6" in only:
        extract_feedstocks(res)
    if "capacity" in only and not args.skip_model:
        extract_capacity(res)
    if "fig4b" in only and not args.skip_model:
        extract_fig4b()
    if "sankey_flows" in only and not args.skip_model:
        extract_sankey_flows()


if __name__ == "__main__":
    main()
