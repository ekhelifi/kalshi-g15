"""Turn data/raw into clean Parquet tables in data/clean, then verify them.

  .venv/bin/python scripts/build_tables.py          (gold)
  .venv/bin/python scripts/build_tables.py silver   (silver_windows, silver_minutes, silver_1m)

windows.parquet  one row per settled window
minutes.parquet  one row per window per minute (bid/ask/trade prices)
gold_1m.parquet  Dukascopy gold, one row per minute

Prices are integers: contracts in 1/10,000 dollar, strikes in cents.
The gold table is keyed by end_ts, the moment the minute is complete and knowable.
"""
from __future__ import annotations

import json
import lzma
import struct
import sys
from datetime import date, datetime, timezone
from decimal import Decimal, InvalidOperation
from pathlib import Path

import polars as pl

ROOT = Path(__file__).resolve().parents[1]
RAW, CLEAN = ROOT / "data" / "raw", ROOT / "data" / "clean"
SILVER = sys.argv[1:] == ["silver"]
KDIR, DDIR = ("kalshi-silver", "dukascopy-silver") if SILVER else ("kalshi", "dukascopy")
# strikes are stored as integers: gold in cents, silver checked for finer precision below
STRIKE_SCALE = 10_000 if SILVER else 100


def split_of(open_ts: int) -> str:
    """PLAN.md decision D2, by Eastern date. Gaps between periods are left out on purpose."""
    from zoneinfo import ZoneInfo

    d = datetime.fromtimestamp(open_ts, ZoneInfo("America/New_York")).date()
    for name, a, b in (
        ("train", date(2026, 7, 31), date(2026, 10, 31)),
        ("tune", date(2026, 11, 1), date(2026, 11, 20)),
        ("holdout", date(2026, 11, 22), date(2026, 12, 18)),
    ):
        if a <= d <= b:
            return name
    return "unused"


def epoch(s: str) -> int:
    return int(datetime.fromisoformat(s.replace("Z", "+00:00")).timestamp())


def scaled(v, k: int) -> int | None:
    if v in (None, ""):
        return None
    try:
        return int((Decimal(str(v)) * k).to_integral_value())
    except InvalidOperation:  # one silver window published "Yes" as its settlement price
        print("not a number, treated as missing:", v)
        return None


def pick(d: dict, name: str):
    """Live bodies say close_dollars / volume_fp, historical ones close / volume."""
    for key in (name, f"{name}_dollars", f"{name}_fp"):
        if key in d:
            return d[key]
    return None


def build_windows() -> pl.DataFrame:
    markets = {}
    for f in sorted((RAW / KDIR / "markets").glob("[hl]*.json")):
        for m in json.loads(f.read_bytes(), parse_float=Decimal)["markets"]:
            markets[m["ticker"]] = m
    rows = []
    for t, m in markets.items():
        if m.get("result") not in ("yes", "no"):
            continue
        o = epoch(m["open_time"])
        rows.append({
            "ticker": t, "open_ts": o, "close_ts": epoch(m["close_time"]),
            "strike_c": scaled(m.get("floor_strike"), STRIKE_SCALE), "settle_c": scaled(m.get("expiration_value"), STRIKE_SCALE),
            "yes": m["result"] == "yes", "volume": float(m.get("volume_fp") or 0), "split": split_of(o),
        })
    return pl.DataFrame(rows).sort("open_ts")


def build_minutes(windows: pl.DataFrame) -> pl.DataFrame:
    opens = dict(windows.select("ticker", "open_ts").iter_rows())
    rows, seen = [], set()
    with (RAW / KDIR / "candles.jsonl").open("rb") as f:
        for line in f:
            rec = json.loads(line)
            t = rec["ticker"]
            if t in seen or t not in opens:
                continue
            seen.add(t)
            for c in json.loads(rec["body"], parse_float=Decimal)["candlesticks"]:
                row = {"ticker": t, "end_ts": c["end_period_ts"], "minute": (c["end_period_ts"] - opens[t]) // 60, "source": rec["source"]}
                for side, short in (("yes_bid", "bid"), ("yes_ask", "ask"), ("price", "px")):
                    for k in ("open", "high", "low", "close"):
                        row[f"{short}_{k}"] = scaled(pick(c.get(side) or {}, k), 10_000)
                row["volume"] = float(pick(c, "volume") or 0)
                row["open_interest"] = float(pick(c, "open_interest") or 0)
                rows.append(row)
    return pl.DataFrame(rows, infer_schema_length=None).sort("end_ts", "ticker")


def build_gold() -> pl.DataFrame:
    sides = {}
    for side in ("BID", "ASK"):
        rows = []
        for f in sorted((RAW / DDIR / side).glob("2*.bi5")):
            raw = f.read_bytes()
            if not raw:
                continue
            day = int(datetime.combine(date.fromisoformat(f.stem), datetime.min.time(), timezone.utc).timestamp())
            for sec, o, c, lo, hi, vol in struct.iter_unpack(">5if", lzma.decompress(raw)):
                rows.append((day + sec + 60, o, hi, lo, c, vol))
        s = side.lower()
        sides[s] = pl.DataFrame(rows, schema=["end_ts", *(f"{s}_{k}_m" for k in ("open", "high", "low", "close")), f"{s}_vol"], orient="row")
    g = sides["bid"].join(sides["ask"], on="end_ts", how="inner").sort("end_ts")
    # zero volume on both sides marks filler minutes when the market is shut
    return g.with_columns(
        ((pl.col("bid_close_m") + pl.col("ask_close_m")) / 2000).alias("mid"),
        ((pl.col("bid_vol") + pl.col("ask_vol")) > 0).alias("traded"),
    )


def main() -> None:
    CLEAN.mkdir(parents=True, exist_ok=True)
    w = build_windows()
    m = build_minutes(w)
    g = build_gold()
    per = m.group_by("ticker").agg(pl.len().alias("candles"))
    w = w.join(per, on="ticker", how="left").with_columns(pl.col("candles").fill_null(0))
    w = w.with_columns(((pl.col("volume") > 0) & pl.col("strike_c").is_not_null() & pl.col("settle_c").is_not_null() & (pl.col("candles") == 15)).alias("usable"))
    for name, df in ((("silver_" if SILVER else "") + "windows", w), (("silver_" if SILVER else "") + "minutes", m), ("silver_1m" if SILVER else "gold_1m", g)):
        df.write_parquet(CLEAN / f"{name}.parquet", compression="zstd")

    print("rows: windows", w.height, "| minutes", m.height, "| gold", g.height)
    print("windows with result", w.height, "| usable", w["usable"].sum(), "| no volume", (w["volume"] <= 0).sum(),
          "| no strike", w["strike_c"].null_count(), "| not 15 candles", (w["candles"] != 15).sum(), "| no candles", (w["candles"] == 0).sum())
    print(w.filter("usable").group_by("split").agg(pl.len().alias("windows"), pl.col("open_ts").min()).sort("open_ts"))
    both = w.filter(pl.col("strike_c").is_not_null() & pl.col("settle_c").is_not_null())
    wrong = both.filter((pl.col("settle_c") >= pl.col("strike_c")) != pl.col("yes"))
    print("settle >= strike disagrees with Kalshi result:", wrong.height, "of", both.height, wrong["ticker"].to_list()[:10])
    print("ties:", both.filter(pl.col("settle_c") == pl.col("strike_c")).height)
    mu = m.join(w.filter("usable").select("ticker"), on="ticker")
    print("crossed or missing quotes:", mu.filter(pl.col("bid_close") > pl.col("ask_close")).height, mu.filter(pl.col("bid_close").is_null() | pl.col("ask_close").is_null()).height,
          "| minute range", mu["minute"].min(), mu["minute"].max(), "| duplicates", mu.height - mu.select("ticker", "minute").n_unique())
    print("median spread by source (1/10000 $):", mu.filter(pl.col("minute").is_between(2, 14)).group_by("source").agg((pl.col("ask_close") - pl.col("bid_close")).median()).rows())

    # gold feed vs settlement, training period only
    px = g.filter("traded").select("end_ts", "mid")
    j = (w.filter(pl.col("usable") & (pl.col("split") == "train"))
         .join(px.rename({"end_ts": "open_ts", "mid": "g0"}), on="open_ts", how="left")
         .join(px.rename({"end_ts": "close_ts", "mid": "g1"}), on="close_ts", how="left"))
    k = j.drop_nulls(["g0", "g1"]).with_columns(
        (1e4 * (pl.col("g1") / pl.col("g0")).log()).alias("gold_bps"),
        (1e4 * (pl.col("settle_c") / pl.col("strike_c")).log()).alias("kalshi_bps"),
        (pl.col("g1") - pl.col("settle_c") / STRIKE_SCALE).alias("level"),
    ).with_columns((pl.col("gold_bps") - pl.col("kalshi_bps")).alias("err"))
    agree = ((k["gold_bps"] >= 0) == k["yes"]).mean()
    print(f"{'silver' if SILVER else 'gold'} feed check (train): matched {k.height} of {j.height} windows, direction agrees {agree:.4f}, "
          f"error median |bps| {k['err'].abs().median():.2f}, p95 {k['err'].abs().quantile(.95):.2f}, sd {k['err'].std():.2f}, "
          f"corr {k.select(pl.corr('gold_bps', 'kalshi_bps')).item():.4f}, level gap median ${k['level'].median():.2f} sd {k['level'].std():.2f}")


if __name__ == "__main__":
    main()
