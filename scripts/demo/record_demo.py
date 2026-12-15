#!/usr/bin/env python3
"""Record a narrated ~3-minute demo video of the running terminal.

What it does, scene by scene:

1. Opens the terminal in Chromium (Playwright) with video recording on.
2. For each scene it first *prepares* the page (scrolls, clicks, waits for live
   data), then *reads the numbers that are on screen at that moment* and fills
   them into the narration. No figure is hard-coded: if a value is missing the
   sentence falls back to generic wording.
3. Generates the voiceover for that scene (edge-tts, free), then performs the
   on-screen actions while the narration plays, with burned-in subtitles, a
   visible cursor and a highlight box.
4. Cuts the loading time out, lays each scene's audio over its video and joins
   everything into one MP4 with ffmpeg. It also writes an .srt file and a
   narration.json that records every number it read and when.

Wallet signing is not automated (it needs your wallet and your approval). Record
that part yourself and pass it with ``--wallet-clip``; it is spliced in after the
simulator scene. Without it the narration only describes the feature.

Usage (the app must be running, ideally with a CoinGecko Analyst key):

    python scripts/demo/record_demo.py --url http://localhost:8000
    python scripts/demo/record_demo.py --url https://your-app.vercel.app --wallet-clip phantom.mp4

Requires: ``pip install -r scripts/demo/requirements-demo.txt``,
``python -m playwright install chromium`` and ffmpeg on PATH.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import re
import shutil
import subprocess
import sys
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Awaitable, Callable

from playwright.async_api import Page, async_playwright

VIEW_W, VIEW_H = 1600, 900
OUT_W, OUT_H, FPS = 1920, 1080, 30
TAIL_SECONDS = 0.6  # silence after each scene's narration

# --------------------------------------------------------------------------- overlay (cursor, highlight, subtitles)

OVERLAY_JS = r"""
(() => {
  if (window.__demo) return;
  const css = document.createElement('style');
  css.textContent = `
    #demo-cursor{position:fixed;z-index:2147483647;width:18px;height:18px;margin:-9px 0 0 -9px;border-radius:50%;
      background:rgba(245,165,36,.85);box-shadow:0 0 0 4px rgba(245,165,36,.25);pointer-events:none;transition:transform .08s}
    #demo-cursor.down{transform:scale(.7)}
    #demo-hl{position:fixed;z-index:2147483646;border:2px solid #f5a524;border-radius:4px;pointer-events:none;
      box-shadow:0 0 0 9999px rgba(0,0,0,.28);transition:all .35s ease;opacity:0}
    #demo-sub{position:fixed;z-index:2147483647;left:50%;bottom:34px;transform:translateX(-50%);max-width:1180px;
      padding:10px 18px;background:rgba(8,10,14,.88);border:1px solid #2a3140;border-radius:6px;color:#f1f3f7;
      font:500 21px/1.35 system-ui,-apple-system,Segoe UI,sans-serif;text-align:center;pointer-events:none;opacity:0;transition:opacity .2s}
    #demo-title{position:fixed;z-index:2147483647;left:24px;top:84px;padding:6px 12px;background:#f5a524;color:#111;
      font:800 13px ui-monospace,Menlo,Consolas,monospace;letter-spacing:.12em;border-radius:3px;pointer-events:none;opacity:0;transition:opacity .3s}
    #demo-card{position:fixed;inset:0;z-index:2147483645;display:flex;flex-direction:column;align-items:center;justify-content:center;
      gap:18px;background:radial-gradient(circle at 50% 40%,#151b26,#07090d 70%);color:#f1f3f7;opacity:0;pointer-events:none;transition:opacity .6s}
    #demo-card h1{margin:0;font:800 54px system-ui,-apple-system,Segoe UI,sans-serif;letter-spacing:-.01em}
    #demo-card p{margin:0;font:500 22px ui-monospace,Menlo,Consolas,monospace;color:#f5a524;letter-spacing:.06em}
    #demo-card small{font:400 16px system-ui,sans-serif;color:#8b93a5}`;
  document.head.appendChild(css);
  for (const id of ['demo-cursor', 'demo-hl', 'demo-sub', 'demo-title', 'demo-card']) {
    const d = document.createElement('div'); d.id = id; document.body.appendChild(d);
  }
  const cur = document.getElementById('demo-cursor');
  document.addEventListener('mousemove', (e) => { cur.style.left = e.clientX + 'px'; cur.style.top = e.clientY + 'px'; }, true);
  document.addEventListener('mousedown', () => cur.classList.add('down'), true);
  document.addEventListener('mouseup', () => cur.classList.remove('down'), true);
  window.__demo = {
    hl(sel) {
      const box = document.getElementById('demo-hl');
      const el = sel && document.querySelector(sel);
      if (!el) { box.style.opacity = 0; return; }
      const r = el.getBoundingClientRect();
      Object.assign(box.style, {left: (r.left - 6) + 'px', top: (r.top - 6) + 'px', width: (r.width + 12) + 'px', height: (r.height + 12) + 'px', opacity: 1});
    },
    sub(text) { const s = document.getElementById('demo-sub'); s.textContent = text || ''; s.style.opacity = text ? 1 : 0; },
    title(text) { const t = document.getElementById('demo-title'); t.textContent = text || ''; t.style.opacity = text ? 1 : 0; },
    card(h, p, small) {
      const c = document.getElementById('demo-card');
      c.innerHTML = h ? `<h1>${h}</h1><p>${p || ''}</p><small>${small || ''}</small>` : '';
      c.style.opacity = h ? 1 : 0;
    },
  };
})();
"""


async def overlay(page: Page) -> None:
    await page.evaluate(OVERLAY_JS)


async def hl(page: Page, selector: str | None) -> None:
    await page.evaluate("(s) => window.__demo && window.__demo.hl(s)", selector)


async def tab(page: Page, name: str) -> None:
    """Open one of the terminal's tabs (edge, matrix, alerts, predictor, history, api)."""
    await page.click(f"#tabs button[data-tab='{name}']")
    await page.evaluate("window.scrollTo({top: 0, behavior: 'smooth'})")
    await page.wait_for_timeout(600)


async def scroll_to(page: Page, selector: str, block: str = "start") -> None:
    await page.evaluate(
        "([s, b]) => { const e = document.querySelector(s); if (e) e.scrollIntoView({behavior: 'smooth', block: b}); }",
        [selector, block],
    )
    await page.wait_for_timeout(900)


async def glide(page: Page, selector: str, dx: float = 0.5, dy: float = 0.5, steps: int = 25) -> bool:
    """Move the (visible) cursor smoothly onto an element."""
    loc = page.locator(selector).first
    try:
        box = await loc.bounding_box(timeout=2000)
    except Exception:
        return False
    if not box:
        return False
    await page.mouse.move(box["x"] + box["width"] * dx, box["y"] + box["height"] * dy, steps=steps)
    return True


# --------------------------------------------------------------------------- spoken formatting (from on-screen values)

def num(text: str | None) -> float | None:
    """Parse '+0.70%', '$4.5K', '−21.0 bps', '81%' into a float; None if absent."""
    if not text:
        return None
    t = text.replace("−", "-").replace(",", "").strip()
    m = re.search(r"-?\+?\d+(\.\d+)?", t)
    if not m:
        return None
    v = float(m.group(0).replace("+", ""))
    if re.search(r"\d\s*K\b", t):
        v *= 1e3
    elif re.search(r"\d\s*M\b", t):
        v *= 1e6
    elif re.search(r"\d\s*B\b", t):
        v *= 1e9
    return v


def say_pct(v: float | None, signed: bool = True) -> str:
    if v is None:
        return "an unknown amount"
    body = f"{abs(v):.2f} percent"
    if not signed:
        return body
    return ("plus " if v > 0 else "minus " if v < 0 else "") + body


def say_usd(v: float | None) -> str:
    if v is None:
        return "an unknown amount"
    if v >= 1e6:
        return f"{v / 1e6:.1f} million dollars"
    if v >= 1e4:
        return f"{round(v / 1e3):,.0f} thousand dollars"
    if v >= 100:
        return f"{v:,.0f} dollars"
    if v >= 1:
        return f"{v:,.2f} dollars"
    return f"{v * 100:.1f} cents"


def say_bps(v: float | None) -> str:
    if v is None:
        return "an unknown number of basis points"
    return ("minus " if v < 0 else "") + f"{abs(v):,.0f} basis points"


def say_list(items: list[str]) -> str:
    items = [i for i in items if i]
    if len(items) <= 1:
        return "".join(items)
    return ", ".join(items[:-1]) + " and " + items[-1]


def speak_ticker(t: str) -> str:
    # "NVDAx" reads better as "N V D A x".
    return " ".join(t[:-1]) + " x" if t.endswith("x") and t[:-1].isupper() else t


# --------------------------------------------------------------------------- scenes

Reader = Callable[[Page], Awaitable[dict]]
Action = Callable[[Page], Awaitable[None]]


@dataclass
class Scene:
    key: str
    title: str
    prepare: Action
    read: Reader
    narrate: Callable[[dict], str]
    perform: Action
    data: dict = field(default_factory=dict)


async def _noop(page: Page) -> None:
    return None


async def _empty(page: Page) -> dict:
    return {}


# 1 · intro -----------------------------------------------------------------

async def intro_prepare(page: Page) -> None:
    await page.evaluate("window.scrollTo({top: 0})")
    await page.evaluate("window.__demo.card('xStocks &amp; RWA Spread Terminal', 'TOKENIZED STOCKS · SOLANA · COINGECKO', 'Long Tail: A CoinGecko API Hackathon on Solana · Trading track')")


async def intro_read(page: Page) -> dict:
    return await page.evaluate("() => ({open: state.session ? state.session.is_open : null, status: state.session ? state.session.status : null})")


def intro_text(d: dict) -> str:
    now = (
        " The US market is open right now."
        if d.get("open") is True
        else " The US market is closed right now."
        if d.get("open") is False
        else ""
    )
    return (
        "Tokenized stocks like NVIDIA's xStock trade around the clock on Solana, but Wall Street is open "
        "only about thirty percent of the week. In between, on-chain prices drift from fair value, and a "
        "trader can't tell a real opportunity from a thin pool. This terminal measures that gap with "
        "CoinGecko and Solana data." + now
    )


async def intro_perform(page: Page) -> None:
    await page.wait_for_timeout(5500)
    await page.evaluate("window.__demo.card(null)")
    await page.wait_for_timeout(700)
    await glide(page, "#session-pill")
    await hl(page, "header.topbar")
    await page.wait_for_timeout(2500)
    await glide(page, "#fee-p75")
    await hl(page, "section.banner")


# 2 · matrix -----------------------------------------------------------------

async def matrix_prepare(page: Page) -> None:
    await hl(page, None)
    await tab(page, "matrix")
    await page.wait_for_selector("#matrix-body tr[data-mint]", timeout=90_000)
    await page.wait_for_timeout(600)


async def matrix_read(page: Page) -> dict:
    return await page.evaluate(
        """() => ({
          threshold: state.threshold,
          rows: state.rows.map(r => ({t: r.ticker, s: r.nav_spread_pct, liq: r.liquidity_usd, flags: r.risk_flags || [], level: r.risk_level})),
        })"""
    )


def matrix_text(d: dict) -> str:
    rows = d.get("rows") or []
    priced = [r for r in rows if r.get("s") is not None]
    thr = d.get("threshold") or 0.5
    parts = [
        f"The spread matrix covers {len(rows)} tokenized stocks, gold and treasury tokens on Solana. It compares "
        "each token's Solana DEX price from GeckoTerminal with CoinGecko's price for the same token."
        if len(rows) > 12 else
        "The spread matrix compares each token's Solana DEX price from GeckoTerminal with CoinGecko's price for "
        "the same token, aggregated across all its venues."
    ]
    thin_said = False
    if priced:
        tradeable = [r for r in priced if r.get("level") != "HIGH"]
        if tradeable:
            w = max(tradeable, key=lambda r: abs(r["s"]))
            parts.append(f"The widest gap on a liquid pool is {speak_ticker(w['t'])}, at {say_pct(w['s'])}.")
        odd = [r for r in priced if "REFERENCE_MISMATCH" in r["flags"]]
        if odd:
            o = max(odd, key=lambda r: abs(r["s"]))
            parts.append(
                f"{speak_ticker(o['t'])} shows {say_pct(o['s'])}. A gap that wide between two prices of the same token "
                "points to a split or a stale link, so it is flagged: check the reference, don't trade it."
            )
            thin_said = True
        thin = [r for r in priced if "THIN_LIQUIDITY" in r["flags"] and "REFERENCE_MISMATCH" not in r["flags"]
                and abs(r["s"]) >= thr]
        if thin and not thin_said:
            t = max(thin, key=lambda r: abs(r["s"]))
            parts.append(
                f"{speak_ticker(t['t'])} shows {say_pct(t['s'])}, but its pool holds only {say_usd(t.get('liq'))}, "
                "so it is flagged thin: risk, not opportunity."
            )
            thin_said = True
    if not thin_said:
        parts.append("Every row carries flags for thin pools, low volume, stale prices and a closed market.")
    return " ".join(parts)


async def matrix_perform(page: Page) -> None:
    await hl(page, "#matrix")
    await glide(page, "#matrix th[data-k='dex_price_usd']")
    await page.wait_for_timeout(1200)
    await glide(page, "#matrix th[data-k='reference_price_usd']")
    await page.wait_for_timeout(1200)
    await glide(page, "#matrix th[data-k='nav_spread_pct']")
    await page.wait_for_timeout(1500)
    await glide(page, "#matrix-body tr:nth-child(3) td:nth-child(6)")
    await page.wait_for_timeout(1500)
    await glide(page, "#matrix-body .rf.h") or await glide(page, "#matrix-body .rf")
    await page.wait_for_timeout(2000)
    await glide(page, "#matrix-body .src a")


# 3 · alerts -----------------------------------------------------------------

async def alerts_prepare(page: Page) -> None:
    await hl(page, None)
    await tab(page, "alerts")
    await page.wait_for_function("!document.querySelector('#al-body .skeleton')", timeout=90_000)


async def alerts_read(page: Page) -> dict:
    return await page.evaluate(
        """() => ({
          thr: document.getElementById('al-thr').value,
          rows: [...document.querySelectorAll('#al-body tr')].filter(tr => tr.querySelector('.sev')).map(tr => ({
            sev: tr.querySelector('.sev').textContent.trim(), t: tr.querySelector('.tkr').textContent.trim()}))
        })"""
    )


def alerts_text(d: dict) -> str:
    rows = d.get("rows") or []
    thr = d.get("thr") or "0.5"
    s = f"Alerts fire when a spread crosses your threshold, here {float(thr):g} percent."
    if rows:
        watch = [r["t"] for r in rows if r["sev"] == "WATCH"]
        s += f" {len(rows)} {'asset is' if len(rows) == 1 else 'assets are'} beyond it now."
        if watch:
            s += (
                f" {say_list([speak_ticker(w) for w in watch])} {'is' if len(watch) == 1 else 'are'} only on watch, "
                "because the data is too thin to trade."
            )
    else:
        s += " Nothing is beyond it at this moment."
    return s + " Turn on desktop alerts, or let a bot poll the endpoint."


async def alerts_perform(page: Page) -> None:
    await hl(page, "#alerts-panel")
    await glide(page, "#al-thr")
    await page.wait_for_timeout(1500)
    for i in (1, 2, 3, 4):
        if await glide(page, f"#al-body tr:nth-child({i}) .sev", steps=15):
            await page.wait_for_timeout(900)
    await glide(page, "#al-notify")  # hover only: clicking would open a permission prompt


# 4/5 · arbitrage -----------------------------------------------------------

def _arb_prepare(size_label: str) -> Action:
    async def prepare(page: Page) -> None:
        await hl(page, None)
        await tab(page, "edge")
        btn = page.locator("#arb-sizes button", has_text=size_label).first
        if "on" not in ((await btn.get_attribute("class")) or ""):
            await btn.click()
        await page.wait_for_function(
            "(lbl) => document.getElementById('arb-meta').textContent.includes('$' + lbl) && !document.getElementById('arb-run').disabled",
            arg=size_label,
            timeout=120_000,
        )
        await page.wait_for_timeout(500)

    return prepare


async def arb_read(page: Page) -> dict:
    return await page.evaluate(
        """() => ({
          meta: document.getElementById('arb-meta').textContent,
          rows: [...document.querySelectorAll('#arb-body tr')].map(tr => {
            const td = tr.querySelectorAll('td'); const st = tr.querySelector('.badge');
            return td.length >= 11 ? {t: td[1].textContent.trim(), net: td[8].textContent.trim(), status: st ? st.textContent.trim() : ''} : null;
          }).filter(Boolean),
          spreads: Object.fromEntries(state.rows.map(r => [r.ticker, r.nav_spread_pct])),
          threshold: state.threshold,
        })"""
    )


def _arb_text(first: bool, size_words: str) -> Callable[[dict], str]:
    def text(d: dict) -> str:
        rows = d.get("rows") or []
        pos = [r for r in rows if r["status"].startswith("ACTIONABLE")]
        parts = []
        if first:
            parts.append(
                "A displayed spread is not a tradeable one. The scanner takes two live Jupiter quotes per asset, and "
                "subtracts pool fees, price impact, the priority fee and a hedge cost."
            )
        if rows:
            kept = str(len(pos)) if pos else "none"
            lead = f"At {size_words}, {kept} of {len(rows)} assets keep a positive net edge"
            if pos:
                top = pos[0]
                lead += f", led by {speak_ticker(top['t'])} at {say_bps(num(top['net']))}"
            parts.append(lead + ".")
        if first:
            thr = d.get("threshold") or 0.5
            spreads = d.get("spreads") or {}
            fakes = [r for r in rows if not r["status"].startswith("ACTIONABLE") and (spreads.get(r["t"]) or 0) >= thr and num(r["net"]) is not None]
            if fakes:
                f = fakes[0]
                parts.append(
                    f"{speak_ticker(f['t'])} shows a {say_pct(spreads[f['t']], signed=False)} premium, but nets "
                    f"{say_bps(num(f['net']))} once you actually trade it."
                )
        else:
            parts.append("Size changes the answer.")
            if any("UNHEDGED" in r["status"] for r in pos):
                parts.append("Edges found while the US market is closed are marked unhedged.")
        return " ".join(parts)

    return text


async def arb_perform(page: Page) -> None:
    await hl(page, "#arb-panel")
    await glide(page, "#arb-sizes")
    await page.wait_for_timeout(1000)
    for i in (1, 2, 3):
        await glide(page, f"#arb-body tr:nth-child({i}) td:nth-child(9)", steps=15)
        await page.wait_for_timeout(1100)
    await glide(page, "#arb-note")


# 6 · predictor ----------------------------------------------------------------

async def pred_prepare(page: Page) -> None:
    await hl(page, None)
    await tab(page, "predictor")
    await page.wait_for_selector("#pred-body tr td.num", timeout=180_000)
    await page.wait_for_timeout(500)


async def pred_read(page: Page) -> dict:
    return await page.evaluate(
        """() => ({
          n: document.getElementById('p-n').textContent, hit: document.getElementById('p-hit').textContent,
          mae: document.getElementById('p-mae').textContent, naive: document.getElementById('p-naive').textContent,
          state: document.getElementById('pred-state').textContent,
          low: [...document.querySelectorAll('#pred-body tr')].filter(tr => tr.querySelector('.c-LOW')).map(tr => tr.querySelector('.tkr') ? tr.querySelector('.tkr').textContent.trim() : '').filter(Boolean),
        })"""
    )


def pred_text(d: dict) -> str:
    s = (
        "While Wall Street is closed, on-chain trading is the only price discovery. The predictor turns it into a "
        "forecast of where each token trades after the next US open, backtested against CoinGecko."
    )
    n, hit, mae, naive = num(d.get("n")), num(d.get("hit")), num(d.get("mae")), num(d.get("naive"))
    if n and hit is not None:
        s += f" Across {n:.0f} sessions it called the direction of the open {hit:.0f} percent of the time"
        if mae is not None and naive is not None:
            s += f", with {mae:.2f} percent average error, against {naive:.2f} for assuming no gap"
        s += "."
    low = d.get("low") or []
    if low:
        s += (
            f" Where it hasn't earned trust, like {say_list([speak_ticker(t) for t in low[:2]])}, confidence is rated low."
        )
    return s


async def pred_perform(page: Page) -> None:
    await hl(page, "#predictor-panel .kpis")
    for k in ("p-n", "p-hit", "p-mae", "p-naive", "p-imp"):
        await glide(page, f"#{k}", steps=15)
        await page.wait_for_timeout(900)
    await hl(page, "#predictor-panel")
    await glide(page, "#pred-body .c-LOW") or await glide(page, "#pred-body tr:nth-child(1)")
    await page.wait_for_timeout(1500)
    await glide(page, "#predictor-panel .note")


# 7 · history -----------------------------------------------------------------

async def hist_prepare(page: Page) -> None:
    await hl(page, None)
    await tab(page, "history")
    await page.wait_for_selector("#hist-svg path", timeout=180_000)
    await page.wait_for_timeout(500)


async def hist_read(page: Page) -> dict:
    return await page.evaluate(
        """() => ({
          asset: document.getElementById('hist-asset').selectedOptions[0]?.textContent.split('·')[0].trim(),
          days: document.querySelector('#hist-days button.on')?.textContent,
          open: document.getElementById('h-open').textContent, closed: document.getElementById('h-closed').textContent,
          x: document.getElementById('h-x').textContent,
        })"""
    )


def hist_text(d: dict) -> str:
    s = (
        "Spread history pairs hourly GeckoTerminal candles with CoinGecko prices, and shades closed-market hours."
    )
    o, c, x = num(d.get("open")), num(d.get("closed")), num(d.get("x"))
    days = num(d.get("days"))
    if o is not None and c is not None and d.get("asset"):
        s += (
            f" For {speak_ticker(d['asset'])} over {days:.0f} days, the average gap was {o:.2f} percent while open "
            f"and {c:.2f} while closed."
        )
        if x is not None and x < 1:
            s += " So spreads did not widen when closed this time, and the tool shows that instead of assuming it."
        elif x is not None and x > 1.2:
            s += f" Closed hours were {x:.1f} times wider, exactly the risk the session clock warns about."
    return s


async def hist_perform(page: Page) -> None:
    await hl(page, "#history-panel")
    box = await page.locator("#hist-svg").bounding_box()
    if box:
        y = box["y"] + box["height"] * 0.5
        await page.mouse.move(box["x"] + box["width"] * 0.1, y, steps=10)
        for i in range(1, 9):
            await page.mouse.move(box["x"] + box["width"] * (0.1 + i * 0.1), y, steps=12)
            await page.wait_for_timeout(700)
    await glide(page, "#h-x")


# 8 · simulator ---------------------------------------------------------------

async def sim_prepare(page: Page) -> None:
    await hl(page, None)
    await page.mouse.move(VIEW_W - 50, 100)
    await page.evaluate("window.scrollTo({top: 0, behavior: 'smooth'})")
    await page.select_option("#sim-asset", value="Xsc9qvGR1efVDFGLrVsmkzv3qi45LTBjeUKSPmx9qEh")  # NVDAx (verified mint)
    await page.locator("#size-chips button", has_text="2,500").click()
    await page.click("#sim-run")
    await page.wait_for_function("!document.getElementById('sim-run').disabled", timeout=90_000)
    await page.wait_for_timeout(400)


async def sim_read(page: Page) -> dict:
    return await page.evaluate(
        """() => { const r = state.lastSim || {}; const fee = (r.priority_fees || {}).estimate || {};
          return {ok: !!r.quote_ok, asset: r.asset, usdc: r.usdc_in, eff: r.effective_price_usd, exec: r.execution_spread_pct,
                  net: r.net_spread_after_costs_pct, impact: r.price_impact_pct, fee_usd: fee.total_fee_usd, signal: r.execution_signal}; }"""
    )


def sim_text(d: dict) -> str:
    s = "Before you trade, the simulator prices a real Jupiter route."
    if d.get("ok"):
        s += (
            f" {say_usd(d.get('usdc'))} into {speak_ticker(d.get('asset') or '')} fills at {say_usd(d.get('eff'))} a share, "
            f"{say_pct(d.get('exec'))} against CoinGecko, with "
            + (f"{say_pct(d.get('impact'), signed=False)} price impact" if (d.get("impact") or 0) >= 0.01 else "almost no price impact")
        )
        if d.get("fee_usd") is not None:
            s += f" and a network fee of about {say_usd(d['fee_usd'])}"
        s += "."
    s += (
        " Connect Phantom or Solflare, and the route becomes a transaction your wallet signs and sends, with no API "
        "key. Swaps above three percent price impact are refused."
    )
    return s


async def sim_perform(page: Page) -> None:
    await hl(page, "#simulator")
    await glide(page, ".verdict")
    await page.wait_for_timeout(1500)
    for i in (1, 3, 4, 7, 9, 10):
        await glide(page, f"#sim-out .kv:nth-of-type({i})", steps=12)
        await page.wait_for_timeout(700)
    await glide(page, "#wallet-btn")


# 9 · agents -----------------------------------------------------------------

async def mcp_prepare(page: Page) -> None:
    await hl(page, None)
    await tab(page, "api")


async def mcp_read(page: Page) -> dict:
    res = await page.evaluate(
        """async () => { const r = await fetch('/mcp', {method: 'POST', headers: {'Content-Type': 'application/json', 'Accept': 'application/json, text/event-stream'},
             body: JSON.stringify({jsonrpc: '2.0', id: 1, method: 'tools/list'})}); const j = await r.json(); return (j.result && j.result.tools || []).length; }"""
    )
    return {"tools": res}


def mcp_text(d: dict) -> str:
    n = d.get("tools")
    count = f"{n} MCP tools" if n else "A remote MCP server"
    return (
        f"Everything here is also an API. {count} give AI agents the spreads, alerts, forecasts, executable edges "
        "and an unsigned swap builder. Add them to Claude, Cursor or VS Code in one command, or run them locally "
        "with uv x. And every asset is a Solana Blink that any wallet can render."
    )


async def mcp_perform(page: Page) -> None:
    if await page.locator("#install").count():
        await hl(page, "#install")
        await glide(page, "#i-cc")
        await page.wait_for_timeout(1500)
        await glide(page, "#i-cu-link")
        await page.wait_for_timeout(1500)
    await hl(page, "#mcp-panel")
    await glide(page, "#mcp-list")
    await page.click("#mcp-list")
    await page.wait_for_timeout(2500)
    await glide(page, "#mcp-call")
    await page.click("#mcp-call")
    await page.wait_for_timeout(3000)
    await glide(page, "#blink-url")


# 10 · outro ------------------------------------------------------------------

async def outro_prepare(page: Page) -> None:
    await hl(page, None)
    await page.evaluate("window.__demo.card('Numbers you can verify. Risk you can see.', 'BUILT ON COINGECKO + SOLANA', 'github.com/butterfly8039-png/solana-rwa-terminal')")
    await page.wait_for_timeout(700)


def outro_text(_: dict) -> str:
    return (
        "Every number links back to its CoinGecko or GeckoTerminal source. Numbers you can verify, risk you can see. "
        "Built on CoinGecko and Solana."
    )


SCENE_ORDER = {
    # Trading track: lead with what a trader can execute.
    "trading": ["intro", "arb_2500", "arb_10000", "matrix", "alerts", "predictor", "history", "simulator", "agents", "outro"],
    # Analytics track: lead with what a reader studies.
    "analytics": ["intro", "matrix", "history", "predictor", "alerts", "arb_2500", "arb_10000", "simulator", "agents", "outro"],
}


def build_scenes(order: str = "trading") -> list[Scene]:
    scenes = {
        "intro": Scene("intro", "", intro_prepare, intro_read, intro_text, intro_perform),
        "matrix": Scene("matrix", "SPREAD MATRIX", matrix_prepare, matrix_read, matrix_text, matrix_perform),
        "alerts": Scene("alerts", "ALERTS", alerts_prepare, alerts_read, alerts_text, alerts_perform),
        "arb_2500": Scene("arb_2500", "EXECUTABLE EDGE", _arb_prepare("2,500"), arb_read, _arb_text(True, "2,500 dollars"), arb_perform),
        "arb_10000": Scene("arb_10000", "EXECUTABLE EDGE", _arb_prepare("10,000"), arb_read, _arb_text(False, "10,000 dollars"), arb_perform),
        "predictor": Scene("predictor", "NEXT-OPEN PREDICTOR", pred_prepare, pred_read, pred_text, pred_perform),
        "history": Scene("history", "SPREAD HISTORY", hist_prepare, hist_read, hist_text, hist_perform),
        "simulator": Scene("simulator", "JUPITER + WALLET", sim_prepare, sim_read, sim_text, sim_perform),
        "agents": Scene("agents", "MCP + BLINKS", mcp_prepare, mcp_read, mcp_text, mcp_perform),
        "outro": Scene("outro", "", outro_prepare, _empty, outro_text, _noop),
    }
    return [scenes[k] for k in SCENE_ORDER[order]]


# --------------------------------------------------------------------------- audio

def ffprobe_duration(path: Path) -> float:
    out = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "default=nw=1:nk=1", str(path)],
        capture_output=True, text=True, check=True,
    )
    return float(out.stdout.strip())


async def tts(text: str, path: Path, voice: str, rate: str, engine: str) -> float:
    if engine == "edge":
        import edge_tts  # imported lazily so --tts silent works without it

        await edge_tts.Communicate(text, voice, rate=rate).save(str(path))
    else:  # silent placeholder, ~2.6 words per second, for dry runs
        secs = max(2.0, len(text.split()) / 2.6)
        subprocess.run(
            ["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "anullsrc=r=48000:cl=stereo", "-t", f"{secs:.2f}", str(path)],
            check=True,
        )
    return ffprobe_duration(path)


def split_sentences(text: str) -> list[str]:
    return [s.strip() for s in re.split(r"(?<=[.!?])\s+", text) if s.strip()]


async def subtitles(page: Page, text: str, duration: float, t_scene: float, srt: list) -> None:
    """Show the narration sentence by sentence, timed by length, and log it for the .srt."""
    sentences = split_sentences(text)
    total = sum(len(s) for s in sentences) or 1
    t = 0.0
    for s in sentences:
        d = duration * len(s) / total
        srt.append((t_scene + t, t_scene + t + d, s))
        await page.evaluate("(x) => window.__demo.sub(x)", s)
        await asyncio.sleep(d)
        t += d
    await page.evaluate("window.__demo.sub('')")


# --------------------------------------------------------------------------- video assembly

def fmt_srt(t: float) -> str:
    ms = int(round(t * 1000))
    h, ms = divmod(ms, 3_600_000)
    m, ms = divmod(ms, 60_000)
    s, ms = divmod(ms, 1000)
    return f"{h:02}:{m:02}:{s:02},{ms:03}"


VENC = ["-c:v", "libx264", "-preset", "medium", "-crf", "20", "-pix_fmt", "yuv420p", "-r", str(FPS)]
AENC = ["-c:a", "aac", "-b:a", "160k", "-ar", "48000", "-ac", "2"]
SCALE = f"scale={OUT_W}:{OUT_H}:force_original_aspect_ratio=decrease:flags=lanczos,pad={OUT_W}:{OUT_H}:(ow-iw)/2:(oh-ih)/2:color=0x07090d,setsar=1"


def cut_segment(raw: Path, start: float, end: float, audio: Path, out: Path) -> None:
    dur = end - start
    subprocess.run(
        ["ffmpeg", "-v", "error", "-y", "-ss", f"{start:.3f}", "-t", f"{dur:.3f}", "-i", str(raw), "-i", str(audio),
         "-filter_complex", f"[0:v]{SCALE}[v];[1:a]apad,atrim=0:{dur:.3f}[a]", "-map", "[v]", "-map", "[a]",
         *VENC, *AENC, "-t", f"{dur:.3f}", str(out)],
        check=True,
    )


def normalise_clip(clip: Path, out: Path) -> None:
    has_audio = bool(
        subprocess.run(["ffprobe", "-v", "error", "-select_streams", "a", "-show_entries", "stream=index", "-of", "csv=p=0", str(clip)],
                       capture_output=True, text=True).stdout.strip()
    )
    cmd = ["ffmpeg", "-v", "error", "-y", "-i", str(clip)]
    if has_audio:
        cmd += ["-filter_complex", f"[0:v]{SCALE}[v]", "-map", "[v]", "-map", "0:a:0"]
    else:
        cmd += ["-f", "lavfi", "-i", "anullsrc=r=48000:cl=stereo", "-filter_complex", f"[0:v]{SCALE}[v]", "-map", "[v]", "-map", "1:a", "-shortest"]
    subprocess.run(cmd + [*VENC, *AENC, str(out)], check=True)


def concat(parts: list[Path], out: Path, workdir: Path) -> None:
    lst = workdir / "concat.txt"
    lst.write_text("".join(f"file '{p.resolve().as_posix()}'\n" for p in parts), encoding="utf-8")
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "concat", "-safe", "0", "-i", str(lst), "-c", "copy", "-movflags", "+faststart", str(out)], check=True)


# --------------------------------------------------------------------------- main

async def record(args: argparse.Namespace) -> None:
    out_dir = Path(args.out).resolve()
    work = out_dir / "work"
    work.mkdir(parents=True, exist_ok=True)
    scenes = build_scenes(args.order)
    if args.only:
        keep = set(args.only.split(","))
        scenes = [s for s in scenes if s.key in keep]

    timeline: list[dict[str, Any]] = []
    srt: list[tuple[float, float, str]] = []

    async with async_playwright() as p:
        launch: dict[str, Any] = {"headless": not args.headed}
        if args.browser_path:
            launch["executable_path"] = args.browser_path
        browser = await p.chromium.launch(**launch)
        ctx = await browser.new_context(
            viewport={"width": VIEW_W, "height": VIEW_H},
            record_video_dir=str(work),
            record_video_size={"width": VIEW_W, "height": VIEW_H},
            color_scheme="dark",
        )
        page = await ctx.new_page()
        t0 = time.monotonic()  # video time zero (recording starts with the page)
        if args.fake_time:
            await page.clock.install(time=datetime.fromisoformat(args.fake_time.replace("Z", "+00:00")))
        print(f"Opening {args.url} ...")
        await page.goto(args.url, wait_until="domcontentloaded")
        await page.wait_for_function("typeof state !== 'undefined' && state.rows.length > 0", timeout=120_000)
        await overlay(page)
        await page.mouse.move(VIEW_W / 2, VIEW_H / 2)

        out_t = 0.0  # position in the final edited video
        for i, sc in enumerate(scenes, 1):
            print(f"[{i}/{len(scenes)}] {sc.key}: preparing...")
            await page.evaluate("(t) => window.__demo.title(t)", sc.title or None)
            await sc.prepare(page)
            sc.data = await sc.read(page)
            text = sc.narrate(sc.data)
            audio = work / f"{i:02d}_{sc.key}.mp3"
            dur = await tts(text, audio, args.voice, args.rate, args.tts)
            print(f"    narration {dur:.1f}s: {text}")

            start = time.monotonic() - t0
            perf = asyncio.create_task(sc.perform(page))
            await subtitles(page, text, dur, out_t, srt)
            try:
                await asyncio.wait_for(perf, timeout=30)
            except asyncio.TimeoutError:
                print("    (on-screen actions ran long; cut at narration end)")
            except Exception as exc:  # a missing element must not kill the recording
                print(f"    (on-screen action skipped: {exc.__class__.__name__})")
            await asyncio.sleep(TAIL_SECONDS)
            end = time.monotonic() - t0
            end = min(end, start + dur + 4.0)
            timeline.append({"scene": sc.key, "start": round(start, 3), "end": round(end, 3), "audio": audio.name,
                             "narration": text, "data_read_from_page": sc.data,
                             "read_at_utc": datetime.now(timezone.utc).isoformat(timespec="seconds")})
            out_t += end - start
            if sc.key == "simulator" and args.wallet_clip:
                out_t += ffprobe_duration(Path(args.wallet_clip))

        await page.wait_for_timeout(300)
        video = page.video
        await ctx.close()
        raw = Path(await video.path())
        await browser.close()

    print("Cutting and joining scenes with ffmpeg...")
    parts: list[Path] = []
    for i, seg in enumerate(timeline, 1):
        part = work / f"seg_{i:02d}.mp4"
        cut_segment(raw, seg["start"], seg["end"], work / seg["audio"], part)
        parts.append(part)
        if seg["scene"] == "simulator" and args.wallet_clip:
            clip = work / "wallet_clip.mp4"
            normalise_clip(Path(args.wallet_clip), clip)
            parts.append(clip)
    final = out_dir / "demo.mp4"
    concat(parts, final, work)

    (out_dir / "demo.srt").write_text(
        "".join(f"{n}\n{fmt_srt(a)} --> {fmt_srt(b)}\n{s}\n\n" for n, (a, b, s) in enumerate(srt, 1)), encoding="utf-8"
    )
    (out_dir / "narration.json").write_text(
        json.dumps({"url": args.url, "voice": args.voice, "tts": args.tts, "scenes": timeline}, indent=2, default=str),
        encoding="utf-8",
    )
    if not args.keep_work:
        shutil.rmtree(work, ignore_errors=True)
    print(f"\nDone: {final}  ({ffprobe_duration(final):.0f}s)\n      {out_dir / 'demo.srt'}\n      {out_dir / 'narration.json'} (every number read, with time)")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--url", default="http://localhost:8000", help="Running terminal (local or deployed)")
    ap.add_argument("--out", default="demo-output", help="Output folder")
    ap.add_argument("--voice", default="en-US-AndrewNeural", help="edge-tts voice, e.g. en-US-AriaNeural, en-GB-RyanNeural")
    ap.add_argument("--rate", default="+6%", help="Speaking rate for edge-tts, e.g. +8%% to shorten the video")
    ap.add_argument("--tts", choices=("edge", "silent"), default="edge", help="'silent' = dry run without a voice")
    ap.add_argument("--wallet-clip", help="Your own screen recording of the Phantom signing, spliced in after the simulator")
    ap.add_argument("--order", choices=tuple(SCENE_ORDER), default="trading", help="Scene order for the track you enter")
    ap.add_argument("--only", help="Comma-separated scene keys to record (for quick tests)")
    ap.add_argument("--browser-path", help="Use an installed Chrome/Chromium instead of Playwright's download")
    ap.add_argument("--headed", action="store_true", help="Show the browser while recording")
    ap.add_argument("--keep-work", action="store_true", help="Keep the raw recording and per-scene files")
    ap.add_argument("--fake-time", help=argparse.SUPPRESS)  # test harness only: replayed data needs a frozen clock
    args = ap.parse_args()
    if not shutil.which("ffmpeg") or not shutil.which("ffprobe"):
        sys.exit("ffmpeg and ffprobe must be on PATH (Windows: winget install Gyan.FFmpeg · macOS: brew install ffmpeg).")
    if args.wallet_clip and not Path(args.wallet_clip).is_file():
        sys.exit(f"--wallet-clip not found: {args.wallet_clip}")
    asyncio.run(record(args))


if __name__ == "__main__":
    main()
