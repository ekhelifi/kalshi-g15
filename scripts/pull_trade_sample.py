"""Every trade in the last five minutes of a random sample of TRAINING windows. Public, read-only. Safe to rerun.

  .venv/bin/python scripts/pull_trade_sample.py 400
"""
import json
import sys
import threading
from concurrent.futures import ThreadPoolExecutor

import httpx
import polars as pl

from pull_data import KALSHI, RAW, ROOT, Limiter, fetch

n = int(sys.argv[1]) if len(sys.argv) > 1 else 400
w = pl.read_parquet(ROOT / "data/clean/windows.parquet").filter(pl.col("usable") & (pl.col("split") == "train")).sort("ticker")
w = w.sample(n=n, seed=20261220, shuffle=True)
out = RAW / "kalshi" / "trades_last5_sample.jsonl"
done = {json.loads(x)["ticker"] for x in out.open("rb")} if out.exists() else set()
client, limiter, lock = httpx.Client(timeout=30), Limiter(6), threading.Lock()
cutoff = json.loads(fetch(client, limiter, f"{KALSHI}/historical/cutoff").content)["trades_created_ts"]
from pull_data import epoch

with out.open("ab") as f:
    def one(row):
        t, close = row
        path = "/historical/trades" if close < epoch(cutoff) else "/markets/trades"
        trades, cursor = [], ""
        while True:
            p = {"ticker": t, "min_ts": close - 300, "max_ts": close, "limit": 1000, **({"cursor": cursor} if cursor else {})}
            r = fetch(client, limiter, KALSHI + path, p)
            r.raise_for_status()
            b = json.loads(r.content)
            trades += b["trades"]
            cursor = b.get("cursor") or ""
            if not cursor:
                break
        with lock:
            f.write(json.dumps({"ticker": t, "trades": trades}).encode() + b"\n")
    with ThreadPoolExecutor(4) as pool:
        list(pool.map(one, [r for r in w.select("ticker", "close_ts").iter_rows() if r[0] not in done]))
print("windows on disk", sum(1 for _ in out.open("rb")))
