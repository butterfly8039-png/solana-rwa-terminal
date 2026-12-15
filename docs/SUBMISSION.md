# Submission answers (paste-ready)

**Project:** xStocks & RWA Spread Terminal · **Track:** Trading & Financial Markets
**Repo:** https://github.com/butterfly8039-png/solana-rwa-terminal · **Demo video:** _add link_ · **Live app:** _add URL_

## One-liner
A pre-trade terminal for Solana tokenized stocks and RWAs. It shows whether each of 66 assets is rich or cheap against CoinGecko, whether that gap survives a real Jupiter swap at your size, and what the risk is. The same tools plug into any AI agent through MCP.

## Usefulness
Solana traders and treasury desks who hold xStocks, Backpack stocks, tokenized gold or USDY face the same question every day: the Solana price differs from the token's wider market, so is that a trade or a trap? The terminal answers it before they click swap:
- The Executable Edge takes two live Jupiter quotes at their size, net of fees, price impact and hedge cost.
- Risk flags explain why a gap is not tradeable.
- A next-open forecast covers nights and weekends, when Wall Street is shut but Solana trades.
- Alerts and eight MCP tools let a bot or an AI agent watch it for them.

## CoinGecko data at work
CoinGecko supplies both sides of every number. The reference price for all 66 assets comes from one `/coins/markets?ids=` call with `precision=full`. The Solana price, pool depth, volume, decimals and coin id come from CoinGecko's on-chain API (GeckoTerminal). The spread history and backtest use `market_chart` and on-chain hourly OHLCV. The asset list itself is built from CoinGecko categories (`xstocks-ecosystem`, `tokenized-stock`, `real-world-assets-rwa`) and `/coins/list` platforms. An asset is kept only when GeckoTerminal links the same mint back to the same CoinGecko id. Every row links to its CoinGecko source, and every table says "Data by CoinGecko API".

## Execution
A judge can run it from the README in six commands, with no keys. The app degrades gracefully: it uses the public tiers without a key, and when a source fails it names the source instead of showing a number. It ships with 21 offline tests, Vercel config, and an MCP server that installs from GitHub with one `uvx` command.

## Solana integration
- Solana DEX pools (Raydium, Orca, Meteora) are the subject.
- Jupiter routes price every trade.
- Solana RPC supplies priority fees on the exact route accounts, mint decimals (Token-2022) and wallet balances.
- Phantom and Solflare sign keyless Jupiter swaps in both directions (buy with USDC, sell back to USDC). The server never sees a key, and swaps above 3% price impact are refused.
- Every asset is a Solana Action / Blink.
- Proven on mainnet: a 1 USDC → 0.864393 USDY swap signed with the terminal on 15 Dec 2026 (https://solscan.io/tx/sJMSPp5zYjdDV18xdBt4qSgemJPCr8gKECoQr6nkJpFXSrY4HVEnuzk3VN2YZfWTnemph1xSaMHe5Y8ZmNSqku2), then sold back with the SELL side: 0.864393 USDY → 0.996797 USDC (https://solscan.io/tx/3ipwxe98AYFBjertD4nyBW5Zi686cdziwSFwHcdF3mRtkE649owPuN54cf2pJUUQdaDCo13M9UouhPPgPCZ4ZLe3).

## Design and demo
- A tabbed terminal that opens on the most actionable view (Executable Edge), with a sticky swap simulator.
- Risk chips with plain-language tooltips, and a cost note under every panel.
- A 3-minute story that follows a trader's decision and ends with a real swap signed in Phantom.

## Track lens: are the numbers right, and is the risk handled?
**Numbers.**
- Both prices are of the same token, joined on a cross-checked CoinGecko id.
- Full precision: without it, USDY showed a false −0.46% spread.
- Edges come from Jupiter's actual fill amounts.
- Gaps of 20% or more are flagged `REFERENCE_MISMATCH` and excluded from averages (CoinGecko priced TQQQx at half its Solana price in our capture).
- Signals are deterministic and tested, and every number links to its source.

**Risk.**
- Seven risk flags: thin pool, low volume, stale reference, closed market, reference mismatch, missing reference, missing DEX price.
- Alerts on risky rows are WATCH only.
- Edges found while the US market is shut are marked unhedged.
- The predictor reports a confidence level from its own backtest.
- Price-impact warning at 1% and refusal at 3%, plus a priority-fee cap.
- Users sign in their own wallet.

## Eligibility
- New, standalone repository, written 1–15 Dec 2026 (first commit 14 Dec 2026). No earlier code.
- One project, one track: Trading & Financial Markets.
- CoinGecko API data is core (see above). It uses Solana on-chain data, wallet signing and Blinks.
- No API keys in any commit: `git log -p` is scanned before every push, and `.env` is git-ignored.
- No fabricated results. The README screenshots replay live API responses captured on 14 and 15 Dec 2026 through the unmodified app, and running the app recomputes everything from live data.
