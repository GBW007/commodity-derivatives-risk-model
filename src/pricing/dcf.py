"""
dcf.py
------
Core discounted-cash-flow (DCF) utilities shared by every pricing model in this
project. Everything here is deliberately written from first principles (no
QuantLib) so that every line is auditable and explainable in an interview.

Key concepts implemented:
    - Flat & piecewise-linear zero-coupon discount curves
    - Continuous and simple-compounding discount factors
    - Forward rate / forward FX extraction from a discount curve
    - Present value of a generic cash-flow schedule

References for further reading (see docs/CONCEPTS.md for a fuller writeup):
    - Hull, "Options, Futures and Other Derivatives", Ch. 4 & 7
    - Brigo & Mercurio, "Interest Rate Models"
"""

from __future__ import annotations
import numpy as np
from dataclasses import dataclass, field
from typing import Sequence


@dataclass
class DiscountCurve:
    """
    A simple zero-coupon discount curve defined by (tenor_in_years, zero_rate)
    pairs, using continuous compounding: DF(t) = exp(-z(t) * t).

    Rates between pillar points are linearly interpolated; flat-extrapolated
    beyond the last pillar (standard desk convention for short curves).
    """
    tenors: Sequence[float]   # years, strictly increasing, tenors[0] should be 0 or small
    rates: Sequence[float]    # continuously-compounded zero rates, e.g. 0.045 = 4.5%

    def __post_init__(self):
        self.tenors = np.asarray(self.tenors, dtype=float)
        self.rates = np.asarray(self.rates, dtype=float)
        if len(self.tenors) != len(self.rates):
            raise ValueError("tenors and rates must have the same length")
        if np.any(np.diff(self.tenors) <= 0):
            raise ValueError("tenors must be strictly increasing")

    def zero_rate(self, t: float) -> float:
        """Linearly interpolated zero rate at time t (years), flat beyond the ends."""
        return float(np.interp(t, self.tenors, self.rates))

    def discount_factor(self, t: float) -> float:
        """Continuously-compounded discount factor DF(t) = exp(-z(t) * t)."""
        if t <= 0:
            return 1.0
        z = self.zero_rate(t)
        return float(np.exp(-z * t))

    def forward_rate(self, t1: float, t2: float) -> float:
        """
        Simple-compounded forward rate between t1 and t2 implied by the curve:
            (1 + F * (t2 - t1)) = DF(t1) / DF(t2)
        """
        if t2 <= t1:
            raise ValueError("t2 must be greater than t1")
        df1, df2 = self.discount_factor(t1), self.discount_factor(t2)
        return (df1 / df2 - 1.0) / (t2 - t1)

    def shift(self, bps: float) -> "DiscountCurve":
        """Return a new curve with a parallel shift applied (for rate-shock stress tests)."""
        return DiscountCurve(self.tenors.copy(), self.rates + bps / 10_000.0)


def pv_cashflows(cashflows: Sequence[float], times: Sequence[float], curve: DiscountCurve) -> float:
    """Present value of a generic cash-flow schedule given a discount curve."""
    cashflows = np.asarray(cashflows, dtype=float)
    times = np.asarray(times, dtype=float)
    dfs = np.array([curve.discount_factor(t) for t in times])
    return float(np.sum(cashflows * dfs))


def covered_interest_parity_forward(spot: float, r_domestic: float, r_foreign: float, t: float) -> float:
    """
    Forward FX rate via Covered Interest Rate Parity (continuous compounding):
        F = S * exp((r_domestic - r_foreign) * t)

    This is the textbook no-arbitrage condition that links FX spot, FX forward
    points, and the interest-rate differential between two currencies -- the
    backbone of FX swap valuation.
    """
    return spot * np.exp((r_domestic - r_foreign) * t)


def cost_of_carry_forward(spot: float, r: float, storage_cost: float, convenience_yield: float, t: float) -> float:
    """
    Commodity forward/futures price via the cost-of-carry model:
        F = S * exp((r + u - y) * t)
    where u = storage cost (annualized, % of spot), y = convenience yield.

    This is the standard relationship used to price commodity futures/forwards
    off the spot price (Hull Ch. 5).
    """
    return spot * np.exp((r + storage_cost - convenience_yield) * t)
