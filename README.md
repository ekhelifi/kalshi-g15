# Can you beat Kalshi's 15-minute gold market?

Every 15 minutes, Kalshi lets people bet on whether gold will finish higher or lower than it started. This project tests whether a simple strategy can make money on that market after costs, using about 9,200 past windows from July 31 to December 18, 2026.

**Answer so far: no reliable edge.** Our best rule made +2.46¢ per contract on the data used to design it, then lost 0.77¢ on new data. We are not trading real money with it.

*Last updated December 20, 2026.*

## How the market works

- A contract pays $1 if gold's closing price is at or above its starting price, and $0 if not. A tie pays YES.
- Buying at 93¢ means risking 93¢ to make 7¢, so you need to win more than 93% of the time.
- Trading costs the gap between the buy and sell prices, plus a fee of `0.07 × price × (1 − price)`.

## The main rule

When gold has moved clearly away from its starting price, with more than 5 minutes left, buy the side it favours and hold to the end.

"Clearly" means the move is at least 1.5 times what gold would normally still move in the time left, based on the past hour. The rule makes at most one trade per window, at the next minute's opening price.

## What we tested

Results are profit per contract after costs. The ± is a 95% margin of error: if it is larger than the result, the result could be luck.

### The main test: November 1 to 20

We fixed four strategies, and the way to choose between them, and [pushed them to GitHub](docs/november-test.md) **before** opening this data. We ran it once.

| Strategy | Gold | Silver |
|---|---|---|
| Rule | -0.77¢ (±2.45) | -1.22¢ (±2.46) |
| Neural network | -0.60¢ (±2.81) | -1.17¢ (±2.68) |
| Rule, only when the neural network agrees | -0.19¢ (±2.57) | +0.68¢ (±2.32) |
| Rule, only when boosted trees agree | -0.78¢ (±3.11) | +0.26¢ (±2.62) |

None made money on gold, so none moved on to the final test.

### Everything else

| Question | Answer | Script |
|---|---|---|
| Is there an edge in the busy last five minutes? | No. Buyers in our sample lost 0.69¢ per contract (±0.33) | [last_five_minutes.py](scripts/last_five_minutes.py) |
| Does the rule also work on silver? | Not clearly: +0.51¢ (±1.36) | [pair.py](scripts/pair.py) |
| Does silver move before gold? | No. They move in the same minute | [pair.py](scripts/pair.py) |
| Can a model beat Kalshi's price at predicting? | No. A formula, a simple model, boosted trees and a neural network all did worse | [compare_models.py](scripts/compare_models.py) |
| Does the last window predict the next one? | Not for gold: it repeats 50.4% of the time (±1.3) | [previous_window.py](scripts/previous_window.py) |
| Does a better volatility estimate help? | No. It helped silver but not gold | [improve_rule.py](scripts/improve_rule.py) |
| Does selling early cut losses? | It made results steadier but cost profit on gold | [improve_rule.py](scripts/improve_rule.py) |
| Can we learn where Kalshi's price is wrong? | Not reliably: gold +1.32¢ (±3.09), silver +0.54¢ (±2.46) | [correct_price.py](scripts/correct_price.py) |

The common thread: any edge we found is about the same size as the cost of trading.

## How we avoid fooling ourselves

| Dates (2026) | Used for | Status |
|---|---|---|
| Jul 31 to Oct 30 | Finding ideas | Used |
| Nov 1 to 20 | Testing frozen ideas | Opened once, Dec 20. Now used for development |
| **Nov 22 to Dec 18** | **Final test** | **Still closed. No strategy has been run on it** |

- The code refuses to open a test period unless the frozen files are unchanged, committed and on GitHub.
- Tests check the fee, ties, and that no decision uses future information.
- Everything we tried is listed in [PLAN.md](PLAN.md), including what failed.

## What's next

1. Write a short research note on the method and what failed.
2. Test posting our own price instead of paying the asking price, which could cut costs.
3. Log signals on live data without placing orders, to collect new evidence.

The final test opens only for an idea that first passes on the data already used.

## Finding your way around

**Start here:** this page, then [the November test](docs/november-test.md), then [LEARNINGS.md](LEARNINGS.md).

| File | What it is |
|---|---|
| [PLAN.md](PLAN.md) | Full working log: decisions, every result and every variant tried |
| [LEARNINGS.md](LEARNINGS.md) | Concepts and lessons, in plain language |
| [Master.md](Master.md) | Early ideas |
| [docs/november-test.md](docs/november-test.md) | What we committed to before opening November |
| [docs/data-sources.md](docs/data-sources.md) | Other data that could help |
| [docs/step0-findings.md](docs/step0-findings.md) | How Kalshi's API behaves, checked in November |
| [results/](results) | Fingerprints of the frozen files, and the November results |
| [scripts/backtest.py](scripts/backtest.py) | The backtester, with its tests in [tests/](tests/test_backtest.py) |
| [data-recorder-build-spec.md](data-recorder-build-spec.md) | Design for a live data recorder. Not built yet, so `src/recorder` is empty |

## Running it

You need [uv](https://docs.astral.sh/uv/). Run the commands in this order, because later steps use earlier results. No Kalshi account is needed.

```bash
uv sync --group research

# 1. Download (public data, safe to stop and restart)
uv run python scripts/pull_data.py kalshi
uv run python scripts/pull_data.py gold
uv run python scripts/pull_data.py kalshi-silver
uv run python scripts/pull_data.py silver

# 2. Build and check the tables
uv run python scripts/build_tables.py
uv run python scripts/build_tables.py silver

# 3. Research
uv run python scripts/pair.py all
uv run python scripts/compare_models.py
uv run python scripts/explore.py            # charts: data/reports/patterns.html
uv run python scripts/pull_trade_sample.py  # trades for the last-five-minutes test
uv run python scripts/last_five_minutes.py

# 4. Backtest on September and October, then run the tests
uv run python scripts/backtest.py train
uv run python -m pytest
```

`backtest.py tune` will refuse to run again, because November has already been opened.

## Data

Contract prices come from Kalshi's public API, and gold and silver prices from Dukascopy. Our gold prices agree with Kalshi's result in about 98% of windows.

The data is not in this repo: our reading of Kalshi's terms is that it can be stored for your own trading but not shared. Their website terms also ask for written consent before training machine-learning models on their data. `correct_price.py` does this, and we have not asked for consent yet.

*This is a learning project, not financial advice.*
