# Automated demo video

`record_demo.py` drives the running terminal with Playwright, records it, adds an English voiceover
(free [edge-tts](https://github.com/rany2/edge-tts)) with burned-in subtitles, and cuts everything into one
~3-minute `demo.mp4` with ffmpeg.

**No number in the narration is written in advance.** Before each scene the script waits for live data,
reads the values that are on screen, and only then writes and voices the sentence. If a value is
missing, it falls back to generic wording. `narration.json` records every value it read and when, so
you can show that the video matches the data.

## One click (Windows)

Double-click **`scripts\demo\RECORD_DEMO.bat`**. It finds Python 3.10+, makes a `.venv`, installs the
requirements, installs ffmpeg with winget if it is missing, starts the terminal on port 8000, warms the
data, records, stops the server and opens `demo-output\demo.mp4` in Explorer.

To splice in your own Phantom signing clip, **drag the clip onto `RECORD_DEMO.bat`**.

From PowerShell you can pass options (it also runs on macOS/Linux with `pwsh`):

```powershell
powershell -ExecutionPolicy Bypass -File scripts\demo\record_demo.ps1 -WalletClip C:\clips\phantom.mp4
powershell -ExecutionPolicy Bypass -File scripts\demo\record_demo.ps1 -Rate "+15%" -SkipInstall
powershell -ExecutionPolicy Bypass -File scripts\demo\record_demo.ps1 -Url https://your-app.vercel.app
```

| Option | Effect |
|---|---|
| `-WalletClip <file>` | Splice your Phantom recording in after the simulator scene |
| `-Url <url>` | Record a running/deployed app instead of starting one |
| `-Port 8000` | Port for the local server |
| `-Rate "+15%"` / `-Voice <name>` | Voice speed and voice |
| `-Order analytics` | Analytics-track scene order |
| `-BrowserPath <exe>` | Use this Chrome/Edge (found automatically otherwise) |
| `-Headed` | Watch the browser while it records |
| `-SkipInstall` | Skip pip/ffmpeg checks on later runs |
| `-Silent` | No voice (tests the pipeline offline) |

The server log goes to `demo-output\server.log`. Put a CoinGecko Demo key in `.env` first if you have one:
the script copies `.env.example` to `.env` and reminds you.

## Run it by hand

You need Python 3.10+, ffmpeg (Windows: `winget install Gyan.FFmpeg` · macOS: `brew install ffmpeg`)
and an internet connection (live data and the voice service).

```bash
# 1. Start the terminal. A CoinGecko Analyst/Demo key in .env avoids rate limits during recording.
pip install -r requirements.txt
uvicorn api.index:app --port 8000

# 2. In a second terminal: install the recorder once, then record
pip install -r scripts/demo/requirements-demo.txt
python -m playwright install chromium
python scripts/demo/record_demo.py --url http://localhost:8000
```

The output goes to `demo-output/`: `demo.mp4`, `demo.srt` (subtitles to upload separately if you want) and
`narration.json`. A full run takes about 5–7 minutes, mostly waiting for live data and recording in real time.

Useful options:

| Option | Effect |
|---|---|
| `--url https://your-app.vercel.app` | Record the deployed app instead of localhost |
| `--wallet-clip phantom.mp4` | Splice in your own recording of the Phantom signing, right after the simulator scene |
| `--voice en-US-AriaNeural` | Another voice (`edge-tts --list-voices` lists them) |
| `--rate +15%` | Faster speech if the video runs over 3:00 (default +10%) |
| `--headed` | Watch the browser while it records |
| `--order analytics` | Open with the matrix, history and predictor (Analytics track) instead of the executable edge (Trading track, default) |
| `--only intro,matrix` | Record only some scenes, for a quick check |
| `--tts silent` | Dry run without a voice (silent audio, same timing logic) |
| `--browser-path "C:\Program Files\Google\Chrome\Application\chrome.exe"` | Use your installed Chrome |

Tips: record while the US market is open (after 21:30 Vietnam time / 09:30 ET) so the arbitrage panel can show
hedged edges, or while it is closed if you want the weekend-gap story. Either way the narration adapts.

## The wallet step

Signing needs your wallet and your approval, so it is not automated. To include it:

1. Open the app in your normal browser with Phantom installed and some USDC.
2. Start a screen recording (Windows: Win+Alt+R in Xbox Game Bar · macOS: Cmd+Shift+5).
3. Connect Phantom, pick NVDAx and **$1–5**, press *GET LIVE JUPITER QUOTE*, then *BUILD TX & SIGN*,
   approve in Phantom, and click the Solscan link that appears. Keep it to 15–25 seconds.
4. Re-run the recorder with `--wallet-clip path/to/clip.mp4`.

Without a clip, the simulator scene describes the signing feature but does not claim to show it.

## Scene script

The default `--order trading` plays: intro, executable edge ($2,500 then $10,000), matrix, alerts, predictor, history, simulator, agents, outro. `--order analytics` opens with the matrix, history and predictor instead. Table rows below are listed by scene, not by play order.

The wording below is the template; bracketed values are read from the page at recording time.

| # | Scene | On screen | Narration (template) |
|---|---|---|---|
| 1 | Intro | Title card, then session clock and fee banner | Tokenized stocks trade 24/7 on Solana but Wall Street is open ~30% of the week; on-chain prices drift; this terminal measures the gap. "The US market is [open/closed] right now." |
| 2 | Spread matrix | Cursor across DEX, CoinGecko and DEX premium columns, risk chips, source links | "The spread matrix covers [n] tokenized stocks, gold and treasury tokens." "The widest gap on a liquid pool is [ticker] at [spread]." Then one warning: a `REFERENCE_MISMATCH` row ("check the reference, don't trade it") or, if none, a thin pool beyond the band. |
| 3 | Alerts | Threshold, alert rows, desktop-alert button | "[n] assets are beyond [threshold]. [tickers] are only on watch." |
| 4 | Executable edge, $2,500 | Net-edge column, cost note | Two live Jupiter quotes per asset, net of fees. "[k] of [n] keep a positive edge, led by [ticker] at [bps]." "[ticker] looked [spread] rich but nets [bps]." |
| 5 | Executable edge, $10,000 | Same table at the larger size | "At 10,000 dollars, [k] of [n] keep a positive edge. Size changes the answer." |
| 6 | Next-open predictor | Backtest KPIs, a LOW-confidence row, method note | "Across [n] sessions it called the direction [hit]% of the time, with [mae]% error vs [naive]% for no gap. Where it hasn't earned trust, like [tickers], confidence is low." |
| 7 | Spread history | Cursor sweeps the chart (tooltip), closed hours shaded | "For [asset] over [days] days the average gap was [open]% open and [closed]% closed." Then what that ratio means. |
| 8 | Simulator + wallet | $2,500 NVDAx quote, Phantom button; optional wallet clip | "[usdc] into NVDAx fills at [price], [spread] vs CoinGecko, [impact], fee about [fee]." Wallet signing, 3% impact guard. |
| 9 | Agents | Install cards (Claude Code command, Add to Cursor), `tools/list`, a tool call, Blink URL | "[n] MCP tools … add them to Claude, Cursor or VS Code in one command … every asset is a Solana Blink." |
| 10 | Outro | End card | "Numbers you can verify, risk you can see. Built on CoinGecko and Solana." |
