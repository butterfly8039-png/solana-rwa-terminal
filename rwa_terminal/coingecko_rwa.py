"""Async CoinGecko + GeckoTerminal client for Solana tokenized stocks and RWAs.

Three access modes, picked automatically from the environment:

* ``pro``    - COINGECKO_API_KEY set and COINGECKO_BASE_URL on pro-api.coingecko.com:
               header ``x-cg-pro-api-key``; on-chain data from ``{pro}/onchain``.
* ``demo``   - COINGECKO_API_KEY set and COINGECKO_BASE_URL on api.coingecko.com:
               header ``x-cg-demo-api-key``; on-chain data from ``{base}/onchain``.
* ``public`` - no key: public api.coingecko.com for reference prices and the
               public GeckoTerminal API (api.geckoterminal.com/api/v2) for pools.

Any keyed call that fails (bad key, rate limit, network) is retried once on the
public hosts, so the terminal keeps working without secrets.
"""

from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass
from typing import Any, Iterable

from .config import COINGECKO_CATEGORIES, SOLANA_COINGECKO_ID, get_settings
from .http_utils import UpstreamError, cache, get_json, to_float

log = logging.getLogger("rwa_terminal.coingecko")

COINGECKO_COIN_PAGE = "https://www.coingecko.com/en/coins/{coin_id}"
GECKOTERMINAL_TOKEN_PAGE = "https://www.geckoterminal.com/solana/tokens/{mint}"
GECKOTERMINAL_POOL_PAGE = "https://www.geckoterminal.com/solana/pools/{pool}"
GECKOTERMINAL_MULTI_MAX = 30


@dataclass(frozen=True)
class Endpoint:
    mode: str
    rest_base: str
    onchain_base: str
    headers: dict


def _endpoints() -> list[Endpoint]:
    """Endpoints to try in order: the configured keyed one first, then public."""
    s = get_settings()
    key = s.coingecko_api_key.strip()
    public = Endpoint("public", s.coingecko_public_url.rstrip("/"), s.geckoterminal_url.rstrip("/"), {})
    if not key:
        return [public]
    base = s.coingecko_base_url.rstrip("/")
    if "pro-api" in base:
        keyed = Endpoint("pro", base, f"{base}/onchain", {"x-cg-pro-api-key": key})
    else:
        keyed = Endpoint("demo", base, f"{base}/onchain", {"x-cg-demo-api-key": key})
    return [keyed, public]


def access_mode() -> str:
    return _endpoints()[0].mode


async def _rest(path: str, params: dict | None = None) -> tuple[Any, str]:
    last: UpstreamError | None = None
    for ep in _endpoints():
        try:
            return await get_json(f"{ep.rest_base}{path}", params=params, headers=ep.headers, source=f"coingecko:{ep.mode}"), ep.mode
        except UpstreamError as exc:
            last = exc
            log.warning("CoinGecko %s %s failed: %s", ep.mode, path, exc.message)
    assert last is not None
    raise last


async def _onchain(path: str, params: dict | None = None) -> tuple[Any, str]:
    last: UpstreamError | None = None
    for ep in _endpoints():
        headers = dict(ep.headers)
        if ep.mode == "public":
            headers["Accept"] = "application/json;version=20230302"
        try:
            return await get_json(f"{ep.onchain_base}{path}", params=params, headers=headers, source=f"geckoterminal:{ep.mode}"), ep.mode
        except UpstreamError as exc:
            last = exc
            log.warning("On-chain %s %s failed: %s", ep.mode, path, exc.message)
    assert last is not None
    raise last


# --------------------------------------------------------------------------- reference prices

async def fetch_category_markets(category: str) -> list[dict]:
    """GET /coins/markets?vs_currency=usd&category=<category> (one page, 250 rows)."""
    params = {
        "vs_currency": "usd",
        "category": category,
        "order": "market_cap_desc",
        "per_page": 250,
        "page": 1,
        "price_change_percentage": "24h",
        # full precision: CoinGecko otherwise rounds to 2 dp, a 0.4% error on a $1.15 asset like USDY
        "precision": "full",
    }
    data, _ = await _rest("/coins/markets", params)
    return data if isinstance(data, list) else []


CG_MARKETS_IDS_MAX = 250


async def fetch_markets_by_ids(coin_ids: list[str]) -> list[dict]:
    """GET /coins/markets?vs_currency=usd&ids=<ids> in pages of up to 250 ids."""
    out: list[dict] = []
    for i in range(0, len(coin_ids), CG_MARKETS_IDS_MAX):
        chunk = coin_ids[i : i + CG_MARKETS_IDS_MAX]
        params = {
            "vs_currency": "usd",
            "ids": ",".join(chunk),
            "order": "market_cap_desc",
            "per_page": CG_MARKETS_IDS_MAX,
            "page": 1,
            "price_change_percentage": "24h",
            "precision": "full",
        }
        data, _ = await _rest("/coins/markets", params)
        out.extend(data if isinstance(data, list) else [])
    return out


def _index_markets(rows: Iterable[dict]) -> tuple[dict[str, dict], dict[str, dict]]:
    by_id: dict[str, dict] = {}
    for row in rows:
        if isinstance(row, dict) and row.get("id"):
            by_id.setdefault(row["id"], row)
    by_symbol: dict[str, dict] = {}
    for row in by_id.values():
        sym = str(row.get("symbol", "")).lower()
        if sym and (sym not in by_symbol or (row.get("market_cap") or 0) > (by_symbol[sym].get("market_cap") or 0)):
            by_symbol[sym] = row
    return by_id, by_symbol


async def fetch_reference_markets(
    coin_ids: Iterable[str] | None = None, categories: Iterable[str] = COINGECKO_CATEGORIES
) -> dict[str, Any]:
    """Reference prices from CoinGecko /coins/markets.

    With ``coin_ids`` (the normal path: every asset in the universe carries its id) the
    whole universe costs one call per 250 assets. Without ids, the tokenized-stock / RWA
    categories are scanned instead. Returns
    ``{"by_id": {...}, "by_symbol": {...}, "errors": [...], "categories_ok": [...]}``.
    """
    ids = sorted({c for c in (coin_ids or []) if c})
    categories = tuple(categories)

    async def _load_ids() -> dict[str, Any]:
        by_id, by_symbol = _index_markets(await fetch_markets_by_ids(ids))
        return {"by_id": by_id, "by_symbol": by_symbol, "errors": [], "categories_ok": [], "query": "ids"}

    async def _load_categories() -> dict[str, Any]:
        rows: list[dict] = []
        errors: list[str] = []
        ok: list[str] = []
        results = await asyncio.gather(*(fetch_category_markets(c) for c in categories), return_exceptions=True)
        for cat, res in zip(categories, results):
            if isinstance(res, Exception):
                errors.append(f"{cat}: {getattr(res, 'message', str(res))}")
                continue
            ok.append(cat)
            rows.extend(res)
        if not ok:
            raise UpstreamError("coingecko", "all category requests failed: " + "; ".join(errors))
        by_id, by_symbol = _index_markets(rows)
        return {"by_id": by_id, "by_symbol": by_symbol, "errors": errors, "categories_ok": ok, "query": "categories"}

    ttl = get_settings().cache_ttl_seconds
    if ids:
        return await cache.get_or_set("cg:markets:ids:" + ",".join(ids), ttl, _load_ids)
    return await cache.get_or_set("cg:markets:" + ",".join(categories), ttl, _load_categories)


async def fetch_simple_prices(coin_ids: Iterable[str]) -> dict[str, dict]:
    """GET /simple/price for coin ids not covered by the category scan."""
    ids = sorted({c for c in coin_ids if c})
    if not ids:
        return {}

    async def _load() -> dict[str, dict]:
        data, _ = await _rest(
            "/simple/price",
            {"ids": ",".join(ids), "vs_currencies": "usd", "include_24hr_change": "true",
             "include_last_updated_at": "true", "precision": "full"},
        )
        return data if isinstance(data, dict) else {}

    return await cache.get_or_set("cg:simple:" + ",".join(ids), get_settings().cache_ttl_seconds, _load)


async def fetch_sol_price() -> float | None:
    try:
        prices = await fetch_simple_prices([SOLANA_COINGECKO_ID])
    except UpstreamError:
        return None
    return to_float(prices.get(SOLANA_COINGECKO_ID, {}).get("usd"))


# --------------------------------------------------------------------------- on-chain Solana data

def _pool_summary(pool: dict, dex_names: dict[str, str] | None = None) -> dict:
    attrs = pool.get("attributes", {}) or {}
    rel = pool.get("relationships", {}) or {}
    dex_id = ((rel.get("dex") or {}).get("data") or {}).get("id")
    address = attrs.get("address") or str(pool.get("id", "")).removeprefix("solana_")
    return {
        "address": address,
        "name": attrs.get("name"),
        "dex": (dex_names or {}).get(dex_id, dex_id),
        "base_token_price_usd": to_float(attrs.get("base_token_price_usd")),
        "quote_token_price_usd": to_float(attrs.get("quote_token_price_usd")),
        "reserve_usd": to_float(attrs.get("reserve_in_usd")),
        "volume_24h_usd": to_float((attrs.get("volume_usd") or {}).get("h24")),
        "base_token_id": (((rel.get("base_token") or {}).get("data")) or {}).get("id"),
        "geckoterminal_url": GECKOTERMINAL_POOL_PAGE.format(pool=address) if address else None,
    }


async def fetch_onchain_tokens(mints: list[str]) -> dict[str, Any]:
    """GET /networks/solana/tokens/multi/{addresses}?include=top_pools.

    Returns ``{"tokens": {mint: {...}}, "mode": str, "errors": [...]}`` where each
    token carries the aggregated on-chain USD price, 24h volume, total pool
    reserve (liquidity depth), decimals, the linked CoinGecko coin id and its
    deepest pool.
    """

    async def _load() -> dict[str, Any]:
        tokens: dict[str, dict] = {}
        errors: list[str] = []
        mode = access_mode()
        for i in range(0, len(mints), GECKOTERMINAL_MULTI_MAX):
            chunk = mints[i : i + GECKOTERMINAL_MULTI_MAX]
            try:
                payload, mode = await _onchain(
                    f"/networks/solana/tokens/multi/{','.join(chunk)}", {"include": "top_pools"}
                )
            except UpstreamError as exc:
                errors.append(exc.message)
                continue
            pools = {p.get("id"): p for p in payload.get("included", []) or [] if p.get("type") == "pool"}
            for item in payload.get("data", []) or []:
                attrs = item.get("attributes", {}) or {}
                mint = attrs.get("address")
                if not mint:
                    continue
                top_ids = [d.get("id") for d in (((item.get("relationships") or {}).get("top_pools") or {}).get("data") or [])]
                top = [_pool_summary(pools[pid]) for pid in top_ids if pid in pools]
                top.sort(key=lambda p: p.get("reserve_usd") or 0, reverse=True)
                tokens[mint] = {
                    "mint": mint,
                    "symbol": attrs.get("symbol"),
                    "name": attrs.get("name"),
                    "decimals": attrs.get("decimals"),
                    "price_usd": to_float(attrs.get("price_usd")),
                    "volume_24h_usd": to_float((attrs.get("volume_usd") or {}).get("h24")),
                    "liquidity_usd": to_float(attrs.get("total_reserve_in_usd")),
                    "market_cap_usd": to_float(attrs.get("market_cap_usd")),
                    "fdv_usd": to_float(attrs.get("fdv_usd")),
                    "coingecko_coin_id": attrs.get("coingecko_coin_id"),
                    "top_pool": top[0] if top else None,
                    "pool_count": len(top),
                }
        if errors and not tokens:
            raise UpstreamError("geckoterminal", "; ".join(errors))
        return {"tokens": tokens, "mode": mode, "errors": errors}

    return await cache.get_or_set("gt:multi:" + ",".join(mints), get_settings().cache_ttl_seconds, _load)


async def fetch_token_pools(mint: str) -> list[dict]:
    """GET /networks/solana/tokens/{mint}/pools - every DEX pool for one mint."""

    async def _load() -> list[dict]:
        payload, _ = await _onchain(f"/networks/solana/tokens/{mint}/pools", {"include": "dex", "page": 1})
        dex_names = {
            d.get("id"): (d.get("attributes") or {}).get("name")
            for d in payload.get("included", []) or []
            if d.get("type") == "dex"
        }
        pools = [_pool_summary(p, dex_names) for p in payload.get("data", []) or []]
        pools.sort(key=lambda p: p.get("reserve_usd") or 0, reverse=True)
        return pools

    return await cache.get_or_set(f"gt:pools:{mint}", get_settings().cache_ttl_seconds, _load)


def attribution_urls(mint: str, coin_id: str | None, pool_address: str | None) -> dict[str, str | None]:
    s = get_settings()
    return {
        "coingecko": COINGECKO_COIN_PAGE.format(coin_id=coin_id) if coin_id else None,
        "geckoterminal_token": GECKOTERMINAL_TOKEN_PAGE.format(mint=mint),
        "geckoterminal_pool": GECKOTERMINAL_POOL_PAGE.format(pool=pool_address) if pool_address else None,
        "coingecko_api": f"{s.coingecko_public_url.rstrip('/')}/coins/markets?vs_currency=usd&ids={coin_id}" if coin_id else None,
        "geckoterminal_api": f"{s.geckoterminal_url.rstrip('/')}/networks/solana/tokens/{mint}",
        "solscan": f"https://solscan.io/token/{mint}",
    }
