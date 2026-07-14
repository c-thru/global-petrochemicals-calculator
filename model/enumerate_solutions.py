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

model_data = load_model.load_model()
model_builder, recipe_data = load_model.build_model(model_data, levers)
other_results = load_model.define_model(model_builder, recipe_data, levers)

model = model_builder.build(recipe_data)
flows_sym = model.to_flows(flow_ids=True)
# 'math' avoids sympy's numpy printer, which is pathologically slow (and per
# flowprog's own docs, occasionally incorrect) printing the nested Piecewise
# expressions this model produces. We only ever evaluate one scalar scenario
# at a time, so there's no vectorisation to lose.
func = model.lambdify(modules="math")
func_other = model.lambdify(expressions=other_results, modules="math")


def get_model_output(lever_settings, time_index):
    params = levers.get_params(lever_settings, time_index=time_index)
    # Should disable this for testing, but in some cases it's not a problem because the
    # invalid division-by-zero is in a branch of the piecewise expression which will not be reached.
    with np.errstate(invalid="ignore"):
        result = func_other(params)
    return {
        k: float(v) if isinstance(v, np.ndarray) and v.ndim == 0 else v
        for k, v in result.items()
    }


def enumerate_lever_settings(levers):
    if not levers:
        yield {}
        return
    next_lever = levers[0]
    rest_levers = levers[1:]
    levels = (
        [next_lever.levels[0], next_lever.levels[-1]]
        if len(next_lever.levels) > 1
        else [next_lever.levels[0]]
    )
    for level in levels:
        for settings in enumerate_lever_settings(rest_levers):
            yield {**settings, next_lever.lever_id: level.level_id}


def enumerate_lever_settings_filtered(levers, ids_to_include):
    if not levers:
        yield {}
        return
    next_lever = levers[0]
    rest_levers = levers[1:]
    levels = (
        next_lever.levels
        if next_lever.lever_id in ids_to_include
        else next_lever.levels[0:1]
    )
    for level in levels:
        for settings in enumerate_lever_settings_filtered(rest_levers, ids_to_include):
            yield {**settings, next_lever.lever_id: level.level_id}


def task(lever_settings, time_index):
    return {**lever_settings, **get_model_output(lever_settings, time_index=time_index)}


# from multiprocessing import Pool

if __name__ == "__main__":
    # with Pool(5) as p:
    #     results = list(p.imap_unordered(
    #         task,
    #         enumerate_lever_settings(levers.levers[:3]),
    #         chunksize=20,
    #     ))

    time_index = int(sys.argv[1])
    if len(sys.argv) >= 3 and sys.argv[2] == "demand-only":
        print("## DEMAND-ONLY FULL SAMPLING ##")
        demand_side_levers = [
            "product_demand", "extra_demand", "fertiliser_demand", "recycling", "final_treatment"
        ]
        n_combinations = np.prod([
            len(lever.levels) if lever.lever_id in demand_side_levers else 1
            for lever in levers.levers
        ])
        lever_settings = enumerate_lever_settings_filtered(levers.levers, demand_side_levers)
        output_filename = f"../outputs/enumerated_results_{time_index}_demandonly.parquet"
    else:
        n_combinations = np.prod([min(2, len(lever.levels)) for lever in levers.levers])
        lever_settings = enumerate_lever_settings(levers.levers)
        output_filename = f"../outputs/enumerated_results_{time_index}.parquet"

    results = [
        task(x, time_index=time_index)
        for x in tqdm(lever_settings, total=n_combinations)
    ]

    df = pd.DataFrame(results)
    # df.to_csv(f"enumerated_results_{time_index}.csv", index=False)
    df.set_index(list(df.columns[: len(levers.levers)])).to_parquet(output_filename)
