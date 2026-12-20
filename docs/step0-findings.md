# Step 0 findings (M0)

Run: 2026-11-16, 17:45 to 18:03 UTC, against production (`external-api.kalshi.com`).
Script: `scripts/step0_verify.py`. Raw responses: `data/step0/` (gitignored). Console logs: `data/step0-rest.log`, `data/step0-ws.log`.

Status: items 1 to 9 and 11 answered. **Item 10 is open**: no free gold feed is confirmed working yet.

## Answers

### 1. `floor_strike` and `expiration_value` on settled markets: confirmed
- Both are populated. Example: `KXGOLD15M-26NOV161230-30` has `floor_strike` 3866.37, `expiration_value` "3868.35", `result` "yes".
- Precision is 2 decimal places on all 7,202 settled windows (`custom_strike.round_digits` = "2").
- **`floor_strike` is sent as a bare JSON number, not a string.** `expiration_value` is a string. A normal JSON parser turns `floor_strike` into a float.
- A window's `expiration_value` equals the next window's `floor_strike` in 7,137 of 7,139 consecutive pairs. The strike is the previous settlement print.
- `floor_strike` is null until the window opens. It was already set 42 seconds after open.
- Settled markets report `status: "finalized"`, although the list filter is `status=settled`.
- Settlement arrives a median 22 s after close (p99 46 s). 66 windows settled more than 2 minutes late, some hours late.
- Rule text: YES if the Pyth 1-minute gold candle close at window end is at least the candle close at window start (`strike_type: greater_or_equal`). A tie resolves YES.

### 2. Unopened markets: listed about a day ahead
- `status=unopened` returned 39 markets, with `status: "initialized"`.
- Each trading day's windows are created in one batch at about 21:01 UTC the day before, 21 to 32 hours before they open.
- **Pre-subscribing works.** Subscribing `orderbook_delta` to two `initialized` markets returned an empty snapshot for each, and deltas for the next window began arriving at 17:59:59, one second before its 18:00:00 open.

### 3. `GET /historical/markets` accepts `series_ticker`: yes
- Returned 1,000 markets per page, all in the series. `limit=1000` works.

### 4. Public market-data endpoints work without auth: yes
- Markets, candles, trades, order book, series, and `/historical/*` all returned 200 unsigned. All Step 0 REST calls were unsigned.

### 5. `orderbook_delta` default interval and `update_interval_ms: 0`: confirmed
- `update_interval_ms: 0` is accepted. Delta rate on the open market over 12 s: 160/s with 0, 37/s with 100, 15/s with 1000.
- With the parameter omitted the rate was about 130/s in a different 24 s sample, so the default delivers every delta, like 0. Set 0 explicitly anyway.
- Any other value is rejected: error code 29, "update_interval_ms must be 0, 100 or 1000".

### 6. `market_lifecycle_v2` payloads: captured
Seen for window `KXGOLD15M-26NOV161300-00` (closed 18:00:00 UTC) and the next window:

| Local time | Event | Payload fields (besides `market_ticker`, `event_type`) |
|---|---|---|
| 18:00:12 | `metadata_updated` (next window) | `floor_strike` 3856.18 (JSON number), `strike_type`, `custom_strike`, `yes_sub_title` |
| 18:00:22 | `determined` | `determination_ts` (seconds), `result` "no", `settlement_value` "0.0000" |
| 18:00:24 | `settled` | `settled_ts` (seconds) |

- `determined` carries the binary payout, not the gold print. `expiration_value` still has to come from a REST refetch after settlement.
- **The next window's strike arrives by WebSocket (`metadata_updated`) about 12 s after it opens.** The spec does not list this event.
- No `activated` event was seen for the gold market at its open. Do not rely on one.
- Other event types on the firehose: `created` (`open_ts`, `close_ts`, `additional_metadata`), `deactivated` (`is_deactivated`), `close_date_updated` (`close_ts`), and a separate message type `event_lifecycle`.
- Firehose volume: about 17 messages/s exchange-wide. Cheap to filter client-side.

### WebSocket observations from the 7-minute capture
- 64,163 deltas, 2,558 trades, 401 ticker messages, 0 sequence gaps. 29 MB of raw JSON, about 150 deltas/s.
- `seq` is per subscription (`sid`) and present on book, trade, and lifecycle messages. **`ticker` messages have no `seq`**, so gaps on that channel cannot be detected.
- Every message has an envelope field `sending_ts_ms`. Book and trade bodies have `ts_ms`, `clock` (book only), and `market_id`.
- Kalshi sends an unsolicited empty `orderbook_snapshot` for a market when it closes (18:00:03) and again at determination (18:00:22).
- The trade channel accepted a `market_tickers` filter. So did `ticker`.
- Receive time minus exchange `ts_ms` had a median of minus 56 ms: this Mac's clock runs about 60 ms behind Kalshi's. Clock sync on the host matters, as the spec says.

### 7. Batch candlestick limits: confirmed
- `GET /markets/candlesticks`: 100 tickers OK, 101 rejected (400, "max markets: 100").
- 10,000 periods OK, 10,002 rejected (400, "max candlesticks: 10000").
- The period count is tickers times the minutes between `start_ts` and `end_ts`, not candles returned. One shared time range covers all tickers, so consecutive 15-minute windows fit only about 25 per call (25 tickers x 375 minutes = 9,375).

### 8. Session edges (Eastern Time), current regime since late September
- Daily: last window closes 17:00, next opens 18:15. A 1.25 hour break, Monday to Thursday.
- Weekend: last window closes Friday 17:00, first opens Sunday 18:15.
- Thursday maintenance: no windows 03:00 to 05:00 ET (seen 13 times, latest 2026-11-12).
- Normal day: 91 windows. Thursday: 83.
- Before late September the schedule differed (ran to Saturday 00:00, restarted Sunday 18:00 or Monday 00:00), and one weekend (Sep 19 to 20) had windows listed that never traded. Do not hard-code the schedule. Use `open_time` and `close_time`.

### 9. Count of settled windows since launch
| Source | Count | Close-time range (UTC) |
|---|---|---|
| `/historical/markets` | 3,278 | 2026-07-31 18:15 to 2026-09-16 23:45 |
| `/markets?status=settled` | 4,420 | 2026-09-10 00:00 to now |
| `/markets?status=closed` | 151 | Sep 18 to 20 and Sep 25 |
| Unique tickers | 7,353 | 496 appear in both live and historical |

- **7,202 windows have a result** (3,574 yes, 3,628 no). First window opened 2026-07-31 18:00 UTC.
- 151 windows are stuck in `closed`: no result, no settlement value, zero volume. 18 of them have zero duration. They are dead listings, not data.
- 7 settled windows have a null `floor_strike` (but do have `expiration_value` and a result). 90 settled windows have zero volume.
- Volume per window: median about 255,000 contracts (p10 50,000, p90 540,000).
- Historical cutoff today is 2026-09-17 for markets and trades. Before the cutoff only the `/historical/*` candle and trade endpoints return data (live candles 404, live trades empty). After it only the live endpoints do.

### 10. Gold feed adapter
| Candidate | Result |
|---|---|
| Pyth Hermes, no key | Feed metadata is public. Price endpoints (latest, stream, historical) return 401. Needs a Pyth API key |
| Pyth Benchmarks, no key | 401 |
| Dukascopy tick files | 429, then 503 twice from this machine. Not confirmed usable |
| Broker stream | Not tested. Needs an account |

Hermes lists three gold feeds: `Metal.XAU/USD` (spot), `Metal.Index.GOLD/USD`, and `Metal.Index.1OZGOLD/USD`. Their update channel is 200 ms.

No free adapter is confirmed working yet. The choice is blocked on a Pyth API key (to test whether `1OZGOLD` is entitled) or a broker account.

### 11. Kalshi terms on storing data: permitted only for your own Kalshi trading
- Developer Agreement v1.1 (binding on any API user) prohibits collecting, caching, aggregating, or storing API data "except for purposes of facilitating your own trading on Kalshi."
- So recording for a model that Emir trades on Kalshi himself fits the exception. Sharing, selling, or publishing the dataset does not.
- The website Data Terms of Use say that using Kalshi data to develop software or train a machine learning system needs Kalshi's prior written consent. Those terms are written for website content, and the Developer Agreement is the document that governs the API, but the two are in tension for a trading model.
- This is a reading of the documents, not legal advice. Sources: `https://assets.kalshi.com/Kalshi-Developer-Agreement.pdf`, `https://kalshi-public-docs.s3.amazonaws.com/kalshi-data-terms-of-service.pdf`.

## Where the findings contradict the spec

| # | Spec says | Found | Proposed change |
|---|---|---|---|
| A | Settlement index is `Metal.Index.GOLD/USD` (sections 2, 6.4, 9) | The series object names `Metal.Index.1OZGOLD/USD` as the settlement source. Pyth lists both as separate feeds | Record both. Treat `1OZGOLD` as the settlement index in the basis study. Confirm by matching a recorded 1-minute close to an `expiration_value` |
| B | Never parse prices into floats (section 3) | `floor_strike` arrives as a JSON number. `orjson` would make it a float | Store response bodies as received bytes. Parse numbers with `Decimal` (or read the literal) wherever a typed value is needed. Applies to `markets` in `compact` |
| C | Batch candles "100 tickers and 10,000 candles per call" (item 7) | True, but the cap counts requested minutes across a shared range, so about 25 consecutive windows per call | Backfill candles in groups of 25 consecutive windows, about 290 calls |
| D | Backfill is 10,000 to 30,000 calls, 1 to 2 hours (section 6.8) | A window has about 4,000 to 7,600 trades, 4 to 8 pages. About 45,000 to 60,000 calls and roughly 40 million trade rows | Plan for about 3 hours at 5 requests/s. Checkpointing per market matters more |
| E | Roughly 7,000 to 9,500 settled windows (section 2) | 7,202 with a result | None. Low end of the estimate |
| F | Dark on weekends, around the clock on weekdays (section 3) | Also a daily 17:00 to 18:15 ET break and a Thursday 03:00 to 05:00 ET break | Stale-feed alerts and `complete_book` must key off listed windows, not the clock |
| L | Lifecycle events: `created`, `activated`, `deactivated`, `close_date_updated`, `determined`, `settled` (section 3) | Also `metadata_updated`, which delivers the strike. No `activated` seen for gold. `determined` has no gold print | Record `metadata_updated`. `market_discovery` takes the strike from it and still refetches the market after `settled` |
| M | Track `seq` on every subscription (section 6.5) | `ticker` has no `seq` | Gap detection covers book, trade, lifecycle. Treat `ticker` as best-effort. `book_top_1s` is built from the book, not from `ticker` |
| N | Windows end at `close_time` | An empty snapshot arrives at close | Use it as the end-of-window marker. Keep the subscription until 60 s after close, as planned |
| G | Market statuses `unopened`, `open`, `closed`, `settled` | Those are filter values. Objects carry `initialized`, `active`, `closed`, `finalized` | Map both. `markets.status` stores the object value |
| H | Every listed window is data | 151 dead `closed` windows, 7 with no strike, 90 with zero volume | `windows` table gets flags: `dead`, `missing_strike`, `zero_volume`. Coverage tests exclude dead windows |
| I | Trade fields (section 3) | Also `taker_side` (legacy). Candle `price` also has `mean_dollars` and `previous_dollars`. Candle fields end in `_dollars` | Keep all fields in raw. Add `price_mean` to `candles_1m` |
| J | Dukascopy for the gold backfill (section 6.8) | Blocked from this machine today | Retest at M2. Fallback is Pyth historical once a key exists |
| K | "Confirm personal research storage is permitted" (item 11) | Storage is allowed for facilitating your own Kalshi trading. Not for redistribution | Keep the dataset private. The offsite bucket must be private. Emir decides whether to ask Kalshi about the ML clause |

## Notes for later milestones
- Price grid is `tapered_deci_cent`: 0.001 steps below 0.10 and above 0.90, 0.01 steps between. Four decimal strings. Integer 1/10,000 dollars holds every level.
- Contract counts are fractional (two decimals), for example "2.00", "17312.94".
- REST order book key is `orderbook_fp` with `yes_dollars` and `no_dollars` arrays of `[price, size]` strings.
- Tickers end in the ET minute of the close (`-30`), and event tickers carry the ET close time. Still do not parse them.
- API keys support scopes. A key with only `read` cannot place orders. Market data needs no scope at all.
