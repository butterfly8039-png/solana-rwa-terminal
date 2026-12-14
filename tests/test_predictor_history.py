"""Offline tests for the next-open backtest and the hour-alignment helper."""

from datetime import date, datetime, time, timezone

from rwa_terminal import predictor
from rwa_terminal import spread_engine as se
from rwa_terminal.history import value_at


def _ts(d: date, t: time) -> int:
    return int(datetime.combine(d, t, tzinfo=se.ET).timestamp())


def test_value_at_respects_tolerance():
    s = [(1000, 1.0), (4600, 2.0)]
    assert value_at(s, 4600) == 2.0
    assert value_at(s, 5000) == 2.0
    assert value_at(s, 999) is None
    assert value_at(s, 4600 + 3000, tolerance=2400) is None


def test_backtest_scores_gap_against_naive_baseline():
    # Two sessions: Fri 11 Dec closes at 100; Mon 14 Dec opens at 103.
    # On-chain pre-market (09:00 ET Monday) already reads 102.5, so the model
    # should beat the no-gap baseline and call the direction right.
    fri, thu, mon = date(2026, 12, 11), date(2026, 12, 10), date(2026, 12, 14)
    reference = sorted([
        (_ts(thu, time(16)), 99.0), (_ts(fri, time(10)), 99.5), (_ts(fri, time(16)), 100.0),
        (_ts(mon, time(10)), 103.0),
    ])
    onchain = sorted([(_ts(fri, time(9)), 99.4), (_ts(mon, time(9)), 102.5)])
    now = datetime(2026, 12, 14, 16, 0, tzinfo=timezone.utc)  # 11:00 ET Monday
    bt = predictor.backtest(onchain, reference, now, days=7)
    assert bt["sessions"] == 2
    mon_row = next(s for s in bt["history"] if s["date"] == "2026-12-14")
    assert mon_row["weekend_gap"] is True
    assert round(mon_row["actual_gap_pct"], 2) == 3.0
    assert bt["direction_hit_rate"] == 1.0
    assert bt["mae_pct"] < bt["naive_mae_pct"]
    assert bt["improvement_vs_naive_pct"] > 0


def test_session_helpers():
    assert se.is_trading_day(date(2026, 12, 14))
    assert not se.is_trading_day(date(2026, 12, 25))
    assert se.previous_trading_day(date(2026, 12, 28)) == date(2026, 12, 24)
    assert se.session_bounds(date(2026, 12, 24))[1].hour == 13
    assert se.is_market_open_at(datetime(2026, 12, 14, 15, 0, tzinfo=timezone.utc))
    assert not se.is_market_open_at(datetime(2026, 12, 13, 15, 0, tzinfo=timezone.utc))
