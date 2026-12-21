# Extra data sources

Checked Dec 19, 2026. "Tested" means a request from this Mac returned data for the period we need. Ranked by how directly each one could support a trade.

## Worth adding, in this order

| # | Source | What it could tell us | History | Cost | Status |
|---|---|---|---|---|---|
| 1 | **Economic calendar:** CPI, jobs report, Fed decisions | Gold jumps on scheduled news. Does Kalshi misprice those windows? Should we sit them out? | Full | Free | Dates found (below). A small table typed by hand is enough |
| 2 | **Kalshi gold hourly** (`KXGOLDH`) | Many strikes on the same gold price. If an hourly strike and a 15-minute window close together, their prices must agree | At least 1,000 markets on the historical endpoint. Start date not checked | Free | Tested. Median volume on the page sampled was 0, so many strikes do not trade |
| 3 | **Silver, 1-minute** (Dukascopy `XAGUSD`) | Silver often moves with gold. Does it ever move first? | Aug file present | Free | Tested, one day |
| 4 | **Euro and US Treasury bond prices** (Dukascopy `EURUSD`, `USTBONDTRUSD`) | The dollar and interest rates are gold's main drivers | Aug files present | Free | Tested, one day each |
| 5 | **Kalshi silver, oil and bitcoin 15-minute** | Same contract design, different asset. A real pricing bias should show up there too. That is a strong check against luck | Not checked | Free | Markets confirmed active |
| 6 | **Gold tokens** (PAXG on Coinbase and Binance) | Trades on weekends, so it shows where gold may reopen on Sunday evening | Aug data present | Free | Tested. Thinly traded: some minutes have almost no volume |
| 7 | **COMEX gold futures** (Databento) | Where much of gold's price is set, with real volume. The best test of whether Kalshi lags | 1-minute bars and finer | New accounts get $125 credit. Price for this request not checked | Needs an account |
| 8 | **The settlement index itself** (Pyth) | Removes the mismatch between our gold feed and Kalshi's | Sources disagree on what a free key includes | Trial key, or paid | Needs an account |
| 9 | **Kalshi order books** (CryptoStruct) | How many contracts you could really buy, and whether resting orders would fill | From late July | About EUR 100 for everything, per our November research | Buy only if the backtest shows promise |
| 10 | **Every Kalshi trade** | Who is trading: many small orders or a few large ones? Which side do aggressive buyers take? | Full, about 47 million trades | Free, about 3 hours or more | Available now |

## Not worth it now

- **News and social sentiment.** By the time a headline is collected and scored, a 15-minute gold price has already moved.
- **Daily data** such as ETF flows or futures positioning. Too slow for this contract.
- **Yahoo gold futures.** Only 30 days of 1-minute history. Dukascopy covers the full period.
- **Binance gold futures** (`XAUUSDT`). Blocked from US locations.

## Added Dec 20

Downloaded from Dukascopy with `scripts/pull_history.py`: five years of 1-minute gold (Aug 2021 to Jul 30, 2026), and the euro, US dollar index and US Treasury bond from Jul 31 to Nov 20, 2026. None of the three moved before gold.

## Scheduled news in our training period (Eastern Time)

| Date | Event | Time |
|---|---|---|
| Wed Aug 12 | CPI | 8:30 AM |
| Fri Sep 4 | Jobs report | 8:30 AM |
| Fri Sep 11 | CPI | 8:30 AM |
| Wed Sep 16 | Fed decision | 2:00 PM |
| Fri Oct 2 | Jobs report | 8:30 AM |
| Wed Oct 14 | CPI | 8:30 AM |
| Wed Oct 28 | Fed decision | 2:00 PM |

The August jobs report date is still to confirm. With only about 7 events, we can measure how much bigger the moves are, but we cannot prove a news-trading strategy.

## Sources

- [BLS CPI schedule](https://www.bls.gov/schedule/news_release/cpi.htm), [BLS jobs report schedule](https://www.bls.gov/schedule/news_release/empSit.htm), [Fed calendar](https://www.federalreserve.gov/monetarypolicy/fomccalendars.htm)
- [Databento credits](https://databento.com/docs/faqs/usage-pricing-and-data-credits), [Pyth pricing](https://pyth.network/pricing), [Pyth API key change](https://docs.pyth.network/price-feeds/use-historical-price-data)
