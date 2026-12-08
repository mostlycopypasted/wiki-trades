#!/usr/bin/env python3
"""
Central Bank Statement Due-Check — trigger for the Central Bank Tally Rule.

Reads the Red Folder rows of wiki/notes/economic-calendar.md (times are SGT),
finds each central bank's policy-statement event, and reports which ones are
DUE: release time + 10 minutes has passed, not yet ingested, still inside the
catch-up window, and not already being worked on. It is mechanical only — the
ingest itself (fetch, source page, quote check, tally update) is done by the
"Central Bank Statement Ingest" Orca automation, whose --precheck is this
script's default mode.

It also tracks two RBA follow-up documents (added 2026-12-09), with dates and times
taken from the RBA's own calendar (https://www.rba.gov.au/schedules-events/calendar/,
cached in scripts/cb_rba_schedule.json and re-read weekly):
  RBA-PC   the Governor's media-conference transcript, mc-gov-<decision date>.html.
           It has no fixed publication time (hours to days after the decision), so
           from 1 h after the conference the precheck checks the page once an hour
           for up to 14 days and dispatches only once it exists (HTTP 200).
  RBA-MIN  the Monetary Policy Board minutes (11.30 am Sydney time, about two weeks
           after the meeting). From release + 10 min the precheck checks the page
           every slot for up to 3 days and dispatches once it exists.
Each is keyed by the decision date, e.g. "2026-12-08:RBA-PC", and takes the same
--mark-done / --mark-failed / --not-published flags with BANK = RBA-PC or RBA-MIN.
Plain HTTP works with Python's default user agent; rba.gov.au returns 403 to
browser-like user agents, so never send one.

Modes:
  (default)            precheck: exit 0 and record a dispatch if anything is due,
                       exit 1 otherwise (Orca records a skipped run).
  --list-due           print the due items as JSON (no state change).
  --pending            print items dispatched in the last 60 min and not yet marked
                       done/failed (what the ingest agent should work on after precheck).
  --mark-done BANK [DATE]   mark an item ingested (DATE defaults to the due item's date).
  --mark-failed BANK [DATE] give up on an item (e.g. statement never published).
  --not-published BANK [DATE]  statement not on the official site yet: release the item so the
                       next slot (15 min later) retries it. Retries are capped by MAX_ATTEMPTS
                       (3 dispatches = the first try + 2 retries); after the last one the agent
                       should --mark-failed and log it.
  --status             print every tracked item and its state.
  --refresh-rba-schedule  re-read the RBA calendar now (otherwise weekly, from the precheck).
  --backup-wiki [TAG]  tar.gz of wiki/ without wiki/images (~3 MB) into ~/obsidian/wiki-trades-backups/;
                       the ingest agent runs it before writing anything (wiki/ is not in git).
Flags: --now "YYYY-MM-DD HH:MM" (SGT, for testing), --dry-run (no state writes).

State: scripts/cb_statement_state.json  { "YYYY-MM-DD:BANK": {...} }
"""
import argparse
import json
import os
import re
import sys
import tarfile
import html as htmllib
import urllib.error
import urllib.request
from datetime import datetime, timedelta

here = os.path.dirname(os.path.abspath(__file__))
wiki_root = os.path.abspath(os.path.join(here, ".."))
note_path = os.path.join(wiki_root, "wiki", "notes", "economic-calendar.md")
state_path = os.environ.get("CB_STATE_PATH") or os.path.join(here, "cb_statement_state.json")   # env: tests only
rba_schedule_path = os.path.join(here, "cb_rba_schedule.json")

RBA_CALENDAR_URL = "https://www.rba.gov.au/schedules-events/calendar/"
RBA_PC_URL = "https://www.rba.gov.au/speeches/{y}/mc-gov-{d}.html"
RBA_MIN_URL = "https://www.rba.gov.au/monetary-policy/rba-board-minutes/{y}/{d}.html"
RBA_SCHEDULE_MAX_AGE_DAYS = 7
HTTP_TIMEOUT = 12         # seconds per request; Orca's precheck timeout is 60 s
# follow-up documents: start checking, stop after, check at most this often
EXTRA_KINDS = {
    "RBA-PC":  {"kind": "press_conference", "start_after_min": 60, "window_hours": 14 * 24, "probe_every_min": 60},
    "RBA-MIN": {"kind": "minutes", "start_after_min": 10,
                "window_hours": 72, "probe_every_min": 0},
}

DELAY_MIN = 10            # run this long after the scheduled release
CATCHUP_HOURS = 6         # ignore events older than this (first-run / long outage guard)
REDISPATCH_MIN = 40       # don't re-dispatch an item sooner than this (agent may still be working)
MAX_ATTEMPTS = 3          # first try + 2 retries (15 min apart, via --not-published) without a --mark-done

# currency -> bank, and the Forex Factory event names that are the *statement* itself
BANK_BY_CCY = {"USD": "Fed", "EUR": "ECB", "GBP": "BoE", "JPY": "BoJ",
               "AUD": "RBA", "NZD": "RBNZ", "CHF": "SNB", "CAD": "BoC"}
STATEMENT_RE = re.compile(
    r"(FOMC Statement|Rate Statement|Monetary Policy Statement|Monetary Policy Summary|"
    r"Monetary Policy Assessment|Monetary Policy Meeting Statement|Policy Rate)", re.I)
EXCLUDE_RE = re.compile(r"(Minutes|Press Conference|Speaks|Speech|Meeting Minutes|Summary of Opinions)", re.I)

ROW_RE = re.compile(
    r"^\|\s*(\d{4}-\d{2}-\d{2})\s*\|\s*(\d{2}:\d{2})\s*\|\s*([A-Z]+)\s*\|\s*(.*?)\s*\|")


def load_state():
    try:
        with open(state_path, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {}


def save_state(state):
    with open(state_path, "w", encoding="utf-8") as f:
        json.dump(state, f, indent=2, sort_keys=True)


def statement_events():
    """Earliest statement event per (bank, date) from the calendar note."""
    found = {}
    try:
        lines = open(note_path, encoding="utf-8").read().splitlines()
    except FileNotFoundError:
        return found
    for ln in lines:
        m = ROW_RE.match(ln)
        if not m:
            continue
        date, time, ccy, name = m.groups()
        bank = BANK_BY_CCY.get(ccy)
        if not bank or EXCLUDE_RE.search(name) or not STATEMENT_RE.search(name):
            continue
        # "Policy Rate" rows (rate figure) are only a fallback when no statement row exists
        key = "%s:%s" % (date, bank)
        when = datetime.strptime("%s %s" % (date, time), "%Y-%m-%d %H:%M")
        weak = bool(re.search(r"Policy Rate", name, re.I)) and not re.search(r"Statement|Summary|Assessment", name, re.I)
        cur = found.get(key)
        if cur is None or (cur["weak"] and not weak) or (weak == cur["weak"] and when < cur["release"]):
            found[key] = {"bank": bank, "date": date, "event": name, "release": when, "weak": weak}
    return found


MONTHS = ["January", "February", "March", "April", "May", "June", "July",
          "August", "September", "October", "November", "December"]
CAL_DATE_RE = re.compile(r"^(\d{1,2}) (%s) (\d{4})$" % "|".join(MONTHS))
CAL_TIME_RE = re.compile(r"^(\d{1,2})\.(\d{2}) (am|pm) (AEDT|AEST)$")
CAL_MINUTES_RE = re.compile(r"^Minutes of the (%s) (\d{4}) Monetary Policy (?:Board )?Meeting$" % "|".join(MONTHS))


def http_get(url):
    """(status, body). Python's default user agent on purpose: rba.gov.au 403s browser-like ones."""
    try:
        with urllib.request.urlopen(url, timeout=HTTP_TIMEOUT) as r:
            return r.status, r.read()
    except urllib.error.HTTPError as e:
        return e.code, b""
    except Exception:
        return None, b""


def sydney_to_sgt(date_text, time_text):
    d = CAL_DATE_RE.match(date_text)
    t = CAL_TIME_RE.match(time_text)
    hour = int(t.group(1)) % 12 + (12 if t.group(3) == "pm" else 0)
    local = datetime(int(d.group(3)), MONTHS.index(d.group(2)) + 1, int(d.group(1)), hour, int(t.group(2)))
    offset = 11 if t.group(4) == "AEDT" else 10      # the page labels each time AEDT or AEST
    return local - timedelta(hours=offset - 8)


def parse_rba_calendar(page):
    """Media conferences (decision dates) and minutes releases from the RBA calendar page."""
    text = re.sub(r"<script.*?</script>|<style.*?</style>", "", page, flags=re.S)
    text = htmllib.unescape(re.sub(r"<[^>]+>", "\n", text)).replace("\xa0", " ")   # dates use &nbsp;
    lines = [re.sub(r"\s+", " ", l).strip() for l in text.splitlines() if l.strip()]

    filler = re.compile(r"^(Audio|Video|Transcript|Q&A Transcript|[\d.]+\s?MB)$")

    def date_time_after(i):
        """The event's own date and time: only media badges (Audio, 38MB...) may sit between
        the title and its date, and the time must follow the date directly. A title that is
        just a link label (no date of its own) returns None instead of borrowing the next
        event's date."""
        j = i + 1
        while j < len(lines) and j <= i + 4 and filler.match(lines[j]):
            j += 1
        if j + 1 < len(lines) and CAL_DATE_RE.match(lines[j]) and CAL_TIME_RE.match(lines[j + 1]):
            return lines[j], lines[j + 1]
        return None

    conferences, minutes_by_month = {}, {}
    for i, line in enumerate(lines):
        mm = CAL_MINUTES_RE.match(line)
        if line != "Media conference" and not mm:
            continue
        found = date_time_after(i)
        if not found:
            continue
        release = sydney_to_sgt(*found)
        if mm:
            minutes_by_month[(mm.group(1), mm.group(2))] = release
        else:
            d = CAL_DATE_RE.match(found[0])
            iso = "%s-%02d-%02d" % (d.group(3), MONTHS.index(d.group(2)) + 1, int(d.group(1)))
            conferences[iso] = release
    minutes = {}
    for (month, year), release in minutes_by_month.items():
        # the minutes URL is keyed by the decision date = that month's media conference
        dates = [d for d in conferences if d.startswith("%s-%02d" % (year, MONTHS.index(month) + 1))]
        if len(dates) == 1:
            minutes[dates[0]] = release
    fmt = "%Y-%m-%d %H:%M"
    return {"media_conferences": {d: r.strftime(fmt) for d, r in sorted(conferences.items())},
            "minutes": {d: r.strftime(fmt) for d, r in sorted(minutes.items())}}


def load_rba_schedule(now, allow_fetch=True, force=False, write=True):
    """Cached RBA schedule; re-read from the RBA calendar when older than a week."""
    try:
        with open(rba_schedule_path, encoding="utf-8") as f:
            sched = json.load(f)
    except Exception:
        sched = {}
    fetched = sched.get("fetched")
    stale = not fetched or now - datetime.strptime(fetched, "%Y-%m-%d %H:%M") > timedelta(days=RBA_SCHEDULE_MAX_AGE_DAYS)
    if allow_fetch and (force or stale):
        status, body = http_get(RBA_CALENDAR_URL)
        if status == 200:
            fresh = parse_rba_calendar(body.decode("utf-8", "replace"))
            if fresh["media_conferences"] and fresh["minutes"]:
                sched = dict(fresh, fetched=now.strftime("%Y-%m-%d %H:%M"), source=RBA_CALENDAR_URL,
                             note="times are SGT, converted from the page's AEDT/AEST labels")
                if write:
                    with open(rba_schedule_path, "w", encoding="utf-8") as f:
                        json.dump(sched, f, indent=2, sort_keys=True)
            else:
                print("warning: RBA calendar parsed to nothing; keeping the cached schedule", file=sys.stderr)
        else:
            print("warning: RBA calendar fetch failed (%s); keeping the cached schedule" % status, file=sys.stderr)
    return sched


def extra_events(sched):
    """RBA follow-up documents (media-conference transcript, minutes), keyed by decision date."""
    out = []
    for bank, table, url, label in (
            ("RBA-PC", "media_conferences", RBA_PC_URL, "RBA Governor media conference transcript"),
            ("RBA-MIN", "minutes", RBA_MIN_URL, "RBA Monetary Policy Board minutes")):
        cfg = EXTRA_KINDS[bank]
        for date, rel in (sched.get(table) or {}).items():
            release = datetime.strptime(rel, "%Y-%m-%d %H:%M")
            earliest = release + timedelta(minutes=cfg["start_after_min"])
            out.append(("%s:%s" % (date, bank), {
                "bank": bank, "date": date, "event": label, "kind": cfg["kind"], "release": release,
                "earliest": earliest, "until": earliest + timedelta(hours=cfg["window_hours"]),
                "probe_every_min": cfg["probe_every_min"], "url": url.format(y=date[:4], d=date),
                "related_source": "wiki/sources/rba-decision-%s.md" % date}))
    return dict(out)


def all_events(sched):
    evs = {k: dict(v, kind="statement") for k, v in statement_events().items()}
    evs.update(extra_events(sched))
    return evs


def item_json(key, ev, st):
    out = {"key": key, "bank": ev["bank"], "date": ev["date"], "event": ev["event"], "kind": ev["kind"],
           "release_sgt": ev["release"].strftime("%Y-%m-%d %H:%M"), "attempts": st.get("attempts", 0)}
    if ev.get("url"):
        out["url"] = ev["url"]
        out["related_source"] = ev["related_source"]
    return out


def extra_due(key, ev, st, now):
    """Follow-up documents: inside their window, and the page exists. Records each probe in st."""
    if now < ev["earliest"] or now > ev["until"]:
        return False
    last = st.get("last_probe")
    if last and st.get("last_probe_status") != 200 and \
            now - datetime.strptime(last, "%Y-%m-%d %H:%M") < timedelta(minutes=ev["probe_every_min"]):
        return False
    status, _ = http_get(ev["url"])
    st["last_probe"] = now.strftime("%Y-%m-%d %H:%M")
    st["last_probe_status"] = status
    return status == 200


def due_items(state, now, sched=None):
    out = []
    for key, ev in extra_events(sched or {}).items():
        st = state.get(key, {})
        if st.get("done") or st.get("failed") or st.get("attempts", 0) >= MAX_ATTEMPTS:
            continue
        last = st.get("last_dispatch")
        if last and now - datetime.strptime(last, "%Y-%m-%d %H:%M") < timedelta(minutes=REDISPATCH_MIN):
            continue
        if now < ev["earliest"] or now > ev["until"]:
            continue
        st = state.setdefault(key, {})
        if extra_due(key, ev, st, now):
            out.append(item_json(key, ev, st))
    for key, ev in statement_events().items():
        trigger = ev["release"] + timedelta(minutes=DELAY_MIN)
        st = state.get(key, {})
        if st.get("done") or st.get("failed"):
            continue
        if now < trigger:
            continue
        if now > trigger + timedelta(hours=CATCHUP_HOURS):
            continue
        if st.get("attempts", 0) >= MAX_ATTEMPTS:
            continue
        last = st.get("last_dispatch")
        if last and now - datetime.strptime(last, "%Y-%m-%d %H:%M") < timedelta(minutes=REDISPATCH_MIN):
            continue
        out.append(item_json(key, dict(ev, kind="statement"), st))
    return sorted(out, key=lambda x: x["release_sgt"])


def backup_wiki(now, tag):
    dest_dir = os.path.join(os.path.dirname(wiki_root), "wiki-trades-backups")
    os.makedirs(dest_dir, exist_ok=True)
    tag = re.sub(r"[^A-Za-z0-9_-]+", "-", tag).strip("-") or "cb-ingest"
    dest = os.path.join(dest_dir, "wiki-%s-%s.tar.gz" % (now.strftime("%Y-%m-%d-%H%M"), tag))
    with tarfile.open(dest, "w:gz") as tar:
        tar.add(os.path.join(wiki_root, "wiki"), arcname="wiki",
                filter=lambda ti: None if ti.name == "wiki/images" or ti.name.startswith("wiki/images/") else ti)
    print("backed up wiki/ (without images) to %s (%.1f MB)" % (dest, os.path.getsize(dest) / 1e6))
    return 0


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--list-due", action="store_true")
    ap.add_argument("--pending", action="store_true")
    ap.add_argument("--mark-done", nargs="+", metavar=("BANK", "DATE"))
    ap.add_argument("--mark-failed", nargs="+", metavar=("BANK", "DATE"))
    ap.add_argument("--not-published", nargs="+", metavar=("BANK", "DATE"))
    ap.add_argument("--status", action="store_true")
    ap.add_argument("--refresh-rba-schedule", action="store_true")
    ap.add_argument("--backup-wiki", nargs="?", const="cb-ingest", metavar="TAG")
    ap.add_argument("--now")
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args()
    now = datetime.strptime(a.now, "%Y-%m-%d %H:%M") if a.now else datetime.now()  # machine clock is SGT
    if a.backup_wiki:
        return backup_wiki(now, a.backup_wiki)
    state = load_state()
    precheck = not (a.status or a.pending or a.mark_done or a.mark_failed or a.not_published or a.list_due)
    sched = load_rba_schedule(now, allow_fetch=precheck or a.refresh_rba_schedule,
                              force=a.refresh_rba_schedule, write=not a.dry_run)

    if a.refresh_rba_schedule:
        print("RBA schedule (SGT): %d media conferences, %d minutes releases; fetched %s" % (
            len(sched.get("media_conferences", {})), len(sched.get("minutes", {})), sched.get("fetched")))
        for d, r in sched.get("minutes", {}).items():
            if r >= now.strftime("%Y-%m-%d"):
                print("  minutes of the %s decision: %s SGT" % (d, r))
        return 0

    if a.status:
        for key, ev in sorted(all_events(sched).items()):
            if ev["kind"] != "statement" and not (now - timedelta(days=30) <= ev["until"]
                                                  and ev["earliest"] <= now + timedelta(days=45)):
                continue   # follow-up documents long past or months ahead
            extra = ""
            if ev["kind"] != "statement":
                extra = "  window %s to %s" % (ev["earliest"].strftime("%m-%d %H:%M"), ev["until"].strftime("%m-%d %H:%M"))
            print("%s  %s  release %s%s  %s" % (key, ev["event"], ev["release"].strftime("%m-%d %H:%M"), extra,
                                               json.dumps(state.get(key, {}))))
        return 0

    for flag, field in ((a.mark_done, "done"), (a.mark_failed, "failed"), (a.not_published, "waiting")):
        if flag:
            bank = flag[0]
            date = flag[1] if len(flag) > 1 else None
            keys = [k for k in all_events(sched) if k.endswith(":" + bank) and (date is None or k.startswith(date))]
            if date is None:   # default: most recent dispatched item for that bank
                keys = [k for k in keys if k in state and state[k].get("last_dispatch")] or [k for k in keys if k in state] or keys
                keys = sorted(keys)[-1:]
            if not keys:
                print("no matching item for %s %s" % (bank, date or ""), file=sys.stderr)
                return 2
            for k in keys:
                if field == "waiting":   # release the cooldown so the next slot retries; attempts stay counted
                    state.setdefault(k, {}).pop("last_dispatch", None)
                    print("released %s for retry (attempts so far: %d of %d)" % (k, state[k].get("attempts", 0), MAX_ATTEMPTS))
                else:
                    state.setdefault(k, {})[field] = now.strftime("%Y-%m-%d %H:%M")
                    print("marked %s %s" % (k, field))
            if not a.dry_run:
                save_state(state)
            return 0

    if a.pending:
        out = []
        for key, ev in all_events(sched).items():
            st = state.get(key, {})
            last = st.get("last_dispatch")
            if st.get("done") or st.get("failed") or not last:
                continue
            if now - datetime.strptime(last, "%Y-%m-%d %H:%M") > timedelta(minutes=60):
                continue
            out.append(item_json(key, ev, st))
        print(json.dumps(sorted(out, key=lambda x: x["release_sgt"]), indent=2))
        return 0

    items = due_items(state, now, sched)
    if a.list_due:     # probes the follow-up pages but records nothing
        print(json.dumps(items, indent=2))
        return 0

    # precheck mode
    if not items:
        if not a.dry_run:
            save_state(state)      # keeps the follow-up page probe times
        print("no central bank statement due")
        return 1
    for it in items:
        s = state.setdefault(it["key"], {})
        s["attempts"] = s.get("attempts", 0) + 1
        s["last_dispatch"] = now.strftime("%Y-%m-%d %H:%M")
    if not a.dry_run:
        save_state(state)
    print("due: " + ", ".join("%s (%s, %s SGT)" % (i["bank"], i["kind"], i["release_sgt"]) for i in items))
    return 0


if __name__ == "__main__":
    sys.exit(main())
