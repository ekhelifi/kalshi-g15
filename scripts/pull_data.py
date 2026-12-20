"""Download raw data for the Kalshi gold and silver 15-minute markets. Public, read-only endpoints. Safe to stop and rerun.

  .venv/bin/python scripts/pull_data.py kalshi
  .venv/bin/python scripts/pull_data.py gold
  (and kalshi-silver, silver)

Writes to data/raw/ (gitignored). Bodies are stored exactly as received.
"""
from __future__ import annotations

import json
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parents[1]
RAW = ROOT / "data" / "raw"
KALSHI = "https://external-api.kalshi.com/trade-api/v2"
START, END = date(2026, 7, 31), date(2026, 12, 18)


class Limiter:
    def __init__(self, per_second: float) -> None:
        self.gap, self.next, self.lock = 1 / per_second, 0.0, threading.Lock()

    def wait(self) -> None:
        with self.lock:
            now = time.monotonic()
            at = max(now, self.next)
            self.next = at + self.gap
        time.sleep(max(0.0, at - now))


def fetch(client: httpx.Client, limiter: Limiter, url: str, params: dict | None = None, tries: int = 7) -> httpx.Response:
    last = "?"
    for attempt in range(tries):
        limiter.wait()
        try:
            r = client.get(url, params=params)
            if r.status_code == 200 or r.status_code in (400, 401, 403, 404):
                return r
            last = str(r.status_code)
        except httpx.HTTPError as e:
            last = repr(e)
        time.sleep(min(60, 2**attempt))
    raise RuntimeError(f"gave up on {url}: {last}")


def epoch(s: str) -> int:
    return int(datetime.fromisoformat(s.replace("Z", "+00:00")).timestamp())


def pull_kalshi(series: str = "KXGOLD15M", folder: str = "kalshi") -> None:
    out = RAW / folder
    (out / "markets").mkdir(parents=True, exist_ok=True)
    client, limiter = httpx.Client(timeout=30), Limiter(8)
    cutoff = json.loads(fetch(client, limiter, f"{KALSHI}/historical/cutoff").content)["market_settled_ts"]

    markets: dict[str, dict] = {}
    for tag, path, extra in (
        ("historical", "/historical/markets", {}),
        ("live", "/markets", {"status": "settled"}),
    ):
        cursor, page = "", 0
        while True:
            params = {"series_ticker": series, "limit": 1000, **extra, **({"cursor": cursor} if cursor else {})}
            r = fetch(client, limiter, KALSHI + path, params)
            r.raise_for_status()
            (out / "markets" / f"{tag}-{page:03d}.json").write_bytes(r.content)
            body = json.loads(r.content)
            for m in body["markets"]:
                markets[m["ticker"]] = m
            cursor, page = body.get("cursor") or "", page + 1
            if not cursor:
                break

    target = out / "candles.jsonl"
    done = set()
    if target.exists():
        good = []
        for line in target.read_bytes().splitlines():
            try:
                done.add(json.loads(line)["ticker"])
                good.append(line)
            except ValueError:
                pass  # line cut short by an interruption: refetch it
        target.write_bytes(b"".join(x + b"\n" for x in good))
    todo = [m for t, m in sorted(markets.items(), key=lambda kv: kv[1]["close_time"]) if m.get("result") in ("yes", "no") and t not in done]
    print(f"markets {len(markets)}, candles on disk {len(done)}, to fetch {len(todo)}, cutoff {cutoff}", flush=True)

    lock, n, failed = threading.Lock(), 0, []
    with target.open("ab") as f:

        def one(m: dict) -> None:
            nonlocal n
            t = m["ticker"]
            old = m["close_time"] < cutoff
            base = f"/historical/markets/{t}" if old else f"/series/{series}/markets/{t}"
            params = {"start_ts": epoch(m["open_time"]), "end_ts": epoch(m["close_time"]), "period_interval": 1}
            try:
                r = fetch(client, limiter, f"{KALSHI}{base}/candlesticks", params)
            except RuntimeError as e:
                failed.append((t, str(e)))
                return
            if r.status_code != 200:
                failed.append((t, r.status_code))
                return
            row = json.dumps({"ticker": t, "source": "historical" if old else "live", "body": r.text}).encode() + b"\n"
            with lock:
                f.write(row)
                n += 1
                if n % 250 == 0:
                    f.flush()
                    print(f"  {n}/{len(todo)}", flush=True)

        with ThreadPoolExecutor(4) as pool:
            list(pool.map(one, todo))
    print(f"kalshi done: fetched {n}, failed {len(failed)} {failed[:10]}", flush=True)


def pull_gold(symbol: str = "XAUUSD", folder: str = "dukascopy") -> None:
    days = [START + timedelta(i) for i in range((END - START).days + 1)]
    days = [d for d in days if d.weekday() != 5]  # closed on Saturdays

    def side(name: str) -> None:
        out = RAW / folder / name
        out.mkdir(parents=True, exist_ok=True)
        client = httpx.Client(timeout=60, headers={"User-Agent": "Mozilla/5.0"})
        limiter = Limiter(1)
        for i, d in enumerate(days):
            path = out / f"{d}.bi5"
            if path.exists():
                continue
            # Dukascopy months count from zero
            url = f"https://datafeed.dukascopy.com/datafeed/{symbol}/{d.year}/{d.month - 1:02d}/{d.day:02d}/{name}_candles_min_1.bi5"
            try:
                r = fetch(client, limiter, url)
                if r.status_code == 200:
                    path.write_bytes(r.content)
                else:
                    print(f"  {name} {d}: http {r.status_code}", flush=True)
            except RuntimeError as e:
                print(f"  {name} {d}: {e}", flush=True)
            if i % 20 == 0:
                print(f"  {name} {i + 1}/{len(days)}", flush=True)
        print(f"{symbol} {name} done: {len([p for p in out.glob('2*.bi5')])} of {len(days)} files", flush=True)

    with ThreadPoolExecutor(2) as pool:
        list(pool.map(side, ("BID", "ASK")))


if __name__ == "__main__":
    {
        "kalshi": pull_kalshi,
        "gold": pull_gold,
        "kalshi-silver": lambda: pull_kalshi("KXSILVER15M", "kalshi-silver"),
        "silver": lambda: pull_gold("XAGUSD", "dukascopy-silver"),
    }[sys.argv[1]]()
