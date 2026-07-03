"""
futures.py
----------
Futures pricing (cost-of-carry model) and daily mark-to-market / variation
margin simulation. Futures differ from forwards/swaps mainly in that they
are exchange-traded, margined daily, and (theoretically) carry small
convexity adjustments vs. forwards due to the interest-rate correlation of
daily margin flows -- we note this but use the standard textbook
approximation (forward price ~= futures price) used for most short-dated,
low-rate-volatility commodity contracts.

References: Hull Ch. 5; CME/ICE futures contract specs for real-world
contract sizes & tick values (see docs/CONCEPTS.md).
"""

from __future__ import annotations
from dataclasses import dataclass
import numpy as np
from .dcf import DiscountCurve, cost_of_carry_forward


@dataclass
class FuturesContract:
    underlying: str          # e.g. "WTI Crude", "Henry Hub Gas", "Copper"
    contract_size: float     # units per contract (e.g. 1000 barrels)
    num_contracts: float     # position size, signed: + long, - short
    entry_price: float       # price per unit at which the position was entered
    t_maturity: float        # years to expiry
    tick_size: float = 0.01
    tick_value: float | None = None  # $ per tick per contract; defaults to tick_size*contract_size

    def __post_init__(self):
        if self.tick_value is None:
            self.tick_value = self.tick_size * self.contract_size

    def theoretical_price(self, spot: float, curve: DiscountCurve, storage_cost: float, convenience_yield: float) -> float:
        r = curve.zero_rate(self.t_maturity)
        return cost_of_carry_forward(spot, r, storage_cost, convenience_yield, self.t_maturity)

    def mark_to_market(self, current_price: float) -> dict:
        """
        Daily MTM P&L = (current_price - entry_price) * contract_size * num_contracts
        Positive = gain, negative = loss (variation margin call if loss).
        """
        price_change = current_price - self.entry_price
        notional_exposure = abs(self.num_contracts) * self.contract_size * current_price
        pnl = price_change * self.contract_size * self.num_contracts
        return {
            "current_price": current_price,
            "entry_price": self.entry_price,
            "price_change": price_change,
            "pnl": pnl,
            "notional_exposure": notional_exposure,
        }

    def daily_pnl_series(self, price_path: np.ndarray) -> np.ndarray:
        """
        Given a simulated/historical daily price path, return the daily
        (not cumulative) variation-margin P&L series -- this is exactly how
        a clearinghouse settles futures P&L every day.
        """
        price_path = np.asarray(price_path, dtype=float)
        full_path = np.concatenate(([self.entry_price], price_path))
        daily_changes = np.diff(full_path)
        return daily_changes * self.contract_size * self.num_contracts
