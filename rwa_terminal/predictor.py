"""Next-open predictor: read the US opening gap from 24/7 on-chain xStock trading.

While NYSE/NASDAQ are shut, Solana xStock pools keep trading, so the on-chain
price absorbs weekend / overnight news before Wall Street opens. The model:

* ``last_close``    = CoinGecko reference price at the last regular-session close (16:00 ET,
                      13:00 on early-close days), when arbitrage keeps it pinned to the underlying.
* ``raw_forecast``  = the live Solana on-chain price (GeckoTerminal).
* ``predicted_open`` = raw forecast corrected by the model's own mean bias over the backtest.
* ``implied_gap``   = predicted_open / last_close - 1.

Backtest (walk-forward, last 30 days of hourly data, every NYSE session):
prediction = on-chain close of the 08:00-09:00 ET hour (the last full hour before the bell);
actual     = CoinGecko reference at 10:00 ET (first full hour after the open, once
             arbitrage has reconnected); baseline = previous close (the "no-gap" guess).
We report direction hit rate, mean absolute error and the improvement over the baseline.
"""

from __future__ import annotations

import asyncio
from datetime import datetime, time, timedelta, timezone
from typing import Any

from . import spread_engine as se
from .config import ASSETS, Asset
from .history import Series, load_aligned, value_at
from .http_utils import UpstreamError, cache

BACKTEST_DAYS = 30
PREDICTOR_TTL = 600.0  # recomputed in the background at most every 10 min
PRED_TIME = time(9, 0)     # hour end of the last full pre-market hour
ACTUAL_TIME = time(10, 0)  # first full hour of the regular session
PREDICTOR_MAX_ASSETS = 12  # two 30-day hourly series per asset: keep within public rate limits
MIN_MOVE_FOR_DIRECTION = 0.10  # %, gaps smaller than this are not scored for direction


def _ts(d, t) -> int:
    return int(datetime.combine(d, t, tzinfo=se.ET).timestamp())


def _last_close_before(now: datetime) -> datetime:
    d = now.astimezone(se.ET).date()
    for _ in range(10):
        b = se.session_bounds(d)
        if b and b[1] <= now:
            return b[1]
        d -= timedelta(days=1)
    raise ValueError("no recent session close")


def backtest(onchain: Series, reference: Series, now: datetime, days: int = BACKTEST_DAYS) -> dict[str, Any]:
    """Walk-forward test of 'on-chain pre-market price predicts the open' on each past session."""
    ref = reference or onchain
    sessions = []
    d = now.astimezone(se.ET).date()
    for _ in range(days + 1):
        b = se.session_bounds(d)
        if b and _ts(d, ACTUAL_TIME) <= now.timestamp():
            prev = se.previous_trading_day(d)
            close_t = int(se.session_bounds(prev)[1].timestamp())
            last_close = value_at(ref, close_t)
            pred = value_at(onchain, _ts(d, PRED_TIME), tolerance=7200)
            actual = value_at(ref, _ts(d, ACTUAL_TIME))
            if last_close and pred and actual:
                gap_pred = (pred / last_close - 1) * 100
                gap_act = (actual / last_close - 1) * 100
                sessions.append(
                    {
                        "date": d.isoformat(),
                        "prev_close": round(last_close, 6),
                        "predicted": round(pred, 6),
                        "actual": round(actual, 6),
                        "predicted_gap_pct": round(gap_pred, 4),
                        "actual_gap_pct": round(gap_act, 4),
                        "error_pct": round((pred - actual) / actual * 100, 4),
                        "naive_error_pct": round((last_close - actual) / actual * 100, 4),
                        "weekend_gap": (d - prev).days > 1,
                    }
                )
        d -= timedelta(days=1)
    sessions.sort(key=lambda s: s["date"])
    n = len(sessions)
    if not n:
        return {"sessions": 0, "history": []}
    scored = [s for s in sessions if abs(s["actual_gap_pct"]) >= MIN_MOVE_FOR_DIRECTION]
    hits = sum((s["predicted_gap_pct"] > 0) == (s["actual_gap_pct"] > 0) for s in scored)
    mae = sum(abs(s["error_pct"]) for s in sessions) / n
    mae_naive = sum(abs(s["naive_error_pct"]) for s in sessions) / n
    bias = sum(s["error_pct"] for s in sessions) / n
    wk = [s for s in sessions if s["weekend_gap"]]
    return {
        "sessions": n,
        "direction_scored": len(scored),
        "direction_hit_rate": round(hits / len(scored), 3) if scored else None,
        "mae_pct": round(mae, 4),
        "naive_mae_pct": round(mae_naive, 4),
        "improvement_vs_naive_pct": round((1 - mae / mae_naive) * 100, 1) if mae_naive else None,
        "mean_bias_pct": round(bias, 4),
        "weekend_sessions": len(wk),
        "weekend_mae_pct": round(sum(abs(s["error_pct"]) for s in wk) / len(wk), 4) if wk else None,
        "history": sessions[-12:],
    }


def _confidence(bt: dict, volume_since_close: float, liquidity: float | None) -> str:
    hr = bt.get("direction_hit_rate") or 0
    n = bt.get("sessions") or 0
    beats = (bt.get("improvement_vs_naive_pct") or 0) > 0
    if n >= 8 and hr >= 0.65 and beats and volume_since_close >= 25_000 and (liquidity or 0) >= 250_000:
        return "HIGH"
    if n >= 5 and hr >= 0.5 and beats:
        return "MEDIUM"
    return "LOW"


async def predict_asset(asset: Asset, row: dict, now: datetime) -> dict[str, Any]:
    base = {"ticker": asset.ticker, "underlying": asset.underlying, "underlying_symbol": asset.underlying_symbol,
            "asset_class": asset.asset_class, "sources": row.get("sources")}
    try:
        data = await load_aligned(asset, row, BACKTEST_DAYS)
    except UpstreamError as exc:
        return {**base, "ok": False, "error": exc.message}
    onchain, ref = data["onchain_series"], data["reference_series"]
    bt = backtest(onchain, ref, now)

    close_dt = _last_close_before(now)
    t_close = int(close_dt.timestamp())
    last_close = value_at(ref or onchain, t_close)
    live = row.get("dex_price_usd")
    vol_since = sum(c["volume_usd"] for c in data["onchain"] if c["t"] > t_close)
    session = se.market_session_status(now)

    out = {**base, "ok": True, "reference_source": data["reference_source"], "last_close_at": close_dt.isoformat(),
           "last_close": last_close, "onchain_now": live, "onchain_volume_since_close_usd": round(vol_since, 2),
           "liquidity_usd": row.get("liquidity_usd"), "backtest": bt}
    if session["is_open"]:
        today = now.astimezone(se.ET).date()
        pred = value_at(onchain, _ts(today, PRED_TIME), tolerance=7200)
        actual = value_at(ref or onchain, _ts(today, ACTUAL_TIME)) if now.timestamp() >= _ts(today, ACTUAL_TIME) else None
        out.update({"state": "SESSION_LIVE", "todays_prediction": pred, "todays_actual": actual,
                    "todays_error_pct": round((pred - actual) / actual * 100, 4) if pred and actual else None})
        return out

    bias = bt.get("mean_bias_pct") or 0.0
    predicted = live / (1 + bias / 100) if live else None
    out.update(
        {
            "state": "FORECASTING",
            "next_open_et": session["next_change_et"],
            "raw_forecast": live,
            "predicted_open": round(predicted, 6) if predicted else None,
            "implied_gap_pct": round((predicted / last_close - 1) * 100, 4) if predicted and last_close else None,
            "confidence": _confidence(bt, vol_since, row.get("liquidity_usd")),
        }
    )
    return out


async def predict_open(now: datetime | None = None) -> dict[str, Any]:
    # Live calls share one key and are served stale-while-revalidate; an explicit ``now`` (tests,
    # replays) gets its own key so it never reuses a live result.
    key = "predictor:live" if now is None else "predictor:" + now.isoformat()
    fixed_now = now

    async def _load():
        now = fixed_now or datetime.now(timezone.utc)  # a background refresh must use the time it runs
        matrix = await se.build_spread_matrix(now)
        rows = {r["mint"]: r for r in matrix["rows"]}
        picked = se.deepest_assets(matrix["rows"], PREDICTOR_MAX_ASSETS, classes=se.SESSION_BOUND_CLASSES)
        results = await asyncio.gather(*(predict_asset(a, rows[a.mint], now) for a in picked))
        ok = [r for r in results if r.get("ok") and r["backtest"].get("sessions")]
        tot = sum(r["backtest"]["sessions"] for r in ok)
        agg = None
        if tot:
            scored = sum(r["backtest"]["direction_scored"] for r in ok)
            hits = sum((r["backtest"]["direction_hit_rate"] or 0) * r["backtest"]["direction_scored"] for r in ok)
            mae = sum(r["backtest"]["mae_pct"] * r["backtest"]["sessions"] for r in ok) / tot
            naive = sum(r["backtest"]["naive_mae_pct"] * r["backtest"]["sessions"] for r in ok) / tot
            agg = {
                "sessions": tot,
                "direction_hit_rate": round(hits / scored, 3) if scored else None,
                "mae_pct": round(mae, 4),
                "naive_mae_pct": round(naive, 4),
                "improvement_vs_naive_pct": round((1 - mae / naive) * 100, 1) if naive else None,
            }
        return {
            "generated_at": now.isoformat(timespec="seconds"),
            "market_session": matrix["market_session"],
            "aggregate_backtest": agg,
            "universe": len(ASSETS),
            "selection": f"top {PREDICTOR_MAX_ASSETS} session-bound assets by live pool liquidity",
            "assets": results,
            "method": __doc__.strip(),
        }

    return await cache.get_or_set(key, PREDICTOR_TTL, _load, swr=True)
