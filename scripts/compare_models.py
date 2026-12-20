"""Compare ways of trading the 15-minute market. TRAINING period only, walk-forward.

  python scripts/compare_models.py        (needs numpy and scikit-learn)

Models learn ONLY from spot prices (Dukascopy), never from Kalshi data. Each is fitted on the past and
scored on later weeks. Kalshi prices are used only to work out what each trade would have cost and earned.

Fixed before seeing any result:
  main test   trade at the first minute with more than 5 minutes left where
              model chance - ask - fee >= 2 cents (PLAN.md D6). One trade per window.
  second test the same at any minute from 2 to 14
The hand-made rule had its cutoffs picked on these same months, so it has a head start here.
"""
from __future__ import annotations

import json
import math
import os
import sys
import warnings
from collections import defaultdict

for v in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "VECLIB_MAXIMUM_THREADS"):
    os.environ.setdefault(v, "2")
os.environ.setdefault("PYTHONWARNINGS", "ignore")  # worker processes too
warnings.filterwarnings("ignore")
import numpy as np
import polars as pl
from joblib import Parallel, delayed
from sklearn.ensemble import HistGradientBoostingClassifier
from sklearn.linear_model import LogisticRegression
from sklearn.neural_network import MLPClassifier
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler

import explore as e
import pair

MARGIN, SEEDS = 2.0, 5
ITERS = int(os.environ.get("NET_ITERS", "10"))  # 10 was the choice made before seeing results
TAG = "" if ITERS == 10 else f"_iters{ITERS}"
CUTS = ["2026-09-01", "2026-09-15", "2026-10-01", "2026-10-15", "2026-10-31"]
DIRECTIONAL = ["z", "lead", "r1", "r5", "r15", "r60", "oz", "olead_gap", "or1", "or5"]
OTHER = ["left", "logsig", "volratio", "season", "sin", "cos", "absz"]


def day_ts(d: str) -> int:
    return int(pl.Series([d]).str.to_datetime().dt.replace_time_zone("America/New_York").dt.epoch("s")[0])


class Spot:
    """Both metals on one dense minute grid. Index i is known at time t0 + 60 i."""

    def __init__(self, main: str, other: str, end: int) -> None:
        f = {k: pair.feed(k).filter(pl.col("end_ts") <= end) for k in (main, other)}
        self.t0 = min(x["end_ts"].min() for x in f.values())
        n = (max(x["end_ts"].max() for x in f.values()) - self.t0) // 60 + 1
        self.p, self.s = [], []
        for k in (main, other):
            lp = np.full(n, np.nan)
            lp[((f[k]["end_ts"] - self.t0) // 60).to_numpy()] = 1e4 * np.log(f[k]["mid"].to_numpy())
            r = np.diff(lp, prepend=np.nan)
            ok = np.isfinite(r)
            c2, c = np.cumsum(np.where(ok, r, 0) ** 2), np.cumsum(ok)
            roll = lambda w: np.sqrt(np.where(c - np.r_[np.zeros(w), c[:-w]] >= w // 2, (c2 - np.r_[np.zeros(w), c2[:-w]]) / np.maximum(1, c - np.r_[np.zeros(w), c[:-w]]), np.nan))
            self.p.append(lp)
            self.s.append((roll(60), roll(10)))
            if k == main:
                self.r = r
        et = pl.Series(self.t0 + 60 * np.arange(n)).cast(pl.Int64)
        et = pl.select(pl.from_epoch(et).dt.replace_time_zone("UTC").dt.convert_time_zone("America/New_York")).to_series()
        self.slot = (et.dt.hour().cast(pl.Int32) * 4 + et.dt.minute().cast(pl.Int32) // 15).to_numpy()
        self.n = n

    def season(self, upto: int) -> np.ndarray:
        """Typical 1-minute move for each quarter hour of the day, learned before index `upto`."""
        r, s = self.r[:upto], self.slot[:upto]
        ok = np.isfinite(r)
        tot = np.sqrt(np.mean(r[ok] ** 2))
        return np.array([np.sqrt(np.mean(r[ok & (s == q)] ** 2)) if (ok & (s == q)).sum() > 60 else tot for q in range(96)])

    def features(self, start: np.ndarray, k: np.ndarray, season: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
        """start: index of the window open. k: minutes elapsed. Uses nothing after start + k."""
        i = start + k
        p, o = self.p
        back = lambda a, m: a[i] - a[np.maximum(0, i - m)]
        (s60, s10), (o60, _) = ((x[0][i], x[1][i]) for x in self.s)
        left = 15 - k
        lead, olead = p[i] - p[start], o[i] - o[start]
        h = 2 * math.pi * self.slot[i] / 96
        z = lead / (s60 * np.sqrt(left))
        x = np.column_stack([
            np.clip(z, -8, 8), lead / s60, back(p, 1) / s60, back(p, 5) / s60, back(p, 15) / s60, back(p, 60) / s60,
            np.clip(olead / (o60 * np.sqrt(left)), -8, 8), olead / o60 - lead / s60, back(o, 1) / o60, back(o, 5) / o60,
            left, np.log(s60), np.log(np.maximum(s10, .05) / s60), np.log(season[self.slot[i]] / s60), np.sin(h), np.cos(h), np.abs(np.clip(z, -8, 8))])
        return x, np.isfinite(x).all(axis=1)


def mirror(x, y):
    """Up and down are treated alike: every example is also learned upside down."""
    m = x.copy()
    m[:, :len(DIRECTIONAL)] *= -1
    return np.vstack([x, m]), np.r_[y, 1 - y]


def models():
    return {
        "Simple model": lambda s: make_pipeline(StandardScaler(), LogisticRegression(C=1.0, max_iter=500)),
        "Boosted trees": lambda s: HistGradientBoostingClassifier(max_iter=150, learning_rate=.05, max_leaf_nodes=15, min_samples_leaf=500, l2_regularization=1., random_state=s),
        "Neural network": lambda s: make_pipeline(StandardScaler(), MLPClassifier((32, 16), alpha=1e-3, batch_size=1024, learning_rate_init=1e-3, max_iter=ITERS, early_stopping=False, random_state=s)),
    }


def fit_predict(name, seed, x, y, xt):
    m = models()[name](seed).fit(x, y)
    return name, m.predict_proba(xt)[:, 1]


def fold(sp: Spot, a: int, b: int, rows: pl.DataFrame, rng):
    """Fit on everything that finished at least a day before a, predict Kalshi windows opening in [a, b)."""
    cut = (a - 86400 - sp.t0) // 60
    season = sp.season(cut)
    start = np.arange(61, cut - 15)
    start = start[np.isfinite(sp.p[0][start]) & np.isfinite(sp.p[0][start + 15])]
    s4 = np.repeat(start, 4)
    k = rng.integers(1, 15, s4.size)
    x, ok = sp.features(s4, k, season)
    y = (sp.p[0][s4 + 15] >= sp.p[0][s4]).astype(int)
    x, y = mirror(x[ok], y[ok])

    te = rows.filter(pl.col("open_ts").is_between(a, b, closed="left"))
    ts = ((te["open_ts"] - sp.t0) // 60).to_numpy()
    xt, okt = sp.features(ts, te["minute"].to_numpy(), season)
    te, xt = te.filter(pl.Series(okt)), xt[okt]
    jobs = [(n, s) for n in models() for s in (range(SEEDS) if n == "Neural network" else [0])]
    got = defaultdict(list)
    for n, p in Parallel(n_jobs=4)(delayed(fit_predict)(n, s, x, y, xt) for n, s in jobs):
        got[n].append(p)
    z = xt[:, 0]
    te = te.with_columns(pl.Series("Formula", [0.5 * (1 + math.erf(v / math.sqrt(2))) for v in z]), *(pl.Series(n, np.mean(p, axis=0)) for n, p in got.items()))

    # separate question: up or down, asked at the open, before anything has happened
    xd, okd = sp.features(start, np.zeros(start.size, int), season)
    keep = [i for i, n in enumerate(DIRECTIONAL + OTHER) if n not in ("z", "lead", "oz", "olead_gap", "absz", "left")]
    nd = sum(1 for i in keep if i < len(DIRECTIONAL))
    xd, yd = xd[okd][:, keep], (sp.p[0][start + 15] >= sp.p[0][start]).astype(int)[okd]
    xm = xd.copy(); xm[:, :nd] *= -1
    w = te.unique("ticker", maintain_order=True)
    xo, oko = sp.features(((w["open_ts"] - sp.t0) // 60).to_numpy(), np.zeros(w.height, int), season)
    net = lambda s: make_pipeline(StandardScaler(), MLPClassifier((32, 16), alpha=1e-3, batch_size=1024, max_iter=ITERS, random_state=s)).fit(np.vstack([xd, xm]), np.r_[yd, 1 - yd]).predict_proba(xo[oko][:, keep])[:, 1]
    up = np.mean(Parallel(n_jobs=4)(delayed(net)(s) for s in range(SEEDS)), axis=0)
    d = w.filter(pl.Series(oko)).select("ticker", "day", "yes").with_columns(pl.Series("up", up))
    print(f"  fold from {a}: learned from {len(y):,} examples, scored {te['ticker'].n_unique()} windows", flush=True)
    return te, d


def run(metal: str) -> dict:
    other = "silver" if metal == "gold" else "gold"
    w, m = pair.load("" if metal == "gold" else "silver_")
    assert w["split"].unique().to_list() == ["train"]
    sp = Spot(metal, other, day_ts(CUTS[-1]))
    rows = m.filter(pl.col("minute").is_between(2, 14)).select("ticker", "open_ts", "day", "month", "minute", "yes", ((pl.col("bid") + pl.col("ask")) / 2).alias("Market price"))
    rng = np.random.default_rng(1)
    print(metal)
    parts = [fold(sp, day_ts(a), day_ts(b), rows, rng) for a, b in zip(CUTS, CUTS[1:])]
    te, d = pl.concat([p[0] for p in parts]), pl.concat([p[1] for p in parts])
    te.write_parquet(e.CLEAN / f"model_chances_{metal}{TAG}.parquet")
    names = ["Formula", *models()]
    out = {"windows": te["ticker"].n_unique(), "days": te["day"].n_unique()}

    won = te["yes"].cast(pl.Float64).to_numpy()
    ll = lambda c: float(-np.mean(won * np.log(np.clip(te[c].to_numpy(), .001, .999)) + (1 - won) * np.log(1 - np.clip(te[c].to_numpy(), .001, .999))))
    out["logloss"] = {c: ll(c) for c in ["Market price", *names]}

    right = d.with_columns((100 * ((pl.col("up") >= .5) == pl.col("yes")).cast(pl.Float64)).alias("v"))
    out["direction"] = pair.S(right, "v")
    sure = right.with_columns((pl.col("up") - .5).abs().alias("c")).filter(pl.col("c") >= pl.col("c").quantile(.8))
    out["direction_confident"] = pair.S(sure, "v")

    t = e.trades(m).join(te.select("ticker", "minute", *names), on=["ticker", "minute"])
    z = pair.leads(m, pair.feed(metal))
    picks = {}
    for label, left in (("early", 5), ("any", 0)):
        sel = {"Our rule": pair.rule(t.select(e.trades(m.head(0)).columns), z, 1.5, left)}
        for n in names:
            p = pl.when(pl.col("side") == "yes").then(n).otherwise(1 - pl.col(n))
            q = t.with_columns((100 * (p - pl.col("sig") - 0.07 * pl.col("sig") * (1 - pl.col("sig")))).alias("claimed"))
            sel[n] = q.filter((pl.col("claimed") >= MARGIN) & (15 - pl.col("minute") > left)).sort("minute", "claimed", descending=[False, True]).unique("ticker", keep="first", maintain_order=True)
        picks[label] = sel
        out[label] = {}
        for n, q in sel.items():
            s = pair.S(q)
            f = pl.col("fill") + .01
            by = q.group_by("day").agg(pl.col("net").sum())["net"]
            out[label][n] = {**s, "late": pair.S(q, "net_late"), "worse": pair.S(q.with_columns((100 * (pl.col("win") - f - 0.07 * f * (1 - f))).alias("x")), "x"),
                             "total": q["net"].sum(), "win": q["win"].mean(), "paid": q["fill"].mean(), "days_up": int((by > 0).sum()), "days": by.len(),
                             "worst_day": by.min(), "month": {k: pair.S(q.filter(pl.col("month") == k)) for k in ("2026-09", "2026-10")}}
    # added after the first results: the models as a second opinion on the rule
    out["combined"] = {}
    for n in names:
        p = pl.when(pl.col("side") == "yes").then(n).otherwise(1 - pl.col(n))
        q = picks["early"]["Our rule"].join(te.select("ticker", "minute", *names), on=["ticker", "minute"]).with_columns((100 * (p - pl.col("sig") - 0.07 * pl.col("sig") * (1 - pl.col("sig")))).alias("claimed"))
        out["combined"][n] = {k: {"now": pair.S(x), "late": pair.S(x, "net_late")} for k, x in (("agrees", q.filter(pl.col("claimed") > 0)), ("disagrees", q.filter(pl.col("claimed") <= 0)))}

    # is each model's daily profit really different from the rule's?
    alld = te.select("day").unique()
    tot = lambda q: alld.join(q.group_by("day").agg(pl.col("net").sum()), on="day", how="left").sort("day")["net"].fill_null(0).to_numpy()
    base = tot(picks["early"]["Our rule"])
    for n in names:
        x = tot(picks["early"][n]) - base
        out["early"][n]["vs_rule_per_day"] = {"mean": float(x.mean()), "ci": float(1.96 * x.std(ddof=1) / math.sqrt(x.size))}
    return out


def main() -> None:
    res = {k: run(k) for k in (sys.argv[1:] or ["gold", "silver"])}
    e.OUT.mkdir(parents=True, exist_ok=True)
    (e.OUT / f"models{TAG}.json").write_text(json.dumps(res, indent=1))
    for k, r in res.items():
        print(f"\n=== {k}: {r['windows']} windows, {r['days']} days, Sep 1 to Oct 30")
        print("prediction error (log loss)", {a: round(b, 4) for a, b in r["logloss"].items()})
        print("direction at the open, % right", pair.show(r["direction"]), "| most confident fifth", pair.show(r["direction_confident"]))
        print("rule split by the model's opinion")
        for n, s in r["combined"].items():
            print(f"  {n:15s}", " | ".join(f"{a} {pair.show(b['now'])}, late {pair.show(b['late'])}" for a, b in s.items()))
        for lab in ("early", "any"):
            print(lab)
            for n, s in r[lab].items():
                print(f"  {n:15s} {pair.show(s)} | late {pair.show(s['late'])} | 1c worse {pair.show(s['worse'])} | total ${s['total'] / 100:.2f} win {s['win'] or 0:.3f} paid {s['paid'] or 0:.3f} up days {s['days_up']}/{s['days']} worst day {s['worst_day'] or 0:.0f}c",
                      "| Sep", pair.show(s["month"]["2026-09"]), "Oct", pair.show(s["month"]["2026-10"]), "| vs rule c/day", {a: round(b, 1) for a, b in s.get("vs_rule_per_day", {}).items()})


if __name__ == "__main__":
    main()
