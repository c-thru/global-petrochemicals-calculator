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


def sample_lever_settings(levers, rng):
    result = {}
    for lever in levers:
        result[lever.lever_id] = str(rng.choice([level.level_id for level in lever.levels]))
    return result


def task(lever_settings, time_index):
    return {**lever_settings, "time_index": time_index, **get_model_output(lever_settings, time_index=time_index)}


# from multiprocessing import Pool

if __name__ == "__main__":
    # with Pool(5) as p:
    #     results = list(p.imap_unordered(
    #         task,
    #         enumerate_lever_settings(levers.levers[:3]),
    #         chunksize=20,
    #     ))

    seed = int(sys.argv[1])
    rng = np.random.default_rng(seed=seed)

    num_samples = 50000
    lever_settings = (
        sample_lever_settings(levers.levers, rng)
        for _ in range(num_samples)
    )
    results = [
        task(x, time_index=time_index)
        for x in tqdm(lever_settings, total=num_samples)
        for time_index in range(1, 7)
    ]

    df = pd.DataFrame(results)
    # Index from lever settings plus time index
    df.set_index(list(df.columns[: len(levers.levers) + 1])).to_parquet(
        f"../outputs/sampled_results_seed{seed}.parquet"
    )
