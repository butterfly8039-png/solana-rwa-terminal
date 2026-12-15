"""Deterministic DEX-premium signals for Solana tokenized stocks and RWAs.

* ``nav_spread_pct``  = (Solana DEX price - CoinGecko reference) / reference * 100
* ``trade_signal``    = DISCOUNT_BUY (<= -0.5%) | FAIR_VALUE | PREMIUM_OVERPRICED (>= +0.5%)
* ``market_session_status`` from US Eastern time against the NYSE/NASDAQ calendar.

All functions are pure given their inputs (``now`` is injectable) so the
signals are reproducible and unit-testable.
"""

from __future__ import annotations

import asyncio
from datetime import date, datetime, time, timedelta, timezone
from typing import Any
from zoneinfo import ZoneInfo

from . import coingecko_rwa as cg
from . import jupiter_quote as jup
from .config import ASSETS, USDC_MINT, Asset, find_asset, get_settings
from .http_utils import UpstreamError, to_float

ET = ZoneInfo("America/New_York")
MARKET_OPEN = time(9, 30)
MARKET_CLOSE = time(16, 0)
EARLY_CLOSE = time(13, 0)

STATUS_OPEN = "US MARKET OPEN (Tight Arbitrage)"
STATUS_CLOSED = "AFTER-HOURS / WEEKEND (Wide On-Chain Spread Risk)"

SIGNAL_DISCOUNT = "DISCOUNT_BUY"
SIGNAL_FAIR = "FAIR_VALUE"
SIGNAL_PREMIUM = "PREMIUM_OVERPRICED"
SIGNAL_NO_DATA = "NO_DATA"

# Below this pool depth a spread is flagged: a few hundred dollars can move the price.
THIN_LIQUIDITY_USD = 50_000.0
LOW_VOLUME_USD = 10_000.0
STALE_REFERENCE_MINUTES = 30.0
# A gap this wide between two prices of the same token is almost never a trade: it is a split,
# a re-denomination or a stale CoinGecko link. Shown, but flagged HIGH risk.
REFERENCE_MISMATCH_PCT = 20.0
# Assets whose underlying trades on a US exchange session (USDY's NAV accrues daily instead).
SESSION_BOUND_CLASSES = frozenset({"Equity", "ETF", "Commodity"})

# NYSE full-day closures (published NYSE holiday calendar).
NYSE_HOLIDAYS: dict[date, str] = {
    date(2025, 1, 1): "New Year's Day", date(2025, 1, 9): "National Day of Mourning",
    date(2025, 1, 20): "Martin Luther King Jr. Day", date(2025, 2, 17): "Washington's Birthday",
    date(2025, 4, 18): "Good Friday", date(2025, 5, 26): "Memorial Day", date(2025, 6, 19): "Juneteenth",
    date(2025, 7, 4): "Independence Day", date(2025, 9, 1): "Labor Day",
    date(2025, 11, 27): "Thanksgiving Day", date(2025, 12, 25): "Christmas Day",
    date(2026, 1, 1): "New Year's Day", date(2026, 1, 19): "Martin Luther King Jr. Day",
    date(2026, 2, 16): "Washington's Birthday", date(2026, 4, 3): "Good Friday",
    date(2026, 5, 25): "Memorial Day", date(2026, 6, 19): "Juneteenth",
    date(2026, 7, 3): "Independence Day (observed)", date(2026, 9, 7): "Labor Day",
    date(2026, 11, 26): "Thanksgiving Day", date(2026, 12, 25): "Christmas Day",
    date(2027, 1, 1): "New Year's Day", date(2027, 1, 18): "Martin Luther King Jr. Day",
    date(2027, 2, 15): "Washington's Birthday", date(2027, 3, 26): "Good Friday",
    date(2027, 5, 31): "Memorial Day", date(2027, 6, 18): "Juneteenth (observed)",
    date(2027, 7, 5): "Independence Day (observed)", date(2027, 9, 6): "Labor Day",
    date(2027, 11, 25): "Thanksgiving Day", date(2027, 12, 24): "Christmas Day (observed)",
}
# 13:00 ET early closes.
NYSE_EARLY_CLOSES: set[date] = {
    date(2025, 7, 3), date(2025, 11, 28), date(2025, 12, 24),
    date(2026, 11, 27), date(2026, 12, 24),
    date(2027, 11, 26),
}


# --------------------------------------------------------------------------- pure signal maths

def compute_nav_spread_pct(dex_price: float | None, reference_price: float | None) -> float | None:
    if dex_price is None or reference_price is None or reference_price <= 0 or dex_price <= 0:
        return None
    return round((dex_price - reference_price) / reference_price * 100.0, 4)


def classify_signal(spread_pct: float | None, threshold: float | None = None) -> str:
    t = get_settings().signal_threshold_pct if threshold is None else threshold
    if spread_pct is None:
        return SIGNAL_NO_DATA
    if spread_pct <= -t:
        return SIGNAL_DISCOUNT
    if spread_pct >= t:
        return SIGNAL_PREMIUM
    return SIGNAL_FAIR


def risk_flags(row: dict[str, Any], market_open: bool, now: datetime | None = None) -> dict[str, Any]:
    """Visible risk next to every spread: liquidity, volume, staleness and session.

    Returns ``{"risk_level": LOW|MEDIUM|HIGH, "risk_flags": [...], "reference_age_minutes": float|None}``.
    HIGH means the displayed spread should not be traded on as shown.
    """
    now = now or datetime.now(timezone.utc)
    flags: list[str] = []
    high = False
    if row.get("dex_price_usd") is None:
        flags.append("NO_DEX_PRICE"); high = True
    if row.get("reference_price_usd") is None:
        flags.append("NO_REFERENCE"); high = True
    liq = row.get("liquidity_usd")
    if liq is None or liq < THIN_LIQUIDITY_USD:
        flags.append("THIN_LIQUIDITY"); high = True
    vol = row.get("volume_24h_usd")
    if vol is not None and vol < LOW_VOLUME_USD:
        flags.append("LOW_VOLUME")
    age = None
    updated = row.get("reference_last_updated")
    if updated:
        try:
            ts = datetime.fromisoformat(str(updated).replace("Z", "+00:00"))
            age = max(0.0, (now - ts).total_seconds() / 60.0)
        except ValueError:
            age = None
    if age is not None and age > STALE_REFERENCE_MINUTES:
        flags.append("STALE_REFERENCE"); high = True
    spread = row.get("nav_spread_pct")
    if spread is not None and abs(spread) >= REFERENCE_MISMATCH_PCT:
        flags.append("REFERENCE_MISMATCH"); high = True
    if not market_open and row.get("asset_class") in SESSION_BOUND_CLASSES:
        flags.append("UNDERLYING_CLOSED")
    level = "HIGH" if high else ("MEDIUM" if flags else "LOW")
    return {"risk_level": level, "risk_flags": flags, "reference_age_minutes": round(age, 1) if age is not None else None}


def is_trading_day(d: date) -> bool:
    return d.weekday() < 5 and d not in NYSE_HOLIDAYS


def session_bounds(d: date) -> tuple[datetime, datetime] | None:
    """Regular-session (open, close) in ET for a trading day, else None."""
    if not is_trading_day(d):
        return None
    close_t = EARLY_CLOSE if d in NYSE_EARLY_CLOSES else MARKET_CLOSE
    return datetime.combine(d, MARKET_OPEN, tzinfo=ET), datetime.combine(d, close_t, tzinfo=ET)


def previous_trading_day(d: date) -> date:
    d -= timedelta(days=1)
    while not is_trading_day(d):
        d -= timedelta(days=1)
    return d


def is_market_open_at(ts: datetime) -> bool:
    et = ts.astimezone(ET)
    b = session_bounds(et.date())
    return bool(b and b[0] <= et < b[1])


def _next_session_open(now_et: datetime) -> datetime:
    day = now_et.date()
    if now_et.time() >= MARKET_OPEN:
        day += timedelta(days=1)
    while day.weekday() >= 5 or day in NYSE_HOLIDAYS:
        day += timedelta(days=1)
    return datetime.combine(day, MARKET_OPEN, tzinfo=ET)


def market_session_status(now: datetime | None = None) -> dict[str, Any]:
    """Classify the current moment against NYSE/NASDAQ regular hours (09:30-16:00 ET)."""
    now_utc = (now or datetime.now(timezone.utc)).astimezone(timezone.utc)
    now_et = now_utc.astimezone(ET)
    today = now_et.date()
    close_t = EARLY_CLOSE if today in NYSE_EARLY_CLOSES else MARKET_CLOSE

    if now_et.weekday() >= 5:
        is_open, reason = False, "Weekend"
    elif today in NYSE_HOLIDAYS:
        is_open, reason = False, f"NYSE holiday: {NYSE_HOLIDAYS[today]}"
    elif now_et.time() < MARKET_OPEN:
        is_open, reason = False, "Pre-market"
    elif now_et.time() >= close_t:
        is_open, reason = False, "After-hours" + (" (early close day)" if close_t == EARLY_CLOSE else "")
    else:
        is_open, reason = True, "Regular session" + (" (early close 13:00 ET)" if close_t == EARLY_CLOSE else "")

    if is_open:
        next_change = datetime.combine(today, close_t, tzinfo=ET)
        next_label = "Market closes"
    else:
        next_change = _next_session_open(now_et)
        next_label = "Market opens"

    return {
        "status": STATUS_OPEN if is_open else STATUS_CLOSED,
        "is_open": is_open,
        "reason": reason,
        "now_et": now_et.isoformat(timespec="seconds"),
        "now_utc": now_utc.isoformat(timespec="seconds"),
        "next_change_label": next_label,
        "next_change_et": next_change.isoformat(timespec="minutes"),
        "seconds_to_next_change": int((next_change - now_et).total_seconds()),
        "risk_note": (
            "Underlying venue is live: arbitrageurs can hedge, so on-chain spreads should stay tight."
            if is_open
            else "Underlying venue is shut: on-chain prices float without a hedge, expect wider and stickier spreads."
        ),
    }


# --------------------------------------------------------------------------- matrix assembly

def _reference_for(asset: Asset, token: dict | None, markets: dict) -> tuple[str | None, dict | None]:
    """Find the CoinGecko market row for an asset: linked coin id first, then symbol."""
    coin_id = asset.coingecko_id or (token or {}).get("coingecko_coin_id")
    if coin_id and coin_id in markets.get("by_id", {}):
        return coin_id, markets["by_id"][coin_id]
    row = markets.get("by_symbol", {}).get(asset.ticker.lower())
    if row:
        return row.get("id"), row
    return coin_id, None


def deepest_assets(rows: list[dict], limit: int, min_liquidity_usd: float = 0.0,
                   classes: set[str] | frozenset[str] | None = None) -> list[Asset]:
    """The ``limit`` priced assets with the deepest live pools (for the quote-heavy scans).

    The arbitrage scan and the predictor make several upstream calls per asset, so they run
    on the liquid head of the universe instead of all of it; the matrix covers everything.
    """
    by_mint = {a.mint: a for a in ASSETS}
    picked = [
        r for r in rows
        if r.get("mint") in by_mint and r.get("dex_price_usd") and r.get("reference_price_usd")
        and (r.get("liquidity_usd") or 0) >= min_liquidity_usd
        and (classes is None or r.get("asset_class") in classes)
    ]
    picked.sort(key=lambda r: r.get("liquidity_usd") or 0, reverse=True)
    return [by_mint[r["mint"]] for r in picked[:limit]]


SORT_KEYS = ("abs_premium", "liquidity", "volume", "ticker")


def filter_rows(
    rows: list[dict],
    asset_class: str | None = None,
    issuer: str | None = None,
    search: str | None = None,
    min_liquidity_usd: float = 0.0,
    sort: str = "abs_premium",
    limit: int | None = None,
) -> list[dict]:
    """Narrow the matrix for API / agent callers (the universe is ~66 rows)."""
    out = rows
    if asset_class:
        out = [r for r in out if str(r.get("asset_class", "")).lower() == asset_class.lower()]
    if issuer:
        out = [r for r in out if issuer.lower() in str(r.get("issuer", "")).lower()]
    if search:
        q = search.strip().lower()
        out = [r for r in out if any(q in str(r.get(k) or "").lower()
                                     for k in ("ticker", "underlying", "underlying_symbol", "mint", "coingecko_id"))]
    if min_liquidity_usd:
        out = [r for r in out if (r.get("liquidity_usd") or 0) >= min_liquidity_usd]
    if sort not in SORT_KEYS:
        raise ValueError(f"sort must be one of {', '.join(SORT_KEYS)}")
    if sort == "abs_premium":
        out = sorted(out, key=lambda r: abs(r["nav_spread_pct"]) if r.get("nav_spread_pct") is not None else -1, reverse=True)
    elif sort == "liquidity":
        out = sorted(out, key=lambda r: r.get("liquidity_usd") or 0, reverse=True)
    elif sort == "volume":
        out = sorted(out, key=lambda r: r.get("volume_24h_usd") or 0, reverse=True)
    else:
        out = sorted(out, key=lambda r: str(r.get("ticker", "")).lower())
    return out[:limit] if limit else out


async def build_spread_matrix(now: datetime | None = None) -> dict[str, Any]:
    """Assemble the full Tokenized Stocks & RWA spread matrix."""
    mints = [a.mint for a in ASSETS]
    markets_task = cg.fetch_reference_markets([a.coingecko_id for a in ASSETS if a.coingecko_id])
    onchain_task = cg.fetch_onchain_tokens(mints)
    markets, onchain = await asyncio.gather(markets_task, onchain_task, return_exceptions=True)

    errors: list[str] = []
    if isinstance(markets, Exception):
        errors.append(f"coingecko markets: {getattr(markets, 'message', markets)}")
        markets = {"by_id": {}, "by_symbol": {}, "errors": [], "categories_ok": []}
    else:
        errors.extend(f"coingecko category {e}" for e in markets.get("errors", []))
    if isinstance(onchain, Exception):
        errors.append(f"geckoterminal: {getattr(onchain, 'message', onchain)}")
        onchain = {"tokens": {}, "mode": cg.access_mode(), "errors": []}
    else:
        errors.extend(f"geckoterminal: {e}" for e in onchain.get("errors", []))
    tokens: dict[str, dict] = onchain.get("tokens", {})

    # Coin ids linked on-chain but not present in the category scan: price them directly.
    missing_ids = []
    for a in ASSETS:
        coin_id, row = _reference_for(a, tokens.get(a.mint), markets)
        if coin_id and row is None:
            missing_ids.append(coin_id)
    simple: dict[str, dict] = {}
    if missing_ids:
        try:
            simple = await cg.fetch_simple_prices(missing_ids)
        except UpstreamError as exc:
            errors.append(f"coingecko simple/price: {exc.message}")

    rows = []
    for a in ASSETS:
        tok = tokens.get(a.mint)
        coin_id, mrow = _reference_for(a, tok, markets)
        ref_price = to_float((mrow or {}).get("current_price"))
        ref_change = to_float((mrow or {}).get("price_change_percentage_24h"))
        ref_updated = (mrow or {}).get("last_updated")
        if ref_price is None and coin_id and coin_id in simple:
            ref_price = to_float(simple[coin_id].get("usd"))
            ref_change = to_float(simple[coin_id].get("usd_24h_change"))
            ts = simple[coin_id].get("last_updated_at")
            ref_updated = datetime.fromtimestamp(ts, timezone.utc).isoformat() if ts else None

        dex_price = (tok or {}).get("price_usd")
        spread = compute_nav_spread_pct(dex_price, ref_price)
        pool = (tok or {}).get("top_pool") or {}
        rows.append(
            {
                "ticker": a.ticker,
                "underlying": a.underlying,
                "underlying_symbol": a.underlying_symbol,
                "asset_class": a.asset_class,
                "issuer": a.issuer,
                "mint": a.mint,
                "coingecko_id": coin_id,
                "dex_price_usd": dex_price,
                "reference_price_usd": ref_price,
                "reference_change_24h_pct": ref_change,
                "reference_last_updated": ref_updated,
                "nav_spread_pct": spread,  # legacy name; see dex_premium_pct
                "dex_premium_pct": spread,
                "trade_signal": classify_signal(spread),
                "liquidity_usd": (tok or {}).get("liquidity_usd"),
                "thin_liquidity": ((tok or {}).get("liquidity_usd") or 0) < THIN_LIQUIDITY_USD,
                "volume_24h_usd": (tok or {}).get("volume_24h_usd"),
                "market_cap_usd": to_float((mrow or {}).get("market_cap")) or (tok or {}).get("market_cap_usd"),
                "top_pool": pool or None,
                "pool_count": (tok or {}).get("pool_count", 0),
                "sources": cg.attribution_urls(a.mint, coin_id, pool.get("address")),
            }
        )

    session = market_session_status(now)
    for r in rows:
        r.update(risk_flags(r, session["is_open"], now))

    priced_all = [r for r in rows if r["nav_spread_pct"] is not None]
    # averages and "widest" ignore REFERENCE_MISMATCH rows, which would swamp them
    priced = [r for r in priced_all if "REFERENCE_MISMATCH" not in r["risk_flags"]]
    summary = {
        "assets": len(rows),
        "priced": len(priced_all),
        "reference_mismatches": len(priced_all) - len(priced),
        "discounts": sum(r["trade_signal"] == SIGNAL_DISCOUNT for r in rows),
        "premiums": sum(r["trade_signal"] == SIGNAL_PREMIUM for r in rows),
        "fair": sum(r["trade_signal"] == SIGNAL_FAIR for r in rows),
        "avg_abs_spread_pct": round(sum(abs(r["nav_spread_pct"]) for r in priced) / len(priced), 4) if priced else None,
        "widest": max(priced, key=lambda r: abs(r["nav_spread_pct"]))["ticker"] if priced else None,
        "total_liquidity_usd": sum(r["liquidity_usd"] or 0 for r in rows),
    }
    return {
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "market_session": session,
        "risk_thresholds": {
            "thin_liquidity_usd": THIN_LIQUIDITY_USD,
            "low_volume_24h_usd": LOW_VOLUME_USD,
            "stale_reference_minutes": STALE_REFERENCE_MINUTES,
            "reference_mismatch_pct": REFERENCE_MISMATCH_PCT,
        },
        "data_mode": {"coingecko": cg.access_mode(), "onchain": onchain.get("mode")},
        "signal_threshold_pct": get_settings().signal_threshold_pct,
        "summary": summary,
        "rows": rows,
        "errors": errors,
        "attribution": "Price data by CoinGecko (coingecko.com) and GeckoTerminal (geckoterminal.com).",
    }


async def simulate_swap(
    identifier: str,
    usdc_amount: float | None = None,
    slippage_bps: int = 50,
    taker: str | None = None,
    side: str = "buy",
    token_amount: float | None = None,
) -> dict[str, Any]:
    """Quote a swap on Jupiter and compare the fill to the CoinGecko reference.

    ``side="buy"`` spends ``usdc_amount`` USDC on the asset; ``side="sell"``
    sells ``token_amount`` tokens for USDC. Spreads are (fill - reference) /
    reference either way, so a positive number means the buyer pays, or the
    seller receives, more than CoinGecko's price.
    """
    asset = find_asset(identifier)
    if asset is None:
        raise ValueError(f"Unknown tokenized asset: {identifier!r}. Use a ticker such as NVDAx or a verified mint.")
    side = (side or "buy").lower()
    if side not in ("buy", "sell"):
        raise ValueError("side must be 'buy' or 'sell'")
    if side == "buy":
        if usdc_amount is None:
            raise ValueError("usdc_amount is required to buy")
        quote_task = jup.quote_usdc_to_asset(asset.mint, usdc_amount, slippage_bps, taker)
    else:
        if token_amount is None:
            raise ValueError("token_amount is required to sell")
        quote_task = jup.quote_asset_to_usdc(asset.mint, token_amount, slippage_bps, taker)
    matrix_task = build_spread_matrix()
    sol_task = cg.fetch_sol_price()
    quote, matrix, sol_price = await asyncio.gather(quote_task, matrix_task, sol_task, return_exceptions=True)
    if isinstance(quote, ValueError):
        raise quote
    if isinstance(sol_price, Exception):
        sol_price = None
    # Fee scope: the AMM pools this exact route touches (falls back to the default scope).
    fee_accounts = quote.get("amm_keys") if isinstance(quote, dict) else None
    fees = await jup.get_priority_fees(sol_price, fee_accounts or None)
    if fee_accounts and fees.get("available") and not (fees.get("nonzero_share") or 0):
        fees = await jup.get_priority_fees(sol_price)

    row = None
    if not isinstance(matrix, Exception):
        row = next((r for r in matrix["rows"] if r["mint"] == asset.mint), None)
    ref = (row or {}).get("reference_price_usd")
    dex = (row or {}).get("dex_price_usd")

    result: dict[str, Any] = {
        "side": side,
        "asset": asset.ticker,
        "underlying": asset.underlying,
        "asset_mint": asset.mint,
        "input_mint": USDC_MINT if side == "buy" else asset.mint,
        "output_mint": asset.mint if side == "buy" else USDC_MINT,
        "slippage_bps": slippage_bps,
        "reference_price_usd": ref,
        "dex_spot_price_usd": dex,
        "spot_nav_spread_pct": compute_nav_spread_pct(dex, ref),
        "market_session": market_session_status(),
        "priority_fees": fees,
        "sources": (row or {}).get("sources") or cg.attribution_urls(asset.mint, None, None),
    }
    if side == "buy":
        result["usdc_in"] = usdc_amount
    else:
        result["tokens_in"] = token_amount
    if isinstance(quote, Exception):
        result.update({"quote_ok": False, "error": getattr(quote, "message", str(quote))})
        return result

    eff = quote.get("effective_price_usd")
    worst = quote.get("worst_case_price_usd")
    fee_usd = (fees.get("estimate") or {}).get("total_fee_usd") or 0.0
    if side == "buy":
        all_in_price = ((usdc_amount + fee_usd) / quote["tokens_out"]) if quote.get("tokens_out") else None
        amounts = {"tokens_out": quote.get("tokens_out"), "min_tokens_out": quote.get("min_tokens_out")}
    else:
        all_in_price = (quote["usdc_out"] - fee_usd) / token_amount
        amounts = {"usdc_out": quote.get("usdc_out"), "min_usdc_out": quote.get("min_usdc_out")}
    exec_spread = compute_nav_spread_pct(eff, ref)
    net_spread = compute_nav_spread_pct(all_in_price, ref)
    result.update(
        {
            "quote_ok": True,
            "quote": {k: v for k, v in quote.items() if k != "transaction"},
            "has_transaction": bool(quote.get("transaction")),
            "transaction": quote.get("transaction"),
            **amounts,
            "effective_price_usd": eff,
            "worst_case_price_usd": worst,
            "all_in_price_usd": all_in_price,
            "price_impact_pct": quote.get("price_impact_pct"),
            "execution_spread_pct": exec_spread,
            "worst_case_spread_pct": compute_nav_spread_pct(worst, ref),
            "net_spread_after_costs_pct": net_spread,
            "execution_signal": classify_signal(net_spread),
            "route": quote.get("route"),
            "quote_source": quote.get("source"),
            "jupiter_ui_url": quote.get("jupiter_ui_url"),
        }
    )
    return result

    eff = quote.get("effective_price_usd")
    worst = quote.get("worst_case_price_usd")
    fee_usd = (fees.get("estimate") or {}).get("total_fee_usd") or 0.0
    all_in_price = ((usdc_amount + fee_usd) / quote["tokens_out"]) if quote.get("tokens_out") else None
    exec_spread = compute_nav_spread_pct(eff, ref)
    net_spread = compute_nav_spread_pct(all_in_price, ref)
    result.update(
        {
            "quote_ok": True,
            "quote": {k: v for k, v in quote.items() if k != "transaction"},
            "has_transaction": bool(quote.get("transaction")),
            "transaction": quote.get("transaction"),
            "tokens_out": quote.get("tokens_out"),
            "min_tokens_out": quote.get("min_tokens_out"),
            "effective_price_usd": eff,
            "worst_case_price_usd": worst,
            "all_in_price_usd": all_in_price,
            "price_impact_pct": quote.get("price_impact_pct"),
            "execution_spread_pct": exec_spread,
            "worst_case_spread_pct": compute_nav_spread_pct(worst, ref),
            "net_spread_after_costs_pct": net_spread,
            "execution_signal": classify_signal(net_spread),
            "route": quote.get("route"),
            "quote_source": quote.get("source"),
            "jupiter_ui_url": quote.get("jupiter_ui_url"),
        }
    )
    return result
