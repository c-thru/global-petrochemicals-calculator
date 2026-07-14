"""Elementary exchanges and feedstock/utility boundary-process definitions
shared between load_model.py (which builds the model structure) and
load_model_polymers.py (which reports on it). Kept in its own module -- with
no dependency on either -- to avoid a circular import between the two.
"""

import logging
from dataclasses import dataclass

import sympy as sy
from flowprog import ElementaryExchange
from rdflib import URIRef

MASS = URIRef("http://qudt.org/vocab/quantitykind/Mass")
ENERGY = URIRef("http://qudt.org/vocab/quantitykind/Energy")

# Elementary exchanges used by the B-based part of the emissions calculation in
# load_model_polymers.py:
# - Speciated direct process emissions (CO2/CH4/N2O, GWP-characterisable).
# - GHG_upstream_Feedstock: one pre-characterised aggregate for the
#   cradle-to-gate burden of every feedstock crossing the model boundary
#   (fossil paraffins via their existing OilRefining* processes, plus every
#   other feedstock -- NaturalGas, Coal, biomass, CapturedCarbonDioxide --
#   via a generated Source boundary process; see FEEDSTOCK_BOUNDARY_OBJECTS
#   / load_model.build_model()'s use of add_boundary_processes()).
# - GHG_upstream_Electricity: cradle-to-gate carbon intensity of electricity
#   supply. Electricity and LowCarbonElectricity (a distinct quality feeding
#   WaterElectrolysisForHydrogen, the green-hydrogen route) are distinct
#   objects with distinct Source processes, so each carries its own B value
#   on this one exchange.
# - GHG_ProcessHeat_Combustion / GHG_upstream_ProcessHeat: process heat (from
#   natural gas combustion) is modelled as its own boundary-supplied object
#   rather than mixed into NaturalGas-the-feedstock's technosphere flow, so
#   that combustion (abatable via CCS) and well-to-tank upstream burdens stay
#   two distinct, separately-reportable exchanges.
# - CO2_captured: the CCS counterpart of the abated exchanges above. Every
#   process with an abated B entry (direct process emissions; process heat
#   combustion below) also gets a captured B entry for the same raw quantity
#   times the complementary (captured) fraction, so "total CCS" is just an
#   aggregate over this one exchange.
FEEDSTOCK_EXCHANGE_ID = "GHG_upstream_Feedstock"
ELECTRICITY_EXCHANGE_ID = "GHG_upstream_Electricity"
PROCESS_HEAT_COMBUSTION_EXCHANGE_ID = "GHG_ProcessHeat_Combustion"
PROCESS_HEAT_WTT_EXCHANGE_ID = "GHG_upstream_ProcessHeat"
CAPTURED_CO2_EXCHANGE_ID = "CO2_captured"

ELEMENTARY_EXCHANGES = [
    ElementaryExchange(id="CO2", metric=MASS),
    ElementaryExchange(id="CH4", metric=MASS),
    ElementaryExchange(id="N2O", metric=MASS),
    ElementaryExchange(id=FEEDSTOCK_EXCHANGE_ID, metric=MASS),
    ElementaryExchange(id=ELECTRICITY_EXCHANGE_ID, metric=MASS),
    ElementaryExchange(id=PROCESS_HEAT_COMBUSTION_EXCHANGE_ID, metric=MASS),
    ElementaryExchange(id=PROCESS_HEAT_WTT_EXCHANGE_ID, metric=MASS),
    ElementaryExchange(id=CAPTURED_CO2_EXCHANGE_ID, metric=MASS),
]


@dataclass(frozen=True)
class Feedstock:
    """One row of the feedstock table: (object, emissions-reporting group,
    supplying process) -- the single source of truth for every feedstock
    crossing the model boundary, consumed both by load_model.build_model()
    (to generate the Source boundary process for objects with no
    pre-existing supplier) and by load_model_polymers.py's
    feedstock_emissions_params/FEEDSTOCK_PROCESS_OBJECTS (to generate the
    corresponding reporting groupings).

    :param group: Emissions-reporting group ("fossil"/"biomass"/"co2"), used
        by load_model_polymers.calc_emissions() for Emissions_Feedstock_{group}.
    :param boundary: True (default) if the object has no pre-existing
        supplying process in the RDF model, so load_model.build_model()
        generates one (a SourceOf{object_id} process). False for the 4
        paraffins, which already have an explicit OilRefining{object_id}
        process -- load_model_polymers.py's
        add_direct_emission_and_feedstock_exchanges() adds the B burden to
        that existing process instead of generating a new one.
    """

    object_id: str
    group: str
    boundary: bool = True

    @property
    def process_id(self) -> str:
        return (
            f"SourceOf{self.object_id}"
            if self.boundary
            else f"OilRefining{self.object_id}"
        )


FEEDSTOCKS = [
    Feedstock("NaturalGas", "fossil"),
    Feedstock("Coal", "fossil"),
    Feedstock("Naphtha", "fossil", boundary=False),
    Feedstock("Ethane", "fossil", boundary=False),
    Feedstock("Propane", "fossil", boundary=False),
    Feedstock("Butane", "fossil", boundary=False),
    Feedstock("SugarCane", "biomass"),
    Feedstock("Maize", "biomass"),
    Feedstock("CornStover", "biomass"),
    Feedstock("SugarCaneBagasse", "biomass"),
    Feedstock("WheatStraw", "biomass"),
    Feedstock("RiceStraw", "biomass"),
    Feedstock("CapturedCarbonDioxide", "co2"),
]

# Feedstocks that cross the model boundary with no explicit supplying process
# already in the RDF model -- each gets a generated Source boundary process
# (see load_model.build_model()). Naphtha/Ethane/Propane/Butane are
# deliberately excluded: they already have an explicit OilRefining* supplying
# process in the model (see
# load_model_polymers.add_direct_emission_and_feedstock_exchanges()).
FEEDSTOCK_BOUNDARY_OBJECTS = [f.object_id for f in FEEDSTOCKS if f.boundary]

# Process consuming "low carbon" electricity (its own object/Source, distinct
# from ordinary grid Electricity) rather than ordinary Electricity -- the
# green-hydrogen route. All other processes in `processes_with_elec_req`
# consume ordinary Electricity. See ELECTRICITY_EXCHANGE_ID's docstring above.
LOW_CARBON_ELECTRICITY_PROCESSES = {"WaterElectrolysisForHydrogen"}

# Not a scenario parameter: fixed per Meys et al's minimal wind-based "green"
# electricity assumption.
LOW_CARBON_ELECTRICITY_EF = sy.Float(0.007)

# Natural-gas-fired process heat's combustion emissions are abated by the
# same CCS deployment rate as other utility combustion.
a_ccs_utility_combustion = sy.Symbol("a_ccs_utility_combustion", nonnegative=True)

# Gross CV of natural gas (DEFRA data): 50.4 GJ/t = 50400 MJ/t. Converts the
# tonne-basis feedstock upstream EF into the MJ basis ProcessHeat is metered in.
NATURAL_GAS_ENERGY_CONTENT_MJ_PER_T = 50400


class no_boundary_market_warning:
    """Suppress flowprog.boundary_processes' "no market" warning for the
    duration of one add_boundary_processes() call. The feedstock objects with
    no pre-existing supplying process (Coal, biomass, CapturedCarbonDioxide)
    deliberately keep has_market=False: nothing else in
    load_model_polymers.py recurses backward into them automatically, since
    every pull_production() call that reaches them already stops there (via
    until_objects). Their market is instead closed explicitly by
    dispatch_boundary_processes() pulling the remaining production deficit
    through each Source process. So the "almost certainly a mistake" warning
    is a deliberate, reviewed false positive for this specific case."""

    def __enter__(self):
        self._logger = logging.getLogger("flowprog.boundary_processes")
        self._previous_level = self._logger.level
        self._logger.setLevel(logging.ERROR)

    def __exit__(self, *exc_info):
        self._logger.setLevel(self._previous_level)


def symbolize_fragment(builder, fragment: dict) -> dict:
    """Convert an ID-based recipe fragment (as returned by
    add_boundary_processes) into the symbol-keyed format used elsewhere in
    load_model.build_model()'s recipe_data."""
    symbols = {}
    for process_id, recipe in fragment.items():
        j = builder._lookup_process(process_id)
        for object_id, value in recipe.get("produces", {}).items():
            i = builder._lookup_object(object_id)
            symbols[builder.S[i, j]] = value
        for object_id, value in recipe.get("consumes", {}).items():
            i = builder._lookup_object(object_id)
            symbols[builder.U[i, j]] = value
        for exchange_id, value in recipe.get("exchanges", {}).items():
            e = builder._lookup_exchange(exchange_id)
            symbols[builder.B[e, j]] = value
    return symbols


def processes_with_param_prefix(levers, prefix):
    """Process ids for which `levers` declares a `{prefix}{process_id}`
    scenario parameter."""
    return sorted(
        {
            param.symbol[len(prefix) :]
            for param in levers.params
            if param.symbol.startswith(prefix)
        }
    )
