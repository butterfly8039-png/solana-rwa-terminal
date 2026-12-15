"""Stateless Streamable-HTTP MCP server (JSON-RPC 2.0 over POST /mcp).

Implements the subset of the Model Context Protocol a remote tool server needs:
``initialize``, ``notifications/initialized``, ``ping``, ``tools/list`` and
``tools/call``. Each POST is self-contained (no session id), and responses are
plain ``application/json``, which the Streamable HTTP transport permits.
"""

from __future__ import annotations

import json
import logging
from typing import Any

from fastapi import Request
from fastapi.responses import JSONResponse, Response

from . import alerts, arbitrage, history, predictor, spread_engine
from . import jupiter_quote as jup
from .config import ASSET_CLASSES, ASSETS, UNIVERSE_META, find_asset
from .http_utils import UpstreamError

log = logging.getLogger("rwa_terminal.mcp")

SUPPORTED_PROTOCOL_VERSIONS = ("2025-11-25", "2025-06-18", "2025-03-26", "2024-11-05")
SERVER_INFO = {"name": "rdx-solana-rwa-terminal", "title": "xStocks & RWA Spread Terminal", "version": "1.2.0"}

_TICKERS = (
    f"{len(ASSETS)} verified Solana assets, e.g. NVDAx, TSLAx, SPYx, GLDx, USDY, Backpack's NVDA/AAPL, PAXG; "
    "call list_tokenized_assets for the full list"
)
_ASSET_ARG = f"Ticker (NVDAx, AAPL), underlying symbol or Solana mint. {_TICKERS}."

TOOLS: list[dict[str, Any]] = [
    {
        "name": "list_tokenized_assets",
        "title": "List the verified Solana tokenized stocks & RWAs",
        "description": (
            f"The {len(ASSETS)} assets this server covers: xStocks (Backed), Backpack Securities, Ondo Global Markets "
            "stocks and RWAs (USDY, PAXG, XAUt0, ...). Each has ticker, underlying, asset class, issuer, Solana mint "
            "and CoinGecko id. Every mint is CoinGecko-listed and cross-checked against GeckoTerminal. No network call."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "asset_class": {"type": "string", "enum": list(ASSET_CLASSES)},
                "search": {"type": "string", "description": "Ticker, underlying name, symbol or mint substring."},
            },
            "additionalProperties": False,
        },
        "annotations": {"readOnlyHint": True, "openWorldHint": False},
    },
    {
        "name": "get_tokenized_stock_spreads",
        "title": "Tokenized stock & RWA DEX premiums vs CoinGecko",
        "description": (
            "Live matrix of DEX premiums for Solana tokenized equities and RWAs "
            f"({_TICKERS}). For each asset returns the Solana DEX price (GeckoTerminal), "
            "the CoinGecko reference price, nav_spread_pct (+ premium / - discount; same value as dex_premium_pct), pool liquidity, "
            "24h volume, trade_signal (DISCOUNT_BUY / FAIR_VALUE / PREMIUM_OVERPRICED) and source URLs, "
            "plus the current US market session status. Definition: premium = (Solana DEX price - CoinGecko "
            "aggregate price of the same token) / CoinGecko. CoinGecko aggregates the token across all its CEX and "
            "DEX venues, so this is a fair-value proxy, not the issuer's NAV and not the stock's exchange price. "
            "The field keeps the legacy name nav_spread_pct for compatibility. The summary always covers the whole "
            "universe; rows are filtered, sorted (default: widest premium first) and capped by limit (default 25)."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "asset_class": {"type": "string", "enum": list(ASSET_CLASSES)},
                "issuer": {"type": "string", "description": "Issuer substring: xStocks, Backpack, Ondo, Paxos, Tether..."},
                "search": {"type": "string", "description": "Ticker, underlying name, CoinGecko id or mint substring."},
                "min_liquidity_usd": {"type": "number", "minimum": 0, "default": 0},
                "sort": {"type": "string", "enum": list(spread_engine.SORT_KEYS), "default": "abs_premium"},
                "limit": {"type": "integer", "minimum": 1, "maximum": 500, "default": 25},
            },
            "additionalProperties": False,
        },
        "annotations": {"readOnlyHint": True, "openWorldHint": True},
    },
    {
        "name": "simulate_rwa_swap",
        "title": "Simulate a buy or sell of a tokenized asset",
        "description": (
            "Fetch a live Jupiter route quote for buying a Solana tokenized stock/RWA with USDC (side=buy) or "
            "selling it for USDC (side=sell), and report the amount out, price impact, effective fill price and "
            "net spread vs the CoinGecko reference after slippage and Solana priority fees. Read-only: no "
            "transaction is signed or sent."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "output_mint": {
                    "type": "string",
                    "description": f"Asset to buy or sell. {_ASSET_ARG}",
                },
                "side": {"type": "string", "enum": ["buy", "sell"], "default": "buy", "description": "buy = USDC -> asset, sell = asset -> USDC."},
                "usdc_amount": {"type": "number", "exclusiveMinimum": 0, "maximum": 10000000, "description": "Buy: USDC to spend, e.g. 500 or 2500."},
                "token_amount": {"type": "number", "exclusiveMinimum": 0, "maximum": 1000000000, "description": "Sell: tokens of the asset to sell, e.g. 0.5."},
                "slippage_bps": {"type": "integer", "minimum": 1, "maximum": 1000, "default": 50, "description": "Max slippage in basis points."},
            },
            "required": ["output_mint"],
            "additionalProperties": False,
        },
        "annotations": {"readOnlyHint": True, "openWorldHint": True},
    },
    {
        "name": "predict_market_open",
        "title": "Next US open predictor (weekend / overnight gap)",
        "description": (
            "While NYSE/NASDAQ are closed, forecast each underlying's next opening price from 24/7 Solana "
            "on-chain xStock trading: last close (CoinGecko), live on-chain price, bias-corrected predicted open, "
            "implied gap %, confidence, and a 30-day walk-forward backtest (direction hit rate, MAE vs a "
            "no-gap baseline). During market hours returns today's realised prediction vs actual."
        ),
        "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False},
        "annotations": {"readOnlyHint": True, "openWorldHint": True},
    },
    {
        "name": "get_arbitrage_edges",
        "title": "Executable arbitrage edge ranking",
        "description": (
            "Rank tokenized stocks/RWAs by the DEX premium that survives execution: live Jupiter buy and sell "
            "quotes at the given USDC size (pool fees and price impact included), minus Solana network fee and "
            "a hedge cost for the reference leg. Returns best direction, net edge in bps, USD profit and status "
            "(ACTIONABLE / ACTIONABLE_UNHEDGED_HOURS / NO_EDGE)."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "usdc_amount": {"type": "number", "exclusiveMinimum": 0, "maximum": 1000000, "default": 2500},
                "hedge_cost_bps": {"type": "number", "minimum": 0, "maximum": 500, "default": 10},
            },
            "additionalProperties": False,
        },
        "annotations": {"readOnlyHint": True, "openWorldHint": True},
    },
    {
        "name": "get_spread_history",
        "title": "Hourly DEX premium history by market session",
        "description": (
            "Hourly DEX premium of one asset (GeckoTerminal pool close vs CoinGecko reference) over 1-30 days, "
            "each hour tagged open/closed by the NYSE calendar, with stats on how much spreads widen when "
            "the US market is closed."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "asset": {"type": "string", "description": _ASSET_ARG},
                "days": {"type": "integer", "minimum": 1, "maximum": 30, "default": 7},
            },
            "required": ["asset"],
            "additionalProperties": False,
        },
        "annotations": {"readOnlyHint": True, "openWorldHint": True},
    },
    {
        "name": "get_premium_alerts",
        "title": "Premium / discount alerts with risk flags",
        "description": (
            "Assets whose DEX premium vs CoinGecko is at or beyond threshold_pct (either direction), ranked by "
            "severity. Every alert carries risk_level and risk_flags (THIN_LIQUIDITY, LOW_VOLUME, STALE_REFERENCE, "
            "UNDERLYING_CLOSED, NO_REFERENCE, REFERENCE_MISMATCH). Severity WATCH means the spread is real on screen but not tradeable "
            "as displayed. Poll it to alert a user."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "threshold_pct": {"type": "number", "exclusiveMinimum": 0, "maximum": 50, "default": 0.5},
                "min_liquidity_usd": {"type": "number", "minimum": 0, "default": 0, "description": "Skip pools shallower than this."},
            },
            "additionalProperties": False,
        },
        "annotations": {"readOnlyHint": True, "openWorldHint": True},
    },
    {
        "name": "build_swap_transaction",
        "title": "Build an unsigned buy or sell swap",
        "description": (
            "Return an unsigned, base64 Solana VersionedTransaction (Jupiter Metis v1 route) for the given wallet: "
            "side=buy swaps USDC into the asset, side=sell swaps the asset back into USDC. Nothing is signed or "
            "sent: hand it to the user's wallet to sign. Includes amount out, minimum out, price impact, priority "
            "fee and Jupiter's simulation result. Swaps above 3% price impact are refused."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "asset": {"type": "string", "description": _ASSET_ARG},
                "side": {"type": "string", "enum": ["buy", "sell"], "default": "buy"},
                "usdc_amount": {"type": "number", "exclusiveMinimum": 0, "maximum": 1000000, "description": "Buy: USDC to spend."},
                "token_amount": {"type": "number", "exclusiveMinimum": 0, "maximum": 1000000000, "description": "Sell: tokens to sell."},
                "user_public_key": {"type": "string", "description": "Base58 Solana wallet address that will sign."},
                "slippage_bps": {"type": "integer", "minimum": 1, "maximum": 1000, "default": 50},
            },
            "required": ["asset", "user_public_key"],
            "additionalProperties": False,
        },
        "annotations": {"readOnlyHint": True, "openWorldHint": True},
    },
]


def _ok(req_id: Any, result: Any) -> dict:
    return {"jsonrpc": "2.0", "id": req_id, "result": result}


def _err(req_id: Any, code: int, message: str) -> dict:
    return {"jsonrpc": "2.0", "id": req_id, "error": {"code": code, "message": message}}


def _tool_result(payload: Any, is_error: bool = False) -> dict:
    text = json.dumps(payload, indent=2, default=str)
    out: dict[str, Any] = {"content": [{"type": "text", "text": text}], "isError": is_error}
    if isinstance(payload, dict) and not is_error:
        out["structuredContent"] = payload
    return out


def _list_assets(asset_class: str | None, search: str | None) -> dict:
    q = (search or "").strip().lower()
    hit = find_asset(search) if search else None
    rows = [
        {"ticker": a.ticker, "underlying": a.underlying, "underlying_symbol": a.underlying_symbol,
         "asset_class": a.asset_class, "issuer": a.issuer, "mint": a.mint, "coingecko_id": a.coingecko_id or None}
        for a in ASSETS
        if (not asset_class or a.asset_class.lower() == asset_class.lower())
        and (not q or a is hit or any(q in v.lower() for v in (a.ticker, a.underlying, a.underlying_symbol, a.mint, a.coingecko_id)))
    ]
    return {"count": len(rows), "universe_size": len(ASSETS), "universe": UNIVERSE_META, "assets": rows}


async def _call_tool(name: str, args: dict) -> dict:
    if name == "list_tokenized_assets":
        return _tool_result(_list_assets(args.get("asset_class"), args.get("search")))
    if name == "get_tokenized_stock_spreads":
        matrix = await spread_engine.build_spread_matrix()
        try:
            rows = spread_engine.filter_rows(
                matrix["rows"], args.get("asset_class"), args.get("issuer"), args.get("search"),
                float(args.get("min_liquidity_usd") or 0), args.get("sort") or "abs_premium", int(args.get("limit") or 25),
            )
        except (TypeError, ValueError) as exc:
            return _tool_result({"error": str(exc)}, True)
        return _tool_result({**matrix, "rows": rows, "rows_returned": len(rows)})
    if name == "simulate_rwa_swap":
        mint = args.get("output_mint")
        side = str(args.get("side") or "buy").lower()
        key = "usdc_amount" if side == "buy" else "token_amount"
        amount = args.get(key)
        slippage = args.get("slippage_bps", 50)
        if not isinstance(mint, str) or not mint.strip():
            return _tool_result({"error": "output_mint is required"}, True)
        if side not in ("buy", "sell"):
            return _tool_result({"error": "side must be 'buy' or 'sell'"}, True)
        try:
            amount_f = float(amount)
            slippage_i = int(slippage)
        except (TypeError, ValueError):
            return _tool_result({"error": f"{key} must be a number and slippage_bps an integer"}, True)
        try:
            if side == "buy":
                sim = await spread_engine.simulate_swap(mint, amount_f, slippage_i)
            else:
                sim = await spread_engine.simulate_swap(mint, None, slippage_i, side="sell", token_amount=amount_f)
        except ValueError as exc:
            return _tool_result({"error": str(exc)}, True)
        sim.pop("transaction", None)
        return _tool_result(sim, not sim.get("quote_ok", False))
    try:
        if name == "predict_market_open":
            return _tool_result(await predictor.predict_open())
        if name == "get_arbitrage_edges":
            res = await arbitrage.scan_edges(float(args.get("usdc_amount", 2500)), float(args.get("hedge_cost_bps", 10)))
            return _tool_result(res)
        if name == "get_spread_history":
            if not isinstance(args.get("asset"), str):
                return _tool_result({"error": "asset is required"}, True)
            return _tool_result(await history.spread_history(args["asset"], int(args.get("days", 7))))
        if name == "get_premium_alerts":
            return _tool_result(
                await alerts.check_alerts(float(args.get("threshold_pct", 0.5)), float(args.get("min_liquidity_usd", 0)))
            )
        if name == "build_swap_transaction":
            if not isinstance(args.get("asset"), str) or not isinstance(args.get("user_public_key"), str):
                return _tool_result({"error": "asset and user_public_key are required"}, True)
            side = str(args.get("side") or "buy").lower()
            amount = args.get("usdc_amount") if side == "buy" else args.get("token_amount")
            if amount is None:
                return _tool_result({"error": "usdc_amount is required to buy" if side == "buy" else "token_amount is required to sell"}, True)
            return _tool_result(
                await jup.build_swap_transaction(
                    args["asset"], float(amount), args["user_public_key"], int(args.get("slippage_bps", 50)), side=side
                )
            )
    except (TypeError, ValueError) as exc:
        return _tool_result({"error": str(exc)}, True)
    raise KeyError(name)


async def handle_message(msg: Any) -> dict | None:
    """Handle one JSON-RPC message; returns None for notifications."""
    if not isinstance(msg, dict) or msg.get("jsonrpc") != "2.0" or not isinstance(msg.get("method"), str):
        return _err(msg.get("id") if isinstance(msg, dict) else None, -32600, "Invalid Request")
    method = msg["method"]
    req_id = msg.get("id")
    is_notification = "id" not in msg
    params = msg.get("params") or {}

    if is_notification:
        return None
    if method == "initialize":
        requested = params.get("protocolVersion")
        version = requested if requested in SUPPORTED_PROTOCOL_VERSIONS else SUPPORTED_PROTOCOL_VERSIONS[0]
        return _ok(
            req_id,
            {
                "protocolVersion": version,
                "capabilities": {"tools": {"listChanged": False}},
                "serverInfo": SERVER_INFO,
                "instructions": (
                    f"Covers {len(ASSETS)} Solana tokenized stocks & RWAs (list_tokenized_assets). Use "
                    "get_tokenized_stock_spreads for the live DEX premium/discount vs CoinGecko, get_premium_alerts "
                    "for what crossed a threshold, simulate_rwa_swap to price a buy (USDC in) or sell (USDC out) via Jupiter, and "
                    "build_swap_transaction for an unsigned buy or sell the user signs in their own wallet."
                ),
            },
        )
    if method == "ping":
        return _ok(req_id, {})
    if method == "tools/list":
        return _ok(req_id, {"tools": TOOLS})
    if method == "tools/call":
        name = params.get("name")
        args = params.get("arguments") or {}
        if not isinstance(args, dict):
            return _err(req_id, -32602, "arguments must be an object")
        try:
            return _ok(req_id, await _call_tool(name, args))
        except KeyError:
            return _err(req_id, -32602, f"Unknown tool: {name}")
        except UpstreamError as exc:
            return _ok(req_id, _tool_result({"error": exc.message, "source": exc.source}, True))
        except Exception as exc:  # pragma: no cover - defensive
            log.exception("tool %s failed", name)
            return _ok(req_id, _tool_result({"error": f"internal error: {exc.__class__.__name__}"}, True))
    if method in ("resources/list", "prompts/list"):
        key = "resources" if method.startswith("resources") else "prompts"
        return _ok(req_id, {key: []})
    return _err(req_id, -32601, f"Method not found: {method}")


async def mcp_post(request: Request) -> Response:
    try:
        body = await request.json()
    except (ValueError, UnicodeDecodeError):
        return JSONResponse(_err(None, -32700, "Parse error"), status_code=400)

    if isinstance(body, list):
        if not body:
            return JSONResponse(_err(None, -32600, "Invalid Request"), status_code=400)
        replies = [r for r in [await handle_message(m) for m in body] if r is not None]
        return JSONResponse(replies) if replies else Response(status_code=202)

    reply = await handle_message(body)
    if reply is None:
        return Response(status_code=202)
    return JSONResponse(reply)
