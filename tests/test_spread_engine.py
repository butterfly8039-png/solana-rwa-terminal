"""Offline unit tests: signal maths, market calendar and the MCP JSON-RPC surface."""

from datetime import datetime, timezone

from fastapi.testclient import TestClient

from rwa_terminal import spread_engine as se
from rwa_terminal.app import app
from rwa_terminal.config import ASSETS, find_asset


def test_nav_spread_and_signal_thresholds():
    assert se.compute_nav_spread_pct(101.0, 100.0) == 1.0
    assert se.compute_nav_spread_pct(99.5, 100.0) == -0.5
    assert se.compute_nav_spread_pct(None, 100.0) is None
    assert se.compute_nav_spread_pct(100.0, 0) is None
    assert se.classify_signal(-0.5) == se.SIGNAL_DISCOUNT
    assert se.classify_signal(-0.49) == se.SIGNAL_FAIR
    assert se.classify_signal(0.0) == se.SIGNAL_FAIR
    assert se.classify_signal(0.49) == se.SIGNAL_FAIR
    assert se.classify_signal(0.5) == se.SIGNAL_PREMIUM
    assert se.classify_signal(None) == se.SIGNAL_NO_DATA


def _utc(*args):
    return datetime(*args, tzinfo=timezone.utc)


def test_market_session_open_and_closed():
    # Mon 14 Dec 2026 15:00 UTC = 10:00 ET -> open
    s = se.market_session_status(_utc(2026, 12, 14, 15, 0))
    assert s["is_open"] and s["status"] == se.STATUS_OPEN
    # Same day 12:00 UTC = 07:00 ET -> pre-market
    s = se.market_session_status(_utc(2026, 12, 14, 12, 0))
    assert not s["is_open"] and s["reason"] == "Pre-market" and s["status"] == se.STATUS_CLOSED
    # Saturday
    s = se.market_session_status(_utc(2026, 12, 12, 16, 0))
    assert not s["is_open"] and s["reason"] == "Weekend"
    # Christmas 2026 (Friday) -> holiday, next open Monday 28 Dec 09:30 ET
    s = se.market_session_status(_utc(2026, 12, 25, 16, 0))
    assert not s["is_open"] and s["reason"].startswith("NYSE holiday")
    assert s["next_change_et"].startswith("2026-12-28T09:30")
    # Christmas Eve 2026 early close: 13:30 ET is after-hours
    s = se.market_session_status(_utc(2026, 12, 24, 18, 30))
    assert not s["is_open"] and "early close" in s["reason"]


def test_asset_lookup():
    assert len({a.mint for a in ASSETS}) == len(ASSETS)
    assert find_asset("nvdax").ticker == "NVDAx"
    assert find_asset("NVDA").ticker == "NVDA"  # exact ticker (Backpack) wins over an underlying symbol
    assert find_asset("META").ticker == "METAx"  # underlying symbol fallback
    assert find_asset("Xsc9qvGR1efVDFGLrVsmkzv3qi45LTBjeUKSPmx9qEh").ticker == "NVDAx"
    assert find_asset("NOPE") is None


def test_mcp_initialize_list_and_errors():
    client = TestClient(app)
    r = client.post("/mcp", json={"jsonrpc": "2.0", "id": 1, "method": "initialize",
                                  "params": {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "t", "version": "0"}}})
    assert r.status_code == 200 and r.json()["result"]["protocolVersion"] == "2025-06-18"
    assert client.post("/mcp", json={"jsonrpc": "2.0", "method": "notifications/initialized"}).status_code == 202
    tools = client.post("/mcp", json={"jsonrpc": "2.0", "id": 2, "method": "tools/list"}).json()["result"]["tools"]
    assert {t["name"] for t in tools} == {
        "list_tokenized_assets",
        "get_tokenized_stock_spreads", "simulate_rwa_swap", "predict_market_open", "get_arbitrage_edges", "get_spread_history",
        "get_premium_alerts", "build_swap_transaction"}
    bad = client.post("/mcp", json={"jsonrpc": "2.0", "id": 3, "method": "tools/call",
                                    "params": {"name": "simulate_rwa_swap", "arguments": {"output_mint": "FAKE", "usdc_amount": 10}}}).json()
    assert bad["result"]["isError"] is True
    assert client.post("/mcp", json={"jsonrpc": "2.0", "id": 4, "method": "nope"}).json()["error"]["code"] == -32601
    assert client.get("/mcp").status_code == 405
