# xStocks & RWA Spread Terminal (`rdx-solana-rwa-terminal`)

**Long Tail: A CoinGecko API Hackathon on Solana · Track: Trading & Financial Markets**

An institutional dark-mode terminal that shows Solana traders where tokenized stocks and real-world assets trade **rich or cheap on-chain**. For each asset it compares the live **Solana DEX pool price** (GeckoTerminal) with the **CoinGecko global reference price**, turns the gap into a NAV spread signal, and lets you price an actual **USDC → tokenized stock** entry through **Jupiter**, including slippage and Solana priority fees. The same data is exposed to trading agents through a **remote MCP endpoint**.

![Terminal](docs/screenshots/terminal.png)

---

## Features

| Module | What it does |
|---|---|
| **Live US equity market clock** | New York and UTC clocks, NYSE/NASDAQ session status (`US MARKET OPEN (Tight Arbitrage)` / `AFTER-HOURS / WEEKEND (Wide On-Chain Spread Risk)`), countdown to the next open/close, with NYSE holidays and 13:00 early closes for 2025–2027. |
| **Solana priority fee banner** | `getRecentPrioritizationFees` percentiles (median / p75 / p90, µ-lamports per CU), estimated cost of a 300k-CU swap in SOL and USD, and a congestion level. |
| **Tokenized Stocks & RWA Spread Matrix** | Ticker, underlying asset, Solana DEX price, CoinGecko reference price, 24h change, **NAV spread %**, pool liquidity, 24h volume, trade signal badge, and clickable `CoinGecko ↗` / GeckoTerminal pool links on every row. Sortable, filterable by asset class. Pools under $50k depth are flagged `THIN`. |
| **Jupiter swap & slippage simulator** | Pick an asset and a USDC size (`$500`, `$2,500`, …). It returns a live Jupiter route quote, tokens out, minimum out at your slippage, effective fill price, price impact, network fee, and the **net spread after slippage and fees** against CoinGecko. Phantom / Solflare connection is optional. With a Jupiter API key and a connected wallet, the quote comes back as a transaction you can sign. |
| **Remote MCP endpoint `/mcp`** | Stateless Streamable HTTP MCP server with `get_tokenized_stock_spreads()` and `simulate_rwa_swap(output_mint, usdc_amount)`. |

### Signals (deterministic)

```
nav_spread_pct = (solana_dex_price − coingecko_reference_price) / coingecko_reference_price × 100

trade_signal  = DISCOUNT_BUY        if nav_spread_pct <= −0.5%
              = FAIR_VALUE          if −0.5% < nav_spread_pct < +0.5%
              = PREMIUM_OVERPRICED  if nav_spread_pct >= +0.5%
```

The simulator applies the same classification to the **all-in fill price**, `(USDC in + network fee) / tokens out`, so you can see whether a discount survives execution.

### Asset universe (verified Solana mints)

| Ticker | Underlying | Class | Solana mint |
|---|---|---|---|
| NVDAx | NVIDIA | Equity | `Xsc9qvGR1efVDFGLrVsmkzv3qi45LTBjeUKSPmx9qEh` |
| AAPLx | Apple | Equity | `XsbEhLAtcf6HdfpFZ5xEMdqW8nfAvcsP5bdudRLJzJp` |
| TSLAx | Tesla | Equity | `XsDoVfqeBukxuZHWhdvWHBhgEHjGNst4MLodqsJHzoB` |
| COINx | Coinbase | Equity | `Xs7ZdzSHLU9ftNJsii5fCeJhoRWSC32SQGzGQtePxNu` |
| MSTRx | Strategy | Equity | `XsP7xzNPvEHS1m6qfanPUGjNmdnmsLKEoNAnHjdxxyZ` |
| SPYx | SPDR S&P 500 ETF | ETF | `XsoCS1TfEyfFhfvj8EtZ528L3CaKBDBRqRapnBbDF2W` |
| QQQx | Invesco QQQ | ETF | `Xs8S1uUs1zvS2p7iwtsG3b6fkhpvmwz4GYU3gWAmWHZ` |
| GLDx | SPDR Gold Shares | Commodity | `Xsv9hRk1z5ystj9MhnA7Lq4vjSsLwzL2nxrwmwtD3re` |
| SLVx | iShares Silver Trust | Commodity | `XsxAd6okt8y1RRK6gNg7iJaqiWNiq5Md5EDf3ZrF2dm` |
| USDY | Ondo US Dollar Yield (T-bills) | Treasury | `A1KLoBrKBde8Ty9qtNQUtq3C2ortoC3u7twggz7sEto6` |

Mints were cross-checked against the xStocks rows of the public `bitquery/tokenized-stocks-api` registry, CoinGecko's tokenized-stock guide and Phantom's token page, and confirmed live on GeckoTerminal, which links each one to its CoinGecko coin id (`nvidia-xstock`, `ondo-us-dollar-yield`, …). Adding an asset is one line in `rwa_terminal/config.py`.

---

## Setup

Requires Python 3.10+.

```bash
git clone https://github.com/<your-user>/rdx-solana-rwa-terminal.git
cd rdx-solana-rwa-terminal
python -m venv .venv && source .venv/bin/activate      # Windows: .venv\Scripts\activate
pip install -r requirements.txt
cp .env.example .env                                   # optional, works with no keys
uvicorn api.index:app --reload --port 8000
```

Open <http://localhost:8000>. API docs are at `/docs`.

### `.env.example`

```ini
COINGECKO_API_KEY=
COINGECKO_BASE_URL=https://pro-api.coingecko.com/api/v3
SOLANA_RPC_URL=https://api.mainnet-beta.solana.com
JUPITER_API_KEY=
```

* **`COINGECKO_API_KEY`**: leave empty to use the free public CoinGecko API plus the public GeckoTerminal API. Put a **Pro/Analyst** key here to use `pro-api.coingecko.com` with the `x-cg-pro-api-key` header for both reference and on-chain data. For a **Demo** key, also set `COINGECKO_BASE_URL=https://api.coingecko.com/api/v3`; the app then sends `x-cg-demo-api-key`. If a keyed call fails, it is retried once on the public hosts.
* **`SOLANA_RPC_URL`**: any mainnet RPC. The public endpoint is rate-limited, so a Helius, Triton or QuickNode URL is recommended for production.
* **`JUPITER_API_KEY`** (optional): a free key from <https://developers.jup.ag/portal> enables Jupiter **Swap V2 `/order`**, wallet-ready transactions and `/api/execute`.

No secrets are committed. `.env` is git-ignored.

### Tests

```bash
pip install pytest && python -m pytest -q
```

The tests run offline and cover the signal thresholds, the NYSE calendar (weekends, holidays, early close), asset lookup and the MCP JSON-RPC surface.

### Deploy to Vercel

```bash
npm i -g vercel
vercel --prod            # add COINGECKO_API_KEY / SOLANA_RPC_URL / JUPITER_API_KEY in Project → Settings → Environment Variables
```

`vercel.json` routes every path to the ASGI app in `api/index.py` and bundles `rwa_terminal/**`, including the static UI, with the function.

---

## How CoinGecko API is used

| Purpose | Endpoint (Pro path · public fallback) |
|---|---|
| Reference prices, market cap, 24h change for tokenized stocks & RWAs | `GET /coins/markets?vs_currency=usd&category=xstocks-ecosystem`, `…&category=tokenized-stock`, `…&category=real-world-assets-rwa` |
| Reference price for any asset whose coin is outside those categories, and the SOL/USD rate for fee conversion | `GET /simple/price?ids=…&vs_currencies=usd` |
| On-chain Solana DEX price, 24h volume, total pool reserve (liquidity depth), decimals and the linked CoinGecko coin id for all 10 mints in one call | `GET /onchain/networks/solana/tokens/multi/{addresses}?include=top_pools` (Pro) · `api.geckoterminal.com/api/v2/networks/solana/tokens/multi/{addresses}` (public) |
| Every DEX pool for one asset (`/api/assets/{ticker}/pools`) | `GET /onchain/networks/solana/tokens/{mint}/pools` |

* **Category ids.** The brief named `tokenized-stock` and `real-world-assets-rwa`. CoinGecko's own tokenized-stock guide uses **`xstocks-ecosystem`**, which is the only category that also contains SPYx, QQQx, GLDx and SLVx. All three were checked live on 14 Dec 2026 and the app scans all three.
* **Joining the two datasets.** Each GeckoTerminal token carries `coingecko_coin_id`. The app joins the on-chain row to the CoinGecko market row on that id and falls back to the symbol, so the reference price is always the same CoinGecko coin that GeckoTerminal links to the mint.
* **Attribution.** Every matrix row and every MCP result includes `sources.coingecko` (`https://www.coingecko.com/en/coins/{id}`), `sources.geckoterminal_pool`, `sources.geckoterminal_token`, the exact API URLs and a Solscan link. The UI footer credits CoinGecko and GeckoTerminal.
* **Rate limits.** Responses are cached for 60 s (`CACHE_TTL_SECONDS`) behind per-key locks, and the last good value is served for up to 10 min if CoinGecko answers 429.

## How Solana is used

* **Solana DEX liquidity is the subject.** Prices, depth and volume come from Raydium CLMM, Orca, Meteora and other Solana pools, via GeckoTerminal.
* **Jupiter (Solana's swap aggregator)** prices real USDC → xStock routes. Jupiter retired the original `quote-api.jup.ag/v6` host, so `rwa_terminal/jupiter_quote.py` tries the following in order and reports which one answered:
  1. `https://api.jup.ag/swap/v2/order` (Swap V2, with `JUPITER_API_KEY`; returns a signable transaction when a wallet is connected)
  2. `https://api.jup.ag/swap/v1/quote` (with key)
  3. `https://lite-api.jup.ag/swap/v1/quote` (keyless, the default)
  4. `https://quote-api.jup.ag/v6/quote` (legacy URL from the brief, kept as the last fallback)
* **Solana JSON-RPC**:
  * `getRecentPrioritizationFees`. For the banner the scope is the USDC mint plus the Jupiter v6 program. For a simulated swap the scope is the **AMM pool accounts on that exact Jupiter route**, i.e. the accounts the trade would contend for. Percentiles are taken over fee-paying slots.
  * `getTokenSupply` reads each mint's decimals, so Token-2022 xStocks (8 decimals) and USDY (6) convert correctly.
* **Wallets.** Phantom and Solflare connect through their injected providers. Signing happens only in the wallet, and the server never sees a key.

## Remote MCP endpoint

`POST /mcp`: stateless Streamable HTTP (JSON-RPC 2.0, `application/json` responses). It supports `initialize`, `ping`, `tools/list` and `tools/call` (protocol versions 2024-11-05 through 2025-11-25).

```bash
curl -s -X POST http://localhost:8000/mcp \
  -H 'Content-Type: application/json' -H 'Accept: application/json, text/event-stream' \
  -d '{"jsonrpc":"2.0","id":1,"method":"tools/call","params":{"name":"simulate_rwa_swap","arguments":{"output_mint":"NVDAx","usdc_amount":2500}}}'
```

| Tool | Arguments | Returns |
|---|---|---|
| `get_tokenized_stock_spreads` | none | Market session, summary, and one row per asset: prices, `nav_spread_pct`, `trade_signal`, liquidity, volume, sources |
| `simulate_rwa_swap` | `output_mint` (mint or ticker), `usdc_amount`, optional `slippage_bps` | Jupiter route, tokens out, price impact, effective / worst-case / all-in spreads, priority fees |

Client configuration, for example in Claude Desktop, Cursor or any MCP client that supports remote HTTP servers:

```json
{ "mcpServers": { "rwa-terminal": { "type": "http", "url": "https://<your-deployment>/mcp" } } }
```

## REST API

| Route | Description |
|---|---|
| `GET /api/spreads` | Full spread matrix (the UI's data source) |
| `GET /api/simulate?asset=NVDAx&usdc=2500&slippage_bps=50[&taker=<wallet>]` | Swap simulation |
| `GET /api/priority-fees` | Fee percentiles + swap cost estimate |
| `GET /api/market-session` | NYSE session status |
| `GET /api/assets` · `GET /api/assets/{ticker}/pools` | Universe and per-asset pools |
| `POST /api/execute` | Relays a wallet-signed Swap V2 order to Jupiter (needs `JUPITER_API_KEY`) |
| `GET /api/health` | Mode and key presence (never the key itself) |

## Screenshots

| | |
|---|---|
| Terminal: clock, fee banner, spread matrix | ![Terminal](docs/screenshots/terminal.png) |
| Jupiter simulator: 2,500 USDC → NVDAx | ![Simulator](docs/screenshots/simulator.png) |
| MCP: `tools/call get_tokenized_stock_spreads` | ![MCP](docs/screenshots/mcp.png) |

The screenshots show real CoinGecko, GeckoTerminal, Jupiter (lite-api) and Solana RPC responses captured on 14 Dec 2026 at 12:59 UTC, which was pre-market on a Monday in New York.

## Project structure

```
api/index.py                    Vercel ASGI entry point
rwa_terminal/app.py             FastAPI routes (UI, REST, /mcp)
rwa_terminal/coingecko_rwa.py   CoinGecko Pro/Demo/public + GeckoTerminal client
rwa_terminal/jupiter_quote.py   Jupiter quote cascade + Solana RPC (priority fees, decimals)
rwa_terminal/spread_engine.py   NAV spread, trade signal, NYSE session, matrix + simulation
rwa_terminal/mcp_server.py      Stateless Streamable HTTP MCP server
rwa_terminal/config.py          Settings + verified asset universe
rwa_terminal/http_utils.py      Pooled httpx client, TTL cache with stale fallback
rwa_terminal/static/index.html  Terminal UI (vanilla JS, no build step)
tests/                          Offline unit tests
```

## What Was Built (1–15 December 2026)

This is a **brand-new, standalone project written from scratch during the hackathon window**. It shares no code with any earlier project. Built in this period:

* The CoinGecko + GeckoTerminal RWA client with Pro / Demo / public modes, category merging, coin-id joining and per-row attribution.
* The Jupiter quote cascade, updated for Jupiter's 2026 Swap V2 / lite-api endpoints, plus Solana RPC priority-fee and decimals helpers.
* The deterministic spread engine: NAV spread, ±0.5% signal bands, and the NYSE session classifier with the holiday and early-close calendar.
* The stateless remote MCP server with two tools.
* The single-file institutional terminal UI: live clocks, fee banner, sortable matrix, simulator, optional Phantom/Solflare signing.
* Vercel deployment config, offline tests and this README.

## Disclaimer

This software is for research and education. Signals are mechanical spread classifications, not investment advice. Tokenized stocks are issuer-backed instruments that carry issuer, custody and jurisdiction restrictions (for example, xStocks are not offered to US persons). Always verify prices at the linked CoinGecko and GeckoTerminal sources before trading.

## License

MIT. See [LICENSE](LICENSE).

Price data provided by [CoinGecko](https://www.coingecko.com) and [GeckoTerminal](https://www.geckoterminal.com).
