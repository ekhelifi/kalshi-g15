"""Two ideas for improving the rule. TRAINING period only, judged on Sep 1 to Oct 30.

  .venv/bin/python scripts/improve_rule.py

Fixed before seeing any result. Entry is always lead >= 1.5 with more than 5 minutes left, one trade per window.

Volatility (how much gold should still move before the close)
  past hour      the current rule
  time of day    past hour, scaled by how lively the coming minutes usually are compared with the past hour
  + last 10 min  the same, giving half the weight to the last 10 minutes
  + skip news    time of day, with no trades in windows opening 0 to 45 minutes after CPI, jobs or a Fed decision
The time-of-day pattern is learned only from days before each test fold.

Early exit (sell at the next minute's opening bid, paying the fee again)
  when the lead falls below 1.0, 0.5 or 0

Keep an idea only if profit per contract improves on BOTH gold and silver.
"""
import json
import math
import warnings

warnings.filterwarnings("ignore")
import numpy as np
import polars as pl

import explore as e
import pair
from compare_models import CUTS, Spot, day_ts

NEWS = [("2026-09-04", 8.5), ("2026-09-11", 8.5), ("2026-09-16", 14), ("2026-10-02", 8.5), ("2026-10-14", 8.5), ("2026-10-28", 14)]
KINDS = ["past hour", "time of day", "+ last 10 min", "+ skip news"]


def leads(sp: Spot, m: pl.DataFrame) -> pl.DataFrame:
    parts = []
    p = sp.p[0]
    s60, s10 = sp.s[0]
    for a, b in zip(CUTS, CUTS[1:]):
        x = m.filter(pl.col("open_ts").is_between(day_ts(a), day_ts(b), closed="left") & pl.col("minute").is_between(2, 14)).select("ticker", "minute", "open_ts")
        st = ((x["open_ts"] - sp.t0) // 60).to_numpy()
        k = x["minute"].to_numpy()
        i = st + k
        sea2 = sp.season((day_ts(a) - 86400 - sp.t0) // 60)[sp.slot] ** 2
        c = np.r_[0, np.cumsum(sea2)]
        mean = lambda lo, hi: (c[hi] - c[lo]) / (hi - lo)          # average over minutes lo .. hi-1
        ahead = mean(i + 1, st + 16)
        v60 = s60[i] ** 2 * ahead / mean(i - 59, i + 1)
        v10 = s10[i] ** 2 * ahead / mean(i - 9, i + 1)
        lead, left = p[i] - p[st], 15 - k
        real = np.array([np.sqrt(np.mean(sp.r[u + 1:v + 16] ** 2)) for u, v in zip(i, st)])
        col = {"past hour": s60[i], "time of day": np.sqrt(v60), "+ last 10 min": np.sqrt((v60 + v10) / 2)}
        parts.append(x.select("ticker", "minute").with_columns(*(pl.Series(n, lead / (v * np.sqrt(left))) for n, v in col.items()), *(pl.Series("v " + n, v) for n, v in col.items()), pl.Series("real", real)))
    d = pl.concat(parts)
    return d.with_columns(pl.col("time of day").alias("+ skip news")).filter(pl.all_horizontal(pl.col("past hour", "time of day", "+ last 10 min").is_finite()))


def enter(t, z, kind, skip):
    d = t.join(z.select("ticker", "minute", pl.col(kind).alias("z")), on=["ticker", "minute"]).with_columns(pl.when(pl.col("side") == "yes").then("z").otherwise(-pl.col("z")).alias("lead"))
    d = d.filter((pl.col("lead") >= 1.5) & (pl.col("minute") < 10))
    if kind == "+ skip news":
        d = d.filter(~pl.col("ticker").is_in(skip))
    return d.sort("minute").unique("ticker", keep="first", maintain_order=True)


def worse(q):
    f = pl.col("fill") + .01
    return pair.S(q.with_columns((100 * (pl.col("win") - f - 0.07 * f * (1 - f))).alias("x")), "x")


def day_gap(a, b, days):
    tot = lambda q: days.join(q.group_by("day").agg(pl.col("net").sum()), on="day", how="left").sort("day")["net"].fill_null(0).to_numpy()
    x = tot(a) - tot(b)
    return {"mean": float(x.mean()), "ci": float(1.96 * x.std(ddof=1) / math.sqrt(x.size)), "n": x.size}


def run(metal):
    w, m = pair.load("" if metal == "gold" else "silver_")
    assert w["split"].unique().to_list() == ["train"]
    sp = Spot(metal, "silver" if metal == "gold" else "gold", day_ts(CUTS[-1]))
    z = leads(sp, m)
    t = e.trades(m)
    days = w.filter(pl.col("open_ts") >= day_ts(CUTS[0])).select("day").unique()
    skip = w.filter(pl.any_horizontal(pl.col("open_ts").is_between(day_ts(d) + int(h * 3600), day_ts(d) + int(h * 3600) + 2700) for d, h in NEWS))["ticker"].to_list()
    out = {"volatility": {}, "forecast": {}, "exit": {}}
    print(f"\n=== {metal}: news windows skipped {len(skip)}")

    y = m.select("ticker", "minute", pl.col("yes").cast(pl.Float64).alias("y"))
    q = z.join(y, on=["ticker", "minute"])
    for n in KINDS[:3]:
        pr = np.clip([0.5 * (1 + math.erf(v / math.sqrt(2))) for v in q[n]], .001, .999)
        ll = -np.mean(q["y"].to_numpy() * np.log(pr) + (1 - q["y"].to_numpy()) * np.log(1 - pr))
        g = q.filter(pl.col("real").is_finite() & (pl.col("real") > 0))
        out["forecast"][n] = {"log_loss": float(ll), "vol_corr": float(np.corrcoef(np.log(g["v " + n]), np.log(g["real"]))[0, 1])}
    print("forecast quality", {k: {a: round(b, 4) for a, b in v.items()} for k, v in out["forecast"].items()})

    picks = {n: enter(t, z, n, skip) for n in KINDS}
    base = picks["past hour"]
    for n, x in picks.items():
        out["volatility"][n] = {**pair.S(x), "late": pair.S(x, "net_late"), "worse": worse(x), "win": x["win"].mean(), "paid": x["fill"].mean(), "total": x["net"].sum(), "vs_day": day_gap(x, base, days),
                                "month": [pair.show(pair.S(x.filter(pl.col("month") == k))) for k in ("2026-09", "2026-10")]}
        s = out["volatility"][n]
        print(f"  {n:14s} {pair.show(s)} | late {pair.show(s['late'])} | 1c worse {pair.show(s['worse'])} | win {s['win']:.3f} paid {s['paid']:.3f} total {s['total']:.0f}c | change per day {s['vs_day']['mean']:+.1f} +/-{s['vs_day']['ci']:.1f}c |", s["month"])
    only_old = base.join(picks["time of day"].select("ticker"), on="ticker", how="anti")
    only_new = picks["time of day"].join(base.select("ticker"), on="ticker", how="anti")
    print("   trades dropped by time of day:", pair.show(pair.S(only_old)), "| trades added:", pair.show(pair.S(only_new)))

    # exits, on the current rule's trades
    path = t.select("ticker", "minute", "side").join(z.select("ticker", "minute", "past hour"), on=["ticker", "minute"]).join(m.select("ticker", "minute", "n_bid", "n_ask", "l_bid", "l_ask"), on=["ticker", "minute"])
    yes = pl.col("side") == "yes"
    path = path.with_columns(pl.when(yes).then("past hour").otherwise(-pl.col("past hour")).alias("now"), pl.when(yes).then("n_bid").otherwise(1 - pl.col("n_ask")).alias("sell"), pl.when(yes).then("l_bid").otherwise(1 - pl.col("l_ask")).alias("sell_late"))
    # trades() drops minutes where the ask is 1.00, which only happens when the position is winning, so no exit is missed there
    after = base.select("ticker", "side", pl.col("minute").alias("m0")).join(path, on=["ticker", "side"]).filter(pl.col("minute") > pl.col("m0"))
    out["exit"]["hold"] = pair.S(base)
    print("  hold to the end", pair.show(out["exit"]["hold"]), "worst day", round(base.group_by("day").agg(pl.col("net").sum())["net"].min()), "c")
    for lim in (1.0, 0.5, 0.0):
        x = base.join(after.filter((pl.col("now") < lim) & (pl.col("sell") > 0)).sort("minute").unique("ticker", keep="first").select("ticker", "sell", "sell_late"), on="ticker", how="left")
        got = lambda c: 100 * (pl.col(c) - 0.07 * pl.col(c) * (1 - pl.col(c)) - pl.col("fill") - 0.07 * pl.col("fill") * (1 - pl.col("fill")))
        x = x.with_columns(pl.col("net").alias("hold")).with_columns(pl.when(pl.col("sell").is_not_null()).then(got("sell")).otherwise("hold").alias("net"), pl.when(pl.col("sell").is_not_null()).then(got("sell_late")).otherwise("hold").alias("xl"))
        x = x.with_columns((pl.col("net") - pl.col("hold")).alias("d"), (pl.col("xl") - pl.col("hold")).alias("dl"))
        sold = x.filter(pl.col("sell").is_not_null())
        out["exit"][str(lim)] = {**pair.S(x), "gain": pair.S(x, "d"), "gain_late": pair.S(x, "dl"), "sold": sold.height, "sold_would_win": sold["win"].mean(), "sold_at": sold["sell"].mean(), "sd": x["net"].std(), "sd_hold": x["hold"].std()}
        s = out["exit"][str(lim)]
        print(f"  exit below {lim}: {pair.show(s)} | change {pair.show(s['gain'])} | change if sold late {pair.show(s['gain_late'])} | sold {sold.height}, at {s['sold_at']:.3f}, would have won {s['sold_would_win']:.3f} | swing per trade {s['sd']:.1f}c vs {s['sd_hold']:.1f}c | worst day {x.group_by('day').agg(pl.col('net').sum())['net'].min():.0f}c")
    return out


if __name__ == "__main__":
    res = {k: run(k) for k in ("gold", "silver")}
    (e.OUT / "improve.json").write_text(json.dumps(res, indent=1))
