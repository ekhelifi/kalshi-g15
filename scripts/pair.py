"""Gold and silver together, TRAINING period only. Writes data/reports/pair.json.

  .venv/bin/python scripts/pair.py spot    spot prices only (needs silver 1-minute prices)
  .venv/bin/python scripts/pair.py all     plus Kalshi silver (needs the silver tables)

Questions, fixed before looking at results:
  S1 Do gold and silver move together, and does silver move first?
  S2 Does silver's last move predict Kalshi gold's next move?
  S3 Does our favourite rule, unchanged (lead >= 1.5, more than 5 minutes left), work on Kalshi silver?
  S4 Is the gold rule better when silver agrees with it?
  S5 When the two Kalshi markets disagree about direction, which one is right?
"""
from __future__ import annotations

import json
import sys
import warnings

import polars as pl

warnings.filterwarnings("ignore")
import build_tables as b
import explore as e

LEAD, LEFT = 1.5, 5


def S(d: pl.DataFrame, v: str = "net") -> dict:
    d = d.drop_nulls(v)
    return e.summarise(d, v) if d.height else {"mean": None, "ci": None, "n": 0}


def show(s: dict) -> str:
    return "none" if not s["n"] else f"{s['mean']:+.2f} +/-{s['ci'] or float('nan'):.2f} n={s['n']}"


def feed(name: str) -> pl.DataFrame:
    """1-minute mid prices with return in bps and trailing 60-minute volatility, both known at end_ts."""
    if name == "gold":
        g = pl.read_parquet(b.CLEAN / "gold_1m.parquet")
    else:
        b.DDIR = "dukascopy-silver"
        g = b.build_gold()
    g = g.filter("traded").select("end_ts", "mid").sort("end_ts")
    g = g.with_columns((1e4 * (pl.col("mid") / pl.col("mid").shift(1)).log()).alias("ret"), (pl.col("end_ts") - pl.col("end_ts").shift(1)).alias("gap"))
    return g.with_columns(pl.when(pl.col("gap") == 60).then("ret").alias("ret")).with_columns(
        pl.col("ret").pow(2).rolling_mean(60, min_samples=30).sqrt().alias("sig")).select("end_ts", "mid", "ret", "sig")


def load(prefix: str = ""):
    """explore.load() for either metal."""
    if not prefix:
        return e.load()
    real = pl.read_parquet
    pl.read_parquet = lambda p, *a, **k: real(str(p).replace("windows.parquet", f"{prefix}windows.parquet").replace("minutes.parquet", f"{prefix}minutes.parquet"), *a, **k)
    try:
        return e.load()
    finally:
        pl.read_parquet = real


def leads(m: pl.DataFrame, f: pl.DataFrame, age: int = 0) -> pl.DataFrame:
    """z > 0 means spot is above its price at the window open, in units of the volatility left."""
    x = m.select("ticker", "minute", "end_ts", "open_ts").join(f.with_columns(pl.col("end_ts") + age).select("end_ts", "mid", "sig"), on="end_ts")
    x = x.join(f.select(pl.col("end_ts").alias("open_ts"), pl.col("mid").alias("m0")), on="open_ts").drop_nulls()
    return x.with_columns((1e4 * (pl.col("mid") / pl.col("m0")).log() / (pl.col("sig") * (15 - pl.col("minute")).sqrt())).alias("z")).select("ticker", "minute", "z")


def rule(t: pl.DataFrame, z: pl.DataFrame, lead: float = LEAD, left: int = LEFT) -> pl.DataFrame:
    d = t.join(z, on=["ticker", "minute"]).with_columns(pl.when(pl.col("side") == "yes").then("z").otherwise(-pl.col("z")).alias("lead"))
    return d.filter((pl.col("lead") >= lead) & (15 - pl.col("minute") > left)).sort("minute").unique("ticker", keep="first", maintain_order=True)


def main() -> None:
    full = sys.argv[1:] == ["all"]
    out: dict = {}
    g, s = feed("gold"), feed("silver")
    w, m = e.load()
    t = e.trades(m)
    lo, hi = w["open_ts"].min(), w["close_ts"].max()
    gt, st = (x.filter(pl.col("end_ts").is_between(lo, hi)) for x in (g, s))
    print("minutes gold, silver (training)", gt.height, st.height)

    # S1 spot lead/lag. k > 0: silver moved k minutes before gold
    sr = dict(st.drop_nulls("ret").select("end_ts", "ret").iter_rows())
    rows = gt.drop_nulls("ret").select("end_ts", "ret").rows()
    out["spot_lag"] = []
    for k in range(-5, 6):
        x = pl.DataFrame([(r, sr[ts - 60 * k]) for ts, r in rows if ts - 60 * k in sr], schema=["a", "b"], orient="row")
        out["spot_lag"].append({"x": k, "corr": x.select(pl.corr("a", "b")).item(), "n": x.height})
    print("S1 spot lag corr", [(r["x"], round(r["corr"], 3)) for r in out["spot_lag"]])

    # S1b 15-minute co-movement over gold windows
    q = w.join(s.select(pl.col("end_ts").alias("open_ts"), pl.col("mid").alias("s0")), on="open_ts").join(
        s.select(pl.col("end_ts").alias("close_ts"), pl.col("mid").alias("s1")), on="close_ts").with_columns((1e4 * (pl.col("s1") / pl.col("s0")).log()).alias("sbps"))
    out["window"] = {"corr": q.select(pl.corr("bps", "sbps")).item(), "same_direction": q.filter(pl.col("sbps") != 0).select(((pl.col("sbps") > 0) == pl.col("yes")).mean()).item(),
                     "n": q.height, "gold_sd": q["bps"].std(), "silver_sd": q["sbps"].std()}
    beta = q.select(pl.cov("bps", "sbps") / pl.col("sbps").var()).item()
    print("S1b 15-min windows", out["window"], "gold per 1 bp silver", round(beta, 3))

    # S2 silver's last minute, beyond what gold already did, against Kalshi gold's next minute
    b1 = gt.join(st.select("end_ts", pl.col("ret").alias("sr")), on="end_ts").drop_nulls(["ret", "sr"])
    slope = b1.select(pl.cov("sr", "ret") / pl.col("ret").var()).item()
    mid = m.with_columns(((pl.col("bid") + pl.col("ask")) / 2).alias("mid")).with_columns((100 * (pl.col("mid").shift(-1).over("ticker") - pl.col("mid"))).alias("after"))
    n = mid.filter(pl.col("minute").is_between(3, 13) & pl.col("mid").is_between(.1, .9)).join(b1.select("end_ts", "ret", "sr"), on="end_ts").drop_nulls("after")
    n = n.with_columns((pl.col("sr") - slope * pl.col("ret")).alias("excess"))
    names = ["Big drop", "Drop", "Flat", "Rise", "Big rise"]
    n = n.with_columns(pl.col("excess").qcut([.05, .25, .75, .95], labels=names).cast(pl.Utf8).alias("q"))
    out["after_silver"] = [{"x": k, **S(n.filter(pl.col("q") == k), "after")} for k in names]
    print("S2 Kalshi gold next-minute change (c) after silver's extra move", [(r["x"], show(r)) for r in out["after_silver"]])

    # S4 gold rule split by silver's own lead at the same moment
    zg, zs = leads(m, g), leads(m, s)
    o = rule(t, zg).join(zs.rename({"z": "zs"}), on=["ticker", "minute"], how="left").with_columns(
        pl.when(pl.col("side") == "yes").then("zs").otherwise(-pl.col("zs")).alias("slead"))
    print("S4 gold rule", show(S(o)), "| no silver price", o["slead"].null_count(), "| with silver", show(S(o.drop_nulls("slead"))))
    bands = [("Silver disagrees", -1e9, 0), ("0 to 0.75", 0, .75), ("0.75 to 1.5", .75, 1.5), ("Over 1.5", 1.5, 1e9)]
    out["gold_by_silver"] = []
    for nme, a, c in bands:
        x = o.filter((pl.col("slead") >= a) & (pl.col("slead") < c))
        out["gold_by_silver"].append({"x": nme, **S(x)})
        print("  ", nme, show(S(x)), "late", show(S(x, "net_late")), "win", round(x["win"].mean() or 0, 4), "paid", round(x["fill"].mean() or 0, 4),
              [show(S(x.filter(pl.col("month") == k))) for k in ("2026-08", "2026-09", "2026-10")])

    if full:
        ws, ms = load("silver_")
        ts_ = e.trades(ms)
        zss = leads(ms, s)
        print("\nsilver windows", ws.height, "days", ws["day"].n_unique(), "yes", round(ws["yes"].mean(), 4), "median volume", ws["volume"].median(),
              "spread c", round(100 * ms.filter(pl.col("minute").is_between(2, 14)).select((pl.col("ask") - pl.col("bid")).mean()).item(), 2),
              "gold spread c", round(100 * m.filter(pl.col("minute").is_between(2, 14)).select((pl.col("ask") - pl.col("bid")).mean()).item(), 2))
        # S3 the unchanged rule on silver
        r = rule(ts_, zss)
        out["silver_rule"] = {"now": S(r), "late": S(r, "net_late"), "stale": S(rule(ts_, leads(ms, s, 60))), "win": r["win"].mean(), "paid": r["fill"].mean(),
                              "month": [{"x": k, **S(r.filter(pl.col("month") == k))} for k in ("2026-08", "2026-09", "2026-10")]}
        print("S3 rule on silver: now", show(out["silver_rule"]["now"]), "| late", show(out["silver_rule"]["late"]), "| minute-old feed", show(out["silver_rule"]["stale"]),
              "| win", round(r["win"].mean(), 4), "paid", round(r["fill"].mean(), 4), [show(x) for x in out["silver_rule"]["month"]])
        p = pl.col("fill") + .01
        print("   1c worse", show(S(r.with_columns((100 * (pl.col("win") - p - 0.07 * p * (1 - p))).alias("x")), "x")))
        late5 = ts_.join(zss, on=["ticker", "minute"]).with_columns(pl.when(pl.col("side") == "yes").then("z").otherwise(-pl.col("z")).alias("lead")).filter(
            (pl.col("lead") >= LEAD) & (pl.col("minute") >= 10)).sort("minute").unique("ticker", keep="first")
        print("   5 min or fewer left", show(S(late5)))
        out["silver_lead"] = [{"x": nme, **S(ts_.join(zss, on=["ticker", "minute"]).with_columns(pl.when(pl.col("side") == "yes").then("z").otherwise(-pl.col("z")).alias("lead")).filter(
            (pl.col("lead") >= a) & (pl.col("lead") < c) & (pl.col("minute") < 10)).sort("minute").unique("ticker", keep="first"))} for nme, a, c in
            (("0 to 0.5", 0, .5), ("0.5 to 1", .5, 1), ("1 to 1.5", 1, 1.5), ("1.5 to 2", 1.5, 2), ("over 2", 2, 1e9))]
        print("   by lead, >5 left", [(x["x"], show(x)) for x in out["silver_lead"]])
        # both metals, how independent are the trades?
        both = o.join(w.select("ticker", "open_ts"), on="ticker").join(r.join(ws.select("ticker", "open_ts"), on="ticker").select("open_ts", pl.col("net").alias("snet"), pl.col("win").alias("swin"), pl.col("side").alias("sside")), on="open_ts")
        print("   windows where both rules fire", both.height, "of gold", o.height, "silver", r.height, "| same side", both.select((pl.col("side") == pl.col("sside")).mean()).item(),
              "| result correlation", both.select(pl.corr("net", "snet")).item(), "| losses gold, silver, both", both.filter(pl.col("win") == 0).height, both.filter(pl.col("swin") == 0).height, both.filter((pl.col("win") == 0) & (pl.col("swin") == 0)).height)
        pooled = pl.concat([o.select("day", "month", "net", "net_late"), r.select("day", "month", "net", "net_late")])
        out["pooled"] = {"now": S(pooled), "late": S(pooled, "net_late")}
        print("   gold + silver pooled", show(out["pooled"]["now"]), "late", show(out["pooled"]["late"]))
        # S4b gold rule split by what the Kalshi silver market says
        sm = ms.with_columns(((pl.col("bid") + pl.col("ask")) / 2).alias("smid")).select("open_ts", "minute", "smid")
        k = o.join(w.select("ticker", "open_ts"), on="ticker").join(sm, on=["open_ts", "minute"]).with_columns(pl.when(pl.col("side") == "yes").then("smid").otherwise(1 - pl.col("smid")).alias("sp"))
        out["gold_by_kalshi_silver"] = []
        for nme, a, c in (("Under 50", 0, .5), ("50 to 70", .5, .7), ("70 to 85", .7, .85), ("85 to 95", .85, .95), ("Over 95", .95, 1.01)):
            x = k.filter((pl.col("sp") >= a) & (pl.col("sp") < c))
            out["gold_by_kalshi_silver"].append({"x": nme, **S(x)})
            print("S4b silver market gives gold's side", nme, show(S(x)), "late", show(S(x, "net_late")))
        # S5 disagreement between the two markets, any time from minute 2
        j = t.filter(pl.col("side") == "yes").join(w.select("ticker", "open_ts"), on="ticker").join(sm, on=["open_ts", "minute"]).with_columns((pl.col("sig") - pl.col("smid")).alias("gap"))
        out["kalshi_corr"] = j.select(pl.corr("sig", "smid")).item()
        res = w.join(ws.select("open_ts", pl.col("yes").alias("syes")), on="open_ts")
        print("S5 price correlation", round(out["kalshi_corr"], 3), "| same result in", round(res.select((pl.col("yes") == pl.col("syes")).mean()).item(), 4), "of", res.height, "windows")
        allt = t.join(w.select("ticker", "open_ts"), on="ticker").join(sm, on=["open_ts", "minute"]).with_columns((pl.when(pl.col("side") == "yes").then("smid").otherwise(1 - pl.col("smid")) - pl.col("sig")).alias("gap"))
        out["gap"] = []
        for nme, a, c in (("Below by 30+", -1, -.3), ("-30 to -10", -.3, -.1), ("-10 to 10", -.1, .1), ("10 to 30", .1, .3), ("Above by 30+", .3, 1)):
            x = allt.filter((pl.col("gap") >= a) & (pl.col("gap") < c))
            out["gap"].append({"x": nme, **S(x)})
            print("   buy gold side that silver prices", nme, show(S(x)), "late", show(S(x, "net_late")))
        # lead/lag between the two Kalshi markets
        dm = m.with_columns(((pl.col("bid") + pl.col("ask")) / 2).alias("mid")).with_columns((pl.col("mid") - pl.col("mid").shift(1).over("ticker")).alias("d")).select("open_ts", "minute", "mid", "d")
        ds = ms.with_columns(((pl.col("bid") + pl.col("ask")) / 2).alias("mid")).with_columns((pl.col("mid") - pl.col("mid").shift(1).over("ticker")).alias("d")).select("open_ts", "minute", "d")
        out["kalshi_lag"] = []
        for kk in range(-3, 4):
            x = dm.filter(pl.col("minute").is_between(3, 14) & pl.col("mid").is_between(.1, .9)).join(ds.with_columns(pl.col("minute") + kk).rename({"d": "sd"}), on=["open_ts", "minute"]).drop_nulls(["d", "sd"])
            out["kalshi_lag"].append({"x": kk, "corr": x.select(pl.corr("d", "sd")).item(), "n": x.height})
        print("S5b Kalshi silver leads Kalshi gold by k min", [(x["x"], round(x["corr"], 3)) for x in out["kalshi_lag"]])
    (e.OUT / "pair.json").write_text(json.dumps(out, indent=1))


if __name__ == "__main__":
    main()
