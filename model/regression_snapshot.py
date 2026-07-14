#!/usr/bin/env python3
"""Regression test capturing model outputs for a small set of lever settings.

Used to check that the model produces the same outputs before and after
migrating to a new version of flowprog. See enumerate_solutions.py for the
full (much slower) enumeration this is cut down from.

Usage:
    python regression_snapshot.py capture   # (re)write the golden snapshot
    python regression_snapshot.py verify    # compare current model against it
"""

import sys
import json
from pathlib import Path

import numpy as np

from load_levers import read_levers
import load_model

# Most levers only start to diverge from baseline in later years, so testing
# 2020 (time_index 0) doesn't exercise much -- just use the last time step.
TIME_INDEX = 6

SNAPSHOT_PATH = Path(__file__).parent / "tests" / "golden_snapshot.json"


def build_model():
    levers = read_levers("levers.xlsx")
    model_data = load_model.load_model()
    model_builder, recipe_data = load_model.build_model(model_data, levers)
    other_results = load_model.define_model(model_builder, recipe_data, levers)
    model = model_builder.build(recipe_data)
    # 'math' avoids sympy's numpy printer, which is pathologically slow (and
    # per flowprog's own docs, occasionally incorrect) printing the nested
    # Piecewise expressions this model produces. We only ever evaluate one
    # scalar scenario at a time, so there's no vectorisation to lose.
    func_other = model.lambdify(expressions=other_results, modules="math")
    return levers, func_other


def get_model_output(func_other, levers, lever_settings, time_index):
    params = levers.get_params(lever_settings, time_index=time_index)
    # Some invalid division-by-zero warnings arise in branches of piecewise
    # expressions that aren't actually reached; safe to ignore here.
    with np.errstate(invalid="ignore"):
        result = func_other(params)
    return {
        k: float(v) if isinstance(v, np.ndarray) and v.ndim == 0 else v
        for k, v in result.items()
    }


def build_scenarios(levers):
    """A small set of lever setting combinations, not the full 2^N enumeration.

    - "baseline": every lever at its first level.
    - "all_last": every lever at its last level.
    - "only_<lever_id>": baseline except one lever moved to its last level,
      one at a time -- isolates each lever's individual effect.
    """
    baseline = {lever.lever_id: lever.levels[0].level_id for lever in levers.levers}
    all_last = {lever.lever_id: lever.levels[-1].level_id for lever in levers.levers}

    scenarios = {
        "baseline": baseline,
        "all_last": all_last,
    }
    for lever in levers.levers:
        if len(lever.levels) < 2:
            continue
        settings = dict(baseline)
        settings[lever.lever_id] = lever.levels[-1].level_id
        scenarios[f"only_{lever.lever_id}"] = settings

    return scenarios


def capture():
    levers, func_other = build_model()
    scenarios = build_scenarios(levers)

    snapshot = {
        "time_index": TIME_INDEX,
        "scenarios": {
            name: {
                "lever_settings": settings,
                "results": get_model_output(
                    func_other, levers, settings, TIME_INDEX
                ),
            }
            for name, settings in scenarios.items()
        },
    }

    SNAPSHOT_PATH.parent.mkdir(exist_ok=True)
    with open(SNAPSHOT_PATH, "w") as f:
        json.dump(snapshot, f, indent=2, sort_keys=True)

    print(f"Wrote {len(scenarios)} scenarios to {SNAPSHOT_PATH}")


def verify(rtol=1e-6, atol=1e-3):
    with open(SNAPSHOT_PATH) as f:
        snapshot = json.load(f)

    if snapshot["time_index"] != TIME_INDEX:
        raise ValueError(
            f"Snapshot was captured with time_index={snapshot['time_index']}, "
            f"but this script now uses TIME_INDEX={TIME_INDEX}"
        )

    levers, func_other = build_model()

    n_checked = 0
    n_failed = 0
    for name, case in snapshot["scenarios"].items():
        expected = case["results"]
        actual = get_model_output(
            func_other, levers, case["lever_settings"], TIME_INDEX
        )

        if set(expected) != set(actual):
            n_failed += 1
            print(f"[{name}] MISMATCHED KEYS")
            print(f"  missing from actual: {sorted(set(expected) - set(actual))}")
            print(f"  extra in actual:     {sorted(set(actual) - set(expected))}")
            continue

        bad = {}
        for k in expected:
            if not np.isclose(expected[k], actual[k], rtol=rtol, atol=atol):
                bad[k] = (expected[k], actual[k])
        n_checked += 1
        if bad:
            n_failed += 1
            print(f"[{name}] {len(bad)} value(s) differ:")
            for k, (exp, act) in bad.items():
                print(f"  {k}: expected {exp!r}, got {act!r}")

    print(f"\n{n_checked - n_failed}/{n_checked} scenarios matched")
    if n_failed:
        sys.exit(1)


if __name__ == "__main__":
    mode = sys.argv[1] if len(sys.argv) > 1 else "verify"
    if mode == "capture":
        capture()
    elif mode == "verify":
        verify()
    else:
        raise SystemExit(f"Unknown mode {mode!r}, expected 'capture' or 'verify'")
