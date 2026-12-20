"""Pattern charts on the TRAINING period only. Writes data/reports/patterns.html and patterns.json.

  .venv/bin/python scripts/explore.py

Costs: buy at the ask, fee 0.07 * p * (1 - p). Confidence intervals are clustered by
Eastern-time trading day, because windows within a day are not independent.
"""
from __future__ import annotations

import json
import math
from collections import defaultdict
from pathlib import Path

import polars as pl

ROOT = Path(__file__).resolve().parents[1]
CLEAN, OUT = ROOT / "data" / "clean", ROOT / "data" / "reports"
EDGES = [0, .05, .10, .20, .30, .40, .50, .60, .70, .80, .90, .95, 1.0]
LABELS = [f"{round(a * 100)}-{round(b * 100)}" for a, b in zip(EDGES, EDGES[1:])]


def fee(p: float) -> float:
    return 0.07 * p * (1 - p)


def clustered(values, days) -> tuple[float, float, int]:
    """mean, half-width of 95% interval, n. Standard error clustered by day."""
    n = len(values)
    if n < 2:
        return (values[0] if n else 0.0), float("inf"), n
    mean = sum(values) / n
    by = defaultdict(float)
    for v, d in zip(values, days):
        by[d] += v - mean
    g = len(by)
    if g < 2:
        return mean, float("inf"), n
    return mean, 1.96 * math.sqrt(sum(x * x for x in by.values()) * g / (g - 1)) / n, n


def load():
    w = pl.read_parquet(CLEAN / "windows.parquet").filter(pl.col("usable") & (pl.col("split") == "train"))
    et = pl.from_epoch("open_ts").dt.replace_time_zone("UTC").dt.convert_time_zone("America/New_York")
    w = w.with_columns(
        et.dt.hour().alias("hour"), et.dt.weekday().alias("wd"), et.dt.strftime("%Y-%m").alias("month"),
        (et + pl.duration(hours=6)).dt.date().cast(pl.Utf8).alias("day"),  # the 18:00 ET session belongs to the next day
        et.dt.truncate("1w").dt.date().cast(pl.Utf8).alias("week"),
        (1e4 * (pl.col("settle_c") / pl.col("strike_c")).log()).alias("bps"),
    )
    m = pl.read_parquet(CLEAN / "minutes.parquet").join(w.select("ticker", "open_ts", "close_ts", "yes", "hour", "day", "month", "week"), on="ticker")
    m = m.sort("open_ts", "minute").with_columns(
        (pl.col("bid_close") / 1e4).alias("bid"), (pl.col("ask_close") / 1e4).alias("ask"),
        *((pl.col(c).shift(-1).over("ticker") / 1e4).alias(a) for c, a in (("bid_open", "n_bid"), ("ask_open", "n_ask"), ("bid_close", "l_bid"), ("ask_close", "l_ask"))),
    )
    return w, m


def trades(m: pl.DataFrame) -> pl.DataFrame:
    """Every possible taker purchase. Signal price at end of minute, filled at the next minute's open, or 60 s later."""
    base = m.filter(pl.col("minute").is_between(2, 14))
    parts = []
    for side, sig, fill, late, win in (
        ("yes", pl.col("ask"), pl.col("n_ask"), pl.col("l_ask"), pl.col("yes")),
        ("no", 1 - pl.col("bid"), 1 - pl.col("n_bid"), 1 - pl.col("l_bid"), ~pl.col("yes")),
    ):
        parts.append(base.select("ticker", "day", "month", "hour", "minute", pl.lit(side).alias("side"),
                                 sig.alias("sig"), fill.alias("fill"), late.alias("late"), win.cast(pl.Float64).alias("win")))
    t = pl.concat(parts).filter((pl.col("sig") > 0) & (pl.col("sig") < 1) & (pl.col("fill") > 0) & (pl.col("fill") < 1))
    net = lambda c: 100 * (pl.col("win") - pl.col(c) - 0.07 * pl.col(c) * (1 - pl.col(c)))
    return t.with_columns(net("fill").alias("net"), pl.when((pl.col("late") > 0) & (pl.col("late") < 1)).then(net("late")).alias("net_late"),
                          pl.col("sig").cut(EDGES[1:-1], labels=LABELS, left_closed=True).cast(pl.Utf8).alias("bucket"))


def summarise(df: pl.DataFrame, value: str) -> dict:
    d = df.drop_nulls(value)
    mean, ci, n = clustered(d[value].to_list(), d["day"].to_list())
    return {"mean": mean, "ci": ci if math.isfinite(ci) else None, "n": n}


def main() -> None:
    w, m = load()
    t = trades(m)
    r: dict = {}
    days = w["day"].n_unique()
    mid = m.filter(pl.col("minute").is_between(2, 14))
    r["kpi"] = {"windows": w.height, "days": days, "first": w["day"].min(), "last": w["day"].max(), "yes": w["yes"].mean(),
                "spread_c": 100 * mid.select((pl.col("ask") - pl.col("bid")).median()).item(), "volume": w["volume"].median()}

    def grouped(df, key, value, order=None):
        keys = order or sorted(df[key].unique().to_list())
        return [{"x": k, **summarise(df.filter(pl.col(key) == k), value)} for k in keys]

    # 1 and 2: cost-adjusted return by price paid, and by minute
    r["edge_by_price"] = grouped(t, "bucket", "net", LABELS)
    r["edge_by_price_late"] = grouped(t, "bucket", "net_late", LABELS)
    heat = []
    for (b, mn), df in t.group_by("bucket", "minute"):
        s = summarise(df, "net")
        heat.append({"y": b, "x": 15 - mn, "win": df["win"].mean(), "paid": df["fill"].mean(), **s})
    r["edge_heat"] = sorted(heat, key=lambda c: (LABELS.index(c["y"]), -c["x"]))
    tested = [c for c in heat if c["n"] >= 100 and c["ci"]]
    r["heat_tests"] = {"cells": len(tested), "pos": sum(c["mean"] - c["ci"] > 0 for c in tested), "neg": sum(c["mean"] + c["ci"] < 0 for c in tested)}

    # does the best-looking corner persist by month? fixed groups, not picked from the heatmap
    r["month_groups"] = []
    for name, lo, hi in (("Longshots, under 20c", 0, .2), ("Middle, 20 to 80c", .2, .8), ("Favourites, over 80c", .8, 1)):
        g = t.filter((pl.col("sig") >= lo) & (pl.col("sig") < hi))
        r["month_groups"].append({"name": name, "points": grouped(g.filter(pl.col("month") != "2026-07"), "month", "net")})

    # 3 and 4: size and direction by hour
    r["hour"] = []
    for h in sorted(w["hour"].unique().to_list()):
        d = w.filter(pl.col("hour") == h)
        s = summarise(d.with_columns((100 * pl.col("yes").cast(pl.Float64)).alias("y")), "y")
        r["hour"].append({"x": h, "size": d["bps"].abs().median(), "sd": d["bps"].std(), "yes": s["mean"], "yes_ci": s["ci"], "n": d.height})
    r["wd_hour"] = [{"x": h, "y": wd, "mean": df["bps"].abs().median(), "n": df.height}
                    for (wd, h), df in sorted(w.group_by("wd", "hour"), key=lambda z: z[0])]

    # 5: after a big previous move, does the next window continue?
    p = w.sort("open_ts").with_columns(pl.col("bps").shift(1).alias("prev"), pl.col("close_ts").shift(1).alias("pc"))
    p = p.filter((pl.col("pc") == pl.col("open_ts")) & (pl.col("prev") != 0)).with_columns(
        (100 * ((pl.col("prev") > 0) == pl.col("yes")).cast(pl.Float64)).alias("same"),
        pl.col("prev").abs().qcut(5, labels=["Smallest", "2nd", "Middle", "4th", "Largest"]).cast(pl.Utf8).alias("q"))
    r["momentum"] = grouped(p, "q", "same", ["Smallest", "2nd", "Middle", "4th", "Largest"])

    # 6: cost and activity inside the window
    r["minute"] = [{"x": 15 - k, "spread": 100 * d.select((pl.col("ask") - pl.col("bid")).mean()).item(), "volume": d["volume"].mean()}
                   for (k,), d in sorted(m.filter(pl.col("minute") <= 15).group_by("minute"), key=lambda z: z[0])]
    # 7: regime by week
    wk = m.filter(pl.col("minute").is_between(2, 14)).group_by("week").agg((100 * (pl.col("ask") - pl.col("bid"))).mean().alias("spread"))
    r["week"] = w.group_by("week").agg(pl.col("volume").median(), pl.len().alias("n")).join(wk, on="week").filter(pl.col("n") >= 50).sort("week").rename({"week": "x"}).to_dicts()

    # gold-based charts
    g = pl.read_parquet(CLEAN / "gold_1m.parquet").filter("traded").select("end_ts", "mid").sort("end_ts")
    g = g.with_columns((1e4 * (pl.col("mid") / pl.col("mid").shift(1)).log()).alias("ret"), (pl.col("end_ts") - pl.col("end_ts").shift(1)).alias("gap"))
    g = g.with_columns(pl.when(pl.col("gap") == 60).then("ret").alias("ret")).with_columns(
        pl.col("ret").pow(2).rolling_mean(60, min_samples=30).sqrt().alias("sig1m"))
    ret = dict(g.drop_nulls("ret").select("end_ts", "ret").iter_rows())
    mm = m.with_columns(((pl.col("bid") + pl.col("ask")) / 2).alias("mid")).with_columns(
        (100 * (pl.col("mid") - pl.col("mid").shift(1).over("ticker"))).alias("dmid"), pl.col("mid").shift(1).over("ticker").alias("pmid"))
    live = mm.filter(pl.col("minute").is_between(3, 14) & pl.col("pmid").is_between(.1, .9)).select("end_ts", "dmid", "day").drop_nulls()
    # 8: lead or lag. k > 0: gold moved k minutes before Kalshi
    r["lag"] = []
    for k in range(-3, 6):
        pts = [(d, ret[ts - 60 * k]) for ts, d, _ in live.iter_rows() if ts - 60 * k in ret]
        x = pl.DataFrame(pts, schema=["a", "b"], orient="row")
        r["lag"].append({"x": k, "corr": x.select(pl.corr("a", "b")).item(), "n": x.height})
    # 9: how many cents does Kalshi move in the minute AFTER a gold move?
    nxt = mm.filter(pl.col("minute").is_between(3, 13) & pl.col("mid").is_between(.1, .9)).join(g.select("end_ts", "ret"), on="end_ts").with_columns(
        (100 * (pl.col("mid").shift(-1).over("ticker") - pl.col("mid"))).alias("after"), (100 * (pl.col("ask") - pl.col("bid")) / 2 + 100 * 0.07 * pl.col("mid") * (1 - pl.col("mid"))).alias("cost")).drop_nulls(["ret", "after"])
    names = ["Big drop", "Drop", "Flat", "Rise", "Big rise"]
    nxt = nxt.with_columns(pl.col("ret").qcut([.05, .25, .75, .95], labels=names).cast(pl.Utf8).alias("q"))
    r["after_gold"] = [{**row, "cost": nxt.filter(pl.col("q") == row["x"])["cost"].mean(), "gold": nxt.filter(pl.col("q") == row["x"])["ret"].mean()} for row in grouped(nxt, "q", "after", names)]

    # 10: fair value. z = gold move since open / volatility left
    fv = (mm.filter(pl.col("minute").is_between(2, 14)).join(g.select("end_ts", "mid", "sig1m").rename({"mid": "g"}), on="end_ts")
          .join(g.select(pl.col("end_ts").alias("open_ts"), pl.col("mid").alias("g0")), on="open_ts").drop_nulls(["g", "g0", "sig1m"])
          .with_columns((1e4 * (pl.col("g") / pl.col("g0")).log() / (pl.col("sig1m") * (15 - pl.col("minute")).sqrt())).alias("z")))
    norm = lambda z: 0.5 * (1 + math.erf(z / math.sqrt(2)))
    fv = fv.with_columns(pl.col("z").map_elements(norm, return_dtype=pl.Float64).alias("model"), pl.col("yes").cast(pl.Float64).alias("won"))
    cuts = [-2, -1.5, -1, -.5, -.2, .2, .5, 1, 1.5, 2]
    zl = ["< -2", "-2 to -1.5", "-1.5 to -1", "-1 to -0.5", "-0.5 to -0.2", "-0.2 to 0.2", "0.2 to 0.5", "0.5 to 1", "1 to 1.5", "1.5 to 2", "> 2"]
    fv = fv.with_columns(pl.col("z").cut(cuts, labels=zl).cast(pl.Utf8).alias("zb"))
    r["fair"] = []
    for z in zl:
        d = fv.filter(pl.col("zb") == z)
        s = summarise(d.with_columns((100 * pl.col("won")).alias("v")), "v")
        r["fair"].append({"x": z, "actual": s["mean"], "ci": s["ci"], "n": s["n"], "market": 100 * d["mid"].mean(), "model": 100 * d["model"].mean()})
    ll = lambda c: -(pl.col("won") * pl.col(c).clip(.001, .999).log() + (1 - pl.col("won")) * (1 - pl.col(c).clip(.001, .999)).log())
    r["logloss"] = fv.select(ll("mid").mean().alias("market"), ll("model").mean().alias("model"), pl.len().alias("n")).to_dicts()[0]
    # does the model disagreeing with the market predict anything, after costs?
    d = t.join(fv.select("ticker", "minute", "model"), on=["ticker", "minute"]).with_columns(
        (100 * (pl.when(pl.col("side") == "yes").then(pl.col("model")).otherwise(1 - pl.col("model")) - pl.col("sig") - 0.07 * pl.col("sig") * (1 - pl.col("sig")))).alias("claimed"))
    gl = ["under 0", "0 to 2", "2 to 5", "5 to 10", "over 10"]
    d = d.with_columns(pl.col("claimed").cut([0, 2, 5, 10], labels=gl).cast(pl.Utf8).alias("gb"))
    r["model_edge"] = grouped(d, "gb", "net", gl)
    r["model_edge_late"] = grouped(d, "gb", "net_late", gl)

    # 11: the lead. Buy the side gold already favours, first qualifying minute only, one trade per window.
    # These groups were chosen after seeing chart 10, so the tuning period has to confirm them.
    lead = t.join(fv.select("ticker", "minute", "z"), on=["ticker", "minute"]).with_columns(
        pl.when(pl.col("side") == "yes").then("z").otherwise(-pl.col("z")).alias("lead"))
    first = lambda lo, hi: lead.filter((pl.col("lead") >= lo) & (pl.col("lead") < hi)).sort("minute").unique("ticker", keep="first", maintain_order=True)
    bands = [("0 to 0.5", 0, .5), ("0.5 to 1", .5, 1), ("1 to 1.5", 1, 1.5), ("1.5 to 2", 1.5, 2), ("over 2", 2, 1e9)]
    r["lead"] = [{"x": n, "paid": first(a, b)["fill"].mean(), **summarise(first(a, b), "net")} for n, a, b in bands]
    r["lead_late"] = [{"x": n, **summarise(first(a, b), "net_late")} for n, a, b in bands]
    rule = first(1.5, 1e9).filter(pl.col("month") != "2026-07")
    r["lead_month"], r["lead_month_late"] = grouped(rule, "month", "net"), grouped(rule, "month", "net_late")

    # 12: the same trade by minutes left. Every minute the lead is over 1.5 counts, so windows repeat across groups.
    q = lead.filter(pl.col("lead") >= 1.5).with_columns((15 - pl.col("minute")).alias("left"))
    r["lead_left"] = grouped(q, "left", "net", list(range(13, 0, -1)))

    for name in ("pair", "models"):  # written by pair.py and compare_models.py
        f = OUT / f"{name}.json"
        r[name] = json.loads(f.read_text()) if f.exists() else None

    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "patterns.json").write_text(json.dumps(r, indent=1))
    html = (ROOT / "scripts" / "patterns_template.html").read_text().replace("__DATA__", json.dumps(r))
    (OUT / "patterns.html").write_text(html)
    short = lambda rows, *ks: [tuple(round(q[k], 2) if isinstance(q.get(k), float) else q.get(k) for k in ks) for q in rows]
    print("kpi", r["kpi"]); print("heat", r["heat_tests"], "logloss", r["logloss"])
    for k in ("edge_by_price", "edge_by_price_late", "momentum", "after_gold", "model_edge", "model_edge_late", "lead", "lead_late", "lead_month", "lead_month_late"):
        print(k, short(r[k], "x", "mean", "ci", "n", "cost"))
    for q in r["month_groups"]:
        print(q["name"], short(q["points"], "x", "mean", "ci", "n"))
    print("hour", short(r["hour"], "x", "size", "yes", "yes_ci", "n")); print("lag", short(r["lag"], "x", "corr"))
    print("fair", short(r["fair"], "x", "market", "model", "actual", "ci", "n")); print("minute", short(r["minute"], "x", "spread", "volume")); print("week", short(r["week"], "x", "spread", "volume", "n"))
    best = sorted(tested, key=lambda c: c["mean"] - c["ci"], reverse=True)[:8]
    print("best cells", short(best, "y", "x", "mean", "ci", "n"))


if __name__ == "__main__":
    main()
