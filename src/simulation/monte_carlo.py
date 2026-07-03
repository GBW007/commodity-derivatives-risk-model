"""
monte_carlo.py
---------------
Monte Carlo simulation engine for correlated FX rates and commodity prices,
used to:
    1. Revalue the portfolio under thousands of simulated future market
       scenarios (Monte Carlo VaR / Expected Shortfall).
    2. Generate price paths for path-dependent P&L analysis (futures daily
       variation margin, swap settlement averaging, etc.)

Two stochastic processes are implemented:

    Geometric Brownian Motion (GBM) -- standard for FX rates and equities:
        dS = mu*S*dt + sigma*S*dW

    Schwartz (1997) one-factor mean-reverting model -- standard for
    commodities, which (unlike equities/FX) tend to revert to a long-run
    equilibrium level driven by supply/demand/storage economics:
        d(ln S) = kappa*(theta - ln S)*dt + sigma*dW

Multiple correlated assets are simulated jointly via Cholesky decomposition
of the correlation matrix, so that e.g. crude oil and USD/INR can be
simulated with realistic co-movement (important: commodity shocks often
correlate with EM-FX depreciation).
"""

from __future__ import annotations
import numpy as np
from dataclasses import dataclass
from typing import Sequence


@dataclass
class AssetSpec:
    """Specification for one simulated asset (FX rate or commodity price)."""
    name: str
    spot: float
    drift: float            # annualized drift (mu for GBM, theta for Schwartz = long-run log-level)
    vol: float               # annualized volatility (sigma)
    process: str = "gbm"     # "gbm" or "schwartz"
    mean_reversion: float = 1.5  # kappa, only used for "schwartz"


class CorrelatedMarketSimulator:
    """
    Simulates correlated paths for a basket of assets using either GBM or
    a mean-reverting (Schwartz) process, driven by correlated Brownian
    increments produced via Cholesky decomposition.
    """

    def __init__(self, assets: Sequence[AssetSpec], correlation_matrix: np.ndarray, seed: int | None = 42):
        self.assets = list(assets)
        self.n_assets = len(assets)
        corr = np.asarray(correlation_matrix, dtype=float)
        if corr.shape != (self.n_assets, self.n_assets):
            raise ValueError("correlation_matrix shape must match number of assets")
        self._validate_correlation(corr)
        self.correlation_matrix = corr
        self.chol = np.linalg.cholesky(corr)
        self.rng = np.random.default_rng(seed)

    @staticmethod
    def _validate_correlation(corr: np.ndarray):
        if not np.allclose(corr, corr.T, atol=1e-8):
            raise ValueError("correlation_matrix must be symmetric")
        eigvals = np.linalg.eigvalsh(corr)
        if np.any(eigvals < -1e-8):
            raise ValueError("correlation_matrix must be positive semi-definite")

    def simulate_paths(self, t_horizon: float, n_steps: int, n_paths: int) -> dict:
        """
        Returns dict {asset_name: ndarray of shape (n_paths, n_steps+1)}
        with simulated price paths from t=0 to t=t_horizon.
        """
        dt = t_horizon / n_steps
        sqrt_dt = np.sqrt(dt)

        paths = {a.name: np.zeros((n_paths, n_steps + 1)) for a in self.assets}
        for a in self.assets:
            paths[a.name][:, 0] = a.spot

        log_levels = {a.name: np.full(n_paths, np.log(a.spot)) for a in self.assets}

        for step in range(1, n_steps + 1):
            # draw independent standard normals, shape (n_paths, n_assets), then correlate
            z_indep = self.rng.standard_normal((n_paths, self.n_assets))
            z_corr = z_indep @ self.chol.T

            for i, a in enumerate(self.assets):
                z = z_corr[:, i]
                if a.process == "gbm":
                    log_levels[a.name] += (a.drift - 0.5 * a.vol ** 2) * dt + a.vol * sqrt_dt * z
                elif a.process == "schwartz":
                    theta_log = np.log(a.drift) if a.drift > 0 else a.drift  # allow drift to be passed as long-run level
                    kappa = a.mean_reversion
                    log_levels[a.name] += kappa * (theta_log - log_levels[a.name]) * dt + a.vol * sqrt_dt * z
                else:
                    raise ValueError(f"Unknown process type: {a.process}")
                paths[a.name][:, step] = np.exp(log_levels[a.name])

        return paths

    def simulate_terminal(self, t_horizon: float, n_paths: int) -> dict:
        """
        Faster path: single-step terminal distribution only (no intermediate
        steps), used for one-period VaR where only the horizon-end value
        matters. Uses analytic GBM solution where possible.
        """
        z_indep = self.rng.standard_normal((n_paths, self.n_assets))
        z_corr = z_indep @ self.chol.T

        terminal = {}
        for i, a in enumerate(self.assets):
            z = z_corr[:, i]
            if a.process == "gbm":
                terminal[a.name] = a.spot * np.exp((a.drift - 0.5 * a.vol ** 2) * t_horizon + a.vol * np.sqrt(t_horizon) * z)
            elif a.process == "schwartz":
                theta_log = np.log(a.drift) if a.drift > 0 else a.drift
                kappa = a.mean_reversion
                x0 = np.log(a.spot)
                mean = theta_log + (x0 - theta_log) * np.exp(-kappa * t_horizon)
                var = (a.vol ** 2 / (2 * kappa)) * (1 - np.exp(-2 * kappa * t_horizon))
                terminal[a.name] = np.exp(mean + np.sqrt(var) * z)
            else:
                raise ValueError(f"Unknown process type: {a.process}")
        return terminal
