import numpy as np
import pandas as pd

from itertools import combinations
import statsmodels.api as sm
from statsmodels.formula.api import ols
from statsmodels.stats.anova import anova_lm

def prepare_data(df):
    """
    Prepare data for ANOVA analysis
    
    Parameters:
    df: DataFrame with MultiIndex for factors and columns for responses
    
    Returns:
    prepared_df: DataFrame ready for ANOVA with coded factors
    """
    
    # Reset index to get factors as columns
    df_reset = df.reset_index()
    
    # Get factor column names (assuming they're the index levels)
    factor_cols = list(df.index.names)
    
    # Create factor coding information
    factors = []
    df_coded = df_reset.copy()
    
    for factor in factor_cols:
        # Get unique levels and sort them
        levels = sorted(df_reset[factor].unique())
        max_level = max(levels)
        min_level = min(levels)
        if len(levels) == 1:
            # not needed
            df_coded[factor] = 1
        elif len(levels) == 2:
            df_coded[factor] = df_reset[factor].map({min_level: -1, max_level: 1})
            factors.append(factor)
        else:
            assert False
    
    return df_coded, factors

def run_factorial_anova(df, factor_cols, response_col, max_interaction_order=2):
    """
    Run factorial ANOVA analysis
    
    Parameters:
    df: prepared DataFrame with coded factors
    factor_cols: list of coded factor column names
    response_col: name of response variable column
    max_interaction_order: maximum order of interactions to include
    
    Returns:
    anova_results: ANOVA table
    model: fitted OLS model
    """
    
    # Build formula for main effects
    main_effects = ' + '.join([f'C({col})' for col in factor_cols])
    
    # Add interaction terms
    interaction_terms = []
    for order in range(2, max_interaction_order + 1):
        for combo in combinations(factor_cols, order):
            interaction_term = ':'.join([f'C({col})' for col in combo])
            interaction_terms.append(interaction_term)
    
    # Complete formula
    if interaction_terms:
        formula = f'{response_col} ~ {main_effects} + {" + ".join(interaction_terms)}'
    else:
        formula = f'{response_col} ~ {main_effects}'
    
    # Fit model
    model = ols(formula, data=df).fit()
    anova_results = anova_lm(model, typ=2)
            
    # Calculate effect sizes (eta-squared)
    total_ss = anova_results['sum_sq'].sum()
    effect_sizes = {}
    for index, row in anova_results.iterrows():
        if True or index != 'Residual':
            anova_results.loc[index, "eta_sq"] = row['sum_sq'] / total_ss
    
    return anova_results, model

