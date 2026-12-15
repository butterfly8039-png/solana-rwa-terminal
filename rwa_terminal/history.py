"""Hourly price history: GeckoTerminal pool OHLCV (on-chain) vs CoinGecko market_chart (reference).

Both series are keyed by the *end* of each UTC hour so they line up exactly:

* on-chain  - ``GET /networks/solana/pools/{pool}/ohlcv/hour?token={mint}`` (candle close)
* reference - ``GET /coins/{id}/market_chart?vs_currency=usd&days=N`` (hourly points for N <= 90)

The spread history, the next-open predictor and its backtest are all built on
these two aligned series.
"""

from __future__ import annotations

import asyncio
from bisect import bisect_right
from datetime import datetime, timezone
from typing import Any

from . import coingecko_rwa as cg
from . import spread_engine as se
from .config import Asset, find_asset
from .http_utils import UpstreamError, cache, to_float

HISTORY_TTL = 900.0  # 15 min: history moves slowly and the public tiers are rate-limited
MAX_DAYS = 30
_sem = asyncio.Semaphore(3)  # keep bursts under public CoinGecko / GeckoTerminal limits

Series = list[tuple[int, float]]  # (unix seconds at hour end, price)


async def fetch_onchain_hourly(pool: str, mint: str, hours: int) -> list[dict]:
    """Hourly candles for the asset side of a pool, oldest first, keyed by hour end."""
    hours = max(1, min(int(hours), 1000))

    async def _load() -> list[dict]:
        async with _sem:
            payload, _ = await cg._onchain(
                f"/networks/solana/pools/{pool}/ohlcv/hour",
                {"aggregate": 1, "limit": hours, "currency": "usd", "token": mint},
            )
        rows = (((payload or {}).get("data") or {}).get("attributes") or {}).get("ohlcv_list") or []
        now_s = int(datetime.now(timezone.utc).timestamp())
        out = []
        for r in rows:
            if not isinstance(r, list) or len(r) < 6:
                continue
            c = to_float(r[4])
            if c is None or c <= 0:
                continue
            # key by hour end; the in-progress candle is keyed by "now"
            out.append({"t": min(int(r[0]) + 3600, now_s), "open": to_float(r[1]), "close": c, "volume_usd": to_float(r[5]) or 0.0})
        out.sort(key=lambda x: x["t"])
        return out

    return await cache.get_or_set(f"hist:gt:{pool}:{mint}:{hours}", HISTORY_TTL, _load, swr=True)


async def fetch_reference_hourly(coin_id: str, days: int) -> Series:
    """CoinGecko hourly reference prices, oldest first (seconds, price)."""
    days = max(1, min(int(days), 90))

    async def _load() -> Series:
        async with _sem:
            data, _ = await cg._rest(f"/coins/{coin_id}/market_chart", {"vs_currency": "usd", "days": days})
        pts = []
        for p in (data or {}).get("prices") or []:
            if isinstance(p, list) and len(p) == 2 and to_float(p[1]):
                pts.append((int(p[0] // 1000), float(p[1])))
        pts.sort()
        return pts

    return await cache.get_or_set(f"hist:cg:{coin_id}:{days}", HISTORY_TTL, _load, swr=True)


def value_at(series: Series, t: int, tolerance: int = 2400) -> float | None:
    """Latest point at or before ``t`` (within tolerance seconds)."""
    if not series:
        return None
    i = bisect_right(series, (t, float("inf"))) - 1
    if i < 0 or t - series[i][0] > tolerance:
        return None
    return series[i][1]


async def resolve_asset(identifier: str) -> tuple[Asset, dict]:
    """Return the asset and its live matrix row (pool address, coin id, prices)."""
    asset = find_asset(identifier)
    if asset is None:
        raise ValueError(f"Unknown tokenized asset: {identifier!r}")
    matrix = await se.build_spread_matrix()
    row = next(r for r in matrix["rows"] if r["mint"] == asset.mint)
    return asset, row


async def load_aligned(asset: Asset, row: dict, days: int) -> dict[str, Any]:
    """Fetch both hourly series for an asset. The reference falls back to on-chain if CoinGecko fails."""
    pool = (row.get("top_pool") or {}).get("address")
    coin_id = row.get("coingecko_id")
    if not pool:
        raise UpstreamError("geckoterminal", f"no Solana pool known for {asset.ticker}")
    onchain_task = fetch_onchain_hourly(pool, asset.mint, days * 24 + 48)
    ref_task = fetch_reference_hourly(coin_id, days + 2) if coin_id else None
    onchain = await onchain_task
    reference: Series = []
    ref_source = "coingecko"
    ref_error = None
    if ref_task is not None:
        try:
            reference = await ref_task
        except UpstreamError as exc:
            ref_error = exc.message
    if not reference:
        ref_source = "geckoterminal (fallback: CoinGecko history unavailable)"
    return {
        "pool": pool,
        "coin_id": coin_id,
        "onchain": onchain,
        "onchain_series": [(c["t"], c["close"]) for c in onchain],
        "reference_series": reference,
        "reference_source": ref_source,
        "reference_error": ref_error,
    }


async def spread_history(identifier: str, days: int = 7) -> dict[str, Any]:
    """Hourly DEX premium (on-chain close vs CoinGecko reference), tagged with the NYSE session."""
    days = max(1, min(int(days), MAX_DAYS))
    asset, row = await resolve_asset(identifier)
    data = await load_aligned(asset, row, days)
    now = int(datetime.now(timezone.utc).timestamp())
    start = now - days * 86400
    ref = data["reference_series"]
    points = []
    for c in data["onchain"]:
        if c["t"] < start:
            continue
        r = value_at(ref, c["t"])
        spread = se.compute_nav_spread_pct(c["close"], r)
        points.append(
            {
                "t": c["t"],
                "dex": round(c["close"], 6),
                "ref": round(r, 6) if r else None,
                "spread_pct": spread,
                "market_open": se.is_market_open_at(datetime.fromtimestamp(c["t"] - 1, timezone.utc)),
                "volume_usd": round(c["volume_usd"], 2),
            }
        )

    def _avg_abs(pts):
        vals = [abs(p["spread_pct"]) for p in pts if p["spread_pct"] is not None]
        return round(sum(vals) / len(vals), 4) if vals else None

    open_pts = [p for p in points if p["market_open"]]
    closed_pts = [p for p in points if not p["market_open"]]
    avg_open, avg_closed = _avg_abs(open_pts), _avg_abs(closed_pts)
    priced = [p for p in points if p["spread_pct"] is not None]
    widest = max(priced, key=lambda p: abs(p["spread_pct"])) if priced else None
    return {
        "asset": asset.ticker,
        "underlying": asset.underlying,
        "days": days,
        "pool": data["pool"],
        "coingecko_id": data["coin_id"],
        "reference_source": data["reference_source"],
        "reference_error": data["reference_error"],
        "points": points,
        "stats": {
            "hours": len(points),
            "hours_priced": len(priced),
            "avg_abs_spread_open_pct": avg_open,
            "avg_abs_spread_closed_pct": avg_closed,
            "closed_widening_x": round(avg_closed / avg_open, 2) if avg_open and avg_closed else None,
            "share_outside_band_closed": _share_outside(closed_pts),
            "share_outside_band_open": _share_outside(open_pts),
            "widest_spread_pct": widest["spread_pct"] if widest else None,
            "widest_at": datetime.fromtimestamp(widest["t"], timezone.utc).isoformat() if widest else None,
        },
        "sources": row.get("sources"),
        "method": "Spread = (GeckoTerminal hourly pool close - CoinGecko hourly reference) / reference. "
        "Hours are tagged with NYSE regular-session status (holidays and early closes included).",
    }


def _share_outside(pts: list[dict]) -> float | None:
    vals = [p["spread_pct"] for p in pts if p["spread_pct"] is not None]
    if not vals:
        return None
    t = se.get_settings().signal_threshold_pct
    return round(sum(abs(v) >= t for v in vals) / len(vals), 3)
