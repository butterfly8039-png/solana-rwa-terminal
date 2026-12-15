"""Async Jupiter quote client + Solana RPC helpers (priority fees, mint decimals).

Jupiter retired the original ``quote-api.jup.ag/v6`` host. Quotes are tried in
this order and the first that answers wins (the response says which one):

1. ``https://api.jup.ag/swap/v2/order``   (Swap V2, needs JUPITER_API_KEY; taker optional)
2. ``https://api.jup.ag/swap/v1/quote``   (Metis v1, needs JUPITER_API_KEY)
3. ``https://lite-api.jup.ag/swap/v1/quote`` (keyless free tier)
4. ``https://quote-api.jup.ag/v6/quote``  (legacy host from the original brief)
"""

from __future__ import annotations

import asyncio
import logging
import statistics
from typing import Any

from .config import ASSETS, USDC_DECIMALS, USDC_MINT, find_asset, get_settings
from .http_utils import UpstreamError, cache, get_json, post_json, to_float

log = logging.getLogger("rwa_terminal.jupiter")

# Jupiter Aggregator v6 program id (used with the USDC mint as the default fee scope).
JUPITER_PROGRAM_ID = "JUP6LkbZbjS1jKKwapdHNy74zcZ3tLUZoi5QNyVTaV4"
DEFAULT_FEE_ACCOUNTS = (USDC_MINT, JUPITER_PROGRAM_ID)
BASE_FEE_LAMPORTS = 5_000
SWAP_COMPUTE_UNITS = 300_000
LAMPORTS_PER_SOL = 1_000_000_000


# --------------------------------------------------------------------------- Solana RPC

async def rpc_call(method: str, params: list | None = None) -> Any:
    url = get_settings().solana_rpc_url
    payload = {"jsonrpc": "2.0", "id": 1, "method": method, "params": params or []}
    data = await post_json(url, payload, source="solana-rpc")
    if isinstance(data, dict) and data.get("error"):
        raise UpstreamError("solana-rpc", str(data["error"].get("message", data["error"])))
    return data.get("result") if isinstance(data, dict) else None


def _percentile(values: list[int], pct: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    k = (len(ordered) - 1) * pct
    lo, hi = int(k), min(int(k) + 1, len(ordered) - 1)
    return ordered[lo] + (ordered[hi] - ordered[lo]) * (k - lo)


async def get_priority_fees(sol_price_usd: float | None = None, accounts: list[str] | None = None) -> dict[str, Any]:
    """Summarise ``getRecentPrioritizationFees`` (micro-lamports per CU, last ~150 slots).

    With accounts given, the RPC reports per slot the fee that was needed to land
    a transaction write-locking all of them, so scope matters:

    * default (banner): ``[USDC mint, Jupiter v6 program]`` - market-wide USDC flow;
    * per swap: the AMM pools on the Jupiter route, i.e. exactly the accounts
      the simulated swap would contend for.

    Percentiles are taken over the slots that recorded a non-zero fee; the
    estimate prices a typical 300k-CU swap at the 75th percentile.
    """
    accts = [a for a in (accounts or DEFAULT_FEE_ACCOUNTS) if a][:128]
    key = "rpc:prio:" + ",".join(accts)

    async def _load() -> dict[str, Any]:
        result = await rpc_call("getRecentPrioritizationFees", [accts])
        fees = [int(r.get("prioritizationFee", 0)) for r in (result or []) if isinstance(r, dict)]
        slots = [int(r.get("slot", 0)) for r in (result or []) if isinstance(r, dict)]
        nonzero = [f for f in fees if f > 0]
        sample = nonzero or fees
        p50 = _percentile(sample, 0.50)
        p75 = _percentile(sample, 0.75)
        p90 = _percentile(sample, 0.90)
        return {
            "available": bool(fees),
            "accounts": accts,
            "slots_sampled": len(fees),
            "latest_slot": max(slots) if slots else None,
            "nonzero_share": round(len(nonzero) / len(fees), 3) if fees else None,
            "micro_lamports_per_cu": {
                "min": min(sample) if sample else 0,
                "median": round(p50, 1),
                "p75": round(p75, 1),
                "p90": round(p90, 1),
                "max": max(sample) if sample else 0,
                "mean": round(statistics.fmean(sample), 1) if sample else 0,
            },
        }

    try:
        summary = dict(await cache.get_or_set(key, 10.0, _load))
    except UpstreamError as exc:
        return {"available": False, "error": exc.message, "accounts": accts}

    p75 = summary["micro_lamports_per_cu"]["p75"]
    priority_lamports = p75 * SWAP_COMPUTE_UNITS / 1_000_000
    total_lamports = BASE_FEE_LAMPORTS + priority_lamports
    total_sol = total_lamports / LAMPORTS_PER_SOL
    level = "LOW" if p75 < 10_000 else "ELEVATED" if p75 < 200_000 else "HIGH"
    summary["estimate"] = {
        "compute_units": SWAP_COMPUTE_UNITS,
        "percentile": "p75",
        "priority_fee_lamports": round(priority_lamports),
        "total_fee_lamports": round(total_lamports),
        "total_fee_sol": round(total_sol, 9),
        "total_fee_usd": round(total_sol * sol_price_usd, 6) if sol_price_usd else None,
        "sol_price_usd": sol_price_usd,
        "congestion": level,
    }
    return summary


async def get_mint_decimals(mint: str) -> int | None:
    """Read SPL / Token-2022 mint decimals via ``getTokenSupply`` (cached for an hour)."""

    async def _load() -> int | None:
        result = await rpc_call("getTokenSupply", [mint])
        dec = ((result or {}).get("value") or {}).get("decimals")
        return int(dec) if dec is not None else None

    try:
        return await cache.get_or_set(f"rpc:decimals:{mint}", 3600.0, _load)
    except UpstreamError:
        return None


# --------------------------------------------------------------------------- Jupiter quotes

def _route_labels(route_plan: list | None) -> list[str]:
    labels: list[str] = []
    for step in route_plan or []:
        label = ((step or {}).get("swapInfo") or {}).get("label")
        if label and label not in labels:
            labels.append(label)
    return labels


def _normalise(raw: dict, source: str, url: str) -> dict:
    if "priceImpact" in raw and raw.get("priceImpact") is not None:
        impact_pct = to_float(raw.get("priceImpact"))  # V2: already percentage points
    else:
        frac = to_float(raw.get("priceImpactPct"))     # v1 / v6: decimal fraction
        impact_pct = frac * 100 if frac is not None else None
    if impact_pct is not None:
        impact_pct = abs(impact_pct)
    return {
        "source": source,
        "endpoint": url,
        "in_amount": int(raw.get("inAmount", 0) or 0),
        "out_amount": int(raw.get("outAmount", 0) or 0),
        "other_amount_threshold": int(raw.get("otherAmountThreshold", 0) or 0) or None,
        "slippage_bps": raw.get("slippageBps"),
        "price_impact_pct": impact_pct,
        "route": _route_labels(raw.get("routePlan")),
        "amm_keys": [k for k in dict.fromkeys(((st or {}).get("swapInfo") or {}).get("ammKey") for st in raw.get("routePlan") or []) if k],
        "hops": len(raw.get("routePlan") or []),
        "router": raw.get("router") or ("metis" if "swap/v1" in url or "v6" in url else None),
        "in_usd_value": to_float(raw.get("inUsdValue")),
        "out_usd_value": to_float(raw.get("outUsdValue")),
        "context_slot": raw.get("contextSlot"),
        "request_id": raw.get("requestId"),
        "transaction": raw.get("transaction"),
    }


async def get_quote(
    input_mint: str,
    output_mint: str,
    amount: int,
    slippage_bps: int = 50,
    taker: str | None = None,
) -> dict:
    """Return a normalised Jupiter quote, trying the endpoints listed in the module docstring."""
    s = get_settings()
    key = s.jupiter_api_key.strip()
    common = {
        "inputMint": input_mint,
        "outputMint": output_mint,
        "amount": str(int(amount)),
        "slippageBps": str(int(slippage_bps)),
    }
    attempts: list[tuple[str, str, dict, dict]] = []
    if key:
        v2_params = dict(common)
        if taker:
            v2_params["taker"] = taker
        attempts.append(("jupiter-swap-v2-order", f"{s.jupiter_base_url.rstrip('/')}/swap/v2/order", v2_params, {"x-api-key": key}))
        attempts.append(("jupiter-swap-v1", f"{s.jupiter_base_url.rstrip('/')}/swap/v1/quote", common, {"x-api-key": key}))
    attempts.append(("jupiter-lite-v1", f"{s.jupiter_lite_url.rstrip('/')}/swap/v1/quote", common, {}))
    attempts.append(("jupiter-legacy-v6", s.jupiter_legacy_quote_url, common, {}))

    errors: list[str] = []
    for source, url, params, headers in attempts:
        try:
            raw = await get_json(url, params=params, headers=headers, source=source)
        except UpstreamError as exc:
            errors.append(f"{source}: {exc.message}")
            log.info("Jupiter %s failed: %s", source, exc.message)
            continue
        if isinstance(raw, dict) and raw.get("outAmount") and not raw.get("error"):
            quote = _normalise(raw, source, url)
            quote["fallback_errors"] = errors
            return quote
        errors.append(f"{source}: {(raw or {}).get('error') or (raw or {}).get('errorMessage') or 'no route'}")
    raise UpstreamError("jupiter", "; ".join(errors) or "no Jupiter endpoint answered")


async def quote_usdc_to_asset(identifier: str, usdc_amount: float, slippage_bps: int = 50, taker: str | None = None) -> dict:
    """Quote USDC -> tokenized asset and return amounts in UI units."""
    asset = find_asset(identifier)
    if asset is None:
        raise ValueError(f"Unknown tokenized asset: {identifier!r}")
    if not (usdc_amount > 0):
        raise ValueError("usdc_amount must be positive")
    if usdc_amount > 10_000_000:
        raise ValueError("usdc_amount is capped at 10,000,000 USDC")
    if not (0 < slippage_bps <= 1000):
        raise ValueError("slippage_bps must be between 1 and 1000")

    raw_amount = int(round(usdc_amount * 10**USDC_DECIMALS))
    quote = await get_quote(USDC_MINT, asset.mint, raw_amount, slippage_bps, taker)
    decimals = await get_mint_decimals(asset.mint) or asset.default_decimals
    out_ui = quote["out_amount"] / 10**decimals
    min_ui = (quote["other_amount_threshold"] / 10**decimals) if quote["other_amount_threshold"] else None
    quote.update(
        {
            "side": "buy",
            "asset": asset.ticker,
            "asset_mint": asset.mint,
            "output_mint": asset.mint,
            "input_mint": USDC_MINT,
            "usdc_in": usdc_amount,
            "output_decimals": decimals,
            "tokens_out": out_ui,
            "min_tokens_out": min_ui,
            "effective_price_usd": (usdc_amount / out_ui) if out_ui > 0 else None,
            "worst_case_price_usd": (usdc_amount / min_ui) if min_ui else None,
            "jupiter_ui_url": f"https://jup.ag/swap/{USDC_MINT}-{asset.mint}",
        }
    )
    return quote


MAX_TOKEN_AMOUNT = 1_000_000_000  # sanity cap on token units for sells


async def quote_asset_to_usdc(identifier: str, token_amount: float, slippage_bps: int = 50, taker: str | None = None) -> dict:
    """Quote tokenized asset -> USDC (the sell side) and return amounts in UI units."""
    asset = find_asset(identifier)
    if asset is None:
        raise ValueError(f"Unknown tokenized asset: {identifier!r}")
    if not (token_amount > 0):
        raise ValueError("token_amount must be positive")
    if token_amount > MAX_TOKEN_AMOUNT:
        raise ValueError(f"token_amount is capped at {MAX_TOKEN_AMOUNT:,} tokens")
    if not (0 < slippage_bps <= 1000):
        raise ValueError("slippage_bps must be between 1 and 1000")

    decimals = await get_mint_decimals(asset.mint) or asset.default_decimals
    raw_amount = int(round(token_amount * 10**decimals))
    if raw_amount <= 0:
        raise ValueError(f"token_amount is below the smallest unit of {asset.ticker} ({decimals} decimals)")
    quote = await get_quote(asset.mint, USDC_MINT, raw_amount, slippage_bps, taker)
    usdc_out = quote["out_amount"] / 10**USDC_DECIMALS
    min_usdc = (quote["other_amount_threshold"] / 10**USDC_DECIMALS) if quote["other_amount_threshold"] else None
    quote.update(
        {
            "side": "sell",
            "asset": asset.ticker,
            "asset_mint": asset.mint,
            "input_mint": asset.mint,
            "output_mint": USDC_MINT,
            "tokens_in": token_amount,
            "input_decimals": decimals,
            "usdc_out": usdc_out,
            "min_usdc_out": min_usdc,
            "effective_price_usd": usdc_out / token_amount,
            "worst_case_price_usd": (min_usdc / token_amount) if min_usdc else None,
            "jupiter_ui_url": f"https://jup.ag/swap/{asset.mint}-{USDC_MINT}",
        }
    )
    return quote


# --------------------------------------------------------------------------- unsigned swap transactions

_BASE58 = set("123456789ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz")
MAX_PRIORITY_FEE_LAMPORTS = 1_000_000  # 0.001 SOL cap on the priority fee Jupiter may set


def is_solana_pubkey(value: str | None) -> bool:
    """Cheap shape check for a base58 Solana public key (32 bytes encode to 32-44 chars)."""
    return bool(value) and 32 <= len(value) <= 44 and set(value) <= _BASE58


async def build_swap_transaction(
    identifier: str,
    amount: float,
    user_public_key: str,
    slippage_bps: int = 50,
    max_price_impact_pct: float = 3.0,
    side: str = "buy",
) -> dict:
    """Build an *unsigned* swap transaction for ``user_public_key``.

    ``side="buy"`` swaps ``amount`` USDC into the asset; ``side="sell"`` swaps
    ``amount`` tokens of the asset back into USDC.

    Works without any key: it uses Jupiter's keyless Metis v1 host
    (``lite-api.jup.ag/swap/v1/quote`` + ``/swap/v1/swap``), or ``api.jup.ag``
    when JUPITER_API_KEY is set. The server never sees a private key: the
    wallet signs and sends the returned base64 ``VersionedTransaction`` itself.
    """
    asset = find_asset(identifier)
    if asset is None:
        raise ValueError(f"Unknown tokenized asset: {identifier!r}")
    side = (side or "buy").lower()
    if side not in ("buy", "sell"):
        raise ValueError("side must be 'buy' or 'sell'")
    if not is_solana_pubkey(user_public_key):
        raise ValueError("user_public_key must be a base58 Solana public key")
    if not (0 < slippage_bps <= 1000):
        raise ValueError("slippage_bps must be between 1 and 1000")
    if side == "buy":
        if not (0 < amount <= 1_000_000):
            raise ValueError("usdc_amount must be between 0 and 1,000,000 USDC")
        in_mint, out_mint, in_decimals = USDC_MINT, asset.mint, USDC_DECIMALS
        size_text = f"{amount:,.0f} USDC"
    else:
        if not (0 < amount <= MAX_TOKEN_AMOUNT):
            raise ValueError(f"token_amount must be between 0 and {MAX_TOKEN_AMOUNT:,} tokens")
        in_decimals = await get_mint_decimals(asset.mint) or asset.default_decimals
        in_mint, out_mint = asset.mint, USDC_MINT
        size_text = f"{amount:,.6g} {asset.ticker}"
    raw_amount = int(round(amount * 10**in_decimals))
    if raw_amount <= 0:
        raise ValueError("amount is below the smallest token unit")

    s = get_settings()
    key = s.jupiter_api_key.strip()
    base = (s.jupiter_base_url if key else s.jupiter_lite_url).rstrip("/")
    headers = {"x-api-key": key} if key else {}
    source = "jupiter-swap-v1" if key else "jupiter-lite-v1"

    quote = await get_json(
        f"{base}/swap/v1/quote",
        params={
            "inputMint": in_mint,
            "outputMint": out_mint,
            "amount": str(raw_amount),
            "slippageBps": str(int(slippage_bps)),
        },
        headers=headers,
        source=source,
    )
    if not isinstance(quote, dict) or not quote.get("outAmount") or quote.get("error"):
        raise UpstreamError(source, str((quote or {}).get("error") or "no route"))

    norm = _normalise(quote, source, f"{base}/swap/v1/quote")
    impact = norm["price_impact_pct"]
    if impact is not None and impact > max_price_impact_pct:
        # Risk guard: a thin pool can turn a "discount" into a large loss at size.
        raise ValueError(
            f"Price impact {impact:.2f}% exceeds the {max_price_impact_pct:.1f}% guard for {asset.ticker} at "
            f"{size_text}. Try a smaller size."
        )

    built = await post_json(
        f"{base}/swap/v1/swap",
        {
            "quoteResponse": quote,
            "userPublicKey": user_public_key,
            "wrapAndUnwrapSol": True,
            "dynamicComputeUnitLimit": True,
            "prioritizationFeeLamports": {
                "priorityLevelWithMaxLamports": {"maxLamports": MAX_PRIORITY_FEE_LAMPORTS, "priorityLevel": "high"}
            },
        },
        headers=headers,
        source=f"{source}-swap",
    )
    if not isinstance(built, dict) or not built.get("swapTransaction"):
        raise UpstreamError(f"{source}-swap", str((built or {}).get("error") or "no transaction returned"))

    prio = built.get("prioritizationFeeLamports")
    result = {
        "side": side,
        "asset": asset.ticker,
        "asset_mint": asset.mint,
        "input_mint": in_mint,
        "output_mint": out_mint,
        "user_public_key": user_public_key,
        "slippage_bps": slippage_bps,
        "price_impact_pct": norm["price_impact_pct"],
        "route": norm["route"],
        "price_impact_guard_pct": max_price_impact_pct,
        "transaction": built["swapTransaction"],
        "transaction_encoding": "base64 VersionedTransaction (unsigned)",
        "last_valid_block_height": built.get("lastValidBlockHeight"),
        "compute_unit_limit": built.get("computeUnitLimit"),
        "priority_fee_lamports": prio,
        "network_fee_sol": ((prio or 0) + BASE_FEE_LAMPORTS) / LAMPORTS_PER_SOL,
        "simulation_error": built.get("simulationError"),
        "source": source,
        "network": "solana-mainnet",
    }
    if side == "buy":
        decimals = await get_mint_decimals(asset.mint) or asset.default_decimals
        out_ui = norm["out_amount"] / 10**decimals
        min_ui = (norm["other_amount_threshold"] / 10**decimals) if norm["other_amount_threshold"] else None
        result.update({
            "usdc_in": amount,
            "tokens_out": out_ui,
            "min_tokens_out": min_ui,
            "effective_price_usd": (amount / out_ui) if out_ui > 0 else None,
        })
    else:
        usdc_out = norm["out_amount"] / 10**USDC_DECIMALS
        min_usdc = (norm["other_amount_threshold"] / 10**USDC_DECIMALS) if norm["other_amount_threshold"] else None
        result.update({
            "tokens_in": amount,
            "usdc_out": usdc_out,
            "min_usdc_out": min_usdc,
            "effective_price_usd": usdc_out / amount,
        })
    return result


# --------------------------------------------------------------------------- wallet balances

TOKEN_PROGRAM_ID = "TokenkegQfeZyiNwAJbNbGKPFXCWuBvf9Ss623VQ5DA"
TOKEN_2022_PROGRAM_ID = "TokenzQdBNbLqP5VEhdkAS6EPFLC1PHnBqCXEpPxuEb"  # xStocks are Token-2022 mints


async def get_wallet_balances(owner: str) -> dict:
    """SOL, USDC and tracked xStock / RWA balances of a wallet (read-only, via Solana RPC)."""
    if not is_solana_pubkey(owner):
        raise ValueError("owner must be a base58 Solana public key")

    async def _load() -> dict:
        tracked = {a.mint: a for a in ASSETS}
        cfg = {"encoding": "jsonParsed", "commitment": "confirmed"}
        lamports, spl, t22 = await asyncio.gather(
            rpc_call("getBalance", [owner, {"commitment": "confirmed"}]),
            rpc_call("getTokenAccountsByOwner", [owner, {"programId": TOKEN_PROGRAM_ID}, cfg]),
            rpc_call("getTokenAccountsByOwner", [owner, {"programId": TOKEN_2022_PROGRAM_ID}, cfg]),
        )
        amounts: dict[str, float] = {}
        for res in (spl, t22):
            for acc in (res or {}).get("value") or []:
                info = ((((acc or {}).get("account") or {}).get("data") or {}).get("parsed") or {}).get("info") or {}
                mint = info.get("mint")
                ui = to_float((info.get("tokenAmount") or {}).get("uiAmountString"))
                if mint and ui is not None and (mint == USDC_MINT or mint in tracked):
                    amounts[mint] = amounts.get(mint, 0.0) + ui
        return {
            "owner": owner,
            "sol": ((lamports or {}).get("value") or 0) / LAMPORTS_PER_SOL,
            "usdc": amounts.get(USDC_MINT, 0.0),
            "holdings": [
                {"ticker": a.ticker, "mint": a.mint, "amount": amounts[a.mint]}
                for a in ASSETS
                if amounts.get(a.mint)
            ],
            "explorer_url": f"https://solscan.io/account/{owner}",
        }

    return await cache.get_or_set(f"rpc:wallet:{owner}", 15.0, _load)
