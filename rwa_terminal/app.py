"""FastAPI application: JSON API, remote MCP endpoint and the static terminal UI."""

from __future__ import annotations

import logging
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from pydantic import BaseModel, Field

from . import coingecko_rwa as cg
from . import jupiter_quote as jup
from . import arbitrage, history, mcp_server, predictor, spread_engine
from .config import ASSETS, find_asset, get_settings
from .http_utils import UpstreamError, close_client, post_json

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")

STATIC_DIR = Path(__file__).parent / "static"


@asynccontextmanager
async def lifespan(_: FastAPI):
    yield
    await close_client()


app = FastAPI(
    title="xStocks & RWA Spread Terminal",
    description="Solana tokenized stocks & RWA NAV-spread terminal powered by CoinGecko, GeckoTerminal, Jupiter and Solana RPC.",
    version="1.0.0",
    lifespan=lifespan,
)
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["GET", "POST", "OPTIONS"],
    allow_headers=["*"],
    expose_headers=["Mcp-Session-Id"],
)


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
            }
            for a in ASSETS
        ]
    }


@app.get("/api/market-session")
async def market_session():
    return spread_engine.market_session_status()


@app.get("/api/spreads")
async def spreads():
    return await spread_engine.build_spread_matrix()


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
    usdc: float = Query(..., gt=0, le=10_000_000, description="USDC amount to spend"),
    slippage_bps: int = Query(50, ge=1, le=1000),
    taker: str | None = Query(None, min_length=32, max_length=44, description="Optional wallet public key"),
):
    try:
        return await spread_engine.simulate_swap(asset, usdc, slippage_bps, taker)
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
