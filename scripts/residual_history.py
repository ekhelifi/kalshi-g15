"""Residual model, second version: correct Kalshi's price with the five-year gold model. Aug 1 to Nov 20 only.

  .venv/bin/python scripts/residual_history.py

Builds on residual_model.py. Nov 22 to Dec 18 is never loaded.

Fixed before seeing any result:
  MAIN         log-odds of YES = log-odds of Kalshi's mid + w x (five-year model's log-odds - Kalshi's log-odds).
               One weight, no intercept, so up and down are treated alike. w = 0 means Kalshi is right, w = 1 means our model is.
               The five-year model learned from gold up to Jul 30, 2026 and never saw these months or any Kalshi price.
  learning     w is learned on gold and silver together, refit weekly from Sep 1 on everything earlier, with a one-day gap
  trade        as residual_model.py with a 2 cent margin: minutes 2 to 9, next minute's opening ask, held to settlement
  pass         residual_model.py's own rule, unchanged
Shown for information, cannot pass: 1 and 3 cent margins, and residual_model.py's MAIN with its four one-sided inputs
(time left, volatility, spread, size of lead) multiplied by Kalshi's log-odds, so that up and down are treated alike.
"""
import json

import numpy as np
import polars as pl

import explore as e
import pair
import residual_model as r
import train_history as h


def five_year_chances():
    """The chosen neural network, refit on five years, asked about every Kalshi minute."""
    rng = np.random.default_rng(1)
    new = pl.read_parquet(e.CLEAN / "gold_1m.parquet").filter(pl.col("end_ts") <= h.day_ts(h.K1))
    g = h.Gold(pl.concat([pl.read_parquet(h.HIST).select(new.columns), new]))
    cut = h.day_ts(h.K0) - 86400
    sea = g.season(cut)
    x, y, *_ = h.examples(g, sea, 0, cut, rng, h.SAMPLE)
    model = h.learners()["Neural network"](*h.flip(x, y, rng), None)

    def ask(metal, T):
        G = g if metal == "gold" else h.Gold(pl.read_parquet(e.CLEAN / "silver_1m.parquet").filter(pl.col("end_ts") <= h.day_ts(h.K1)))
        o, k = T["open_ts"].to_numpy(), T["minute"].to_numpy()
        i0, now = G.at(o), G.at(o + 60 * k)
        ok = (i0 >= 0) & (now >= 0)
        out = np.full(o.size, np.nan)
        X, good = G.inputs(i0[ok], now[ok], k[ok], sea)
        v = np.full(ok.sum(), np.nan)
        v[good] = model(X[good])
        out[ok] = v
        return out
    return ask


def report(label, M, T, chance, margin):
    res = {}
    for k, q in r.picks(M, T, chance, margin).items():
        s = res[k] = r.pack(q)
        if not s["n"]:
            print(f"  {label:24s} {k:6s} no trades")
            continue
        print(f"  {label:24s} {k:6s} {pair.show(s)} | late {pair.show(s['late'])} | 1c worse {pair.show(s['worse'])} | claimed {s['claimed']:.2f} | Sep, Oct, Nov", [pair.show(v) for v in s["month"].values()])
    return res


def gain(T, chance):
    out = {}
    d = T.with_columns(pl.Series("c", chance)).filter(pl.col("c").is_finite())
    for k in ("gold", "silver"):
        s = d.filter(pl.col("metal") == k)
        y = s["yes"].cast(pl.Int32).to_numpy()
        s = s.with_columns(pl.Series("v", 1000 * (h.loss(y, s["mid"].to_numpy()) - h.loss(y, s["c"].to_numpy()))))
        out[k] = {"all": pair.S(s, "v"), **{u: pair.S(s.filter(pl.col("month") == u), "v") for u in ("2026-09", "2026-10", "2026-11")}}
        print(f"  better than Kalshi's price x1000, {k:6s} {pair.show(out[k]['all'])} | Sep, Oct, Nov", [pair.show(out[k][u]) for u in ("2026-09", "2026-10", "2026-11")])
    return out


def main():
    M, T = r.build()
    ask = five_year_chances()
    c5 = np.full(T.height, np.nan)
    for k in ("gold", "silver"):
        mine = (T["metal"] == k).to_numpy()
        c5[mine] = ask(k, T.filter(pl.Series(mine)))
    keep = np.isfinite(c5)
    T, c5 = T.filter(pl.Series(keep)), c5[keep]
    assert T["open_ts"].max() < r.day_ts(r.END)
    y, off, X = T["yes"].cast(pl.Float64).to_numpy(), T["off"].to_numpy(), T["X"].to_numpy()
    out = {"rows": T.height}

    print("MAIN: Kalshi's price corrected by the five-year model")
    gap = r.logit(np.clip(c5, .01, .99)) - off
    T1 = T.with_columns(pl.Series("X", gap[:, None], dtype=pl.Array(pl.Float64, 1)))
    ch, W = r.walk(T1, y, shrink=1.0, rolling=False)
    sds = []
    win, ts = (T["metal"] + T["ticker"]).to_numpy(), T["open_ts"].to_numpy()
    for w in W:
        tr = ts + 900 <= w["from"] - 86400
        sds.append(w["w"][0] / r.fit(gap[tr][:, None], off[tr], y[tr], win[tr])[1][0])
    out["weight"] = [float(v) for v in sds]
    print("  weight on our model, by week:", " ".join(f"{v:+.2f}" for v in sds))
    out["gain"] = gain(T, ch)
    for mg in (2., 1., 3.):
        out[f"margin {mg:.0f}c"] = report(("MAIN " if mg == 2 else "info ") + f"{mg:.0f}c", M, T, ch, mg)
    ok, tests = r.verdict(out["margin 2c"])
    out["tests"], out["pass"] = tests, ok

    print("INFO: residual_model.py with up and down treated alike")
    Xs = X.copy()
    Xs[:, 4:] *= off[:, None]
    ch2, _ = r.walk(T.with_columns(pl.Series("X", Xs, dtype=pl.Array(pl.Float64, X.shape[1]))), y)
    out["symmetric gain"] = gain(T, ch2)
    out["symmetric"] = report("symmetric 3c", M, T, ch2, 3.)
    print("\nPASS" if ok else "\nFAIL", tests)
    (e.OUT / "residual_history.json").write_text(json.dumps(out, indent=1))


if __name__ == "__main__":
    main()
