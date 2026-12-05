#!/usr/bin/env python3
"""Saturday Weekly review of the forex_list.json watchlist, filed into the Daily Brief.

Captures one Weekly chart per instrument in ~/tradingview-mcp/forex_list.json (one
batched TradingView session, via capture_watchlist_charts.py) and inserts a chart-only
"## 🗓️ Weekly Watchlist Charts (forex_list.json)" section into that day's Daily Brief,
right after its Daily Watchlist Charts gallery. The brief's TOC is refreshed in place
and the run is logged to wiki/log.md. The dashboard's Brief tab shows the section via
a Daily | Weekly toggle on the watchlist card.

Scheduled by the com.chriseah.wikitrades.weekly-watchlist launchd job, Saturdays
08:15 SGT with an 11:00 retry (not shifted with US daylight saving). The 11:00 run is
a no-op after a complete 08:15 run, captures only the missing charts after a partial
one, and redoes everything after a failed one.

Safety (it shares TradingView Desktop with the scheduled TAT / Morning Pipeline runs):
  - refuses to start inside, or within 20 min of, a TradingView-busy window (BUSY_STD /
    BUSY_DST below), when a TAT run started < 50 min ago or a Morning Pipeline run < 100 min
    ago (Orca's run status reads "completed" once dispatched, so it can't show a live run), or
    when a chart PNG was written in the last 5 min;
  - owns its TradingView CDP lock (TV_LOCK_OWNER) and gives up rather than "proceeding
    anyway" if another batch holds it for 600 s (TV_LOCK_FAIL_ON_TIMEOUT=1);
  - stops 3 min before the next busy window and after 25 min at most, and kills a single
    capture that runs over 150 s;
  - makes one throwaway warm-up capture first (a cold session's first chart can be blank).
  --force skips the busy/activity checks and the already-complete check (not the 25-min cap).

Exit codes: 0 = section written or already complete; 1 = skipped/failed (no brief,
empty watchlist, busy, or zero charts captured); 2 = bad arguments.

Usage:
    python3 scripts/weekly_watchlist_review.py                     # today's brief
    python3 scripts/weekly_watchlist_review.py --date 2026-12-05   # a given brief
    python3 scripts/weekly_watchlist_review.py --dry-run           # plan only: captures/writes/logs nothing
"""

import argparse
import datetime
import json
import os
import re
import subprocess
import sys
from pathlib import Path
from typing import Dict, List, Optional, Tuple
from zoneinfo import ZoneInfo

WIKI_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(Path(__file__).resolve().parent))
from binni_alert_analysis import normalize_symbol  # noqa: E402
from capture_watchlist_charts import capture_charts, load_watchlist  # noqa: E402
from report_toc import TOC_END, TOC_START, build_toc  # noqa: E402

BRIEF_DIR = WIKI_ROOT / "wiki" / "reports" / "daily_brief"
IMAGE_DIR = WIKI_ROOT / "wiki" / "images"
DEFAULT_WATCHLIST = Path.home() / "tradingview-mcp" / "forex_list.json"
SGT = ZoneInfo("Asia/Singapore")
NY = ZoneInfo("America/New_York")
ORCA_BIN = "/Applications/Orca.app/Contents/Resources/bin/orca"   # launchd's PATH lacks it
RUN_LOGS = "~/Library/Logs/wiki-trades-weekly-watchlist.log and .err.log"   # tv_session.sh echoes to stdout

WEEKLY_MARK = "Weekly Watchlist Charts"
DAILY_MARK = "Daily Watchlist Charts"

# TradingView-busy windows in SGT. KEEP IN SYNC with AGENTS.md's Seasonal Schedule table:
# Mon–Fri: Equity News US/EU + Morning Pipeline + first TAT slot (merged), the other
# TAT slots (+45 min, they chain several TradingView batches), Equity News Asian merged
# with the 18:01 slot, and portfolio-snapshot.
# Saturday: Equity News US/EU + Morning Pipeline + Saturday Close TAT slot (merged);
# no Saturday 10:01–22:01 TAT runs, no Equity News Asian (Mon–Fri), no portfolio-snapshot.
# Sunday: no scheduled TradingView runs.
BUSY_WEEKDAY_STD = [("05:31", "07:46"), ("10:01", "10:46"), ("14:01", "14:46"),
                    ("17:30", "18:46"), ("20:15", "20:35"), ("22:01", "22:46")]
BUSY_WEEKDAY_DST = [("04:31", "06:46"), ("09:01", "09:46"), ("13:01", "13:46"),
                    ("17:01", "18:00"), ("19:15", "19:35"), ("21:01", "21:46")]
BUSY_SAT_STD = [("05:31", "07:46")]
BUSY_SAT_DST = [("04:31", "06:46")]
NEAR = datetime.timedelta(minutes=20)            # don't start this close before a window
# (name, automation id, how long after its start a run may still be driving TradingView).
# Orca's run `status` can't tell: it reads "completed" as soon as the run is dispatched.
ORCA_JOBS = [("TAT Combined 1H+4H Review", "38849272-f13f-452c-93f3-2e3c38291d73", datetime.timedelta(minutes=50)),
             ("TAT Combined 1H+4H Review (Saturday Close)", "f02726ea-3f86-435b-bef6-21dd2d40f4d0", datetime.timedelta(minutes=50)),
             ("Morning Pipeline", "03241164-0280-4341-aa03-4d0b170ad195", datetime.timedelta(minutes=100))]
ORCA_NOT_RUN = {"dispatch_failed", "skipped_precheck"}   # statuses of runs that never started an agent
PNG_RECENT = datetime.timedelta(minutes=5)
CAPTURE_TIMEOUT = 150                            # seconds per capture_tv_chart.sh call
RUN_CAP = datetime.timedelta(minutes=25)         # well under tv_session.sh's 1800 s stale-lock age
DEADLINE_MARGIN = datetime.timedelta(minutes=3)


# ---------------------------------------------------------------- timing

def us_dst(when: datetime.datetime) -> bool:
    return bool(when.astimezone(NY).dst())


def _windows(day: datetime.date) -> List[Tuple[datetime.datetime, datetime.datetime]]:
    wd = day.weekday()
    if wd == 6:
        return []
    noon = datetime.datetime(day.year, day.month, day.day, 12, tzinfo=SGT)
    dst = us_dst(noon)
    if wd == 5:
        table = BUSY_SAT_DST if dst else BUSY_SAT_STD
    else:
        table = BUSY_WEEKDAY_DST if dst else BUSY_WEEKDAY_STD
    out = []
    for a, b in table:
        out.append((noon.replace(hour=int(a[:2]), minute=int(a[3:])),
                    noon.replace(hour=int(b[:2]), minute=int(b[3:]))))
    return out


def busy_window(now: datetime.datetime) -> Optional[Tuple[datetime.datetime, datetime.datetime]]:
    """The busy window containing `now` ([start, end)), or starting within 20 min of it."""
    for d in (0, 1):
        for s, e in _windows(now.date() + datetime.timedelta(days=d)):
            if s - NEAR <= now < e:
                return s, e
    return None


def next_busy_start(now: datetime.datetime) -> Optional[datetime.datetime]:
    starts = [s for d in (0, 1, 2) for s, _ in _windows(now.date() + datetime.timedelta(days=d)) if s > now]
    return min(starts) if starts else None


def weekly_bars_closed(now: datetime.datetime) -> bool:
    """True between the forex/US weekly close (Sat 06:00 SGT; 05:00 in US DST) and the Monday open."""
    h = 5 if us_dst(now) else 6
    wd = now.weekday()
    return (wd == 5 and now.hour >= h) or wd == 6 or (wd == 0 and now.hour < h)


def bar_week(when: datetime.datetime) -> datetime.date:
    """The Saturday whose weekly close the chart's last bar belongs to: two captures with the
    same bar_week show the same weekly bar (Sat-to-Mon reruns all show the closed bar)."""
    d = when.date()
    if weekly_bars_closed(when):
        return d - datetime.timedelta(days=(when.weekday() - 5) % 7)
    return d + datetime.timedelta(days=(5 - when.weekday()) % 7)


def same_bar_week(a: Optional[datetime.datetime], b: datetime.datetime) -> bool:
    return a is not None and bar_week(a) == bar_week(b)


def recent_activity(now: datetime.datetime, image_dir: Path = IMAGE_DIR, runner=subprocess.run) -> Optional[str]:
    """Why TradingView is probably in use right now, or None. Fails open on Orca CLI errors."""
    for name, job_id, window in ORCA_JOBS:
        try:
            r = runner([ORCA_BIN, "automations", "runs", "--id", job_id, "--limit", "5", "--json"],
                       capture_output=True, text=True, timeout=20)
            if r.returncode != 0:
                raise RuntimeError(f"exit {r.returncode}")
            runs = [x for x in json.loads(r.stdout)["result"]["runs"] if x.get("status") not in ORCA_NOT_RUN]
            if not runs:
                continue
            t = datetime.datetime.fromtimestamp(runs[0]["startedAt"] / 1000, SGT)
        except Exception as exc:  # noqa: BLE001 — any failure here just skips this check
            print(f"⚠️ Could not read the last {name} run from Orca ({exc}) — not checked.", file=sys.stderr)
            continue
        if now - t < window:   # also catches a run that started after `now` was taken
            return f"{name} run started {t:%H:%M} SGT (<{int(window.total_seconds() // 60)} min ago)"
    newest = 0.0
    try:
        with os.scandir(image_dir) as it:
            for entry in it:
                if entry.name.endswith(".png"):
                    newest = max(newest, entry.stat().st_mtime)
    except OSError:
        pass
    if newest:
        t = datetime.datetime.fromtimestamp(newest, SGT)
        if now - t < PNG_RECENT:
            return f"a chart was captured at {t:%H:%M:%S} SGT (another batch is active)"
    return None


def prepare_env() -> str:
    """Own the TradingView lock and give up (rather than barge in) if it stays held."""
    token = f"weekly-watchlist-{os.getpid()}"
    os.environ["TV_LOCK_FAIL_ON_TIMEOUT"] = "1"
    os.environ["TV_LOCK_OWNER"] = token
    return token


# ---------------------------------------------------------------- markdown

def build_section(results, captured_at: datetime.datetime, brief_date: datetime.date, list_name: str) -> str:
    n = len(results)
    c = sum(1 for r in results if r["image"])
    out = [
        f"## 🗓️ Weekly Watchlist Charts ({list_name})",
        "",
        f"_Weekly review: one Weekly chart per instrument in `{list_name}`, captured "
        f"{captured_at:%Y-%m-%d %H:%M} SGT in one batched TradingView session. Scheduled Saturdays "
        "08:15 SGT (11:00 retry), after the forex and US weekly close (Sat 06:00 SGT; 05:00 in US "
        "daylight-saving season) and the SGX/HKEX close (Fri 17:00 SGT). Crypto's weekly bar runs to "
        "Mon 09:00 SGT, so it is still forming. Charts only: read the Weekly TAT signal off each chart._",
        "",
    ]
    if captured_at.date() != brief_date:
        out += [f"⚠️ Captured {captured_at:%Y-%m-%d %H:%M} SGT ({captured_at:%A}), "
                f"not on this brief's date ({brief_date}).", ""]
    if not weekly_bars_closed(captured_at):
        out += [f"⚠️ Captured {captured_at:%A %H:%M} SGT: the forex and US weekly bars are still forming "
                "(they close Sat 06:00 SGT; 05:00 in US daylight-saving season).", ""]
    out += [f"**{c} of {n} Weekly charts captured.**", ""]
    missing = []
    for r in results:
        t = r["ticker"]
        # Headings and image alt text carry plain ticker text only (no wikilinks,
        # nested brackets or backticks — CommonMark/Obsidian break on them).
        out += [f"### {t} — Weekly", "", f"[[{t}]] · Weekly chart", ""]
        if r["image"]:
            out.append(f"![{t} Weekly Chart]({r['image']})")
        else:
            out.append("_Screenshot capture failed for this instrument._")
            missing.append(t)
        out.append("")
    if missing:
        out.append("⚠️ **No screenshot captured for " + str(len(missing)) + ":** "
                   + ", ".join(f"`{m}`" for m in missing) + ".")
    return "\n".join(out).rstrip() + "\n"


def build_failure_stub(n: int, now: datetime.datetime, list_name: str) -> str:
    if now.weekday() == 5 and now.hour < 11:
        retry = (" An 11:00 SGT retry is scheduled; if it is skipped or fails too, rerun with "
                 "`python3 scripts/weekly_watchlist_review.py --force`.")
    else:
        retry = " Rerun with `python3 scripts/weekly_watchlist_review.py --force`."
    return (f"## 🗓️ Weekly Watchlist Charts ({list_name})\n\n"
            f"⚠️ **Weekly review failed at {now:%Y-%m-%d %H:%M} SGT:** 0 of {n} Weekly charts captured "
            f"(TradingView lock timeout, session start failure or capture failure — see {RUN_LOGS}).{retry}\n")


def _h2_indexes(lines):
    return [i for i, line in enumerate(lines) if line.startswith("## ")]


def weekly_section_text(md: str) -> Optional[str]:
    lines = md.splitlines(keepends=True)
    h2 = _h2_indexes(lines)
    start = next((i for i in h2 if WEEKLY_MARK in lines[i]), None)
    if start is None:
        return None
    end = next((j for j in h2 if j > start), len(lines))
    return "".join(lines[start:end])


def existing_images(section_md: str) -> Tuple[Optional[datetime.datetime], Dict[str, str]]:
    """(capture time from the intro, {TICKER: image path}) for a Weekly section."""
    m = re.search(r"captured (\d{4}-\d{2}-\d{2} \d{2}:\d{2}) SGT", section_md)
    captured = datetime.datetime.strptime(m.group(1), "%Y-%m-%d %H:%M").replace(tzinfo=SGT) if m else None
    images = {}
    for sub in re.split(r"^### ", section_md, flags=re.M)[1:]:
        sym = re.search(r"\[\[(\w+)\]\]", sub)
        img = re.search(r"!\[[^\]]*\]\(([^)]+)\)", sub)
        if sym and img:
            images[sym.group(1).upper()] = img.group(1)
    return captured, images


def insert_section(brief_md: str, section: str) -> str:
    """Replace an existing Weekly section, else insert it right after the Daily gallery."""
    lines = brief_md.splitlines(keepends=True)
    h2 = _h2_indexes(lines)
    block = section.rstrip() + "\n\n---\n\n"
    tail_block = "\n---\n\n" + section.rstrip() + "\n"
    wk = next((i for i in h2 if WEEKLY_MARK in lines[i]), None)
    if wk is not None:
        end = next((j for j in h2 if j > wk), None)
        if end is None:
            return "".join(lines[:wk]) + section.rstrip() + "\n"
        return "".join(lines[:wk]) + block + "".join(lines[end:])
    daily = next((i for i in h2 if DAILY_MARK in lines[i]), None)
    if daily is not None:
        nxt = next((j for j in h2 if j > daily), None)
        if nxt is not None:
            return "".join(lines[:nxt]) + block + "".join(lines[nxt:])
    return brief_md.rstrip("\n") + "\n" + tail_block


_TOC_RE = re.compile(re.escape(TOC_START) + r".*?" + re.escape(TOC_END), re.S)


def refresh_toc(md: str) -> str:
    """Rebuild the TOC block in place (unlike report_toc.upsert_toc, which would move the
    Morning Pipeline's notes that sit between the H1 and the TOC)."""
    if not _TOC_RE.search(md):
        return md
    toc = build_toc(md).rstrip("\n")
    return _TOC_RE.sub(lambda _m: toc, md, count=1)


def write_atomic(path: Path, text: str) -> None:
    tmp = path.parent / f".{path.name}.tmp"
    tmp.write_text(text, encoding="utf-8")
    os.replace(tmp, path)


# ---------------------------------------------------------------- main

def main(argv=None) -> int:
    p = argparse.ArgumentParser(description="Saturday Weekly chart review of a watchlist, filed into the Daily Brief")
    p.add_argument("--date", help="Brief date YYYY-MM-DD (default: today, SGT)")
    p.add_argument("--watchlist", default=str(DEFAULT_WATCHLIST), help="Watchlist JSON (default ~/tradingview-mcp/forex_list.json)")
    p.add_argument("--brief", help="Brief file to edit (default wiki/reports/daily_brief/<date>.md)")
    p.add_argument("--dry-run", action="store_true", help="Print the plan; capture, write and log nothing")
    p.add_argument("--no-log", action="store_true", help="Don't write wiki/log.md or refresh the weekly index (tests)")
    p.add_argument("--force", action="store_true",
                   help="Skip the busy-window/activity checks and the already-complete check; recapture everything")
    args = p.parse_args(argv)

    now = datetime.datetime.now(SGT)
    date_str = args.date or f"{now:%Y-%m-%d}"
    try:
        brief_date = datetime.date.fromisoformat(date_str)
    except ValueError:
        p.error(f"--date must be YYYY-MM-DD, got {date_str!r}")
    brief = Path(args.brief).expanduser() if args.brief else BRIEF_DIR / f"{date_str}.md"
    list_name = Path(args.watchlist).name
    quiet = args.dry_run or args.no_log
    try:
        rel = brief.relative_to(WIKI_ROOT)
    except ValueError:
        rel = brief

    def log(action, title, body):
        if not quiet:
            subprocess.run([sys.executable, str(WIKI_ROOT / "scripts/append_log.py"), "--action", action,
                            "--title", title, "--body", body], cwd=WIKI_ROOT, check=False)

    def fail(title, msg):
        print(msg)
        log("error", f"Weekly watchlist review {date_str} {title}", msg)
        return 1

    if not brief.exists():
        return fail("skipped", f"❌ No Daily Brief at {brief} — Weekly review skipped "
                               "(run it again with --date once the brief exists).")
    try:
        watchlist = load_watchlist(args.watchlist)
    except (OSError, ValueError, KeyError) as exc:
        return fail("skipped", f"❌ Could not read {args.watchlist} ({exc}).")
    if not watchlist:
        return fail("skipped", f"❌ No symbols found in {args.watchlist}.")
    tickers = [normalize_symbol(raw) for raw in watchlist]

    section = weekly_section_text(brief.read_text(encoding="utf-8"))
    cap_at, have = existing_images(section) if section else (None, {})
    if args.force or not same_bar_week(cap_at, now):
        mode, todo = "all", list(watchlist)
    else:
        mode, todo = "missing", [raw for raw, t in zip(watchlist, tickers) if t not in have]
        if not todo:
            print(f"✅ Weekly review already complete in {rel} — nothing to do.")
            return 0

    if args.dry_run:
        bw = busy_window(now)
        act = recent_activity(now)
        print(f"Would capture {len(todo)} of {len(watchlist)} Weekly charts (mode: {mode}) into {brief}; "
              f"busy-window check: {'ok' if not bw else f'would refuse: {bw[0]:%H:%M}-{bw[1]:%H:%M}'}; "
              f"activity check: {('would refuse: ' + act) if act else 'ok'}.")
        return 0

    if not args.force:
        bw = busy_window(now)
        reason = (f"{now:%H:%M} SGT is inside/near the busy window {bw[0]:%H:%M}-{bw[1]:%H:%M}"
                  if bw else recent_activity(now))
        if reason:
            return fail("skipped", f"⏸ {reason} — Weekly review not started (use --force to override).")

    prepare_env()
    deadline = now + RUN_CAP
    if not args.force:
        nbs = next_busy_start(now)
        if nbs is not None:
            deadline = min(deadline, nbs - DEADLINE_MARGIN)
    captured_at = datetime.datetime.now(SGT)
    results = capture_charts(todo, "W", strict=True, deadline=deadline,
                             capture_timeout=CAPTURE_TIMEOUT, warmup=True)
    new = {r["ticker"]: r["image"] for r in results if r["image"]}

    md = brief.read_text(encoding="utf-8")   # re-read: keep any edits made during the capture
    section = weekly_section_text(md)
    cap_at, have = existing_images(section) if section else (None, {})
    if not new:
        if have:
            return fail("failed", f"0 of {len(todo)} Weekly charts captured this run — "
                                  f"the existing Weekly section in `{rel}` was kept unchanged.")
        write_atomic(brief, refresh_toc(insert_section(md, build_failure_stub(len(watchlist), datetime.datetime.now(SGT), list_name))))
        return fail("failed", f"0 of {len(watchlist)} Weekly charts captured — failure note written into `{rel}`.")

    # Images of the same weekly bar survive a run that captures only some charts (incl. --force);
    # an older week's images are never mixed into a section stamped with this capture time.
    keep = have if same_bar_week(cap_at, now) else {}
    merged = [{"raw": raw, "ticker": t, "image": new.get(t) or keep.get(t)} for raw, t in zip(watchlist, tickers)]
    total = sum(1 for r in merged if r["image"])
    if not args.force and total < len(have):
        return fail("failed", f"Only {total} of {len(merged)} Weekly charts captured, fewer than the {len(have)} already "
                              f"in `{rel}` — section kept unchanged (rerun with --force to replace it).")
    write_atomic(brief, refresh_toc(insert_section(md, build_section(merged, captured_at, brief_date, list_name))))

    missing = [r["ticker"] for r in merged if not r["image"]]
    body = (f"{total} of {len(merged)} Weekly charts in the section ({len(new)} captured this run, "
            f"mode {mode}) → `{rel}`.")
    if missing:
        body += " Missing: " + ", ".join(missing) + "."
    log("report", f"Weekly watchlist review {date_str}", body)
    if not quiet:
        subprocess.run([sys.executable, str(WIKI_ROOT / "scripts/update_weekly_index.py")], cwd=WIKI_ROOT, check=False)
    print(body)
    return 0


if __name__ == "__main__":
    sys.exit(main())
