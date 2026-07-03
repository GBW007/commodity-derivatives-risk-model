"""
commodity_swap.py
------------------
Pricing for physical / financially-settled commodity swaps: a strip of
fixed-for-floating exchanges where one party pays a fixed price per unit
and receives a floating (index-referenced, e.g. spot or futures-settlement)
price per unit, on a notional quantity, over a series of settlement dates.

This is the standard structure used by commodity desks (oil, gas, metals,
agri) to hedge or take a view on price risk without taking physical delivery.

Valuation approach: DCF of the expected net cash flow at each settlement
date. The "expected floating price" is taken from the forward/futures curve
(market-implied expectation under the risk-neutral / pricing measure), which
is standard commodity-desk practice (Hull Ch. 5; Clewlow & Strickland).
"""

from __future__ import annotations
from dataclasses import dataclass, field
from typing import Sequence
import numpy as np
from .dcf import DiscountCurve, cost_of_carry_forward


@dataclass
class CommoditySwapLeg:
    settlement_time: float   # years from today
    quantity: float          # units (barrels, MMBtu, tonnes, etc.)


@dataclass
class CommoditySwap:
    """
    fixed_price: the fixed price per unit one party pays/receives
    quantities: notional quantity at each settlement (often constant)
    settlement_times: years from today for each settlement date
    pay_fixed: True if our desk PAYS fixed and RECEIVES floating (long commodity exposure)
    spot: current spot price of the underlying commodity
    storage_cost / convenience_yield: annualized cost-of-carry inputs used to
        build the forward curve when no explicit futures curve is supplied
    """
    fixed_price: float
    quantities: Sequence[float]
    settlement_times: Sequence[float]
    pay_fixed: bool
    spot: float
    storage_cost: float = 0.02
    convenience_yield: float = 0.01

    def __post_init__(self):
        self.quantities = np.asarray(self.quantities, dtype=float)
        self.settlement_times = np.asarray(self.settlement_times, dtype=float)
        if len(self.quantities) != len(self.settlement_times):
            raise ValueError("quantities and settlement_times must align")

    def forward_curve(self, curve: DiscountCurve) -> np.ndarray:
        """Implied forward price for the commodity at each settlement date."""
        r = np.array([curve.zero_rate(t) for t in self.settlement_times])
        return self.spot * np.exp((r + self.storage_cost - self.convenience_yield) * self.settlement_times)

    def price(self, curve: DiscountCurve, futures_curve: np.ndarray | None = None) -> dict:
        """
        Returns full valuation detail: per-leg expected floating price,
        per-leg net cash flow, discount factors, and total swap PV.

        futures_curve: optional array of market-observed futures settlement
        prices (same length as settlement_times) to use INSTEAD of the
        theoretical cost-of-carry curve -- this is what you'd do on a real
        desk where futures prices are observable and the cost-of-carry model
        is only used to extrapolate/interpolate gaps.
        """
        fwd = futures_curve if futures_curve is not None else self.forward_curve(curve)
        dfs = np.array([curve.discount_factor(t) for t in self.settlement_times])

        sign = 1.0 if self.pay_fixed else -1.0
        # net cash flow per leg = (floating - fixed) * qty if pay_fixed (we receive float, pay fixed)
        net_cf = sign * (fwd - self.fixed_price) * self.quantities
        pv_per_leg = net_cf * dfs
        total_pv = float(np.sum(pv_per_leg))

        return {
            "forward_prices": fwd,
            "discount_factors": dfs,
            "net_cashflow_per_leg": net_cf,
            "pv_per_leg": pv_per_leg,
            "total_pv": total_pv,
            "pay_fixed": self.pay_fixed,
        }

    def par_swap_rate(self, curve: DiscountCurve, futures_curve: np.ndarray | None = None) -> float:
        """
        The fixed price that makes the swap's PV = 0 at inception
        (quantity-weighted, discounted average of the forward curve).
        """
        fwd = futures_curve if futures_curve is not None else self.forward_curve(curve)
        dfs = np.array([curve.discount_factor(t) for t in self.settlement_times])
        weights = self.quantities * dfs
        return float(np.sum(fwd * weights) / np.sum(weights))
