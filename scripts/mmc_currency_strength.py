#!/usr/bin/env python3
"""Record the Markets Made Clear currency strength meter (D1), for comparison.

Fetches https://www.marketsmadeclear.com/Resources/Currency-Strength/Currency-Strength-Meter.aspx
(plain HTTP, no browser) and rewrites wiki/notes/currency-strength-mmc.md with:
  - the latest strength matrix (each row currency's D1 trend against each column
    currency, ▲ up / ▼ down / – no trend) and its Total column (−7..+7),
  - the ranking with "since yesterday" change and today's % move,
  - the page's suggested pairs,
  - a Daily History table: one row per New York close with each currency's Total,
    newest first. This is what the dashboard's Desk plots as a trend.

This is a third-party score kept next to the wiki's own ZigZag-based currency
strength (wiki/notes/currency-strength.md) so the two can be compared; nothing else
uses it. (Not the retired currency-strength-tracker skill: the site now updates the
D1 scores live, so a daily reading is meaningful.)

Which day a reading belongs to: forex closes at 17:00 New York. The page carries
data-asof (UTC) and data-market-open. If the market is closed (weekend), "Now" is
the last close. If it is open (e.g. the 06:01 SGT Morning Pipeline run, minutes
into the new session), "Now" is the live session and the "Yesterday" column is the
close that just happened. Either way the script records the last completed close,
plus the close before it from "Yesterday" when that row is missing.

Run by scripts/generate_daily_brief.py (06:01 SGT Mon-Sat). Exit 0 on success,
1 on a fetch/parse failure (logged as an `error` in wiki/log.md).

Usage:
    python3 scripts/mmc_currency_strength.py               # fetch, update the note, log
    python3 scripts/mmc_currency_strength.py --dry-run     # fetch + parse, print, write nothing
    python3 scripts/mmc_currency_strength.py --html FILE   # parse a saved page instead of fetching
"""

import argparse
import datetime
import html as htmllib
import re
import ssl
import subprocess
import sys
import time
import urllib.request
from pathlib import Path
from typing import Dict, List, Optional, Tuple
from zoneinfo import ZoneInfo

WIKI_ROOT = Path(__file__).resolve().parent.parent
NOTE = WIKI_ROOT / "wiki" / "notes" / "currency-strength-mmc.md"
URL = "https://www.marketsmadeclear.com/Resources/Currency-Strength/Currency-Strength-Meter.aspx"
UA = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Safari/537.36"
CCYS = ["EUR", "GBP", "AUD", "NZD", "USD", "CAD", "CHF", "JPY"]   # the page's own row/column order
NY = ZoneInfo("America/New_York")
SGT = ZoneInfo("Asia/Singapore")
ARROW = {"up": "▲", "down": "▼", "none": "–", "self": "·"}


class ParseError(Exception):
    pass


# ---------------------------------------------------------------- fetch + parse

def fetch(url: str = URL, tries: int = 2) -> str:
    last = None
    for i in range(tries):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": UA})
            with urllib.request.urlopen(req, timeout=30, context=ssl.create_default_context()) as r:
                return r.read().decode("utf-8", errors="replace")
        except Exception as exc:   # noqa: BLE001 — retried once, then reported
            last = exc
            if i + 1 < tries:
                time.sleep(5)
    raise ParseError(f"fetch failed: {last}")


def _text(fragment: str) -> str:
    return re.sub(r"\s+", " ", htmllib.unescape(re.sub(r"<[^>]+>", " ", fragment))).strip()


def _num(s: str) -> Optional[int]:
    s = s.replace("−", "-").replace("+", "").strip()
    return int(s) if re.fullmatch(r"-?\d+", s) else None


def _rows(table: str) -> List[str]:
    return re.findall(r"(?is)<tr\b.*?</tr>", table)


def parse(page: str) -> dict:
    m = re.search(r'id="mmcCsm"[^>]*data-asof="([^"]+)"[^>]*data-market-open="(true|false)"', page)
    if not m:
        raise ParseError("meter block (id=mmcCsm with data-asof / data-market-open) not found")
    asof = datetime.datetime.fromisoformat(m.group(1).replace("Z", "+00:00"))
    market_open = m.group(2) == "true"

    mt = re.search(r'(?is)<table class="mmc-csm__matrix">.*?</table>', page)
    if not mt:
        raise ParseError("strength matrix table (mmc-csm__matrix) not found")
    matrix: Dict[str, Dict[str, str]] = {}
    totals: Dict[str, int] = {}
    for tr in _rows(mt.group(0)):
        rh = re.search(r'(?is)<th scope="row">\s*([A-Z]{3})\s*</th>', tr)
        if not rh:
            continue
        row = rh.group(1)
        cells = re.findall(r'(?is)<td class="mmc-csm__mx is-(up|down|none|self)\b[^"]*"', tr)
        tot = re.search(r'(?is)<td class="mmc-csm__tot\b[^"]*">(.*?)</td>', tr)
        if len(cells) != 8 or not tot or _num(_text(tot.group(1))) is None:
            raise ParseError(f"matrix row {row}: expected 8 cells and a Total")
        matrix[row] = dict(zip(CCYS, cells))
        totals[row] = _num(_text(tot.group(1)))
    if sorted(matrix) != sorted(CCYS):
        raise ParseError(f"matrix rows {sorted(matrix)} != the 8 majors")
    for c in CCYS:   # the page's Total is the ▲ count minus the ▼ count
        net = sum(v == "up" for v in matrix[c].values()) - sum(v == "down" for v in matrix[c].values())
        if net != totals[c]:
            raise ParseError(f"{c}: Total {totals[c]} != ups - downs {net}")

    ch = re.search(r'(?is)<table class="mmc-csm__change">.*?</table>', page)
    yesterday: Dict[str, int] = {}
    now: Dict[str, int] = {}
    if ch:
        for tr in _rows(ch.group(0)):
            cells = [_text(c) for c in re.findall(r"(?is)<t[hd][^>]*>(.*?)</t[hd]>", tr)]
            if len(cells) >= 3 and cells[0] in CCYS and _num(cells[1]) is not None and _num(cells[2]) is not None:
                yesterday[cells[0]], now[cells[0]] = _num(cells[1]), _num(cells[2])
    if sorted(now) != sorted(CCYS):
        raise ParseError("daily change table (Yesterday / Now) incomplete")
    if now != totals:
        raise ParseError("daily change 'Now' column disagrees with the matrix Total")

    pct: Dict[str, Optional[float]] = {}
    pt = re.search(r'(?is)<table class="mmc-csm__change mmc-csm__change--pct">.*?</table>', page)
    if pt:
        for tr in _rows(pt.group(0)):
            cells = [_text(c) for c in re.findall(r"(?is)<t[hd][^>]*>(.*?)</t[hd]>", tr)]
            if len(cells) >= 5 and cells[0] in CCYS:
                v = cells[4].replace("−", "-").replace("%", "").replace("+", "").strip()
                pct[cells[0]] = float(v) if re.fullmatch(r"-?\d+(\.\d+)?", v) else None

    pairs: Dict[str, List[str]] = {}
    rail = page[page.find('class="mmc-csm__rail"'):] if 'class="mmc-csm__rail"' in page else ""
    for label, chips in re.findall(r'(?is)<span class="mmc-csm__rowlabel">([^<]+)</span>\s*<span class="mmc-csm__chips">(.*?)</span>\s*</div>', rail):
        found = re.findall(r'class="mmc-csm__chip[^"]*">\s*([A-Z]{6})\s*<', chips)
        if found:
            pairs.setdefault(_text(label), [])
            pairs[_text(label)] += [p for p in found if p not in pairs[_text(label)]]

    sm = re.search(r'(?is)<p class="mmc-csm__summary is-trend-only">(.*?)</p>', page)
    return {"asof": asof, "market_open": market_open, "matrix": matrix, "totals": totals,
            "yesterday": yesterday, "pct": pct, "pairs": pairs, "summary": _text(sm.group(1)) if sm else ""}


# ---------------------------------------------------------------- which close a reading belongs to

def prev_business_day(d: datetime.date) -> datetime.date:
    d -= datetime.timedelta(days=1)
    while d.weekday() >= 5:
        d -= datetime.timedelta(days=1)
    return d


def last_close_date(asof: datetime.datetime) -> datetime.date:
    """NY trading date of the most recent 17:00 New York close at or before `asof`."""
    t = asof.astimezone(NY)
    d = t.date() if t.time() >= datetime.time(17, 0) else t.date() - datetime.timedelta(days=1)
    while d.weekday() >= 5:
        d -= datetime.timedelta(days=1)
    return d


def closes_to_record(data: dict) -> List[Tuple[datetime.date, Dict[str, int], str]]:
    """[(NY close date, totals, source)] for the closes this reading pins down."""
    lc = last_close_date(data["asof"])
    if data["market_open"]:
        # live session: Now is partial; Yesterday is the close that just happened
        out = [(lc, data["yesterday"], "yesterday column")]
    else:
        out = [(lc, data["totals"], "close"), (prev_business_day(lc), data["yesterday"], "yesterday column")]
    return out


# ---------------------------------------------------------------- note

HIST_HEAD = "| NY close | " + " | ".join(CCYS) + " | Recorded (SGT) |"


def read_history(md: str) -> Dict[str, dict]:
    hist: Dict[str, dict] = {}
    sec = md.split("## Daily History", 1)
    if len(sec) < 2:
        return hist
    for line in sec[1].splitlines():
        m = re.match(r"\|\s*(\d{4}-\d{2}-\d{2})\s*\|(.*)\|\s*$", line)
        if not m:
            continue
        cells = [c.strip() for c in m.group(2).split("|")]
        vals = [_num(c) for c in cells[:8]]
        if None in vals:
            continue
        hist[m.group(1)] = {"totals": dict(zip(CCYS, vals)), "recorded": cells[8] if len(cells) > 8 else ""}
    return hist


def fmt(v: Optional[float]) -> str:
    if v is None:
        return "—"
    if isinstance(v, int):
        return f"+{v}" if v > 0 else ("0" if v == 0 else f"−{abs(v)}")
    return (f"+{v:.2f}%" if v > 0 else f"−{abs(v):.2f}%" if v < 0 else "0.00%")


def render(data: dict, hist: Dict[str, dict], now_sgt: datetime.datetime) -> str:
    asof = data["asof"]
    lc = last_close_date(asof)
    t, y = data["totals"], data["yesterday"]
    state = "live session" if data["market_open"] else "markets closed"
    out = [
        "---",
        "type: currency-strength-mmc",
        f"updated: {now_sgt:%Y-%m-%d %H:%M} SGT",
        f"source: {URL}",
        "---",
        "",
        "# Currency Strength — Markets Made Clear (D1)",
        "",
        "Third-party Daily (D1) trend-strength scores from [Markets Made Clear](" + URL + "), "
        "recorded once a day by the 06:01 SGT Morning Pipeline (`scripts/mmc_currency_strength.py`) "
        "to compare with the wiki's own ZigZag-based [Currency Strength](currency-strength.md). "
        "Each currency's **Total** (−7 to +7) is its ▲ up count minus its ▼ down count across its 7 pairs. "
        "Nothing else in the wiki uses these scores.",
        "",
        f"## Latest Readings ({asof:%Y-%m-%d %H:%M} GMT · {state} · last NY close {lc})",
        "",
    ]
    if data["summary"]:
        out += [f"> {data['summary']}", ""]
    out += ["### Strength Matrix", "",
            "| | " + " | ".join(CCYS) + " | Total |",
            "| :--- |" + " :---: |" * 8 + " ---: |"]
    for r in CCYS:
        out.append(f"| **{r}** | " + " | ".join(ARROW[data["matrix"][r][c]] for c in CCYS) + f" | **{fmt(t[r])}** |")
    out += ["", "### Ranking", "",
            "| Rank | Currency | Total | Yesterday | Change | % today |",
            "| ---: | :--- | ---: | ---: | ---: | ---: |"]
    for i, c in enumerate(sorted(CCYS, key=lambda c: (-t[c], CCYS.index(c))), 1):
        d = t[c] - y[c] if c in y else None
        out.append(f"| {i} | {c} | {fmt(t[c])} | {fmt(y.get(c))} | {fmt(d) if d is not None else '—'} | {fmt(data['pct'].get(c))} |")
    if data["pairs"]:
        out += ["", "### Suggested Pairs", ""]
        for label, ps in data["pairs"].items():
            out.append(f"- **{label}**: " + ", ".join(f"[[{p}]]" for p in ps))
    out += ["", "## Daily History", "",
            "One row per New York close (17:00 NY), newest first. "
            "A row filled from the page's *Yesterday* column is marked `(y)`.", "",
            HIST_HEAD, "| :--- |" + " ---: |" * 8 + " :--- |"]
    for d in sorted(hist, reverse=True):
        h = hist[d]
        out.append(f"| {d} | " + " | ".join(fmt(h["totals"][c]) for c in CCYS) + f" | {h['recorded']} |")
    out += ["", "## Sources", "", f"- [Markets Made Clear — Currency Strength Meter]({URL})",
            "- Compare: [Currency Strength (ZigZag)](currency-strength.md) · [Currency Strength 4H](currency-strength-4h.md)", ""]
    return "\n".join(out)


def update_history(hist: Dict[str, dict], data: dict, now_sgt: datetime.datetime) -> List[str]:
    """Upsert the closes this reading pins down. Returns 'date: what' notes."""
    notes = []
    for d, totals, src in closes_to_record(data):
        key = d.isoformat()
        stamp = f"{now_sgt:%Y-%m-%d %H:%M}" + (" (y)" if src == "yesterday column" else "")
        old = hist.get(key)
        if src == "yesterday column" and old and "(y)" not in old["recorded"]:
            continue   # never overwrite a reading taken at the close itself with a derived one
        if old and old["totals"] == totals:
            continue
        hist[key] = {"totals": dict(totals), "recorded": stamp}
        notes.append(f"{key} {'updated' if old else 'added'} ({src})")
    return notes


# ---------------------------------------------------------------- main

def log(action: str, title: str, body: str) -> None:
    subprocess.run([sys.executable, str(WIKI_ROOT / "scripts/append_log.py"), "--action", action,
                    "--title", title, "--body", body], cwd=WIKI_ROOT, check=False)


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description="Record the Markets Made Clear D1 currency strength meter")
    p.add_argument("--html", help="parse this saved page instead of fetching")
    p.add_argument("--note", help=f"note to write (default {NOTE.relative_to(WIKI_ROOT)})")
    p.add_argument("--dry-run", action="store_true", help="print what would be recorded; write and log nothing")
    p.add_argument("--no-log", action="store_true", help="don't append to wiki/log.md")
    args = p.parse_args(argv)
    note = Path(args.note) if args.note else NOTE
    now_sgt = datetime.datetime.now(SGT)
    quiet = args.dry_run or args.no_log
    try:
        page = Path(args.html).read_text(encoding="utf-8", errors="replace") if args.html else fetch()
        data = parse(page)
    except (ParseError, OSError) as exc:
        msg = f"❌ Markets Made Clear currency strength not recorded: {exc}"
        print(msg)
        if not quiet:
            log("error", "MMC currency strength failed", msg)
        return 1

    md = note.read_text(encoding="utf-8") if note.exists() else ""
    hist = read_history(md)
    notes = update_history(hist, data, now_sgt)
    ranking = " ".join(f"{c} {fmt(data['totals'][c])}" for c in sorted(CCYS, key=lambda c: -data["totals"][c]))
    summary = (f"as of {data['asof']:%Y-%m-%d %H:%M} GMT ({'live session' if data['market_open'] else 'markets closed'}): "
               f"{ranking}. History: {', '.join(notes) if notes else 'no new close'}.")
    if args.dry_run:
        print("DRY RUN —", summary)
        print("\n".join(render(data, hist, now_sgt).splitlines()[6:40]))
        return 0
    note.parent.mkdir(parents=True, exist_ok=True)
    tmp = note.parent / f".{note.name}.tmp"
    tmp.write_text(render(data, hist, now_sgt), encoding="utf-8")
    tmp.replace(note)
    print("✅ MMC currency strength", summary)
    if not quiet:
        log("report", "MMC currency strength", summary)
    return 0


if __name__ == "__main__":
    sys.exit(main())
