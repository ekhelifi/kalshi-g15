"""Idea: start from Kalshi's price and learn a small correction. Uses Aug 1 to Nov 20 only. Nov 22 onward is never loaded.

  .venv/bin/python scripts/correct_price.py            real results
  .venv/bin/python scripts/correct_price.py control    made-up results: can the method find a planted mistake, and stay quiet without one?

Fixed before seeing any result:
  correction   log-odds of YES = log-odds of Kalshi's mid price + a weighted sum of six inputs. No intercept, so up and down are treated alike.
               Weights are pulled toward zero ("Kalshi is right"), prior sd 0.1 per standardised input. Each window counts once.
  learning     gold and silver together, walk-forward in half months from Sep 1, with a one-day gap
  trade        end of minutes 2 to 9, first minute where corrected chance - ask - fee >= 2 cents, next minute's opening ask, held to settlement
  pass         all of: profit per contract above zero on gold AND silver; above zero in Sep, Oct and Nov on both metals;
               gold's 95% interval above zero; at least 50 trades on each metal
               (August cannot be scored: it is the first month the correction learns from)
Margins of 1 and 3 cents, and learning from one metal only, are shown for information and cannot pass.
"""
import json
import sys
import warnings

warnings.filterwarnings("ignore")
import numpy as np
import polars as pl

import backtest as b
import explore as e
import pair
from compare_models import DIRECTIONAL, OTHER, Spot, day_ts

CUTS = ["2026-09-01", "2026-09-15", "2026-10-01", "2026-10-15", "2026-11-01", "2026-11-11", "2026-11-21"]
INPUTS = ["gold or silver's own lead vs price", "price x time left", "price x recent volatility", "other metal's lead vs price", "last minute's move", "last 5 minutes' move"]
logit = lambda p: np.log(p / (1 - p))
sigmoid = lambda x: 1 / (1 + np.exp(-x))


def table(metal):
    other = "silver" if metal == "gold" else "gold"
    parts = [b.load(metal, s)[1] for s in ("train", "tune")]
    m = pl.concat(parts).sort("open_ts", "minute")
    assert m["open_ts"].max() < day_ts(CUTS[-1])
    sp = Spot(metal, other, day_ts(CUTS[-1]))
    r = m.filter(pl.col("minute").is_between(2, 9) & pl.col("bid").is_not_null() & pl.col("ask").is_not_null()).select("ticker", "open_ts", "day", "month", "minute", "yes", ((pl.col("bid") + pl.col("ask")) / 2).alias("mid"))
    x, ok = sp.features(((r["open_ts"] - sp.t0) // 60).to_numpy(), r["minute"].to_numpy(), np.ones(96))
    f = dict(zip(DIRECTIONAL + OTHER, x.T))
    mk = logit(np.clip(r["mid"].to_numpy(), .01, .99))
    own, oth = (1.7 * np.clip(f[k], -3, 3) for k in ("z", "oz"))          # 1.7: turns a bell-curve score into log-odds
    X = np.column_stack([own - mk, mk * (f["left"] - 9) / 4, mk * np.clip(f["volratio"], -2, 2), oth - mk, np.clip(f["r1"], -5, 5), np.clip(f["r5"], -10, 10)])
    ok &= np.isfinite(X).all(axis=1)
    keep = pl.Series(ok)
    return m, r.filter(keep).with_columns(pl.lit(metal).alias("metal")), X[ok], mk[ok]


def fit(X, off, y, win):
    """Ridge logistic regression around Kalshi's price, by Newton's method."""
    w = 1 / np.unique(win, return_counts=True)[1][np.unique(win, return_inverse=True)[1]]
    sd = np.sqrt(np.average(X ** 2, axis=0, weights=w))
    Z, c = X / sd, np.zeros(X.shape[1])
    for _ in range(50):
        p = sigmoid(off + Z @ c)
        step = np.linalg.solve((Z * (w * p * (1 - p))[:, None]).T @ Z + 100 * np.eye(c.size), Z.T @ (w * (y - p)) - 100 * c)
        c += step
        if np.abs(step).max() < 1e-9:
            break
    return c, sd


def walk(T, y, own=False):
    """Out-of-sample corrected chances for every row from Sep 1."""
    ts, metal = T["open_ts"].to_numpy(), T["metal"].to_numpy()
    X, off, win = T["X"].to_numpy(), T["off"].to_numpy(), (T["metal"] + T["ticker"]).to_numpy()
    out, weights = np.full(ts.size, np.nan), []
    for a, z in zip(CUTS, CUTS[1:]):
        a, z = day_ts(a), day_ts(z)
        for k in (["gold", "silver"] if own else [None]):
            mine = np.ones(ts.size, bool) if k is None else metal == k
            tr, te = mine & (ts + 900 <= a - 86400), mine & (ts >= a) & (ts < z)
            c, sd = fit(X[tr], off[tr], y[tr], win[tr])
            out[te] = sigmoid(off[te] + X[te] / sd @ c)
            weights.append(c)
    return out, np.array(weights)


def picks(M, T, chance, margin):
    res = {}
    for k in ("gold", "silver"):
        c = T.select("ticker", "minute", "metal").with_columns(pl.Series("c", chance)).filter((pl.col("metal") == k) & pl.col("c").is_finite())
        t = e.trades(M[k]).join(c, on=["ticker", "minute"])
        p = pl.when(pl.col("side") == "yes").then("c").otherwise(1 - pl.col("c"))
        t = t.with_columns((100 * (p - pl.col("sig") - .07 * pl.col("sig") * (1 - pl.col("sig")))).alias("claimed"))
        res[k] = t.filter(pl.col("claimed") >= margin).sort("minute", "claimed", descending=[False, True]).unique("ticker", keep="first", maintain_order=True)
    return res


def build():
    M, rows, Xs, offs = {}, [], [], []
    for k in ("gold", "silver"):
        M[k], r, X, off = table(k)
        rows.append(r); Xs.append(X); offs.append(off)
    X = np.vstack(Xs)
    return M, pl.concat(rows).with_columns(pl.Series("X", X, dtype=pl.Array(pl.Float64, X.shape[1])), pl.Series("off", np.concatenate(offs)))


def main():
    M, T = build()
    y = T["yes"].cast(pl.Float64).to_numpy()
    print("rows", T.height, "windows", T.group_by("metal").agg(pl.col("ticker").n_unique()).rows())
    out = {}
    ch, W = walk(T, y)
    print("weights by period (standardised)")
    for n, c in zip(INPUTS, W.T):
        print(f"  {n:36s}", " ".join(f"{v:+.3f}" for v in c))
    S = T.with_columns(pl.Series("c", ch)).filter(pl.col("c").is_finite())
    out["forecast"] = {}
    for k in ("gold", "silver"):
        s = S.filter(pl.col("metal") == k)
        yy, mk, cc = s["yes"].cast(pl.Float64).to_numpy(), np.clip(s["mid"].to_numpy(), .01, .99), s["c"].to_numpy()
        ll = lambda p: -(yy * np.log(p) + (1 - yy) * np.log(1 - p))
        d = s.with_columns(pl.Series("d", 1000 * (ll(mk) - ll(cc))))
        out["forecast"][k] = {"market": float(ll(mk).mean()), "corrected": float(ll(cc).mean()), "gain_x1000": pair.S(d, "d")}
        print(f"{k}: log loss market {ll(mk).mean():.4f} corrected {ll(cc).mean():.4f} | improvement x1000 {pair.show(out['forecast'][k]['gain_x1000'])} | by month", [pair.show(pair.S(d.filter(pl.col('month') == q), 'd')) for q in ("2026-09", "2026-10", "2026-11")])
    own, _ = walk(T, y, own=True)
    for label, c, mg in (("MAIN 2c", ch, 2.), ("info 1c", ch, 1.), ("info 3c", ch, 3.), ("info one metal 2c", own, 2.)):
        out[label] = {}
        for k, q in picks(M, T, c, mg).items():
            f = pl.col("fill") + .01
            s = {**pair.S(q), "late": pair.S(q, "net_late"), "worse": pair.S(q.with_columns((100 * (pl.col("win") - f - .07 * f * (1 - f))).alias("x")), "x"), "win": q["win"].mean(), "paid": q["fill"].mean(), "claimed": q["claimed"].mean(),
                 "month": {u: pair.S(q.filter(pl.col("month") == u)) for u in ("2026-09", "2026-10", "2026-11")}}
            out[label][k] = s
            if not s["n"]:
                print(f"{label:18s} {k:6s} no trades"); continue
            print(f"{label:18s} {k:6s} {pair.show(s)} | late {pair.show(s['late'])} | 1c worse {pair.show(s['worse'])} | claimed {s['claimed']:.2f} won {s['win']:.3f} paid {s['paid']:.3f} | Sep, Oct, Nov", [pair.show(v) for v in s["month"].values()])
    r = out["MAIN 2c"]
    tests = {"both metals profitable": all((r[k]["mean"] or -1) > 0 for k in r), "every month, both metals": all((v["mean"] or -1) > 0 for k in r for v in r[k]["month"].values()),
             "gold interval above zero": bool(r["gold"]["n"] and r["gold"]["ci"] and r["gold"]["mean"] - r["gold"]["ci"] > 0), "50 trades each": all(r[k]["n"] >= 50 for k in r)}
    out["tests"], out["pass"] = tests, all(tests.values())
    print("\nPASS" if out["pass"] else "\nFAIL", tests)
    (e.OUT / "correct_price.json").write_text(json.dumps(out, indent=1))


def control(n=30):
    """Draw results from a known truth, where Kalshi under-reacts to the metal's own lead by a chosen amount (0 = Kalshi is right).
    Trades are scored on the true odds, which removes the luck of single results. 'best possible' knows the truth exactly."""
    M, T = build()
    off, X = T["off"].to_numpy(), T["X"].to_numpy()
    _, inv = np.unique((T["metal"] + T["ticker"]).to_numpy(), return_inverse=True)
    first = np.full(inv.max() + 1, -1)
    first[inv[::-1]] = np.arange(inv.size)[::-1]                           # each window's first scored minute, where the truth is known
    one = np.isin(np.arange(inv.size), first)
    Q = T.filter(pl.Series(one))
    late = Q["open_ts"].to_numpy() >= day_ts(CUTS[0])
    rng = np.random.default_rng(7)
    for size in (0., .25, .5, 1.):
        truth = sigmoid(off + size * X[:, 0])[one]
        TQ = Q.with_columns(pl.Series("truth", truth)).select("ticker", "truth")

        def score(ch):
            res = {}
            for k, q in picks(M, Q, ch, 2.).items():
                q = q.join(TQ, on="ticker")
                p = pl.when(pl.col("side") == "yes").then("truth").otherwise(1 - pl.col("truth"))
                res[k] = q.select((100 * (p - pl.col("fill") - .07 * pl.col("fill") * (1 - pl.col("fill")))).alias("v"))["v"].to_list()
            return res
        best = score(np.where(late, truth, np.nan))
        got, wt = {"gold": [], "silver": []}, []
        for _ in range(n):
            ch, W = walk(Q, (rng.uniform(size=truth.size) < truth).astype(float))
            wt.append(W[-1][0])
            for k, v in score(ch).items():
                got[k].append(v)
        for k in got:
            v = [x for a in got[k] for x in a]
            print(f"planted {size:.2f} {k:6s} found: {len(v) / n:.0f} trades, {np.mean(v) if v else 0:+.2f}c each | best possible: {len(best[k])} trades, {np.mean(best[k]) if best[k] else 0:+.2f}c each | learned weight {np.mean(wt):+.3f}")


if __name__ == "__main__":
    control() if sys.argv[1:] == ["control"] else main()
