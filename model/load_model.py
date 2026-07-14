import sympy as sy
from flowprog import ModelBuilder, ModelStructure, Object, Process, load_from_rdf
from flowprog.boundary_processes import Source, add_boundary_processes
from rdflib import Namespace, Graph

from boundary_structure import (
    CAPTURED_CO2_EXCHANGE_ID,
    ELECTRICITY_EXCHANGE_ID,
    ELEMENTARY_EXCHANGES,
    ENERGY,
    FEEDSTOCK_EXCHANGE_ID,
    FEEDSTOCKS,
    LOW_CARBON_ELECTRICITY_EF,
    LOW_CARBON_ELECTRICITY_PROCESSES,
    NATURAL_GAS_ENERGY_CONTENT_MJ_PER_T,
    PROCESS_HEAT_COMBUSTION_EXCHANGE_ID,
    PROCESS_HEAT_WTT_EXCHANGE_ID,
    a_ccs_utility_combustion,
    no_boundary_market_warning,
    processes_with_param_prefix,
    symbolize_fragment,
)

rdf_data_path = "../system-definitions/_build/html/output.ttl"
ukf_data_path = "../datasources/ukfires-production-system/output.ttl"
model_def_paths = [
    "model_polymers.ttl",
    "model_fertilisers.ttl",
]

MODEL_NS = Namespace("http://c-thru.org/analyses/calculator/model/")
model_uri = MODEL_NS["Model"]


def load_model():
    print("Loading RDF data...")
    g = Graph(store="Oxigraph")
    g.open("rdf_data_store")
    try:
        g.parse(rdf_data_path, format="ttl")
        for model_def_path in model_def_paths:
            g.parse(model_def_path, format="ttl")

        model_data = load_from_rdf.query_endpoint(g, model_uri)
    finally:
        g.close()
    print(" done")

    return model_data


def build_model(model_data, levers):
    """Return a (ModelBuilder, recipe_data) pair ready for the build-time steps
    in define_model(). Call `builder.build(recipe_data)` afterwards to get an
    evaluable model for `.to_flows()` / `.lambdify()`.

    Beyond the plain RDF-derived structure, this also:
    - adds Electricity/LowCarbonElectricity/ProcessHeat consumption to every
      process with an electricity/process-heat requirement (derived from
      `levers`, since which processes need this is only known via the lever
      parameter declarations);
    - declares the elementary exchanges used by the emissions calculation
      (see boundary_structure.py);
    - adds generated Source boundary processes for feedstocks with no
      pre-existing supplying process, and for the 3 utility objects above.

    See load_model_polymers.py's calc_emissions()/calc_utility_requirements()
    for how these are consumed.
    """
    object_types, recipe_builders = model_data

    processes_with_elec_req = set(processes_with_param_prefix(levers, "ElecReq_"))

    processes = []
    recipes = {}
    for k, consumes, produces in recipe_builders:
        process_id = load_from_rdf.strip_uri(k)
        consumes_ids = [load_from_rdf.strip_uri(x) for x, metric, value in consumes]
        if process_id in processes_with_elec_req:
            if process_id in LOW_CARBON_ELECTRICITY_PROCESSES:
                consumes_ids = consumes_ids + ["LowCarbonElectricity"]
            else:
                consumes_ids = consumes_ids + ["Electricity"]
            consumes_ids = consumes_ids + ["ProcessHeat"]
        processes.append(
            Process(
                id=process_id,
                produces=[load_from_rdf.strip_uri(x) for x, metric, value in produces],
                consumes=consumes_ids,
            )
        )
        recipes[process_id] = (
            {
                load_from_rdf.strip_uri(x): (metric, value)
                for x, metric, value in consumes
            },
            {
                load_from_rdf.strip_uri(x): (metric, value)
                for x, metric, value in produces
            },
        )

    objects = [
        Object(
            id=load_from_rdf.strip_uri(x["object"]),
            metric=x.get("metric", load_from_rdf.QUANTITYKIND.Mass),
            has_market=bool(x.get("hasMarket")),
        )
        for x in object_types
    ] + [
        Object(id="Electricity", metric=ENERGY, has_market=True),
        Object(id="LowCarbonElectricity", metric=ENERGY, has_market=True),
        Object(id="ProcessHeat", metric=ENERGY, has_market=True),
    ]

    base_structure = ModelStructure(processes, objects, ELEMENTARY_EXCHANGES)

    boundary_specs = [
        Source(
            f.object_id,
            exchanges={
                FEEDSTOCK_EXCHANGE_ID: sy.Symbol(f"EF_Feedstock_{f.object_id}")
            },
        )
        for f in FEEDSTOCKS
        if f.boundary
    ] + [
        Source(
            "Electricity",
            exchanges={ELECTRICITY_EXCHANGE_ID: sy.Symbol("EF_Utility_Electricity")},
        ),
        Source(
            "LowCarbonElectricity",
            exchanges={ELECTRICITY_EXCHANGE_ID: LOW_CARBON_ELECTRICITY_EF},
        ),
        Source(
            "ProcessHeat",
            exchanges={
                PROCESS_HEAT_COMBUSTION_EXCHANGE_ID: (
                    sy.Symbol("EF_Utility_NaturalGas") * (1 - a_ccs_utility_combustion)
                ),
                PROCESS_HEAT_WTT_EXCHANGE_ID: (
                    sy.Symbol("EF_Feedstock_NaturalGas")
                    / NATURAL_GAS_ENERGY_CONTENT_MJ_PER_T
                ),
                CAPTURED_CO2_EXCHANGE_ID: (
                    sy.Symbol("EF_Utility_NaturalGas") * a_ccs_utility_combustion
                ),
            },
        ),
    ]
    with no_boundary_market_warning():
        new_structure, fragment = add_boundary_processes(base_structure, boundary_specs)

    builder = ModelBuilder.from_structure(new_structure)

    recipe_data = {}
    for p in builder.processes:
        if p.id not in recipes:
            # Generated boundary Source processes: their recipe comes from
            # `fragment` below, not the RDF-derived `recipes`.
            continue
        j = builder._lookup_process(p.id)
        consumes, produces = recipes[p.id]
        for obj, (metric, value) in consumes.items():
            i = builder._lookup_object(obj)
            expected_metric = builder.objects[i].metric
            if metric != expected_metric:
                raise ValueError(
                    "Expected metric %r for %r but got %r"
                    % (str(expected_metric), str(obj), str(metric))
                )
            recipe_data[builder.U[i, j]] = value
        for obj, (metric, value) in produces.items():
            i = builder._lookup_object(obj)
            expected_metric = builder.objects[i].metric
            if metric != expected_metric:
                raise ValueError(
                    "Expected metric %r for %r but got %r"
                    % (str(expected_metric), str(obj), str(metric))
                )
            recipe_data[builder.S[i, j]] = value

    recipe_data.update(symbolize_fragment(builder, fragment))

    for process_id in processes_with_elec_req:
        j = builder._lookup_process(process_id)
        elec_object_id = (
            "LowCarbonElectricity"
            if process_id in LOW_CARBON_ELECTRICITY_PROCESSES
            else "Electricity"
        )
        i_elec = builder._lookup_object(elec_object_id)
        recipe_data[builder.U[i_elec, j]] = sy.Symbol(f"ElecReq_{process_id}")
        i_heat = builder._lookup_object("ProcessHeat")
        recipe_data[builder.U[i_heat, j]] = sy.Symbol(f"NGReq_{process_id}")

    return builder, recipe_data


# def solution_to_flows(flows_sym, values):
#     # all_values = {**recipe_data, **values}
#     # return m.to_flows(all_values)
#     flows = flows_sym.copy()
#     for i, row in flows.iterrows():
#         row["value"] = row["value"].xreplace(values)
#     return flows

from attrs import evolve
import numpy as np


def subs_in_sankey_data(sankey_data, func, params, index=None):
    #     values = np.array(func({str(x): y for x, y in params.items()}))
    #     values[values < 1e-15] = 0
    #     if index is None:
    #         pass  # indexed by integers
    #     else:
    #         values = dict(zip(index, values))
    values = func(params)
    new_links = [
        evolve(
            link,
            data={**link.data, "value": sum(values[f] for f in link.original_flows)},
        )
        for link in sankey_data.links
    ]
    new_links_filtered = [link for link in new_links if link.data["value"] > 1e-6]
    new_sankey_data = evolve(sankey_data, links=new_links_filtered)
    return new_sankey_data


def reset_value_in_sankey_data(sankey_data, value=0):
    """Reset "value" attribute, which may not be JSON serialisable."""
    new_links = [
        evolve(
            link,
            data={**link.data, "value": value},
        )
        for link in sankey_data.links
    ]
    return evolve(sankey_data, links=new_links)


from load_model_polymers import define_polymer_model
from load_model_fertilisers import define_fertiliser_model


def define_model(model, recipe_data, levers):
    """Build the complete model and expressions for other results."""

    processes_with_process_emissions = set(
        processes_with_param_prefix(levers, "DirProcEmis_CH4_")
    )

    # Define the model logic
    other_results_polymer = define_polymer_model(
        model, recipe_data, processes_with_process_emissions
    )

    other_results_fertiliser = define_fertiliser_model(model)

    # Merge other results, add total stats
    other_results = {**other_results_polymer, **other_results_fertiliser}
    other_results["GHG_biomass"] = other_results["GHG_biomass_nonfertiliser"]
    other_results["GHG_production"] = (
        other_results["GHG_production_nonfertiliser"]
        + other_results["GHG_production_fertiliser"]
    )
    other_results["GHG_use"] = other_results["GHG_use_fertiliser"]
    other_results["GHG_eol"] = other_results["GHG_eol_nonfertiliser"]
    other_results["GHG_total"] = (
        other_results["GHG_biomass"]
        + other_results["GHG_production"]
        + other_results["GHG_use"]
        + other_results["GHG_eol"]
    )

    return other_results
