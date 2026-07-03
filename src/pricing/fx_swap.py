"""
fx_swap.py
----------
Pricing and mark-to-market for FX swaps (a simultaneous spot + forward FX
transaction) and standalone FX forwards.

An FX swap = Spot leg (exchange currency A for B today) + Forward leg
(reverse the exchange at a future date at a pre-agreed forward rate).
Desks use FX swaps mainly for funding / hedging FX exposure rather than
speculation, so the "P&L" of a swap is really the cost (or gain) versus
the prevailing market forward curve.

Pricing approach: discounted cash flow (DCF) in each currency leg,
converted to a common valuation currency. This is the same approach used
by every sell-side FX trading desk for daily P&L / mark-to-market.
"""

from __future__ import annotations
from dataclasses import dataclass
from .dcf import DiscountCurve, covered_interest_parity_forward


@dataclass
class FXSwap:
    """
    notional_base: notional amount in the BASE currency (e.g. USD in USD/INR)
    base_ccy / quote_ccy: currency codes, informational
    near_rate: FX rate agreed for the near (spot) leg
    far_rate: FX rate agreed for the far (forward) leg -- this is the contract rate
    t_near: time (years) to the near leg settlement (usually ~0 for spot, T+2)
    t_far: time (years) to the far leg settlement
    direction: +1 if we BUY base currency on the near leg (and sell it back on far leg), -1 otherwise
    """
    notional_base: float
    base_ccy: str
    quote_ccy: str
    near_rate: float
    far_rate: float
    t_near: float
    t_far: float
    direction: int = 1

    def fair_far_rate(self, spot: float, r_base: float, r_quote: float) -> float:
        """
        Fair-value forward rate for the far leg implied by Covered Interest
        Rate Parity, given current spot and the two currencies' discount curves.
        Quoting convention: quote_ccy per 1 unit of base_ccy (e.g. INR per USD).
        """
        return covered_interest_parity_forward(spot, r_quote, r_base, self.t_far)

    def mark_to_market(self, spot: float, curve_base: DiscountCurve, curve_quote: DiscountCurve) -> dict:
        """
        MTM value of the swap's *far leg* only (the near leg nets to ~0 once
        settled, so ongoing MTM risk lives in the far leg).

        We value the two legs of the far-leg exchange in their own currency,
        discount each back to today, convert the quote-currency leg into base
        currency terms using spot, and net them.

        Returns a dict with PV in quote currency, base currency, and the
        fair vs. contracted forward rate (the "swap points" mispricing).
        """
        r_base = curve_base.zero_rate(self.t_far)
        r_quote = curve_quote.zero_rate(self.t_far)
        fair_far = self.fair_far_rate(spot, r_base, r_quote)

        # On the far leg we receive direction * notional_base * far_rate (quote ccy)
        # and pay direction * notional_base (base ccy), at t_far.
        df_quote = curve_quote.discount_factor(self.t_far)
        df_base = curve_base.discount_factor(self.t_far)

        # Cash flows at t_far, valued vs fair (market) forward, i.e. economic P&L
        # of having locked in `far_rate` instead of the current fair rate.
        pnl_quote_ccy = self.direction * self.notional_base * (self.far_rate - fair_far) * df_quote
        pnl_base_ccy = pnl_quote_ccy / spot

        return {
            "fair_far_rate": fair_far,
            "contracted_far_rate": self.far_rate,
            "swap_points_mispricing": self.far_rate - fair_far,
            "pv_quote_ccy": pnl_quote_ccy,
            "pv_base_ccy": pnl_base_ccy,
            "discount_factor_far": df_quote,
        }


@dataclass
class FXForward:
    """A standalone (non-swap) FX forward contract -- single far leg only."""
    notional_base: float
    base_ccy: str
    quote_ccy: str
    contract_rate: float
    t_maturity: float
    direction: int = 1  # +1 = long base currency forward (buy base, sell quote)

    def price(self, spot: float, curve_base: DiscountCurve, curve_quote: DiscountCurve) -> dict:
        r_base = curve_base.zero_rate(self.t_maturity)
        r_quote = curve_quote.zero_rate(self.t_maturity)
        fair_fwd = covered_interest_parity_forward(spot, r_quote, r_base, self.t_maturity)
        df_quote = curve_quote.discount_factor(self.t_maturity)

        pnl_quote_ccy = self.direction * self.notional_base * (fair_fwd - self.contract_rate) * df_quote
        return {
            "fair_forward_rate": fair_fwd,
            "contract_rate": self.contract_rate,
            "pv_quote_ccy": pnl_quote_ccy,
            "pv_base_ccy": pnl_quote_ccy / spot,
        }
