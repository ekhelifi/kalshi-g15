# Derivatives, Sensitivities & Market Relationships: Study Guide

Oct 21, 2026 · @Emir

## 0. The whole topic in 2 minutes

A binary (event) contract pays $1 if something happens and $0 if not, so its price is the market's probability of that event. Every "Greek" is just a question about how that probability moves, and every "no-arbitrage constraint" is just a rule probabilities must obey.

**How to use this doc:** read top to bottom once (about 15 minutes). Later, jump by section number. Section 8 is a one-page formula sheet.

| # | Idea | One-line version |
| --- | --- | --- |
| 1 | Payoff + settlement | Write down exactly what pays, when, and from which price source. Everything else depends on this. |
| 2 | Price = probability | Binary price ≈ risk-neutral P(event), discounted. Under Black-Scholes: price = e^(−rT)·N(d2). |
| 3 | Delta | How much the probability moves per $1 move in the underlying. Peaks at the strike, explodes as expiry nears. |
| 3 | Gamma | How fast delta changes. Flips sign at the strike: positive below, negative above (for a "Yes above K" contract). |
| 3 | Vega | Effect of more uncertainty. Pulls price toward 50¢: helps out-of-the-money, hurts in-the-money. |
| 3 | Theta | Effect of time passing. Pushes price toward 0 or 1, whichever side it is already on. |
| 4 | Constraints | Yes + No = $1. Mutually exclusive outcomes sum to $1. "Above lower strike" ≥ "above higher strike". Range = difference of two thresholds. |
| 5 | Reality check | Real markets have fat tails, jumps, fees, spreads, longshot bias, and violations of constraints that persist when they are cheaper than costs to fix. |

**The single mental model:** a short-dated binary is a probability that sits on a cliff at the strike. Far from the cliff, nothing matters. On the cliff, every Greek is huge, and it gets steeper every minute.

## 1. Payoffs and settlement rules

The brief requires you to state these explicitly, because the payoff decides the math and the settlement rule decides what "the underlying" actually is.

### 1.1 Payoff types

| Contract | Payoff at expiry T (S\_T = settlement price, K = strike) | Shape |
| --- | --- | --- |
| Vanilla call | max(S\_T − K, 0) | Hockey stick |
| Vanilla put | max(K − S\_T, 0) | Hockey stick |
| Binary call (cash-or-nothing, "Yes above K") | $1 if S\_T > K, else $0 | Step at K |
| Binary put ("Yes below K") | $1 if S\_T < K, else $0 | Step at K |
| Range / bucket ("between K1 and K2") | $1 if K1 ≤ S\_T < K2, else $0 | Box |
| Event contract (election, Fed decision) | $1 if event resolves Yes, else $0 | No continuous underlying |

Key link: a binary call is the limit of a tight call spread. Buy a call at K, sell a call at K + ε, scale by 1/ε. That spread pays $0 below K, $1 above K + ε. This is why binary price = minus the slope of the call price curve with respect to strike (Section 4).

### 1.2 Settlement rules: what you must state

1. **Payout:** $1 per contract (Kalshi quotes in cents, 1¢ to 99¢).
2. **Reference price:** which index or source.
3. **Observation window:** a single print, or an average.
4. **Expiry time and time zone.**
5. **Tie / edge rules:** is K exactly "above" or not; ranges like 55,000.00 to 59,999.99.
6. **Revisions and disputes:** what happens if the source is corrected later.
7. **Fees:** they shift every arbitrage bound (Section 4.4).

### 1.3 Worked example: Kalshi BTC contracts

- Most Kalshi crypto price markets settle on a CF Benchmarks index, e.g. the CF Bitcoin Real-Time Index (BRTI), which aggregates several exchanges instead of one ([Kalshi help](https://help.kalshi.com/en/articles/13823838-market-rules)).
- The expiration value is a simple average of that index over the 60 seconds before the stated time.
- Real terms read like: resolves Yes if the 60-second BRTI average before 12 AM EST on Jan 1, 2027 is between 55000.00 and 59999.99 ([contract listing](https://simplefunctions.dev/markets/btc-price-on-jan-1-2027-kalshi-kxbtcy-27jan0100-b57500)).
- Horizons include 15-minute, hourly, daily, and longer contracts.

**Why the 60-second average matters for the math:** the payoff depends on an average, not a single print, so it is technically an Asian-style binary. Averaging over a window of length w removes some noise: the variance of the average is about σ²·w/3 instead of σ²·w for the final stretch. For a 1-hour contract this barely matters. For the last 2 minutes before expiry it matters a lot: once the window starts, part of the outcome is already locked in, and delta falls faster than a plain Black-Scholes binary predicts.

**Polymarket (contrast):** event contracts resolve through an oracle process with a dispute period, so "settlement risk" includes the chance of a contested resolution. Check each market's rules page before modelling it.

## 2. Pricing a binary: price = probability

Under no-arbitrage, a $1 binary costs the discounted risk-neutral probability of the event. For contracts lasting minutes or hours, discounting is negligible, so price ≈ probability.

### 2.1 Why price = probability (no model needed)

1. Any claim's price = discounted expected payoff under the risk-neutral measure Q.
2. A binary's payoff is 1 or 0, so its expected payoff is Q(event).
3. Therefore price = e^(−rT)·Q(event).

```latex
V_{\text{binary}} = e^{-rT}\,\mathbb{E}^{Q}\big[\mathbf{1}\{S_T > K\}\big] = e^{-rT}\,Q(S_T > K)
```

**Follow-up you will get:** "Is that the real-world probability?" No. Q is the probability that makes prices consistent; it bakes in risk premia. In prediction markets people often read prices as real-world probabilities, which is only approximately true (Section 5).

### 2.2 Black-Scholes binary formula (needs a model)

Assume the underlying follows geometric Brownian motion with constant volatility σ, risk-free rate r, no jumps, continuous trading.

```latex
d_1 = \frac{\ln(S/K) + (r + \tfrac{1}{2}\sigma^2)T}{\sigma\sqrt{T}}, \qquad d_2 = d_1 - \sigma\sqrt{T}
```

```latex
C_{\text{bin}} = e^{-rT} N(d_2), \qquad P_{\text{bin}} = e^{-rT} N(-d_2), \qquad C_{\text{bin}} + P_{\text{bin}} = e^{-rT}
```

Read d2 as "how many standard deviations the spot is above the strike, adjusted for drift." N(d2) converts that to a probability.

### 2.3 The one quantity that controls everything: σ√T

σ√T is the expected size of the move between now and expiry, in log terms. Units: σ is annual, so T must be in years.

| Horizon | T (years) | σ√T at σ = 50% | 1-sd move on $100,000 BTC |
| --- | --- | --- | --- |
| 1 day | 1/365 | 2.6% | about $2,600 |
| 1 hour | 1/8760 | 0.53% | about $530 |
| 15 minutes | 1/35040 | 0.27% | about $270 |
| 5 minutes | 1/105120 | 0.15% | about $150 |

Short-dated means small σ√T, which means the distance (S − K) is measured against a tiny yardstick. A $500 gap is nearly nothing for a daily contract and almost certain for a 5-minute one.

**Crypto note:** BTC trades 24/7, so use calendar time (8,760 hours a year). Equities use trading time (about 252 days).

## 3. The Greeks for short-dated binaries

Near expiry, a binary's Greeks concentrate at the strike and grow like 1/√T (delta) or 1/T (gamma, theta), while staying near zero everywhere else. Each Greek is a derivative of N(d2), so all of them share the factor φ(d2), the normal bell curve, which is why they all peak near the strike.

&#91;embedded content: computed for this doc · Black-Scholes binary, K = $100,500, σ = 50%, r = 0\]

The slope of each curve is delta, its bend is gamma, and the gap between curves is what time (theta) and volatility (vega) do. At 15 minutes, a $250 move takes the price from 50¢ to 82¢.

### 3.1 Formulas (binary call, $1 payout, r ≈ 0)

```latex
\Delta = \frac{\partial V}{\partial S} = \frac{\varphi(d_2)}{S\sigma\sqrt{T}}
```

```latex
\Gamma = \frac{\partial^2 V}{\partial S^2} = -\frac{\varphi(d_2)\,d_1}{S^2\sigma^2 T}
```

```latex
\mathcal{V} = \frac{\partial V}{\partial \sigma} = -\frac{\varphi(d_2)\,d_1}{\sigma}
```

```latex
\Theta = \frac{\partial V}{\partial t} = +\frac{\varphi(d_2)\,d_1}{2T} \quad (\text{change as clock time passes})
```

φ is the standard normal density. Binary put Greeks are the same with opposite sign (because call + put = 1).

### 3.2 What each Greek means and how it behaves

| Greek | Plain meaning | Sign for "Yes above K" | Short-dated behaviour |
| --- | --- | --- | --- |
| Delta | ¢ gained per $1 rise in BTC | Always positive | Bell-shaped, peak at K. Peak height ∝ 1/√T, width ∝ √T: taller and thinner as expiry nears. |
| Gamma | Change in delta per $1 rise | + below K, − above K, 0 at K | Two spikes either side of K, size ∝ 1/T. Makes hedging unstable. |
| Vega | ¢ gained per +1 vol point | + below K (OTM), − above K (ITM) | More uncertainty pulls price toward 50¢. Near expiry vega shrinks because σ√T is tiny anyway. |
| Theta | ¢ gained per minute that passes, nothing else changing | − below K, + above K | Time pushes price toward 0 or 1. Grows ∝ 1/T near K. The mirror image of gamma. |

**Key contrast with vanilla options:** vanilla calls always have positive gamma and vega and (for buyers) negative theta. Binaries do not: the sign flips at the strike. A binary is a *spread* of vanillas, so it inherits a difference of Greeks, not a sum.

**Gamma-theta link (the deepest idea here):** in Black-Scholes, Θ + ½σ²S²Γ = 0 when r = 0. Time decay pays for convexity. Where gamma is positive (OTM binary), theta is negative, and vice versa. If you know one, you know the other.

### 3.3 Worked example: BTC "Yes above $100,500", σ = 50%, 1 hour to expiry

| BTC spot | Price | Delta (¢ per +$100) | Gamma (¢ of delta per +$100) | Vega (¢ per +1 vol pt) | Theta (¢ per minute) |
| --- | --- | --- | --- | --- | --- |
| $99,000 | 0.2¢ | 0.1 | +0.08 | +0.04 | −0.02 |
| $100,000 | 17.5¢ | 4.8 | +0.84 | +0.48 | −0.20 |
| $100,500 (at strike) | 49.9¢ | 7.4 | ≈ 0 | ≈ 0 | ≈ 0 |
| $101,000 | 82.3¢ | 4.8 | −0.83 | −0.48 | +0.20 |
| $102,000 | 99.7¢ | 0.2 | −0.08 | −0.05 | +0.02 |

Same contract, at-the-money delta by horizon: 1.5¢ per $100 at 24 hours, 7.4¢ at 1 hour, 14.9¢ at 15 minutes, 25.7¢ at 5 minutes. Quartering the time doubles delta, as 1/√T predicts.

### 3.4 Short-dated effects the textbook formula misses

- **Pin risk:** at the strike in the final minutes, a $50 tick can swing the price 30¢ to 50¢. Delta-hedging becomes impossible in practice.
- **Settlement averaging (Section 1.3):** inside the final 60 seconds, part of the average is already fixed, so effective σ√T falls faster than clock time.
- **Discreteness:** prices move in 1¢ ticks, so tiny Greeks below 1¢ are invisible in quotes.
- **Jumps:** a news shock moves BTC more than σ√T implies, so far-from-strike contracts are underpriced by the formula (Section 5).

## 4. No-arbitrage constraints among related contracts

If prices are probabilities, they must obey probability laws; any violation larger than trading costs is a riskless profit (a "Dutch book"). This holds without any model, which makes these the most robust results in the topic.

### 4.1 The rules (p(·) = price of a $1 binary, ignoring discounting)

| # | Relationship | Constraint | Arbitrage if violated |
| --- | --- | --- | --- |
| C1 | Bounds | 0 ≤ p(A) ≤ 1 | Trivial |
| C2 | Complement (Yes / No) | p(A) + p(not A) = 1 | Sum < 1: buy both, collect $1. Sum > 1: sell both. |
| C3 | Mutually exclusive and exhaustive (buckets, candidates) | Σ p(A\_i) = 1 | Sum < 1: buy every bucket. Sum > 1: sell every bucket (or buy every No). |
| C4 | Mutually exclusive, not exhaustive | Σ p(A\_i) ≤ 1 | Sell the set |
| C5 | Nested / implication (A ⊂ B) | p(A) ≤ p(B) | Buy B, sell A: you never lose, sometimes win $1 |
| C6 | Strike monotonicity (K1 < K2) | p(S > K1) ≥ p(S > K2) | Special case of C5 |
| C7 | Range = difference | p(K1 ≤ S < K2) = p(S > K1) − p(S > K2) | Replicate the range with two thresholds |
| C8 | Time nesting ("by date" contracts) | p(happens by June) ≤ p(happens by December) | Special case of C5 |
| C9 | Union and intersection (Fréchet bounds) | max(0, p(A) + p(B) − 1) ≤ p(A and B) ≤ min(p(A), p(B)) | Joint contract mispriced vs its parts |
| C10 | Inclusion-exclusion | p(A or B) = p(A) + p(B) − p(A and B) | Combinatorial arbitrage across markets |
| C11 | Cross-instrument (options link) | Binary price ≈ −∂C/∂K ≈ \[C(K − h) − C(K + h)\] / 2h | Compare Kalshi binaries to Deribit BTC call spreads |
| C12 | Implied density non-negative | Buckets must be ≥ 0, so threshold prices fall as K rises (no "upward bumps") | Butterfly arbitrage |

### 4.2 Two examples to say out loud

**Nested strikes:** "BTC > $100k" trades at 60¢ and "BTC > $101k" at 63¢. Violates C6. Buy the $100k Yes, sell the $101k Yes (that is, buy its No at 37¢). Cost: 60 + 37 = 97¢. Outcomes: below $100k pays 0 + 100 = 100¢; between pays 100 + 100 = 200¢; above $101k pays 100 + 0 = 100¢. Minimum 100¢ for 97¢ outlay, before fees.

**Buckets:** five mutually exclusive BTC ranges cover all outcomes and trade at 18 + 25 + 30 + 17 + 6 = 96¢. Buy all five for 96¢; exactly one pays 100¢.

### 4.3 The deep result: prices of thresholds trace out a probability distribution

The set of "above K" prices across strikes is a survival function. Its negative slope is the market's implied probability density (Breeden-Litzenberger idea). Bucket prices are the histogram of that density. So a strip of Kalshi BTC contracts is the market's full forecast distribution, and every constraint above is a statement that this distribution must be a valid distribution.

### 4.4 Why violations persist (anticipate this question)

- **Fees and spreads:** you pay the ask on each leg; an apparent 4¢ edge across 5 legs with 1¢ spreads plus fees can be zero.
- **Depth:** the mispriced price may only exist for 10 contracts.
- **Execution risk:** legs fill at different times; prices move between fills.
- **Capital lockup:** money tied up until expiry earns nothing; long-dated arbitrage has a time cost.
- **Settlement mismatch:** two "identical" contracts on different venues may use different sources or windows (C11 is only approximate for that reason).
- **Resolution risk:** for event markets, the "exhaustive" set may have an edge case (a tie, a cancelled event) that pays nobody.

So the honest statement is: the no-arbitrage *band* is the constraint ± total costs, not the exact equality.

## 5. Theory vs empirical evidence

The constraints in Section 4 are theory that needs almost no assumptions; the Greeks in Section 3 rest on Black-Scholes assumptions that fail in measurable ways, and real prediction-market prices are biased, especially at the extremes. The brief asks you to keep these two apart, so label every claim as one or the other.

### 5.1 Assumption-by-assumption check

| Theoretical assumption | Used where | Empirical reality | Effect on binary pricing |
| --- | --- | --- | --- |
| Log-normal returns, constant σ | Black-Scholes formula, Greeks | BTC returns have fat tails and volatility clustering; option markets show a volatility smile | Formula underprices far OTM binaries (cheap "longshots" are actually likelier than the model says) and gets ITM prices slightly too high |
| No jumps | Delta, hedging | Macro news, liquidations and exchange events cause jumps | Delta-hedging fails exactly when it matters |
| Continuous, costless trading | Replication, all Greeks | Spreads, fees, 1¢ ticks, thin books | Greeks are a guide, not a P&L you can lock in |
| Price = probability | Reading prices as forecasts | Favourite-longshot bias (5.2) | Cheap contracts are overpriced, expensive ones slightly underpriced |
| Arbitrage is eliminated | Section 4 constraints | Violations exist and get exploited (5.3) | Constraints hold within a cost band, not exactly |
| Single settlement price | Payoff definition | 60-second average, index methodology, revisions | Small model error, large near expiry |

### 5.2 Evidence: favourite-longshot bias on Kalshi

Whelan and coauthors studied over 300,000 Kalshi contracts ([VoxEU summary](https://cepr.org/voxeu/columns/economics-kalshi-prediction-market); [working paper](https://www.karlwhelan.com/Papers/Kalshi.pdf)).

- Prices broadly track outcomes (a 50¢ contract wins about half the time), and accuracy improves near expiry.
- Cheap contracts win less often than priced: a 10¢ contract wins under 10% of the time. Expensive ones win slightly more: a 95¢ contract wins about 98%.
- Takers lose far more than makers: about 32% on average versus about 10%.
- Their explanation: optimistic takers who accept the best available offer, plus overweighting of small probabilities. The authors warn prices should not be read as unbiased probabilities.

This is the same bias documented for decades in horse-race betting and earlier prediction markets (Wolfers and Zitzewitz; Snowberg and Wolfers).

### 5.3 Evidence: arbitrage on Polymarket

Saguillo et al. used on-chain order-book data to classify two types of arbitrage: rebalancing within one market (C2, C3 violations) and combinatorial across related markets (C5, C9, C10). They estimate about $40 million of realized profit ([arXiv 2508.03474](https://arxiv.org/abs/2508.03474v1)). Takeaway: the constraints are real, violations are real, and someone is paid to close them.

### 5.4 Reconciling the two stories (a strong answer to give)

Fat tails say the model *underprices* longshots. Favourite-longshot bias says markets *overprice* longshots. Both can be true: the true probability of a far-OTM outcome is above Black-Scholes but below the market price. So the best empirical test is not "market vs model" but "market vs realised frequency", which is exactly the calibration test you can run on Kalshi history (Section 7, Project 4).

## 6. Anticipated follow-up questions

**Q1. Why is a binary's delta at the strike so much bigger than a vanilla call's?** A vanilla call's delta is at most 1 (one dollar per dollar). A binary's delta is the density of the outcome at K: the whole $1 payout depends on crossing one point, so near expiry almost all the probability mass sits near K. As T → 0, at-the-money delta → ∞.

**Q2. What happens to a binary's Greeks exactly at expiry?** The price becomes a step function (0 or 1). Delta becomes a spike at K and zero elsewhere; gamma, theta, vega are undefined at K. That is the mathematical form of pin risk.

**Q3. Why does vega change sign?** More volatility spreads outcomes out. If you are below K, spreading helps you reach it (+). If above K, spreading risks falling back (−). At K it is exactly a coin flip, so vega ≈ 0.

**Q4. Why can theta be positive? I thought options always lose value over time.** That is true for buying vanillas. An in-the-money binary is already "winning"; each minute that passes without a big move makes winning more certain, so its price rises toward $1.

**Q5. Which volatility should I plug in?** Options: implied vol from Deribit BTC options of similar expiry (forward-looking, market-based), or realised vol from recent BRTI or exchange data (backward-looking). For 15-minute contracts, short-window realised vol (e.g. last hour, annualised) usually tracks better. Calibrating σ so the model matches Kalshi's own prices gives Kalshi's implied vol.

**Q6. Is the 60-second average material?** For hourly or longer contracts, rarely. In the last few minutes, yes: it lowers effective volatility, which shrinks vega and makes prices converge to 0 or 1 slightly earlier.

**Q7. Are the constraints "theoretical" or "empirical"?** The constraints are theory that needs only the payoff definitions (no distribution assumptions). Whether markets obey them is empirical (Section 5.3).

**Q8. Price = probability: risk-neutral or real?** Strictly risk-neutral. For tiny, short-lived, zero-sum contracts the risk premium is small, so people treat them as real probabilities, but measured biases (5.2) mean you should calibrate before trusting them.

**Q9. What about events with no underlying (elections, Fed decisions)?** There is no S, so no delta or gamma in the usual sense. Analogues: sensitivity to a related observable (polls, CME FedWatch-implied odds), and time decay as uncertainty resolves. The constraints in Section 4 apply fully.

**Q10. How would a market maker hedge a short binary?** Delta-hedge with BTC spot or perps, or hedge statically with a tight call spread on Deribit (C11). Static hedging is preferred near expiry because dynamic delta-hedging breaks down at the strike.

**Q11. How is a range bucket's Greek profile shaped?** It is the difference of two threshold binaries, so its Greeks are the difference of two bell-shaped curves: delta is positive near the lower edge and negative near the upper edge.

**Q12. Does interest rate matter?** Barely for short-dated contracts: e^(−rT) for 1 hour at 5% is 0.999994. It matters for multi-month contracts because capital is locked up (also an arbitrage cost).

## 7. Things to build

The strongest portfolio path is Projects 1 → 2 → 4: a pricer, a live constraint checker, then an empirical calibration study. Together they cover theory, market structure, and evidence, which is exactly what the brief asks to distinguish.

| # | Build | What it does | Concepts applied | Difficulty | Suggested stack |
| --- | --- | --- | --- | --- | --- |
| 1 | Binary Greeks explorer | Sliders for S, K, σ, T; plots price, delta, gamma, vega, theta curves; shows the cliff steepen as T shrinks | Sections 2, 3; σ√T scaling; gamma-theta link | Easy (1 weekend) | Python + NumPy/SciPy + Streamlit, or React + D3 |
| 2 | Kalshi constraint scanner | Pulls the live BTC strike/bucket ladder, checks C2 to C12, flags violations net of fees and spreads, shows executable size | Section 4, cost band | Medium | Python, Kalshi API, pandas, a dashboard |
| 3 | Implied distribution viewer | Turns a strip of threshold prices into an implied CDF and density; overlays the log-normal fit and Deribit-implied density | 4.3 Breeden-Litzenberger, C11, vol smile | Medium | Python, Kalshi + Deribit public APIs, Plotly |
| 4 | Calibration and longshot-bias study | Downloads settled contracts, bins by price, compares price vs realised win rate, splits by horizon and maker/taker | Section 5; theory vs evidence | Medium | Python, pandas, statsmodels; reliability diagrams, Brier score |
| 5 | Monte Carlo pricing engine | Simulates paths under GBM, jump-diffusion (Merton), and GARCH; prices binaries with the true 60-second averaging; compares to closed form | 1.3 Asian averaging, 5.1 fat tails | Medium-hard | Python (NumPy, Numba) or C++ |
| 6 | Market-making simulator | Agent-based order book: a market maker quotes a binary around model fair value, informed and noise takers trade, MM hedges with spot; measures P&L and inventory risk near expiry | Greeks as risk, pin risk, maker vs taker economics | Hard | Python or C++ event-driven engine |
| 7 | Cross-venue arbitrage backtester | Replicates Kalshi binaries with Deribit call spreads, logs gaps over time, simulates execution with fees and latency | C11, settlement mismatch, execution risk | Hard | Python, historical tick data, async data collectors |
| 8 | Combinatorial event checker | For election or multi-outcome markets, encodes logical relationships (A ⊂ B, exclusivity) as a linear program and finds the arbitrage-maximising bundle | C5, C9, C10; Polymarket evidence | Medium-hard | Python + PuLP or CVXPY |

### Build notes that save time

- **Start from the payoff spec.** Every project needs a small module: `Contract(type, strike(s), expiry, settlement_source, window, fee_model)`. Write it once, reuse everywhere.
- **Validate Project 1 against Monte Carlo (Project 5).** If closed-form and simulation disagree by more than noise, your d2 or units are wrong (most common bug: σ annual but T in hours).
- **Fees:** model them explicitly in Projects 2, 7, 8; a scanner that ignores fees mostly finds false positives.
- **Label outputs as "model" vs "market" vs "realised".** That one habit directly answers the brief's theory vs evidence requirement.
- **Data caution:** check each API's terms and rate limits before scraping history; never place real trades from an unvalidated scanner.

## 8. Formula sheet, glossary, sources

### 8.1 Formula sheet

| Quantity | Formula (binary call, $1, r ≈ 0) |
| --- | --- |
| d2 | \[ln(S/K) − ½σ²T\] / (σ√T) |
| d1 | d2 + σ√T |
| Price | N(d2) |
| Delta | φ(d2) / (Sσ√T) |
| Gamma | −φ(d2)·d1 / (S²σ²T) |
| Vega | −φ(d2)·d1 / σ |
| Theta (per unit clock time) | φ(d2)·d1 / (2T) |
| Gamma-theta identity | Θ + ½σ²S²Γ = 0 |
| Binary put | 1 − call; Greeks flip sign |
| Range bucket | p(> K1) − p(> K2) |
| From vanillas | Binary ≈ \[C(K − h) − C(K + h)\] / 2h |
| Variance of window average | ≈ σ²·w / 3 for window length w |

### 8.2 Glossary

| Term | Meaning |
| --- | --- |
| Risk-neutral measure (Q) | Probabilities under which prices = discounted expected payoffs |
| ATM / ITM / OTM | Spot at / past / short of the strike, from the Yes holder's view |
| Implied vol | σ that makes the model match a market price |
| Realised vol | σ measured from actual past returns |
| Dutch book | A set of bets that loses money in every outcome; its existence means prices break probability rules |
| Pin risk | Huge sensitivity when spot sits at the strike near expiry |
| Favourite-longshot bias | Low-priced outcomes win less often than their price implies |
| Maker / taker | Posts resting orders / hits existing orders |
| BRTI | CF Benchmarks' Bitcoin Real-Time Index, used to settle Kalshi BTC contracts |
| Asian option | Payoff depends on an average price over a window |

### 8.3 Sources

- [Kalshi Help: Crypto markets and market rules](https://help.kalshi.com/en/articles/13823838-market-rules)
- [Kalshi BTC Jan 1, 2027 range contract terms](https://simplefunctions.dev/markets/btc-price-on-jan-1-2027-kalshi-kxbtcy-27jan0100-b57500)
- [Bürgi, Deng, Whelan, "Makers and Takers: The Economics of the Kalshi Prediction Market" (VoxEU summary)](https://cepr.org/voxeu/columns/economics-kalshi-prediction-market) and [paper](https://www.karlwhelan.com/Papers/Kalshi.pdf)
- [Saguillo et al., "Unravelling the Probabilistic Forest: Arbitrage in Prediction Markets" (arXiv 2508.03474)](https://arxiv.org/abs/2508.03474v1)
- [Wolfers and Zitzewitz, "Prediction Markets in Theory and Practice"](https://ideas.repec.org/p/cpr/ceprdp/5578.html)
- Black-Scholes binary pricing and Greeks: standard results (e.g. Hull, *Options, Futures, and Other Derivatives*). Worked numbers in 3.3 computed for this doc with σ = 50%, K = $100,500.
