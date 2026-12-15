"""FastAPI application: JSON API, remote MCP endpoint and the static terminal UI."""

from __future__ import annotations

import asyncio
import logging
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Literal

from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, Response
from pydantic import BaseModel, Field

from . import coingecko_rwa as cg
from . import jupiter_quote as jup
from . import alerts, arbitrage, history, mcp_server, predictor, solana_actions, spread_engine
from .config import ASSETS, UNIVERSE_META, find_asset, get_settings
from .http_utils import UpstreamError, close_client, post_json

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")

STATIC_DIR = Path(__file__).parent / "static"


@asynccontextmanager
async def lifespan(_: FastAPI):
    # Warm the slow analytics in the background so the first visitor doesn't wait on a cold backtest.
    warm = asyncio.create_task(_warm_up())
    yield
    warm.cancel()
    await close_client()


async def _warm_up() -> None:
    await asyncio.sleep(1)
    for job in (predictor.predict_open, lambda: history.spread_history("NVDAx", 7)):
        try:
            await job()
        except Exception as exc:  # warm-up is best effort
            logging.getLogger("rwa_terminal").info("warm-up skipped: %s", exc)


# Shared CDN caching (Vercel honours s-maxage): one backtest serves every visitor.
CDN_CACHE = {
    "/api/predictor": "public, s-maxage=300, stale-while-revalidate=1800",
    "/api/history/": "public, s-maxage=600, stale-while-revalidate=3600",
    "/api/arbitrage": "public, s-maxage=30, stale-while-revalidate=120",
    "/api/spreads": "public, s-maxage=20, stale-while-revalidate=60",
    "/api/alerts": "public, s-maxage=20, stale-while-revalidate=60",
}


app = FastAPI(
    title="xStocks & RWA Spread Terminal",
    description="Solana tokenized stocks & RWA DEX-premium terminal powered by CoinGecko, GeckoTerminal, Jupiter and Solana RPC.",
    version="1.2.0",
    lifespan=lifespan,
)
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["GET", "POST", "OPTIONS"],
    allow_headers=["*"],
    expose_headers=["Mcp-Session-Id"],
)


@app.middleware("http")
async def cdn_cache_headers(request: Request, call_next):
    response = await call_next(request)
    if request.method == "GET" and response.status_code == 200:
        for prefix, value in CDN_CACHE.items():
            if request.url.path.startswith(prefix):
                response.headers.setdefault("Cache-Control", value)
                break
    return response


@app.exception_handler(UpstreamError)
async def upstream_error_handler(_: Request, exc: UpstreamError):
    return JSONResponse({"error": exc.message, "source": exc.source}, status_code=502)


# --------------------------------------------------------------------------- UI

@app.get("/", include_in_schema=False)
async def index():
    return FileResponse(STATIC_DIR / "index.html", media_type="text/html")


# --------------------------------------------------------------------------- JSON API

@app.get("/api/health")
async def health():
    s = get_settings()
    return {
        "status": "ok",
        "coingecko_mode": cg.access_mode(),
        "coingecko_key_configured": bool(s.coingecko_api_key.strip()),
        "jupiter_key_configured": bool(s.jupiter_api_key.strip()),
        "solana_rpc": s.solana_rpc_url,
        "assets": len(ASSETS),
    }


@app.get("/api/assets")
async def assets():
    return {
        "assets": [
            {
                "ticker": a.ticker,
                "underlying": a.underlying,
                "underlying_symbol": a.underlying_symbol,
                "asset_class": a.asset_class,
                "issuer": a.issuer,
                "mint": a.mint,
                "coingecko_id": a.coingecko_id or None,
            }
            for a in ASSETS
        ],
        "count": len(ASSETS),
        "universe": UNIVERSE_META,
    }


@app.get("/api/market-session")
async def market_session():
    return spread_engine.market_session_status()


@app.get("/api/spreads")
async def spreads(
    asset_class: str | None = Query(None, description="Equity, ETF, Commodity, Treasury or RWA"),
    issuer: str | None = Query(None, description="Substring, e.g. xStocks or Backpack"),
    q: str | None = Query(None, description="Ticker / name / mint substring"),
    min_liquidity_usd: float = Query(0, ge=0),
    sort: str | None = Query(None, description="abs_premium, liquidity, volume or ticker"),
    limit: int | None = Query(None, ge=1, le=500),
):
    matrix = await spread_engine.build_spread_matrix()
    if any((asset_class, issuer, q, min_liquidity_usd, sort, limit)):
        try:
            rows = spread_engine.filter_rows(matrix["rows"], asset_class, issuer, q, min_liquidity_usd,
                                             sort or "abs_premium", limit)
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc
        matrix = {**matrix, "rows": rows, "filtered": len(rows)}
    return matrix


@app.get("/api/assets/{identifier}/pools")
async def asset_pools(identifier: str):
    asset = find_asset(identifier)
    if asset is None:
        raise HTTPException(404, f"Unknown asset {identifier!r}")
    pools = await cg.fetch_token_pools(asset.mint)
    return {"asset": asset.ticker, "mint": asset.mint, "pools": pools}


@app.get("/api/priority-fees")
async def priority_fees():
    return await jup.get_priority_fees(await cg.fetch_sol_price())


@app.get("/api/simulate")
async def simulate(
    asset: str = Query(..., description="Ticker (e.g. NVDAx) or verified Solana mint"),
    usdc: float | None = Query(None, gt=0, le=10_000_000, description="Buy: USDC amount to spend"),
    slippage_bps: int = Query(50, ge=1, le=1000),
    taker: str | None = Query(None, min_length=32, max_length=44, description="Optional wallet public key"),
    side: Literal["buy", "sell"] = Query("buy", description="buy = USDC -> asset, sell = asset -> USDC"),
    tokens: float | None = Query(None, gt=0, le=1_000_000_000, description="Sell: token amount to sell"),
):
    try:
        return await spread_engine.simulate_swap(asset, usdc, slippage_bps, taker, side=side, token_amount=tokens)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc


@app.get("/api/predictor")
async def next_open_predictor():
    """Next-open forecast per asset from 24/7 on-chain trading, with a 30-day walk-forward backtest."""
    return await predictor.predict_open()


@app.get("/api/arbitrage")
async def arbitrage_edges(
    usdc: float = Query(2500, gt=0, le=1_000_000, description="Notional per trade in USDC"),
    hedge_cost_bps: float = Query(10, ge=0, le=500, description="Cost of the offsetting leg at the reference venue"),
    slippage_bps: int = Query(50, ge=1, le=1000),
):
    try:
        return await arbitrage.scan_edges(usdc, hedge_cost_bps, slippage_bps)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc


@app.get("/api/history/{identifier}")
async def spread_history(identifier: str, days: int = Query(7, ge=1, le=30)):
    try:
        return await history.spread_history(identifier, days)
    except ValueError as exc:
        raise HTTPException(404, str(exc)) from exc


@app.get("/api/alerts")
async def premium_alerts(
    threshold_pct: float = Query(0.5, gt=0, le=50, description="Alert when |DEX premium vs CoinGecko| >= this"),
    min_liquidity_usd: float = Query(0, ge=0, description="Ignore pools shallower than this"),
    include_high_risk: bool = Query(True, description="Include WATCH alerts on thin / stale / unpriced rows"),
):
    try:
        return await alerts.check_alerts(threshold_pct, min_liquidity_usd, include_high_risk)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc


@app.get("/api/wallet/{owner}")
async def wallet_balances(owner: str):
    """SOL, USDC and tracked xStock balances for a connected wallet (read-only)."""
    try:
        return await jup.get_wallet_balances(owner)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc


class SwapTxRequest(BaseModel):
    asset: str = Field(..., min_length=2, max_length=44)
    side: Literal["buy", "sell"] = "buy"
    usdc: float | None = Field(None, gt=0, le=1_000_000, description="Buy: USDC to spend")
    tokens: float | None = Field(None, gt=0, le=1_000_000_000, description="Sell: tokens to sell")
    user_public_key: str = Field(..., min_length=32, max_length=44)
    slippage_bps: int = Field(50, ge=1, le=1000)


@app.post("/api/swap-transaction")
async def swap_transaction(body: SwapTxRequest):
    """Unsigned Jupiter swap transaction for a connected wallet (keyless). The wallet signs and sends it."""
    amount = body.usdc if body.side == "buy" else body.tokens
    if amount is None:
        raise HTTPException(400, "usdc is required to buy" if body.side == "buy" else "tokens is required to sell")
    try:
        return await jup.build_swap_transaction(body.asset, amount, body.user_public_key, body.slippage_bps, side=body.side)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc


# --------------------------------------------------------------------------- Solana Actions (Blinks)

ACTION_ICON = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 512 512"><rect width="512" height="512" fill="#0b0e14"/>
<path d="M96 352 L192 256 L272 304 L416 160" fill="none" stroke="#f5a524" stroke-width="28" stroke-linecap="round" stroke-linejoin="round"/>
<path d="M96 400 H416" stroke="#3a4152" stroke-width="12"/><text x="256" y="112" fill="#e6e8ee" font-family="monospace" font-size="56" text-anchor="middle">xSTOCK PREM</text></svg>"""


@app.get("/icon.svg", include_in_schema=False)
async def action_icon():
    return Response(ACTION_ICON, media_type="image/svg+xml", headers={"Cache-Control": "public, max-age=86400"})


@app.get("/actions.json", include_in_schema=False)
async def actions_json():
    return JSONResponse(solana_actions.ACTIONS_JSON, headers=solana_actions.ACTION_HEADERS)


@app.options("/actions.json", include_in_schema=False)
@app.options("/api/actions/{side}/{identifier}", include_in_schema=False)
async def actions_preflight(side: str | None = None, identifier: str | None = None):
    return Response(status_code=204, headers=solana_actions.ACTION_HEADERS)


@app.get("/api/actions/{side}/{identifier}")
async def action_get(side: Literal["buy", "sell"], identifier: str, request: Request):
    try:
        body = await solana_actions.get_action(identifier, request, side)
    except ValueError as exc:
        return JSONResponse({"message": str(exc)}, status_code=404, headers=solana_actions.ACTION_HEADERS)
    return JSONResponse(body, headers=solana_actions.ACTION_HEADERS)


@app.post("/api/actions/{side}/{identifier}")
async def action_post(side: Literal["buy", "sell"], identifier: str, request: Request, amount: float = Query(..., gt=0)):
    try:
        payload = await request.json()
        account = payload.get("account") if isinstance(payload, dict) else None
        if not isinstance(account, str):
            raise ValueError("body must be {\"account\": \"<base58 public key>\"}")
        body = await solana_actions.post_action(identifier, amount, account, side)
    except ValueError as exc:
        return JSONResponse({"message": str(exc)}, status_code=400, headers=solana_actions.ACTION_HEADERS)
    except UpstreamError as exc:
        return JSONResponse({"message": f"{exc.source}: {exc.message}"}, status_code=502, headers=solana_actions.ACTION_HEADERS)
    return JSONResponse(body, headers=solana_actions.ACTION_HEADERS)


class ExecuteRequest(BaseModel):
    signed_transaction: str = Field(..., min_length=64, max_length=8192)
    request_id: str = Field(..., min_length=1, max_length=128)


@app.post("/api/execute")
async def execute(body: ExecuteRequest):
    """Relay a wallet-signed Jupiter Swap V2 order to Jupiter's /execute (requires JUPITER_API_KEY)."""
    s = get_settings()
    if not s.jupiter_api_key.strip():
        raise HTTPException(400, "Execution needs JUPITER_API_KEY (Swap V2). Use the Jupiter link instead.")
    return await post_json(
        f"{s.jupiter_base_url.rstrip('/')}/swap/v2/execute",
        {"signedTransaction": body.signed_transaction, "requestId": body.request_id},
        headers={"x-api-key": s.jupiter_api_key.strip()},
        source="jupiter-execute",
    )


# --------------------------------------------------------------------------- MCP

@app.post("/mcp")
async def mcp_endpoint(request: Request):
    return await mcp_server.mcp_post(request)


@app.get("/mcp")
async def mcp_get():
    # Stateless server: no server-initiated SSE stream.
    return JSONResponse(
        {"error": "This MCP server is stateless; send JSON-RPC requests with POST.", "tools": [t["name"] for t in mcp_server.TOOLS]},
        status_code=405,
        headers={"Allow": "POST"},
    )


@app.delete("/mcp")
async def mcp_delete():
    return JSONResponse({"error": "Stateless server: no session to terminate."}, status_code=405, headers={"Allow": "POST"})
