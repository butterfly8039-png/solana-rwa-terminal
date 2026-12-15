"""Executable arbitrage edge: does a DEX premium survive real execution at a given size?

For the deepest assets (``ARB_MAX_ASSETS`` with at least ``ARB_MIN_LIQUIDITY_USD`` of
pools, ranked by live GeckoTerminal liquidity), two live Jupiter quotes are taken at the same USDC notional:

* BUY on-chain  : USDC -> xAsset   effective price = USDC in / tokens out
* SELL on-chain : xAsset -> USDC   tokens in = notional / reference price

Jupiter's ``outAmount`` already nets out AMM/pool fees and price impact, so

    gross_edge_bps(BUY)  = (reference - buy_price)  / reference * 10_000
    gross_edge_bps(SELL) = (sell_price - reference) / reference * 10_000
    net_edge_bps         = gross - network_fee_bps - hedge_cost_bps

``network_fee_bps`` prices one swap (base fee + p75 priority fee) against the
notional, and ``hedge_cost_bps`` is the user's cost for the offsetting leg at
the reference venue (exchange fee, borrow, transfer). An opportunity is
``ACTIONABLE`` only if the best direction's net edge is positive; it is
``ACTIONABLE_UNHEDGED_HOURS`` when that happens while the US market is shut.
"""

from __future__ import annotations

import asyncio
from datetime import datetime, timezone
from typing import Any

from . import coingecko_rwa as cg
from . import jupiter_quote as jup
from . import spread_engine as se
from .config import ASSETS, USDC_DECIMALS, USDC_MINT, Asset
from .http_utils import cache

_sem = asyncio.Semaphore(4)
ARB_MAX_ASSETS = 15
ARB_MIN_LIQUIDITY_USD = 100_000.0


async def _quote(input_mint: str, output_mint: str, amount: int, slippage_bps: int) -> dict:
    async with _sem:
        return await jup.get_quote(input_mint, output_mint, amount, slippage_bps)


async def _edge_for(asset: Asset, row: dict, usdc: float, slippage_bps: int, fee_bps: float, hedge_bps: float, is_open: bool) -> dict:
    ref = row.get("reference_price_usd")
    out: dict[str, Any] = {
        "ticker": asset.ticker,
        "underlying": asset.underlying,
        "asset_class": asset.asset_class,
        "reference_price_usd": ref,
        "dex_price_usd": row.get("dex_price_usd"),
        "spot_spread_pct": row.get("nav_spread_pct"),
        "liquidity_usd": row.get("liquidity_usd"),
        "sources": row.get("sources"),
    }
    if not ref:
        return {**out, "ok": False, "status": "NO_REFERENCE", "error": "no CoinGecko reference price"}
    decimals = await jup.get_mint_decimals(asset.mint) or asset.default_decimals
    tokens_for_sell = usdc / ref
    buy_amt = int(round(usdc * 10**USDC_DECIMALS))
    sell_amt = int(round(tokens_for_sell * 10**decimals))
    buy, sell = await asyncio.gather(
        _quote(USDC_MINT, asset.mint, buy_amt, slippage_bps),
        _quote(asset.mint, USDC_MINT, sell_amt, slippage_bps),
        return_exceptions=True,
    )
    legs = {}
    if not isinstance(buy, Exception) and buy["out_amount"] > 0:
        tokens = buy["out_amount"] / 10**decimals
        price = usdc / tokens
        legs["BUY_ONCHAIN"] = {
            "effective_price_usd": price,
            "gross_edge_bps": (ref - price) / ref * 1e4,
            "price_impact_pct": buy.get("price_impact_pct"),
            "route": buy.get("route"),
        }
    if not isinstance(sell, Exception) and sell["out_amount"] > 0:
        usdc_out = sell["out_amount"] / 10**USDC_DECIMALS
        price = usdc_out / (sell_amt / 10**decimals)
        legs["SELL_ONCHAIN"] = {
            "effective_price_usd": price,
            "gross_edge_bps": (price - ref) / ref * 1e4,
            "price_impact_pct": sell.get("price_impact_pct"),
            "route": sell.get("route"),
        }
    if not legs:
        err = "; ".join(str(getattr(x, "message", x)) for x in (buy, sell) if isinstance(x, Exception)) or "no route"
        return {**out, "ok": False, "status": "NO_ROUTE", "error": err}

    for leg in legs.values():
        leg["network_fee_bps"] = fee_bps
        leg["hedge_cost_bps"] = hedge_bps
        leg["net_edge_bps"] = leg["gross_edge_bps"] - fee_bps - hedge_bps
        for k in ("effective_price_usd",):
            leg[k] = round(leg[k], 6)
        for k in ("gross_edge_bps", "net_edge_bps", "network_fee_bps"):
            leg[k] = round(leg[k], 2)
    direction, best = max(legs.items(), key=lambda kv: kv[1]["net_edge_bps"])
    net = best["net_edge_bps"]
    status = "NO_EDGE"
    if net > 0:
        status = "ACTIONABLE" if is_open else "ACTIONABLE_UNHEDGED_HOURS"
    return {
        **out,
        "ok": True,
        "direction": direction,
        "net_edge_bps": net,
        "gross_edge_bps": best["gross_edge_bps"],
        "net_profit_usd": round(usdc * net / 1e4, 2),
        "status": status,
        "legs": legs,
    }


async def scan_edges(usdc_amount: float = 2500.0, hedge_cost_bps: float = 10.0, slippage_bps: int = 50) -> dict[str, Any]:
    if not (0 < usdc_amount <= 1_000_000):
        raise ValueError("usdc_amount must be between 0 and 1,000,000")
    if not (0 <= hedge_cost_bps <= 500):
        raise ValueError("hedge_cost_bps must be between 0 and 500")
    key = f"arb:{usdc_amount}:{hedge_cost_bps}:{slippage_bps}"

    async def _load():
        matrix, sol = await asyncio.gather(se.build_spread_matrix(), cg.fetch_sol_price())
        fees = await jup.get_priority_fees(sol)
        fee_usd = (fees.get("estimate") or {}).get("total_fee_usd")
        fee_bps = round(fee_usd / usdc_amount * 1e4, 3) if fee_usd else 0.0
        is_open = matrix["market_session"]["is_open"]
        rows = {r["mint"]: r for r in matrix["rows"]}
        scan = se.deepest_assets(matrix["rows"], ARB_MAX_ASSETS, ARB_MIN_LIQUIDITY_USD)
        results = await asyncio.gather(
            *(_edge_for(a, rows[a.mint], usdc_amount, slippage_bps, fee_bps, hedge_cost_bps, is_open) for a in scan),
            return_exceptions=True,
        )
        clean = []
        for a, r in zip(scan, results):
            if isinstance(r, Exception):
                clean.append({"ticker": a.ticker, "ok": False, "status": "ERROR", "error": getattr(r, "message", str(r))})
            else:
                clean.append(r)
        clean.sort(key=lambda r: (r.get("ok", False), r.get("net_edge_bps", -1e9)), reverse=True)
        for i, r in enumerate(clean, 1):
            r["rank"] = i
        return {
            "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "usdc_amount": usdc_amount,
            "hedge_cost_bps": hedge_cost_bps,
            "slippage_bps": slippage_bps,
            "network_fee_usd": fee_usd,
            "network_fee_bps": fee_bps,
            "market_session": matrix["market_session"],
            "scanned": len(scan),
            "universe": len(ASSETS),
            "selection": f"top {ARB_MAX_ASSETS} by live pool liquidity, min ${ARB_MIN_LIQUIDITY_USD:,.0f}",
            "actionable": sum(r.get("status", "").startswith("ACTIONABLE") for r in clean),
            "opportunities": clean,
            "method": __doc__.strip(),
        }

    return await cache.get_or_set(key, 45.0, _load)
