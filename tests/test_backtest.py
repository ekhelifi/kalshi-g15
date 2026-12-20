import sys
from pathlib import Path

import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import backtest as b
from backtest import Minute


def M(k, z=None, bid=.90, ask=.92, **kw):
    return Minute(k, bid, ask, z, **kw)


OPEN = {k: (.91, .93) for k in range(1, 15)}


def test_fee():
    assert b.fee(.5) == pytest.approx(.0175)
    assert b.fee(.93) == pytest.approx(b.fee(.07)) == pytest.approx(.004557)


def test_tie_pays_yes():
    assert b.settles_yes(400000, 400000)
    assert b.settles_yes(400000, 400001)
    assert not b.settles_yes(400000, 399999)


def test_profit():
    assert b.profit(.93, True) == pytest.approx(7 - .4557)
    assert b.profit(.93, False) == pytest.approx(-93 - .4557)


def test_rule_takes_first_qualifying_minute_and_pays_next_open():
    t = b.play("Rule", [M(2, 1.49), M(3, 1.5), M(4, 3)], {**OPEN, 3: (.94, .95)}, {3: (.95, .97)})
    assert (t.side, t.minute, t.paid, t.paid_late) == ("yes", 3, .95, .97)


def test_no_side_pays_one_minus_bid():
    t = b.play("Rule", [M(3, -2, bid=.08, ask=.10)], {3: (.07, .09)}, {})
    assert t.side == "no" and t.paid == pytest.approx(.93) and t.paid_late is None


@pytest.mark.parametrize("minute,trades", [(1, False), (2, True), (9, True), (10, False), (14, False)])
def test_only_minutes_2_to_9(minute, trades):
    for name, m in (("Rule", M(minute, 3)), ("Neural network", M(minute, 3, net=.999))):
        assert bool(b.play(name, [m], OPEN, {})) is trades


def test_unfilled_order_tries_again():
    t = b.play("Rule", [M(3, 2), M(4, 2)], {3: (.99, 1.0), 4: (.95, .96)}, {})
    assert t.minute == 4


def test_network_needs_two_cents():
    cost = 100 * (.92 + b.fee(.92))
    assert b.play("Neural network", [M(3, net=(cost + 1.99) / 100)], OPEN, {}) is None
    assert b.play("Neural network", [M(3, net=(cost + 2.01) / 100)], OPEN, {}).side == "yes"
    assert b.play("Neural network", [M(3, net=.5)], OPEN, {}).side == "no"


def test_second_opinion_judges_only_the_rules_trade():
    late_yes = [M(3, 2, net=.5, trees=.99), M(4, 2, net=.999, trees=.99)]
    assert b.play("Rule + neural network", late_yes, OPEN, {}) is None      # refused at minute 3, no second try
    assert b.play("Rule + boosted trees", late_yes, OPEN, {}).minute == 3
    assert b.play("Rule + neural network", [M(3, 2)], OPEN, {}) is None     # no model, no trade


@pytest.mark.parametrize("name", b.CONTENDERS)
def test_decision_ignores_later_minutes(name):
    rng = np.random.default_rng(0)
    for _ in range(300):
        path = [M(k, rng.normal(0, 1.5), bid=(x := rng.uniform(.02, .95)), ask=x + .02, net=rng.uniform(), trees=rng.uniform()) for k in range(1, 15)]
        t = b.play(name, path, OPEN, {})
        if t:
            cut = [m for m in path if m.minute <= t.minute]
            scrambled = cut + [M(k, rng.normal(0, 9), net=rng.uniform(), trees=rng.uniform()) for k in range(t.minute + 1, 15)]
            assert b.play(name, cut, OPEN, {}) == b.play(name, scrambled, OPEN, {}) == t


def R(gold, silver, n=100):
    f = lambda v: {c: {"mean": x, "n": n} for c, x in zip(b.CONTENDERS, v)}
    return {"gold": f(gold), "silver": f(silver)}


def test_choice():
    assert b.choose(R([2, 1, 3, 4], [0, 0, 1, 1]))[0] == "Rule + boosted trees"
    assert b.choose(R([2, 1, 3, 4], [0, 0, 1, -1]))[0] == "Rule + neural network"   # trees failed silver
    assert b.choose(R([2, 9, 9, 9], [0, -1, -1, -1]))[0] == "Rule"
    assert b.choose(R([-1, -2, -2, -2], [0, 0, 0, 0]))[0] is None
    assert b.choose(R([2, 9, 9, 9], [0, 9, 9, 9], n=49))[0] == "Rule"                # too few trades


class FakeSpot:
    def __new__(cls, p, o):
        import compare_models as cm
        s = object.__new__(cm.Spot)
        n, s.t0 = p.size, 0
        s.n, s.p, s.s = n, [p, o], []
        for a in (p, o):
            r = np.diff(a, prepend=np.nan)
            vol = lambda w: np.array([np.sqrt(np.nanmean(r[max(0, i - w + 1):i + 1] ** 2)) if i else np.nan for i in range(n)])
            s.s.append((vol(60), vol(10)))
        s.r, s.slot = np.diff(p, prepend=np.nan), (np.arange(n) // 15) % 96
        return s


def test_model_inputs_ignore_the_future():
    rng = np.random.default_rng(2)
    p, o = (np.cumsum(rng.normal(0, 1, 400)) for _ in range(2))
    q, u = p.copy(), o.copy()
    q[207:] += 50
    u[207:] -= 50
    season, at = np.ones(96), (np.array([200]), np.array([6]))
    (a, _), (c, _) = FakeSpot(p, o).features(*at, season), FakeSpot(q, u).features(*at, season)
    assert np.array_equal(a, c)
    d, _ = FakeSpot(q, u).features(np.array([200]), np.array([7]), season)
    assert not np.array_equal(a, d)


def test_real_volatility_and_lead_ignore_the_future():
    import polars as pl

    import pair
    f = pair.feed("gold")
    cut = 1788000000 + 3 * 86400                                               # a Tuesday in training
    old, new = f.filter(pl.col("end_ts").is_between(cut - 9000, cut)), f.filter(pl.col("end_ts").is_between(cut - 9000, cut + 9000))
    m = pl.DataFrame({"ticker": ["a"], "minute": [6], "end_ts": [cut], "open_ts": [cut - 360]})
    assert pair.leads(m, old).equals(pair.leads(m, new)) and pair.leads(m, old).height == 1


def test_models_learn_only_from_before_the_period(monkeypatch):
    """Scramble every price from one day before the period onward: what the models are taught must not change."""
    import polars as pl

    import compare_models as cm
    taught = []

    def spy(name, seed, x, y, xt):
        return name, np.full(len(xt), float(x.sum() + 1000 * y.sum() + (x ** 2).sum()))

    monkeypatch.setattr(cm, "fit_predict", spy)
    monkeypatch.setattr(cm, "SEEDS", 1)
    rng = np.random.default_rng(5)
    n, start, cut = 9000, 8000, 8000 - 1440
    p, o = (np.cumsum(rng.normal(0, 1, n)) for _ in range(2))
    rows = pl.DataFrame({"ticker": ["a", "b"], "open_ts": [60 * 8100, 60 * 8115], "day": ["d", "d"], "minute": [5, 5], "yes": [True, False]})
    for shift in (0, 1):
        q, u = p.copy(), o.copy()
        if shift:
            q[cut:] += rng.normal(0, 40, n - cut)
            u[cut:] += rng.normal(0, 40, n - cut)
        te, _ = cm.fold(FakeSpot(q, u), 60 * start, 60 * n, rows, np.random.default_rng(1))
        taught.append(te["Simple model"].to_list())
    assert taught[0] == taught[1]
    q = p.copy()
    q[cut - 100] += 40                                                          # the last training day does matter
    te, _ = cm.fold(FakeSpot(q, o), 60 * start, 60 * n, rows, np.random.default_rng(1))
    assert te["Simple model"].to_list() != taught[0]
