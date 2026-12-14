"""Runtime configuration and the verified Solana tokenized-asset universe.

Every mint address below was checked against the public xStocks / Ondo token
registries before being added (see README, "Asset universe"). No mint is
invented: if an asset is not listed here, the terminal does not show it.
"""

from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Environment-driven settings. Every value has a safe, key-less default."""

    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    # CoinGecko. With a Pro/Analyst key the pro-api host is used; with a Demo key
    # (or no key) the public host + GeckoTerminal are used instead.
    coingecko_api_key: str = ""
    coingecko_base_url: str = "https://pro-api.coingecko.com/api/v3"
    coingecko_public_url: str = "https://api.coingecko.com/api/v3"
    geckoterminal_url: str = "https://api.geckoterminal.com/api/v2"

    # Solana JSON-RPC used for priority fees and mint decimals.
    solana_rpc_url: str = "https://api.mainnet-beta.solana.com"

    # Jupiter. api.jup.ag requires a (free) key from developers.jup.ag/portal;
    # without one the keyless lite-api host and then the legacy v6 host are tried.
    jupiter_api_key: str = ""
    jupiter_base_url: str = "https://api.jup.ag"
    jupiter_lite_url: str = "https://lite-api.jup.ag"
    jupiter_legacy_quote_url: str = "https://quote-api.jup.ag/v6/quote"

    # Behaviour
    http_timeout_seconds: float = 8.0
    cache_ttl_seconds: float = 60.0
    signal_threshold_pct: float = 0.5


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()


USDC_MINT = "EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v"
USDC_DECIMALS = 6
SOL_MINT = "So11111111111111111111111111111111111111112"
SOLANA_COINGECKO_ID = "solana"


@dataclass(frozen=True)
class Asset:
    ticker: str          # on-chain symbol, e.g. NVDAx
    underlying: str      # real-world reference instrument
    underlying_symbol: str
    asset_class: str     # Equity / ETF / Commodity / Treasury
    issuer: str
    mint: str            # verified Solana mint
    default_decimals: int  # used only if RPC + GeckoTerminal are unreachable


# Verified Solana mints. Sources: bitquery/tokenized-stocks-api tokens.csv
# (xStocks rows, network=Solana), CoinGecko's tokenized-stock guide (TSLAx,
# NVDAx) and Phantom/Solflare token pages (USDY).
ASSETS: tuple[Asset, ...] = (
    Asset("NVDAx", "NVIDIA Corp.", "NVDA", "Equity", "xStocks (Backed)", "Xsc9qvGR1efVDFGLrVsmkzv3qi45LTBjeUKSPmx9qEh", 8),
    Asset("AAPLx", "Apple Inc.", "AAPL", "Equity", "xStocks (Backed)", "XsbEhLAtcf6HdfpFZ5xEMdqW8nfAvcsP5bdudRLJzJp", 8),
    Asset("TSLAx", "Tesla Inc.", "TSLA", "Equity", "xStocks (Backed)", "XsDoVfqeBukxuZHWhdvWHBhgEHjGNst4MLodqsJHzoB", 8),
    Asset("COINx", "Coinbase Global", "COIN", "Equity", "xStocks (Backed)", "Xs7ZdzSHLU9ftNJsii5fCeJhoRWSC32SQGzGQtePxNu", 8),
    Asset("MSTRx", "Strategy Inc.", "MSTR", "Equity", "xStocks (Backed)", "XsP7xzNPvEHS1m6qfanPUGjNmdnmsLKEoNAnHjdxxyZ", 8),
    Asset("SPYx", "SPDR S&P 500 ETF", "SPY", "ETF", "xStocks (Backed)", "XsoCS1TfEyfFhfvj8EtZ528L3CaKBDBRqRapnBbDF2W", 8),
    Asset("QQQx", "Invesco QQQ ETF", "QQQ", "ETF", "xStocks (Backed)", "Xs8S1uUs1zvS2p7iwtsG3b6fkhpvmwz4GYU3gWAmWHZ", 8),
    Asset("GLDx", "SPDR Gold Shares", "GLD", "Commodity", "xStocks (Backed)", "Xsv9hRk1z5ystj9MhnA7Lq4vjSsLwzL2nxrwmwtD3re", 8),
    Asset("SLVx", "iShares Silver Trust", "SLV", "Commodity", "xStocks (Backed)", "XsxAd6okt8y1RRK6gNg7iJaqiWNiq5Md5EDf3ZrF2dm", 8),
    Asset("USDY", "Ondo US Dollar Yield (T-Bills)", "USDY", "Treasury", "Ondo Finance", "A1KLoBrKBde8Ty9qtNQUtq3C2ortoC3u7twggz7sEto6", 6),
)

ASSETS_BY_TICKER = {a.ticker.upper(): a for a in ASSETS}
ASSETS_BY_MINT = {a.mint: a for a in ASSETS}

# CoinGecko categories scanned for reference prices (verified live on 14 Dec 2026):
# "xstocks-ecosystem" covers every xStock incl. GLDx/SLVx/SPYx/QQQx,
# "tokenized-stock" is the broader equity category named in the brief, and
# "real-world-assets-rwa" adds treasuries such as Ondo USDY. Assets missing from
# all three are priced via /simple/price using GeckoTerminal's coingecko_coin_id.
COINGECKO_CATEGORIES: tuple[str, ...] = (
    "xstocks-ecosystem",
    "tokenized-stock",
    "real-world-assets-rwa",
)


def find_asset(identifier: str) -> Asset | None:
    """Resolve a ticker (NVDAx / nvda) or mint to an Asset."""
    if not identifier:
        return None
    ident = identifier.strip()
    if ident in ASSETS_BY_MINT:
        return ASSETS_BY_MINT[ident]
    up = ident.upper()
    if up in ASSETS_BY_TICKER:
        return ASSETS_BY_TICKER[up]
    for a in ASSETS:
        if a.underlying_symbol.upper() == up:
            return a
    return None
