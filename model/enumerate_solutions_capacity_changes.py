#!/usr/bin/env python3

import sys
import numpy as np
import logging
import re
import pandas as pd
import json
from tqdm import tqdm

from load_levers import read_levers

levers = read_levers("levers.xlsx")


import load_model


def flow_table(lever_settings, time_index=0):
    """Return a flow table for the given lever settings and time."""
    params = levers.get_params(lever_settings, time_index=time_index)

    # Should disable this for testing, but in some cases it's not a problem because the
    # invalid division-by-zero is in a branch of the piecewise expression which will not be reached.
    with np.errstate(invalid="ignore"):
        new_values = func(params)

    flows = flows_sym.copy().set_index("id")
    del flows["metric"]
    for k, row in flows.iterrows():
        # Units in the model are tonnes, data in flows table is in Mt. FIXME:
        # the units for the fertilier model are different, currently not a
        # problem as they are not included in any Sankey diagrams.
        flows.loc[k, "value"] = np.round(new_values[k] / 1e6, 1)
    return flows


def calc_process_throughputs_from_flows(flows):
    """The process throughput is the max of the input and output flows."""
    process_ids = [p.id for p in model.processes]
    return pd.concat([
        flows[flows["source"].isin(process_ids)].groupby("source")["value"].sum(),
        flows[flows["target"].isin(process_ids)].groupby("target")["value"].sum(),
    ], axis=1).max(axis=1)


def calc_process_throughputs(lever_settings):
    """Calculate process throughputs for all processes for all years."""
    process_throughputs = pd.DataFrame({
        2020 + 5 * it: calc_process_throughputs_from_flows(
            flow_table(lever_settings, time_index=it)
        )
        for it in range(7)
    })
    return process_throughputs


def calc_capacity_stats(process_throughputs):
    diffs = process_throughputs.diff(axis="columns")
    capacity_stats = pd.DataFrame({
        "initial": process_throughputs[2020],
        "min": process_throughputs.min(axis="columns"),
        "max": process_throughputs.max(axis="columns"),
        "gains": diffs[diffs > 0].sum(axis="columns"),
        "losses": -diffs[diffs < 0].sum(axis="columns"),
    })
    capacity_stats["extra"] = (capacity_stats["max"] - capacity_stats["initial"]).clip(lower=0)
    return capacity_stats


def enumerate_lever_settings(levers, fixed_levers=None):
    if fixed_levers is None:
        fixed_levers = {}
    if not levers:
        yield {}
        return
    next_lever = levers[0]
    rest_levers = levers[1:]
    if next_lever.lever_id in fixed_levers:
        level_idx = fixed_levers[next_lever.lever_id]
        levels = [next_lever.levels[level_idx]]
    elif len(next_lever.levels) > 1:
        levels = [next_lever.levels[0], next_lever.levels[-1]]
    else:
        levels = [next_lever.levels[0]]
    for level in levels:
        for settings in enumerate_lever_settings(rest_levers, fixed_levers):
            yield {**settings, next_lever.lever_id: level.level_id}


lever_ids = [lever.lever_id for lever in levers.levers]

def task(lever_settings):
    process_throughputs = calc_process_throughputs(lever_settings)
    # capacity_stats = calc_capacity_stats(process_throughputs)
    # results = capacity_stats.unstack().to_dict()
    results = process_throughputs.stack().to_dict()
    idx = tuple([lever_settings[k] for k in lever_ids])
    # print(idx)
    return (idx, results)


# def calculate_results(settings):
#     data = [task(s) for s in settings[:10]]
#     index = pd.MultiIndex.from_tuples([x[0] for x in data], names=lever_ids)
#     df = pd.DataFrame.from_records([x[1] for x in data], index=index)
#     df.columns = pd.MultiIndex.from_tuples(df.columns)
#     return df

flows_sym = None
func = None
model = None
# func_other = None

import os

def worker_initializer(model_data):
    print("===== INIT", os.getpid())

    global flows_sym, func, model
    model_builder, recipe_data = load_model.build_model(model_data, levers)
    other_results = load_model.define_model(model_builder, recipe_data, levers)

    model = model_builder.build(recipe_data)
    flows_sym = model.to_flows(flow_ids=True)
    # 'math' avoids sympy's numpy printer, which is pathologically slow (and
    # per flowprog's own docs, occasionally incorrect) printing the nested
    # Piecewise expressions this model produces. We only ever evaluate one
    # scalar scenario at a time, so there's no vectorisation to lose.
    func = model.lambdify(modules="math")
    # func_other = model.lambdify(expressions=other_results, modules="math")

    print("***** DONE", os.getpid())

FIXED_LEVERS = {
    'fertiliser_demand': 0,
    'fertiliser_use_phase': 0,
    'fertiliser_production': 0,
    'electricity_emission_factor': 0,
    'natural_gas_emission_factor': 0,
    'ccs_incineration': 0,
    'ccs_process_emissions': 0,
    'ccs_utility_combustion': 0,
}
    
from multiprocessing import Pool

if __name__ == "__main__":

    import sys
    tag = (f"_{sys.argv[1]}" if len(sys.argv) > 1 else "")

    # Load data from RDF (slow)
    model_data = load_model.load_model()

    
    print("** Skipping enumerating levers: ", list(FIXED_LEVERS.keys()))
    # levers_to_enumerate = levers.levers[3:]
    # skipped_settings = next(enumerate_lever_settings(levers.levers[:3]))
    # settings = enumerate_lever_settings(levers_to_enumerate)
    # settings = islice(enumerate_lever_settings(levers.levers), N_stop)
    # N_total = N_stop

    N_total = np.prod([
        (1 if lever.lever_id in FIXED_LEVERS else min(2, len(lever.levels)))
        for lever in levers.levers
    ])

    with Pool(initializer=worker_initializer, initargs=(model_data,)) as p:
        data = list(tqdm(p.imap_unordered(
            task,
            enumerate_lever_settings(levers.levers, FIXED_LEVERS),
            chunksize=20,
        ), total=N_total))

    # data = [
    #     task({**skipped_settings, **s})
    #     for s in tqdm(settings, total=N_total)
    # ]

    index = pd.MultiIndex.from_tuples([x[0] for x in data], names=lever_ids)
    df = pd.DataFrame.from_records([x[1] for x in data], index=index)
    df.columns = pd.MultiIndex.from_tuples(df.columns)

    df.to_parquet(
        f"../outputs/enumerated_results_capacity_changes{tag}.parquet"
    )

    # n_combinations = np.product([min(1, len(lever.levels)) for lever in levers.levers])
    # results = [
    #     task(x, time_index=time_index)
    #     for x in tqdm(enumerate_lever_settings(levers.levers), total=n_combinations)
    # ]

    # df = pd.DataFrame(results)
    # # df.to_csv(f"enumerated_results_{time_index}.csv", index=False)
    # df.set_index(list(df.columns[: len(levers.levers)])).to_parquet(
    #     f"../outputs/enumerated_results_capacity_changes_{time_index}.parquet"
    # )
