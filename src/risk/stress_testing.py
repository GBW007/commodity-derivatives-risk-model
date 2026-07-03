"""
stress_testing.py
------------------
Deterministic stress-test scenarios applied to the portfolio, complementing
statistical VaR with "what if" scenario analysis -- a regulatory expectation
under Basel's stress-testing principles and standard practice on every
trading/risk desk (VaR tells you the likely loss; stress tests tell you the
plausible WORST loss under a specific narrative).

Three scenario families are implemented, matching the resume bullet:

    1. Supply disruption  -- commodity spot price spike + volatility spike
       (e.g. OPEC production cut, pipeline outage, war risk premium)
    2. Interest-rate shock -- parallel and non-parallel shifts to discount
       curves, affecting the PV of all DCF-priced legs
    3. Counterparty default -- credit/CVA-style loss: replace the defaulted
       counterparty's positive-MTM exposure with a recovery-rate haircut
       (simplified unilateral CVA, see docs/CONCEPTS.md for the full
       bilateral-CVA / wrong-way-risk discussion)

Each scenario function takes a "pricer" callback so it can be applied to any
combination of FX swaps, commodity swaps, and futures already built in
src/pricing/.
"""

from __future__ import annotations
from dataclasses import dataclass, field
from typing import Callable
import numpy as np


@dataclass
class StressScenarioResult:
    name: str
    description: str
    baseline_pv: float
    stressed_pv: float

    @property
    def pnl_impact(self) -> float:
        return self.stressed_pv - self.baseline_pv

    def summary(self) -> str:
        sign = "+" if self.pnl_impact >= 0 else ""
        return f"[{self.name}] {self.description}: PnL impact = {sign}${self.pnl_impact:,.0f}"


def supply_disruption_scenario(price_shock_pct: float = 0.25, vol_multiplier: float = 2.0) -> dict:
    """
    Standard 'supply disruption' shock set: commodity spot prices jump
    (e.g. +25% for an oil supply shock), and implied/realized volatility
    spikes (commonly 2x normal levels) as markets reprice uncertainty.
    Returns the multiplicative shocks to apply to spot and vol inputs.
    """
    return {
        "spot_multiplier": 1.0 + price_shock_pct,
        "vol_multiplier": vol_multiplier,
        "description": f"Commodity spot +{price_shock_pct:.0%}, volatility x{vol_multiplier:.1f}",
    }


def rate_shock_scenario(parallel_shift_bps: float = 200.0) -> dict:
    """
    Parallel interest-rate shock (e.g. +200bps, a standard Basel/CCAR-style
    severe shock magnitude). Use DiscountCurve.shift(bps) to apply.
    """
    return {
        "parallel_shift_bps": parallel_shift_bps,
        "description": f"Parallel rate shock of {parallel_shift_bps:+.0f}bps across the curve",
    }


def steepener_flattener_scenario(short_end_bps: float, long_end_bps: float) -> dict:
    """Non-parallel curve shock: different shifts to the short vs long end of the curve."""
    return {
        "short_end_bps": short_end_bps,
        "long_end_bps": long_end_bps,
        "description": f"Curve {'steepener' if long_end_bps > short_end_bps else 'flattener'}: "
                        f"short {short_end_bps:+.0f}bps / long {long_end_bps:+.0f}bps",
    }


def counterparty_default_loss(positive_exposures: dict[str, float], recovery_rate: float = 0.40) -> dict:
    """
    Simplified unilateral counterparty-default loss calculation.

    For each counterparty, only POSITIVE mark-to-market exposure (i.e. the
    counterparty owes us money) is at risk on default -- if MTM is negative
    (we owe them), default doesn't create a direct loss for us (ignoring
    legal/netting nuances). Loss given default = exposure * (1 - recovery_rate).

    positive_exposures: {counterparty_name: net positive MTM exposure ($)}
    recovery_rate: assumed recovery on defaulted exposure (40% is a common
                   unsecured-creditor assumption; see docs/CONCEPTS.md)
    """
    losses = {}
    for cpty, exposure in positive_exposures.items():
        at_risk = max(exposure, 0.0)
        losses[cpty] = at_risk * (1 - recovery_rate)

    return {
        "recovery_rate": recovery_rate,
        "loss_given_default_per_counterparty": losses,
        "total_loss_given_default": float(sum(losses.values())),
        "description": f"Default of counterparty(ies) with {recovery_rate:.0%} recovery rate",
    }


def expected_credit_loss_cva_approx(positive_exposures: dict[str, float],
                                     default_probabilities: dict[str, float],
                                     recovery_rate: float = 0.40) -> dict:
    """
    Simplified unilateral CVA (Credit Valuation Adjustment) approximation:
        CVA_i = PD_i * (1 - R) * EE_i
    where EE_i is the (positive) expected exposure to counterparty i.

    This is a single-period simplification of the full CVA integral used in
    practice (sum/integral of marginal default probability x discounted
    expected positive exposure across the life of the trade) -- explained in
    docs/CONCEPTS.md, with a pointer to where a full term-structure CVA model
    would extend this.
    """
    cva = {}
    for cpty, exposure in positive_exposures.items():
        pd = default_probabilities.get(cpty, 0.0)
        cva[cpty] = max(exposure, 0.0) * pd * (1 - recovery_rate)

    return {
        "cva_per_counterparty": cva,
        "total_cva": float(sum(cva.values())),
        "description": "Unilateral single-period CVA approximation: PD x (1-R) x Expected Positive Exposure",
    }


def run_scenario_suite(scenarios: dict[str, Callable[[], float]]) -> list[StressScenarioResult]:
    """
    Convenience runner: takes {scenario_name: zero-arg function returning
    stressed portfolio PV} plus relies on caller having captured baseline_pv
    in closures. See notebooks/demo.ipynb and reports/ for a worked example
    against this project's sample portfolio.
    """
    results = []
    for name, fn in scenarios.items():
        baseline, stressed, desc = fn()
        results.append(StressScenarioResult(name, desc, baseline, stressed))
    return results
