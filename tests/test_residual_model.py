import sys
from pathlib import Path

import numpy as np
import polars as pl
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import residual_model as r


def test_holdout_start_is_after_used_end():
    assert r.day_ts(r.END) <= r.day_ts(r.HOLD_START)
    assert r.day_ts("2026-11-20") < r.day_ts(r.HOLD_START)


def test_load_used_refuses_holdout_dates():
    w, m = r.load_used("gold")
    assert set(w["period"].unique()) <= set(r.USED)
    assert w["open_ts"].max() < r.day_ts(r.HOLD_START)
    assert m["open_ts"].max() < r.day_ts(r.HOLD_START)


def test_feed_stops_before_holdout():
    g = r.feed("gold")
    assert g["end_ts"].max() < r.day_ts(r.HOLD_START)


def test_features_use_only_current_and_past_spot():
    live, X = r.feature_table("gold")
    assert live.height == X.shape[0]
    assert live["minute"].min() >= 2 and live["minute"].max() <= 9
    # a later minute in the same window must not be required to build an earlier row
    one = live.filter(pl.col("ticker") == live["ticker"][0]).sort("minute")
    assert one["end_ts"].is_sorted()


def test_shrink_zero_returns_market():
    n_train, n_test = 240, 4
    train_ts = [r.day_ts("2026-08-10")] * n_train
    test_ts = [r.day_ts("2026-09-02")] * n_test
    T = pl.DataFrame({
        "open_ts": train_ts + test_ts,
        "metal": ["gold"] * (n_train + n_test),
        "ticker": [f"t{i}" for i in range(n_train + n_test)],
        "off": np.linspace(-0.4, 0.4, n_train + n_test),
        "X": np.zeros((n_train + n_test, len(r.INPUTS))),
    })
    y = (np.arange(n_train + n_test) % 2).astype(float)
    ch, _ = r.walk(T, y, shrink=0.0, rolling=False)
    scored = np.isfinite(ch)
    assert scored.sum() == n_test
    assert np.allclose(ch[scored], r.sigmoid(T["off"].to_numpy()[scored]))


def test_pass_rule_requires_every_gate():
    good = {
        "gold": {"mean": 1.2, "ci": 0.5, "n": 80, "worse": {"mean": 0.2}, "month": {m: {"mean": 0.4} for m in ("2026-09", "2026-10", "2026-11")}},
        "silver": {"mean": 0.3, "n": 80},
    }
    ok, tests = r.verdict(good)
    assert ok and all(tests.values())
    bad = {**good, "gold": {**good["gold"], "month": {**good["gold"]["month"], "2026-11": {"mean": -0.1}}}}
    ok, tests = r.verdict(bad)
    assert not ok and tests["gold profitable every scored month"] is False
