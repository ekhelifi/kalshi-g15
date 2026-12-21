import sys
from pathlib import Path

import numpy as np
import polars as pl

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import train_history as h


def fake(n=30000, seed=0):
    rng = np.random.default_rng(seed)
    t = 1700000040 // 900 * 900 + 60 * np.arange(n)
    mid = 2000 * np.exp(np.cumsum(rng.normal(0, 1e-4, n)))
    return pl.DataFrame({"end_ts": t, "mid": mid, "traded": True, **{f"{s}_{k}_m": mid * 1000 * (1 + d) for s in ("bid", "ask") for k, d in (("high", 1e-5), ("low", -1e-5))}})


def test_inputs_ignore_the_future():
    d, cut = fake(), 20007
    jump = [c for c in d.columns if c not in ("end_ts", "traded")]
    later = d.with_columns(pl.when(pl.int_range(pl.len()) > cut).then(pl.col(c) * 1.05).otherwise(c).alias(c) for c in jump)
    a, b = h.Gold(d), h.Gold(later)
    sea = a.season(d["end_ts"][15000])
    assert np.array_equal(sea, b.season(d["end_ts"][15000]))
    one = (np.array([cut - 6]), np.array([cut]), np.array([6]), sea)
    (x, ok), (y, _) = a.inputs(*one), b.inputs(*one)
    assert ok.all() and np.array_equal(x, y)
    nxt = (np.array([cut - 6]), np.array([cut + 1]), np.array([7]), sea)
    assert not np.array_equal(a.inputs(*nxt)[0], b.inputs(*nxt)[0])


def test_examples_stay_inside_their_dates():
    g = h.Gold(fake())
    lo, hi = g.t[12000], g.t[20000]
    _, _, _, i0, now = h.examples(g, g.season(lo), lo, hi, np.random.default_rng(0))
    assert g.t[i0].min() >= lo and (g.t[i0] + 900).max() < hi and ((now - i0) >= 1).all() and ((now - i0) <= 14).all()


def test_mirror_image_gives_opposite_answer():
    x = np.random.default_rng(0).normal(size=(50, len(h.DIRECTION + h.SETTING))).astype(np.float32)
    m = x.copy()
    m[:, :len(h.DIRECTION)] *= -1
    f = lambda q: 1 / (1 + np.exp(-(q[:, 0] + .3 + q[:, 8] * q[:, 1])))
    assert np.allclose(h.both_ways(f, x) + h.both_ways(f, m), 1)


def test_usual_movement_ahead_uses_the_right_minutes():
    g = h.Gold(fake())
    lively = np.ones(2880)
    i = 20000
    lively[(g.minute[i] + 1) % 1440::1440] = 101.                            # only the very next minute is lively
    sea = np.r_[0., np.cumsum(lively)]
    col = len(h.DIRECTION) + h.SETTING.index("usual movement ahead vs last hour")
    at = lambda now: g.inputs(np.array([now - 5]), np.array([now]), np.array([5]), sea)[0][0, col]
    assert np.isclose(at(i), .5 * np.log(11), atol=1e-5)                     # ten minutes ahead: (101 + 9) / 10 = 11
    assert at(i + 1) < 0                                                     # one minute later it is in the past
