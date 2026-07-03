"""
portfolio.py
------------
A lightweight portfolio container that holds a mix of FX swaps, FX
forwards, commodity swaps, and futures, and knows how to:
    - revalue itself given a market-state dict (spots, curves, vols)
    - produce per-instrument and total PV
    - feed Monte Carlo scenarios through every instrument to build a
      simulated portfolio P&L distribution for VaR

This is the "glue" layer the daily risk report (reporting/daily_report.py)
runs against.
"""

from __future__ import annotations
from dataclasses import dataclass, field
import numpy as np

from src.pricing.fx_swap import FXSwap, FXForward
from src.pricing.commodity_swap import CommoditySwap
from src.pricing.futures import FuturesContract
from src.pricing.dcf import DiscountCurve


@dataclass
class MarketState:
    """A snapshot of all market data needed to value the portfolio."""
    fx_spots: dict             # {"USDINR": 83.25, ...}
    commodity_spots: dict      # {"WTI": 78.40, ...}
    curves: dict                # {"USD": DiscountCurve, "INR": DiscountCurve, ...}


@dataclass
class Portfolio:
    fx_swaps: list[FXSwap] = field(default_factory=list)
    fx_forwards: list[FXForward] = field(default_factory=list)
    commodity_swaps: list = field(default_factory=list)   # list of (id, CommoditySwap)
    futures: list = field(default_factory=list)            # list of (id, FuturesContract)
    counterparty_map: dict = field(default_factory=dict)   # {instrument_id: counterparty_name}

    def value_all(self, market: MarketState) -> dict:
        """Revalue every instrument; returns per-instrument PV dict + total."""
        results = {}
        total = 0.0

        for i, sw in enumerate(self.fx_swaps):
            pair = f"{sw.base_ccy}{sw.quote_ccy}"
            spot = market.fx_spots[pair]
            cb = market.curves[sw.base_ccy]
            cq = market.curves[sw.quote_ccy]
            r = sw.mark_to_market(spot, cb, cq)
            pv = r["pv_quote_ccy"]
            results[f"fx_swap_{i}"] = pv
            total += pv

        for i, fwd in enumerate(self.fx_forwards):
            pair = f"{fwd.base_ccy}{fwd.quote_ccy}"
            spot = market.fx_spots[pair]
            cb = market.curves[fwd.base_ccy]
            cq = market.curves[fwd.quote_ccy]
            r = fwd.price(spot, cb, cq)
            pv = r["pv_quote_ccy"]
            results[f"fx_forward_{i}"] = pv
            total += pv

        for cid, sw in self.commodity_swaps:
            curve = market.curves["USD"]
            spot = market.commodity_spots[cid.split("_")[0]] if "_" in cid else market.commodity_spots.get(cid, sw.spot)
            sw.spot = spot
            r = sw.price(curve)
            results[f"commodity_swap_{cid}"] = r["total_pv"]
            total += r["total_pv"]

        for cid, fut in self.futures:
            underlying = fut.underlying
            current_price = market.commodity_spots.get(underlying, market.fx_spots.get(underlying))
            r = fut.mark_to_market(current_price)
            results[f"futures_{cid}"] = r["pnl"]
            total += r["pnl"]

        results["TOTAL"] = total
        return results
