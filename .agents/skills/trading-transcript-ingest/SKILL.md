---
name: trading-transcript-ingest
description: Standardized skill for ingesting market session transcripts (AHH Access Time, TAW Pro, Weekly Review, TAR Session) into the trading wiki, enforcing strict instrument naming conventions, key level extraction, directional bias, and technical rule capture.
license: MIT
metadata:
  author: AI Trading Team
  version: "1.1.0"
  tags:
    - trading
    - transcript
    - wiki
    - ingest
---

# Transcript Ingest Skill

This skill defines the precise protocol for ingesting market session transcripts (such as *AHH Access Time*, *TAW Pro*, *Weekly Review*, and *TAR Session*) into the personal LLM Trading Wiki (`wiki/`).

---

## 🎯 Trader Persona & Objectives

As a trader, you are actively analyzing transcripts to extract **actionable trading opportunities**.

For every ingested transcript, you must identify and extract:
1. **Instruments Traded**: Forex, Commodities, Indices, Crypto, or Stocks.
2. **Key Levels**: Specific numerical prices, TAT levels, Support/Resistance boundaries, and Wash & Rinse lines (Magenta/Green/Orange).
3. **Direction of Trade**: Long (Bullish), Short (Bearish), or Neutral / Watchlist pending breakout. List them in numbered bullet form.
4. **Multi-Timeframe Context**: Cross-reference lower-timeframe entry setups (e.g. H1 short/long) with higher-timeframe structural boundaries (e.g. H4 or Daily support/resistance for TP targets).
5. **Technical Trading Rules Emphasized**: Any technical trading rules emphasized must be added to the bottom.

---

## 🏷️ Mandatory Instrument & Terminology Conventions

All extracted text and wiki pages MUST strictly follow these normalization rules:

### 1. Instrument Formatting
* **Remove slashes**: Always write forex, crypto, and commodities pairs without slashes (e.g. `EURUSD`, not `EUR/USD`).
* **Crypto Formatting**: All crypto instruments MUST end with `USD` (e.g., `BTCUSD`, `ETHUSD`, `SOLUSD`).
* **Wiki Linking**: Wrap ALL instrument references in double square brackets: e.g., `[[EURUSD]]`, `[[BTCUSD]]`, `[[XAUUSD]]`, `[[USOIL]]`, `[[DXY]]`, `[[HSI]]`, `[[CN50]]`.
* **Spoken Nickname Translation**:
  * "Aussie" -> `AUD` (e.g., "Aussie dollar" -> `[[AUDUSD]]`, "Aussie Cad" -> `[[AUDCAD]]`, "Aussie Yen" -> `[[AUDJPY]]`)
  * "Kiwi" -> `NZD` (e.g., "Kiwi dollar" -> `[[NZDUSD]]`, "Kiwi Cad" -> `[[NZDCAD]]`)
  * "Pound" or "Sterling" -> `GBP` (e.g., "Pound dollar" -> `[[GBPUSD]]`, "Pound Cad" -> `[[GBPCAD]]`, "Pound Aussie" -> `[[GBPAUD]]`)
  * "Yen" -> `JPY` (e.g., "Aussie Yen" -> `[[AUDJPY]]`, "Pound Yen" -> `[[GBPJPY]]`)
  * "Loonie" or "Cad" -> `CAD`
  * "Swissy" -> `CHF`

### 2. Technical Terms, Wash Lines & TAT Prefixes
* **TAT Uniformity**: If spoken text mentions `tad`, `tat`, or `ted`, standardize and refer to it as **TAT**.
* **Wash Lines**:
  * `Day Buy` = Daily Buy Wash Line (Magenta Line).
  * `Day Sell` = Daily Sell Wash Line (Green Line).
  * `Wk Buy` = Weekly Buy Wash Line.
  * `Wk Sell` = Weekly Sell Wash Line.
* **TAT Level Prefixes & Timeframe Suffixes**:
  * `MajD` = Major Daily TAT Level.
  * `MinD` = Minor Daily TAT Level.
  * **First Retracement**: `MajD/MinD <Price> FiRet m15/h1/h4/D/W/M` (15m, 1h, 4h, Daily, Weekly, Monthly).
  * **Support / Resistance**: `MajD/MinD <Price> Sup/Res m15/h1/h4/D/W` (15m, 1h, 4h, Daily, Weekly).
  * **Take Profit**: `TP : <Price>` (e.g. `TP : 1.64055`).
  * **TAT Alerts**: `OptBull` (Optimal Bull), `LBull` (Large Bull), `SBull` (Small Bull), `OptBear` (Optimal Bear), `LBear` (Large Bear), `SBear` (Small Bear).
* **Proprietary Color Coding**:
  * *Magenta lines* = Buy setup wash lines (`Day Buy` / `Wk Buy`).
  * *Green lines* = Sell setup wash lines (`Day Sell` / `Wk Sell`).
  * *Orange lines* = Retracement / turning points.

---

## 📋 Standardized Ingest Document Template

Every transcript ingested produces a source summary page following this structure. **AHH Access Time, AHH Session, TAW Pro and Weekly Review** notes go in `wiki/AHH Session Notes/<YYYY-MM-DD-slug>.md`; other transcript types (TAR Session, etc.) go in `wiki/sources/`. If the user supplies a YouTube link, add `youtube_url:` to the frontmatter and a `**YouTube Video**` (or `**YouTube Live**`) line under the presenter header. Fireflies labels every speaker "Binni Ong"; name the presenter from the audio (Binni or Pauline) in a `> **Presenter**:` header line.

```markdown
---
date: YYYY-MM-DD
title: "Session Title"
type: transcript
audio_file: raw/recordings/YYYY-MM-DD-session-title.mp3
youtube_url: https://www.youtube.com/watch?v=...   # only when the user supplies a link
---

# Session Summary: <Session Title> (<Date>)

## Executive Summary
One-line summary of market sentiment and core focus for the session.

## 📈 Trading Opportunities
1. **[[INSTRUMENT]]**
   - **Direction**: Long / Short / Watch
   - **Key Levels**: Support (e.g. 1.0850), Resistance (e.g. 1.0920), TAT Level (e.g. 1.0880)
   - **Timeframe & Setup**: Detail on H1 entry setup, H4/Daily structural boundaries, Wash & Rinse lines.
2. **[[INSTRUMENT]]**
   ...

## 🔍 Multi-Timeframe Context
- Summary of how lower timeframe setups align with higher timeframe S/R boundaries for Take Profit & Stop Loss management.

## 📐 Technical Trading Rules Emphasized
- Bulleted list of rules, entry criteria (e.g. "1+1 confirmation"), risk management guidelines, and trade management advice discussed in the session.
```

---

## 🔄 Bookkeeping Discipline (Executed on Every Ingest)

1. **Source Summary**: File in `wiki/sources/<YYYY-MM-DD-slug>.md`.
2. **Entity Integration**: Create or update entity pages in `wiki/entities/<instrument-slug>.md` for every instrument mentioned (e.g., `wiki/entities/btcusd.md`, `wiki/entities/eurusd.md`).
3. **Concept Integration**: Update trading methodology concept pages in `wiki/concepts/` (e.g. `tat.md`, `wash-and-rinse.md`, `support-and-resistance.md`) with any new rules or nuances discussed.
4. **Log Operation**: Append entry to `wiki/log.md` via `python scripts/append_log.py --path . --action ingest --title "<Session Title>"`.
5. **Update Index**: Update `wiki/index.md` via `python3 scripts/update_index.py --category sources --title "<Session Title>" --page-path "wiki/sources/<slug>.md" --summary "<Summary>"`.
6. **Rewrite Hot Cache**: Fully rewrite `wiki/hot.md` with the updated vault state, active knowledge, and open work items.
7. **Extract Binni's calls into the case store** (added 2026-11-02; AHH Access Time, AHH Session, TAW Pro, Weekly Review, 3TT and TAR Session notes): follow `.agents/skills/signal-judge/reference/case-extraction.md`, writing `scripts/signal_judge_runs/cases_<note-stem>.json`, then run `python3 scripts/signal_cases.py add --presenter <binni|pauline|unknown> --note "<note path>" --file <that file>` (the presenter comes from the note header you just wrote). On exit 0 run `python3 scripts/signal_cases.py score` and delete the staged file; on exit 2/3/6 keep the staged file and say so in the ingest summary; mention any `cases_<stem>.rejects.json` count. This step runs before the Fireflies deletion below, and its failure does not block the deletion. Writes happen only on the Mac mini (exit 6 elsewhere). See the `signal-judge` skill.

8. **Video validation (optional, added 2026-12-02; do it when the user supplies a YouTube link or an MP4, or asks to validate the method)**: transcripts garble prices and pair names, but the recording shows her charts. Run `python3 scripts/video_frames.py <youtube-url-or-mp4> --at <mm:ss…> --fireflies --offset <secs> --out <scratchpad-dir>` and read the frames with the Read tool. It needs no system ffmpeg (a bundled one installs once into `~/.cache/wiki-trades/video/venv`) and caches the 720p stream under `~/.cache/wiki-trades/video/<id>/` (first run about 3 min for 40 min of video). Procedure:
   - **Calibrate the offset first**: take two or three frames, read the subtitles (or the clock overlay) and match each to a Fireflies line (video time = Fireflies time − offset). It was 306 s for the 2026-12-02 TAW Pro, 228 s for the 2026-12-01 Access Time and about 322 s for the 2026-11-30 one (the video starts roughly 4 to 5 minutes after the Fireflies zero; the gap differs every time); **do not estimate it from the duration gap** (that guess, 285 s, was 57 s off). Re-check after a gap, and take frames 10–20 s after a topic starts because the chart lags the subtitle when she switches symbols.
   - **Check the chart title before trusting a spoken pair**: 2026-12-02 "Aussie dollar versus the cat" was a USD/CAD chart. Fix the note, the entity pages and the case store if the video changes a pair.
   - **Pull the exact levels** (TAT labels `MinD/MajD … Res/Sup/FiRet`, `TP`, spot, trend markers, the watchlist prices on the right) for each instrument she calls, and use them to resolve garbled numbers. Record what is inferred rather than seen.
   - **Do not start a TradingView batch while a scheduled slot is running.** The TAT Combined slots (07:01, 10:01, 14:01, 18:01, 22:01 SGT; one hour earlier in US daylight saving) run several TradingView batches back to back for about 30 to 40 minutes (Signal Judge, My-Watchlist 4H sweep, 4H currency strength scan), and the lock is free between steps, so `tv_session.sh start` can succeed in a gap and then collide. On 2026-12-02 22:08 my reads landed on a chart the sweep was driving (symbols came back as `GBPNZD 240`) and my `stop` closed TradingView under the run. Before `tv_session.sh start`, run `ps -eo etime,command | grep 'claude --plugin-dir'` and look for a session younger than 45 minutes started at a slot hour; if there is one, do the frame work first and run the price checks after it ends. `tv_bars.py` warns when the chart did not switch ("chart: ... did not switch"): treat that as a collision, stop, and do not call `tv_session.sh stop`.
   - **Spot-check her stated trades against TradingView (Eightcap) bars, not Yahoo**: start one batch session (`./scripts/tv_session.sh start`), run `python3 scripts/tv_bars.py <dir> SYMBOL@60 SYMBOL@240 SYMBOL@D TVC:DXY@60 NASDAQ:TSLA@D …` (a bare symbol is Eightcap; use `EXCHANGE:SYMBOL` for DXY and stocks) (300 bars per call; 4H or D for older episodes), then `./scripts/tv_session.sh stop` (not in the 30–45 min after a TAT slot, nor Saturdays 08:15–08:45 / 11:00–11:30 SGT, when the Weekly Watchlist Review sweep runs). It is the feed her charts and the TAT labels use: on 2026-12-02 Yahoo gave gold futures about 27 too high, daily bars on a different roll, and a wrong stop-out on CHFJPY. Check that video spot prices match the TradingView bars at the same minute before trusting the rest. Compute entry/stop/target reached, stop survival and R from her stated levels; state plainly that one session tests her claims, not the method's edge, and never invent an entry she did not state.
   - **Forward-test the session when it is recent** (same day or the next): for each call she made near the end, compare the bars from the session end to now (did the pullback she waited for come, did the level she named trigger, are her live trades in profit or against her). Report no-trade/wait calls and live trades separately, and say how many hours it covers.
   - **Write it into the note** as a `## 🎥 Video Validation` section before `## Notable Quotes` (what the charts confirm, the price-data checks, a one-paragraph method read) and embed at most a few frames (`wiki/images/YYMMDD-taw-pro-<symbol>-<tf>-frame.jpg`, plain alt text, relative path `../images/…` from `wiki/AHH Session Notes/`). Update the entity pages, the Open Questions of this and earlier notes the video resolves, and log it (`append_log.py --action update`). If a pair changed, re-run step 7 with `--replace` (a note already extracted refuses a second `add`).
   - **Retro-fit a note that was ingested without a video** (the Fireflies transcript is already deleted): the note and `raw/<date>-…md` remain, so run this step against the existing note, add `youtube_url:` and the header link, and fix Open Questions it resolves.
   - If the user gave an MP4, archive it to `/Users/chriseah/pCloud Drive/4 Archives/Fireflies Recordings/` (verify with `cmp`) and then remove it from `raw/inbox/`.

---

## 🗑️ Post-Ingest Deletion Protocol

- **Deletion Timing**: Deletion from Fireflies.ai cloud MUST only take place AFTER the entire ingestion process (source summary creation, entity/concept page updates, log appending, index updating, hot cache rewriting, and the step-7 case extraction attempt) is fully completed and verified.
- **No Permission Prompt (2026-10-20)**: NEVER delete during fetch or mid-ingest. Once ingestion is complete, run `python3 scripts/fetch_fireflies.py --delete-id <ID>` as the final step without asking the user; the verified pCloud archive is the gate. Then `ls` the pCloud folder to confirm the MP3 is there with a matching size, log the deletion (`append_log.py --action delete`), and report it.
- **Archive-first (2026-10-14)**: `--delete-id` now downloads the MP3 if needed, copies it to the pCloud archive (`/Users/chriseah/pCloud Drive/4 Archives/Fireflies Recordings`), verifies it is there, and only then deletes from Fireflies and removes the local copy. If the archive is not confirmed it aborts without deleting. Fetch with audio (do not use `--skip-audio`) for sessions you plan to archive, and check the pCloud folder afterwards.
