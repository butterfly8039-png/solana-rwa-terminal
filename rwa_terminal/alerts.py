"""Premium / discount alerts on the live spread matrix.

An alert fires when an asset's DEX premium (vs CoinGecko) is at or beyond ``threshold_pct`` in
either direction. Each alert carries the same risk flags as the matrix, so a
+2% "premium" in a $4k pool is reported as an alert *with* ``THIN_LIQUIDITY``
and a HIGH risk level instead of being hidden or presented as an opportunity.

The browser UI polls ``/api/alerts`` and raises a desktop notification for
each new alert; agents use the ``get_premium_alerts`` MCP tool; anything else
(cron, a bot) can poll the REST endpoint.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from . import spread_engine

SEVERITY_ORDER = {"CRITICAL": 0, "WARNING": 1, "WATCH": 2}


def _severity(abs_spread: float, threshold: float, risk_level: str) -> str:
    if risk_level == "HIGH":
        return "WATCH"  # visible, but not something to act on as displayed
    if abs_spread >= 2 * threshold:
        return "CRITICAL"
    return "WARNING"


def evaluate_alerts(
    matrix: dict[str, Any],
    threshold_pct: float,
    min_liquidity_usd: float = 0.0,
    include_high_risk: bool = True,
) -> list[dict[str, Any]]:
    """Pure function: turn a spread matrix into a ranked list of alerts."""
    alerts = []
    for r in matrix.get("rows", []):
        spread = r.get("nav_spread_pct")
        if spread is None or abs(spread) < threshold_pct:
            continue
        if (r.get("liquidity_usd") or 0) < min_liquidity_usd:
            continue
        level = r.get("risk_level", "LOW")
        if level == "HIGH" and not include_high_risk:
            continue
        side = "PREMIUM" if spread > 0 else "DISCOUNT"
        severity = _severity(abs(spread), threshold_pct, level)
        flags = r.get("risk_flags") or []
        message = (
            f"{r['ticker']} trades at a {abs(spread):.2f}% {side.lower()} to CoinGecko "
            f"(DEX ${r.get('dex_price_usd') or 0:,.4f} vs ${r.get('reference_price_usd') or 0:,.4f})"
            + (f"; risk: {', '.join(flags)}" if flags else "")
        )
        alerts.append(
            {
                "id": f"{r['ticker']}:{side}",
                "ticker": r["ticker"],
                "underlying": r.get("underlying"),
                "side": side,
                "nav_spread_pct": spread,
                "threshold_pct": threshold_pct,
                "severity": severity,
                "risk_level": level,
                "risk_flags": flags,
                "dex_price_usd": r.get("dex_price_usd"),
                "reference_price_usd": r.get("reference_price_usd"),
                "liquidity_usd": r.get("liquidity_usd"),
                "volume_24h_usd": r.get("volume_24h_usd"),
                "message": message,
                "sources": r.get("sources"),
            }
        )
    alerts.sort(key=lambda a: (SEVERITY_ORDER[a["severity"]], -abs(a["nav_spread_pct"])))
    return alerts


async def check_alerts(
    threshold_pct: float = 0.5,
    min_liquidity_usd: float = 0.0,
    include_high_risk: bool = True,
) -> dict[str, Any]:
    if not (0 < threshold_pct <= 50):
        raise ValueError("threshold_pct must be between 0 and 50")
    if min_liquidity_usd < 0:
        raise ValueError("min_liquidity_usd must be >= 0")
    matrix = await spread_engine.build_spread_matrix()
    alerts = evaluate_alerts(matrix, threshold_pct, min_liquidity_usd, include_high_risk)
    return {
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "threshold_pct": threshold_pct,
        "min_liquidity_usd": min_liquidity_usd,
        "market_session": matrix.get("market_session"),
        "count": len(alerts),
        "alerts": alerts,
        "errors": matrix.get("errors", []),
        "severity_rules": {
            "CRITICAL": "|spread| >= 2x threshold and risk not HIGH",
            "WARNING": "|spread| >= threshold and risk not HIGH",
            "WATCH": "|spread| >= threshold but risk HIGH (thin pool, stale or missing price): do not trade as displayed",
        },
        "attribution": matrix.get("attribution"),
    }
