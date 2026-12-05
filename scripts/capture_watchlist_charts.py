#!/usr/bin/env python3
"""Batch-capture one chart screenshot per symbol in a watchlist JSON file, at a
given timeframe, and emit a ready-to-paste markdown section.

Generic sibling to scripts/watchlist_signals.py: that script joins a watchlist
against the Daily Brief's Daily-only signal/bias scan and renders a gallery with
signal/structure/bias captions. This script has no signal/bias dependency — it
just captures a chart per watchlist symbol at --timeframe, for workflows (e.g.
the My-Watchlist 4H Screenshot Rule, see AGENTS.md) that need a plain screenshot
sweep of a watchlist rather than a signal-state gallery. Also imported by
portfolio_snapshot.py and weekly_watchlist_review.py; capture_charts() takes
opt-in strict/deadline/capture_timeout guards (see its docstring) that only the
weekly review uses.

Usage:
    python3 scripts/capture_watchlist_charts.py --watchlist ~/tradingview-mcp/my_watchlist.json --timeframe 4H
    python3 scripts/capture_watchlist_charts.py --watchlist ~/tradingview-mcp/my_watchlist.json --timeframe 4H --heading "My-Watchlist 4H Chart Screenshots"
"""

import argparse
import contextlib
import datetime
import json
import os
import signal
import subprocess
import sys
from pathlib import Path

WIKI_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(Path(__file__).resolve().parent))
from binni_alert_analysis import normalize_symbol  # noqa: E402

IMAGE_DIR = WIKI_ROOT / "wiki" / "images"


def load_watchlist(path):
    data = json.loads(Path(path).expanduser().read_text(encoding="utf-8"))
    return data["watchlist"] if isinstance(data, dict) else data


def _run_capture(cmd, wait):
    """Run one capture_tv_chart.sh call in its own process group and kill the
    whole group if it outlives `wait` seconds. Returns True if it finished.
    (TradingView itself is launched detached, so the kill can't take it down.)"""
    p = subprocess.Popen(cmd, cwd=WIKI_ROOT, stdout=subprocess.DEVNULL,
                         stderr=subprocess.DEVNULL, start_new_session=True)
    try:
        p.wait(timeout=max(wait, 1))
        return True
    except subprocess.TimeoutExpired:
        with contextlib.suppress(ProcessLookupError, PermissionError):
            os.killpg(p.pid, signal.SIGKILL)
        p.wait()
        return False


def capture_charts(watchlist, timeframe, *, strict=False, deadline=None, capture_timeout=None, warmup=False):
    """Batch-capture one chart per watchlist symbol.

    Follows the Batch TradingView Session Rule: open the session once, capture
    every symbol inside it, close once — never one session per screenshot.

    Opt-in guards (defaults keep the original behaviour, used by the My-Watchlist
    4H sweep and portfolio_snapshot.py):
      strict          — if `tv_session.sh start` exits non-zero (e.g. 75 = lock wait
                        timed out under TV_LOCK_FAIL_ON_TIMEOUT=1), capture nothing
                        and don't call stop (it would close another job's TradingView).
      deadline        — tz-aware datetime; no new capture starts after it, and a
                        capture still running at it is killed.
      capture_timeout — seconds per capture_tv_chart.sh call; the call's process group
                        is killed when it runs over. Two consecutive timeouts skip the
                        rest (TradingView is presumed hung).
      warmup          — make one throwaway capture of the first symbol right after a
                        cold start and delete it: the first capture of a fresh session
                        can come out blank/still loading while the file still exists.
    """
    session = WIKI_ROOT / "scripts/tv_session.sh"
    capture = WIKI_ROOT / "scripts/capture_tv_chart.sh"
    results = [{"raw": raw, "ticker": normalize_symbol(raw), "image": None} for raw in watchlist]
    print(f"📸 Capturing {len(watchlist)} {timeframe} charts in one TradingView session...", file=sys.stderr)

    start = subprocess.run(["bash", str(session), "start"], cwd=WIKI_ROOT, check=False)
    if strict and start.returncode != 0:
        print(f"  ⛔ tv_session.sh start failed (exit {start.returncode}) — no charts captured.", file=sys.stderr)
        return results
    guarded = deadline is not None or capture_timeout is not None
    timeouts = 0
    try:
        if warmup and results:
            wname = datetime.datetime.now().strftime("%y%m%d-%H%M%S") + f"_warmup_{timeframe.lower()}_chart"
            wcmd = ["bash", str(capture), results[0]["raw"], timeframe, wname]
            if guarded:
                _run_capture(wcmd, capture_timeout or 150)
            else:
                subprocess.run(wcmd, cwd=WIKI_ROOT, check=False, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            with contextlib.suppress(OSError):
                (IMAGE_DIR / f"{wname}.png").unlink()
        for n, r in enumerate(results, 1):
            ticker = r["ticker"]
            left = None
            if deadline is not None:
                left = (deadline - datetime.datetime.now(deadline.tzinfo)).total_seconds()
                if left <= 0:
                    print(f"  ⚠️ deadline reached — stopping before {ticker} ({len(results) - n + 1} left)", file=sys.stderr)
                    break
            ts = datetime.datetime.now().strftime("%y%m%d-%H%M%S")
            name = f"{ts}_{ticker.lower()}_{timeframe.lower()}_chart"
            cmd = ["bash", str(capture), r["raw"], timeframe, name]
            if not guarded:
                subprocess.run(cmd, cwd=WIKI_ROOT, check=False,
                               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            elif not _run_capture(cmd, min(w for w in (capture_timeout, left) if w is not None)):
                if deadline is not None and datetime.datetime.now(deadline.tzinfo) >= deadline:
                    print(f"  ⚠️ deadline reached during {ticker} — stopping ({len(results) - n} left)", file=sys.stderr)
                    break
                timeouts += 1
                print(f"  ⚠️ capture timed out for {ticker}", file=sys.stderr)
                if timeouts >= 2:
                    print(f"  ⛔ 2 consecutive capture timeouts — TradingView presumed hung; "
                          f"skipping the remaining {len(results) - n}.", file=sys.stderr)
                    break
                continue
            else:
                timeouts = 0
            # Trust the file on disk, not the script's exit code: capture_tv_chart.sh
            # swallows a timed-out capture and still returns 0.
            if (IMAGE_DIR / f"{name}.png").exists():
                r["image"] = f"../../images/{name}.png"
            else:
                print(f"  ⚠️ no image for {ticker}", file=sys.stderr)
            if n % 10 == 0:
                print(f"  …{n}/{len(watchlist)}", file=sys.stderr)
    finally:
        subprocess.run(["bash", str(session), "stop"], cwd=WIKI_ROOT, check=False)
    return results


def render_section(results, timeframe, heading):
    captured = [r for r in results if r["image"]]
    missing = [r["ticker"] for r in results if not r["image"]]

    out = [f"## 📸 {heading}", ""]
    out.append(f"**{len(captured)} of {len(results)}** {timeframe} charts captured.")
    out.append("")
    for r in captured:
        # Plain ticker text only in alt text / headings — no wikilinks, nested
        # brackets, or backticks (CommonMark/Obsidian break on them).
        out.append(f"[[{r['ticker']}]] (see screenshot below)")
        out.append("")
        out.append(f"![{r['ticker']} {timeframe} Chart Screenshot]({r['image']})")
        out.append("")
    if missing:
        out.append(
            "⚠️ **No screenshot captured for " + str(len(missing)) + ":** "
            + ", ".join(f"`{m}`" for m in missing) + ".")
    return "\n".join(out)


def main():
    parser = argparse.ArgumentParser(description="Batch-capture a chart screenshot per watchlist symbol")
    parser.add_argument("--watchlist", required=True,
                        help='Watchlist JSON file (a {"watchlist": [...]} object or a bare array)')
    parser.add_argument("--timeframe", required=True,
                        help="Timeframe to pass to capture_tv_chart.sh (e.g. 4H, 60, D)")
    parser.add_argument("--heading", default=None,
                        help="Section heading (default: '<Watchlist name> <Timeframe> Chart Screenshots')")
    args = parser.parse_args()

    watchlist = load_watchlist(args.watchlist)
    if not watchlist:
        print(f"❌ No symbols found in {args.watchlist}.")
        return

    heading = args.heading or f"{Path(args.watchlist).stem.replace('_', ' ').title()} {args.timeframe} Chart Screenshots"
    results = capture_charts(watchlist, args.timeframe)
    print(render_section(results, args.timeframe, heading))


if __name__ == "__main__":
    main()
