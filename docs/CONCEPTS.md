# Concepts & Regulatory Reference Guide

> **Purpose:** A self-contained primer for every concept implemented in this project.  
> Written so you can read this before an interview and talk fluently about the math, the market context, and the regulation.  
> Each section maps directly to a module in `src/`.

---

## Table of Contents

1. [Discount Curves & DCF Fundamentals](#1-discount-curves--dcf-fundamentals)
2. [FX Swaps & Forward FX Pricing (CIP)](#2-fx-swaps--forward-fx-pricing-cip)
3. [Commodity Swaps — Fixed-for-Floating](#3-commodity-swaps--fixed-for-floating)
4. [Commodity Futures & the Cost-of-Carry Model](#4-commodity-futures--the-cost-of-carry-model)
5. [Monte Carlo Simulation — GBM & Schwartz Model](#5-monte-carlo-simulation--gbm--schwartz-model)
6. [Value at Risk (VaR) & Expected Shortfall](#6-value-at-risk-var--expected-shortfall)
7. [Stress Testing & Scenario Analysis](#7-stress-testing--scenario-analysis)
8. [Counterparty Credit Risk & CVA](#8-counterparty-credit-risk--cva)
9. [Regulatory Framework](#9-regulatory-framework)
10. [Common Interview Questions & Answers](#10-common-interview-questions--answers)

---

## 1. Discount Curves & DCF Fundamentals

### What is a discount curve?

A discount curve maps each future time `t` (in years) to a **discount factor** `DF(t)`, which is the present value of $1 received at time `t`. It is derived from observable market instruments (FX swaps for short tenors, government bond yields / OIS swap rates for longer tenors).

### Continuous compounding vs simple compounding

| Compounding | Formula | Used for |
|---|---|---|
| Continuous | `DF(t) = exp(−z(t) × t)` | Textbook pricing, options, futures |
| Simple | `DF(t) = 1 / (1 + r × t)` | Short money-market instruments (T-bills, repos) |
| Annual | `DF(t) = 1 / (1 + r)^t` | Government bonds |

This project uses **continuous compounding** throughout (industry-standard for derivatives pricing). Conversion between conventions is straightforward: `r_simple = exp(z) − 1`.

### Zero rates vs par rates vs forward rates

- **Zero rate** `z(t)`: rate on a **zero-coupon** (single cashflow) instrument to maturity `t`.  
- **Par rate**: coupon rate that makes a **coupon bond** worth par (100). Equal to a weighted average of zero rates.  
- **Forward rate** `f(t1, t2)`: the implied rate between `t1` and `t2`, extracted from the spot zero curve via:  
  `(1 + f(t1,t2) × (t2−t1)) = DF(t1) / DF(t2)` — this is the **no-arbitrage** relationship used in `dcf.py`.

### Why does this matter for commodity/FX desks?

Every future cashflow from a swap or forward must be discounted to today. The desk revalues all trades every day ("mark-to-market") using the latest discount curve pulled from market data. A 1-basis-point move in the curve generates a dollar P&L change called the **DV01** (Dollar Value of 1 basis point). Managing DV01 across the swap book is the job of interest-rate risk hedging.

---

## 2. FX Swaps & Forward FX Pricing (CIP)

### Covered Interest Rate Parity (CIP)

The single most important relationship in FX markets. It says the forward FX rate `F` is completely determined (in an arbitrage-free world) by the spot rate `S` and the two currencies' interest rates:

```
F = S × exp((r_quote − r_base) × T)
```

**Intuition (no arbitrage argument):**
- Borrow $1 USD at rate `r_USD` for T years.
- Convert to INR at spot `S`, invest at `r_INR`.
- Lock in the future reconversion at the forward rate `F`.
- For no riskless profit to exist: `F = S × exp((r_INR − r_USD) × T)`.

**In practice:** CIP holds almost exactly for major currencies with liquid swap markets (deviations = "CIP basis", closely watched post-2008 as a funding stress indicator).

### What is an FX swap?

An FX swap is **two simultaneous legs**:
1. **Near leg**: exchange currency A for currency B at the spot rate (settle T+2).
2. **Far leg**: reverse the exchange at a **pre-agreed forward rate** on a future date.

FX swaps are NOT speculative — they are used by corporates and banks for:
- Rolling FX hedges to a new expiry.
- Short-term dollar funding by EM central banks and corporations.
- Balance sheet management (reducing FX-mismatch exposure).

**MTM of an FX swap** (ongoing, after inception):  
`PV = Notional × (F_contracted − F_fair) × DF(T_far)`  
where `F_fair` is today's CIP-implied forward. Positive = the contracted forward is in our favour.

### Key interview points
- "Swap points" = `F − S` (quoted in pips). The sign depends on the interest rate differential.
- USD/INR swaps: INR rates > USD rates → INR is at a forward **discount** (more INR per USD in the future) → forward USD/INR > spot USD/INR → swap points are positive.
- Desks delta-hedge FX forwards with spot FX, then manage the residual interest-rate risk using interest-rate derivatives.

---

## 3. Commodity Swaps — Fixed-for-Floating

### Structure

A **commodity swap** is a series of exchanges where:
- One party pays a **fixed price** per unit (e.g. $76/barrel of WTI).
- The other party pays the **floating price** — typically the monthly average of a benchmark index (CME WTI first-nearby settlement, Platts Dated Brent, NYMEX Henry Hub, etc.).
- Settlements are **net cash** (no physical delivery in a financial swap).

**Pay-fixed (long commodity exposure):** You benefit when commodity prices rise above the fixed level. Used by airlines hedging jet fuel, utilities hedging gas, asset managers taking commodity exposure.

**Receive-fixed (short commodity exposure):** Producers (oil companies, miners) use this to lock in a minimum revenue price.

### Valuation

Each leg is valued as a forward contract:
```
PV_leg_i = (F_i − K) × Qty_i × DF(T_i)
```
where `F_i` = market forward price at settlement date `i`, `K` = fixed price, `DF(T_i)` = discount factor to that date.

**Par swap rate** = the fixed price `K` that makes the swap's total PV = 0 at inception:
```
K* = Σ(F_i × Qty_i × DF_i) / Σ(Qty_i × DF_i)
```
This is the quantity-weighted, discounted average of the forward curve — the "fair" fixed price. Comparing a desk's contracted fixed price to `K*` tells you immediately who got the better deal.

### Forward curve sources

| Source | When used |
|---|---|
| **Cost-of-carry model** `F = S × exp((r+u−y)×T)` | Extrapolation / short tenors with no listed futures |
| **Futures settlement prices** | Directly observable on CME/ICE — preferred where liquid |
| **OTC broker quotes (Platts, Argus)** | Physical commodity forward markets |

In `commodity_swap.py`, users can supply either a `futures_curve` array (market) or fall back to the cost-of-carry model — exactly replicating real desk practice.

---

## 4. Commodity Futures & the Cost-of-Carry Model

### Futures vs forwards

| Feature | Futures | Forwards |
|---|---|---|
| Traded | Exchange (CME, ICE) | OTC bilateral |
| Margining | Daily variation margin | Settlement at maturity |
| Credit risk | Clearinghouse (near zero) | Counterparty risk |
| Standardisation | Fixed contract size & expiry | Fully customisable |
| Price transparency | Public | Negotiated |

### Cost-of-carry pricing

For a storable commodity with no convenience yield:
```
F = S × exp((r + u) × T)
```
For commodities with a convenience yield `y` (the value of holding physical inventory — avoids stockouts):
```
F = S × exp((r + u − y) × T)
```

**Intuition for convenience yield:**  
When storage is tight (e.g. natural gas in winter, oil during a supply disruption), holders of physical inventory command a premium for having the stuff *now*. This drives spot > futures (backwardation). When storage is plentiful, futures > spot (contango).

**Key terms:**
- **Backwardation**: futures price < spot. Typical for tight-supply commodities (oil, base metals).
- **Contango**: futures price > spot. Typical for over-supplied commodities (natural gas in summer).
- **Roll yield**: P&L from rolling a futures position forward as the near contract approaches expiry. Positive in backwardation, negative in contango.

### Daily variation margin

Futures positions are settled daily by the clearinghouse (CME, ICE). If your position loses value, you receive a **variation margin call** (must post cash by next morning). This makes futures essentially riskless from a credit perspective, but creates daily cash-flow volatility. `futures.py` simulates this via `daily_pnl_series()`.

---

## 5. Monte Carlo Simulation — GBM & Schwartz Model

### Geometric Brownian Motion (GBM) — for FX rates

```
dS = μ × S × dt + σ × S × dW
```
Exact discretisation (Itô's formula):
```
S(t+dt) = S(t) × exp((μ − σ²/2) × dt + σ × √dt × Z)
```
where Z ~ N(0,1). Used for FX rates because:
- Ensures prices remain positive.
- Log-returns are normally distributed — matches FX market convention.
- Widely used in regulatory market risk models (Basel FRTB internal model approach).

**Note on drift:** Under the **risk-neutral measure** (pricing measure), drift = r_domestic − r_foreign (CIP). Under the **real-world measure** (for VaR / risk management), we use historical drift. This project uses drift = 0 for VaR (conservative, no directional bias assumed).

### Schwartz (1997) one-factor mean-reverting model — for commodities

```
d(ln S) = κ × (θ − ln S) × dt + σ × dW
```
- `κ` = speed of mean reversion (e.g. 1.2 for WTI = price reverts to long-run level in ~10 months).
- `θ` = long-run log-price level (the equilibrium driven by supply/demand/storage).
- `σ` = volatility.

**Why mean-reverting for commodities?**  
Unlike equities (random walk), commodity prices are anchored by the **economics of production and storage**. If oil spikes to $150, producers ramp up supply and consumers cut demand, pulling the price back. GBM would allow oil to drift to $5,000 or to zero — which is inconsistent with long-run supply economics. Mean-reversion captures this anchoring.

### Correlated simulation via Cholesky decomposition

Assets move together (oil price and USD/INR have historically correlated ~0.25 due to commodity/EM-FX linkages). To simulate correlated random walks:

1. Build the correlation matrix Σ.
2. Cholesky-decompose: Σ = L × Lᵀ.
3. Draw independent standard normals Z ~ N(0, I).
4. Correlated draws: Z_corr = Z × Lᵀ.

Each asset's stochastic increment then uses its own column of Z_corr. This is the standard industry method — used in JP Morgan's RiskMetrics framework, Basel internal model approaches, and CCAR stress-testing engines.

---

## 6. Value at Risk (VaR) & Expected Shortfall

### Definition

**VaR(α, T)** = the loss that will **not** be exceeded with probability α over holding period T.  
Convention: VaR is quoted as a **positive number** representing a potential loss.

*"1-day 99% VaR = $3.76M"* → "We expect to lose more than $3.76M on fewer than 1 day in 100."

### Three methodologies — side-by-side

| Method | How it works | Pros | Cons |
|---|---|---|---|
| **Parametric (Delta-Normal)** | Assumes portfolio P&L is normally distributed; VaR = z × σ × portfolio_value | Fast, transparent, easy to explain | Understates tail risk (commodities are fat-tailed, not normal); ignores non-linearity |
| **Historical Simulation** | Reprice portfolio under each historical day's joint market moves; empirical percentile | No distributional assumption; captures real correlations and fat tails | Limited by available history; worst case = largest historical loss, not a forward view |
| **Monte Carlo** | Simulate thousands of scenarios from a stochastic model; empirical percentile | Most flexible; captures fat tails, non-linearity, any instrument payoff | Model risk (results depend on model assumptions); computationally intensive |

This project uses **Monte Carlo as the primary methodology** and shows all three for comparison — which is exactly what a risk committee would want to see (convergence between methods validates the model).

### Expected Shortfall (ES) / CVaR

**ES = average loss, given that we are in the worst (1-α)% of outcomes.**

```
ES = E[Loss | Loss > VaR]
```

**Why ES over VaR?**
- VaR tells you where the tail starts but nothing about its shape.
- Two portfolios can have identical VaR but vastly different ES (one has a thin tail, the other has a catastrophic tail).
- Basel III FRTB (2019) mandates ES at 97.5% confidence instead of VaR at 99% — regulators explicitly moved to ES after the 2008 crisis revealed VaR's blindness to tail shape.

### VaR backtesting

After computing daily VaR, compare it to **realised daily P&L**. An "exception" = realised loss exceeded VaR. Basel III requires:

| Exceptions in 250 days | Traffic Light | Consequence |
|---|---|---|
| 0–4 | **Green** | No action |
| 5–9 | **Yellow** | Supervisory notification, possible multiplier increase |
| ≥10 | **Red** | Model invalidated; capital add-on or model withdrawal |

The VBA macro `HighlightVaRBreaches()` implements this backtesting check.

### Scaling from 1-day to N-day VaR

Regulatory convention: **square-root-of-time rule**: `VaR(N-day) = VaR(1-day) × √N`.

Caveats (important for interviews):
- Strictly valid only for i.i.d. (independent, identically distributed) daily returns.
- Understates risk when returns are autocorrelated (momentum) or when there is a jump component.
- Overstates risk for mean-reverting assets (like commodities under the Schwartz model) because mean reversion attenuates long-horizon variance.

---

## 7. Stress Testing & Scenario Analysis

### Why stress testing?

VaR answers *"What can we lose on a typical bad day?"*  
Stress testing answers *"What can we lose in a specific extreme but plausible scenario?"*

VaR is backward-looking (based on historical or modelled distributions). Stress tests are **forward-looking narratives** calibrated to real events.

### Three scenario families in this project

#### 1. Supply Disruption (commodity shock)
**Real-world precedents:**
- 1973 OPEC oil embargo: crude +300% in months.
- 2005 Hurricane Katrina: Henry Hub natural gas +60% in 2 weeks.
- 2022 Russia-Ukraine war: European TTF gas +500% from pre-war levels.
- 2024 Middle East escalation: Brent crude +15% in days.

**What the model does:** Shifts all commodity spot prices up by 25% simultaneously, and notes that implied volatility typically doubles in supply-shock events (volatility clustering). For a **pay-fixed** commodity swap, a supply shock is a **gain** (floating rate spikes above fixed). For a desk with net short commodity exposure, it's a loss.

#### 2. Interest-Rate Shock (+200 bps parallel shift)
**Real-world precedents:**
- 2022 Fed hiking cycle: fastest rate rise since 1980; 500bps in 15 months.
- 1994 bond market crash: US 10Y yield rose 250bps in 12 months.
- 1994–2022 average CCAR "severely adverse" interest rate shock: +200–300 bps.

**What the model does:** Calls `DiscountCurve.shift(200)` on every curve, then re-discounts all DCF cashflows. The P&L impact is the **DV01 × 200 bps**. For a receive-fixed swap (floating rate leg benefits from higher rates), it's a gain; for pay-fixed, it's a loss.

#### 3. Counterparty Default
**Real-world precedents:**
- Lehman Brothers (2008): $600bn in OTC derivatives exposure at default.
- Archegos (2021): $20bn in total return swaps; banks lost $10bn.
- Amaranth Advisors (2006): $6.5bn natural gas futures losses.

**The LGD calculation:**
```
Loss Given Default = max(MTM_exposure, 0) × (1 − Recovery_Rate)
```
Only **positive MTM exposures** create a credit loss on counterparty default (if we owe them money, we still owe it to the insolvency estate — so it's not a loss from default, legally). Recovery rate of 40% is a standard unsecured-creditor assumption (varies: senior secured ~70%, subordinated ~20%).

**CVA (Credit Valuation Adjustment):**
```
CVA ≈ PD × (1 − R) × EPE
```
where EPE = Expected Positive Exposure. In practice, this is integrated over the trade's life (time-varying PD, time-varying EPE). This project implements the single-period approximation; a full CVA engine would require a term-structure of credit default swap (CDS) spreads.

---

## 8. Counterparty Credit Risk & CVA

### Bilateral vs unilateral CVA

- **Unilateral CVA**: only accounts for the risk that *they* default (you are risk-free). Simpler to compute; used in this project.
- **Bilateral CVA (or "CVA − DVA")**: also accounts for the risk that *you* default (your DVA = Debt Valuation Adjustment = your counterparty's CVA on the trade). Most dealers compute bilateral CVA; regulators require it under Basel III.

### Wrong-way risk (WWR)

A situation where the counterparty's probability of default is **positively correlated** with your exposure. Classic examples:
- An oil producer (counterparty) has sold you a pay-fixed crude oil swap. If crude prices crash, the swap gains value for you (your exposure increases) exactly when the oil producer's revenues collapse (higher PD). Classic commodity wrong-way risk.
- A bank (counterparty) has sold you a CDS on a corporate issuer that the bank also has large exposure to. If the issuer defaults, both your exposure (CDS pays out) and the bank's PD (from credit losses) spike.

WWR requires simulation of joint default-and-exposure scenarios — not captured in the simple CVA formula above; noted here so you can raise it in interviews.

### ISDA Master Agreement and netting

In practice, counterparty exposure is calculated on a **netting set** (all trades under a single ISDA Master Agreement are netted; you compute max(Σ MTM_i, 0) rather than Σ max(MTM_i, 0)). This dramatically reduces gross exposure and is legally enforceable in most jurisdictions. This project's `counterparty_default_loss` function shows the conceptual framework; a production system would implement full netting-set aggregation.

---

## 9. Regulatory Framework

### Basel III / FRTB (Fundamental Review of the Trading Book)

The Basel Committee on Banking Supervision's revised market-risk capital framework (effective January 2023 in most jurisdictions).

Key changes from Basel II.5:
- **VaR → Expected Shortfall:** Internal models now use ES at 97.5% (10-day), not VaR at 99% (10-day). Reduces pro-cyclicality (VaR drops during calm markets, ES retains memory of tail events).
- **Liquidity Horizons:** Different risk factors have different assumed liquidity horizons (1-day for liquid FX, 20 days for less-liquid commodity basis, etc.). VaR is scaled per factor, not uniformly.
- **Standardised Approach (SA) as a floor:** Even if a bank uses internal models, capital cannot fall below 72.5% of the SA result.
- **Profit & Loss Attribution (PLA):** The internal model's daily P&L must align closely with the risk model's P&L. Poor PLA → mandatory fall-back to SA.
- **Non-modellable risk factors (NMRFs):** Risk factors with insufficient price observations must receive a conservative stress capital charge.

### CCAR / DFAST (US Stress Testing)

The Federal Reserve's annual stress tests for large US banks:
- **CCAR** (Comprehensive Capital Analysis and Review): assesses whether banks can survive a "severely adverse" macroeconomic scenario (e.g. unemployment to 10%, equity -55%, housing -25%, commodity prices halved).
- **DFAST** (Dodd-Frank Act Stress Tests): similar framework, required for banks with $100bn+ assets.
- Commodity trading desks must show their P&L under CCAR-mandated commodity price scenarios (typically crude oil -60% from peak for the adverse scenario).

### EMIR / Dodd-Frank OTC Derivatives Reporting

Post-2008, all OTC derivatives trades must be reported to a **trade repository** (in EU: ESMA under EMIR; in US: CFTC under Dodd-Frank) within T+1. Required data includes:
- Counterparty LEIs (Legal Entity Identifiers).
- Product classification (ISDA taxonomy: IRS, CDS, FX, commodity, equity).
- Notional, maturity, price/rate.
- Collateral and netting arrangements.

Standardised OTC derivatives must also be **centrally cleared** (CCP-cleared) where eligible — dramatically reducing bilateral counterparty risk in the financial system.

### IFRS 9 / ASC 815 — Hedge Accounting

Corporates using commodity or FX derivatives for hedging (not trading) can elect **hedge accounting** treatment, which avoids the earnings volatility from marking derivatives to market each quarter. Requires formal hedge documentation, prospective effectiveness testing, and periodic retrospective testing. Relevant for corporate treasury (not trading desks, but good to know).

---

## 10. Common Interview Questions & Answers

**Q: What's the difference between a futures contract and a forward?**  
A: Both lock in a future price, but futures are exchange-traded, standardised, and margined daily (variation margin eliminates credit risk); forwards are OTC, customisable, and settle at maturity, creating counterparty credit risk. Pricing is theoretically the same (cost-of-carry), with a small "convexity adjustment" for futures when interest-rate correlation matters.

**Q: Why does the commodity swap's pay-fixed party gain when spot prices rise?**  
A: They receive the floating (market) price and pay the fixed price. When spot rises, the forward curve lifts, so expected future floating cash flows are higher than the fixed price they're paying — net positive. It's economically like being long the commodity.

**Q: Walk me through VaR calculation step by step.**  
A: (1) Identify all market risk factors (spot FX rates, commodity forward curves, interest rates). (2) Simulate or collect the joint distribution of their daily moves (via Monte Carlo, historical, or normal assumption). (3) Reprice the entire portfolio under each scenario. (4) Compute the empirical percentile of the resulting P&L distribution (e.g. 1st percentile for 99% VaR). (5) Report the loss at that percentile.

**Q: Why is Expected Shortfall preferred to VaR under FRTB?**  
A: VaR tells you where the tail starts but ignores how bad the tail is. Two portfolios with identical 99% VaR could have very different extreme losses — ES captures the average severity of tail losses. ES is also **coherent** (it satisfies all four axioms of a good risk measure: monotonicity, sub-additivity, positive homogeneity, translation invariance). VaR violates sub-additivity (a diversified portfolio can have higher VaR than the sum of its parts in some cases), which is theoretically problematic.

**Q: What is convenience yield and when is a commodity in backwardation?**  
A: Convenience yield is the implicit benefit of holding physical inventory — it lets you avoid a stockout and take advantage of local supply disruptions. When convenience yield (y) > cost of carry (r + u), the forward price < spot, which is backwardation. This typically happens when inventories are very low (tight physical market). Contango (fwd > spot) occurs when storage is plentiful.

**Q: What is wrong-way risk in CVA?**  
A: When the counterparty's default probability is positively correlated with your exposure to them. Classic example: an oil producer has sold you a pay-fixed oil swap. If oil crashes, the swap is worth more to you (higher exposure) precisely when the oil producer's business is stressed (higher PD). You cannot compute CVA accurately without modelling this joint scenario — simple unilateral CVA = PD × (1-R) × EE underestimates the true risk.

**Q: What is the Cholesky decomposition used for in Monte Carlo?**  
A: To simulate correlated random variables. If we want variables X₁, X₂ with correlation ρ, we Cholesky-decompose the correlation matrix Σ = LL', generate independent standard normals Z₁, Z₂, and compute correlated draws via [X₁, X₂] = [Z₁, Z₂] × L'. This ensures the simulated variables have exactly the target correlation structure.

**Q: If you had to explain a commodity swap PV to a CFO in 30 seconds, what would you say?**  
A: "We agreed to pay $76/barrel for WTI crude and receive the market price each quarter for the next year. The current forward curve says WTI will average $79/barrel over that period, so we're effectively owed $3/barrel × our notional quantity for each remaining settlement — discounted back to today at current interest rates, that's the PV."
