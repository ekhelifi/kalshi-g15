import sys
from datetime import datetime
from pathlib import Path

import numpy as np
import polars as pl
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import paper as p


def test_paper_starts_after_the_closed_weeks():
    assert p.START >= int(datetime(2026, 12, 21, 18, 0, tzinfo=p.ET).timestamp())
    assert p.LOOKBACK_FROM.isoformat() >= "2026-12-10"


def rows(**k):
    base = dict(ticker=["a"] * 3, open_ts=[p.START] * 3, day=["d"] * 3, month=["m"] * 3, minute=[2, 3, 4], yes=[True] * 3,
                bid=[.48, .48, .48], ask=[.50, .50, .50], n_bid=[.48, .48, .48], n_ask=[.52, .53, .54], l_bid=[.48] * 3, l_ask=[.55] * 3)
    base.update(k)
    return pl.DataFrame(base)


def test_buys_at_next_minutes_ask_once_per_window():
    t = p.score(rows(), np.array([.9, .9, .9]), 1.0)
    assert t.height == 1 and t["minute"][0] == 2 and t["side"][0] == "yes"
    assert t["fill"][0] == pytest.approx(.52)
    assert t["net"][0] == pytest.approx(100 * (1 - .52 - .07 * .52 * .48))


def test_no_trade_when_weight_is_zero():
    assert p.score(rows(), np.array([.9, .9, .9]), 0.0).height == 0


def test_up_and_down_alike():
    up = p.score(rows(), np.array([.9, .9, .9]), .5)
    down = p.score(rows(yes=[False] * 3, bid=[.50] * 3, ask=[.52] * 3, n_bid=[.48, .47, .46], n_ask=[.52] * 3), np.array([.1, .1, .1]), .5)
    assert up["side"][0] == "yes" and down["side"][0] == "no"
    assert up["claimed"][0] == pytest.approx(down["claimed"][0]) and up["net"][0] == pytest.approx(down["net"][0])


def many(first, rest, n=1200):
    noise = np.where(np.arange(n) % 2 == 0, 1., -1.)
    return pl.DataFrame({"open_ts": np.arange(n), "day": [str(i // 10) for i in range(n)], "net": np.where(np.arange(n) < 1000, first, rest) + noise})


def test_decision_uses_only_the_first_1000_trades():
    assert p.decision(many(3., -500.)) == "DECISION: trade small"
    assert "stop" in p.decision(many(-3., 500.))
    assert p.decision(many(3., 3., n=700)).startswith("no decision yet: 300")


def test_refuses_changed_files(monkeypatch):
    if not p.FREEZE.exists():
        pytest.skip("not frozen yet")
    monkeypatch.setattr(p, "digest", lambda f: "changed")
    with pytest.raises(SystemExit):
        p.load_frozen()
