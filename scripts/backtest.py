"""Backtester for the frozen contenders.

  .venv/bin/python scripts/backtest.py train     check it reproduces the research results (Sep 1 to Oct 30)
  .venv/bin/python scripts/backtest.py freeze    record fingerprints of the frozen files
  .venv/bin/python scripts/backtest.py tune      open Nov 1 to 20, ONCE, and pick the winner
  .venv/bin/python scripts/backtest.py holdout   open Nov 22 to Dec 18, ONCE, for the winner only

Decisions are made by walking through each window minute by minute. A contender sees only the minutes up to now.
Opening a new period needs: files identical to results/freeze.json, everything committed, and the commit on GitHub.
"""
from __future__ import annotations

import hashlib
import json
import os
import subprocess
import sys
import time
import warnings
from dataclasses import dataclass
from pathlib import Path

os.environ.setdefault("PYTHONWARNINGS", "ignore")
warnings.filterwarnings("ignore")
sys.path.insert(0, str(Path(__file__).resolve().parent))

ROOT = Path(__file__).resolve().parents[1]
RESULTS = ROOT / "results"
FROZEN = ["scripts/backtest.py", "scripts/compare_models.py", "scripts/pair.py", "scripts/explore.py", "scripts/build_tables.py",
          "docs/november-test.md", "tests/test_backtest.py", "uv.lock"]
TABLES = [f"data/clean/{p}{t}.parquet" for p in ("", "silver_") for t in ("windows", "minutes")] + ["data/clean/gold_1m.parquet", "data/clean/silver_1m.parquet"]
PERIODS = {"tune": ("2026-11-01", "2026-11-21"), "holdout": ("2026-11-22", "2026-12-19")}

LEAD, FIRST, LAST = 1.5, 2, 9          # act at the end of minutes 2 to 9, so more than 5 minutes are left
MARGIN = 2.0                           # cents of claimed profit the neural network needs when trading alone
MIN_TRADES = 50
CONTENDERS = ["Rule", "Neural network", "Rule + neural network", "Rule + boosted trees"]
MODEL = {"Neural network": "net", "Rule + neural network": "net", "Rule + boosted trees": "trees"}


# ---------- money ----------
def fee(p: float) -> float:
    """Kalshi taker fee per contract, in dollars."""
    return 0.07 * p * (1 - p)


def settles_yes(strike: int, settle: int) -> bool:
    return settle >= strike            # a tie pays YES


def profit(price: float, won: bool) -> float:
    """Cents per contract, held to settlement."""
    return 100 * ((1.0 if won else 0.0) - price - fee(price))


# ---------- decisions ----------
@dataclass(frozen=True)
class Minute:
    """What is known at the end of one minute."""
    minute: int
    bid: float                         # YES bid and ask
    ask: float
    z: float | None = None             # gold's lead, in units of the volatility left
    net: float | None = None           # each model's chance of YES
    trees: float | None = None


def price(m: Minute, side: str) -> float:
    return m.ask if side == "yes" else 1 - m.bid


def claimed(m: Minute, side: str, model: str) -> float | None:
    """Cents of profit a model expects from buying `side` now."""
    p = getattr(m, model)
    if p is None:
        return None
    c = price(m, side)
    return 100 * ((p if side == "yes" else 1 - p) - c - fee(c))


def rule_side(m: Minute) -> str | None:
    if m.z is None or not FIRST <= m.minute <= LAST or abs(m.z) < LEAD:
        return None
    side = "yes" if m.z > 0 else "no"
    return side if 0 < price(m, side) < 1 else None


def decide(name: str, now: Minute) -> str | None:
    """Side to buy at the next minute's opening ask, or None."""
    if name == "Neural network":
        if not FIRST <= now.minute <= LAST:
            return None
        ok = [(claimed(now, s, "net"), s) for s in ("yes", "no") if 0 < price(now, s) < 1 and now.net is not None]
        best = max(ok, default=(None, None))
        return best[1] if best[0] is not None and best[0] >= MARGIN else None
    return rule_side(now)


@dataclass(frozen=True)
class Trade:
    side: str
    minute: int
    paid: float
    paid_late: float | None


def play(name: str, minutes: list[Minute], opens: dict, lates: dict) -> Trade | None:
    """Walk one window. opens[k], lates[k]: (bid, ask) at the open and the end of minute k + 1. One trade at most."""
    for now in minutes:
        side = decide(name, now)
        if side is None or now.minute not in opens:
            continue
        cost = lambda q: q[1] if side == "yes" else 1 - q[0]
        paid = cost(opens[now.minute])
        if not 0 < paid < 1:
            continue                   # nobody selling: the order does not fill, look again next minute
        if name.startswith("Rule +"):  # a second opinion on the rule's one trade, not a search for a later one
            c = claimed(now, side, MODEL[name])
            if c is None or c <= 0:
                return None
        late = cost(lates[now.minute]) if now.minute in lates else None
        return Trade(side, now.minute, paid, late if late is not None and 0 < late < 1 else None)
    return None


# ---------- choosing ----------
def choose(res: dict) -> tuple[str | None, str]:
    """The selection rule in docs/november-test.md. res[metal][contender] has mean and n."""
    g, s = res["gold"], res["silver"]
    mean = lambda d, c: d[c]["mean"] if d[c]["n"] else float("-inf")
    beats = [c for c in CONTENDERS[1:] if g[c]["n"] >= MIN_TRADES and s[c]["n"] >= MIN_TRADES and mean(g, c) > mean(g, "Rule") and mean(s, c) > mean(s, "Rule")]
    pick = max(beats, key=lambda c: mean(g, c), default="Rule")
    if mean(g, pick) <= 0:
        return None, f"{pick} was the best allowed choice but did not make money on gold, so the final test stays closed"
    return pick, "beat the plain rule on both metals" if beats else "no challenger beat the plain rule on both metals"


# ---------- data ----------
def load(metal: str, period: str):
    """Windows and minutes for one period, with exactly the same columns as explore.load()."""
    import polars as pl

    import explore as e
    import pair
    if period == "train":
        return pair.load("" if metal == "gold" else "silver_")
    real = pl.read_parquet
    def read(p, *a, **k):              # explore.load() only ever keeps split == "train": relabel the wanted split
        d = real(p, *a, **k)
        if str(p).endswith("windows.parquet"):
            d = d.filter(pl.col("split") == period).with_columns(pl.lit("train").alias("split"))
        return d
    pl.read_parquet = read
    try:
        return pair.load("" if metal == "gold" else "silver_")
    finally:
        pl.read_parquet = real


def chances(metal: str, m, period: str):
    """Model chances for every minute. Models learn from spot prices that end at least a day before the period."""
    import numpy as np
    import polars as pl

    import compare_models as cm
    import explore as e
    if period == "train":
        return pl.read_parquet(e.CLEAN / f"model_chances_{metal}.parquet")
    a, b = (cm.day_ts(d) for d in PERIODS[period])
    sp = cm.Spot(metal, "silver" if metal == "gold" else "gold", b)
    rows = m.filter(pl.col("minute").is_between(2, 14)).select("ticker", "open_ts", "day", "month", "minute", "yes", ((pl.col("bid") + pl.col("ask")) / 2).alias("Market price"))
    return cm.fold(sp, a, b, rows, np.random.default_rng(1))[0]


def simulate(metal: str, period: str) -> dict:
    import polars as pl

    import pair
    w, m = load(metal, period)
    c = chances(metal, m, period).select("ticker", "minute", pl.col("Neural network").alias("net"), pl.col("Boosted trees").alias("trees"))
    if period == "train":
        w = w.filter(pl.col("ticker").is_in(c["ticker"].unique().to_list()))
        m = m.filter(pl.col("ticker").is_in(w["ticker"].to_list()))
    bad = sum(settles_yes(a, b) != y for a, b, y in w.select("strike_c", "settle_c", "yes").iter_rows())
    d = m.filter(pl.col("minute") <= 14).join(pair.leads(m, pair.feed(metal)), on=["ticker", "minute"], how="left").join(c, on=["ticker", "minute"], how="left").sort("open_ts", "minute")
    out = {"windows": w.height, "days": w["day"].n_unique(), "result_mismatches": bad, "trades": {}}
    info = {t: (y, day) for t, y, day in w.select("ticker", "yes", "day").iter_rows()}
    trades = {n: [] for n in CONTENDERS}
    for (tk,), g in d.group_by("ticker", maintain_order=True):
        mins, opens, lates = [], {}, {}
        for r in g.iter_rows(named=True):
            if r["bid"] is None or r["ask"] is None:
                continue
            mins.append(Minute(r["minute"], r["bid"], r["ask"], r["z"], r["net"], r["trees"]))
            if r["n_bid"] is not None and r["n_ask"] is not None:
                opens[r["minute"]] = (r["n_bid"], r["n_ask"])
            if r["l_bid"] is not None and r["l_ask"] is not None:
                lates[r["minute"]] = (r["l_bid"], r["l_ask"])
        yes, day = info[tk]
        for n in CONTENDERS:
            t = play(n, mins, opens, lates)
            if t:
                won = yes == (t.side == "yes")
                worse = t.paid + .01
                trades[n].append({"ticker": tk, "day": day, "side": t.side, "minute": t.minute, "paid": t.paid, "won": won, "net": profit(t.paid, won),
                                  "late": None if t.paid_late is None else profit(t.paid_late, won), "worse": profit(worse, won)})
    for n, ts in trades.items():
        q = pl.DataFrame(ts, schema={"ticker": pl.String, "day": pl.String, "side": pl.String, "minute": pl.Int64, "paid": pl.Float64, "won": pl.Boolean, "net": pl.Float64, "late": pl.Float64, "worse": pl.Float64})
        by = q.group_by("day").agg(pl.col("net").sum())["net"]
        s = pair.S(q)
        out["trades"][n] = {**s, "late": pair.S(q, "late"), "worse": pair.S(q, "worse"), "win": q["won"].mean(), "paid": q["paid"].mean(), "total": q["net"].sum(),
                            "days_up": int((by > 0).sum()), "days": by.len(), "best_day": by.max(), "worst_day": by.min()}
        (ROOT / "data/reports").mkdir(parents=True, exist_ok=True)
        q.write_parquet(ROOT / f"data/reports/trades_{period}_{metal}_{n.replace(' + ', '_').replace(' ', '_').lower()}.parquet")
    return out


# ---------- guards ----------
def digest(f: str) -> str:
    return hashlib.sha256((ROOT / f).read_bytes()).hexdigest()


def git(*a: str) -> str:
    return subprocess.run(["git", *a], cwd=ROOT, capture_output=True, text=True, check=True).stdout.strip()


def may_open(period: str) -> dict:
    if (RESULTS / f"{period}.json").exists() or (RESULTS / f"{period}.opened").exists():
        sys.exit(f"{period} has already been opened. It is opened once.")
    frozen = json.loads((RESULTS / "freeze.json").read_text())["sha256"]
    changed = [f for f, h in frozen.items() if digest(f) != h]
    if changed:
        sys.exit(f"changed since the freeze: {changed}")
    tracked = [f for f in frozen if not f.startswith("data/")] + ["results/freeze.json"]
    if git("status", "--porcelain", "--", *tracked):
        sys.exit("frozen files are not committed")
    head = git("rev-parse", "HEAD")
    if not any(line.split()[0] == head for line in git("ls-remote", "origin").splitlines()):
        sys.exit("this commit is not on GitHub yet")
    return {"commit": head, "opened": time.strftime("%Y-%m-%d %H:%M:%S %Z")}


def report(res: dict) -> None:
    import pair
    for k, r in res.items():
        print(f"\n=== {k}: {r['windows']} windows, {r['days']} days, {r['result_mismatches']} results that disagree with strike and settlement")
        for n, s in r["trades"].items():
            if not s["n"]:
                print(f"  {n:22s} no trades")
                continue
            print(f"  {n:22s} {pair.show(s)} | late {pair.show(s['late'])} | 1c worse {pair.show(s['worse'])} | won {s['win']:.3f} paid {s['paid']:.3f} total {s['total']:.0f}c days up {s['days_up']}/{s['days']} best {s['best_day']:.0f}c worst {s['worst_day']:.0f}c")


def main() -> None:
    cmd = sys.argv[1] if len(sys.argv) == 2 else ""
    if cmd == "freeze":
        if (RESULTS / "tune.opened").exists():
            sys.exit("November is already open. The freeze cannot be changed.")
        RESULTS.mkdir(exist_ok=True)
        (RESULTS / "freeze.json").write_text(json.dumps({"frozen": time.strftime("%Y-%m-%d %H:%M:%S %Z"), "sha256": {f: digest(f) for f in FROZEN + TABLES}}, indent=1) + "\n")
        print("frozen", len(FROZEN + TABLES), "files")
    elif cmd == "train":
        report({k: simulate(k, "train") for k in ("gold", "silver")})
    elif cmd in PERIODS:
        stamp = may_open(cmd)
        winner = None
        if cmd == "holdout":
            winner = json.loads((RESULTS / "tune.json").read_text())["winner"]
            if not winner:
                sys.exit("no contender qualified in November, so the final test stays closed")
        (RESULTS / f"{cmd}.opened").write_text(json.dumps(stamp) + "\n")
        res = {k: simulate(k, cmd) for k in ("gold", "silver")}
        if cmd == "holdout":
            for r in res.values():
                r["trades"] = {winner: r["trades"][winner]}
        out = {**stamp, "results": res}
        if cmd == "tune":
            out["winner"], out["why"] = choose({k: r["trades"] for k, r in res.items()})
        (RESULTS / f"{cmd}.json").write_text(json.dumps(out, indent=1) + "\n")
        report(res)
        if cmd == "tune":
            print("\nWinner:", out["winner"], "|", out["why"])
    else:
        sys.exit(__doc__)


if __name__ == "__main__":
    main()
