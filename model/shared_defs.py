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