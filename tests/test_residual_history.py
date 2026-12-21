import sys
from pathlib import Path

import numpy as np
import polars as pl

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import residual_model as r


def test_correction_treats_up_and_down_alike():
    rng = np.random.default_rng(0)
    off, gap = rng.normal(size=400), rng.normal(size=(400, 1))
    y, win = (rng.random(400) < .5).astype(float), np.arange(400)
    a, sa = r.fit(gap, off, y, win)
    b, sb = r.fit(-gap, -off, 1 - y, win)
    assert np.allclose(a, b) and np.allclose(sa, sb)


def test_later_results_cannot_change_earlier_chances():
    rng = np.random.default_rng(1)
    days = [r.day_ts("2026-08-03") + 86400 * d for d in range(60)]
    ts = np.repeat(days, 20) + np.tile(np.arange(20) * 900, 60)
    T = pl.DataFrame({"open_ts": ts, "metal": ["gold"] * ts.size, "ticker": [str(i) for i in range(ts.size)], "off": rng.normal(size=ts.size)})
    T = T.with_columns(pl.Series("X", rng.normal(size=(ts.size, 1)), dtype=pl.Array(pl.Float64, 1)))
    y = (rng.random(ts.size) < .5).astype(float)
    cut = r.week_cuts()[2]
    z = np.where(ts >= cut - 86400, 1 - y, y)
    a, b = (r.walk(T, v, shrink=1.0, rolling=False)[0] for v in (y, z))
    early = np.isfinite(a) & (ts < cut + 7 * 86400)
    late = ts >= cut + 7 * 86400
    assert early.sum() > 100 and np.array_equal(a[early], b[early])
    assert not np.allclose(a[late], b[late], equal_nan=True)
