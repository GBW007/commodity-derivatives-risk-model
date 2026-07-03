# Commodity Derivatives Pricing & Portfolio Risk Model

> **Python · Excel/VBA · Monte Carlo · DCF · VaR · Stress Testing**  
> A production-grade, end-to-end quantitative risk management system for FX and physical commodity derivatives desks.

---

## Overview

This project implements a complete **trade lifecycle and risk management engine** for a derivatives desk trading:
- **FX Swaps & Forwards** (USD/INR, EUR/USD)
- **Physical Commodity Swaps** (WTI Crude, Henry Hub Natural Gas)
- **Commodity Futures** (CME WTI Crude, CME Copper)

Every model is built from first principles — no QuantLib or vendor black-box — so every line is auditable, testable, and explainable. The project runs a **daily risk report** as its main output: a full mark-to-market, Monte Carlo VaR (50,000 paths), stress tests, and an Excel dashboard that any risk manager could open and interact with.

---

## Key Features

| Feature | Detail |
|---|---|
| **DCF Pricing Engine** | Piecewise-linear zero-coupon discount curves (continuous compounding), forward-rate extraction, CIP and cost-of-carry forward pricing |
| **FX Swap / Forward Pricer** | Mark-to-market via Covered Interest Rate Parity; handles near + far legs, direction, discounting in each currency |
| **Commodity Swap Pricer** | Fixed-for-floating strip pricing; par rate calculation; optional market-observed futures curve override |
| **Futures MTM & Daily P&L** | Daily variation-margin simulation; theoretical price via cost-of-carry; long/short position handling |
| **Correlated Monte Carlo** | GBM (FX) + Schwartz mean-reverting model (commodities); Cholesky-correlated joint simulation; 50,000-path 1-day VaR |
| **3 VaR Methodologies** | Parametric (Delta-Normal), Historical Simulation (correlated fat-tailed history), Monte Carlo — all three side-by-side |
| **Expected Shortfall** | Tail-risk measure required under Basel FRTB; computed for all three methodologies |
| **Component VaR** | Covariance-based decomposition: which instrument drives portfolio risk? |
| **Stress Test Suite** | Supply disruption (+25% commodity spot), rate shock (±200bps parallel), counterparty default (40% recovery) |
| **CVA Approximation** | Unilateral single-period CVA: PD × (1-R) × Expected Positive Exposure; counterparty-by-counterparty |
| **Excel Dashboard** | 5-sheet openpyxl workbook: portfolio summary, VaR dashboard, stress tests, interactive formula-based scenario pricer, component VaR chart |
| **VBA Macros** | 6 macros: scenario grid sweep, conditional P&L formatting, PDF export, pure-VBA swap pricer, VaR backtesting traffic light |
| **40 Unit Tests** | 100% pass rate; covers no-arbitrage identities, sign conventions, boundary conditions, numerical accuracy |

---

## Project Structure

```
commodity-derivatives-risk-model/
│
├── src/
│   ├── pricing/
│   │   ├── dcf.py              # Discount curves, DCF, CIP, cost-of-carry
│   │   ├── fx_swap.py          # FX swap & forward mark-to-market
│   │   ├── commodity_swap.py   # Fixed-for-floating commodity swap pricer
│   │   └── futures.py          # Futures MTM, daily variation margin
│   │
│   ├── simulation/
│   │   └── monte_carlo.py      # Correlated GBM + Schwartz MC engine
│   │
│   ├── risk/
│   │   ├── var.py              # Parametric, Historical, Monte Carlo VaR + ES
│   │   └── stress_testing.py   # Supply disruption, rate shock, CVA scenarios
│   │
│   ├── reporting/
│   │   └── daily_report.py     # End-to-end daily report runner
│   │
│   └── utils/
│       ├── portfolio.py        # Portfolio container & MarketState aggregator
│       └── market_data.py      # Sample market data & synthetic history generator
│
├── excel_vba/
│   ├── build_workbook.py       # Generates the full Excel dashboard (.xlsx)
│   └── macros.bas              # 6 VBA macros (paste into VB Editor)
│
├── tests/
│   └── test_pricing.py         # 40 unit tests (pytest)
│
├── docs/
│   └── CONCEPTS.md             # 30-page concepts + regulatory guide + interview Q&A
│
├── outputs/
│   ├── plots/                  # P&L distribution, component VaR, stress chart (PNG)
│   └── commodity_derivatives_risk_dashboard.xlsx
│
├── reports/                    # CSV daily reports (timestamped)
│
├── requirements.txt
└── README.md
```

---

## Quickstart

### 1. Clone & install
```bash
git clone https://github.com/YOUR_USERNAME/commodity-derivatives-risk-model.git
cd commodity-derivatives-risk-model
pip install -r requirements.txt
```

### 2. Run the daily risk report
```bash
python -m src.reporting.daily_report
```
Output:
```
======================================================================
DAILY RISK REPORT -- 2026-01-15
======================================================================
Portfolio Baseline PV: $1,544,847

[Parametric (Variance-Covariance)] 99% VaR (1d): $3,760,040  |  Expected Shortfall: $4,306,646
[Historical Simulation]            99% VaR (1d): $3,704,509  |  Expected Shortfall: $4,778,788
[Monte Carlo Simulation]           99% VaR (1d): $3,758,108  |  Expected Shortfall: $4,282,638

[Supply Disruption]            Commodity spot +25%: PnL impact = +$9,103,579
[Rate Shock (+200bps)]         Parallel rate shock:  PnL impact = +$432,965
[Rate Shock (-150bps)]         Parallel rate shock:  PnL impact = -$329,037
[Counterparty Default]         40% recovery:         PnL impact = -$1,349,432
```

### 3. Generate the Excel dashboard
```bash
python excel_vba/build_workbook.py
```
Opens `outputs/commodity_derivatives_risk_dashboard.xlsx` — five formatted sheets with charts, conditional formatting, formula-based scenario pricer, and VaR attribution.

### 4. Run all tests
```bash
python -m pytest tests/ -v
# 40 passed in 0.82s
```

---

## Methodology Deep-Dive

### Discount Curve

Zero-coupon curves built from (tenor, zero rate) pillars with linear interpolation and flat extrapolation. Continuous compounding throughout: `DF(t) = exp(−z(t) × t)`. All swap and forward pricing discounts at the relevant single-currency OIS-equivalent rate (USD, INR, EUR curves maintained separately).

### FX Forward Pricing (Covered Interest Rate Parity)

```
F = S × exp((r_INR − r_USD) × T)
```
This no-arbitrage condition ensures a USD investor is indifferent between investing at r_USD domestically and investing at r_INR after converting at spot and locking in the forward reconversion. Any deviation = CIP basis (post-GFC phenomenon driven by dollar funding demand).

MTM of an existing FX swap far leg:
```
PV = Direction × Notional × (F_contracted − F_fair) × DF(T_far)
```

### Commodity Swap Pricing (DCF on Fixed-Float Strips)

Each settlement date `i` is priced independently:
```
PV_i = (F_i − K) × Qty_i × DF(T_i)
Total PV = Σ PV_i
```
where `F_i` is the forward price at `T_i` from either the observable futures curve or the cost-of-carry model: `F = S × exp((r + u − y) × T)`.

Par swap rate (fair fixed price at inception, PV=0):
```
K* = Σ(F_i × Qty_i × DF_i) / Σ(Qty_i × DF_i)
```

### Monte Carlo Simulation

**FX rates** (GBM, risk-neutral drift = 0 for VaR conservatism):
```
ln(S_{t+dt}/S_t) = (μ − σ²/2)dt + σ√dt × Z
```

**Commodity prices** (Schwartz one-factor mean-reverting model):
```
d(ln S) = κ(θ − ln S)dt + σ dW
```
Terminal distribution is analytic (Ornstein-Uhlenbeck):
- Mean: `θ + (ln S_0 − θ) × exp(−κT)`
- Variance: `σ²/(2κ) × (1 − exp(−2κT))`

**Correlation**: all five risk factors (USDINR, EURUSD, WTI, Copper, HenryHub) simulated jointly via Cholesky decomposition of the 5×5 correlation matrix.

**Historical Simulation**: 500-day synthetic history generated as multivariate Student-t (df=5, fat tails) with the same correlation structure; portfolio repriced under each historical day's joint moves.

### VaR Comparison (all three methodologies, same portfolio)

| Method | 99% VaR | 99% ES | Key assumption |
|---|---|---|---|
| Parametric | ~$3.76M | ~$4.31M | P&L is normally distributed |
| Historical | ~$3.70M | ~$4.78M | Fat-tailed (Student-t) joint history |
| Monte Carlo | ~$3.76M | ~$4.28M | GBM (FX) + Schwartz (commodities) |

Convergence between MC and Parametric confirms the simulated P&L distribution is approximately normal at the portfolio level (central limit theorem — many instruments). Historical ES > MC ES because Student-t draws are fatter-tailed than the log-normal model.

---

## Regulatory Context

This project is designed with the following regulatory frameworks in mind (see `docs/CONCEPTS.md` for full detail):

| Regulation | Relevance to this project |
|---|---|
| **Basel III FRTB** | ES at 97.5% shown alongside VaR; liquidity horizon discussion in CONCEPTS.md |
| **Basel Backtesting** | VBA macro implements "traffic light" (green/yellow/red) exception counting |
| **CCAR / DFAST** | Supply disruption and rate-shock scenarios calibrated to CCAR-style magnitudes |
| **EMIR / Dodd-Frank** | Trade register CSV mirrors required reporting fields (LEI, notional, maturity) |
| **IFRS 9** | Hedge accounting context discussed in CONCEPTS.md |
| **CVA / DVA** | Unilateral CVA implemented; bilateral CVA and wrong-way risk discussed in docs |

---

## Sample Portfolio

| Trade ID | Type | Instrument | Notional | Counterparty | MTM |
|---|---|---|---|---|---|
| FXSW-001 | FX Swap | USD/INR | $5M | Bank A | Varies |
| FXFWD-001 | FX Forward | EUR/USD | $3M | Bank B | Varies |
| CSWP-001 | Commodity Swap | WTI Crude | 500k bbl/yr | Trading Co C | Pay Fixed |
| CSWP-002 | Commodity Swap | Henry Hub | 1MMBtu/yr | Trading Co D | Recv Fixed |
| FUT-001 | Futures | WTI CME | 10k bbl | CME Cleared | Long |
| FUT-002 | Futures | Copper CME | 125k lb | CME Cleared | Short |

---

## Excel VBA Macros

Six macros documented in `excel_vba/macros.bas`:

1. **`RefreshRiskReport`** — triggers the Python engine via Shell, refreshes all workbook connections.
2. **`RunScenarioGrid`** — sweeps WTI spot from $50–$120 in $5 steps, records theoretical forward and swap PV from the pricer formulas, generates a line chart.
3. **`FormatConditionalPnL`** — applies traffic-light colouring (green/amber/red) to the MTM column.
4. **`ExportDailyReport`** — saves a timestamped PDF of the three key sheets (Portfolio Summary, VaR Dashboard, Stress Tests).
5. **`CalculateSwapPV`** / **`CostOfCarryForward`** / **`CIPForwardRate`** — pure-VBA implementations of the core pricing formulae (demonstrates the math, not just Python).
6. **`HighlightVaRBreaches`** — VaR backtesting: counts exceptions vs realised P&L, applies Basel traffic-light, prints result to a message box.

---

## Requirements

```
numpy>=1.26
pandas>=2.2
scipy>=1.13
matplotlib>=3.8
openpyxl>=3.1
pytest>=8.0
```

---

## References

- Hull, J.C. (2022). *Options, Futures, and Other Derivatives* (11th ed.). Pearson.
- Schwartz, E.S. (1997). The stochastic behaviour of commodity prices: Implications for valuation and hedging. *Journal of Finance*, 52(3), 923–973.
- Clewlow, L. & Strickland, C. (2000). *Energy Derivatives: Pricing and Risk Management*. Lacima Publications.
- BCBS (2019). *Minimum capital requirements for market risk (FRTB)*. Basel Committee on Banking Supervision.
- Brigo, D. & Mercurio, F. (2006). *Interest Rate Models — Theory and Practice* (2nd ed.). Springer.
- Gregory, J. (2012). *Counterparty Credit Risk and Credit Value Adjustment* (2nd ed.). Wiley.

---

## Author

Built as a quantitative finance portfolio project demonstrating commodity derivatives pricing, Monte Carlo simulation, and regulatory-grade risk management from first principles.
