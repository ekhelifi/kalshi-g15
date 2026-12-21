# Plan: Gold 15-minute strategy (KXGOLD15M)

Deadline: Mon 2026-12-21, 23:59 ET. Status: data pulled and verified, training period charted (Dec 19, 23:55 ET). **The edge did not hold up in November (Dec 20). No contender qualified, so the final test stays closed**

## Summary

**Goal.** Find out, with a backtest that can be trusted, whether a simple rule beats Kalshi's gold 15-minute prices after fees, and ship that rule with a clear verdict.

**Approach.** Start with Kalshi's own prices: compare what contracts cost with how often they win. Then add a gold-price fair-value model if the free gold data passes a quality check. The full live recorder waits until after Monday.

**Done when**
1. One command rebuilds the whole result, from raw data to report.
2. The report shows net profit per contract after fees and spread, with a confidence interval, on a holdout period that was opened once.
3. Tests cover the fee formula, settlement (including ties), and the rule that no trade uses future information.
4. The report ends in one verdict: trade small, paper trade only, or no edge. "No edge" is a valid result to ship.
5. `LEARNINGS.md` is up to date.

**Out of scope until after Monday:** live orders, the recorder (M1 to M8 in the build spec), order-book data, resting-order (maker) strategies, trade-by-trade history, paid data, other series.

## What we have

| Item | State |
|---|---|
| Recorder build spec | Thorough, but describes a multi-week build. Not needed for a first backtest |
| Step 0 API check (Nov 16) | Done, and very useful. 10 of 11 questions answered |
| Recorder code | Empty package. No tests, no backtester |
| Saved data | Strikes and results for about 7,200 windows, Jul 31 to Nov 16. Candles for only one window |
| `Master.md` | Early ideas, including a train and test split |
| Version control | Almost everything is uncommitted, and it lives on a USB drive |

## What I checked tonight

| Finding | Why it matters |
|---|---|
| 1-minute bid/ask candles came back for all 6 windows sampled, Aug 4 to Dec 18 | The backtest is possible with free data |
| Dukascopy 1-minute gold files now download (Aug 4 and Nov 16 tested, about 15 s each). They failed in November | Unblocks the fair-value model. Quality is not yet checked |
| The API lists the series as `quadratic`, multiplier 1 | Takers pay 0.07 x P x (1 - P) per contract. By the API's naming, makers pay nothing |
| Historical cutoff moved from Sep 17 to Oct 24 | Older windows need the historical endpoint, one call per window: about 5,800 calls, 20 to 30 minutes |
| Historical candles name fields `close`, live ones `close_dollars` | The loader must handle both, or half the data silently goes missing |
| Aug to Sep: YES won 50.7% of 4,273 windows (standard error 0.8) | No visible up or down bias |
| Aug to Sep: a window matched the previous direction 51.0% of the time | No visible momentum. Below the roughly 52% to 53% needed at 50 cents |
| Aug to Sep: 15-minute moves average 25 bps in the 8 AM ET hour and 7 bps in the 5 PM hour | Hour of day predicts the **size** of moves. Use it for volatility, not direction |

I looked at outcomes only for August and September, so later periods are still clean for testing.

## Results so far (training period only)

**Data on the USB drive:** 9,495 listed windows, 9,232 usable, 139,070 minutes of prices and 121 days of gold. The 151 windows with no candles are dead listings with no strike and no volume.

**D3 is answered: use the gold feed.** It agrees with 97.8% of results. Typical error is 0.37 bps (median) and 0.91 bps (standard deviation), under the 1 bp limit.

**The lead to test (H1).** Once gold is at least 1.5 units of remaining volatility from the strike, buy the side it favours, at the first such minute, one trade per window.

| Check | Cents per contract after costs (95% interval) |
|---|---|
| Immediate fill | +1.22 (+0.69 to +1.75), 4,129 trades |
| Filled 60 seconds later | +0.92 (+0.32 to +1.52) |
| Gold price one minute old | +0.72 (+0.06 to +1.38) |
| Both of the above | +0.53 (-0.14 to +1.20) |
| By month, immediate fill | Aug +0.82, Sep +1.10, Oct +1.71 |

**Why to be careful**
- The 1.5 threshold was picked after seeing this data, so these numbers flatter it.
- The average price paid is about 95 cents: one loss cancels many wins. A 1 cent worse fill leaves about +0.2 cents, so it may fail that gate.
- It is below the 2 cent minimum in D6. Emir to decide whether D6 should be lower for high-priced contracts.
- The tuning period should give about 900 trades, which measures the edge only to about +/- 1.1 cents.

**Looked at and set aside:** direction by hour, momentum after big moves, Kalshi lagging gold, cheap contracts, mid-priced contracts. Variants examined so far: 12 price groups, 145 price-by-minute cells, 8 favourite price rules, 5 lead rules (each with fresh and minute-old gold), 5 model-edge groups, 24 hours, 5 momentum groups.

Charts: `data/reports/patterns.html`. Rebuild with `scripts/build_tables.py`, then `scripts/explore.py`.

### Last five minutes (Dec 20, training data only)

**Question:** volume surges near the close. Is there an edge there? **Answer: not for a taker. The better trade is earlier.**

- 55% of all volume trades in the last five minutes. In a random sample of 400 windows (712,000 trades), over half the contracts in the final minute trade at 2 cents or less, or 98 or more: the result is nearly settled.
- Aggressive buyers in that sample lost 0.69 cents per contract after fees (+/- 0.33). Before fees the loss was 0.18 (+/- 0.32), so the sellers' gain is not clearly above zero.
- Following or fading the last minute's move, and reacting to unusual volume, showed no profit after costs.

**H1 refined.** Same rule, but enter only with **more than 5 minutes left**:

| Check | Cents per contract after costs |
|---|---|
| Entry with more than 5 minutes left | +2.46 (+/- 0.91), 1,478 trades |
| Same, filled 60 seconds later | +2.24 (+/- 0.91) |
| Same, with gold one minute old | +2.41 (+/- 0.98) |
| Same, 1 cent worse fill | +1.52 (+/- 0.91) |
| By month | Aug +2.41, Sep +2.45, Oct +2.52 |
| Entry with 5 minutes or fewer left | +0.83 (+/- 0.51) |

It won 95.9% of the time at an average price of 93.0 cents. 47 of 65 trading days were profitable, and the best day supplied 6% of the profit. Nearby thresholds (1.25 to 2) also made money.

**Still unproven.** Both the 1.5 threshold and the 5 minute cutoff were picked after seeing this data. Tuning should give about 320 trades (roughly +/- 2 cents) and the holdout about 425 (+/- 1.7). Because the refined rule clears the 2 cent minimum in training, D6 no longer needs lowering.

**Added to the variants tried:** 8 price groups, 7 momentum groups, 5 volume groups (favourite and underdog), 24 threshold-by-cutoff combinations.

### Silver check (Dec 20, training data only)

The gold rule, unchanged, on Kalshi's silver 15-minute market: **+0.51 cents (+/- 1.36), 1,371 trades. It does not confirm the gold edge.** Filled late: +0.19. With a 1 cent worse fill: -0.43.

- Gold and silver move in the same minute (correlation 0.82). Neither leads at 1-minute resolution, so silver cannot time gold trades.
- Both rules fired in 881 windows, on the same side 99% of the time. Gold lost 31 of those, silver 49, and both lost together 15 times (about 2 would be expected if unrelated). Trading both adds risk more than it spreads it.

### Method comparison (Dec 20, training data only)

Walk-forward: models learned from spot prices only, then were scored on later weeks (Sep 1 to Oct 30, 3,746 windows). Entry with more than 5 minutes left, at least 2 cents of claimed profit, one trade per window. Cents per contract after costs:

| Method | Gold | Silver |
|---|---|---|
| Our rule (cutoffs tuned on these gold months) | +2.42 (+/- 1.18) | +0.40 (+/- 1.61) |
| Formula | +0.33 (+/- 1.74) | -1.25 (+/- 1.67) |
| Simple model (logistic) | -0.35 (+/- 1.85) | -0.55 (+/- 1.71) |
| Boosted trees | -0.60 (+/- 1.85) | -1.46 (+/- 1.81) |
| Neural network | -0.86 (+/- 1.32) | -0.78 (+/- 1.87) |
| Rule, only when the neural network agrees | +3.89 (+/- 1.63) | +1.95 (+/- 1.70) |
| Rule, only when boosted trees agree | +3.81 (+/- 1.66) | +3.24 (+/- 1.68) |

- Kalshi's price predicts better than every model (log loss 0.4532 against 0.4540 at best).
- Guessing up or down at the open, the network was right 51.05% of the time (+/- 1.74). Break-even at 50 cents is 51.75%.
- Training the network four times longer made it slightly worse (-1.17 on gold).
- The "agrees" idea was added after seeing the first results. It needs confirming on new data.

**Proposed shortlist for November 1 to 20, frozen before opening it:** (1) the rule, (2) the neural network alone, (3) the rule when the neural network agrees, (4) the rule when boosted trees agree. Run on gold (main) and silver (support).

**Added to the variants tried:** 4 silver-agreement groups, 5 Kalshi-silver groups, 5 price-gap groups, 4 models x 2 entry windows x 2 metals, 1 longer-trained network, 4 models as filters x 2 metals.

### Does the previous settlement predict the next result? (Dec 20, training data only)

**Not for gold.** The next window went the same way 50.4% of the time (+/- 1.3, 6,076 pairs). Streaks, the size of the previous move and gold's last 1, 2 or 5 minutes before the open did not help. One of six size groups reached 54.5%, with no pattern in its neighbours, so it is treated as chance.

**Slightly for silver, but not enough to trade.** Silver reversed 52.3% of the time (+/- 1.2), in all three months. Betting on it after the first minute lost 0.28 cents per contract after costs (+/- 1.23).

**Size carries over.** A big move tends to be followed by another big move, in either direction (rank correlation 0.18 for gold, 0.20 for silver). Our volatility measure already uses this. Script: `scripts/previous_window.py`.

### Better volatility and early exits (Dec 20, training data only)

Versions and pass rule were fixed before running: keep an idea only if profit per contract improves on **both** gold and silver, Sep 1 to Oct 30. **Neither passed, so the rule stays as it is.** Cents per contract after costs:

| Version | Gold | Silver |
|---|---|---|
| Current rule, held to the end | +2.45 (+/- 1.18) | +0.31 (+/- 1.65) |
| Volatility by time of day | +2.03 (+/- 1.19) | +1.25 (+/- 1.61) |
| Time of day + last 10 minutes | +1.48 (+/- 1.30) | +1.36 (+/- 1.42) |
| Time of day + skip news | +2.00 (+/- 1.20) | +1.33 (+/- 1.62) |
| Exit when lead falls below 1.0 | +1.02 (+/- 0.65) | +0.53 (+/- 0.95) |
| Exit when lead falls below 0.5 | +1.13 (+/- 0.75) | +0.07 (+/- 1.29) |
| Exit when lead falls below 0 | +1.70 (+/- 0.94) | +0.36 (+/- 1.42) |

- The new volatility measures did forecast the size of moves slightly better (gold correlation 0.489 to 0.522, silver 0.502 to 0.554), but that did not become profit on gold.
- The volatility differences are mostly within noise. The cost of early exits on gold is not: -1.43 (+/- 1.16), -1.32 (+/- 0.95) and -0.75 (+/- 0.69) per trade.
- Early exits did make results steadier. Below 1.0, the swing per gold trade fell from 19.9 to 12.8 cents.
- Entries and exits were recomputed with separate code and matched. Script: `scripts/improve_rule.py`.
- **Added to the variants tried:** 3 volatility versions and 3 exits, each on 2 metals.

### The November test (opened once, Dec 20, 01:42 ET)

Frozen and pushed first as commit `3a735b2`. Rules: `docs/november-test.md`. Full numbers: `results/tune.json`. Cents per contract after costs, Nov 1 to 20:

| Contender | Gold | Silver |
|---|---|---|
| Rule | -0.77 (+/- 2.45), 387 trades | -1.22 (+/- 2.46), 371 trades |
| Neural network | -0.60 (+/- 2.81), 881 trades | -1.17 (+/- 2.68), 955 trades |
| Rule + neural network | -0.19 (+/- 2.57), 224 trades | +0.68 (+/- 2.32), 210 trades |
| Rule + boosted trees | -0.78 (+/- 3.11), 211 trades | +0.26 (+/- 2.62), 173 trades |

**Outcome: nobody goes forward.** Rule + neural network was the only challenger to beat the plain rule on both metals, but it did not make money on gold. Under the rule written beforehand, Nov 22 to Dec 18 stays closed.

- The rule lost 24 of 387 gold trades. Break-even was 21, and an edge as large as in training would have meant about 12.
- November is about 2.4 standard errors below the training result. The likeliest reading is that choosing the cutoffs on the training data inflated it. A real change in the market cannot be ruled out.
- November alone does not prove the edge is zero: its interval still includes small gains.
- Checked for faults: the gold feed agreed with 98.2% of November results, and separate code reproduced every rule trade on both metals.

### Correcting Kalshi's price (Dec 20, Aug 1 to Nov 20 only)

**Idea:** start from Kalshi's price and learn a small correction from six inputs (gold's lead, time left, volatility, silver, recent moves). Walk-forward, gold and silver together, 2 cent minimum, more than 5 minutes left. Design and pass rule were written in `scripts/correct_price.py` before the first run. **It failed the pass rule, so Nov 22 to Dec 18 stays closed.**

| | Gold | Silver |
|---|---|---|
| Profit per contract, Sep 1 to Nov 20 | +1.32 (+/- 3.09), 622 trades | +0.54 (+/- 2.46), 588 trades |
| September | +2.88 | +1.69 |
| October | -1.73 | +0.07 |
| November | +4.87 (+/- 8.14) | -2.51 (+/- 6.68) |
| Better forecast than Kalshi's price? (log loss x 1000) | +0.86 (+/- 0.86) | -0.17 (+/- 0.74) |

- **Needed:** profit on both metals (yes), in every month on both (no), gold's interval above zero (no), 50 trades each (yes). August could not be scored because it is the first month the correction learns from.
- **The correction leaned the same way in all six periods:** Kalshi seemed slow to react to the metal's lead and its last 5 minutes. On gold this helped the forecast a little, but not enough to pay the costs reliably.
- **Control:** with made-up results, the method lost about 1.9 cents when Kalshi was exactly right, made about +1.9 and +3.9 with medium and large planted mistakes, and missed small ones. It can find large mistakes, so large ones are unlikely here. Small ones remain possible. The control learned from one minute per window, so it is a rough guide. A first version of the control was too noisy to read and was replaced.
- **D10:** this fits a model to Kalshi prices. The Developer Agreement allows data use for your own Kalshi trading, but the website terms ask for written consent for machine learning. Emir chose to proceed after that caveat. Consent has not been requested.
- **Added to the variants tried:** 1 main version, 2 other margins, 1 single-metal version, each on 2 metals.

### Gold as a commodity: five years of history (Dec 20)

**Do other markets move before gold?** No. Aug 1 to Nov 20, 1-minute prices (`scripts/drivers.py`). The euro (+0.41), dollar index (-0.43) and Treasury bonds (+0.32) move with gold in the same minute, and the link one minute earlier is 0.01 or less. After their biggest tenth of moves they called gold's next 5 minutes right 49.4% to 49.7% of the time. Left out of the model.

**Model trained on gold only.** 1.77 million minutes, Aug 2021 to Jul 2026, 18 inputs (`scripts/train_history.py`). Design and pass rule were fixed first. Five models were compared on Aug 2025 to Jul 2026, and only the best one, the neural network, was tested on Kalshi, Aug 1 to Nov 20. **It failed the pass rule, so Nov 22 to Dec 18 stays closed.**

| Cents per contract after costs | Gold | Silver |
|---|---|---|
| New model | +0.26 (+/- 1.49), 4,035 trades | +0.97 (+/- 1.18), 4,472 trades |
| By month, Aug to Nov | +2.83, -1.71, +0.79, -2.32 | +1.66, +0.57, +0.84, +0.64 |
| New model, filled 60 seconds later | -0.45 (+/- 1.40) | +0.09 (+/- 1.12) |
| Old rule, model agrees (information only) | +1.98 (+/- 1.29), November -0.58 | +1.51 (+/- 1.26), November +0.09 |
| Old rule, model disagrees (information only) | +1.46 (+/- 1.47) | -2.39 (+/- 2.09) |

- **The model now predicts as well as Kalshi's price** (log loss 0.5385 against 0.5388 on gold, 0.5394 against 0.5393 on silver). Matching the price is not enough: a profit needs to beat it by more than the costs.
- **What mattered most:** gold's lead, by far. Then the high-low range of the last 10 minutes, and how lively the coming minutes usually are. Recent direction hardly mattered.
- The old rule's numbers differ slightly from earlier ones because minutes without full inputs are dropped.

**Up or down at the start** (`scripts/direction_check.py`). On Aug 2025 to Jul 2026 the network was right 51.9% of the time (+/- 0.7), and 54.5% (+/- 1.4) in its surest fifth. Most of that stays when inputs stop a minute early, so it is not only a price-feed blip. On Kalshi's results, Aug 1 to Nov 20, it fell to 50.7% (+/- 1.2) and 51.6% (+/- 2.6), and trading the surest fifth lost 0.73 cents (+/- 2.58). Not tradeable.

**Added to the variants tried:** 4 markets as leaders, 5 models on gold history, 1 model on Kalshi with 2 filters, 8 direction versions (2 models, 2 input timings, all or surest fifth).

## Residual model: correct Kalshi's price (Dec 20)

**First version** (`scripts/residual_model.py`): an eight-input correction, shrunk by half, trading only gaps of 3 cents or more. **Failed:** gold +6.50 (+/- 15.33) on 18 trades, silver +4.83 (+/- 18.46) on 15, none in November. Four inputs (time left, volatility, spread, size of lead) push towards YES or NO whichever way gold is leading, although the design says up and down are treated alike. Fixing that left 24 and 20 trades, so it stays undecided.

**Second version** (`scripts/residual_history.py`): one weight, which blends Kalshi's price with the five-year gold model. The rule was fixed before running, and the pass rule is the first version's. **It passed four of five checks and failed the one on certainty, so Nov 22 to Dec 18 stays closed.**

| Cents per contract after costs, Sep 1 to Nov 20 | Gold | Silver |
|---|---|---|
| 2 cent margin (main) | +2.74 (+/- 3.61), 559 trades | +1.80 (+/- 3.05), 857 trades |
| Sep, Oct, Nov | +2.42, +3.33, +2.59 | +2.31, +2.36, -2.06 |
| Filled 60 seconds later | +2.65 (+/- 3.41) | +1.63 (+/- 2.98) |
| 1 cent margin (information only) | -0.76 (+/- 2.12) | +0.74 (+/- 2.05) |
| 3 cent margin (information only) | +6.72 (+/- 5.96) | +4.82 (+/- 4.87) |

- **Weight on our model: 0.47 to 0.55 every week.** Kalshi and the model get about equal say.
- **For it:** gold was profitable with all 5 random seeds (+1.52 to +3.57), and separate code matched all 559 gold trades. If Kalshi's price were exactly right, gold would do this well about 0.6% of the time.
- **Against it:** that 0.6% ignores the dozens of variants tried on these months. No seed put gold's interval above zero, and 2 of 5 seeds had a losing month. The blend's forecasts are not clearly better than Kalshi's on either metal, and gold's were slightly worse in November.
- **Next step:** freeze it and log paper trades on new windows. The closed four weeks are too short to settle it.

**Paper test, frozen Dec 21** (`scripts/paper.py`). The network and one fixed weight (0.47, learned Aug 1 to Nov 20) are saved in `results/paper_model.pkl`, with fingerprints in `results/paper_freeze.json`. It scores gold windows opening from Dec 21, 18:00 ET, after the fact, from the same public data as the backtest. The start was first set to Dec 20, 18:00 ET and moved because the freeze was not on GitHub in time; nothing had been scored.
- **Decision:** on the first 1,000 trades, trade small if the 95% interval is above zero, keep paper trading if only the average is, otherwise stop. Stop early if the interval is below zero on the first 500.
- **Expected time:** about 33 gold trades a week with the fixed weight, so about 30 weeks.
- **Checked:** same trades as the backtest code (378 of 378), and a replay of Nov 16 to 20 through the full download gave the same 18 trades. The frozen model makes +5.05 (+/- 4.18) on Sep 1 to Nov 20, but its weight was learned on those months, so that is not evidence.
- **Limit:** fills are assumed from 1-minute candles, not from a live order book.

**Added to the variants tried:** 6 versions of the first model, 1 repaired, 3 margins of the second, 4 extra seeds.

## Approaches considered

| Approach | Verdict |
|---|---|
| **A. Price calibration.** Group by price and minutes left, compare price with actual win rate | **Build first.** Needs only Kalshi data and tests the longshot bias from the study guide |
| **B. Fair value.** P(YES) = N(distance from strike / remaining volatility), trade when the market is far enough away | **Build second,** if gold data passes D3 |
| C. Predict direction at the open | Rejected. The two figures above show no sign of it |
| D. Post resting orders | Deferred. Fees look better, but candles cannot show whether an order would have filled |

## Decisions

| # | Decision | What should drive it | Proposed default | Who, by when |
|---|---|---|---|---|
| D1 | What "shipped" means | Whether the evidence could justify real money by Monday | Backtest, report and a paper-trading signal. No live orders | Emir, now |
| D2 | Data split | Enough windows to learn from, a recent untouched period to test on | Train Aug 1 to Oct 30, tune Nov 1 to 20, final test Nov 22 to Dec 18. Replaces the split in `Master.md`, since we now have two more months | Emir, now |
| D3 | Use the gold feed? | Does it reproduce Kalshi's settlements? | Use it if it agrees with at least 95% of results and the typical error is under 1 bp. Otherwise ship A alone | The data, Sunday |
| D4 | When in the window to trade | Net edge by minutes left, in training data | Skip minute 1 (spreads are extreme). Choose on training data | The data, Sunday |
| D5 | Which hours to trade | Whether edge holds across both training and tuning periods | Trade all hours. Filter to 8 AM onward only if it wins in both | The data, Sunday |
| D6 | Minimum edge to trade | Fee + spread + model error | Expected profit after fee and spread above 2 cents. Tune once | The data, Monday |
| D7 | Fill assumption | What you could really have got | Signal at the end of a minute, buy at the next minute's opening ask. Re-test with 1 cent worse | Fixed now |
| D8 | Position size | Survival first. Candles do not show available size | Report per contract. One position per window, no compounding | Emir, Monday |
| D9 | Trade, paper, or stop | Gates below, written before seeing results | See gates | Emir, Monday night |
| D10 | Kalshi's data terms | Step 0 found the developer agreement allows storage for your own trading, but the website terms restrict machine-learning use | Keep data private and models simple. Ask Kalshi if you want certainty | Emir, before live trading |

### Gates for D9

- **Trade small:** holdout profit after costs is positive, its 95% interval excludes zero, it survives 1 cent worse fills, and no single day supplies more than a quarter of the profit.
- **Paper trade:** profit is positive but the interval includes zero.
- **Stop:** profit is zero or negative. Write up why.

**Expect "paper trade" at best.** Reliably detecting a 2 cent edge at a 50 cent price takes about 4,900 trades. At 90 cents it takes about 1,800. The holdout has roughly 1,800 windows in total, and only some will trigger a trade.

### Cost per contract (buying at the ask)

| Ask price | Fee | Win rate to break even |
|---|---|---|
| 50 cents | 1.75 cents | 51.75% |
| 80 cents | 1.12 cents | 81.12% |
| 90 cents | 0.63 cents | 90.63% |
| 95 cents | 0.33 cents | 95.33% |

The fee is rounded up per order in the sources I found, so one-contract orders cost slightly more.

## Steps

| # | When | Step | Check |
|---|---|---|---|
| 1 | Tonight | Commit and back up the repo. Ignore macOS `._*` files | Clean `git status`, no secrets or data staged |
| 2 (done) | Tonight | Pull all market records and 1-minute candles, resumable | Window count matches listings. Gaps reported by day |
| 3 (done) | Tonight, alongside 2 | Pull Dukascopy 1-minute gold, Jul 31 to Dec 18 | Every trading day present |
| 4 (done) | Sunday | Build one clean table: one row per window per minute | Result recomputed from strike and settlement matches Kalshi. Both candle formats load |
| 5 (done) | Sunday | Check gold feed against settlements | Answers D3 |
| 6 | Sunday | Build the backtester, with fee and no-lookahead tests | Random trades lose about fee plus half the spread |
| 7 | Sunday | Run approach A from start to finish | First full report, on training data only |
| 8 | Monday morning | Add approach B | Beats the market price on log loss in the tuning period, or is dropped |
| 9 | Monday, 3 PM | **Freeze the rules,** then open the holdout once | Rules committed before the run |
| 10 | Monday evening | Paper-trading signal, report, verdict | Walk through "Done when" |

**Around the flight.** Steps 1 to 3 need internet and an awake laptop, so they should finish before you leave. In the air, the useful work is yours: read the report drafts and `LEARNINGS.md`, and challenge the D2, D6 and D9 defaults. The market reopens Sunday 18:15 ET.

**Modelling choice for D10.** Models are trained on Dukascopy prices only. Kalshi data is used to measure profit, not to train, which sidesteps most of the machine-learning question in Kalshi's website terms. It is still worth asking Kalshi before live trading.

**If time runs short, cut in this order:** paper-trading signal, approach B, hour filters. Never cut the holdout, the fee model or the tests.

## Risks

| Risk | Warning sign | Response |
|---|---|---|
| We fool ourselves by trying many patterns. Testing 24 hours x 5 weekdays gives about 6 "significant" cells by pure chance | Edge lives in one odd slice | Few, pre-stated ideas. Log every variant tried. One look at the holdout |
| The backtest uses information it could not have had | Results look too good, such as over 5 cents per trade | Next-minute fills, as-of joins, dedicated tests |
| Gold feed differs from the settlement index | Disagreement on small moves | Measure price changes from the window open, not levels. Fall back to approach A |
| The market changed: hours shifted in late September, volume appears to have grown | Training edge fades in November | Report results by month |
| Travel or drive failure | No backup by takeoff | Step 1 first |

## Open items

- Exact fee rounding: confirm on [Kalshi's fee schedule](https://kalshi.com/fee-schedule).
- Scheduled news (CPI, Fed, jobs): not modelled yet. First extension if time allows.
- Kalshi's terms: this is a reading of the documents in `docs/step0-findings.md`, not legal advice.
