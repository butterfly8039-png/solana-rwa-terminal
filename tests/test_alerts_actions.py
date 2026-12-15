"""Offline tests: risk flags, alert rules, the keyless swap builder's input guards and Solana Actions."""

from datetime import datetime, timedelta, timezone

from fastapi.testclient import TestClient

from rwa_terminal import alerts
from rwa_terminal import jupiter_quote as jup
from rwa_terminal import spread_engine as se
from rwa_terminal.app import app

NOW = datetime(2026, 12, 14, 15, 0, tzinfo=timezone.utc)


def _row(**kw):
    base = {
        "ticker": "NVDAx", "underlying": "NVIDIA Corp.", "asset_class": "Equity",
        "dex_price_usd": 101.0, "reference_price_usd": 100.0, "nav_spread_pct": 1.0,
        "liquidity_usd": 2_000_000.0, "volume_24h_usd": 500_000.0,
        "reference_last_updated": (NOW - timedelta(minutes=2)).isoformat(),
    }
    base.update(kw)
    return base


def test_risk_flags_levels():
    assert se.risk_flags(_row(), market_open=True, now=NOW) == {"risk_level": "LOW", "risk_flags": [], "reference_age_minutes": 2.0}
    closed = se.risk_flags(_row(), market_open=False, now=NOW)
    assert closed["risk_level"] == "MEDIUM" and closed["risk_flags"] == ["UNDERLYING_CLOSED"]
    # USDY is not session-bound.
    assert se.risk_flags(_row(asset_class="Treasury"), market_open=False, now=NOW)["risk_flags"] == []
    thin = se.risk_flags(_row(liquidity_usd=4_500.0), market_open=True, now=NOW)
    assert thin["risk_level"] == "HIGH" and "THIN_LIQUIDITY" in thin["risk_flags"]
    stale = se.risk_flags(_row(reference_last_updated=(NOW - timedelta(hours=2)).isoformat()), True, NOW)
    assert "STALE_REFERENCE" in stale["risk_flags"] and stale["reference_age_minutes"] == 120.0
    assert "LOW_VOLUME" in se.risk_flags(_row(volume_24h_usd=900.0), True, NOW)["risk_flags"]


def test_alert_severity_and_filters():
    rows = []
    for kw in (
        {"ticker": "SPYx", "nav_spread_pct": 1.2},                         # >= 2x threshold -> CRITICAL
        {"ticker": "NVDAx", "nav_spread_pct": -0.6},                       # WARNING discount
        {"ticker": "SLVx", "nav_spread_pct": 2.0, "liquidity_usd": 4500},  # thin -> WATCH
        {"ticker": "AAPLx", "nav_spread_pct": 0.1},                        # inside band -> no alert
    ):
        r = _row(**kw)
        r.update(se.risk_flags(r, True, NOW))
        rows.append(r)
    out = alerts.evaluate_alerts({"rows": rows}, threshold_pct=0.5)
    assert [(a["ticker"], a["severity"], a["side"]) for a in out] == [
        ("SPYx", "CRITICAL", "PREMIUM"), ("NVDAx", "WARNING", "DISCOUNT"), ("SLVx", "WATCH", "PREMIUM")]
    assert "THIN_LIQUIDITY" in out[2]["message"]
    assert [a["ticker"] for a in alerts.evaluate_alerts({"rows": rows}, 0.5, min_liquidity_usd=50_000)] == ["SPYx", "NVDAx"]
    assert len(alerts.evaluate_alerts({"rows": rows}, 0.5, include_high_risk=False)) == 2


def test_pubkey_shape_check():
    assert jup.is_solana_pubkey("9WzDXwBbmkg8ZTbNMqUxvQRAyrZzDsGYdLVL9zYtAWWM")
    assert not jup.is_solana_pubkey("0OIl" * 10)
    assert not jup.is_solana_pubkey("short")
    assert not jup.is_solana_pubkey(None)


def test_swap_tx_and_actions_reject_bad_input_offline():
    client = TestClient(app)
    r = client.post("/api/swap-transaction", json={"asset": "NVDAx", "usdc": 10, "user_public_key": "0" * 40})
    assert r.status_code == 400 and "public key" in r.json()["detail"]
    assert client.post("/api/swap-transaction", json={"asset": "FAKE", "usdc": 10, "user_public_key": "9WzDXwBbmkg8ZTbNMqUxvQRAyrZzDsGYdLVL9zYtAWWM"}).status_code == 400

    aj = client.get("/actions.json")
    assert aj.json()["rules"][0]["pathPattern"] == "/api/actions/**"
    assert aj.headers["access-control-allow-origin"] == "*" and aj.headers["x-blockchain-ids"].startswith("solana:")
    assert client.options("/api/actions/buy/NVDAx").status_code == 204
    assert client.get("/api/actions/buy/FAKE").status_code == 404
    bad = client.post("/api/actions/buy/NVDAx?amount=10", json={"account": "not-a-key"})
    assert bad.status_code == 400 and "message" in bad.json()
    too_big = client.post("/api/actions/buy/NVDAx?amount=999999", json={"account": "9WzDXwBbmkg8ZTbNMqUxvQRAyrZzDsGYdLVL9zYtAWWM"})
    assert too_big.status_code == 400
    assert client.get("/icon.svg").headers["content-type"].startswith("image/svg+xml")


def test_wallet_balances_rejects_bad_owner_offline():
    client = TestClient(app)
    r = client.get("/api/wallet/not-a-wallet-address-0000000000000000")
    assert r.status_code == 400 and "public key" in r.json()["detail"]


WALLET = "9WzDXwBbmkg8ZTbNMqUxvQRAyrZzDsGYdLVL9zYtAWWM"


def test_sell_side_validation_offline():
    client = TestClient(app)
    # sell needs a token amount, buy needs USDC
    r = client.post("/api/swap-transaction", json={"asset": "NVDAx", "side": "sell", "usdc": 10, "user_public_key": WALLET})
    assert r.status_code == 400 and "tokens" in r.json()["detail"]
    assert client.get("/api/simulate?asset=NVDAx&side=sell").status_code == 400
    assert client.get("/api/simulate?asset=NVDAx&side=short&tokens=1").status_code == 422
    assert client.options("/api/actions/sell/NVDAx").status_code == 204
    assert client.get("/api/actions/sell/FAKE").status_code == 404
    assert client.post(f"/api/actions/sell/NVDAx?amount=5000000", json={"account": WALLET}).status_code == 400


def test_sell_quote_math(monkeypatch):
    import asyncio

    seen = {}

    async def fake_quote(input_mint, output_mint, amount, slippage_bps=50, taker=None):
        seen.update(input=input_mint, output=output_mint, amount=amount)
        return {"out_amount": 61_810_000, "other_amount_threshold": 61_500_000, "price_impact_pct": 0.02,
                "route": ["Whirlpool"], "amm_keys": [], "source": "test"}

    async def fake_decimals(mint):
        return 8

    monkeypatch.setattr(jup, "get_quote", fake_quote)
    monkeypatch.setattr(jup, "get_mint_decimals", fake_decimals)
    q = asyncio.run(jup.quote_asset_to_usdc("NVDAx", 0.5, 50))
    asset = jup.find_asset("NVDAx")
    assert seen == {"input": asset.mint, "output": jup.USDC_MINT, "amount": 50_000_000}
    assert q["side"] == "sell" and q["tokens_in"] == 0.5 and q["usdc_out"] == 61.81 and q["min_usdc_out"] == 61.5
    assert abs(q["effective_price_usd"] - 123.62) < 1e-9 and abs(q["worst_case_price_usd"] - 123.0) < 1e-9
    assert q["jupiter_ui_url"].endswith(f"{asset.mint}-{jup.USDC_MINT}")
