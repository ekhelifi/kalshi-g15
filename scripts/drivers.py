"""Do the euro, the US dollar index or Treasury bonds move before gold? Aug 1 to Nov 20, 2026 only (all already opened).

  .venv/bin/python scripts/drivers.py

Fixed before seeing any result. A market "leads gold" only if all three hold:
  1. its last 1-minute move correlates with gold's NEXT 1-minute move, after removing what gold's own last move says,
     and the 95% interval (by trading day) excludes zero
  2. the sign is the same in all four months
  3. the sign of its last move calls gold's next 5 minutes right more than 51% of the time after its biggest tenth of moves
     (in the direction of its usual same-minute link with gold)
Silver is run as a comparison: we already know it does not lead.
"""
import json
import warnings

warnings.filterwarnings("ignore")
import numpy as np
import polars as pl

import build_tables as b
import explore as e
import pair
from compare_models import day_ts

FOLDERS = {"gold": "dukascopy", "silver": "dukascopy-silver", "euro": "dukascopy-euro", "dollar index": "dukascopy-dollar", "treasury bond": "dukascopy-bond"}
LO, HI = day_ts("2026-08-01"), day_ts("2026-11-21")


def feed(name):
    if name in ("gold", "silver"):
        f = pl.read_parquet(b.CLEAN / f"{name}_1m.parquet")
    else:
        b.DDIR = FOLDERS[name]
        f = b.build_gold()
    f = f.filter("traded" if name in ("gold", "silver") else pl.lit(True)).filter(pl.col("traded") & pl.col("end_ts").is_between(LO, HI, closed="left"))
    f = f.select("end_ts", (1e4 * pl.col("mid").log()).alias("p")).sort("end_ts")
    assert f["end_ts"].max() < HI
    return f


def corr(d, x, y):
    """Correlation with a 95% interval clustered by trading day."""
    d = d.drop_nulls([x, y])
    a, c = (((d[k] - d[k].mean()) / d[k].std()).to_numpy() for k in (x, y))
    r = float(np.mean(a * c))
    by = d.select("day").with_columns(pl.Series("s", a * c - r * (a * a + c * c) / 2)).group_by("day").agg(pl.col("s").sum())["s"].to_numpy()
    return {"mean": r, "ci": float(1.96 * np.sqrt((by ** 2).sum() * by.size / (by.size - 1)) / d.height), "n": d.height}


def main():
    g = feed("gold")
    px = dict(g.iter_rows())
    grid = pl.DataFrame({"t": np.arange(LO, HI, 60)})
    et = pl.from_epoch("t").dt.replace_time_zone("UTC").dt.convert_time_zone("America/New_York")
    d = grid.with_columns((et + pl.duration(hours=6)).dt.date().cast(pl.Utf8).alias("day"), et.dt.strftime("%Y-%m").alias("month"))
    for n in FOLDERS:
        f = feed(n)
        d = d.join(f.rename({"end_ts": "t", "p": n}), on="t", how="left")
        print(f"{n:14s} minutes {f.height} days {f.select(pl.from_epoch('end_ts').dt.date()).n_unique()}")
    d = d.sort("t").with_columns(*((pl.col(n) - pl.col(n).shift(1)).alias("r " + n) for n in FOLDERS)).with_columns(
        (pl.col("r gold").shift(-1)).alias("next1"), (pl.col("gold").shift(-5) - pl.col("gold")).alias("next5"))
    out = {}
    for n in list(FOLDERS)[1:]:
        x = "r " + n
        lag = []
        for k in range(-5, 6):                                  # k > 0: the other market moved k minutes before gold
            q = d.with_columns(pl.col(x).shift(k).alias("z"))
            lag.append({"k": k, **corr(q, "z", "r gold")})
        link = np.sign(lag[5]["mean"])
        q = d.drop_nulls([x, "r gold", "next1"])
        beta = q.select(pl.cov("next1", "r gold") / pl.var("r gold")).item()
        gam = q.select(pl.cov(x, "r gold") / pl.var("r gold")).item()
        q = q.with_columns((pl.col("next1") - beta * pl.col("r gold")).alias("ny"), (pl.col(x) - gam * pl.col("r gold")).alias("nx"))
        lead = corr(q, "nx", "ny")
        months = {m: corr(q.filter(pl.col("month") == m), "nx", "ny") for m in sorted(q["month"].unique())}
        z = d.drop_nulls([x, "next5"]).filter((pl.col(x) != 0) & (pl.col("next5") != 0))
        z = z.with_columns((100 * ((pl.col(x).sign() * link) == pl.col("next5").sign()).cast(pl.Float64)).alias("hit"))
        big = z.filter(pl.col(x).abs() >= pl.col(x).abs().quantile(.9))
        hits = {"all": pair.S(z, "hit"), "biggest tenth": pair.S(big, "hit")}
        t = [abs(lead["mean"]) > lead["ci"], len({np.sign(v["mean"]) for v in months.values()}) == 1, hits["biggest tenth"]["mean"] > 51]
        out[n] = {"lags": lag, "lead": lead, "months": months, "hits": hits, "tests": [bool(v) for v in t], "leads": bool(all(t))}
        print(f"\n{n}: correlation with gold by lag (positive = {n} moved first)\n  ", " ".join(f"{r['k']:+d}:{r['mean']:+.3f}" for r in lag))
        print(f"   lead after gold's own move {lead['mean']:+.4f} +/-{lead['ci']:.4f} | by month", {m: round(v["mean"], 4) for m, v in months.items()})
        print(f"   calls gold's next 5 minutes: all {pair.show(hits['all'])} | biggest tenth {pair.show(hits['biggest tenth'])} | tests {t} -> {'LEADS' if all(t) else 'does not lead'}")

    # Kalshi: does its gold price still have to catch up with the other market's last move?
    import backtest as bt
    m = pl.concat([bt.load("gold", s)[1] for s in ("train", "tune")]).filter(pl.col("minute").is_between(2, 13)).with_columns(((pl.col("bid") + pl.col("ask")) / 2).alias("mid"))
    m = m.sort("open_ts", "minute").with_columns((100 * (pl.col("mid").shift(-1).over("ticker") - pl.col("mid"))).alias("chg")).filter(pl.col("mid").is_between(.1, .9))
    m = m.join(d.rename({"t": "end_ts"}).drop("day", "month"), on="end_ts")
    print("\nKalshi gold's next minute (cents) after a move in the other market, in its usual direction for gold")
    for n in list(FOLDERS)[1:]:
        link = np.sign(out[n]["lags"][5]["mean"])
        q = m.drop_nulls(["r " + n, "chg"]).filter(pl.col("r " + n).abs() >= pl.col("r " + n).abs().quantile(.8)).with_columns((pl.col("chg") * pl.col("r " + n).sign() * link).alias("v"))
        out[n]["kalshi"] = pair.S(q, "v")
        print(f"   {n:14s} {pair.show(out[n]['kalshi'])}")
    (e.OUT / "drivers.json").write_text(json.dumps(out, indent=1))


if __name__ == "__main__":
    main()
