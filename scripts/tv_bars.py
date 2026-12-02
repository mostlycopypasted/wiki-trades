#!/usr/bin/env python3
"""Read Eightcap OHLCV bars from TradingView Desktop (via the `tv` CLI) for validation.

Used by the trading-transcript-ingest skill (step 8) to check what a presenter said
against the same feed her charts use. Do NOT use Yahoo for this: Yahoo gold is the
futures contract (about 27 higher than Eightcap spot), its daily bars roll at a
different hour, and its FX bars differ from Eightcap near the highs (a wrong stop-out
result on CHFJPY, 2026-12-02).

  ./scripts/tv_session.sh start            # once, per the Batch TradingView Session Rule
  python3 scripts/tv_bars.py OUTDIR GBPAUD@60 CHFJPY@240 SOLUSD@D XAUUSD@D TVC:DXY@60 NASDAQ:TSLA@D
  ./scripts/tv_session.sh stop             # once, when done

A bare SYMBOL is read as EIGHTCAP:SYMBOL; give EXCHANGE:SYMBOL for anything else (TVC:DXY,
NASDAQ:TSLA, ...). Each SYMBOL@TF becomes OUTDIR/SYMBOL_TF.json (a list of {time, open, high, low, close,
volume}; time is epoch UTC). TF is a TradingView resolution: 60, 240, D. TradingView
returns at most 300 bars per call: about 12 days of 1H forex, 10 weeks of 4H, the
daily bars for a year. Use 4H or D for older episodes. The script confirms that the
chart actually switched to the requested symbol and timeframe before reading bars.
Eightcap daily bars roll at 06:00 SGT (07:01 for gold). Never overlap another capture
batch: tv_session.sh serialises them with a lock.
"""
import json
import subprocess
import sys
import time


def tv(*a, timeout=60):
    r = subprocess.run(["tv", *a], capture_output=True, text=True, timeout=timeout)
    try:
        return json.loads(r.stdout)
    except Exception:
        return {"raw": r.stdout[-300:], "err": r.stderr[-200:]}


def load(sym, tf, out):
    tv("symbol", sym)
    tv("timeframe", tf)
    want = sym.split(":")[-1]
    s = r = ""
    for _ in range(12):
        time.sleep(2)
        st = tv("state")
        s = str(st.get("symbol", ""))
        r = str(st.get("resolution", st.get("timeframe", "")))
        if want in s and (r == str(tf) or str(tf) in r):
            time.sleep(2)
            d = tv("ohlcv", "-n", "300")
            if d.get("bars"):
                json.dump(d["bars"], open(out, "w"))
                return len(d["bars"]), s, r
    return 0, s, r


def main():
    if len(sys.argv) < 3:
        sys.exit(__doc__)
    outdir = sys.argv[1]
    for job in sys.argv[2:]:
        sym, tf = job.split("@")
        full = sym if ":" in sym else "EIGHTCAP:" + sym
        n, s, r = load(full, tf, f"{outdir}/{sym.split(':')[-1]}_{tf}.json")
        print(f"{sym:8s} {tf:>4s} -> {n} bars (chart: {s} {r})", flush=True)
        if n == 0:
            print("  WARNING: chart did not switch; bars not saved", file=sys.stderr)


if __name__ == "__main__":
    main()
