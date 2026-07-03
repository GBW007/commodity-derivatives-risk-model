"""
var.py
------
Portfolio Value-at-Risk (VaR) and Expected Shortfall (ES / CVaR) calculation,
implementing the three industry-standard methodologies so the differences
between them are visible and explainable in an interview:

    1. Parametric (Variance-Covariance / "Delta-Normal") VaR
       -- assumes portfolio P&L is normally distributed; fast, but
          understates tail risk for fat-tailed / skewed exposures
          (e.g. commodity supply shocks).

    2. Historical Simulation VaR
       -- reprices the portfolio under actual historical market moves;
          no distributional assumption, but limited by the historical
          window actually observed.

    3. Monte Carlo VaR
       -- reprices the portfolio under thousands of simulated scenarios
          from the correlated stochastic models in simulation/monte_carlo.py;
          most flexible, captures non-linear payoffs and fat tails, used by
          this project as the primary methodology.

All three report VaR as a POSITIVE number representing a loss, at a given
confidence level over a given holding period (e.g. "1-day 99% VaR = $250,000"
means we expect to lose more than $250,000 on 1 day in 100, in a normal
1-day holding period, all else equal).

See docs/CONCEPTS.md for the regulatory background (Basel FRTB, SR 11-7
model risk management, backtesting requirements under the "traffic light"
approach).
"""

from __future__ import annotations
import numpy as np
from dataclasses import dataclass


@dataclass
class VaRResult:
    method: str
    confidence: float
    holding_period_days: int
    var: float                  # positive number = loss
    expected_shortfall: float   # average loss beyond VaR (positive = loss)
    pnl_distribution: np.ndarray | None = None  # underlying simulated/historical P&L, if available

    def summary(self) -> str:
        return (
            f"[{self.method}] {int(self.confidence*100)}% VaR "
            f"({self.holding_period_days}d): ${self.var:,.0f}  |  "
            f"Expected Shortfall: ${self.expected_shortfall:,.0f}"
        )


def parametric_var(portfolio_value: float, daily_vol: float, confidence: float = 0.99,
                    holding_period_days: int = 1, mean_daily_return: float = 0.0) -> VaRResult:
    """
    Variance-Covariance VaR assuming normally distributed daily P&L.
    daily_vol: portfolio daily return volatility (as a decimal, e.g. 0.015)
    Scales to the holding period via the square-root-of-time rule (an
    approximation valid for i.i.d. returns -- noted as a simplifying
    assumption in docs/CONCEPTS.md).
    """
    from scipy.stats import norm
    z = norm.ppf(confidence)
    scaled_vol = daily_vol * np.sqrt(holding_period_days)
    scaled_mean = mean_daily_return * holding_period_days

    var_return = -(scaled_mean - z * scaled_vol)
    var_dollar = var_return * portfolio_value

    # Expected shortfall for a normal distribution has a closed form:
    # ES = mean_loss + sigma * phi(z) / (1 - confidence)
    es_return = -(scaled_mean - scaled_vol * norm.pdf(z) / (1 - confidence))
    es_dollar = es_return * portfolio_value

    return VaRResult("Parametric (Variance-Covariance)", confidence, holding_period_days,
                      var=float(var_dollar), expected_shortfall=float(es_dollar))


def historical_var(pnl_history: np.ndarray, confidence: float = 0.99, holding_period_days: int = 1) -> VaRResult:
    """
    Historical Simulation VaR: empirical quantile of historical P&L changes,
    scaled to the holding period by sqrt(time) (standard practical shortcut;
    a full re-simulation over overlapping N-day windows is more rigorous but
    requires a longer history than typically available).
    """
    pnl_history = np.asarray(pnl_history, dtype=float)
    scaled_pnl = pnl_history * np.sqrt(holding_period_days)
    loss_dist = -scaled_pnl  # losses are positive

    var = float(np.percentile(loss_dist, confidence * 100))
    tail_losses = loss_dist[loss_dist >= var]
    es = float(tail_losses.mean()) if len(tail_losses) > 0 else var

    return VaRResult("Historical Simulation", confidence, holding_period_days,
                      var=var, expected_shortfall=es, pnl_distribution=scaled_pnl)


def monte_carlo_var(simulated_pnl: np.ndarray, confidence: float = 0.99, holding_period_days: int = 1) -> VaRResult:
    """
    Monte Carlo VaR: empirical quantile of simulated portfolio P&L generated
    by repricing the portfolio under thousands of correlated market scenarios
    (see simulation/monte_carlo.py + reporting/daily_report.py for how
    `simulated_pnl` is produced end-to-end for this project's portfolio).

    Note: holding_period_days scaling here assumes the simulation itself was
    already run to the desired horizon (preferred), OR applies sqrt(time)
    scaling if the simulation was run for 1 day -- callers should be explicit
    about which case applies; this function defaults to "already at horizon".
    """
    simulated_pnl = np.asarray(simulated_pnl, dtype=float)
    loss_dist = -simulated_pnl

    var = float(np.percentile(loss_dist, confidence * 100))
    tail_losses = loss_dist[loss_dist >= var]
    es = float(tail_losses.mean()) if len(tail_losses) > 0 else var

    return VaRResult("Monte Carlo Simulation", confidence, holding_period_days,
                      var=var, expected_shortfall=es, pnl_distribution=simulated_pnl)


def incremental_var(component_pnls: dict[str, np.ndarray], confidence: float = 0.99) -> dict:
    """
    Component / Incremental VaR: decomposes total portfolio VaR into each
    instrument's marginal contribution, using the standard covariance-based
    allocation: ComponentVaR_i = (Cov(PnL_i, PnL_total) / Var(PnL_total)) * VaR_total

    This answers the desk-management question "which position is driving our
    risk?" -- a key piece of any daily risk report.
    """
    names = list(component_pnls.keys())
    pnl_matrix = np.column_stack([component_pnls[n] for n in names])
    total_pnl = pnl_matrix.sum(axis=1)

    total_var_result = monte_carlo_var(total_pnl, confidence=confidence)
    total_var = total_var_result.var
    var_total_pnl = np.var(total_pnl)

    contributions = {}
    if var_total_pnl > 0:
        for i, name in enumerate(names):
            cov_i = np.cov(pnl_matrix[:, i], total_pnl)[0, 1]
            beta_i = cov_i / var_total_pnl
            contributions[name] = float(beta_i * total_var)
    else:
        for name in names:
            contributions[name] = 0.0

    return {
        "total_var": total_var,
        "component_var": contributions,
        "component_var_pct": {k: (v / total_var if total_var != 0 else 0.0) for k, v in contributions.items()},
    }
