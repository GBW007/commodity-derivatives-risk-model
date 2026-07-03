"""
daily_report.py
----------------
End-to-end daily risk report generator. This is the module a risk-management
desk would actually run every morning before markets open: it builds the
demo portfolio, simulates the portfolio P&L distribution via Monte Carlo,
computes VaR / Expected Shortfall under all three methodologies, runs the
stress-test suite, and writes out a report (CSV + PNG charts; an Excel
version is built separately by excel_vba/build_workbook.py).

Run directly:
    python -m src.reporting.daily_report
"""

from __future__ import annotations
import os
import numpy as np
import pandas as pd
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from datetime import date

from src.pricing.fx_swap import FXSwap, FXForward
from src.pricing.commodity_swap import CommoditySwap
from src.pricing.futures import FuturesContract
from src.pricing.dcf import DiscountCurve
from src.simulation.monte_carlo import AssetSpec, CorrelatedMarketSimulator
from src.risk.var import parametric_var, historical_var, monte_carlo_var, incremental_var, VaRResult
from src.risk.stress_testing import (
    supply_disruption_scenario, rate_shock_scenario, counterparty_default_loss,
    expected_credit_loss_cva_approx, StressScenarioResult
)
from src.utils.market_data import (
    sample_market_state_inputs, synthetic_historical_returns,
    synthetic_correlated_historical_returns, sample_portfolio_csv,
)
from src.utils.portfolio import Portfolio, MarketState

OUTPUT_DIR = os.path.join(os.path.dirname(__file__), "..", "..", "outputs")
REPORTS_DIR = os.path.join(os.path.dirname(__file__), "..", "..", "reports")
PLOTS_DIR = os.path.join(OUTPUT_DIR, "plots")


# --------------------------------------------------------------------------
# 1. Build the demo portfolio
# --------------------------------------------------------------------------
def build_demo_portfolio(mkt: dict) -> Portfolio:
    p = Portfolio()

    p.fx_swaps.append(FXSwap(
        notional_base=5_000_000, base_ccy="USD", quote_ccy="INR",
        near_rate=mkt["fx_spots"]["USDINR"], far_rate=87.10,
        t_near=0.02, t_far=0.5, direction=1,
    ))
    p.counterparty_map["fx_swap_0"] = "Bank A"

    p.fx_forwards.append(FXForward(
        notional_base=3_000_000, base_ccy="EUR", quote_ccy="USD",
        contract_rate=1.0800, t_maturity=0.25, direction=-1,
    ))
    p.counterparty_map["fx_forward_0"] = "Bank B"

    wti_swap = CommoditySwap(
        fixed_price=76.00,
        quantities=[125_000] * 4,
        settlement_times=[0.25, 0.5, 0.75, 1.0],
        pay_fixed=True,
        spot=mkt["commodity_spots"]["WTI"],
        storage_cost=0.02, convenience_yield=0.025,
    )
    p.commodity_swaps.append(("WTI_swap1", wti_swap))
    p.counterparty_map["commodity_swap_WTI_swap1"] = "Trading Co C"

    gas_swap = CommoditySwap(
        fixed_price=3.00,
        quantities=[333_333] * 3,
        settlement_times=[0.25, 0.5, 0.75],
        pay_fixed=False,
        spot=mkt["commodity_spots"]["HenryHub"],
        storage_cost=0.04, convenience_yield=0.02,
    )
    p.commodity_swaps.append(("HenryHub_swap1", gas_swap))
    p.counterparty_map["commodity_swap_HenryHub_swap1"] = "Trading Co D"

    wti_fut = FuturesContract(
        underlying="WTI", contract_size=1000, num_contracts=10,
        entry_price=77.20, t_maturity=0.17, tick_size=0.01,
    )
    p.futures.append(("WTI_fut1", wti_fut))
    p.counterparty_map["futures_WTI_fut1"] = "CME Cleared"

    copper_fut = FuturesContract(
        underlying="Copper", contract_size=25000, num_contracts=-5,
        entry_price=4.50, t_maturity=0.08, tick_size=0.0005,
    )
    p.futures.append(("Copper_fut1", copper_fut))
    p.counterparty_map["futures_Copper_fut1"] = "CME Cleared"

    return p


# --------------------------------------------------------------------------
# 2. Monte Carlo P&L simulation
# --------------------------------------------------------------------------
def simulate_portfolio_pnl(portfolio: Portfolio, mkt: dict, n_paths: int = 50_000, horizon_days: int = 1) -> dict:
    """
    Simulates each risk factor (USDINR, WTI, Copper, EUR/USD, HenryHub) over
    a 1-day horizon using correlated GBM / Schwartz processes, revalues the
    portfolio under each scenario, and returns the simulated total P&L array
    plus a per-instrument P&L breakdown (for incremental VaR).
    """
    t_h = horizon_days / 252.0
    vols = mkt["annualized_vols"]

    assets = [
        AssetSpec("USDINR", mkt["fx_spots"]["USDINR"], drift=0.0, vol=vols["USDINR"], process="gbm"),
        AssetSpec("EURUSD", mkt["fx_spots"]["EURUSD"], drift=0.0, vol=vols["EURUSD"], process="gbm"),
        AssetSpec("WTI", mkt["commodity_spots"]["WTI"], drift=mkt["commodity_spots"]["WTI"], vol=vols["WTI"],
                  process="schwartz", mean_reversion=1.2),
        AssetSpec("Copper", mkt["commodity_spots"]["Copper"], drift=mkt["commodity_spots"]["Copper"], vol=vols["Copper"],
                  process="schwartz", mean_reversion=1.0),
        AssetSpec("HenryHub", mkt["commodity_spots"]["HenryHub"], drift=mkt["commodity_spots"]["HenryHub"], vol=vols["HenryHub"],
                  process="schwartz", mean_reversion=2.0),
    ]
    names = [a.name for a in assets]
    full_corr = np.eye(len(assets))
    sub_assets = mkt["correlations"]["assets"]
    sub_corr = mkt["correlations"]["matrix"]
    for i, ni in enumerate(names):
        for j, nj in enumerate(names):
            if ni in sub_assets and nj in sub_assets:
                full_corr[i, j] = sub_corr[sub_assets.index(ni), sub_assets.index(nj)]

    sim = CorrelatedMarketSimulator(assets, full_corr, seed=2024)
    terminal = sim.simulate_terminal(t_h, n_paths)

    baseline = portfolio.value_all(MarketState(mkt["fx_spots"], mkt["commodity_spots"], mkt["curves"]))
    baseline_total = baseline["TOTAL"]

    component_pnl = {k: np.zeros(n_paths) for k in baseline if k != "TOTAL"}
    total_pnl = np.zeros(n_paths)

    batch = 2000
    for start in range(0, n_paths, batch):
        end = min(start + batch, n_paths)
        bsz = end - start
        for k in range(bsz):
            idx = start + k
            fx_spots_s = dict(mkt["fx_spots"])
            fx_spots_s["USDINR"] = terminal["USDINR"][idx]
            fx_spots_s["EURUSD"] = terminal["EURUSD"][idx]
            comm_spots_s = dict(mkt["commodity_spots"])
            comm_spots_s["WTI"] = terminal["WTI"][idx]
            comm_spots_s["Copper"] = terminal["Copper"][idx]
            comm_spots_s["HenryHub"] = terminal["HenryHub"][idx]

            ms = MarketState(fx_spots_s, comm_spots_s, mkt["curves"])
            vals = portfolio.value_all(ms)
            for key in component_pnl:
                component_pnl[key][idx] = vals[key] - baseline[key]
            total_pnl[idx] = vals["TOTAL"] - baseline_total

    return {
        "baseline_total": baseline_total,
        "baseline_per_instrument": baseline,
        "total_pnl": total_pnl,
        "component_pnl": component_pnl,
        "terminal_factors": terminal,
    }


# --------------------------------------------------------------------------
# 2b. True Historical Simulation (reprice portfolio under historical moves)
# --------------------------------------------------------------------------
def historical_simulate_portfolio_pnl(portfolio: Portfolio, mkt: dict, n_days: int = 500) -> np.ndarray:
    """
    Proper Historical Simulation VaR: generates a correlated synthetic
    historical daily-return series for every risk factor (FX + commodities),
    applies each historical day's joint return to TODAY's spot levels, and
    fully reprices the portfolio -- exactly the methodology used in a real
    historical-simulation VaR engine, just with synthetic history standing
    in for a real data vendor feed.
    """
    factor_names = ["USDINR", "EURUSD", "WTI", "Copper", "HenryHub"]
    vols = mkt["annualized_vols"]
    hist_returns = synthetic_correlated_historical_returns(
        factor_names, vols, mkt["correlations"], n_days=n_days, seed=11, fat_tails=True
    )

    baseline = portfolio.value_all(MarketState(mkt["fx_spots"], mkt["commodity_spots"], mkt["curves"]))
    baseline_total = baseline["TOTAL"]

    pnl = np.zeros(n_days)
    for d in range(n_days):
        fx_spots_s = dict(mkt["fx_spots"])
        fx_spots_s["USDINR"] = mkt["fx_spots"]["USDINR"] * (1 + hist_returns["USDINR"].iloc[d])
        fx_spots_s["EURUSD"] = mkt["fx_spots"]["EURUSD"] * (1 + hist_returns["EURUSD"].iloc[d])
        comm_spots_s = dict(mkt["commodity_spots"])
        comm_spots_s["WTI"] = mkt["commodity_spots"]["WTI"] * (1 + hist_returns["WTI"].iloc[d])
        comm_spots_s["Copper"] = mkt["commodity_spots"]["Copper"] * (1 + hist_returns["Copper"].iloc[d])
        comm_spots_s["HenryHub"] = mkt["commodity_spots"]["HenryHub"] * (1 + hist_returns["HenryHub"].iloc[d])

        ms = MarketState(fx_spots_s, comm_spots_s, mkt["curves"])
        vals = portfolio.value_all(ms)
        pnl[d] = vals["TOTAL"] - baseline_total

    return pnl



def run_stress_tests(portfolio: Portfolio, mkt: dict) -> list[StressScenarioResult]:
    base_ms = MarketState(mkt["fx_spots"], mkt["commodity_spots"], mkt["curves"])
    baseline_pv = portfolio.value_all(base_ms)["TOTAL"]
    results = []

    # 1. Supply disruption: commodity spot +25%
    shock = supply_disruption_scenario(price_shock_pct=0.25, vol_multiplier=2.0)
    stressed_spots = dict(mkt["commodity_spots"])
    for k in ["WTI", "Brent", "HenryHub", "Copper"]:
        stressed_spots[k] *= shock["spot_multiplier"]
    stressed_ms = MarketState(mkt["fx_spots"], stressed_spots, mkt["curves"])
    stressed_pv = portfolio.value_all(stressed_ms)["TOTAL"]
    results.append(StressScenarioResult("Supply Disruption", shock["description"], baseline_pv, stressed_pv))

    # 2. Rate shock: +200bps parallel
    shock2 = rate_shock_scenario(parallel_shift_bps=200)
    shocked_curves = {k: v.shift(shock2["parallel_shift_bps"]) for k, v in mkt["curves"].items()}
    stressed_ms2 = MarketState(mkt["fx_spots"], mkt["commodity_spots"], shocked_curves)
    stressed_pv2 = portfolio.value_all(stressed_ms2)["TOTAL"]
    results.append(StressScenarioResult("Rate Shock (+200bps)", shock2["description"], baseline_pv, stressed_pv2))

    # 2b. Rate shock down -150bps (downside scenario)
    shocked_curves_dn = {k: v.shift(-150) for k, v in mkt["curves"].items()}
    stressed_ms2b = MarketState(mkt["fx_spots"], mkt["commodity_spots"], shocked_curves_dn)
    stressed_pv2b = portfolio.value_all(stressed_ms2b)["TOTAL"]
    results.append(StressScenarioResult("Rate Shock (-150bps)", "Parallel rate shock of -150bps", baseline_pv, stressed_pv2b))

    # 3. Counterparty default
    instrument_pvs = portfolio.value_all(base_ms)
    cpty_exposure = {}
    for inst_id, pv in instrument_pvs.items():
        if inst_id == "TOTAL":
            continue
        cpty = portfolio.counterparty_map.get(inst_id, "Unknown")
        cpty_exposure[cpty] = cpty_exposure.get(cpty, 0.0) + max(pv, 0.0)
    default_result = counterparty_default_loss(cpty_exposure, recovery_rate=0.40)
    stressed_pv3 = baseline_pv - default_result["total_loss_given_default"]
    results.append(StressScenarioResult("Counterparty Default (largest exposure)",
                                          default_result["description"], baseline_pv, stressed_pv3))

    return results, cpty_exposure


# --------------------------------------------------------------------------
# 4. Report generation
# --------------------------------------------------------------------------
def generate_report(n_paths: int = 50_000):
    os.makedirs(PLOTS_DIR, exist_ok=True)
    os.makedirs(REPORTS_DIR, exist_ok=True)

    mkt = sample_market_state_inputs()
    portfolio = build_demo_portfolio(mkt)

    sim = simulate_portfolio_pnl(portfolio, mkt, n_paths=n_paths, horizon_days=1)
    total_pnl = sim["total_pnl"]

    # --- Parametric VaR: derived directly from the simulated P&L's mean/std
    # (i.e. assume the *true* underlying P&L distribution is Normal with the
    # same mean & variance as our Monte Carlo engine produces -- this isolates
    # the effect of the Normality ASSUMPTION, which is the whole point of
    # showing Parametric vs Monte Carlo side by side). portfolio_value=1.0
    # because mean/std are already expressed in dollar P&L terms.
    mc_mean, mc_std = float(np.mean(total_pnl)), float(np.std(total_pnl))
    pvar = parametric_var(portfolio_value=1.0, daily_vol=mc_std, confidence=0.99, mean_daily_return=mc_mean)
    pvar95 = parametric_var(portfolio_value=1.0, daily_vol=mc_std, confidence=0.95, mean_daily_return=mc_mean)

    # --- Historical VaR: true historical simulation, repricing the portfolio
    # under correlated synthetic historical market moves (fat-tailed Student-t)
    hist_pnl = historical_simulate_portfolio_pnl(portfolio, mkt, n_days=500)
    hvar = historical_var(hist_pnl, confidence=0.99)
    hvar95 = historical_var(hist_pnl, confidence=0.95)

    mcvar = monte_carlo_var(total_pnl, confidence=0.99)
    mcvar95 = monte_carlo_var(total_pnl, confidence=0.95)

    comp_var = incremental_var(sim["component_pnl"], confidence=0.99)

    stress_results, cpty_exposure = run_stress_tests(portfolio, mkt)

    # ---- charts ----
    plt.figure(figsize=(9, 5))
    plt.hist(total_pnl, bins=80, color="#2b6cb0", alpha=0.85)
    plt.axvline(-mcvar.var, color="crimson", linestyle="--", label=f"99% VaR = -${mcvar.var:,.0f}")
    plt.axvline(-mcvar.expected_shortfall, color="darkred", linestyle=":", label=f"99% ES = -${mcvar.expected_shortfall:,.0f}")
    plt.title("Simulated 1-Day Portfolio P&L Distribution (Monte Carlo, 50,000 paths)")
    plt.xlabel("P&L ($)"); plt.ylabel("Frequency"); plt.legend(); plt.tight_layout()
    plt.savefig(os.path.join(PLOTS_DIR, "pnl_distribution.png"), dpi=150)
    plt.close()

    plt.figure(figsize=(8, 5))
    names = list(comp_var["component_var"].keys())
    values = [comp_var["component_var"][n] for n in names]
    colors = ["crimson" if v >= 0 else "seagreen" for v in values]
    plt.barh(names, values, color=colors)
    plt.title("Component VaR Contribution by Instrument (99%, 1-day)")
    plt.xlabel("VaR Contribution ($)"); plt.tight_layout()
    plt.savefig(os.path.join(PLOTS_DIR, "component_var.png"), dpi=150)
    plt.close()

    plt.figure(figsize=(8, 5))
    s_names = [r.name for r in stress_results]
    s_impacts = [r.pnl_impact for r in stress_results]
    colors2 = ["crimson" if v < 0 else "seagreen" for v in s_impacts]
    plt.barh(s_names, s_impacts, color=colors2)
    plt.title("Stress Test P&L Impact")
    plt.xlabel("P&L Impact ($)"); plt.tight_layout()
    plt.savefig(os.path.join(PLOTS_DIR, "stress_test_impact.png"), dpi=150)
    plt.close()

    # ---- CSV report ----
    today = date.today().isoformat()
    summary_rows = [
        {"metric": "Portfolio Baseline PV", "value": sim["baseline_total"]},
        {"metric": "Parametric VaR 99% (1d)", "value": pvar.var},
        {"metric": "Parametric VaR 95% (1d)", "value": pvar95.var},
        {"metric": "Historical VaR 99% (1d)", "value": hvar.var},
        {"metric": "Historical VaR 95% (1d)", "value": hvar95.var},
        {"metric": "Monte Carlo VaR 99% (1d)", "value": mcvar.var},
        {"metric": "Monte Carlo VaR 95% (1d)", "value": mcvar95.var},
        {"metric": "Monte Carlo Expected Shortfall 99% (1d)", "value": mcvar.expected_shortfall},
    ]
    for r in stress_results:
        summary_rows.append({"metric": f"Stress: {r.name}", "value": r.pnl_impact})

    df_summary = pd.DataFrame(summary_rows)
    df_summary.to_csv(os.path.join(REPORTS_DIR, f"daily_risk_report_{today}.csv"), index=False)

    df_component = pd.DataFrame([
        {"instrument": k, "baseline_pv": sim["baseline_per_instrument"][k], "var_99_1d": comp_var["component_var"][k],
         "var_pct_of_total": comp_var["component_var_pct"][k]}
        for k in comp_var["component_var"]
    ])
    df_component.to_csv(os.path.join(REPORTS_DIR, f"component_var_{today}.csv"), index=False)

    sample_portfolio_csv(os.path.join(REPORTS_DIR, "portfolio_trades.csv"))

    print("=" * 70)
    print(f"DAILY RISK REPORT -- {today}")
    print("=" * 70)
    print(f"Portfolio Baseline PV: ${sim['baseline_total']:,.0f}\n")
    for r in [pvar, hvar, mcvar]:
        print(r.summary())
    print()
    for r in stress_results:
        print(r.summary())
    print("\nReports written to:", REPORTS_DIR)
    print("Charts written to:", PLOTS_DIR)

    return {
        "summary": df_summary, "component": df_component,
        "stress_results": stress_results, "var_results": {"parametric": pvar, "historical": hvar, "monte_carlo": mcvar},
    }


if __name__ == "__main__":
    generate_report(n_paths=20_000)
