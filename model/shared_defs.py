## Results column names for feedstocks

c_fossil = [
    "FeedstockInput_NaturalGas",
    "FeedstockInput_Coal",
    "FeedstockInput_Naphtha",
    "FeedstockInput_Ethane",
    "FeedstockInput_Propane",
    "FeedstockInput_Butane",
]

c_biomass = [
    "FeedstockInput_SugarCane",
    "FeedstockInput_Maize",
    "FeedstockInput_CornStover",
    "FeedstockInput_SugarCaneBagasse",
    "FeedstockInput_WheatStraw",
    "FeedstockInput_RiceStraw",
]

c_co2 = [
    "FeedstockInput_CapturedCarbonDioxide",
]

c_elec = [
    "ElecReq_green_hydrogen",
    "ElecReq_other_hydrogen",
    "ElecReq_biomass",
    "ElecReq_primary_production",
    "ElecReq_organic_synthesis",
    "ElecReq_downstream",
    "ElecReq_end_of_life",
    "ElecReq_other",
]


## "demand-side" and "supply-side" levers

demand_side_levers = [
    "product_demand", "extra_demand", "fertiliser_demand", "recycling", "final_treatment"
]

from functools import reduce
import operator

def idx_fixing_levels(df, levers):
    return reduce(
        operator.and_,
        [df.index.get_level_values(lever_id) == "1" for lever_id in levers]
    )


## Human-readable labels

nice_labels = {
    'ethylene_methanol_capacity': 'Increase capacity: MTO',
    'xylenes_methyl_alcohol_capacity': 'Increase capacity: MTA',
    'bioethanol_capacity': 'Increase capacity: bioethanol',
    'frac_of_biomass_feedstock': 'Feedstock mix: biomass sources',
    'olefins_paraffins_mix': 'Feedstock mix: ethane/naphtha',
    'ccs_incineration': 'Emissions mitigation (CCS incineration)',
    'electricity_emission_factor': 'Grid decarbonisation',
    'blue_hydrogen_capacity': 'Increase capacity: blue H2',
    'green_hydrogen_capacity': 'Increase capacity: green H2',
    'final_treatment': 'Final treatment route',
    'fertiliser_production': 'Emissions mitigation (fertiliser production)',
    'extra_demand': 'Reduce demand (other)',
    'ccs_utility_combustion': 'Emissions mitigation (CCS utility combustion)',
    'fertiliser_use_phase': 'Emissions mitigation (fertilisers on fields)',
    'biosyngas_capacity': 'Increase capacity: biosyngas',
    'ccs_process_emissions': 'Emissions mitigation (CCS process emissions)',
    'recycling': 'Increase capacity: recycling',
    'fertiliser_demand': 'Reduce demand (fertilisers)',
    'product_demand': 'Reduce demand (polymers)',
}