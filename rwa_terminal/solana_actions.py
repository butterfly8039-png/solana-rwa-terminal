"""Solana Actions (Blinks): "Buy <xStock> with USDC" and "Sell <xStock> for USDC", annotated with the live DEX premium vs CoinGecko.

Spec: GET returns an ``ActionGetResponse`` (icon, title, description, label,
links.actions); POST with ``{"account": <base58>}`` returns
``{"type": "transaction", "transaction": <base64>, "message": ...}``. The
transaction is an unsigned Jupiter route built by ``jupiter_quote``; the
user's wallet signs and sends it. Any Blink client (wallet extension, dial.to)
can render ``solana-action:https://<host>/api/actions/buy/NVDAx`` (or ``/sell/NVDAx``).
"""

from __future__ import annotations

from typing import Any

from fastapi import Request

from . import jupiter_quote as jup
from . import spread_engine
from .config import find_asset
from .http_utils import UpstreamError

ACTION_HEADERS = {
    "Access-Control-Allow-Origin": "*",
    "Access-Control-Allow-Methods": "GET,POST,PUT,OPTIONS",
    "Access-Control-Allow-Headers": "Content-Type, Authorization, Content-Encoding, Accept-Encoding",
    "Access-Control-Expose-Headers": "X-Action-Version, X-Blockchain-Ids",
    "X-Action-Version": "2.4",
    "X-Blockchain-Ids": "solana:5eykt4UsFv8P8NJdTREpY1vzqKqZKvdp",  # mainnet-beta genesis hash
}
PRESET_AMOUNTS = (100, 500, 2500)
MAX_ACTION_USDC = 25_000
MAX_ACTION_TOKENS = 1_000_000


def base_url(request: Request) -> str:
    """Public origin, honouring the proxy headers Vercel sets."""
    proto = request.headers.get("x-forwarded-proto") or request.url.scheme
    host = request.headers.get("x-forwarded-host") or request.headers.get("host") or request.url.netloc
    return f"{proto}://{host}"


async def _live_row(mint: str) -> dict[str, Any] | None:
    try:
        matrix = await spread_engine.build_spread_matrix()
    except UpstreamError:
        return None
    return next((r for r in matrix.get("rows", []) if r["mint"] == mint), None)


async def get_action(identifier: str, request: Request, side: str = "buy") -> dict[str, Any]:
    asset = find_asset(identifier)
    if asset is None:
        raise ValueError(f"Unknown tokenized asset: {identifier!r}")
    if side not in ("buy", "sell"):
        raise ValueError("side must be buy or sell")
    row = await _live_row(asset.mint)
    origin = base_url(request)
    if row and row.get("nav_spread_pct") is not None:
        spread = row["nav_spread_pct"]
        risk = ", ".join(row.get("risk_flags") or []) or "none"
        desc = (
            f"{asset.underlying} on Solana. DEX premium {spread:+.2f}% vs CoinGecko "
            f"(DEX ${row['dex_price_usd']:,.4f} / ref ${row['reference_price_usd']:,.4f}), signal {row['trade_signal']}. "
            f"Pool depth ${row.get('liquidity_usd') or 0:,.0f}. Risk: {risk}. "
            f"Routed by Jupiter; swaps with >3% price impact are refused."
        )
    else:
        desc = f"{asset.underlying} on Solana, routed by Jupiter. Live DEX premium unavailable right now."
    href = f"/api/actions/{side}/{asset.ticker}"
    if side == "buy":
        title, label = f"Buy {asset.ticker} with USDC", f"Buy {asset.ticker}"
        presets = [{"type": "transaction", "label": f"${amt:,}", "href": f"{href}?amount={amt}"} for amt in PRESET_AMOUNTS]
        param = {"type": "number", "name": "amount", "label": "USDC amount", "required": True, "min": 1, "max": MAX_ACTION_USDC}
    else:
        title, label = f"Sell {asset.ticker} for USDC", f"Sell {asset.ticker}"
        presets = []
        param = {"type": "number", "name": "amount", "label": f"{asset.ticker} amount", "required": True, "max": MAX_ACTION_TOKENS}
    return {
        "type": "action",
        "icon": f"{origin}/icon.svg",
        "title": title,
        "description": desc,
        "label": label,
        "links": {
            "actions": [
                *presets,
                {"type": "transaction", "label": label, "href": f"{href}?amount={{amount}}", "parameters": [param]},
            ]
        },
    }


async def post_action(identifier: str, amount: float, account: str, side: str = "buy") -> dict[str, Any]:
    if side == "buy" and not (0 < amount <= MAX_ACTION_USDC):
        raise ValueError(f"amount must be between 1 and {MAX_ACTION_USDC:,} USDC")
    if side == "sell" and not (0 < amount <= MAX_ACTION_TOKENS):
        raise ValueError(f"amount must be between 0 and {MAX_ACTION_TOKENS:,} tokens")
    built = await jup.build_swap_transaction(identifier, amount, account, 50, side=side)
    if built.get("simulation_error"):
        raise ValueError(f"Jupiter simulation failed: {built['simulation_error']}")
    row = await _live_row(built["asset_mint"])
    ref = (row or {}).get("reference_price_usd")
    eff = built.get("effective_price_usd")
    vs = f", {((eff - ref) / ref * 100):+.2f}% vs CoinGecko" if eff and ref else ""
    if side == "buy":
        msg = (
            f"Swap {amount:,.2f} USDC for ~{built['tokens_out']:.6f} {built['asset']} "
            f"(min {built['min_tokens_out'] or 0:.6f}) at ${eff:,.4f}{vs}; price impact "
            f"{built['price_impact_pct'] or 0:.3f}%."
        )
    else:
        msg = (
            f"Sell {amount:,.6g} {built['asset']} for ~{built['usdc_out']:,.2f} USDC "
            f"(min {built['min_usdc_out'] or 0:,.2f}) at ${eff:,.4f}{vs}; price impact "
            f"{built['price_impact_pct'] or 0:.3f}%."
        )
    return {"type": "transaction", "transaction": built["transaction"], "message": msg}


ACTIONS_JSON = {"rules": [{"pathPattern": "/api/actions/**", "apiPath": "/api/actions/**"}]}
