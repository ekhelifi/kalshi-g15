# KXGOLD15M Data Recorder: Build Spec

Status: plan only, nothing built yet. Written 2026-11-16 for handoff to a coding model.
Owner: Emir. Project: Kalshi Gold 15-minute trading model.

---

## 1. Goal and non-goals

**Goal.** A read-only, always-on tool that produces a research-grade dataset for Kalshi's 15-minute gold market (series `KXGOLD15M`):

1. A one-time **backfill** of everything Kalshi serves for free since the series launched (about 2026-08-03).
2. A **live recorder** that captures the full order book, trades, market metadata, and a synchronized gold price feed, with local receive timestamps.
3. **Derived tables** that a model can train and backtest on directly.

**Non-goals for this build.**
- No order placement, no portfolio endpoints, no trading logic. The codebase must not contain any code path that can send an order.
- No model, no backtester. Those come later and read the output of this tool.

---

## 2. What data already exists (and how this spec uses it)

| Source | What you get | History | Order books | Cost | Use in this project |
|---|---|---|---|---|---|
| Kalshi REST API (official) | Every market (strike, result, times), 1-minute candles with YES bid, YES ask, and trade price OHLC, every trade print | Since series launch | No, current book only | Free | **Backfill now. Enough to build and calibrate model v1.** |
| CryptoStruct | Tick trades plus full L2 depth per contract per UTC day, nanosecond exchange and receive timestamps | From late July 2026, about 99 trading days, 28.9 GB compressed | Yes | EUR 1 per series-day (about EUR 100 for all history). One free sample contract (2026-11-06) | Optional purchase later, only if the 1-minute backtest shows promise |
| DepthFeed | Markets, candles, recorded books | Books from 2026-01-08 | Yes | Free key covers last 7 days. Files USD 80 per GiB | Free 7-day key is useful to cross-check our own recorder |
| Predexon | Tick-level book history as Parquet | Since January 2026 | Yes | Free tier plus paid plans | Alternative to CryptoStruct. Check free tier limits |
| Lychee, Probalytics | Trades and book history | Varies | Yes | Paid (Lychee USD 199/yr) | Not needed |
| Dukascopy | XAU/USD tick history, millisecond timestamps | Years | n/a | Free, rate limited (about 5 to 10 requests/s) | **Backfill gold ticks for the same period** |
| Kalshi `pyth_value` WebSocket | Real-time Pyth values, including the settlement index `Metal.Index.GOLD/USD` and spot `Metal.XAU/USD` | Live only | n/a | USD 1,000/month, first 7 days free | One planned 7-day trial to measure feed basis (section 9) |

**Key points.**
- The free Kalshi backfill gives roughly 7,000 to 9,500 settled windows, each with 1-minute bid/ask candles. That is a real dataset today, before the recorder has run for a single day.
- Each settled market object should carry the window's strike (`floor_strike`) and settlement print (`expiration_value`). If confirmed, that is a free, permanent 15-minute sample of the actual settlement index, which lets us measure how far any free gold feed sits from the index.
- Why still build the recorder: (a) vendors do not record a gold feed synchronized on your clock, (b) the live trading bot later reuses the same connection, book-building, and gap-handling code, (c) it is free forever once running.

---

## 3. Facts about the API the builder must respect

Verified against docs.kalshi.com on 2026-11-16.

**Hosts**
- REST prod: `https://external-api.kalshi.com/trade-api/v2` (shared host `api.elections.kalshi.com` also works)
- WS prod: `wss://external-api-ws.kalshi.com/trade-api/ws/v2`
- Demo credentials are separate from production. The recorder is read-only, so run it against production. Demo is only for testing auth.

**Auth (REST and WS handshake)**
- Headers: `KALSHI-ACCESS-KEY`, `KALSHI-ACCESS-TIMESTAMP` (milliseconds), `KALSHI-ACCESS-SIGNATURE` (base64).
- String to sign: `timestamp + METHOD + path`, path from the API root, query string stripped. For WS: `timestamp + "GET" + "/trade-api/ws/v2"`.
- Ed25519 keys are the default (sign bytes directly). RSA keys use RSA-PSS, SHA-256, MGF1 SHA-256, salt length 32. Detect key type from the parsed key, not the PEM header.

**Rate limits (Basic tier)**
- 200 read tokens/s, most requests cost 10 tokens, so about 20 requests/s. Read bucket holds 3 seconds of budget.
- 200 concurrent WS connections.
- Throttle the client to 5 requests/s. That is plenty.

**REST endpoints used**
- `GET /markets?series_ticker=KXGOLD15M&status=...&limit=1000&cursor=...` (status: `unopened`, `open`, `closed`, `settled`; one at a time)
- `GET /series/{series_ticker}/markets/{ticker}/candlesticks?start_ts&end_ts&period_interval=1` returns `end_period_ts`, `yes_bid` OHLC, `yes_ask` OHLC, `price` OHLC, `volume_fp`, `open_interest_fp`
- `GET /markets/trades?ticker&min_ts&max_ts&limit=1000&cursor` returns `trade_id`, `ticker`, `count_fp`, `yes_price_dollars`, `no_price_dollars`, `taker_outcome_side`, `taker_book_side`, `created_time`, `is_block_trade`
- `GET /markets/{ticker}/orderbook` for spot-check validation only
- `GET /historical/cutoff`, `GET /historical/markets`, `GET /historical/markets/{ticker}/candlesticks`, `GET /historical/trades` for data older than the cutoff timestamps. The cutoffs advance over time, so always call `/historical/cutoff` first and route each request to the live or historical endpoint.

**WebSocket channels used**
| Channel | Market filter | Notes |
|---|---|---|
| `orderbook_delta` | Required: `market_ticker` or `market_tickers`. No series-level subscribe | Auth required. First message is `orderbook_snapshot` (`yes_dollars_fp`, `no_dollars_fp` arrays of `[price, size]` strings), then `orderbook_delta` (`price_dollars`, `delta_fp`, `side`, `ts_ms`, `clock`). Optional param `update_interval_ms` (0, 100, 1000): use 0 |
| `trade` | Optional | `trade_id`, `yes_price_dollars`, `count_fp`, `taker_outcome_side`, `taker_book_side`, `ts_ms` |
| `ticker` | Optional | About once per second per changed market. Best bid/ask, sizes, volume, open interest |
| `market_lifecycle_v2` | Not supported (exchange-wide firehose) | Events: `created`, `activated`, `deactivated`, `close_date_updated`, `determined`, `settled`. Filter client-side on prefix `KXGOLD15M` |

**WS mechanics**
- Commands are JSON: `{"id": n, "cmd": "subscribe", "params": {"channels": [...], "market_tickers": [...]}}`.
- One subscription per channel per connection. Change the market set with `update_subscription` and actions `add_markets` / `delete_markets`. Action `get_snapshot` returns a fresh book snapshot.
- `seq` counts messages per subscription. A jump means a missed message. `clock` is the exchange-side ordering key and is comparable across connections.
- Kalshi sends a Ping frame (body `heartbeat`) after 10 seconds without data. Reply with Pong. The Python `websockets` library does this automatically.
- Errors arrive as `{"type": "error", "msg": {"code": n, "msg": "..."}}`.
- Ignore unknown message types and fields instead of crashing. Kalshi adds fields without notice.

**Book semantics**
- The book holds bids only, on both sides. Best YES ask = 1 minus best NO bid.
- Prices and sizes are fixed-point strings (dollars, contract counts with 2 decimals). Subpenny prices exist. Never parse into floats. Keep the raw string, and store derived prices as integers in 1/10,000 of a dollar.

**Contract facts**
- One market per 15-minute window, weekdays roughly around the clock, dark on weekends. Do not parse times out of tickers. Use `open_time` and `close_time` from the market object.

---

## 4. Step 0: things to verify before writing real code

These could not be confirmed from docs alone. The builder should run a short script and record the answers in `docs/step0-findings.md`.

1. Fetch 3 settled `KXGOLD15M` markets. Confirm `floor_strike` and `expiration_value` are populated, and note their precision.
2. Does the next window's market appear as `unopened` before it opens? How many seconds ahead? (Decides whether we can pre-subscribe.)
3. Does `GET /historical/markets` accept `series_ticker`? If not, find the supported filter.
4. Do public market-data REST endpoints work without auth? (Sign all requests regardless.)
5. What `orderbook_delta` sends by default for `update_interval_ms`, and that 0 is accepted.
6. Exact payload of `market_lifecycle_v2` `determined` and `settled` events (the published schema was truncated).
7. Batch candlestick limits (reported as 100 tickers and 10,000 candles per call, unconfirmed).
8. Actual session edges: last window Friday, first window Sunday or Monday, any daily maintenance gap.
9. Count of settled windows since launch.
10. Which gold feed adapter is usable (section 6.4).
11. Kalshi's API and data terms: confirm personal research storage is permitted.

---

## 5. Architecture

Single Python 3.12 asyncio process for live capture, plus two batch jobs.

```
                 +--------------------+
 Kalshi REST --> | market_discovery   | --(tickers to add/remove)--+
                 +--------------------+                            |
                                                                   v
 Kalshi WS ----> | kalshi_ws_collector (book, trades, ticker, lifecycle) |
 Gold feed ----> | gold_collector (pluggable adapter)                    |
                                |
                                v   bounded asyncio.Queue
                 +--------------------+
                 | raw_writer         | --> raw/*.jsonl.zst (append-only, hourly files)
                 +--------------------+
                 | health_monitor     | --> health.json, alerts, daily report
                 +--------------------+

 Batch: backfill  (REST history -> raw + parquet)
 Batch: compact   (raw -> typed Parquet tables -> derived tables -> offsite sync)
```

**Design rules**
1. **Raw first.** Every inbound message is written verbatim with `recv_ts_ns` (from `time.time_ns()`) before any parsing. Typed tables are always rebuildable from raw.
2. **Never block the socket.** Collectors only stamp and enqueue. Parsing and disk I/O happen in the writer or in batch.
3. **Crash safe.** Append-only files, one complete JSON line per message, flush at least every second, rotate hourly. A crash loses at most one second.
4. **Every gap is recorded.** Disconnects, seq jumps, stale feeds, and restarts are written to an `events` stream so the backtester can exclude affected windows.
5. **Read-only.** No order or portfolio endpoints anywhere in the code.

---

## 6. Components

### 6.1 `auth`
- Loads key ID and private key path from environment. Key file permissions 600. Never log headers or key material.
- `sign(method, path) -> headers`. Supports Ed25519 and RSA-PSS.

### 6.2 `kalshi_rest`
- `httpx.AsyncClient`, token-bucket limiter at 5 requests/s, retry with exponential backoff and jitter on 429 and 5xx, cursor pagination helper.
- Routes to live or historical endpoints using `/historical/cutoff`.

### 6.3 `market_discovery`
- Every 20 seconds: list `KXGOLD15M` markets with status `open` and `unopened`.
- Also consumes `market_lifecycle_v2` events for faster reaction.
- Emits `add_markets` as soon as a market is listed, and `delete_markets` 60 seconds after its `close_time`.
- Writes every market object it sees to raw. After a market settles, refetches it once to capture `result`, `expiration_value`, and `settlement_ts`.
- When no market is open (weekend), idle quietly and suppress stale-feed alerts.

### 6.4 `gold_collector`
One interface, several adapters, selected by config. More than one may run at once.

```
class GoldFeed(Protocol):
    name: str
    async def stream(self) -> AsyncIterator[GoldTick]: ...

GoldTick: source, recv_ts_ns, source_ts_ms, bid | None, ask | None, price
```

| Adapter | Feed | Cost | Role |
|---|---|---|---|
| `kalshi_pyth` | Kalshi `pyth_value` channel, tickers `Metal.Index.GOLD/USD` and `Metal.XAU/USD` | USD 1,000/month after a 7-day free trial | The actual settlement index. Use only for the planned basis study |
| `pyth_direct` | Pyth API with an API key (Hermes requires a key since 2026-08-26) | Check key tiers and whether the gold index is entitled | Preferred free candidate. Verify in Step 0 |
| `broker_stream` | A broker streaming XAU/USD quote (for example a practice-account pricing stream) | Usually free | Fallback, and the feed the live bot may end up using |

Build the interface and at least one free adapter in v1. Build `kalshi_pyth` too, but leave it disabled by config.

### 6.5 `kalshi_ws_collector`
- One connection, four subscriptions: `orderbook_delta` (dynamic market set, `update_interval_ms: 0`), `trade`, `ticker`, `market_lifecycle_v2`. For `trade` and `ticker`, pass the same market list if supported, otherwise filter client-side.
- Tracks `seq` per `sid`. On a jump: write a `seq_gap` event, send `get_snapshot` for the affected tickers, write a `resync` event when the snapshot arrives.
- Reconnect with exponential backoff (1 s doubling to 60 s). On reconnect, resubscribe to all currently open markets. Write `disconnect` and `reconnect` events with timestamps.
- Watchdog: if no data message and no Ping for 30 seconds while a market is open, force a reconnect.

### 6.6 `raw_writer`
- Layout: `data/raw/{stream}/date=YYYY-MM-DD/hour=HH/part-{start_ts}.jsonl.zst`, streams: `kalshi_ws`, `kalshi_rest`, `gold_{source}`, `events`.
- Line format: `{"recv_ts_ns": int, "conn_id": str, "raw": <original message>}`.
- Use `orjson` and streaming `zstandard`. Flush every second. Close and rotate on the hour.
- If the queue exceeds a high-water mark, write a `backpressure` event. Never drop silently.

### 6.7 `compact` (batch, hourly or nightly)
Converts closed raw files into typed Parquet (zstd), partitioned by date.

| Table | Key columns |
|---|---|
| `markets` | ticker, event_ticker, open_time, close_time, floor_strike, expiration_value, result, status, settlement_ts, volume, open_interest |
| `book_events` | recv_ts_ns, exch_ts_ms, sending_ts_ms, ticker, sid, seq, clock, kind (snapshot or delta), side, price_1e4, size_or_delta_1e2 |
| `trades` | recv_ts_ns, exch_ts_ms, trade_id, ticker, yes_price_1e4, count_1e2, taker_outcome_side, taker_book_side, is_block_trade |
| `ticker` | recv_ts_ns, exch_ts_ms, ticker, yes_bid, yes_ask, bid_size, ask_size, volume, open_interest |
| `gold_ticks` | recv_ts_ns, source, source_ts_ms, bid, ask, price |
| `candles_1m` | ticker, end_period_ts, yes_bid OHLC, yes_ask OHLC, price OHLC, volume, open_interest |
| `events` | ts_ns, type, ticker, detail |

Then builds two derived tables for modeling:

- **`windows`**: one row per market. Strike K, settlement value, result, open and close times, data-quality flags (`complete_book`, `gap_seconds`, `gold_feed_coverage`), gold feed price at open and close, and the difference between the feed and Kalshi's `floor_strike` / `expiration_value`.
- **`book_top_1s`**: one row per market per second. Best YES bid and ask with sizes, depth within 5 cents on each side, mid, seconds to close, K, and the latest gold price as-of that second (as-of join on `recv_ts_ns`, never look ahead).

Final step: sync `data/` to offsite object storage (rclone or equivalent).

### 6.8 `backfill` (batch, run once, resumable)
1. Call `/historical/cutoff`.
2. Page all settled `KXGOLD15M` markets from live and historical endpoints. Save raw.
3. For each market: 1-minute candles from open to close (batch endpoint where possible), then all trades (paginate to an empty cursor).
4. Gold: download Dukascopy XAU/USD ticks for the same date range, throttled, cached per hour file.
5. Checkpoint per market so a rerun skips finished work. Run `compact` at the end.

Expected size: about 10,000 to 30,000 REST calls, 1 to 2 hours at 5 requests/s.

### 6.9 `health_monitor`
- Writes `health.json` every 10 seconds: connection state, last message age per stream, open markets, queue depth, disk free.
- Alerts (one configurable webhook): process restart, feed stale more than 30 s during an open market, seq gap, disk under 15 percent, a window ending with `complete_book = false`.
- Daily report: windows captured vs listed, gaps, message counts, latency percentiles (`recv_ts` minus exchange `ts_ms`, p50 and p99), bytes written.

### 6.10 CLI
`recorder run`, `recorder backfill`, `recorder compact`, `recorder verify --date`, `recorder status`.

---

## 7. Stack and deployment

- Python 3.12, `uv` for the environment. Libraries: `websockets`, `httpx`, `cryptography`, `orjson`, `zstandard`, `pyarrow`, `polars`, `duckdb`, `pydantic-settings`, `structlog`, `pytest`.
- Config in `config.toml`, secrets in environment variables. `.env` and key files in `.gitignore`.
- Runs as a `systemd` service (or Docker with restart policy) on an always-on Linux host. A laptop is not acceptable because it sleeps.
- Host: small VPS, 2 GB RAM, 80 GB disk, US East region as a starting assumption. Clock sync with `chrony`. Log the measured clock offset in the daily report.
- Storage estimate: a vendor's full L2 archive for this series is about 29 GB compressed for about 99 days, so plan for roughly 0.3 GB per trading day of raw data, 6 to 8 GB per month. Keep raw offsite forever, keep 30 days locally.

---

## 8. Milestones and definition of done

| # | Milestone | Done when |
|---|---|---|
| M0 | Step 0 verification script | `docs/step0-findings.md` answers all 11 questions |
| M1 | `auth` + `kalshi_rest` | Signed request succeeds. Unit tests cover signing for both key types and pagination |
| M2 | `backfill` | All settled windows since launch are in `markets`, `candles_1m`, `trades`. Rerun is a no-op. Row counts reported |
| M3 | Live WS capture, raw only | 24 h unattended run on production. Every listed window has a snapshot and deltas in raw |
| M4 | Gap handling + reconnect | Killing the network for 60 s produces `disconnect`, `reconnect`, and `resync` events and capture resumes without restart |
| M5 | Gold adapter(s) | Ticks recorded continuously during open markets. Coverage reported per window |
| M6 | `compact` + derived tables | `windows` and `book_top_1s` build from raw for any date. Rebuild is deterministic |
| M7 | `health_monitor` + deployment | Service survives reboot. Alerts fire in a forced-failure test. Daily report arrives |
| M8 | 5-trading-day soak | Acceptance tests below all pass |

**Acceptance tests (`recorder verify`)**
1. **Coverage:** at least 99 percent of listed windows over 5 trading days have `complete_book = true`.
2. **Book correctness:** reconstructed best bid and ask match a REST `GET /markets/{ticker}/orderbook` spot check (taken a few times per window) in at least 99.9 percent of checks, compared at matching `clock` or within 1 second.
3. **Trade completeness:** for every settled window, the set of recorded `trade_id`s equals the set from `GET /markets/trades`.
4. **Candle consistency:** 1-minute best bid/ask closes derived from our book match Kalshi's candle closes in at least 99 percent of minutes.
5. **Gold basis:** for each window, compare our feed at open and close with Kalshi's `floor_strike` and `expiration_value`. Report the distribution of differences, and the share of windows where our feed's up/down sign matches the settled result. Target at least 99 percent. (A public tracker reported a spot quote matching 244 of 244 windows.)
6. **Stability:** zero unhandled exceptions, memory flat over 72 hours.
7. **Optional cross-check:** compare one overlapping day against DepthFeed's free 7-day data.

---

## 9. Planned one-time basis study (after M8)

The settlement index is only streamed through Kalshi's paid `pyth_value` feed, which has a 7-day free trial.

1. Wait until the recorder has passed M8.
2. Start the trial on a Sunday evening, enable the `kalshi_pyth` adapter, and record `Metal.Index.GOLD/USD` and `Metal.XAU/USD` alongside the free feed for the full trading week.
3. Cancel before day 7.
4. Output: tick-level basis between the free feed and the index, especially in the final 60 seconds of each window. This tells us how much model error comes from using a proxy feed.

This is Emir's decision to trigger, since it involves a billing relationship.

---

## 10. Decisions Emir needs to make before the build

1. **Host:** which always-on machine or VPS.
2. **Gold feed:** which free adapter to build first (depends on Step 0 item 10).
3. **Alert channel:** webhook target for alerts and the daily report.
4. **Offsite storage:** which bucket or drive for raw data.
5. **Kalshi API key:** create one production key for the recorder only. Use a read-only scope if Kalshi offers one.

---

## 11. Prompt to hand to the builder

> Build the tool described in `data-recorder-build-spec.md`. Work milestone by milestone (M0 to M8) and stop after each one to show me what you verified. Start with M0: write the Step 0 script, run it, and record the findings before designing anything that depends on them. If a finding contradicts the spec, tell me and propose the change instead of working around it. Hard rules: the code must never call an order or portfolio endpoint; every inbound message is written raw with a local receive timestamp before parsing; prices and sizes are never parsed into floats; unknown message types and fields are ignored, not fatal; every disconnect or sequence gap is written to the events stream. Write tests for signing, pagination, book reconstruction from snapshot plus deltas, and gap recovery. I will supply the API key, host, gold feed choice, alert webhook, and storage target when you ask for them.

---

## 12. Sources

- Kalshi docs: [index](https://docs.kalshi.com/llms.txt), [historical data](https://docs.kalshi.com/getting_started/historical_data.md), [rate limits](https://docs.kalshi.com/getting_started/rate_limits.md), [API keys](https://docs.kalshi.com/getting_started/api_keys.md), [environments](https://docs.kalshi.com/getting_started/api_environments.md), [WebSocket quick start](https://docs.kalshi.com/getting_started/quick_start_websockets.md), [orderbook updates](https://docs.kalshi.com/websockets/orderbook-updates.md), [public trades](https://docs.kalshi.com/websockets/public-trades.md), [market ticker](https://docs.kalshi.com/websockets/market-ticker.md), [Pyth value feed](https://docs.kalshi.com/websockets/pyth-value), [AsyncAPI spec](https://docs.kalshi.com/asyncapi.yaml), [get markets](https://docs.kalshi.com/api-reference/market/get-markets.md), [get trades](https://docs.kalshi.com/api-reference/market/get-trades.md), [get candlesticks](https://docs.kalshi.com/api-reference/market/get-market-candlesticks.md)
- Vendors: [CryptoStruct KXGOLD15M](https://cryptostruct.com/prediction-markets/kalshi-kxgold15m), [DepthFeed source comparison](https://depthfeed.com/kalshi-historical-data), [Predexon](https://predexon.com/data/kalshi), [Lychee](https://lycheedata.com/kalshi-historical-data), [Probalytics](https://www.probalytics.io/orderbook)
- Gold data: [Pyth historical data docs](https://docs.pyth.network/price-feeds/use-historical-price-data), [Pyth Terminal metals](https://app.pyth.com/explore/metals), [tick-vault (Dukascopy)](https://keyhankamyar.github.io/posts/tickvault-introduction/), [dukascopy-python](https://pypi.org/project/dukascopy-python/)
- Contract mechanics: [KXGOLD15M settlement](https://predictionmarketspicks.com/articles/kalshi-gold-silver-15-minute-markets), [Gold Edge 15-Min](https://predictionmarketspicks.com/tools/gold-edge-15m)
