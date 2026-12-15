"""Universe integrity, row filtering and the stdio MCP transport (no network)."""

import json
import re
import subprocess
import sys
from pathlib import Path

from rwa_terminal import spread_engine
from rwa_terminal.config import ASSET_CLASSES, ASSETS, CURATED_ASSETS, UNIVERSE_FILE, UNIVERSE_META, _load_universe

BASE58 = re.compile(r"^[1-9A-HJ-NP-Za-km-z]{32,44}$")
ROOT = Path(__file__).resolve().parents[1]


def test_universe_is_unique_and_well_formed():
    assert len(ASSETS) > 50 and UNIVERSE_META["generated_at"]
    assert len({a.mint for a in ASSETS}) == len(ASSETS)
    assert len({a.ticker.upper() for a in ASSETS}) == len(ASSETS)
    for a in ASSETS:
        assert BASE58.match(a.mint), a
        assert a.asset_class in ASSET_CLASSES, a
        assert 0 < a.default_decimals <= 12, a
    # curated assets stay first, in their order, and pick up their CoinGecko id from the data file
    assert [a.ticker for a in ASSETS[: len(CURATED_ASSETS)]] == [a.ticker for a in CURATED_ASSETS]
    assert ASSETS[0].coingecko_id == "nvidia-xstock"


def test_every_generated_asset_carries_its_cross_checked_coingecko_id():
    doc = json.loads(UNIVERSE_FILE.read_text(encoding="utf-8"))
    assert doc["count"] == len(doc["assets"])
    assert all(e["coingecko_id"] and e["liquidity_usd_at_build"] >= doc["min_liquidity_usd"] for e in doc["assets"])


def test_missing_universe_file_falls_back_to_curated(tmp_path):
    assets, meta = _load_universe(CURATED_ASSETS, tmp_path / "nope.json")
    assert assets == CURATED_ASSETS and meta["count"] == 0


def test_filter_rows():
    rows = [
        {"ticker": "AAA", "underlying": "Alpha", "asset_class": "Equity", "issuer": "xStocks (Backed)", "nav_spread_pct": 0.1, "liquidity_usd": 5e5},
        {"ticker": "BBB", "underlying": "Beta", "asset_class": "RWA", "issuer": "Paxos", "nav_spread_pct": -2.0, "liquidity_usd": 1e5},
        {"ticker": "CCC", "underlying": "Gamma", "asset_class": "Equity", "issuer": "Backpack Securities", "nav_spread_pct": None, "liquidity_usd": 9e5},
    ]
    assert [r["ticker"] for r in spread_engine.filter_rows(rows)] == ["BBB", "AAA", "CCC"]
    assert [r["ticker"] for r in spread_engine.filter_rows(rows, sort="liquidity", limit=2)] == ["CCC", "AAA"]
    assert [r["ticker"] for r in spread_engine.filter_rows(rows, asset_class="rwa")] == ["BBB"]
    assert [r["ticker"] for r in spread_engine.filter_rows(rows, issuer="backpack")] == ["CCC"]
    assert [r["ticker"] for r in spread_engine.filter_rows(rows, search="gam")] == ["CCC"]


def test_deepest_assets_picks_priced_liquid_head():
    rows = [{"mint": a.mint, "asset_class": a.asset_class, "dex_price_usd": 1, "reference_price_usd": 1,
             "liquidity_usd": float(i)} for i, a in enumerate(ASSETS)]
    picked = spread_engine.deepest_assets(rows, 5, classes=spread_engine.SESSION_BOUND_CLASSES)
    assert len(picked) == 5 and all(a.asset_class in spread_engine.SESSION_BOUND_CLASSES for a in picked)
    assert picked[0] is ASSETS[max(i for i, a in enumerate(ASSETS) if a.asset_class in spread_engine.SESSION_BOUND_CLASSES)]


def test_stdio_server_speaks_json_rpc_lines():
    msgs = [
        {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2025-06-18", "capabilities": {}}},
        {"jsonrpc": "2.0", "method": "notifications/initialized"},
        {"jsonrpc": "2.0", "id": 2, "method": "tools/list"},
        {"jsonrpc": "2.0", "id": 3, "method": "tools/call", "params": {"name": "list_tokenized_assets", "arguments": {"asset_class": "ETF"}}},
    ]
    proc = subprocess.run([sys.executable, "-m", "rwa_terminal.mcp_stdio"], cwd=ROOT, input="\n".join(map(json.dumps, msgs)) + "\n",
                          capture_output=True, text=True, timeout=60)
    replies = {r["id"]: r for r in map(json.loads, proc.stdout.splitlines())}
    assert set(replies) == {1, 2, 3}  # the notification gets no reply, and stdout holds nothing but JSON-RPC
    assert replies[1]["result"]["serverInfo"]["name"] == "rdx-solana-rwa-terminal"
    assert len(replies[2]["result"]["tools"]) == 8
    etfs = replies[3]["result"]["structuredContent"]["assets"]
    assert {"SPYx", "QQQx"} <= {a["ticker"] for a in etfs}


def test_reference_mismatch_is_flagged_high():
    from datetime import datetime, timezone
    row = {"dex_price_usd": 88.0, "reference_price_usd": 44.5, "nav_spread_pct": 97.8, "liquidity_usd": 1e6,
           "volume_24h_usd": 1e6, "asset_class": "ETF"}
    out = spread_engine.risk_flags(row, market_open=True, now=datetime.now(timezone.utc))
    assert "REFERENCE_MISMATCH" in out["risk_flags"] and out["risk_level"] == "HIGH"
    row["nav_spread_pct"] = 1.2
    assert "REFERENCE_MISMATCH" not in spread_engine.risk_flags(row, market_open=True)["risk_flags"]
