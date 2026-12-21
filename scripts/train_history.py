"""Train on five years of gold (Aug 2021 to Jul 30, 2026), then test on Kalshi's gold market, Aug 1 to Nov 20, 2026.

  .venv/bin/python scripts/train_history.py table    build data/clean/gold_history_1m.parquet from the raw files
  .venv/bin/python scripts/train_history.py          train, choose, test

Fixed before seeing any result:
  question     what is the chance gold finishes at or above its starting price, given everything up to this minute?
  learning     gold prices only, never Kalshi's. Learn from Aug 2021 to Jul 2025, choose the model on Aug 2025 to Jul 2026
               by prediction error (log loss), then refit the chosen one on all five years
  trading      first minute from 2 to 9 where chance - ask - fee >= 2 cents, next minute's opening ask, held to settlement
  pass         ALL of: gold profit above zero in Aug, Sep, Oct and Nov; its 95% interval above zero; at least 200 trades;
               and the same model, unchanged, above zero on silver
Also shown, but cannot pass: the old rule, and the old rule kept only when the model agrees.
Note: the choice of inputs was shaped by earlier work on these same Kalshi months. The models themselves never saw them.
"""
import json
import math
import os
import sys
import warnings

os.environ.setdefault("PYTHONWARNINGS", "ignore")
for v in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "VECLIB_MAXIMUM_THREADS"):
    os.environ.setdefault(v, "4")
warnings.filterwarnings("ignore")
import numpy as np
import polars as pl
from sklearn.ensemble import HistGradientBoostingClassifier, HistGradientBoostingRegressor
from sklearn.linear_model import LogisticRegression
from sklearn.neural_network import MLPClassifier
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler

import build_tables as b
import explore as e
import pair
from compare_models import day_ts

HIST = b.CLEAN / "gold_history_1m.parquet"
SPLIT, END_HIST, K0, K1 = "2025-08-01", "2026-07-31", "2026-08-01", "2026-11-21"
MARGIN, SEEDS, SAMPLE = 2.0, 3, 1_200_000

# direction inputs flip sign when gold's path is turned upside down, the others do not
DIRECTION = ["lead / movement left", "last 1 min", "last 5 min", "last 15 min", "last 60 min", "last day"]
SETTING = ["minutes left", "volatility, last hour", "last 10 min vs hour", "last 4 hours vs hour", "last day vs hour", "last week vs hour",
           "high-low range, last 10 min", "usual movement ahead vs last hour", "minutes since reopening", "hour (sin)", "hour (cos)", "size of lead"]


class Gold:
    """Minutes that traded, in order. Every number at row i uses rows up to i only."""

    def __init__(self, d: pl.DataFrame):
        d = d.filter("traded").unique("end_ts").sort("end_ts")
        self.t = d["end_ts"].to_numpy()
        self.p = 1e4 * np.log(d["mid"].to_numpy())
        hi, lo = (d["bid_high_m"] + d["ask_high_m"]).to_numpy(), (d["bid_low_m"] + d["ask_low_m"]).to_numpy()
        rng = 1e4 * np.log(hi / lo)
        gap = np.diff(self.t, prepend=self.t[0] - 10 ** 6)
        self.r = np.where(gap == 60, np.diff(self.p, prepend=self.p[0]), np.nan)
        ok = np.isfinite(self.r)
        c2, c, cr = (np.r_[0., np.cumsum(v)] for v in (np.where(ok, self.r, 0) ** 2, ok, rng))
        i = np.arange(self.t.size)

        def vol(w):
            a = np.maximum(0, i + 1 - w)
            n = c[i + 1] - c[a]
            return np.sqrt(np.where(n >= w / 2, (c2[i + 1] - c2[a]) / np.maximum(n, 1), np.nan))
        self.v = {w: vol(w) for w in (10, 60, 240, 1380, 6900)}
        self.range10 = (cr[i + 1] - cr[np.maximum(0, i - 9)]) / np.minimum(10, i + 1)
        start = np.where(gap > 1800, i, 0)
        self.since = (self.t - self.t[np.maximum.accumulate(start)]) / 60
        et = pl.select(pl.from_epoch(pl.Series(self.t)).dt.replace_time_zone("UTC").dt.convert_time_zone("America/New_York")).to_series()
        self.minute = (et.dt.hour().cast(pl.Int32) * 60 + et.dt.minute().cast(pl.Int32)).to_numpy()

    def at(self, ts):
        i = np.minimum(np.searchsorted(self.t, ts), self.t.size - 1)
        return np.where(self.t[i] == ts, i, -1)

    def season(self, upto):
        """How lively each 5 minutes of the day usually is, relative to that day's volatility, learned before `upto`."""
        x = (self.r / self.v[1380]) ** 2
        ok = np.isfinite(x) & (self.t < upto)
        s, n = (np.bincount(self.minute[ok] // 5, weights=w, minlength=288) for w in (np.minimum(x[ok], 100), np.ones(ok.sum())))
        m = np.where(n > 200, s / np.maximum(n, 1), 1.0)
        return np.r_[0., np.cumsum(np.repeat(np.tile(m, 2), 5))]           # running total over two days of minutes

    def inputs(self, i0, i, k, sea):
        """i0: row of the window's start. i: row now. k: minutes gone. Returns inputs and which rows are complete."""
        p, s60, left = self.p, self.v[60][i], 15 - k
        back = lambda m: np.where(self.t[i] - self.t[np.maximum(0, i - m)] <= 60 * m + 7200, p[i] - p[np.maximum(0, i - m)], np.nan)
        a = self.minute[i] + 1440                                           # minutes of the day, shifted so that "an hour ago" exists
        a = np.where(a >= 2880 - 16, a - 1440, a)
        ahead = (sea[a + 1 + left] - sea[a + 1]) / left                     # the minutes still to come
        past = (sea[a + 1] - sea[a - 59]) / 60                              # the last hour, this minute included
        z = np.clip((p[i] - p[i0]) / (s60 * np.sqrt(left)), -8, 8)
        h = 2 * math.pi * self.minute[i] / 1440
        x = np.column_stack([
            z, *(np.clip(back(m) / (s60 * math.sqrt(m)), -8, 8) for m in (1, 5, 15, 60)), np.clip(np.nan_to_num(p[i] - p[np.maximum(0, i - 1380)]) / (self.v[1380][i] * 37), -8, 8),
            left, np.log(s60), *(np.log(np.maximum(self.v[w][i], .02) / s60) for w in (10, 240, 1380, 6900)), np.log(np.maximum(self.range10[i], .02) / s60),
            .5 * np.log(ahead / past), np.minimum(self.since[i], 600), np.sin(h), np.cos(h), np.abs(z)])
        return x.astype(np.float32), np.isfinite(x).all(axis=1) & (s60 > 0)


def examples(g, sea, lo, hi, rng, n=None, quarter=False):
    """Rows (start, now, k, result) with the whole 15 minutes inside [lo, hi)."""
    i0 = np.flatnonzero((g.t >= lo) & (g.t + 900 < hi))
    if quarter:
        i0 = i0[g.t[i0] % 900 == 0]
    end = g.at(g.t[i0] + 900)
    i0, end = i0[end >= 0], end[end >= 0]
    if quarter:
        k = np.tile(np.arange(2, 10), i0.size)
        i0, end = np.repeat(i0, 8), np.repeat(end, 8)
    else:
        if n and i0.size > n:
            pick = np.sort(rng.choice(i0.size, n, replace=False))
            i0, end = i0[pick], end[pick]
        k = rng.integers(1, 15, i0.size)
    now = g.at(g.t[i0] + 60 * k)
    ok = now >= 0
    i0, end, k, now = i0[ok], end[ok], k[ok], now[ok]
    x, good = g.inputs(i0, now, k, sea)
    move = (g.p[end] - g.p[now])[good]
    return x[good], (g.p[end] >= g.p[i0])[good].astype(int), move, i0[good], now[good]


def flip(x, y, rng):
    """Turn a random half upside down, so that the models cannot learn 'gold usually rises'."""
    f = rng.random(y.size) < .5
    x, y = x.copy(), np.where(f, 1 - y, y)
    x[f, :len(DIRECTION)] *= -1
    return x, y


def both_ways(predict, x):
    """Average the answer with the answer for the mirror image, so up and down are treated alike."""
    m = x.copy()
    m[:, :len(DIRECTION)] *= -1
    return (predict(x) + 1 - predict(m)) / 2


cdf = np.vectorize(lambda v: .5 * (1 + math.erf(v / math.sqrt(2))))


class Better:
    """Formula with a learned forecast of how far gold will still move."""

    def fit(self, x, y, move, seed=0):
        left = x[:, len(DIRECTION)]
        self.m = HistGradientBoostingRegressor(loss="squared_error", max_iter=200, learning_rate=.06, max_leaf_nodes=31, min_samples_leaf=1000, random_state=seed)
        t = np.minimum((move / (np.exp(x[:, len(DIRECTION) + 1]) * np.sqrt(left))) ** 2, 60)
        self.m.fit(x[:, len(DIRECTION):], t)
        return self

    def ratio(self, x):
        return np.sqrt(np.maximum(self.m.predict(x[:, len(DIRECTION):]), .02))

    def __call__(self, x):
        return cdf(x[:, 0] / self.ratio(x))


def learners():
    def wrap(make, seeds=1):
        def train(x, y, move):
            ms = [make(s).fit(x, y) for s in range(seeds)]
            return lambda q: np.mean([both_ways(lambda u: m.predict_proba(u)[:, 1], q) for m in ms], axis=0)
        return train
    return {
        "Formula, last hour's volatility": lambda x, y, move: lambda q: cdf(q[:, 0]),
        "Formula, learned volatility": lambda x, y, move: Better().fit(x, y, move),
        "Simple model": wrap(lambda s: make_pipeline(StandardScaler(), LogisticRegression(max_iter=300))),
        "Boosted trees": wrap(lambda s: HistGradientBoostingClassifier(max_iter=300, learning_rate=.05, max_leaf_nodes=31, min_samples_leaf=1000, l2_regularization=1., random_state=s)),
        "Neural network": wrap(lambda s: make_pipeline(StandardScaler(), MLPClassifier((64, 32), alpha=1e-4, batch_size=2048, learning_rate_init=1e-3, max_iter=8, random_state=s)), SEEDS),
    }


def loss(y, p):
    p = np.clip(p, .001, .999)
    return -(y * np.log(p) + (1 - y) * np.log(1 - p))


def direction(g, sea, rng):
    """Separate question: up or down, asked at the start of the window. Learn on the first four years, score on the fifth."""
    def rows(lo, hi, quarter):
        i0 = np.flatnonzero((g.t >= lo) & (g.t + 900 < hi) & ((g.t % 900 == 0) | (not quarter)))
        end = g.at(g.t[i0] + 900)
        i0, end = i0[end >= 0], end[end >= 0]
        if i0.size > SAMPLE:
            pick = rng.choice(i0.size, SAMPLE, replace=False)
            i0, end = i0[pick], end[pick]
        x, ok = g.inputs(i0, i0, np.zeros(i0.size, int), sea)
        ok &= g.p[end] != g.p[i0]
        return x[ok], (g.p[end] > g.p[i0])[ok].astype(int), i0[ok]
    x, y, _ = rows(0, day_ts(SPLIT) - 86400, False)
    xt, yt, it = rows(day_ts(SPLIT), day_ts(END_HIST), True)
    out = {}
    L = learners()
    for n in ("Simple model", "Boosted trees", "Neural network"):
        p = L[n](*flip(x, y, rng), None)(xt)
        d = pl.DataFrame({"day": (g.t[it] + 7200) // 86400, "v": 100. * ((p > .5) == (yt == 1)), "c": np.abs(p - .5)})
        out[n] = {"all": pair.S(d, "v"), "surest fifth": pair.S(d.filter(pl.col("c") >= d["c"].quantile(.8)), "v")}
        print(f"  {n:16s} right {pair.show(out[n]['all'])} | surest fifth {pair.show(out[n]['surest fifth'])}", flush=True)
    return out


def table():
    b.DDIR = "dukascopy-history"
    h = b.build_gold()
    assert h["end_ts"].max() <= day_ts(END_HIST) + 86400
    h.write_parquet(HIST, compression="zstd")
    t = h.filter("traded")
    print("minutes", h.height, "traded", t.height, "| first and last", t.select(pl.from_epoch(pl.col("end_ts").min()).alias("a"), pl.from_epoch(pl.col("end_ts").max()).alias("b")).rows()[0])
    print("by year: traded minutes, days, lowest, highest price", t.group_by(pl.from_epoch("end_ts").dt.year().alias("y")).agg(pl.len(), pl.from_epoch("end_ts").dt.date().n_unique().alias("d"), pl.col("mid").min().round(0).alias("lo"), pl.col("mid").max().round(0).alias("hi")).sort("y").rows())
    print("crossed quotes", t.filter(pl.col("bid_close_m") > pl.col("ask_close_m")).height, "| duplicates", h.height - h["end_ts"].n_unique(), "| 1-minute jumps over 1%", t.sort("end_ts").select(((pl.col("mid") / pl.col("mid").shift(1)).log().abs() > .01) & (pl.col("end_ts") - pl.col("end_ts").shift(1) == 60)).sum().item())


def main():
    rng = np.random.default_rng(1)
    new = pl.read_parquet(b.CLEAN / "gold_1m.parquet").filter(pl.col("end_ts") <= day_ts(K1))
    old = pl.read_parquet(HIST)
    g = Gold(pl.concat([old.select(new.columns), new]))
    out = {}

    print("1. choose the model: learn Aug 2021 to Jul 2025, score Aug 2025 to Jul 2026", flush=True)
    cut = day_ts(SPLIT) - 86400
    sea = g.season(cut)
    x, y, mv, *_ = examples(g, sea, 0, cut, rng, SAMPLE)
    xv, yv, _, iv, _ = examples(g, sea, day_ts(SPLIT), day_ts(END_HIST), rng, quarter=True)
    dayv = (g.t[iv] + 7200) // 86400
    fx, fy = flip(x, y, rng)
    print(f"  learned from {y.size:,} examples, scored {np.unique(iv).size:,} quarter-hour windows", flush=True)
    out["choice"], base, fitted = {}, None, {}
    for n, train in learners().items():
        f = train(x, y, mv) if n.startswith("Formula") else train(fx, fy, None)
        fitted[n] = f
        l = loss(yv, f(xv))
        base = l if base is None else base
        out["choice"][n] = {"log_loss": float(l.mean()), "gain_x1000": pair.S(pl.DataFrame({"day": dayv, "v": 1000 * (base - l)}), "v")}
        print(f"  {n:34s} {l.mean():.5f} | better than the first formula x1000 {pair.show(out['choice'][n]['gain_x1000'])}", flush=True)
    best = min(out["choice"], key=lambda n: out["choice"][n]["log_loss"])
    out["best"] = best
    print("  chosen:", best)

    print("2. which inputs matter (how much worse the chosen model gets when one is shuffled, x1000)")
    sub = rng.choice(yv.size, min(yv.size, 60000), replace=False)
    ref = loss(yv[sub], fitted[best](xv[sub])).mean()
    imp = {}
    for j, n in enumerate(DIRECTION + SETTING):
        q = xv[sub].copy()
        q[:, j] = rng.permutation(q[:, j])
        imp[n] = float(1000 * (loss(yv[sub], fitted[best](q)).mean() - ref))
    out["inputs"] = dict(sorted(imp.items(), key=lambda kv: -kv[1]))
    for n, v in out["inputs"].items():
        print(f"  {n:36s} {v:+.2f}")

    print("3. up or down, asked at the start of the window", flush=True)
    out["direction"] = direction(g, sea, rng)

    print("4. Kalshi, Aug 1 to Nov 20. Refit on all five years", flush=True)
    cut = day_ts(K0) - 86400
    sea = g.season(cut)
    x, y, mv, *_ = examples(g, sea, 0, cut, rng, SAMPLE)
    final = learners()[best](x, y, mv) if best.startswith("Formula") else learners()[best](*flip(x, y, rng), None)
    import backtest as bt
    out["kalshi"] = {}
    for metal in ("gold", "silver"):
        G = g if metal == "gold" else Gold(pl.read_parquet(b.CLEAN / "silver_1m.parquet").filter(pl.col("end_ts") <= day_ts(K1)))
        m = pl.concat([bt.load(metal, s)[1] for s in ("train", "tune")]).sort("open_ts", "minute")
        assert m["open_ts"].max() < day_ts(K1)
        q = m.filter(pl.col("minute").is_between(2, 9) & (pl.col("open_ts") >= day_ts(K0))).select("ticker", "open_ts", "day", "month", "minute", "yes", ((pl.col("bid") + pl.col("ask")) / 2).alias("mid"))
        o, k = q["open_ts"].to_numpy(), q["minute"].to_numpy()
        i0, now = G.at(o), G.at(o + 60 * k)
        ok = (i0 >= 0) & (now >= 0)
        q, i0, now, k = q.filter(pl.Series(ok)), i0[ok], now[ok], k[ok]
        X, good = G.inputs(i0, now, k, sea)
        q = q.filter(pl.Series(good)).with_columns(pl.Series("c", final(X[good])), pl.Series("f", cdf(X[good][:, 0])))
        yy = q["yes"].cast(pl.Int32).to_numpy()
        lk, lm, lf = (loss(yy, q[c].to_numpy()) for c in ("mid", "c", "f"))
        dd = q.with_columns(pl.Series("v", 1000 * (lk - lm)))
        R = {"log_loss": {"Kalshi": float(lk.mean()), "model": float(lm.mean()), "formula": float(lf.mean())}, "gain_x1000": pair.S(dd, "v")}
        print(f"  {metal}: log loss Kalshi {lk.mean():.4f}, model {lm.mean():.4f}, old formula {lf.mean():.4f} | model better than Kalshi x1000 {pair.show(R['gain_x1000'])}")
        t = e.trades(m).join(q.select("ticker", "minute", "c"), on=["ticker", "minute"])
        p = pl.when(pl.col("side") == "yes").then("c").otherwise(1 - pl.col("c"))
        t = t.with_columns((100 * (p - pl.col("sig") - .07 * pl.col("sig") * (1 - pl.col("sig")))).alias("claimed"))
        rule = pair.rule(t, pair.leads(m, pair.feed(metal)))
        picks = {"MODEL": t.filter(pl.col("claimed") >= MARGIN).sort("minute", "claimed", descending=[False, True]).unique("ticker", keep="first", maintain_order=True),
                 "old rule": rule, "rule, model agrees": rule.filter(pl.col("claimed") > 0), "rule, model disagrees": rule.filter(pl.col("claimed") <= 0)}
        for n, s in picks.items():
            f = pl.col("fill") + .01
            R[n] = {**pair.S(s), "late": pair.S(s, "net_late"), "worse": pair.S(s.with_columns((100 * (pl.col("win") - f - .07 * f * (1 - f))).alias("x")), "x"), "win": s["win"].mean(), "paid": s["fill"].mean(),
                    "month": {u: pair.S(s.filter(pl.col("month") == u)) for u in ("2026-08", "2026-09", "2026-10", "2026-11")}}
            print(f"    {n:22s} {pair.show(R[n])} | late {pair.show(R[n]['late'])} | 1c worse {pair.show(R[n]['worse'])} | won {R[n]['win'] or 0:.3f} paid {R[n]['paid'] or 0:.3f} | Aug..Nov", [pair.show(v) for v in R[n]["month"].values()])
        out["kalshi"][metal] = R
    a, s = out["kalshi"]["gold"]["MODEL"], out["kalshi"]["silver"]["MODEL"]
    up = lambda v: (v["mean"] or -1) > 0
    out["tests"] = {"gold profitable every month": all(up(v) for v in a["month"].values()), "gold interval above zero": bool(a["n"] > 1 and a["mean"] - a["ci"] > 0), "200 trades": a["n"] >= 200, "silver above zero": up(s)}
    out["pass"] = all(out["tests"].values())
    print("\nPASS" if out["pass"] else "\nFAIL", out["tests"])
    (e.OUT / "history.json").write_text(json.dumps(out, indent=1))


if __name__ == "__main__":
    table() if sys.argv[1:] == ["table"] else main()
