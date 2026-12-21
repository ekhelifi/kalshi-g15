"""Paper trading for the frozen residual model on Kalshi's gold 15-minute market. No orders are ever sent.

  .venv/bin/python scripts/paper.py freeze    once: fit and save the model, record fingerprints (done Dec 20, 2026, start moved to Dec 21 before any window was scored)
  .venv/bin/python scripts/paper.py check     score the rule with the frozen model on Sep 1 to Nov 20, to compare with the backtest
  .venv/bin/python scripts/paper.py update    any day after: download new windows, score them, print the running result

Fixed at the freeze, before any window it will score existed:
  model      chance of YES = Kalshi's mid price, corrected towards the five-year gold network (residual_history.py):
             log-odds = log-odds(mid) + WEIGHT x (log-odds(network) - log-odds(mid)). The network and WEIGHT are saved in
             results/paper_model.pkl. WEIGHT was learned once on gold and silver, Aug 1 to Nov 20, and is never refit.
  windows    gold only, opening at or after Dec 21, 2026, 18:00 ET. Nov 22 to Dec 18 stays closed: only gold prices
             from Dec 10 on are read, as the look-back the inputs need.
  trade      end of minutes 2 to 9, first minute where chance - ask - fee >= 2 cents, bought at the next minute's opening ask,
             held to settlement, one trade per window, 1 contract. Same 1-minute candles as the backtest.
  decision   judged once, on the first 1,000 trades: 95% interval above zero -> trade small (PLAN D9); average above zero ->
             keep paper trading; otherwise stop. Stop early if the whole interval is below zero on the first 500 trades.
"""
from __future__ import annotations

import hashlib
import json
import pickle
import subprocess
import sys
import time
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

import numpy as np
import polars as pl

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import build_tables as b  # noqa: E402
import pair  # noqa: E402
import pull_data as pd_  # noqa: E402

ET = ZoneInfo("America/New_York")
START = int(datetime(2026, 12, 21, 18, 0, tzinfo=ET).timestamp())
LOOKBACK_FROM = date(2026, 12, 10)
END = None  # no upper limit; set only to replay already-opened days through this pipeline as a test
SERIES, MARGIN = "KXGOLD15M", 2.0
MODEL = ROOT / "results" / "paper_model.pkl"
FREEZE = ROOT / "results" / "paper_freeze.json"
OUT = ROOT / "data" / "paper"
KDIR, DDIR = "paper-kalshi", "paper-dukascopy"
FROZEN = ["scripts/paper.py", "scripts/train_history.py", "scripts/residual_model.py", "scripts/residual_history.py", "scripts/build_tables.py",
          "scripts/pull_data.py", "scripts/explore.py", "scripts/pair.py", "tests/test_paper.py", "uv.lock", "results/paper_model.pkl"]
logit = lambda p: np.log(p / (1 - p))
sigmoid = lambda x: 1 / (1 + np.exp(-np.clip(x, -30, 30)))


def digest(f: str) -> str:
    return hashlib.sha256((ROOT / f).read_bytes()).hexdigest()


if __name__ == "__main__":
    sys.modules.setdefault("paper", sys.modules["__main__"])   # so the saved model refers to paper.Frozen


class Frozen:
    """The saved network (three seeds, averaged with the mirror image) plus the blend weight."""

    def __init__(self, nets, sea, weight):
        self.nets, self.sea, self.weight = nets, sea, weight


    def network(self, x):
        import train_history as h
        return np.mean([h.both_ways(lambda u: m.predict_proba(u)[:, 1], x) for m in self.nets], axis=0)


Frozen.__module__ = "paper"


def freeze():
    if FREEZE.exists():
        sys.exit("already frozen; the frozen model cannot be changed")
    import residual_model as r
    import train_history as h
    from sklearn.neural_network import MLPClassifier
    from sklearn.pipeline import make_pipeline
    from sklearn.preprocessing import StandardScaler

    # exactly residual_history.five_year_chances, with the fitted networks kept
    rng = np.random.default_rng(1)
    new = pl.read_parquet(b.CLEAN / "gold_1m.parquet").filter(pl.col("end_ts") <= h.day_ts(h.K1))
    g = h.Gold(pl.concat([pl.read_parquet(h.HIST).select(new.columns), new]))
    cut = h.day_ts(h.K0) - 86400
    sea = g.season(cut)
    x, y, *_ = h.examples(g, sea, 0, cut, rng, h.SAMPLE)
    fx, fy = h.flip(x, y, rng)
    nets = [make_pipeline(StandardScaler(), MLPClassifier((64, 32), alpha=1e-4, batch_size=2048, learning_rate_init=1e-3, max_iter=8, random_state=s)).fit(fx, fy)
            for s in range(h.SEEDS)]
    model = Frozen(nets, sea, None)

    # one weight, learned once on gold and silver, Aug 1 to Nov 20
    M, T = r.build()
    c5 = np.full(T.height, np.nan)
    for k in ("gold", "silver"):
        mine = (T["metal"] == k).to_numpy()
        G = g if k == "gold" else h.Gold(pl.read_parquet(b.CLEAN / "silver_1m.parquet").filter(pl.col("end_ts") <= h.day_ts(h.K1)))
        c5[mine] = ask(G, model, T.filter(pl.Series(mine)))
    ok = np.isfinite(c5)
    T, c5 = T.filter(pl.Series(ok)), c5[ok]
    off = T["off"].to_numpy()
    gap = logit(np.clip(c5, .01, .99)) - off
    c, sd = r.fit(gap[:, None], off, T["yes"].cast(pl.Float64).to_numpy(), (T["metal"] + T["ticker"]).to_numpy())
    model.weight = float(c[0] / sd[0])
    MODEL.write_bytes(pickle.dumps(model))
    FREEZE.write_text(json.dumps({"frozen": time.strftime("%Y-%m-%d %H:%M:%S %Z"), "first_window": START, "weight": model.weight,
                                  "sha256": {f: digest(f) for f in FROZEN}}, indent=1) + "\n")
    print(f"weight {model.weight:.4f}, saved {MODEL.relative_to(ROOT)} and {FREEZE.relative_to(ROOT)}")


def load_frozen() -> Frozen:
    f = json.loads(FREEZE.read_text())
    changed = [k for k, v in f["sha256"].items() if digest(k) != v]
    if changed:
        sys.exit(f"changed since the freeze, so this would no longer be a fair test: {changed}")
    return pickle.loads(MODEL.read_bytes())


def ask(G, model: Frozen, q: pl.DataFrame) -> np.ndarray:
    """The network's chance for each (open_ts, minute) row; NaN where gold's inputs are incomplete."""
    o, k = q["open_ts"].to_numpy(), q["minute"].to_numpy()
    i0, now = G.at(o), G.at(o + 60 * k)
    ok = (i0 >= 0) & (now >= 0)
    out = np.full(o.size, np.nan)
    if ok.any():
        X, good = G.inputs(i0[ok], now[ok], k[ok], model.sea)
        v = np.full(ok.sum(), np.nan)
        if good.any():
            v[good] = model.network(X[good])
        out[ok] = v
    return out


def prepare(w: pl.DataFrame, m: pl.DataFrame) -> pl.DataFrame:
    """Kalshi minutes with the signal and fill prices, as in explore.load()."""
    et = pl.from_epoch("open_ts").dt.replace_time_zone("UTC").dt.convert_time_zone("America/New_York")
    w = w.with_columns((et + pl.duration(hours=6)).dt.date().cast(pl.Utf8).alias("day"), et.dt.strftime("%Y-%m").alias("month"))
    m = m.join(w.select("ticker", "open_ts", "yes", "day", "month"), on="ticker").sort("open_ts", "minute")
    return m.with_columns(
        (pl.col("bid_close") / 1e4).alias("bid"), (pl.col("ask_close") / 1e4).alias("ask"),
        *((pl.col(c).shift(-1).over("ticker") / 1e4).alias(a) for c, a in (("bid_open", "n_bid"), ("ask_open", "n_ask"), ("bid_close", "l_bid"), ("ask_close", "l_ask"))),
    )


def score(m: pl.DataFrame, net_chance: np.ndarray, weight: float) -> pl.DataFrame:
    """m: prepared minutes 2 to 9 with valid quotes, in the same order as net_chance. Returns one row per trade."""
    mid = ((m["bid"] + m["ask"]) / 2).to_numpy()
    off = logit(np.clip(mid, .01, .99))
    c = sigmoid(off + weight * (logit(np.clip(net_chance, .01, .99)) - off))
    q = m.with_columns(pl.Series("mid", mid), pl.Series("c", c), pl.Series("network", net_chance)).filter(pl.col("c").is_finite())
    parts = []
    for side, sig, fill, late, win, p in (
        ("yes", pl.col("ask"), pl.col("n_ask"), pl.col("l_ask"), pl.col("yes"), pl.col("c")),
        ("no", 1 - pl.col("bid"), 1 - pl.col("n_bid"), 1 - pl.col("l_bid"), ~pl.col("yes"), 1 - pl.col("c")),
    ):
        parts.append(q.select("ticker", "open_ts", "day", "month", "minute", "mid", "network", "c", pl.lit(side).alias("side"),
                              sig.alias("sig"), fill.alias("fill"), late.alias("late"), win.cast(pl.Float64).alias("win"), p.alias("p")))
    t = pl.concat(parts).filter((pl.col("sig") > 0) & (pl.col("sig") < 1) & (pl.col("fill") > 0) & (pl.col("fill") < 1))
    net = lambda col: 100 * (pl.col("win") - pl.col(col) - 0.07 * pl.col(col) * (1 - pl.col(col)))
    t = t.with_columns((100 * (pl.col("p") - pl.col("sig") - 0.07 * pl.col("sig") * (1 - pl.col("sig")))).alias("claimed"),
                       net("fill").alias("net"), pl.when((pl.col("late") > 0) & (pl.col("late") < 1)).then(net("late")).alias("net_late"))
    t = t.filter(pl.col("claimed") >= MARGIN).sort("minute", "claimed", descending=[False, True]).unique("ticker", keep="first", maintain_order=True)
    return t.sort("open_ts")


def live_rows(m: pl.DataFrame) -> pl.DataFrame:
    return m.filter(pl.col("minute").is_between(2, 9) & pl.col("bid").is_not_null() & pl.col("ask").is_not_null() & (pl.col("ask") > pl.col("bid")))


def gold_feed(extra: pl.DataFrame | None):
    import train_history as h
    new = pl.read_parquet(b.CLEAN / "gold_1m.parquet")
    parts = [pl.read_parquet(h.HIST).select(new.columns)]
    if extra is None:
        parts.append(new.filter(pl.col("end_ts") <= h.day_ts(h.K1)))
    else:
        parts.append(extra.select(new.columns))
    return h.Gold(pl.concat(parts))


def check():
    """The frozen model and this file's trade code on Sep 1 to Nov 20 (already opened), next to residual_history's backtest."""
    model = load_frozen()
    w = pl.read_parquet(b.CLEAN / "windows.parquet").filter(pl.col("usable") & pl.col("split").is_in(["train", "tune"]) & (pl.col("open_ts") >= int(datetime(2026, 9, 1, tzinfo=ET).timestamp())))
    m = live_rows(prepare(w, pl.read_parquet(b.CLEAN / "minutes.parquet")))
    t = score(m, ask(gold_feed(None), model, m), model.weight)
    print(f"frozen model, Sep 1 to Nov 20, gold: {pair.show(pair.S(t))} | late {pair.show(pair.S(t, 'net_late'))} | months",
          [pair.show(pair.S(t.filter(pl.col("month") == u))) for u in ("2026-09", "2026-10", "2026-11")])
    return t


def download():
    """New settled gold windows since START, their 1-minute candles, and Dukascopy gold from LOOKBACK_FROM to yesterday."""
    import httpx
    t0 = time.monotonic()
    client, lim = httpx.Client(timeout=30), pd_.Limiter(8)
    K = pd_.KALSHI
    cutoff = json.loads(pd_.fetch(client, lim, f"{K}/historical/cutoff").content)["market_settled_ts"]
    mdir = b.RAW / KDIR / "markets"
    mdir.mkdir(parents=True, exist_ok=True)
    markets = {}
    for tag, path, extra in (("historical", "/historical/markets", {}), ("live", "/markets", {"status": "settled"})):
        cursor, page = "", 0
        while True:
            params = {"series_ticker": SERIES, "limit": 1000, "min_close_ts": START, **extra, **({"cursor": cursor} if cursor else {})}
            r = pd_.fetch(client, lim, K + path, params)
            r.raise_for_status()
            body = json.loads(r.content)
            keep = [x for x in body["markets"] if START <= pd_.epoch(x["open_time"]) < (END or 2 ** 40)]
            (mdir / f"{tag}-{page:03d}.json").write_text(json.dumps({"markets": keep}))
            markets.update({x["ticker"]: x for x in keep})
            cursor, page = body.get("cursor") or "", page + 1
            if not cursor:
                break
        for old in mdir.glob(f"{tag}-*.json"):
            if int(old.stem.split("-")[1]) >= page:
                old.unlink()
    target = b.RAW / KDIR / "candles.jsonl"
    done, good = set(), []
    for line in target.read_bytes().splitlines() if target.exists() else []:
        try:
            done.add(json.loads(line)["ticker"])
            good.append(line)
        except ValueError:
            pass  # line cut short by an interruption: refetch it
    target.write_bytes(b"".join(x + b"\n" for x in good))
    todo = [x for t, x in markets.items() if x.get("result") in ("yes", "no") and t not in done]
    with target.open("ab") as f:
        for x in todo:
            old = x["close_time"] < cutoff
            base = f"/historical/markets/{x['ticker']}" if old else f"/series/{SERIES}/markets/{x['ticker']}"
            r = pd_.fetch(client, lim, f"{K}{base}/candlesticks", {"start_ts": pd_.epoch(x["open_time"]), "end_ts": pd_.epoch(x["close_time"]), "period_interval": 1})
            if r.status_code == 200:
                f.write(json.dumps({"ticker": x["ticker"], "source": "historical" if old else "live", "body": r.text}).encode() + b"\n")
    print(f"kalshi ({time.monotonic() - t0:.0f} s): {len(markets)} windows since the start, {len(todo)} new candle sets", flush=True)

    today = datetime.now(timezone.utc).date()
    days = [LOOKBACK_FROM + timedelta(i) for i in range((today - LOOKBACK_FROM).days)]
    dl = httpx.Client(timeout=60, headers={"User-Agent": "Mozilla/5.0"})
    missing = []
    for side in ("BID", "ASK"):
        out = b.RAW / DDIR / side
        out.mkdir(parents=True, exist_ok=True)
        for d in days:
            p = out / f"{d}.bi5"
            if d.weekday() == 5 or p.exists():
                continue
            try:
                r = pd_.fetch(dl, pd_.Limiter(1), f"https://datafeed.dukascopy.com/datafeed/XAUUSD/{d.year}/{d.month - 1:02d}/{d.day:02d}/{side}_candles_min_1.bi5", tries=4)
            except RuntimeError as err:
                missing.append(f"{side} {d}")
                print(f"  skipped for now, retried next run: {err}", flush=True)
                continue
            if r.status_code != 200:
                missing.append(f"{side} {d}")
            elif r.content:
                p.write_bytes(r.content)
    print(f"gold ({time.monotonic() - t0:.0f} s): days {LOOKBACK_FROM} to {today - timedelta(1)}, missing {missing or 'none'}", flush=True)
    return missing


def decision(t: pl.DataFrame) -> str:
    """Judged on the first 500 and first 1,000 trades only, so that later runs cannot give luck another chance."""
    t = t.sort("open_ts")
    if t.height >= 500:
        s = pair.S(t.head(500))
        if s["mean"] + s["ci"] < 0:
            return "DECISION: stop early, the whole interval is below zero on the first 500 trades"
    if t.height >= 1000:
        s = pair.S(t.head(1000))
        return "DECISION: " + ("trade small" if s["mean"] - s["ci"] > 0 else "keep paper trading" if s["mean"] > 0 else "stop")
    return f"no decision yet: {1000 - t.height} trades to go (about {(1000 - t.height) / 33:.0f} weeks)"


def update():
    model = load_frozen()
    if download():
        print("some gold days are missing; scores nothing until a rerun fetches them")
        return
    b.KDIR, b.DDIR = KDIR, DDIR
    settled = [x for f in (b.RAW / KDIR / "markets").glob("[hl]*.json") for x in json.loads(f.read_text())["markets"] if x.get("result") in ("yes", "no")]
    if not settled or not (b.RAW / KDIR / "candles.jsonl").exists():
        print("no settled windows yet")
        return
    w = b.build_windows().filter((pl.col("open_ts") >= START) & (pl.col("open_ts") < (END or 2 ** 40)))
    m = b.build_minutes(w)
    per = m.group_by("ticker").agg(pl.len().alias("candles"))
    w = w.join(per, on="ticker", how="left").with_columns(pl.col("candles").fill_null(0))
    w = w.filter((pl.col("volume") > 0) & pl.col("strike_c").is_not_null() & pl.col("settle_c").is_not_null() & (pl.col("candles") == 15))
    assert w["open_ts"].min() >= START
    m = live_rows(prepare(w, m))
    t = score(m, ask(gold_feed(b.build_gold()), model, m), model.weight)
    OUT.mkdir(parents=True, exist_ok=True)
    t.write_parquet(OUT / "trades.parquet")
    t.write_csv(OUT / "trades.csv")
    s = pair.S(t)
    print(f"windows scored {w.height}, latest opened {datetime.fromtimestamp(int(w['open_ts'].max()), ET):%Y-%m-%d %H:%M ET}")
    print(f"paper trades {s['n']}: {pair.show(s)} cents per contract | filled 60 s later {pair.show(pair.S(t, 'net_late'))} | total ${t['net'].sum() / 100:+.2f} at 1 contract")
    print(decision(t))


if __name__ == "__main__":
    {"freeze": freeze, "check": check, "update": update}[sys.argv[1]]()
