"""Is the 'up or down at the start' accuracy from train_history.py real, or a quirk of our price feed?

  .venv/bin/python scripts/direction_check.py

If the starting price has a small blip, the next price tends to undo it. A model can 'predict' that on our feed, but Kalshi
settles on a different gold price, so the blip cannot be traded. Checks, fixed before seeing any result:
  A  same question, but the inputs stop one minute BEFORE the starting price (blips cannot leak in)
  B  Aug 1 to Nov 20, scored on our feed and on Kalshi's actual results
  C  profit from buying the model's side, all windows and its surest fifth (cutoff set on Aug 2025 to Jul 2026)
Real only if B on Kalshi's results beats 51.75% in the surest fifth AND C makes money there with its interval above zero.
"""
import json
import warnings

warnings.filterwarnings("ignore")
import numpy as np
import polars as pl

import backtest as bt
import build_tables as b
import explore as e
import pair
import train_history as h
from compare_models import day_ts


def rows(g, sea, lo, hi, quarter, lag, rng=None):
    i0 = np.flatnonzero((g.t >= lo) & (g.t + 900 < hi) & ((g.t % 900 == 0) | (not quarter)))
    end, seen = g.at(g.t[i0] + 900), g.at(g.t[i0] - 60 * lag)
    ok = (end >= 0) & (seen >= 0)
    i0, end, seen = i0[ok], end[ok], seen[ok]
    if rng is not None and i0.size > h.SAMPLE:
        k = rng.choice(i0.size, h.SAMPLE, replace=False)
        i0, end, seen = i0[k], end[k], seen[k]
    x, good = g.inputs(seen, seen, np.zeros(i0.size, int), sea)
    good &= g.p[end] != g.p[i0]
    return x[good], (g.p[end] > g.p[i0])[good].astype(int), i0[good]


def main():
    rng = np.random.default_rng(1)
    new = pl.read_parquet(b.CLEAN / "gold_1m.parquet").filter(pl.col("end_ts") <= day_ts(h.K1))
    g = h.Gold(pl.concat([pl.read_parquet(h.HIST).select(new.columns), new]))
    w, m = (pl.concat(x) for x in zip(*[bt.load("gold", s) for s in ("train", "tune")]))
    w = w.filter(pl.col("open_ts") >= day_ts(h.K0)).select("ticker", "open_ts", "day", "month", "yes")
    assert w["open_ts"].max() < day_ts(h.K1)
    m = m.sort("open_ts", "minute")
    ask = m.filter(pl.col("minute") == 1).select("ticker", (pl.col("ask_open") / 1e4).alias("a0"), (pl.col("bid_open") / 1e4).alias("b0"), pl.col("n_ask").alias("a1"), pl.col("n_bid").alias("b1"))
    out = {}
    for name in ("Boosted trees", "Neural network"):
        for lag in (0, 1):
            cut = day_ts(h.SPLIT) - 86400
            x, y, _ = rows(g, g.season(cut), 0, cut, False, lag, rng)
            f = h.learners()[name](*h.flip(x, y, rng), None)
            xt, yt, it = rows(g, g.season(cut), day_ts(h.SPLIT), day_ts(h.END_HIST), True, lag)
            p = f(xt)
            lim = np.quantile(np.abs(p - .5), .8)
            d = pl.DataFrame({"day": (g.t[it] + 7200) // 86400, "v": 100. * ((p > .5) == (yt == 1)), "c": np.abs(p - .5)})
            r = {"last year": pair.S(d, "v"), "last year, surest": pair.S(d.filter(pl.col("c") >= lim), "v")}
            cut = day_ts(h.K0) - 86400
            x, y, _ = rows(g, g.season(cut), 0, cut, False, lag, rng)
            f = h.learners()[name](*h.flip(x, y, rng), None)
            xk, yk, ik = rows(g, g.season(cut), day_ts(h.K0), day_ts(h.K1), True, lag)
            q = w.join(pl.DataFrame({"open_ts": g.t[ik], "p": f(xk), "up": yk == 1}), on="open_ts").join(ask, on="ticker", how="left")
            up = pl.col("p") > .5
            cost = lambda a, bb: pl.when(up).then(a).otherwise(1 - pl.col(bb))
            q = q.with_columns((100 * (up == pl.col("up")).cast(pl.Float64)).alias("ours"), (100 * (up == pl.col("yes")).cast(pl.Float64)).alias("kalshi"), (up == pl.col("yes")).cast(pl.Float64).alias("win"), cost(pl.col("a0"), "b0").alias("c0"), cost(pl.col("a1"), "b1").alias("c1"))
            q = q.with_columns(*(pl.when(pl.col(c).is_between(.01, .99)).then(100 * (pl.col("win") - pl.col(c) - .07 * pl.col(c) * (1 - pl.col(c)))).alias("net " + c) for c in ("c0", "c1")))
            print(f"\n{name}, inputs stop {'at the start' if lag == 0 else 'one minute before the start'}")
            print("  A last year, our feed        all", pair.show(r["last year"]), "| surest fifth", pair.show(r["last year, surest"]))
            s = q.filter((pl.col("p") - .5).abs() >= lim)
            for lab, z in (("all", q), ("surest", s)):
                r[lab] = {c: pair.S(z, c) for c in ("ours", "kalshi", "net c0", "net c1")}
                print(f"  B Aug to Nov 20 {lab:7s} our feed {pair.show(r[lab]['ours'])} | Kalshi's results {pair.show(r[lab]['kalshi'])}")
                print(f"  C profit        {lab:7s} at the first quote {pair.show(r[lab]['net c0'])} (paid {z['c0'].mean():.3f}) | one minute in {pair.show(r[lab]['net c1'])} (paid {z['c1'].mean():.3f}) | months", [pair.show(pair.S(z.filter(pl.col('month') == u), 'net c1')) for u in ("2026-08", "2026-09", "2026-10", "2026-11")])
            out[f"{name} lag {lag}"] = r
    (e.OUT / "direction_check.json").write_text(json.dumps(out, indent=1))


if __name__ == "__main__":
    main()
