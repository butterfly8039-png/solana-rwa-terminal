# xStocks & RWA Spread Terminal

**Long Tail: A CoinGecko API Hackathon on Solana · Track: Trading & Financial Markets**

Is a tokenized stock on Solana rich or cheap right now, does that gap survive a real swap at my size, and what is the risk? This terminal answers those three questions for **66 Solana tokenized stocks and RWAs**, using CoinGecko data for every price and Jupiter quotes for every trade.

**▶ Demo video:[https://youtu.be/LMG3qcSja8U)](https://youtu.be/LMG3qcSja8U) · **Live app:(https://solana-rwa-terminal.vercel.app/#edge) · **Deploy your own:** [![Deploy with Vercel](https://vercel.com/button)](https://vercel.com/new/clone?repository-url=https://github.com/butterfly8039-png/solana-rwa-terminal) · **Run locally:** [one minute, no keys](#quickstart-for-judges-1-minute-no-keys)

![Terminal](docs/screenshots/terminal.png)

**Contents:** [Quickstart](#quickstart-for-judges-1-minute-no-keys) · [5-minute walkthrough](#5-minute-walkthrough-for-judges) · [Judging criteria](#how-this-meets-the-judging-criteria) · [Are the numbers right? Is the risk handled?](#track-lens-are-the-numbers-right-and-is-the-risk-handled) · [Eligibility](#eligibility-checklist) · [3-minute demo](#3-minute-demo-story) · [AI agents (MCP)](#add-to-your-ai-agent) · [Features](#features) · [CoinGecko usage](#how-coingecko-api-is-used) · [Solana usage](#how-solana-is-used) · [API reference](#api-reference) · [Limitations](#known-limitations)

---

## The problem, and who has it

xStocks, Backpack Securities stocks, Ondo tokens and tokenized gold trade on Solana 24/7. Wall Street is open only about 30% of the week. In between, Solana pool prices drift away from each token's wider market, and a trader cannot tell a real opportunity from a thin pool or a stale price.

**The user:** a Solana trader, market maker or treasury desk that holds or trades tokenized stocks, gold or T-bill tokens. Before clicking swap, they need to know:

1. **Is the Solana price rich or cheap?** It compares the Solana DEX pool price with CoinGecko's aggregate price for the same token, for all 66 assets.
2. **Does the gap survive execution at my size?** It takes two live Jupiter quotes per asset, net of pool fees, price impact, the Solana priority fee and a hedge cost. On 14 Dec, a +0.66% "premium" on MSTRx was **−21 bps** once traded.
3. **Can I trust the number, and what is the risk?** Every figure carries its CoinGecko source link and risk flags: thin pool, low volume, stale price, closed US market, or a suspicious price mismatch.
4. **What does the weekend say about Monday's open?** A next-open forecast with its own 30-session backtest, which says LOW confidence where it hasn't earned trust.

Then they can act: sign the Jupiter swap in Phantom or Solflare (no API key), share a Solana Blink, set a desktop alert, or let an AI agent do all of it through eight MCP tools.

---

## Quickstart for judges (1 minute, no keys)

Requires Python 3.10+ and an internet connection. No API key, no wallet and no sign-up are needed.

```bash
git clone https://github.com/butterfly8039-png/solana-rwa-terminal.git
cd solana-rwa-terminal
python -m venv .venv
source .venv/bin/activate                 # Windows: .venv\Scripts\activate
pip install -r requirements.txt
uvicorn api.index:app --port 8000
```

Open **<http://localhost:8000>**. Within a few seconds you should see:

* the New York clock and the US session status (open, pre-market, after-hours or weekend);
* the Solana priority-fee banner;
* the **Executable Edge** tab ranking the 15 deepest assets by net edge after real Jupiter quotes.

**Optional, recommended for judges.** Put your CoinGecko **Analyst** key (from the hackathon access form) in `.env` as `COINGECKO_API_KEY=...`. The predictor and history tabs make about 24 history calls per refresh, and the free public tier answers some of them with 429. With a key they all load. `GET /api/health` shows which mode is active, never the key itself.

```bash
cp .env.example .env        # then edit COINGECKO_API_KEY
pip install pytest && python -m pytest -q     # 21 offline tests
```

If a data source is unreachable, the app still serves every page. It shows which source failed in the footer instead of a number it does not have.

## 5-minute walkthrough for judges

| Step | Click | What to check |
|---|---|---|
| 1 | **Executable Edge** (default tab) | Two Jupiter quotes per asset at $2,500. Switch the size to $10,000 and watch edges disappear: size changes the answer. Status is `ACTIONABLE_UNHEDGED_HOURS` when the US market is shut. |
| 2 | **Spread Matrix** | 66 rows. Search `nvda` to see the xStocks and Backpack tokens of the same stock side by side. Filter **GOLD · RWA**. Every row has `CG ↗` (CoinGecko coin page) and `Pool ↗` (GeckoTerminal) links: open one and compare. Hover a risk chip for its meaning. |
| 3 | **Alerts** | Set ±0.5% and a $50k minimum pool. Rows on thin or stale data are WATCH, not CRITICAL. Press *Enable desktop alerts*. |
| 4 | **Next-Open Predictor**, **Spread History** | Hit rate and error vs a "no gap" baseline over 30 days of sessions. Hover the history chart: closed US hours are shaded. |
| 5 | Simulator (right) | Pick NVDAx, $2,500, **GET LIVE JUPITER QUOTE**: fill price, impact, fee, net spread vs CoinGecko. With Phantom/Solflare, **CONNECT WALLET** then **BUILD TX & SIGN** (use $1–5). |
| 6 | **API · MCP** | Copy the Claude Code command, or press **ADD TO CURSOR** / **ADD TO VS CODE**. Press **CALL get_tokenized_stock_spreads**. The Blink link opens in dial.to on a public deployment. |

---

## How this meets the judging criteria

| Criterion | What we built | Where to verify |
|---|---|---|
| **Usefulness**: a real problem for a specific user. Would someone use it next week? | A pre-trade check for anyone trading Solana tokenized stocks, gold or T-bill tokens: is the price rich or cheap, does the gap survive a swap at my size, what is the risk. It works every day: during US hours it shows hedgeable spreads, and on weekends and nights it shows the gap forecast. Alerts and MCP tools let it run without anyone watching. | Executable Edge tab; [The problem](#the-problem-and-who-has-it) |
| **CoinGecko data at work**: the data drives the product, and it's used well. | CoinGecko is on both sides of every number. The reference price comes from `/coins/markets` (one call for 66 ids, `precision=full`). The Solana price, depth, volume, decimals and coin id come from CoinGecko's on-chain API, GeckoTerminal. History uses `market_chart` and on-chain OHLCV. The asset universe itself is built from CoinGecko categories and `/coins/list` platforms. Seven CoinGecko endpoints in all, with a source link on every row and "Data by CoinGecko API" under every table. | [How CoinGecko API is used](#how-coingecko-api-is-used) |
| **Execution**: it works end to end, and a judge can run it from the README. | Six commands, no keys. The app degrades gracefully: with no key it uses the public tiers, and when a source fails the page still renders and names the failing source. 21 offline tests. Vercel config included. The MCP server installs from GitHub with one `uvx` command, verified on 15 Dec. | [Quickstart](#quickstart-for-judges-1-minute-no-keys) |
| **Solana integration**: on-chain data, wallets, payments, programs, Actions or Blinks. | Solana DEX pools are the subject (Raydium, Orca, Meteora via GeckoTerminal). Jupiter routes price every trade. Solana RPC supplies priority fees on the exact route accounts, mint decimals (Token-2022) and wallet balances. Phantom/Solflare sign keyless Jupiter swap transactions, proven by a [real mainnet buy and sell](#proof-a-real-swap-on-mainnet-buy-and-sell). Every asset is a Solana Action / Blink. | [How Solana is used](#how-solana-is-used) |
| **Design and demo**: clear UX and a clear 3-minute story. | A tabbed terminal that opens on the most actionable view, a sticky simulator, risk chips with plain-language tooltips and cost notes under every panel. The 3-minute story follows a trader's decision and ends with a real swap signed in Phantom. | [3-minute demo story](#3-minute-demo-story); [mainnet proof](#proof-a-real-swap-on-mainnet-buy-and-sell) |

## Track lens: are the numbers right, and is the risk handled?

**The numbers are right because:**

* **Same token on both sides.** The premium is `(Solana DEX price − CoinGecko price) ÷ CoinGecko price` for one token. We do not compare a token with a stock quote we can't cite. [What the premium measures](#what-the-premium-measures-and-what-it-doesnt) explains this, and it is the reason the column is called *DEX premium*, not NAV.
* **The two datasets are joined on an id, cross-checked.** Each asset is kept only if GeckoTerminal links its mint back to the same CoinGecko coin id (0 mismatches across 65 assets on 15 Dec). No mint is typed by hand.
* **Full precision.** Without `precision=full`, CoinGecko rounds to 2 decimals. USDY then showed a false −0.46% spread on an asset within 0.14% of fair value. Every CoinGecko price call uses full precision.
* **Execution, not just display.** The Executable Edge uses Jupiter's actual `outAmount`, which already includes pool fees and price impact. It then subtracts the network fee and a hedge cost, and prints which costs are included and which are not.
* **Suspicious numbers are flagged, not averaged.** In the 15 Dec capture, CoinGecko priced TQQQx at half its Solana price. It shows +98%, flagged `REFERENCE_MISMATCH`, and is left out of the averages and the "widest" figure.
* **Deterministic and tested.** Signals are fixed bands (±0.5%). The NYSE calendar includes holidays and 13:00 early closes for 2025–2027. Tests cover the maths, the calendar, risk flags, alert severity and the API surface.
* **Every number links to its source.** Each row and each MCP result carries the CoinGecko coin page, the GeckoTerminal pool and token, the exact API URLs and Solscan.

**The risk is handled because:**

| Risk | How it is handled |
|---|---|
| Thin pool | `THIN_LIQUIDITY` under $50k; such alerts are WATCH, never CRITICAL. The Executable Edge prices the real depth at your size. |
| Stale or missing price | `STALE_REFERENCE` (CoinGecko older than 30 min), `LOW_VOLUME`, `NO_REFERENCE`, `NO_DEX_PRICE`. |
| US market closed, no hedge | `UNDERLYING_CLOSED` and a banner on every panel; positive edges are `ACTIONABLE_UNHEDGED_HOURS`. |
| Bad reference data | `REFERENCE_MISMATCH` at 20% or more. |
| Overconfident forecast | The predictor reports a HIGH/MEDIUM/LOW confidence from its own backtest, and says LOW when it doesn't beat "no gap". |
| Price impact on a real trade | The simulator warns above 1%. Building a transaction is refused above 3%. Slippage is user-set. The priority fee is capped at 0.001 SOL. |
| Custody | The server never sees a private key. It returns an unsigned transaction; the user's wallet signs it. Jupiter's simulation error stops the flow before the wallet opens. |
| Advice | Signals are mechanical classifications, not advice. See the [disclaimer](#disclaimer), including issuer restrictions on xStocks. |

### Proof: a real swap on mainnet (buy and sell)

On **15 Dec 2026 at 07:31 UTC** a **1 USDC → 0.864393 USDY** swap was signed in the user's own wallet with the terminal and confirmed on Solana mainnet: [view on Solscan](https://solscan.io/tx/sJMSPp5zYjdDV18xdBt4qSgemJPCr8gKECoQr6nkJpFXSrY4HVEnuzk3VN2YZfWTnemph1xSaMHe5Y8ZmNSqku2) (slot 481,725,229).

* The transaction went through Jupiter's program (`JUP6Lkb…`), with a compute-budget instruction and an associated-token-account creation for USDY, which is what `/swap/v1/swap` builds.
* It routed through the Orca USDY/USDC pool `AGXrswVD…`, the same pool the matrix shows for USDY.
* The effective price was **$1.15688 per USDY**, against CoinGecko's $1.155372 in the 04:02 UTC capture earlier that day (+0.13%). The network fee was 5,452 lamports (about $0.0003).
* The app never saw a private key: it returned an unsigned transaction, and the wallet signed and sent it.

The same wallet then **sold it back** with the terminal's SELL side at **12:33 UTC**: **0.864393 USDY → 0.996797 USDC**, [view on Solscan](https://solscan.io/tx/3ipwxe98AYFBjertD4nyBW5Zi686cdziwSFwHcdF3mRtkE649owPuN54cf2pJUUQdaDCo13M9UouhPPgPCZ4ZLe3) (slot 481,808,626).

* Effective sell price **$1.15318 per USDY**, through Jupiter's program and Orca Whirlpools, network fee 7,251 lamports.
* The round trip cost **0.32%** of the 1 USDC (pool fees and spread on both legs), which matches what the Executable Edge panel warns about: a displayed premium is not free money.

## Eligibility checklist

| Rule | Status |
|---|---|
| Built during the hackathon | A new, standalone repository. The first commit is `c063cb2` on 14 Dec 2026, and every line was written between 1 and 15 Dec 2026. It shares no code with any earlier project. See [What was built](#what-was-built-1-15-december-2026). |
| One project, one track | Entered in **Trading & Financial Markets** only. |
| CoinGecko API data is core | Both sides of every number come from CoinGecko's REST and on-chain APIs. See [How CoinGecko API is used](#how-coingecko-api-is-used). |
| Uses Solana | Solana on-chain pool data, Solana RPC, wallet connection with transaction signing (Phantom/Solflare, [real mainnet swap](https://solscan.io/tx/sJMSPp5zYjdDV18xdBt4qSgemJPCr8gKECoQr6nkJpFXSrY4HVEnuzk3VN2YZfWTnemph1xSaMHe5Y8ZmNSqku2)), and Solana Actions / Blinks. |
| Never commit API keys | No keys in any commit. `git log -p` is scanned before every push, `.env` is git-ignored, and `/api/health` reports only whether a key is set. |
| No fabricated results | Nothing in the README or screenshots is synthetic. See [How the numbers were produced](#screenshots-and-how-the-numbers-were-produced). |

---

## 3-minute demo story

The story follows a trader's decision: *I see a premium. Is it real, can I trade it, and what is the risk?*

| Time | Show | Say (numbers come from the screen at recording time) |
|---|---|---|
| 0:00–0:20 | Header clock, session pill | "Tokenized stocks trade 24/7 on Solana, but Wall Street is open about 30% of the week. In between, on-chain prices drift, and a trader can't tell a real opportunity from a thin pool." |
| 0:20–1:00 | **Executable Edge** at $2,500, then $10,000 | "Two live Jupiter quotes per asset, net of pool fees, impact, priority fee and hedge cost. *[k] of 15* keep a positive edge, led by *[ticker]*. *[ticker]* looked rich but nets *[−bps]* once traded. At $10,000 fewer survive." |
| 1:00–1:25 | **Spread Matrix**: search, a source link, risk chips | "66 tokenized stocks, gold and treasury tokens, each compared with CoinGecko's price for the same token, with a source link on every row. *[ticker]* shows *[+x%]*, but the flags say why it isn't a trade." |
| 1:25–1:45 | **Alerts** | "Set a threshold and get a desktop alert. Thin or stale rows are WATCH, so a bad print never looks tradeable." |
| 1:45–2:15 | **Predictor**, **History** | "The weekend price called the open's direction *[hit]%* of the time, with less error than assuming no gap, and where it hasn't earned trust it says LOW. History shades closed hours." |
| 2:15–2:40 | Simulator, **CONNECT WALLET** | "Price a real route, then sign it in Phantom, no API key. Swaps above 3% impact are refused." |
| 2:40–3:00 | **API · MCP** install cards, Blink | "Any AI agent gets all of this through eight MCP tools, added in one command, and every asset is a Solana Blink." |

---

## Add to your AI agent

The eight tools work without a key or sign-in. Replace `https://<your-deployment>` with your Vercel URL, or `http://localhost:8000` when running locally. The **API · MCP** tab of a running terminal shows every snippet below already filled in with its own URL. It also has one-click **Add to Cursor** and **Add to VS Code** buttons.

| Client | How |
|---|---|
| **Claude Code** | `claude mcp add --transport http rwa-terminal https://<your-deployment>/mcp` |
| **Claude Desktop / claude.ai** | Settings → Connectors → **Add custom connector**, then paste `https://<your-deployment>/mcp` |
| **Cursor** | One-click link from the API tab, or `.cursor/mcp.json`: `{"mcpServers": {"rwa-terminal": {"url": "https://<your-deployment>/mcp"}}}` |
| **VS Code (Copilot)** | One-click link from the API tab, or `.vscode/mcp.json`: `{"servers": {"rwa-terminal": {"type": "http", "url": "https://<your-deployment>/mcp"}}}` |
| **Any stdio client** | `npx -y mcp-remote https://<your-deployment>/mcp` |

**Local, with no deployment (stdio).** With [uv](https://docs.astral.sh/uv/) installed, the server runs on your own machine straight from GitHub. A `COINGECKO_API_KEY` is optional:

```bash
claude mcp add rwa-terminal -- uvx --from git+https://github.com/butterfly8039-png/solana-rwa-terminal rwa-terminal-mcp
```

```json
{
  "mcpServers": {
    "rwa-terminal": {
      "command": "uvx",
      "args": ["--from", "git+https://github.com/butterfly8039-png/solana-rwa-terminal", "rwa-terminal-mcp"],
      "env": { "COINGECKO_API_KEY": "" }
    }
  }
}
```

The same JSON works in Claude Desktop (`claude_desktop_config.json`), Cursor (`~/.cursor/mcp.json`), Windsurf and Cline. From a clone, `pip install -e .` installs the same `rwa-terminal-mcp` command, plus `rwa-terminal` for the web UI.

Try asking your agent: *"Which tokenized stocks on Solana trade at a premium to CoinGecko right now, and does the NVDAx one survive a $2,500 Jupiter swap?"*

---

## Features

| Module | What it does |
|---|---|
| **Executable Edge** | For the 15 assets with the deepest pools, it takes two live Jupiter quotes at your size (buy and sell). It subtracts the network fee and your hedge cost, then ranks the assets by net edge in bps and in USD. |
| **Spread Matrix** | All 66 assets: Solana DEX price, CoinGecko price, 24h change, **DEX premium**, pool depth, 24h volume, signal, risk chips, and CoinGecko and GeckoTerminal links. You can sort it, search by ticker, name or mint, and filter by issuer or class (Equity, ETF, Commodity, Treasury, Gold · RWA). |
| **Alerts** | You set a threshold (±0.25% to ±2%) and a minimum pool depth, and get a desktop notification when an asset crosses them. `GET /api/alerts` and the `get_premium_alerts` MCP tool serve the same data to bots. Severity is CRITICAL (beyond 2× the threshold), WARNING, or WATCH (a HIGH-risk row). |
| **Next-Open Predictor** | While the US market is shut, it forecasts each token's price after the next open from 24/7 on-chain trading. It runs a 30-day walk-forward backtest against a "no gap" baseline and labels its own confidence. |
| **Spread History** | Hourly DEX premium over 3 to 30 days, with closed US hours shaded. It shows whether spreads actually widen when the market is shut. |
| **Jupiter simulator** | **BUY** (USDC into any asset) or **SELL** (the asset back into USDC). A live route with amount out, minimum out, fill price, price impact, network fee, and the net spread against CoinGecko after costs. With a wallet connected, SELL offers 25% / 50% / MAX of your balance. |
| **Wallet** | A CONNECT WALLET button in the header connects Phantom or Solflare. It shows SOL, USDC and tokenized-asset balances from Solana RPC. **BUILD TX & SIGN** gets an unsigned Jupiter transaction (buy or sell) for your address, which your wallet signs and sends. |
| **Solana Actions / Blinks** | "Buy <asset> with USDC" and "Sell <asset> for USDC" for every asset, with the live premium and risk flags in the description. |
| **Market clock and fee banner** | NYSE session with holidays and early closes, and Solana priority-fee percentiles with the cost of a swap in SOL and USD. |
| **MCP server** | Eight tools over remote Streamable HTTP (`/mcp`) and local stdio (`rwa-terminal-mcp`). |

### Exclusive analytics

These three features go beyond a price screen. Each one is in the UI, the REST API and the MCP server.

**1. Executable Arbitrage Edge.** A displayed spread is not a tradeable one. For the 15 assets with the deepest pools (at least $100k), the scanner takes two **live Jupiter quotes at the same notional**: buy (USDC → asset) and sell (asset → USDC). Two calls per asset keeps a full scan inside Jupiter's keyless rate limit. Pool fees and price impact are already inside Jupiter's `outAmount`.

```
gross_edge_bps(BUY)  = (reference − buy_fill)  / reference × 10 000
gross_edge_bps(SELL) = (sell_fill − reference) / reference × 10 000
net_edge_bps         = gross − network_fee_bps − hedge_cost_bps
```

Status is `ACTIONABLE`, `ACTIONABLE_UNHEDGED_HOURS` (positive, but the underlying market is closed) or `NO_EDGE`.

* **14 Dec capture, pre-market, $2,500, 10 bps hedge.** MSTRx showed +0.66% but selling into its pool nets **−21 bps**. SLVx showed +2.01% but its $4.5k pool makes a $2,500 buy cost **−3,974 bps**. SPYx (+66 bps), QQQx (+28) and NVDAx (+23) were positive but unhedged.
* **15 Dec capture, 23:02 ET.** 4 of 15 kept a positive edge, led by SPYx (sell, +72 bps, +$18.01). SKHY and CRCLx followed. MSTRx was −41.5 bps.
* In both captures the network fee was about 0.01 bps of notional. On Solana the cost that matters is pool depth, not gas.

**2. Next-Open Predictor (weekend and overnight gap).** Solana pools absorb weekend and overnight news before Wall Street opens. For the 12 session-bound assets with the deepest pools, the predictor forecasts the CoinGecko price at 10:00 ET after the next open:

* `last_close` is the CoinGecko price at the last 16:00 ET close (13:00 on early-close days).
* `predicted_open` is the live on-chain price, corrected by the model's measured bias.
* `implied_gap_pct` is reported with a HIGH, MEDIUM or LOW confidence.

The walk-forward backtest covers 30 days of NYSE sessions. The prediction is the on-chain close of the 08:00–09:00 ET hour, the actual is CoinGecko at 10:00 ET, and the baseline is the previous close. In the 14 Dec capture it covered 155 sessions across 8 assets:

* It called the direction 81% of the time.
* Its mean absolute error was 1.04%, against 2.00% for "no gap" (48% lower).
* SPYx did not beat the baseline (0.77% vs 0.75%), so it is rated LOW.

**3. Spread History by Market Session.** GeckoTerminal hourly pool OHLCV is aligned with CoinGecko hourly `market_chart` by hour end. The view shows the average |spread| while the market is open and while it is closed, the widening multiple, and the share of hours outside ±0.5%. In the NVDAx 7-day window ending 14 Dec, closed hours were *not* wider: 0.23% vs 0.27% (0.84×). The tool measures the weekend effect instead of assuming it.

### What the premium measures (and what it doesn't)

Both sides are prices of **the same token**:

* the **Solana DEX price**, in its deepest Solana pool (GeckoTerminal);
* the **CoinGecko price**, CoinGecko's aggregate across every CEX and DEX where the token trades.

The premium tells you whether **the Solana pool is rich or cheap against the token's wider market**. It is **not** the issuer's NAV, and **not** the NASDAQ/NYSE quote of the stock. There is no free, keyless equity feed we could cite next to every number. During US hours the token can be hedged, and its CoinGecko price tracks the underlying closely. When the market is closed, both prices float, which is why every number carries the session and risk flags.

The API field keeps the legacy name `nav_spread_pct`; `dex_premium_pct` carries the same value.

### Signals (deterministic)

```
premium_pct  = (solana_dex_price − coingecko_price) / coingecko_price × 100
trade_signal = DISCOUNT_BUY        if premium_pct <= −0.5%
             = FAIR_VALUE          if −0.5% < premium_pct < +0.5%
             = PREMIUM_OVERPRICED  if premium_pct >= +0.5%
```

The simulator applies the same bands to the all-in fill price, `(USDC in + network fee) / tokens out`.

### Asset universe (66 verified Solana mints)

| Issuer | Assets | Examples |
|---|---|---|
| xStocks (Backed) | 30 | NVDAx, TSLAx, SPYx, QQQx, TQQQx, GLDx, SLVx, CRCLx, SPCXx, GOOGLx, METAx, MSFTx, AMZNx, AAPLx, MSTRx, COINx, HOODx, PLTRx, BRK.Bx … |
| Backpack Securities | 29 | SPCX, NVDA, TTWO, SKHY, GOOGL, AMD, MSTR, AMC, LLY, AMZN, AAPL, RKLB, INTC, NKE … |
| Ondo | 2 | USDY (US T-bills), MARAon (Ondo Global Markets) |
| Gold & other RWA | 5 | XAUt0 (Tether), PAXG (Paxos), DGLD, XAUM (Matrixdock), ONYC (OnRe reinsurance) |

`GET /api/assets` and the `list_tokenized_assets` MCP tool return the full list with mints and CoinGecko ids. The list has two layers, and no mint is typed by hand:

* **Ten curated mints** in `rwa_terminal/config.py`, cross-checked against the public `bitquery/tokenized-stocks-api` registry, CoinGecko's tokenized-stock guide and Phantom's token pages.
* **`rwa_terminal/data/universe.json`**, generated by `python scripts/refresh_universe.py`. The script:
  1. takes every Solana coin in CoinGecko's `xstocks-ecosystem` and `tokenized-stock` categories, plus the treasury, gold and reinsurance coins in `real-world-assets-rwa`;
  2. reads each coin's mint from `/coins/list?include_platform=true`;
  3. keeps an asset only if GeckoTerminal links the **same mint back to the same CoinGecko id** and its pools hold at least $25k.

  On 15 Dec 2026 this gave 65 assets. SLVx's pool was below the cut, but SLVx stays in the curated list. The file records its date, sources and threshold.

---

## How CoinGecko API is used

| Purpose | Endpoint (Pro path · public fallback) |
|---|---|
| Reference price, market cap and 24h change for all 66 assets, in **one call** | `GET /coins/markets?vs_currency=usd&ids=<ids>&precision=full` |
| Building the universe | `GET /coins/list?include_platform=true` · `GET /coins/markets?category=xstocks-ecosystem` / `tokenized-stock` / `real-world-assets-rwa` (paged) |
| Price for a coin found only through GeckoTerminal's link, and SOL/USD for fees | `GET /simple/price?ids=…&precision=full` |
| Solana DEX price, 24h volume, pool depth, decimals and linked coin id, for 66 mints in 3 calls | `GET /onchain/networks/solana/tokens/multi/{mints}?include=top_pools` · `api.geckoterminal.com/api/v2/…` |
| Every pool for one asset | `GET /onchain/networks/solana/tokens/{mint}/pools` |
| Hourly on-chain candles (history, backtest) | `GET /onchain/networks/solana/pools/{pool}/ohlcv/hour` |
| Hourly reference history (history, predictor anchors) | `GET /coins/{id}/market_chart?vs_currency=usd&days=…` |

* **Access modes.** With no key, the app uses the public CoinGecko API and the public GeckoTerminal API. A Pro/Analyst key switches to `pro-api.coingecko.com` with `x-cg-pro-api-key`. With a Demo key, also set `COINGECKO_BASE_URL=https://api.coingecko.com/api/v3`, and the app sends `x-cg-demo-api-key`. A keyed call that fails is retried once on the public hosts.
* **Categories.** CoinGecko's tokenized-stock guide uses `xstocks-ecosystem`, the only category that also contains SPYx, QQQx, GLDx and SLVx. On 15 Dec 2026 the categories listed 107 xStocks and 359 tokenized stocks with a Solana mint. Of these, 59 had a cross-checked pool above $25k.
* **Attribution.** "Data by CoinGecko API" sits directly under every table and chart, linking to coingecko.com/en/api, as CoinGecko's attribution guide asks. Every row and MCP result carries `sources.coingecko` and the GeckoTerminal links.
* **Speed and rate limits.**
  * Caching: live data for 60 s, history for 15 min, both behind per-key locks.
  * Stale while revalidate: refreshes run in the background, and the last good value is served for up to 10 min after a 429.
  * CDN headers: responses carry `Cache-Control: s-maxage`, so Vercel's CDN serves one result to every visitor.
  * Throttling: history calls run 3 at a time.
  * Scope: the predictor (12 assets) and the edge scan (15 assets) run on the liquid head of the universe, so 66 assets cost no more upstream calls than 10 did.

## How Solana is used

* **Solana DEX liquidity is the subject.** Prices, depth and volume come from Raydium CLMM, Orca, Meteora and other Solana pools, via GeckoTerminal.
* **Jupiter** prices every route. The app tries these hosts in order and reports which one answered:
  1. `api.jup.ag/swap/v2/order` (with `JUPITER_API_KEY`; returns a signable transaction)
  2. `api.jup.ag/swap/v1/quote` (with a key)
  3. `lite-api.jup.ag/swap/v1/quote` (keyless, the default)
  4. the legacy `quote-api.jup.ag/v6`
* **Solana RPC:**
  * `getRecentPrioritizationFees`, scoped to the AMM accounts on the exact Jupiter route;
  * `getTokenSupply` for decimals (Token-2022 xStocks use 8);
  * `getBalance` and `getTokenAccountsByOwner` (Token and Token-2022 programs) for wallet holdings.
* **Wallets and transactions.** `POST /api/swap-transaction` returns an unsigned buy or sell `VersionedTransaction` from Jupiter's keyless `/swap/v1/swap`, with a dynamic compute-unit limit and a priority-fee cap. Phantom or Solflare signs and sends it with `signAndSendTransaction`.
* **Solana Actions / Blinks.**
  * `/actions.json` maps `/api/actions/**`.
  * `GET /api/actions/buy/{ticker}` and `GET /api/actions/sell/{ticker}` return the action metadata (sell takes a token amount).
  * `POST` with `{"account": "<wallet>"}` returns `{"type": "transaction", "transaction": "<base64>"}`.
  * Responses carry the Actions CORS headers, `X-Action-Version` and `X-Blockchain-Ids` (mainnet).
  * Try it at `https://dial.to/?action=solana-action:https://<deployment>/api/actions/buy/NVDAx`.

---

## API reference

### MCP tools

Both transports offer the same eight tools: `POST /mcp` (stateless Streamable HTTP, JSON-RPC 2.0) and `rwa-terminal-mcp` (stdio). Protocol versions 2024-11-05 through 2025-11-25 are supported.

| Tool | Arguments | Returns |
|---|---|---|
| `list_tokenized_assets` | `asset_class`, `search` (optional) | The 66 assets: ticker, underlying, class, issuer, mint, CoinGecko id |
| `get_tokenized_stock_spreads` | `asset_class`, `issuer`, `search`, `min_liquidity_usd`, `sort`, `limit` (default 25) | Session, a summary of the whole universe, and the matching rows with prices, premium, signal, risk flags and sources |
| `simulate_rwa_swap` | `output_mint` (mint or ticker), `side` (`buy` default or `sell`), `usdc_amount` (buy) or `token_amount` (sell), `slippage_bps` | Jupiter route, amount out, impact, effective / worst-case / all-in spread, fees |
| `get_arbitrage_edges` | `usdc_amount` (2500), `hedge_cost_bps` (10) | Ranked net edges with both legs' fills and status |
| `predict_market_open` | none | Forecast, implied gap, confidence and 30-day backtest per asset |
| `get_spread_history` | `asset`, `days` (1–30) | Hourly premium tagged open/closed, with widening stats |
| `get_premium_alerts` | `threshold_pct` (0.5), `min_liquidity_usd` | Assets beyond the threshold, by severity, with risk flags |
| `build_swap_transaction` | `asset`, `side`, `usdc_amount` (buy) or `token_amount` (sell), `user_public_key`, `slippage_bps` | An unsigned base64 Jupiter buy or sell for that wallet. Nothing is signed or sent |

```bash
curl -s -X POST http://localhost:8000/mcp -H 'Content-Type: application/json' \
  -d '{"jsonrpc":"2.0","id":1,"method":"tools/call","params":{"name":"simulate_rwa_swap","arguments":{"output_mint":"NVDAx","usdc_amount":2500}}}'
```

### REST

| Route | Description |
|---|---|
| `GET /api/spreads[?asset_class=&issuer=&q=&min_liquidity_usd=&sort=&limit=]` | Spread matrix |
| `GET /api/arbitrage?usdc=2500&hedge_cost_bps=10` | Executable edge ranking |
| `GET /api/simulate?asset=NVDAx&usdc=2500&slippage_bps=50` · `GET /api/simulate?asset=NVDAx&side=sell&tokens=2` | Buy or sell simulation |
| `GET /api/predictor` · `GET /api/history/{ticker}?days=7` | Next-open forecast · hourly history |
| `GET /api/alerts?threshold_pct=0.5&min_liquidity_usd=0` | Alerts with severity and risk flags |
| `GET /api/assets` · `GET /api/assets/{ticker}/pools` | Universe · pools for one asset |
| `GET /api/priority-fees` · `GET /api/market-session` | Fee percentiles · NYSE session |
| `GET /api/wallet/{address}` | SOL, USDC and tokenized-asset balances |
| `POST /api/swap-transaction` `{asset, side, usdc \| tokens, user_public_key, slippage_bps}` | Unsigned Jupiter buy or sell (keyless) |
| `GET /actions.json` · `GET`/`POST /api/actions/{buy\|sell}/{ticker}` | Solana Actions (Blinks) |
| `POST /api/execute` | Relays a wallet-signed Swap V2 order (needs `JUPITER_API_KEY`) |
| `GET /api/health` | Mode and key presence, never the key |

Interactive OpenAPI docs are served at `/docs`.

---

## Configuration and deployment

```ini
# .env (all optional; the app runs with none of them)
COINGECKO_API_KEY=                                      # Pro/Analyst key; Demo key: also set the next line
COINGECKO_BASE_URL=https://pro-api.coingecko.com/api/v3 # Demo: https://api.coingecko.com/api/v3
SOLANA_RPC_URL=https://api.mainnet-beta.solana.com      # Helius / Triton / QuickNode recommended in production
JUPITER_API_KEY=                                        # free key from developers.jup.ag enables Swap V2 /order
```

**Vercel:**

* Run `vercel --prod`, or use the Deploy button at the top of this README.
* Add the variables above in Project → Settings → Environment Variables.
* `vercel.json` routes every path to `api/index.py` and bundles `rwa_terminal/**`, including the UI and `universe.json`.

**Refresh the asset list:** `python scripts/refresh_universe.py` (optionally with `COINGECKO_API_KEY` set).

## Architecture

```
 CoinGecko /coins/markets, /simple/price, /market_chart ─┐
 CoinGecko on-chain (GeckoTerminal) tokens/multi, pools, ├─► spread_engine ──► matrix · alerts · risk flags
   OHLCV                                                 │        │
 Jupiter lite-api quote / swap ──────────────────────────┤        ├─► arbitrage (two-sided quotes)
 Solana RPC fees · decimals · balances ──────────────────┘        ├─► predictor (backtest) · history
                                                                  └─► simulator · swap tx · Blinks
 FastAPI (api/index.py) ─► UI (static/index.html) · REST · /mcp (HTTP) · rwa-terminal-mcp (stdio)
```

## Screenshots and how the numbers were produced

| | |
|---|---|
| Terminal: clock, fee banner, 66-asset matrix, simulator | ![Terminal](docs/screenshots/terminal.png) |
| Executable edge at $2,500 | ![Arbitrage](docs/screenshots/arbitrage.png) |
| Search "nvda": xStocks NVDAx and Backpack NVDA | ![Search](docs/screenshots/search_nvda.png) |
| Matrix filtered to Gold · RWA | ![RWA](docs/screenshots/rwa.png) |
| Alerts with risk flags | ![Alerts](docs/screenshots/alerts.png) |
| Jupiter simulator: 2,500 USDC → NVDAx | ![Simulator](docs/screenshots/simulator.png) |
| Next-open predictor with backtest | ![Predictor](docs/screenshots/predictor.png) |
| NVDAx 7-day history, closed hours shaded | ![History](docs/screenshots/history.png) |
| API · MCP tab with install cards | ![MCP](docs/screenshots/mcp.png) |

**Nothing here is synthetic.** The cloud machine this was built on cannot reach the data APIs. So the API responses were fetched live from a browser, saved, and replayed through the unmodified app to render the screenshots and the figures in this README.

* The terminal, edge, matrix, alerts, simulator and MCP shots use CoinGecko, GeckoTerminal and Jupiter responses for all 66 assets, captured on **15 Dec 2026 at 04:02 UTC** (23:02 ET Monday, US market closed). The fee banner reuses the 14 Dec Solana RPC capture.
* The predictor and history shots come from the **14 Dec 2026 14:26 UTC** capture (pre-market), when the universe had 10 assets. The public CoinGecko tier rate-limited COINx's history then, so COINx shows no backtest sessions.

Run the app yourself and every number is recomputed from live data.

## Known limitations

* **The reference is CoinGecko's aggregate price for the token, not the issuer's NAV or the stock's exchange quote.** See [What the premium measures](#what-the-premium-measures-and-what-it-doesnt).
* **The free CoinGecko tier rate-limits the predictor and history** (about 24 calls per refresh). They fall back to on-chain anchors and say so; a Demo or Analyst key removes the issue.
* **Wallet execution is tested with small sizes only.** A real mainnet buy and sell were made with the terminal ([below](#proof-a-real-swap-on-mainnet-buy-and-sell)). Larger sizes go through the same code path, but start with $1–5.
* **The universe is a dated snapshot** (15 Dec 2026). Re-run `scripts/refresh_universe.py` to add new listings.
* **The public Solana RPC is rate-limited.** Use your own RPC URL for heavy use.
* **The predictor is a statistical forecast with a published backtest, not a guarantee.**

## Project structure

```
api/index.py                    Vercel ASGI entry point
rwa_terminal/app.py             FastAPI routes (UI, REST, /mcp)
rwa_terminal/coingecko_rwa.py   CoinGecko Pro/Demo/public + GeckoTerminal client
rwa_terminal/jupiter_quote.py   Jupiter quotes and swaps, Solana RPC (fees, decimals, balances)
rwa_terminal/spread_engine.py   DEX premium, signals, risk flags, NYSE calendar, matrix, simulator
rwa_terminal/arbitrage.py       Executable edge scanner
rwa_terminal/predictor.py       Next-open predictor + walk-forward backtest
rwa_terminal/history.py         Hourly OHLCV / market_chart alignment
rwa_terminal/alerts.py          Alert rules and severity
rwa_terminal/solana_actions.py  Solana Actions (Blinks)
rwa_terminal/mcp_server.py      MCP tools + Streamable HTTP transport
rwa_terminal/mcp_stdio.py       MCP stdio transport (rwa-terminal-mcp)
rwa_terminal/config.py          Settings, curated mints, universe loader
rwa_terminal/data/universe.json Generated, cross-checked asset universe
rwa_terminal/http_utils.py      Pooled httpx client, stale-while-revalidate cache
rwa_terminal/static/index.html  Terminal UI (vanilla JS, no build step)
scripts/refresh_universe.py     Rebuilds universe.json from CoinGecko + GeckoTerminal
tests/                          21 offline tests
```

## What was built (1–15 December 2026)

This is a **brand-new, standalone project written from scratch during the hackathon window**. It shares no code with any earlier project. Built in this period:

* The CoinGecko + GeckoTerminal client: Pro, Demo and public modes, id-based market fetches, coin-id joining and per-row attribution.
* The 66-asset universe builder: CoinGecko categories plus coin platforms, cross-checked against GeckoTerminal.
* The spread engine: DEX premium, signal bands, seven risk flags, and the NYSE session calendar with holidays and early closes.
* Three exclusive analytics: the executable arbitrage edge, the next-open predictor with its backtest, and the session-shaded spread history.
* Alerts: desktop notifications, REST and MCP.
* Keyless wallet execution with an impact guard, and Solana Actions / Blinks.
* The MCP server: eight tools over HTTP and stdio, installable with `uvx` from GitHub, with one-click links for Cursor and VS Code.
* The terminal UI, Vercel config, tests and this README.

## Disclaimer

This software is for research and education. Signals are mechanical spread classifications, not investment advice. Tokenized stocks are issuer-backed instruments with issuer, custody and jurisdiction restrictions; for example, xStocks are not offered to US persons. Verify prices at the linked CoinGecko and GeckoTerminal sources before trading.

## License

MIT. See [LICENSE](LICENSE). Price data provided by [CoinGecko](https://www.coingecko.com) and [GeckoTerminal](https://www.geckoterminal.com).
