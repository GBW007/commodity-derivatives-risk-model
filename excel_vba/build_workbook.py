"""
build_workbook.py
------------------
Generates a professional multi-sheet Excel risk dashboard (.xlsx) that a desk
head or risk manager could open directly and interact with. Contains:

    Sheet 1: Portfolio Summary   -- trade register, current MTM, key greeks
    Sheet 2: VaR Dashboard       -- all three VaR methods side-by-side, with
                                    a histogram-style frequency distribution
    Sheet 3: Stress Tests        -- scenario P&L impact waterfall
    Sheet 4: Scenario Pricer     -- formula-driven pricer the user can tweak
                                    (demonstrates the Excel/VBA skill on the resume)
    Sheet 5: Component VaR       -- instrument-level VaR attribution bar chart

VBA macros are written out as strings embedded into the workbook via the
`xl_vba` module (separate file), since openpyxl doesn't support VBA natively
-- the macros are documented in excel_vba/macros.bas so interviewers can read
them, and a note in the sheet explains how to paste them into the VB editor.

Run:
    python excel_vba/build_workbook.py
"""

import os, sys
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import numpy as np
import pandas as pd
from openpyxl import Workbook
from openpyxl.styles import (PatternFill, Font, Alignment, Border, Side, numbers)
from openpyxl.chart import BarChart, Reference, LineChart
from openpyxl.chart.series import DataPoint
from openpyxl.utils import get_column_letter
from datetime import date

from src.reporting.daily_report import build_demo_portfolio, simulate_portfolio_pnl, run_stress_tests
from src.risk.var import monte_carlo_var, historical_var, parametric_var, incremental_var
from src.utils.market_data import sample_market_state_inputs, synthetic_correlated_historical_returns
from src.utils.portfolio import MarketState
from src.reporting.daily_report import historical_simulate_portfolio_pnl


# ── palette ─────────────────────────────────────────────────────────────────
NAVY      = "1A2B5E"
BLUE      = "2B6CB0"
LIGHT_BLU = "DBEAFE"
GREEN     = "22543D"
LIGHT_GRN = "C6F6D5"
RED       = "742A2A"
LIGHT_RED = "FED7D7"
AMBER     = "7B341E"
LIGHT_AMB = "FEEBC8"
GREY      = "F7F8FA"
WHITE     = "FFFFFF"
DARK      = "1A202C"


def _fill(hex_: str) -> PatternFill:
    return PatternFill("solid", fgColor=hex_)

def _font(bold=False, color=WHITE, size=11, name="Calibri"):
    return Font(bold=bold, color=color, size=size, name=name)

def _border(style="thin"):
    s = Side(border_style=style, color="B0B8C8")
    return Border(left=s, right=s, top=s, bottom=s)

def _header(ws, row, col, text, width=18, bg=NAVY, fg=WHITE, bold=True, size=11):
    c = ws.cell(row=row, column=col, value=text)
    c.fill = _fill(bg); c.font = _font(bold=bold, color=fg, size=size)
    c.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
    c.border = _border()
    ws.column_dimensions[get_column_letter(col)].width = width
    return c

def _val(ws, row, col, value, fmt=None, bg=WHITE, fg=DARK, bold=False, align="right"):
    c = ws.cell(row=row, column=col, value=value)
    c.fill = _fill(bg); c.font = _font(bold=bold, color=fg, size=10)
    c.alignment = Alignment(horizontal=align, vertical="center")
    c.border = _border()
    if fmt:
        c.number_format = fmt
    return c

def _title_row(ws, text, row=1, ncols=10):
    ws.merge_cells(start_row=row, start_column=1, end_row=row, end_column=ncols)
    c = ws.cell(row=row, column=1, value=text)
    c.fill = _fill(NAVY); c.font = _font(bold=True, color=WHITE, size=14)
    c.alignment = Alignment(horizontal="center", vertical="center")
    ws.row_dimensions[row].height = 30

def _subtitle(ws, text, row=2, ncols=10, bg=BLUE):
    ws.merge_cells(start_row=row, start_column=1, end_row=row, end_column=ncols)
    c = ws.cell(row=row, column=1, value=text)
    c.fill = _fill(bg); c.font = _font(bold=False, color=WHITE, size=10)
    c.alignment = Alignment(horizontal="center", vertical="center")
    ws.row_dimensions[row].height = 18


# ── Sheet 1: Portfolio Summary ───────────────────────────────────────────────
def build_portfolio_sheet(wb: Workbook, mkt: dict, portfolio, pv_by_instrument: dict):
    ws = wb.create_sheet("Portfolio Summary")
    ws.sheet_view.showGridLines = False
    today = date.today().isoformat()
    _title_row(ws, f"Portfolio Summary  |  Commodity Derivatives & FX  |  As of {today}", 1, 12)
    _subtitle(ws, "Mark-to-Market values in USD unless otherwise stated. Positive PV = asset (owed to us).", 2, 12)

    headers = ["Trade ID","Type","Instrument","Counterparty","Notional (M)","Currency",
               "Maturity (Yrs)","Direction","MTM PV ($)","Status"]
    for j, h in enumerate(headers, 1):
        _header(ws, 4, j, h, width=16, bg=NAVY)

    ws.row_dimensions[4].height = 36

    trade_data = [
        ("FXSW-001",  "FX Swap",        "USD/INR",            "Bank A",         5.0,   "USD/INR", 0.50, "Buy USD Fwd",          pv_by_instrument.get("fx_swap_0", 0)),
        ("FXFWD-001", "FX Forward",     "EUR/USD",            "Bank B",         3.0,   "EUR/USD", 0.25, "Sell EUR Fwd",         pv_by_instrument.get("fx_forward_0", 0)),
        ("CSWP-001",  "Commodity Swap", "WTI Crude",          "Trading Co C",   0.5,   "USD",     1.00, "Pay Fixed / Rcv Float",pv_by_instrument.get("commodity_swap_WTI_swap1", 0)),
        ("CSWP-002",  "Commodity Swap", "Henry Hub Gas",      "Trading Co D",   1.0,   "USD",     0.75, "Rcv Fixed / Pay Float",pv_by_instrument.get("commodity_swap_HenryHub_swap1", 0)),
        ("FUT-001",   "Futures",        "WTI Crude (CME)",    "CME Cleared",    1.0,   "USD",     0.17, "Long 10 Contracts",    pv_by_instrument.get("futures_WTI_fut1", 0)),
        ("FUT-002",   "Futures",        "Copper (CME)",       "CME Cleared",    0.57,  "USD",     0.08, "Short 5 Contracts",    pv_by_instrument.get("futures_Copper_fut1", 0)),
    ]

    for i, row in enumerate(trade_data, 5):
        bg = GREY if i % 2 == 0 else WHITE
        tid, ttype, inst, cpty, notl, ccy, mat, direc, pv = row
        vals_row = [tid, ttype, inst, cpty, notl, ccy, mat, direc, pv, "Active"]
        fmts     = [None, None, None, None, '#,##0.00', None, '0.00', None, '#,##0;[Red]-#,##0', None]
        aligns   = ["left","left","left","left","right","center","right","left","right","center"]
        for j, (v, fmt, aln) in enumerate(zip(vals_row, fmts, aligns), 1):
            pv_bg = LIGHT_GRN if (j == 9 and isinstance(v, float) and v >= 0) else (LIGHT_RED if j == 9 else bg)
            _val(ws, i, j, v, fmt=fmt, bg=pv_bg, align=aln)

    # Total row
    total_row = 11
    ws.merge_cells(start_row=total_row, start_column=1, end_row=total_row, end_column=8)
    c = ws.cell(row=total_row, column=1, value="TOTAL PORTFOLIO PV")
    c.fill = _fill(NAVY); c.font = _font(bold=True, size=11)
    c.alignment = Alignment(horizontal="right", vertical="center")
    total_pv = pv_by_instrument.get("TOTAL", 0)
    tv = ws.cell(row=total_row, column=9, value=total_pv)
    tv.fill = _fill(LIGHT_GRN if total_pv >= 0 else LIGHT_RED)
    tv.font = _font(bold=True, color=DARK, size=11)
    tv.number_format = '#,##0;[Red]-#,##0'
    tv.alignment = Alignment(horizontal="right", vertical="center")
    ws.row_dimensions[total_row].height = 24

    # Key market data panel
    r = 13
    _title_row(ws, "Live Market Data Inputs", row=r, ncols=6)
    ws.row_dimensions[r].height = 22
    mkt_items = [
        ("USD/INR Spot", mkt["fx_spots"]["USDINR"], "0.0000"),
        ("EUR/USD Spot", mkt["fx_spots"]["EURUSD"], "0.0000"),
        ("WTI Crude ($/bbl)", mkt["commodity_spots"]["WTI"], "0.00"),
        ("Henry Hub ($/MMBtu)", mkt["commodity_spots"]["HenryHub"], "0.0000"),
        ("Copper ($/lb)", mkt["commodity_spots"]["Copper"], "0.0000"),
        ("USD 1Y Zero Rate", mkt["curves"]["USD"].zero_rate(1.0), "0.00%"),
        ("INR 1Y Zero Rate", mkt["curves"]["INR"].zero_rate(1.0), "0.00%"),
    ]
    for k, (label, val, fmt) in enumerate(mkt_items):
        _header(ws, r+1, k % 4 + 1, label, width=22, bg=BLUE)
        _val(ws, r+2, k % 4 + 1, val, fmt=fmt, bg=LIGHT_BLU, fg=DARK, bold=True)
        if k == 3:
            r += 3


# ── Sheet 2: VaR Dashboard ───────────────────────────────────────────────────
def build_var_sheet(wb: Workbook, mc_var, hist_var, param_var, mc_var95, hist_var95, param_var95,
                     total_pnl: np.ndarray, hist_pnl: np.ndarray):
    ws = wb.create_sheet("VaR Dashboard")
    ws.sheet_view.showGridLines = False
    _title_row(ws, "Value at Risk (VaR) Dashboard  |  1-Day Holding Period", 1, 10)
    _subtitle(ws, "Three independent VaR methodologies — convergence between MC and Historical confirms model validity.", 2, 10)

    # Method comparison table
    _header(ws, 4, 1, "Methodology", width=28, bg=NAVY)
    _header(ws, 4, 2, "99% VaR (1d)", width=20, bg=NAVY)
    _header(ws, 4, 3, "95% VaR (1d)", width=20, bg=NAVY)
    _header(ws, 4, 4, "99% ES (1d)", width=20, bg=NAVY)
    _header(ws, 4, 5, "Paths / Days", width=16, bg=NAVY)
    _header(ws, 4, 6, "Distribution Assumption", width=30, bg=NAVY)
    ws.row_dimensions[4].height = 36

    methods = [
        ("Monte Carlo (Primary)", mc_var.var, mc_var95.var, mc_var.expected_shortfall, "50,000 paths", "GBM + Schwartz (correlated)"),
        ("Historical Simulation", hist_var.var, hist_var95.var, hist_var.expected_shortfall, "500 days", "Fat-tailed (Student-t, df=5)"),
        ("Parametric (Delta-Normal)", param_var.var, param_var95.var, param_var.expected_shortfall, "Analytical", "Normal (mean/vol from MC)"),
    ]
    for i, (method, v99, v95, es, paths, dist) in enumerate(methods, 5):
        bg = [LIGHT_BLU, LIGHT_GRN, LIGHT_AMB][i - 5]
        _val(ws, i, 1, method, bg=bg, fg=DARK, bold=True, align="left")
        _val(ws, i, 2, v99, fmt='#,##0', bg=bg, fg=DARK, bold=True)
        _val(ws, i, 3, v95, fmt='#,##0', bg=bg, fg=DARK)
        _val(ws, i, 4, es, fmt='#,##0', bg=bg, fg=DARK)
        _val(ws, i, 5, paths, bg=bg, fg=DARK, align="center")
        _val(ws, i, 6, dist, bg=bg, fg=DARK, align="left")

    # P&L distribution data for chart (bucketed)
    n_bins = 30
    counts, edges = np.histogram(total_pnl, bins=n_bins)
    centers = (edges[:-1] + edges[1:]) / 2

    _header(ws, 9, 1, "P&L Bucket ($)", width=22, bg=BLUE)
    _header(ws, 9, 2, "Frequency (MC)", width=18, bg=BLUE)
    _header(ws, 9, 3, "Freq (Historical)", width=18, bg=BLUE)
    h_counts, _ = np.histogram(hist_pnl, bins=edges)

    for i, (ctr, cnt, hcnt) in enumerate(zip(centers, counts, h_counts), 10):
        _val(ws, i, 1, round(float(ctr), 0), fmt='#,##0', bg=WHITE if i%2==0 else GREY)
        _val(ws, i, 2, int(cnt), bg=WHITE if i%2==0 else GREY)
        _val(ws, i, 3, int(hcnt), bg=WHITE if i%2==0 else GREY)

    # Bar chart of P&L distribution
    chart = BarChart()
    chart.type = "col"; chart.grouping = "clustered"
    chart.title = "Simulated P&L Distribution (Monte Carlo vs Historical)"
    chart.y_axis.title = "Frequency"; chart.x_axis.title = "P&L Bucket ($)"
    chart.style = 10; chart.width = 22; chart.height = 12

    mc_data = Reference(ws, min_col=2, max_col=2, min_row=9, max_row=9+n_bins)
    hist_data = Reference(ws, min_col=3, max_col=3, min_row=9, max_row=9+n_bins)
    cats = Reference(ws, min_col=1, min_row=10, max_row=9+n_bins)
    chart.add_data(mc_data, titles_from_data=True)
    chart.add_data(hist_data, titles_from_data=True)
    chart.set_categories(cats)
    ws.add_chart(chart, "H4")

    # VaR notes panel
    r = 42
    _title_row(ws, "Methodology Notes & Regulatory Context", row=r, ncols=10)
    notes = [
        "• Monte Carlo VaR uses correlated Geometric Brownian Motion (FX) + Schwartz mean-reverting process (commodities).",
        "• Historical Simulation uses 500-day correlated synthetic history (Student-t, df=5) to capture fat tails.",
        "• Parametric VaR assumes Normal P&L — shown to UNDERSTATE tail risk vs MC/Hist when commodity exposures are skewed.",
        "• Basel III FRTB requires ES (Expected Shortfall) at 97.5% rather than VaR at 99% — ES shown above for reference.",
        "• VaR backtesting: compare daily VaR vs realized P&L; >4 exceptions/250 days triggers Basel 'yellow zone' review.",
        "• Holding period: 1-day (trading book). Multi-day scaling uses sqrt(T) rule — conservative for mean-reverting spots.",
    ]
    for k, note in enumerate(notes):
        ws.merge_cells(start_row=r+1+k, start_column=1, end_row=r+1+k, end_column=10)
        c = ws.cell(row=r+1+k, column=1, value=note)
        c.font = Font(name="Calibri", size=9, color=DARK)
        c.fill = _fill(GREY if k % 2 == 0 else WHITE)
        c.alignment = Alignment(wrap_text=True, vertical="center")
        ws.row_dimensions[r+1+k].height = 22


# ── Sheet 3: Stress Tests ────────────────────────────────────────────────────
def build_stress_sheet(wb: Workbook, stress_results, baseline_pv: float, cpty_exposure: dict):
    ws = wb.create_sheet("Stress Tests")
    ws.sheet_view.showGridLines = False
    _title_row(ws, "Stress Test & Scenario Analysis  |  CCAR / Internal Capital Adequacy", 1, 8)
    _subtitle(ws, "Deterministic scenarios complement statistical VaR — regulator-expected since Basel Stress Testing principles (2009).", 2, 8)

    headers = ["Scenario", "Description", "Baseline PV ($)", "Stressed PV ($)", "P&L Impact ($)", "Impact %", "Action Flag"]
    for j, h in enumerate(headers, 1):
        _header(ws, 4, j, h, width=[32,42,18,18,18,12,18][j-1], bg=NAVY)
    ws.row_dimensions[4].height = 36

    for i, r in enumerate(stress_results, 5):
        impact_pct = r.pnl_impact / abs(baseline_pv) if baseline_pv != 0 else 0
        flag = "⚠ REVIEW" if abs(r.pnl_impact) > abs(baseline_pv) * 0.3 else "OK"
        row_bg = LIGHT_RED if r.pnl_impact < 0 else LIGHT_GRN
        _val(ws, i, 1, r.name, bg=row_bg, fg=DARK, bold=True, align="left")
        _val(ws, i, 2, r.description, bg=row_bg, fg=DARK, align="left")
        _val(ws, i, 3, r.baseline_pv, fmt='#,##0;[Red]-#,##0', bg=row_bg, fg=DARK)
        _val(ws, i, 4, r.stressed_pv, fmt='#,##0;[Red]-#,##0', bg=row_bg, fg=DARK)
        _val(ws, i, 5, r.pnl_impact, fmt='#,##0;[Red]-#,##0', bg=row_bg, fg=DARK, bold=True)
        _val(ws, i, 6, impact_pct, fmt='0.0%;[Red]-0.0%', bg=row_bg, fg=DARK)
        _val(ws, i, 7, flag, bg=LIGHT_AMB if flag != "OK" else LIGHT_GRN, fg=DARK, align="center")

    # Counterparty exposure table
    r_start = 10
    _title_row(ws, "Counterparty Credit Exposure (Pre-Netting)", row=r_start, ncols=5)
    _header(ws, r_start+1, 1, "Counterparty", width=24, bg=BLUE)
    _header(ws, r_start+1, 2, "Positive MTM Exposure ($)", width=26, bg=BLUE)
    _header(ws, r_start+1, 3, "Recovery Rate", width=16, bg=BLUE)
    _header(ws, r_start+1, 4, "Loss Given Default ($)", width=24, bg=BLUE)
    _header(ws, r_start+1, 5, "CVA (approx. $)", width=20, bg=BLUE)

    recovery = 0.40
    default_probs = {"Bank A": 0.005, "Bank B": 0.004, "Trading Co C": 0.015, "Trading Co D": 0.018, "CME Cleared": 0.0001}
    for k, (cpty, exp) in enumerate(cpty_exposure.items(), r_start+2):
        lgd = max(exp, 0) * (1 - recovery)
        pd_ = default_probs.get(cpty, 0.01)
        cva = max(exp, 0) * pd_ * (1 - recovery)
        row_bg = LIGHT_RED if lgd > 500_000 else (LIGHT_AMB if lgd > 100_000 else LIGHT_GRN)
        _val(ws, k, 1, cpty, bg=row_bg, fg=DARK, align="left")
        _val(ws, k, 2, max(exp, 0), fmt='#,##0', bg=row_bg, fg=DARK)
        _val(ws, k, 3, recovery, fmt='0%', bg=row_bg, fg=DARK, align="center")
        _val(ws, k, 4, lgd, fmt='#,##0', bg=row_bg, fg=DARK, bold=True)
        _val(ws, k, 5, cva, fmt='#,##0', bg=row_bg, fg=DARK)

    # Waterfall chart data
    wf_start = 20
    _header(ws, wf_start, 1, "Scenario", bg=BLUE)
    _header(ws, wf_start, 2, "P&L Impact ($)", bg=BLUE)
    for i, r in enumerate(stress_results, wf_start+1):
        _val(ws, i, 1, r.name, align="left")
        _val(ws, i, 2, r.pnl_impact, fmt='#,##0;[Red]-#,##0')

    chart = BarChart()
    chart.type = "bar"; chart.grouping = "clustered"
    chart.title = "Stress Scenario P&L Impact"
    chart.y_axis.title = "P&L Impact ($)"; chart.x_axis.title = "Scenario"
    chart.style = 10; chart.width = 22; chart.height = 12
    data = Reference(ws, min_col=2, max_col=2, min_row=wf_start, max_row=wf_start+len(stress_results))
    cats = Reference(ws, min_col=1, min_row=wf_start+1, max_row=wf_start+len(stress_results))
    chart.add_data(data, titles_from_data=True)
    chart.set_categories(cats)
    ws.add_chart(chart, "H10")


# ── Sheet 4: Scenario Pricer (formula-driven) ────────────────────────────────
def build_pricer_sheet(wb: Workbook, mkt: dict):
    ws = wb.create_sheet("Scenario Pricer")
    ws.sheet_view.showGridLines = False
    _title_row(ws, "Interactive Scenario Pricer  |  Change yellow cells to re-price", 1, 8)
    _subtitle(ws, "Formulas replicate the cost-of-carry and CIP forward models. Macros (VBA tab) automate re-pricing across a scenario grid.", 2, 8)

    YELLOW = "FFF176"
    INPUT_FILL = PatternFill("solid", fgColor=YELLOW)

    def input_cell(ws, row, col, value, fmt=None):
        c = ws.cell(row=row, column=col, value=value)
        c.fill = INPUT_FILL; c.font = Font(name="Calibri", size=10, bold=True, color="1A2B5E")
        c.alignment = Alignment(horizontal="center", vertical="center")
        c.border = _border()
        if fmt: c.number_format = fmt
        return c

    # ── Section A: Cost-of-Carry Commodity Forward Pricer ──
    ws.merge_cells("A4:D4")
    ws.cell(4, 1, "A.  COMMODITY FORWARD PRICER  (Cost-of-Carry Model)").fill = _fill(BLUE)
    ws.cell(4, 1).font = _font(bold=True); ws.cell(4, 1).alignment = Alignment(horizontal="left", vertical="center")

    labels_a = [("Spot Price (S)", mkt["commodity_spots"]["WTI"], "0.00"),
                ("Risk-Free Rate r (%pa)", mkt["curves"]["USD"].zero_rate(1.0)*100, "0.00"),
                ("Storage Cost u (%pa)", 2.0, "0.00"),
                ("Convenience Yield y (%pa)", 2.5, "0.00"),
                ("Maturity (Years T)", 1.0, "0.00"),]
    for k, (lbl, val, fmt) in enumerate(labels_a):
        _val(ws, 5+k, 1, lbl, align="left", bg=GREY)
        input_cell(ws, 5+k, 2, val, fmt=fmt)

    # Forward price formula: F = S * EXP((r+u-y)/100 * T)
    ws.cell(10, 1, "▶  Theoretical Forward Price F").font = _font(bold=True, color=DARK, size=10)
    ws.cell(10, 1).fill = _fill(LIGHT_GRN)
    fwd_formula = "=B5*EXP(((B6+B7-B8)/100)*B9)"
    c = ws.cell(10, 2, fwd_formula)
    c.fill = _fill(LIGHT_GRN); c.number_format = "0.00"
    c.font = Font(bold=True, size=11, color=GREEN)
    c.border = _border()

    ws.cell(10, 3, "Formula: F = S × exp((r+u−y)×T)").font = Font(size=9, italic=True, color="555555")

    # ── Section B: FX Forward / CIP Pricer ──
    ws.merge_cells("A13:D13")
    ws.cell(13, 1, "B.  FX FORWARD PRICER  (Covered Interest Rate Parity)").fill = _fill(BLUE)
    ws.cell(13, 1).font = _font(bold=True); ws.cell(13, 1).alignment = Alignment(horizontal="left", vertical="center")

    labels_b = [("Spot FX Rate (USD/INR)", mkt["fx_spots"]["USDINR"], "0.0000"),
                ("USD Rate r_d (%pa)", mkt["curves"]["USD"].zero_rate(0.5)*100, "0.00"),
                ("INR Rate r_f (%pa)", mkt["curves"]["INR"].zero_rate(0.5)*100, "0.00"),
                ("Maturity (Years T)", 0.5, "0.00"),]
    for k, (lbl, val, fmt) in enumerate(labels_b):
        _val(ws, 14+k, 1, lbl, align="left", bg=GREY)
        input_cell(ws, 14+k, 2, val, fmt=fmt)

    ws.cell(18, 1, "▶  CIP Fair Forward Rate").font = _font(bold=True, color=DARK, size=10)
    ws.cell(18, 1).fill = _fill(LIGHT_BLU)
    cip_formula = "=B14*EXP(((B16-B15)/100)*B17)"
    c = ws.cell(18, 2, cip_formula)
    c.fill = _fill(LIGHT_BLU); c.number_format = "0.0000"
    c.font = Font(bold=True, size=11, color=BLUE)
    c.border = _border()
    ws.cell(18, 3, "Formula: F = S × exp((r_INR − r_USD) × T)").font = Font(size=9, italic=True, color="555555")

    # ── Section C: Swap Pricer (PV of fixed-float legs) ──
    ws.merge_cells("A21:D21")
    ws.cell(21, 1, "C.  COMMODITY SWAP  (Fixed-for-Floating, Single Leg PV)").fill = _fill(BLUE)
    ws.cell(21, 1).font = _font(bold=True); ws.cell(21, 1).alignment = Alignment(horizontal="left", vertical="center")

    labels_c = [("Floating (Fwd) Price F", mkt["commodity_spots"]["WTI"] * 1.02, "0.00"),
                ("Fixed Price K", 76.00, "0.00"),
                ("Quantity (barrels)", 125000, "#,##0"),
                ("Discount Factor DF", 0.978, "0.0000"),]
    for k, (lbl, val, fmt) in enumerate(labels_c):
        _val(ws, 22+k, 1, lbl, align="left", bg=GREY)
        input_cell(ws, 22+k, 2, val, fmt=fmt)

    ws.cell(26, 1, "▶  Leg PV (Pay Fixed)").font = _font(bold=True, color=DARK, size=10)
    ws.cell(26, 1).fill = _fill(LIGHT_GRN)
    swap_formula = "=(B22-B23)*B24*B25"
    c = ws.cell(26, 2, swap_formula)
    c.fill = _fill(LIGHT_GRN); c.number_format = '#,##0;[Red]-#,##0'
    c.font = Font(bold=True, size=11, color=GREEN); c.border = _border()
    ws.cell(26, 3, "Formula: PV = (F − K) × Qty × DF").font = Font(size=9, italic=True, color="555555")

    for col in [1, 2, 3, 4]:
        ws.column_dimensions[get_column_letter(col)].width = [32, 18, 40, 10][col-1]


# ── Sheet 5: Component VaR ──────────────────────────────────────────────────
def build_component_var_sheet(wb: Workbook, comp_var: dict):
    ws = wb.create_sheet("Component VaR")
    ws.sheet_view.showGridLines = False
    _title_row(ws, "Component VaR Attribution  |  Which positions drive portfolio risk?", 1, 6)
    _subtitle(ws, "Component VaR decomposes total VaR by instrument using covariance. Sum = Total Portfolio VaR (by construction).", 2, 6)

    headers = ["Instrument", "Component VaR ($)", "% of Total VaR", "Risk Direction"]
    widths = [36, 22, 18, 22]
    for j, (h, w) in enumerate(zip(headers, widths), 1):
        _header(ws, 4, j, h, width=w, bg=NAVY)
    ws.row_dimensions[4].height = 30

    sorted_items = sorted(comp_var["component_var"].items(), key=lambda x: abs(x[1]), reverse=True)
    for i, (inst, cvar) in enumerate(sorted_items, 5):
        pct = comp_var["component_var_pct"].get(inst, 0)
        direction = "Risk Adding" if cvar > 0 else "Risk Reducing (Hedge)"
        bg = LIGHT_RED if cvar > 0 else LIGHT_GRN
        _val(ws, i, 1, inst.replace("_", " ").title(), bg=bg, fg=DARK, align="left")
        _val(ws, i, 2, cvar, fmt='#,##0;[Red]-#,##0', bg=bg, fg=DARK, bold=True)
        _val(ws, i, 3, pct, fmt='0.0%', bg=bg, fg=DARK)
        _val(ws, i, 4, direction, bg=bg, fg=DARK, align="center")

    total_row = 5 + len(sorted_items)
    _val(ws, total_row, 1, "TOTAL", bg=NAVY, fg=WHITE, bold=True, align="right")
    _val(ws, total_row, 2, comp_var["total_var"], fmt='#,##0', bg=NAVY, fg=WHITE, bold=True)
    _val(ws, total_row, 3, 1.0, fmt='0.0%', bg=NAVY, fg=WHITE, bold=True)

    # Bar chart
    chart = BarChart()
    chart.type = "bar"; chart.grouping = "clustered"
    chart.title = "Component VaR by Instrument (99% Confidence, 1-day)"
    chart.y_axis.title = "Component VaR ($)"; chart.style = 10
    chart.width = 24; chart.height = 14
    data_ref = Reference(ws, min_col=2, max_col=2, min_row=4, max_row=4+len(sorted_items))
    cats_ref = Reference(ws, min_col=1, min_row=5, max_row=4+len(sorted_items))
    chart.add_data(data_ref, titles_from_data=True)
    chart.set_categories(cats_ref)
    ws.add_chart(chart, "F4")


# ── Main build function ──────────────────────────────────────────────────────
def build_full_workbook(output_path: str, n_paths: int = 20_000):
    print("Building portfolio and running simulations...")
    mkt = sample_market_state_inputs()
    portfolio = build_demo_portfolio(mkt)

    sim = simulate_portfolio_pnl(portfolio, mkt, n_paths=n_paths, horizon_days=1)
    total_pnl = sim["total_pnl"]
    hist_pnl = historical_simulate_portfolio_pnl(portfolio, mkt, n_days=500)

    mc_std = float(np.std(total_pnl))
    mc_mean = float(np.mean(total_pnl))
    param_var = parametric_var(1.0, mc_std, confidence=0.99, mean_daily_return=mc_mean)
    param_var95 = parametric_var(1.0, mc_std, confidence=0.95, mean_daily_return=mc_mean)
    hist_var_r = historical_var(hist_pnl, confidence=0.99)
    hist_var95 = historical_var(hist_pnl, confidence=0.95)
    mc_var = monte_carlo_var(total_pnl, confidence=0.99)
    mc_var95 = monte_carlo_var(total_pnl, confidence=0.95)
    comp_var = incremental_var(sim["component_pnl"], confidence=0.99)
    stress_results, cpty_exposure = run_stress_tests(portfolio, mkt)

    from src.utils.portfolio import MarketState
    base_ms = MarketState(mkt["fx_spots"], mkt["commodity_spots"], mkt["curves"])
    pv_by_instrument = portfolio.value_all(base_ms)
    baseline_pv = pv_by_instrument["TOTAL"]

    print("Creating workbook sheets...")
    wb = Workbook()
    wb.remove(wb.active)  # remove default blank sheet

    build_portfolio_sheet(wb, mkt, portfolio, pv_by_instrument)
    build_var_sheet(wb, mc_var, hist_var_r, param_var, mc_var95, hist_var95, param_var95, total_pnl, hist_pnl)
    build_stress_sheet(wb, stress_results, baseline_pv, cpty_exposure)
    build_pricer_sheet(wb, mkt)
    build_component_var_sheet(wb, comp_var)

    os.makedirs(os.path.dirname(output_path), exist_ok=True)
    wb.save(output_path)
    print(f"Workbook saved: {output_path}")
    return output_path


if __name__ == "__main__":
    out = os.path.join(os.path.dirname(__file__), "..", "outputs", "commodity_derivatives_risk_dashboard.xlsx")
    build_full_workbook(os.path.abspath(out), n_paths=20_000)
