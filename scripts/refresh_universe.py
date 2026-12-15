"""Regenerate rwa_terminal/data/universe.json from live CoinGecko + GeckoTerminal data.

    python scripts/refresh_universe.py                 # live (needs network)
    python scripts/refresh_universe.py --min-liquidity 50000
    COINGECKO_API_KEY=... python scripts/refresh_universe.py   # optional Demo key, fewer 429s

How an asset gets in (nothing is typed by hand, no mint is invented):

1. CoinGecko ``/coins/list?include_platform=true`` gives every coin's Solana mint.
2. Candidates are the Solana coins in the ``xstocks-ecosystem`` and ``tokenized-stock``
   categories, plus ``real-world-assets-rwa`` coins whose name matches an allowlist
   (treasuries, gold, reinsurance) - that category also holds governance tokens.
3. GeckoTerminal ``/networks/solana/tokens/multi`` must return the mint with
   ``coingecko_coin_id`` equal to the CoinGecko id (a two-source cross-check) and a
   total pool reserve of at least ``--min-liquidity`` USD.

The output keeps the generation date and sources, so a reviewer can re-run it.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "rwa_terminal" / "data" / "universe.json"

CG_PUBLIC = "https://api.coingecko.com/api/v3"
GT = "https://api.geckoterminal.com/api/v2"
STOCK_CATEGORIES = ("xstocks-ecosystem", "tokenized-stock")
RWA_CATEGORY = "real-world-assets-rwa"
RWA_NAME_ALLOW = re.compile(r"treasur|t-bill|dollar yield|gold|silver|reinsurance|money market|\bbond", re.I)
GT_CHUNK = 30

ETF_UNDERLYINGS = {"SPY", "QQQ", "TQQQ", "IWM", "DIA", "VTI", "VOO", "TLT", "SCHD"}
COMMODITY_UNDERLYINGS = {"GLD", "SLV", "IAU"}
NAME_OVERRIDES = {"TQQQ": "ProShares UltraPro QQQ", "SPY": "SPDR S&P 500 ETF", "QQQ": "Invesco QQQ ETF",
                  "GLD": "SPDR Gold Shares", "SLV": "iShares Silver Trust"}
RWA_ISSUERS = {"usdy": ("Ondo Finance", "Treasury"), "paxg": ("Paxos", "RWA"), "xaut0": ("Tether", "RWA"),
               "xaum": ("Matrixdock", "RWA"), "dgld": ("Gold Token SA", "RWA"), "onyc": ("OnRe", "RWA")}


def build_entry(coin_id: str, cg_name: str, mint: str, symbol: str, decimals: int, liquidity: float,
                categories: list[str]) -> dict:
    """Derive display fields from the CoinGecko name / GeckoTerminal symbol only."""
    name = cg_name
    if name.endswith(" xStock") or coin_id.endswith("-xstock") or coin_id.endswith("-xstocks"):
        issuer = "xStocks (Backed)"
        underlying_symbol = symbol[:-1] if symbol.endswith("x") else symbol
        underlying = re.sub(r"\s*xStock$", "", name)
    elif "(Backpack Securities)" in name:
        issuer = "Backpack Securities"
        underlying_symbol = symbol
        underlying = name.replace(" (Backpack Securities)", "")
    elif "(Ondo Tokenized Stock)" in name:
        issuer = "Ondo Global Markets"
        underlying_symbol = symbol[:-2] if symbol.endswith("on") else symbol
        underlying = name.replace(" (Ondo Tokenized Stock)", "")
    else:
        issuer, asset_class = RWA_ISSUERS.get(symbol.lower(), ("Unknown", "RWA"))
        return {"ticker": symbol, "underlying": name, "underlying_symbol": symbol, "asset_class": asset_class,
                "issuer": issuer, "mint": mint, "decimals": decimals, "coingecko_id": coin_id,
                "liquidity_usd_at_build": round(liquidity), "categories": categories}
    while True:  # "Hertz Global Holdings, Inc Common Stock" -> "Hertz Global Holdings"
        stripped = re.sub(r",?\s+(Inc\.?|Common Stock)$", "", underlying).strip()
        if stripped == underlying:
            break
        underlying = stripped
    underlying = NAME_OVERRIDES.get(underlying_symbol, underlying)
    if underlying_symbol in ETF_UNDERLYINGS:
        asset_class = "ETF"
    elif underlying_symbol in COMMODITY_UNDERLYINGS:
        asset_class = "Commodity"
    else:
        asset_class = "Equity"
    return {"ticker": symbol, "underlying": underlying, "underlying_symbol": underlying_symbol,
            "asset_class": asset_class, "issuer": issuer, "mint": mint, "decimals": decimals,
            "coingecko_id": coin_id, "liquidity_usd_at_build": round(liquidity), "categories": categories}


def write_universe(entries: list[dict], min_liquidity: float, generated_at: str) -> None:
    entries = sorted(entries, key=lambda e: e["liquidity_usd_at_build"], reverse=True)
    doc = {
        "generated_at": generated_at,
        "min_liquidity_usd": min_liquidity,
        "sources": [
            f"{CG_PUBLIC}/coins/list?include_platform=true",
            *(f"{CG_PUBLIC}/coins/markets?vs_currency=usd&category={c}" for c in (*STOCK_CATEGORIES, RWA_CATEGORY)),
            f"{GT}/networks/solana/tokens/multi/{{mints}} (coingecko_coin_id must equal the CoinGecko id)",
        ],
        "count": len(entries),
        "assets": entries,
    }
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(doc, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"wrote {len(entries)} assets to {OUT}")


def _get(client, url: str, params: dict | None = None, headers: dict | None = None):
    for attempt in range(5):
        r = client.get(url, params=params, headers=headers)
        if r.status_code == 429:
            time.sleep(15 * (attempt + 1))
            continue
        r.raise_for_status()
        return r.json()
    r.raise_for_status()


def fetch_live(min_liquidity: float) -> list[dict]:
    import httpx

    key = os.environ.get("COINGECKO_API_KEY", "").strip()
    cg_headers = {"x-cg-demo-api-key": key} if key else {}
    with httpx.Client(timeout=30) as client:
        coins = _get(client, f"{CG_PUBLIC}/coins/list", {"include_platform": "true"}, cg_headers)
        solana = {c["id"]: c for c in coins if (c.get("platforms") or {}).get("solana")}
        members: dict[str, set[str]] = {}
        for cat in (*STOCK_CATEGORIES, RWA_CATEGORY):
            for page in (1, 2, 3):
                rows = _get(client, f"{CG_PUBLIC}/coins/markets",
                            {"vs_currency": "usd", "category": cat, "per_page": 250, "page": page}, cg_headers)
                for row in rows:
                    if row["id"] in solana and (cat != RWA_CATEGORY or RWA_NAME_ALLOW.search(row.get("name", ""))):
                        members.setdefault(row["id"], set()).add(cat)
                if len(rows) < 250:
                    break
                time.sleep(2.5)
            time.sleep(2.5)
        print(f"{len(members)} Solana candidates from CoinGecko categories", file=sys.stderr)

        by_mint = {solana[cid]["platforms"]["solana"]: cid for cid in members}
        mints = list(by_mint)
        entries = []
        for i in range(0, len(mints), GT_CHUNK):
            chunk = mints[i:i + GT_CHUNK]
            payload = _get(client, f"{GT}/networks/solana/tokens/multi/{','.join(chunk)}",
                           headers={"Accept": "application/json;version=20230302"})
            for item in payload.get("data", []):
                a = item.get("attributes") or {}
                mint = a.get("address")
                cid = by_mint.get(mint)
                liq = float(a.get("total_reserve_in_usd") or 0)
                if not cid or a.get("coingecko_coin_id") != cid or liq < min_liquidity:
                    continue
                entries.append(build_entry(cid, solana[cid]["name"], mint, a.get("symbol") or solana[cid]["symbol"],
                                           int(a.get("decimals") or 0), liq, sorted(members[cid])))
            time.sleep(2.2)
    return entries


def from_rows(path: Path) -> list[dict]:
    """Rebuild from a saved capture: rows of [id, symbol, name, mint, onchain_symbol, decimals, liquidity, cats]."""
    rows = json.loads(path.read_text(encoding="utf-8"))
    return [build_entry(r[0], r[2], r[3], r[4], int(r[5]), float(r[6]), r[7].split("|")) for r in rows]


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--min-liquidity", type=float, default=25_000)
    p.add_argument("--from-rows", type=Path, help="rebuild from a saved capture instead of fetching")
    p.add_argument("--generated-at", help="timestamp to record (defaults to now)")
    args = p.parse_args()
    entries = from_rows(args.from_rows) if args.from_rows else fetch_live(args.min_liquidity)
    stamp = args.generated_at or datetime.now(timezone.utc).isoformat(timespec="seconds")
    write_universe(entries, args.min_liquidity, stamp)


if __name__ == "__main__":
    main()
