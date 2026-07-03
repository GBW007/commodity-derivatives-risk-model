"""
market_data.py
---------------
Utilities to generate a realistic, self-contained sample market-data set
(FX spots, commodity spots, discount curves, and synthetic historical
return series) so this project runs end-to-end with NO external data
subscription required (Bloomberg/Refinitiv access isn't assumed).

In a production setting, this module would be replaced by a real feed
(Bloomberg BPIPE, Refinitiv Eikon, ICE, or an internal market-data service)
-- the rest of the codebase doesn't care where the numbers come from as
long as they arrive in the same shape (see MarketState in utils/portfolio.py).
"""

from __future__ import annotations
import numpy as np
import pandas as pd
from src.pricing.dcf import DiscountCurve


def sample_market_state_inputs(seed: int = 7) -> dict:
    """Static 'as of today' market snapshot used to seed the demo portfolio."""
    return {
        "fx_spots": {
            "USDINR": 86.50,
            "EURUSD": 1.0850,
        },
        "commodity_spots": {
            "WTI": 78.40,        # USD/barrel
            "Brent": 82.10,      # USD/barrel
            "HenryHub": 2.85,    # USD/MMBtu
            "Copper": 4.55,      # USD/lb
        },
        "curves": {
            "USD": DiscountCurve(tenors=[0.0833, 0.25, 0.5, 1, 2, 5, 10],
                                  rates=[0.0525, 0.0510, 0.0490, 0.0460, 0.0430, 0.0410, 0.0420]),
            "INR": DiscountCurve(tenors=[0.0833, 0.25, 0.5, 1, 2, 5, 10],
                                  rates=[0.0670, 0.0665, 0.0660, 0.0650, 0.0645, 0.0660, 0.0680]),
            "EUR": DiscountCurve(tenors=[0.0833, 0.25, 0.5, 1, 2, 5, 10],
                                  rates=[0.0350, 0.0340, 0.0330, 0.0310, 0.0300, 0.0290, 0.0300]),
        },
        "annualized_vols": {
            "USDINR": 0.06,
            "EURUSD": 0.08,
            "WTI": 0.35,
            "Brent": 0.33,
            "HenryHub": 0.55,
            "Copper": 0.28,
        },
        "correlations": {
            # order: USDINR, WTI, Copper
            "assets": ["USDINR", "WTI", "Copper"],
            "matrix": np.array([
                [1.00,  0.25, 0.15],
                [0.25,  1.00, 0.45],
                [0.15,  0.45, 1.00],
            ]),
        },
    }


def synthetic_historical_returns(asset_vol: float, n_days: int = 500, seed: int = 1, fat_tails: bool = True) -> np.ndarray:
    """
    Generates a synthetic daily return history for historical-VaR backtesting
    when real history isn't available. Uses a Student-t distribution (df=5)
    scaled to match the target annualized vol, to realistically capture the
    fat tails seen in real commodity/FX markets (vs. a plain normal, which
    understates tail risk -- a key teaching point in docs/CONCEPTS.md).
    """
    rng = np.random.default_rng(seed)
    daily_vol = asset_vol / np.sqrt(252)
    if fat_tails:
        df = 5
        t_draws = rng.standard_t(df, size=n_days)
        scale = daily_vol / np.sqrt(df / (df - 2))
        returns = t_draws * scale
    else:
        returns = rng.normal(0, daily_vol, size=n_days)
    return returns


def synthetic_correlated_historical_returns(asset_names: list[str], vols: dict, corr_lookup: dict,
                                             n_days: int = 500, seed: int = 11, fat_tails: bool = True) -> pd.DataFrame:
    """
    Generates a synthetic CORRELATED daily-return history across multiple
    risk factors (FX rates + commodity spots), for use in true Historical
    Simulation VaR -- i.e. actually repricing the portfolio under each
    historical day's joint market move, rather than a single proxy series.

    Uses a multivariate Student-t (fat-tailed) distribution via a normal
    mixture (chi-square mixing variable), which is the standard way to
    generate correlated fat-tailed returns while preserving the target
    correlation structure.

    asset_names: list of factor names, must all be keys in `vols`
    corr_lookup: dict with "assets" (list) and "matrix" (correlation matrix)
                 -- factors not present in corr_lookup default to 0 correlation
    """
    rng = np.random.default_rng(seed)
    n = len(asset_names)
    full_corr = np.eye(n)
    sub_assets = corr_lookup["assets"]
    sub_corr = corr_lookup["matrix"]
    for i, ni in enumerate(asset_names):
        for j, nj in enumerate(asset_names):
            if ni in sub_assets and nj in sub_assets:
                full_corr[i, j] = sub_corr[sub_assets.index(ni), sub_assets.index(nj)]

    chol = np.linalg.cholesky(full_corr)
    z = rng.standard_normal((n_days, n)) @ chol.T

    if fat_tails:
        df = 5
        chi2 = rng.chisquare(df, size=n_days) / df
        t_scale = 1.0 / np.sqrt(chi2)[:, None]
        student_corr = z * t_scale
        norm_factor = np.sqrt(df / (df - 2))  # normalize variance back to 1
        z = student_corr / norm_factor

    daily_vols = np.array([vols[a] / np.sqrt(252) for a in asset_names])
    returns = z * daily_vols[None, :]
    return pd.DataFrame(returns, columns=asset_names)


def sample_portfolio_csv(path: str):
    """Writes a human-readable CSV describing the demo portfolio's trades (for the Excel dashboard / GitHub readability)."""
    rows = [
        {"trade_id": "FXSW001", "type": "FX Swap", "instrument": "USD/INR", "notional": 5_000_000,
         "counterparty": "Bank A", "maturity_years": 0.5, "direction": "Buy USD fwd"},
        {"trade_id": "FXFWD001", "type": "FX Forward", "instrument": "EUR/USD", "notional": 3_000_000,
         "counterparty": "Bank B", "maturity_years": 0.25, "direction": "Sell EUR fwd"},
        {"trade_id": "CSWP001", "type": "Commodity Swap", "instrument": "WTI Crude", "notional": 500_000,
         "counterparty": "Trading Co C", "maturity_years": 1.0, "direction": "Pay Fixed / Receive Float"},
        {"trade_id": "CSWP002", "type": "Commodity Swap", "instrument": "Henry Hub Gas", "notional": 1_000_000,
         "counterparty": "Trading Co D", "maturity_years": 0.75, "direction": "Receive Fixed / Pay Float"},
        {"trade_id": "FUT001", "type": "Futures", "instrument": "WTI Crude Futures", "notional": 1_000_000,
         "counterparty": "CME Cleared", "maturity_years": 0.17, "direction": "Long 10 contracts"},
        {"trade_id": "FUT002", "type": "Futures", "instrument": "Copper Futures", "notional": 568750,
         "counterparty": "CME Cleared", "maturity_years": 0.08, "direction": "Short 5 contracts"},
    ]
    pd.DataFrame(rows).to_csv(path, index=False)
    return rows
