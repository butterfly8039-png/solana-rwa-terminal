# xStocks & RWA Spread Terminal (`rdx-solana-rwa-terminal`)

**Long Tail: A CoinGecko API Hackathon on Solana · Track: Trading & Financial Markets**

An institutional dark-mode terminal that shows Solana traders where tokenized stocks and real-world assets trade **rich or cheap on-chain**. For each asset it compares the live **Solana DEX pool price** (GeckoTerminal) with the **CoinGecko global reference price**, turns the gap into a premium / discount signal, and lets you price an actual **USDC → tokenized stock** entry through **Jupiter**, including slippage and Solana priority fees. The same data is exposed to trading agents through a **remote MCP endpoint**.

![Terminal](docs/screenshots/terminal.png)

**Who it is for:** a Solana trader or treasury desk holding xStocks or USDY who needs to know, before clicking swap, whether the on-chain price is rich or cheap, whether that gap survives fees and slippage at their size, and what the weekend price says about Monday's open.

**What is different.** Premium/discount screens for xStocks already exist. This one is built around the questions a trader asks *after* seeing a premium:
1. **Does it survive execution?** Two live Jupiter quotes per asset at your size, net of pool fees, price impact, the Solana priority fee and a hedge cost (Executable Edge). In our capture, a +0.66% "premium" on MSTRx was −21 bps once traded.
2. **Can I trust the number?** CoinGecko's aggregate price as the reference, at full precision, with a link to the source on every row, and risk flags (thin pool, low volume, stale price, closed market) next to every figure.
3. **What does the weekend price say about Monday?** A next-open forecast with its own 30-session backtest, which says LOW confidence where it hasn't earned trust.
4. **Can I act on it from anywhere?** Wallet signing without an API key, Solana Blinks, alerts, and seven MCP tools for agents.

**Run it in one minute** (no keys needed; see [Setup](#setup) for details):

```bash
git clone https://github.com/butterfly8039-png/solana-rwa-terminal.git && cd solana-rwa-terminal
python -m venv .venv && source .venv/bin/activate && pip install -r requirements.txt
uvicorn api.index:app --port 8000          # open http://localhost:8000
```

### 3-minute demo script

To record it automatically, with a voiceover built from the numbers on screen at recording time, see [scripts/demo](scripts/demo/README.md).

| Time | Show | Say |
|---|---|---|
| 0:00–0:20 | Header clock and session pill | "xStocks trade on Solana 24/7, but Wall Street is open about 30% of the week. A trader sees a premium on-chain and has to decide: is it real, and can I trade it?" |
| 0:20–1:00 | **Executable Edge** tab at $2,500, then $10,000 | "Two live Jupiter quotes per asset, net of pool fees, impact, priority fee and hedge cost. MSTRx's +0.66% premium is −21 bps once you try to sell into it. At a bigger size, fewer edges survive." |
| 1:00–1:25 | **Spread Matrix** tab: risk chips, the CoinGecko links | "Same token on both sides: the Solana pool vs CoinGecko's aggregate price, at full precision, with a source link on every row. SLVx shows +2% but its pool is thin, so it is risk, not opportunity." |
| 1:25–1:45 | **Alerts** tab, enable desktop alerts | "Set a threshold and get a desktop alert. Thin or stale rows are labelled WATCH, so a bad print never looks tradeable." |
| 1:45–2:15 | **Next-Open Predictor**, then **Spread History** | "The weekend price called the direction of the open 81% of the time over 155 sessions, with 48% less error than assuming no gap. SPYx doesn't beat the baseline, so it is rated LOW. History shades closed hours: for NVDAx last week they were not wider." |
| 2:15–2:40 | Simulator + header **CONNECT WALLET** | "Price a real route, then sign it with Phantom, no API key needed. Swaps above 3% price impact are refused." |
| 2:40–3:00 | **API · MCP** tab and the Blink URL | "Agents get all of this through seven MCP tools, and every asset is a Solana Blink." |

The figures above come from the 14 Dec 2026 capture; on the day, say what the screen shows (the automated recorder does this for you).

---

## Features

| Module | What it does |
|---|---|
| **Live US equity market clock** | New York and UTC clocks, NYSE/NASDAQ session status (`US MARKET OPEN (Tight Arbitrage)` / `AFTER-HOURS / WEEKEND (Wide On-Chain Spread Risk)`), countdown to the next open/close, with NYSE holidays and 13:00 early closes for 2025–2027. |
| **Solana priority fee banner** | `getRecentPrioritizationFees` percentiles (median / p75 / p90, µ-lamports per CU), estimated cost of a 300k-CU swap in SOL and USD, and a congestion level. |
| **Tokenized Stocks & RWA Spread Matrix** | Ticker, underlying asset, Solana DEX price, CoinGecko reference price, 24h change, **DEX premium %** (vs CoinGecko), pool liquidity, 24h volume, trade signal badge, and clickable `CoinGecko ↗` / GeckoTerminal pool links on every row. Sortable, filterable by asset class. Pools under $50k depth are flagged `THIN`. |
| **Jupiter swap & slippage simulator** | Pick an asset and a USDC size (`$500`, `$2,500`, …). It returns a live Jupiter route quote, tokens out, minimum out at your slippage, effective fill price, price impact, network fee, and the **net spread after slippage and fees** against CoinGecko. Phantom / Solflare connection is optional. With a Jupiter API key and a connected wallet, the quote comes back as a transaction you can sign. |
| **Premium / discount alerts** | Pick a threshold (±0.25% to ±2%) and a minimum pool depth. The terminal raises a desktop notification when an asset crosses it, and `GET /api/alerts` / the `get_premium_alerts` MCP tool serve bots and agents. Alerts are CRITICAL (beyond 2× threshold), WARNING, or WATCH (beyond threshold but on a HIGH-risk row). |
| **Risk shown next to every number** | Each matrix row carries a risk level and flags: `THIN_LIQUIDITY` (< $50k pool), `LOW_VOLUME` (< $10k in 24h), `STALE_REFERENCE` (CoinGecko price older than 30 min), `UNDERLYING_CLOSED` (NYSE shut, no hedge), `NO_REFERENCE`, `NO_DEX_PRICE`. The simulator repeats them beside the quote and warns above 1% price impact. Every analytics panel lists which costs are included and which are not. |
| **Connect Wallet (header)** | A prominent CONNECT WALLET button in the header opens a Phantom / Solflare picker (with install links when a wallet isn't detected). Once connected it shows the short address with live SOL and USDC balances; its menu lists any xStock / USDY holdings valued at the on-chain price, plus copy, Solscan and disconnect. The wallet reconnects silently on the next visit if you trusted the site. Balances come from Solana RPC through `GET /api/wallet/{address}`. |
| **Sign and send with your wallet, no API key** | After a quote, a connected Phantom or Solflare wallet can **BUILD TX & SIGN**. The server asks Jupiter (`/swap/v1/swap`, keyless) for an unsigned transaction for your address, and your wallet signs and sends it. Swaps with more than 3% price impact are refused. |
| **Solana Actions (Blinks)** | `GET/POST /api/actions/buy/{ticker}` plus `/actions.json`. Any Blink client renders "Buy NVDAx with USDC" with the live DEX premium and risk flags in the description, and returns an unsigned Jupiter transaction for the user's wallet. |
| **Remote MCP endpoint `/mcp`** | Stateless Streamable HTTP MCP server with seven tools (below). |

### Exclusive analytics

These three features go beyond a price screen. Each one is in the UI, the REST API and the MCP server.

**1. Next-Open Predictor (weekend / overnight gap).** Wall Street is shut about 70% of the week, but Solana xStock pools trade 24/7, so on-chain prices absorb weekend and overnight news first. While the market is closed, the predictor forecasts where each token will trade 30 minutes after the next US open (its CoinGecko price at 10:00 ET, when the underlying is trading and the token can be hedged):
* `last_close` is the CoinGecko reference price at the last 16:00 ET close (13:00 on early-close days).
* `predicted_open` is the live on-chain price, corrected by the model's own measured bias.
* `implied_gap_pct` and a HIGH / MEDIUM / LOW confidence are reported alongside.

Every forecast ships with a **walk-forward backtest over the last 30 days of NYSE sessions**. The prediction is the on-chain close of the 08:00–09:00 ET hour, the actual is the CoinGecko reference at 10:00 ET, and the baseline is "no gap" (the previous close). The backtest reports direction hit rate, MAE vs that baseline and weekend-only error. During market hours the panel switches to today's realised call.

On the 14 Dec 2026 capture, the backtest covered 155 sessions across 8 assets. The on-chain price called the open's direction 81% of the time, and its mean absolute error was 1.04% vs 2.00% for "no gap", which is 48% lower. Not every asset beats the baseline: SPYx moves too little overnight (0.77% vs 0.75%), so it is rated LOW. The confidence label exists for cases like this.

**2. Executable Arbitrage Edge.** A displayed spread is not a tradeable one. For every asset the scanner takes two **live Jupiter quotes at the same notional**: buy (USDC → xAsset) and sell (xAsset → USDC). Pool fees and price impact are already inside Jupiter's `outAmount`. It then subtracts the Solana network fee (base + p75 priority fee, in bps of notional) and a user-set hedge cost for the reference leg:
```
gross_edge_bps(BUY)  = (reference − buy_fill)  / reference × 10 000
gross_edge_bps(SELL) = (sell_fill − reference) / reference × 10 000
net_edge_bps         = gross − network_fee_bps − hedge_cost_bps
```
Assets are ranked by net edge with an estimated USD P&L. Status is `ACTIONABLE`, `ACTIONABLE_UNHEDGED_HOURS` (positive, but the underlying market is closed) or `NO_EDGE`.

In the 14 Dec 2026 capture at $2,500 and a 10 bps hedge cost, the matrix showed four premiums. Executable quotes changed the picture:
* MSTRx showed a +0.66% premium, but selling into the pool nets **−21 bps**, so it is `NO_EDGE`.
* SLVx showed a +2.01% premium, but its pool holds about $4.5k, so a $2,500 buy costs **−3,974 bps**. It is `NO_EDGE`.
* SPYx (sell, +66 bps, about +$16.60), QQQx (+28 bps) and NVDAx (+23 bps) were positive. All three were `ACTIONABLE_UNHEDGED_HOURS` because it was pre-market.
* The network fee was 0.014 bps of notional, so on Solana the cost that matters is pool depth, not gas.

**3. Spread History by Market Session.** The scanner aligns GeckoTerminal **hourly pool OHLCV** with CoinGecko **hourly `market_chart`** by hour end and plots the DEX premium for 3, 7, 14 or 30 days. Hours when the US market is closed are shaded, using the same NYSE calendar as everywhere else. Stats quantify the weekend effect: average |spread| while open vs closed, the closed-hours widening multiple (×), and the share of hours outside the ±0.5% band. The chart has a crosshair tooltip. In the NVDAx 7-day window ending 14 Dec 2026, closed hours were *not* wider: 0.23% average |spread| vs 0.27% while open (0.84×). The tool measures the weekend effect rather than assuming it.

### What the premium measures (and what it doesn't)

Both sides of the number are prices of **the same token**:

* **Solana DEX price**: the token's price in its deepest Solana pool, from GeckoTerminal.
* **CoinGecko price**: CoinGecko's aggregate price for that token across every CEX and DEX where it trades.

So `premium = (Solana DEX − CoinGecko) ÷ CoinGecko` tells you whether **the Solana pool is rich or cheap against the token's wider market**. It is **not** the issuer's NAV and **not** the stock's NASDAQ/NYSE quote: there is no free, keyless equity feed we could cite next to every number, and CoinGecko's aggregate is the broadest market price available for the token. During US hours the token is hedgeable and its CoinGecko price tracks the underlying closely; when the market is closed, both sides float, which is why every number carries the session and risk flags.

The API field is still called `nav_spread_pct` for backward compatibility; `dex_premium_pct` carries the same value.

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
git clone https://github.com/butterfly8039-png/solana-rwa-terminal.git
cd solana-rwa-terminal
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
* **Hackathon judges and builders:** the CoinGecko **Analyst** key from the hackathon access form is a Pro-tier key. Put it in `COINGECKO_API_KEY` and leave `COINGECKO_BASE_URL` at its default. The predictor and spread history make about 20 history calls per refresh, so a key avoids the public tier's 429s. `GET /api/health` shows which mode is active.
* **`SOLANA_RPC_URL`**: any mainnet RPC. The public endpoint is rate-limited, so a Helius, Triton or QuickNode URL is recommended for production.
* **`JUPITER_API_KEY`** (optional): a free key from <https://developers.jup.ag/portal> enables Jupiter **Swap V2 `/order`**, wallet-ready transactions and `/api/execute`.

No secrets are committed, in any commit (checked with `git log -p` before every push). `.env` is git-ignored.

### Tests

```bash
pip install pytest && python -m pytest -q
```

The tests run offline and cover the signal thresholds, the NYSE calendar (weekends, holidays, early close), asset lookup, the predictor backtest, hourly alignment, risk flags, alert severity rules, the swap builder's input guards, the Solana Actions endpoints and the MCP JSON-RPC surface.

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
| Hourly on-chain candles for the spread history and the predictor backtest | `GET /onchain/networks/solana/pools/{pool}/ohlcv/hour?token={mint}&limit=…` |
| Hourly reference history for the spread history and the predictor's close/open anchors | `GET /coins/{id}/market_chart?vs_currency=usd&days=…` |

* **Category ids.** The brief named `tokenized-stock` and `real-world-assets-rwa`. CoinGecko's own tokenized-stock guide uses **`xstocks-ecosystem`**, which is the only category that also contains SPYx, QQQx, GLDx and SLVx. All three were checked live on 14 Dec 2026 and the app scans all three.
* **Joining the two datasets.** Each GeckoTerminal token carries `coingecko_coin_id`. The app joins the on-chain row to the CoinGecko market row on that id and falls back to the symbol, so the reference price is always the same CoinGecko coin that GeckoTerminal links to the mint.
* **Full precision.** `/coins/markets` and `/simple/price` are called with `precision=full`. Without it, CoinGecko rounds to 2 decimals: USDY came back as $1.16 instead of $1.1563, which showed a false −0.46% spread on an asset that was actually within 0.14% of fair value.
* **Attribution.** Every table and chart in the UI carries a "Data by CoinGecko API" line linking to coingecko.com/en/api, placed directly under the data as CoinGecko's attribution guide asks. Every matrix row and every MCP result also includes `sources.coingecko` (`https://www.coingecko.com/en/coins/{id}`), `sources.geckoterminal_pool`, `sources.geckoterminal_token`, the exact API URLs and a Solscan link. GeckoTerminal and Jupiter are credited next to the data they supply.
* **Speed.** The backtest and history are computed once and shared: responses carry `Cache-Control: s-maxage` headers so Vercel's CDN serves one result to every visitor, the server refreshes stale results in the background instead of making a visitor wait, and it warms the predictor at start-up. The UI loads each tab on first view and prefetches the predictor, and shows when the forecast was computed.
* **Rate limits.** Live data is cached for 60 s (`CACHE_TTL_SECONDS`) and history for 15 min, behind per-key locks, and history requests are throttled to 3 at a time. The last good value is served for up to 10 min if CoinGecko answers 429. The predictor makes about 20 history calls per refresh, which the public tier rate-limits. With a **Demo or Pro key it runs cleanly**. Without one, an asset whose CoinGecko history is rate-limited falls back to on-chain anchors and says so.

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
* **Wallets and transactions.** Phantom and Solflare connect through their injected providers. **BUILD TX & SIGN** calls `POST /api/swap-transaction`, which gets a fresh quote and an unsigned `VersionedTransaction` from Jupiter's keyless `lite-api.jup.ag/swap/v1/swap` (or `api.jup.ag` with a key) with a dynamic compute-unit limit and a priority fee capped at 0.001 SOL. The wallet then signs and sends it with `signAndSendTransaction`. The server never sees a private key. Jupiter's simulation error, if any, stops the flow before the wallet opens.
* **Solana Actions / Blinks.** `/actions.json` maps `/api/actions/**`. `GET /api/actions/buy/{ticker}` returns the action metadata (with live spread and risk), and `POST` with `{"account": "<wallet>"}` returns `{"type": "transaction", "transaction": "<base64>"}`. Responses carry the Actions CORS headers plus `X-Action-Version` and `X-Blockchain-Ids` (mainnet). Try it on a deployment at `https://dial.to/?action=solana-action:https://<your-deployment>/api/actions/buy/NVDAx`.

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
| `predict_market_open` | none | Per asset: last close, live on-chain price, predicted open, implied gap, confidence, 30-day backtest |
| `get_arbitrage_edges` | optional `usdc_amount` (default 2500), `hedge_cost_bps` (default 10) | Ranked opportunities: direction, gross/net edge bps, USD P&L, status, both legs' fills |
| `get_spread_history` | `asset`, optional `days` (1–30) | Hourly spread points tagged open/closed + widening stats |
| `get_premium_alerts` | optional `threshold_pct` (default 0.5), `min_liquidity_usd` | Assets beyond the threshold, ranked by severity, each with risk level and flags |
| `build_swap_transaction` | `asset`, `usdc_amount`, `user_public_key`, optional `slippage_bps` | Unsigned base64 Jupiter transaction for that wallet, plus tokens out, minimum out, impact, priority fee and simulation result. Nothing is signed or sent |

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
| `GET /api/predictor` | Next-open forecast + backtest for every asset |
| `GET /api/arbitrage?usdc=2500&hedge_cost_bps=10` | Executable edge ranking |
| `GET /api/history/{ticker}?days=7` | Hourly spread history by session |
| `GET /api/assets` · `GET /api/assets/{ticker}/pools` | Universe and per-asset pools |
| `GET /api/alerts?threshold_pct=0.5&min_liquidity_usd=0` | Premium / discount alerts with severity and risk flags |
| `GET /api/wallet/{address}` | SOL, USDC and tracked xStock / RWA balances (read-only, Solana RPC) |
| `POST /api/swap-transaction` `{asset, usdc, user_public_key, slippage_bps}` | Unsigned Jupiter swap transaction for a wallet (keyless) |
| `GET /actions.json` · `GET`/`POST /api/actions/buy/{ticker}?amount=` | Solana Actions (Blinks) |
| `POST /api/execute` | Relays a wallet-signed Swap V2 order to Jupiter (needs `JUPITER_API_KEY`) |
| `GET /api/health` | Mode and key presence (never the key itself) |

## Screenshots

| | |
|---|---|
| Terminal: clock, fee banner, spread matrix | ![Terminal](docs/screenshots/terminal.png) |
| Jupiter simulator: 2,500 USDC → NVDAx | ![Simulator](docs/screenshots/simulator.png) |
| Next-Open Predictor with 30-day backtest | ![Predictor](docs/screenshots/predictor.png) |
| Executable arbitrage edge at $2,500 | ![Arbitrage](docs/screenshots/arbitrage.png) |
| NVDAx 7-day spread history, closed hours shaded | ![History](docs/screenshots/history.png) |
| Premium / discount alerts with risk flags | ![Alerts](docs/screenshots/alerts.png) |
| MCP: `tools/call get_tokenized_stock_spreads` | ![MCP](docs/screenshots/mcp.png) |

The screenshots show real CoinGecko, GeckoTerminal, Jupiter (lite-api) and Solana RPC responses captured on 14 Dec 2026 at 14:26 UTC (09:26 ET, pre-market on a Monday in New York). CoinGecko's public tier rate-limited the COINx hourly history during the capture, so COINx shows no backtest sessions in the predictor screenshot. With a Demo or Pro key this does not happen.

**How the numbers were produced.** The cloud machine this was built on cannot reach the data APIs, so the responses were fetched live from a browser at the time above, saved, and replayed through the unmodified app to render these screenshots and the figures quoted in this README. Nothing in them is synthetic. Run the app yourself and every number will be recomputed from live data.

## Project structure

```
api/index.py                    Vercel ASGI entry point
rwa_terminal/app.py             FastAPI routes (UI, REST, /mcp)
rwa_terminal/coingecko_rwa.py   CoinGecko Pro/Demo/public + GeckoTerminal client
rwa_terminal/jupiter_quote.py   Jupiter quote cascade + Solana RPC (priority fees, decimals)
rwa_terminal/spread_engine.py   DEX premium, trade signal, NYSE session, matrix + simulation
rwa_terminal/predictor.py       Next-open predictor + walk-forward backtest
rwa_terminal/arbitrage.py       Executable edge scanner (two-sided Jupiter quotes)
rwa_terminal/history.py         Hourly OHLCV / market_chart alignment, spread history
rwa_terminal/alerts.py          Premium / discount alert rules and severity
rwa_terminal/solana_actions.py  Solana Actions (Blinks) for "Buy <xStock> with USDC"
rwa_terminal/mcp_server.py      Stateless Streamable HTTP MCP server
rwa_terminal/config.py          Settings + verified asset universe
rwa_terminal/http_utils.py      Pooled httpx client, TTL cache with stale fallback
rwa_terminal/static/index.html  Terminal UI (vanilla JS, no build step)
scripts/demo/record_demo.py     Playwright + edge-tts + ffmpeg demo-video recorder
tests/                          Offline unit tests
```

## What Was Built (1–15 December 2026)

This is a **brand-new, standalone project written from scratch during the hackathon window**. It shares no code with any earlier project. Built in this period:

* The CoinGecko + GeckoTerminal RWA client with Pro / Demo / public modes, category merging, coin-id joining and per-row attribution.
* The Jupiter quote cascade, updated for Jupiter's 2026 Swap V2 / lite-api endpoints, plus Solana RPC priority-fee and decimals helpers.
* The deterministic spread engine: DEX premium, ±0.5% signal bands, and the NYSE session classifier with the holiday and early-close calendar.
* Three exclusive analytics: the next-open predictor with its walk-forward backtest, the executable arbitrage edge scanner, and the session-shaded spread history.
* Premium / discount alerts (desktop notifications, REST and MCP), per-row risk flags, and cost assumptions printed beside every analytics result.
* Keyless wallet execution (unsigned Jupiter transaction, signed and sent by Phantom or Solflare) with a 3% price-impact guard, and Solana Actions (Blinks).
* The stateless remote MCP server with seven tools.
* The single-file institutional terminal UI: live clocks, fee banner, sortable matrix, simulator, optional Phantom/Solflare signing.
* Vercel deployment config, offline tests and this README.

## Disclaimer

This software is for research and education. Signals are mechanical spread classifications, not investment advice. Tokenized stocks are issuer-backed instruments that carry issuer, custody and jurisdiction restrictions (for example, xStocks are not offered to US persons). Always verify prices at the linked CoinGecko and GeckoTerminal sources before trading.

## License

MIT. See [LICENSE](LICENSE).

Price data provided by [CoinGecko](https://www.coingecko.com) and [GeckoTerminal](https://www.geckoterminal.com).
