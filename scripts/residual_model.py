"""Start from Kalshi's price and trade only a leftover error large enough to pay costs.

  .venv/bin/python scripts/residual_model.py
  .venv/bin/python scripts/residual_model.py control

Uses Jul 31 to Nov 20 only. Nov 22 to Dec 18 is never loaded.

Fixed before seeing any result:
  model        log-odds of YES = log-odds of Kalshi's mid + a ridge correction from gold/silver
               lead, time left, recent moves, volatility and spread. No intercept, so up and down
               stay alike. Each window counts once. Correction is then shrunk halfway back to
               Kalshi's price, because a full correction has been too eager.
  learning     gold and silver together. Rolling 28 days, refit every 7 days, with a one-day gap.
               A rolling window is used because November's market priced favourites more tightly
               than August to October.
  trade        end of minutes 2 to 9, first minute where corrected chance - ask - fee >= 3 cents,
               next minute's opening ask, held to settlement, one trade per window.
  pass         ALL of: gold profit above zero in Sep, Oct and Nov; gold 95% interval above zero;
               silver profit above zero; at least 50 trades on each metal; gold still above zero
               after a 1 cent worse fill.
               August is learning only. 2 cent and 4 cent margins, shrink 0.25 and 1.0, and an
               expanding window are shown for information and cannot pass.
"""
from __future__ import annotations

import json
import math
import sys
import warnings
from datetime import datetime
from zoneinfo import ZoneInfo

warnings.filterwarnings("ignore")
import numpy as np
import polars as pl

import explore as e
import pair

ET = ZoneInfo("America/New_York")
USED = ("train", "tune")
HOLD_START = "2026-11-22"
SCORE_START = "2026-09-01"
END = "2026-11-21"
MARGIN, SHRINK, LOOKBACK, STEP = 3.0, 0.5, 28, 7
RIDGE = 80.0
INPUTS = [
    "own lead vs price",
    "other metal lead vs price",
    "last 1 min",
    "last 5 min",
    "minutes left",
    "recent vol vs hour",
    "spread",
    "size of lead",
]
logit = lambda p: np.log(p / (1 - p))
sigmoid = lambda x: 1 / (1 + np.exp(-np.clip(x, -30, 30)))


def day_ts(d: str) -> int:
    return int(datetime.fromisoformat(d).replace(tzinfo=ET).timestamp())


def load_used(metal: str):
    """Windows and minutes for train+tune only. Holdout rows are refused."""
    prefix = "" if metal == "gold" else "silver_"
    w = pl.read_parquet(e.CLEAN / f"{prefix}windows.parquet").filter(pl.col("usable") & pl.col("split").is_in(list(USED)))
    splits = set(w["split"].unique().to_list())
    if splits - set(USED) or w["open_ts"].max() >= day_ts(HOLD_START):
        raise RuntimeError("holdout or later windows were loaded")
    et = pl.from_epoch("open_ts").dt.replace_time_zone("UTC").dt.convert_time_zone("America/New_York")
    w = w.with_columns(
        et.dt.strftime("%Y-%m").alias("month"),
        (et + pl.duration(hours=6)).dt.date().cast(pl.Utf8).alias("day"),
        pl.col("split").alias("period"),
    )
    m = pl.read_parquet(e.CLEAN / f"{prefix}minutes.parquet").join(
        w.select("ticker", "open_ts", "close_ts", "yes", "day", "month", "period"), on="ticker"
    )
    m = m.sort("open_ts", "minute").with_columns(
        (pl.col("bid_close") / 1e4).alias("bid"),
        (pl.col("ask_close") / 1e4).alias("ask"),
        *((pl.col(c).shift(-1).over("ticker") / 1e4).alias(a) for c, a in (
            ("bid_open", "n_bid"), ("ask_open", "n_ask"), ("bid_close", "l_bid"), ("ask_close", "l_ask")
        )),
    )
    return w, m


def feed(metal: str) -> pl.DataFrame:
    """1-minute mids known at end_ts, cut off before the closed final test."""
    path = e.CLEAN / ("gold_1m.parquet" if metal == "gold" else "silver_1m.parquet")
    g = pl.read_parquet(path).filter(pl.col("traded") & (pl.col("end_ts") < day_ts(HOLD_START)))
    g = g.select("end_ts", "mid").sort("end_ts")
    if g["end_ts"].max() >= day_ts(HOLD_START):
        raise RuntimeError("holdout spot prices were loaded")
    g = g.with_columns(
        (1e4 * (pl.col("mid") / pl.col("mid").shift(1)).log()).alias("ret"),
        (pl.col("end_ts") - pl.col("end_ts").shift(1)).alias("gap"),
    )
    g = g.with_columns(pl.when(pl.col("gap") == 60).then("ret").alias("ret"))
    return g.with_columns(
        pl.col("ret").pow(2).rolling_mean(60, min_samples=30).sqrt().alias("sig"),
        pl.col("ret").pow(2).rolling_mean(10, min_samples=5).sqrt().alias("sig10"),
        (pl.col("mid") / pl.col("mid").shift(5)).log().alias("r5"),
    ).select("end_ts", "mid", "ret", "sig", "sig10", "r5")


def feature_table(metal: str):
    other = "silver" if metal == "gold" else "gold"
    w, m = load_used(metal)
    own, oth = feed(metal), feed(other)
    live = m.filter(
        pl.col("minute").is_between(2, 9) & pl.col("bid").is_not_null() & pl.col("ask").is_not_null() & (pl.col("ask") > pl.col("bid"))
    ).select("ticker", "open_ts", "end_ts", "day", "month", "period", "minute", "yes", "bid", "ask", "n_bid", "n_ask", "l_bid", "l_ask")
    live = live.join(own.select("end_ts", pl.col("mid").alias("g"), "ret", "sig", "sig10", "r5"), on="end_ts")
    live = live.join(own.select(pl.col("end_ts").alias("open_ts"), pl.col("mid").alias("g0")), on="open_ts")
    live = live.join(oth.select("end_ts", pl.col("mid").alias("og"), pl.col("sig").alias("osig")), on="end_ts")
    live = live.join(oth.select(pl.col("end_ts").alias("open_ts"), pl.col("mid").alias("og0")), on="open_ts")
    live = live.drop_nulls(["g", "g0", "sig", "og", "og0", "osig"])
    live = live.with_columns(
        ((pl.col("bid") + pl.col("ask")) / 2).alias("mid"),
        (15 - pl.col("minute")).alias("left"),
        (1e4 * (pl.col("g") / pl.col("g0")).log()).alias("lead"),
        (1e4 * (pl.col("og") / pl.col("og0")).log()).alias("olead"),
    ).with_columns(
        (pl.col("lead") / (pl.col("sig") * pl.col("left").sqrt())).alias("z"),
        (pl.col("olead") / (pl.col("osig") * pl.col("left").sqrt())).alias("oz"),
        (pl.col("sig10") / pl.col("sig")).alias("volratio"),
        (pl.col("ask") - pl.col("bid")).alias("spread"),
    )
    mk = logit(np.clip(live["mid"].to_numpy(), 0.01, 0.99))
    own_ll = 1.7 * np.clip(live["z"].to_numpy(), -3, 3)
    oth_ll = 1.7 * np.clip(live["oz"].to_numpy(), -3, 3)
    X = np.column_stack([
        own_ll - mk,
        oth_ll - mk,
        np.clip(live["ret"].fill_null(0).to_numpy(), -8, 8),
        np.clip(1e4 * live["r5"].fill_null(0).to_numpy(), -20, 20),
        (live["left"].to_numpy() - 9) / 4,
        np.clip(np.log(np.maximum(live["volratio"].to_numpy(), 0.05)), -2, 2),
        100 * live["spread"].to_numpy(),
        np.abs(np.clip(live["z"].to_numpy(), -8, 8)),
    ])
    ok = np.isfinite(X).all(axis=1) & np.isfinite(mk)
    live = live.filter(pl.Series(ok)).with_columns(pl.lit(metal).alias("metal"), pl.Series("off", mk[ok]))
    return live, X[ok]


def fit(X, off, y, win, ridge=RIDGE):
    w = 1 / np.unique(win, return_counts=True)[1][np.unique(win, return_inverse=True)[1]]
    sd = np.sqrt(np.average(X ** 2, axis=0, weights=w))
    sd = np.where(sd < 1e-8, 1.0, sd)
    Z, c = X / sd, np.zeros(X.shape[1])
    for _ in range(50):
        p = sigmoid(off + Z @ c)
        step = np.linalg.solve((Z * (w * p * (1 - p))[:, None]).T @ Z + ridge * np.eye(c.size), Z.T @ (w * (y - p)) - ridge * c)
        c += step
        if np.abs(step).max() < 1e-9:
            break
    return c, sd


def week_cuts():
    start, end = day_ts(SCORE_START), day_ts(END)
    cuts = list(range(start, end, STEP * 86400))
    if cuts[-1] != end:
        cuts.append(end)
    return cuts


def walk(T, y, shrink=SHRINK, rolling=True):
    ts = T["open_ts"].to_numpy()
    X, off = T["X"].to_numpy(), T["off"].to_numpy()
    win = (T["metal"] + T["ticker"]).to_numpy()
    out = np.full(ts.size, np.nan)
    weights = []
    cuts = week_cuts()
    for a, b in zip(cuts, cuts[1:]):
        train_end = a - 86400
        train_start = train_end - LOOKBACK * 86400 if rolling else 0
        tr = (ts + 900 <= train_end) & (ts >= train_start)
        te = (ts >= a) & (ts < b)
        if tr.sum() < 200 or te.sum() == 0:
            continue
        c, sd = fit(X[tr], off[tr], y[tr], win[tr])
        raw = off[te] + (X[te] / sd) @ c
        out[te] = sigmoid(off[te] + shrink * (raw - off[te]))
        weights.append({"from": a, "w": c.tolist(), "n_train": int(tr.sum())})
    return out, weights


def trades(m: pl.DataFrame) -> pl.DataFrame:
    base = m.filter(pl.col("minute").is_between(2, 9) & pl.col("bid").is_not_null() & pl.col("ask").is_not_null())
    parts = []
    for side, sig, fill, late, win in (
        ("yes", pl.col("ask"), pl.col("n_ask"), pl.col("l_ask"), pl.col("yes")),
        ("no", 1 - pl.col("bid"), 1 - pl.col("n_bid"), 1 - pl.col("l_bid"), ~pl.col("yes")),
    ):
        parts.append(base.select(
            "ticker", "day", "month", "period", "minute",
            pl.lit(side).alias("side"),
            sig.alias("sig"), fill.alias("fill"), late.alias("late"),
            win.cast(pl.Float64).alias("win"),
        ))
    t = pl.concat(parts).filter((pl.col("sig") > 0) & (pl.col("sig") < 1) & (pl.col("fill") > 0) & (pl.col("fill") < 1))
    net = lambda c: 100 * (pl.col("win") - pl.col(c) - 0.07 * pl.col(c) * (1 - pl.col(c)))
    return t.with_columns(net("fill").alias("net"), pl.when((pl.col("late") > 0) & (pl.col("late") < 1)).then(net("late")).alias("net_late"))


def picks(M, T, chance, margin):
    res = {}
    scored = T.select("ticker", "minute", "metal").with_columns(pl.Series("c", chance)).filter(pl.col("c").is_finite())
    for k in ("gold", "silver"):
        t = trades(M[k]).join(scored.filter(pl.col("metal") == k), on=["ticker", "minute"])
        p = pl.when(pl.col("side") == "yes").then(pl.col("c")).otherwise(1 - pl.col("c"))
        t = t.with_columns((100 * (p - pl.col("sig") - 0.07 * pl.col("sig") * (1 - pl.col("sig")))).alias("claimed"))
        res[k] = t.filter(pl.col("claimed") >= margin).sort("minute", "claimed", descending=[False, True]).unique("ticker", keep="first", maintain_order=True)
    return res


def pack(q: pl.DataFrame) -> dict:
    if q.height == 0:
        return {"mean": None, "ci": None, "n": 0}
    f = pl.col("fill") + 0.01
    by = q.group_by("day").agg(pl.col("net").sum())["net"]
    return {
        **pair.S(q),
        "late": pair.S(q, "net_late"),
        "worse": pair.S(q.with_columns((100 * (pl.col("win") - f - 0.07 * f * (1 - f))).alias("x")), "x"),
        "win": float(q["win"].mean()),
        "paid": float(q["fill"].mean()),
        "claimed": float(q["claimed"].mean()),
        "total": float(q["net"].sum()),
        "days_up": int((by > 0).sum()),
        "days": int(by.len()),
        "month": {u: pair.S(q.filter(pl.col("month") == u)) for u in ("2026-09", "2026-10", "2026-11")},
    }


def logloss(y, p):
    p = np.clip(p, 0.001, 0.999)
    return float(-(y * np.log(p) + (1 - y) * np.log(1 - p)).mean())


def build():
    M, rows, Xs = {}, [], []
    for k in ("gold", "silver"):
        live, X = feature_table(k)
        M[k] = load_used(k)[1]
        rows.append(live)
        Xs.append(X)
    T = pl.concat(rows).with_columns(pl.Series("X", np.vstack(Xs), dtype=pl.Array(pl.Float64, len(INPUTS))))
    if T["open_ts"].max() >= day_ts(HOLD_START):
        raise RuntimeError("holdout rows entered the residual table")
    return M, T


def verdict(res: dict) -> tuple[bool, dict]:
    g, s = res["gold"], res["silver"]
    tests = {
        "gold profitable every scored month": all((g["month"][m]["mean"] or -1) > 0 for m in ("2026-09", "2026-10", "2026-11")),
        "gold interval above zero": bool(g["n"] and g["ci"] is not None and g["mean"] - g["ci"] > 0),
        "silver above zero": (s["mean"] or -1) > 0,
        "50 trades each": g["n"] >= 50 and s["n"] >= 50,
        "gold survives 1c worse fill": (g.get("worse", {}).get("mean") or -1) > 0,
    }
    return all(tests.values()), tests


def control(n=20):
    """Plant a known leftover error. The method should find large ones and stay quiet when Kalshi is right."""
    M, T = build()
    off, X = T["off"].to_numpy(), T["X"].to_numpy()
    rng = np.random.default_rng(7)
    for size in (0.0, 0.35, 0.7):
        truth = sigmoid(off + size * X[:, 0])
        found = []
        for _ in range(n):
            y = (rng.uniform(size=truth.size) < truth).astype(float)
            ch, _ = walk(T, y)
            scored = T.with_columns(pl.Series("c", ch), pl.Series("truth", truth)).filter(pl.col("c").is_finite())
            # one row per window
            one = scored.sort("minute").unique(["metal", "ticker"], keep="first")
            p = one["truth"].to_numpy()
            # expected profit of trading YES when claimed vs truth
            claimed = 100 * (one["c"].to_numpy() - one["mid"].to_numpy())
            take = claimed >= MARGIN
            found.append(float(((p - one["mid"].to_numpy())[take] * 100).mean()) if take.any() else 0.0)
        print(f"planted {size:.2f}: mean true leftover on taken windows {np.mean(found):+.2f}c over {n} draws")


def main():
    M, T = build()
    y = T["yes"].cast(pl.Float64).to_numpy()
    print("rows", T.height, "windows", T.group_by("metal").agg(pl.col("ticker").n_unique()).rows())
    print("latest open", datetime.fromtimestamp(int(T["open_ts"].max()), ET))
    out = {"design": {"margin": MARGIN, "shrink": SHRINK, "lookback_days": LOOKBACK, "step_days": STEP, "ridge": RIDGE}}

    variants = [
        ("MAIN 3c shrink0.5 rolling", SHRINK, True, MARGIN, True),
        ("info 2c", SHRINK, True, 2.0, False),
        ("info 4c", SHRINK, True, 4.0, False),
        ("info shrink0.25", 0.25, True, MARGIN, False),
        ("info shrink1.0", 1.0, True, MARGIN, False),
        ("info expanding", SHRINK, False, MARGIN, False),
    ]
    cache = {}
    for label, shrink, rolling, margin, is_main in variants:
        key = (shrink, rolling)
        if key not in cache:
            cache[key] = walk(T, y, shrink=shrink, rolling=rolling)
        ch, W = cache[key]
        scored = T.with_columns(pl.Series("c", ch)).filter(pl.col("c").is_finite())
        block = {"forecast": {}, "trades": {}}
        print(f"\n=== {label}")
        for k in ("gold", "silver"):
            s = scored.filter(pl.col("metal") == k)
            yy, mk, cc = s["yes"].cast(pl.Float64).to_numpy(), s["mid"].to_numpy(), s["c"].to_numpy()
            block["forecast"][k] = {
                "market": logloss(yy, mk),
                "model": logloss(yy, cc),
                "n": s.height,
            }
            print(f"  {k} log loss market {block['forecast'][k]['market']:.4f} model {block['forecast'][k]['model']:.4f}")
        for k, q in picks(M, T, ch, margin).items():
            block["trades"][k] = pack(q)
            s = block["trades"][k]
            if not s["n"]:
                print(f"  {k:6s} no trades")
                continue
            months = " ".join(f"{m[-2:]} {pair.show(s['month'][m])}" for m in ("2026-09", "2026-10", "2026-11"))
            print(f"  {k:6s} {pair.show(s)} | late {pair.show(s['late'])} | 1c worse {pair.show(s['worse'])} | claimed {s['claimed']:.2f} won {s['win']:.3f} paid {s['paid']:.3f} | {months}")
        if is_main:
            out["weights"] = W
            out["MAIN"] = block
            ok, tests = verdict(block["trades"])
            out["tests"], out["pass"] = tests, ok
        else:
            out[label] = block

    print("\nPASS" if out["pass"] else "\nFAIL", out["tests"])
    e.OUT.mkdir(parents=True, exist_ok=True)
    (e.OUT / "residual_model.json").write_text(json.dumps(out, indent=1))
    print("wrote", e.OUT / "residual_model.json")


if __name__ == "__main__":
    control() if sys.argv[1:] == ["control"] else main()
