---
name: daily-chart-scanner
description: Skill for reading Daily (1-day) charts on TradingView using the watchlist extracted from forex_list.json (~/tradingview-mcp/forex_list.json), scanning TAT trend bars, market structure (Bullish, Bearish, Squeeze, Expand), and TAT signals, and evaluating setups against the Retest Execution concept.
license: MIT
metadata:
  author: AI Trading Team
  version: "1.0.0"
  tags:
    - tradingview
    - daily-scanner
    - watchlist
    - retest-execution
---

# Daily Chart Scanner & Watchlist Skill

This skill defines the standardized protocol for scanning Daily (1-day / 1440-minute) charts on TradingView by extracting the active watchlist from `~/tradingview-mcp/forex_list.json`, capturing TAT trend indicators, ZigZag market structures, and TAT signals, and filtering candidates against the **Retest Execution** concept.

---

## 📋 1. Watchlist & Configuration Source

The active watchlist and scanning configuration are driven dynamically by `/Users/chriseah/tradingview-mcp/forex_list.json`:

- **Watchlist**: Extracted from `forex_list.json` — the user-curated list the Daily Brief actually scans, covering Forex, Commodities, Indices, Crypto and selected US Equities. It is a complete drop-in rules file (same schema as `rules.json`), so it is passed straight to `tv brief -r`. `rules.json` remains the 88-instrument master superset used by the Weekly brief and other scans.
- **Timeframe**: Fixed to **`D`** (Daily / 1-day resolution).
- **Bias Criteria**:
  - `🟢 Bullish`: TAT `Up Trend` is active (1.0).
  - `🔴 Bearish`: TAT `Down Trend` is active (-1.0).
  - `⚪ Neutral`: Neither trend bar is active.

---

## ⚡ 2. Execution Protocol

To run a Daily chart scan:

1. **Verify TradingView CDP Connection & Reset Protocol**:
   - Run `bash ~/tradingview-mcp/scripts/launch_tv_debug_mac.sh` to ensure TradingView Desktop is running with Chrome DevTools Protocol enabled on port 9222.
   - For every symbol scanned, reset chart scale for Daily resolution (`chart_set_timeframe` = `1D`).

2. **Execute Master Daily Brief Generator**:
   - Run `python3 scripts/generate_daily_brief.py` via `run_command`.
   - This master script automatically:
     1. Runs a live `tv brief` scan of `~/tradingview-mcp/forex_list.json` (the curated list, not the `rules.json` superset), converts it via `scripts/build_daily_bias.py` into `~/tradingview-mcp/daily_brief/{date}.json`, then runs `scripts/tat_currency_strength.py` to derive Currency Strength from ZigZag Daily-chart structure and render `wiki/notes/currency-strength.md` + `wiki/images/currency-strength-graph.svg` (replaces the retired `currency-strength-tracker` marketsmadeclear scrape).
     2. Runs the 4H + 1H TAT Alert Confluence review (`binni_alert_analysis.py --timeframe 3tf --no-daily`).
        The Daily alert sheet is deliberately excluded — that timeframe is owned by the `daily-signal-tracker` (Daily Signals) skill.
     3. Runs the D-R-H-R Short-Term Trading Scanner (`scan_drhr_setups.py`).
     3b. Runs `scripts/watchlist_signals.py --capture`, which reads the `daily_brief/{date}.json` from step 1 for
         signal state (no extra scan) and batch-captures one Daily chart per instrument in
         `~/tradingview-mcp/forex_list.json` — one TradingView session for the whole batch, per the Batch Session
         Rule — rendering the **Daily Watchlist Charts** gallery. Labels carry no timestamp, so this is standing
         state, not a fresh-signal feed. Slowest step: ~20 min for ~70 charts.
     3c. (Saturdays only, not part of this script.) At 08:15 SGT (11:00 retry) the separate
         `scripts/weekly_watchlist_review.py` launchd job inserts a chart-only **Weekly Watchlist Charts**
         section (one Weekly chart per `forex_list.json` instrument) after the Daily gallery. A same-day
         rerun of `generate_daily_brief.py` drops it; rerun that script afterwards (see AGENTS.md, Weekly
         Watchlist Review Rule).
     4. Captures a live TradingView chart screenshot using `./scripts/capture_tv_chart.sh` for the top D-R-H-R setup (if any) and saves it to `wiki/images/`.
     5. Assembles and writes the complete Daily Brief report to `wiki/reports/daily_brief/YYYY-MM-DD.md`.


3. **Output Files & Screenshot Storage**:
   - Markdown Report: `/Users/chriseah/obsidian/wiki-trades/wiki/reports/daily_brief/YYYY-MM-DD.md`
   - Structured JSON: `/Users/chriseah/obsidian/wiki-trades/wiki/reports/daily_brief/YYYY-MM-DD.json`
   - Chart Screenshots: Captured via `./scripts/capture_tv_chart.sh` and stored directly in `/Users/chriseah/obsidian/wiki-trades/wiki/images/<symbol>_<timeframe>_chart.png` (embedded in Daily Brief reports using relative path `../../images/<symbol>_<timeframe>_chart.png`).
   - Saturday Weekly gallery charts: `wiki/images/YYMMDD-HHMMSS_<symbol>_w_chart.png`, embedded in the same brief by `weekly_watchlist_review.py`.


---

## 🎯 3. Retest Execution Filter Rules

Once the Daily brief data is captured, evaluate candidate setups against the **Retest Execution** principles (`wiki/concepts/retest-execution.md`):

### 🟢 Bullish Retest Candidates
- **Structure**: Market structure is in `Squeeze` or `Bearish` pullback into support.
- **TAT Signal**: Reversal signal triggered (`↑SBull`, `LBull`, or `⬤OptBull`).
- **Risk Scale**: Price is at **Level 1–2** on the 1-to-10 scale (at or near support bottom).

### 🔴 Bearish Retest Candidates
- **Structure**: Market structure is in `Squeeze` or `Bullish` retracement into resistance.
- **TAT Signal**: Reversal signal triggered (`↓LBear`, `SBear`, or `⬤OptBear`).
- **Risk Scale**: Price is at **Level 9–10** on the 1-to-10 scale (at or near resistance top).

---

## 📊 4. Report Delivery Structure

When generating the Daily Brief and reporting results to the user:
1. **Summary of Daily Changes**: Highlight any structural shifts or new TAT signals since yesterday.
2. **Currency Strength Scoreboard & Trend Graph (Mandatory)**: 
   - Execute `python3 scripts/tat_currency_strength.py` (requires `~/tradingview-mcp/daily_brief/{today}.json` to exist — run a live `tv brief` scan + `scripts/build_daily_bias.py` first if it doesn't) to ensure the latest ZigZag-structure-derived Currency Strength readings and SVG trend graph are generated.
   - Present the full **Currency Strength Table** (Scores, Trend Biases, and Suggested Pairs).
   - Embed the **Currency Strength Trend Graph (SVG)** (`![Currency Strength Trend Graph](../../images/currency-strength-graph.svg)`).
3. **Top Retest Trade Candidates**: Highlight symbols meeting the Daily Retest Execution filter rules with entry zones and risk-scale levels.

