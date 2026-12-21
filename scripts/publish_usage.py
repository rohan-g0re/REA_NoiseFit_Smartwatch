#!/usr/bin/env python3
"""Publish Claude usage (usage.json + usage.txt + usage.ics) to a SECRET GitHub gist via `gh`.

An iOS Shortcut can GET the stable raw URL and show a notification
(see docs/ios-shortcut-recipe.md), and iOS Calendar can subscribe to the
usage.ics feed so NoiseFit's calendar sync shows it on the watch
(see docs/ios-calendar-recipe.md). Stdlib only; needs `gh auth login` done.

Usage:
  python -I scripts/publish_usage.py              # create gist once, then update it
  python -I scripts/publish_usage.py --dry-run    # build + print files, no gh calls
  python -I scripts/publish_usage.py --validate   # build usage.ics, parse it back, exit !=0 on error
  python -I scripts/publish_usage.py --every 30   # loop, publish every 30 minutes
  python -I scripts/publish_usage.py --print-urls # show stored URLs and exit
  option: --weekly-budget TOKENS  (fallback for the weekly %, see scripts/claude_limits.py)

usage.txt (5 lines, parsed by the watch app's notification listener; formats in docs/claude-app-design.md 2.3):
  Today 16.3M tok / 1 sess
  7d 1.4B tok / 6 sess / 83%          <- " / N%" = % of the weekly plan limit used; omitted when unknown
  Out 98.6k today
  Active: yes
  Days 0 500M 558M 14.5M 37.7M 230M 16.3M   <- 7 daily totals, oldest -> today

State: ~/.rea_watch_gist.json  {"id", "html_url", "raw_json", "raw_txt", "raw_ics"}
Raw URLs have no commit sha, so they always serve the latest revision
(GitHub's raw CDN may lag a few minutes).
"""
import argparse
import datetime as dt
import importlib.util
import json
import os
import re
import subprocess
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
USAGE_SCRIPT = os.path.join(HERE, "claude_usage.py")
LIMITS_SCRIPT = os.path.join(HERE, "claude_limits.py")
STATE = os.path.join(os.path.expanduser("~"), ".rea_watch_gist.json")
DESC = "REA_Watch Claude usage (auto-updated)"
# Dropped from the published JSON: local file paths / session ids, scan stats.
PRIVATE_KEYS = ("top_sessions", "scan")
FILES = ("usage.json", "usage.txt", "usage.ics")
# Watch display limits (characters of unescaped text).
SUMMARY_MAX, DESC_MAX = 60, 250
HISTORY_DAYS = 7  # all-day events: today + previous days, 7 max
# Windows: children get no console window, so a pythonw scheduled run stays invisible.
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


class GhError(RuntimeError):
    pass


def _load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def load_human():
    return _load("claude_usage", USAGE_SCRIPT).human


def week_days(per_day, today):
    """7 daily totals, oldest -> today, plus YYYYMMDD of the oldest day."""
    days = [int((per_day.get((today - dt.timedelta(days=6 - i)).isoformat()) or {}).get("total", 0))
            for i in range(7)]
    return days, int((today - dt.timedelta(days=6)).strftime("%Y%m%d"))


# ---------------------------------------------------------------- iCalendar

def ics_text(s, limit):
    """Cap visible text, then escape per RFC 5545 3.3.11."""
    s = s[:limit]
    return (s.replace("\\", "\\\\").replace(";", "\\;").replace(",", "\\,")
            .replace("\r\n", "\\n").replace("\n", "\\n"))


def fold(line):
    """Fold to <=75 octets per physical line, never splitting a UTF-8 char."""
    if len(line.encode("utf-8")) <= 75:
        return line
    parts, cur, limit = [], b"", 75
    for ch in line:
        e = ch.encode("utf-8")
        if len(cur) + len(e) > limit:
            parts.append(cur.decode("utf-8"))
            cur, limit = b"", 74  # continuation lines start with one space
        cur += e
    parts.append(cur.decode("utf-8"))
    return "\r\n ".join(parts)


def utc(t):
    return t.astimezone(dt.timezone.utc).strftime("%Y%m%dT%H%M%SZ")


def build_ics(data, lines, short, human, now=None):
    now = now or dt.datetime.now().astimezone()
    stamp, seq = utc(now), str(int(now.timestamp() // 60))
    slot = now.replace(minute=0 if now.minute < 30 else 30, second=0, microsecond=0)
    today = now.date()
    td = data["today"]
    out = ["BEGIN:VCALENDAR", "PRODID:-//REA_Watch//Claude usage//EN", "VERSION:2.0",
           "CALSCALE:GREGORIAN", "METHOD:PUBLISH", "X-WR-CALNAME:Claude usage",
           "REFRESH-INTERVAL;VALUE=DURATION:PT30M", "X-PUBLISHED-TTL:PT30M"]
    common = ["DTSTAMP:" + stamp, "LAST-MODIFIED:" + stamp, "SEQUENCE:" + seq,
              "TRANSP:TRANSPARENT"]
    # Event A: timed, current half-hour slot, so it tops the watch's day view.
    out += ["BEGIN:VEVENT", "UID:claude-usage-today@rea-watch"] + common + [
        "DTSTART:" + utc(slot), "DTEND:" + utc(slot + dt.timedelta(minutes=30)),
        "SUMMARY:" + ics_text("Claude " + short, SUMMARY_MAX),
        "DESCRIPTION:" + ics_text("\n".join(lines), DESC_MAX), "END:VEVENT"]

    def allday(uid, day, summary):
        return (["BEGIN:VEVENT", "UID:" + uid] + common + [
            "DTSTART;VALUE=DATE:" + day.strftime("%Y%m%d"),
            "DTEND;VALUE=DATE:" + (day + dt.timedelta(days=1)).strftime("%Y%m%d"),
            "SUMMARY:" + ics_text(summary, SUMMARY_MAX), "END:VEVENT"])

    # Event B: all-day today.
    out += allday("claude-usage-day@rea-watch", today, "Claude today: %s tok, %d sess, out %s"
                  % (human(td["total"]), td["sessions"], human(td["output"])))
    # History: previous days from per_day (per_day has no per-day session count).
    per_day = data.get("per_day") or {}
    for back in range(1, HISTORY_DAYS):
        day = today - dt.timedelta(days=back)
        d = per_day.get(day.isoformat())
        if not d or not d.get("total"):
            continue
        out += allday("claude-usage-day-%s@rea-watch" % day.strftime("%Y%m%d"), day,
                      "Claude %s: %s tok, out %s" % (day.strftime("%a %d"), human(d["total"]),
                                                    human(d.get("output", 0))))
    out.append("END:VCALENDAR")
    return "".join(fold(l) + "\r\n" for l in out)


_NAME = re.compile(r"^[A-Za-z0-9-]+$")
_UNESC = re.compile(r"(?<!\\)(?:\\\\)*[,;]")
_REQ = {"VCALENDAR": ("PRODID", "VERSION"),
        "VEVENT": ("UID", "DTSTAMP", "DTSTART", "SUMMARY")}


def _unescape(v):
    return re.sub(r"\\([\\;,nN])", lambda m: "\n" if m.group(1) in "nN" else m.group(1), v)


def validate_ics(text):
    """Tiny stdlib RFC 5545 checker. Returns (errors, stats)."""
    errs = []
    bare = text.replace("\r\n", "")
    if "\n" in bare or "\r" in bare:
        errs.append("bare CR or LF (lines must end with CRLF)")
    if not text.endswith("\r\n"):
        errs.append("file does not end with CRLF")
    phys = text.split("\r\n")
    if phys and phys[-1] == "":
        phys.pop()
    logical = []
    for i, p in enumerate(phys, 1):
        n = len(p.encode("utf-8"))
        if n > 75:
            errs.append("line %d is %d octets (>75, not folded)" % (i, n))
        if p[:1] in (" ", "\t"):
            if not logical:
                errs.append("line %d: continuation with nothing to continue" % i)
            else:
                logical[-1] = (logical[-1][0], logical[-1][1] + p[1:])
        else:
            logical.append((i, p))
    if not logical or logical[0][1] != "BEGIN:VCALENDAR":
        errs.append("first line is not BEGIN:VCALENDAR")
    stack, props, uids, events, closed = [], [], set(), 0, False
    for i, l in logical:
        if closed:
            errs.append("line %d: content after END:VCALENDAR" % i)
            break
        if ":" not in l:
            errs.append("line %d: no ':' in %r" % (i, l[:40]))
            continue
        head, val = l.split(":", 1)
        name = head.split(";", 1)[0].upper()
        if not _NAME.match(name):
            errs.append("line %d: bad property name %r" % (i, name))
        if name == "BEGIN":
            if not stack and val != "VCALENDAR":
                errs.append("line %d: top-level component is %s" % (i, val))
            stack.append(val)
            props.append({})
            continue
        if name == "END":
            if not stack or stack[-1] != val:
                errs.append("line %d: END:%s does not match %s"
                            % (i, val, stack[-1] if stack else "nothing"))
                continue
            comp, seen = stack.pop(), props.pop()
            for r in _REQ.get(comp, ()):
                if r not in seen:
                    errs.append("%s ending line %d missing %s" % (comp, i, r))
            if comp == "VEVENT":
                events += 1
                uid = seen.get("UID")
                if uid in uids:
                    errs.append("duplicate UID %s" % uid)
                uids.add(uid)
                s, e = seen.get("DTSTART"), seen.get("DTEND")
                if s and e and len(s) == len(e) and e <= s:
                    errs.append("event %s: DTEND not after DTSTART" % uid)
            closed = not stack
            continue
        if not stack:
            errs.append("line %d: property outside any component" % i)
            continue
        props[-1][name] = val
        if name in ("SUMMARY", "DESCRIPTION"):
            if _UNESC.search(val):
                errs.append("line %d: unescaped ',' or ';' in %s" % (i, name))
            lim = SUMMARY_MAX if name == "SUMMARY" else DESC_MAX
            if len(_unescape(val)) > lim:
                errs.append("line %d: %s longer than %d chars" % (i, name, lim))
    if stack:
        errs.append("unclosed components: %s" % ",".join(stack))
    if events == 0:
        errs.append("no VEVENTs")
    return errs, {"physical_lines": len(phys), "events": events}


# ---------------------------------------------------------------- build/publish

def build(weekly_budget=None):
    """One log scan (--json); text lines reproduce claude_usage.py's formats, plus the plan-limit % and Days."""
    p = subprocess.run([sys.executable, "-I", USAGE_SCRIPT, "--json"],
                       capture_output=True, text=True, creationflags=NO_WINDOW)
    if p.returncode != 0:
        raise RuntimeError("claude_usage.py failed: %s" % p.stderr.strip())
    data = json.loads(p.stdout)
    human = load_human()
    td, wk = data["today"], data["last_7d"]
    lim = _load("claude_limits", LIMITS_SCRIPT).resolve(wk["total"], weekly_budget)
    days, day0 = week_days(data.get("per_day") or {}, dt.datetime.now().astimezone().date())
    wk.update({"days": days, "day0": day0, "pct": lim["week_pct"], "resets": lim["week_resets"],
               "pct_src": None if lim["week_pct"] is None else
               ("budget" if lim["source"] == "budget" else "api")})
    data["session_5h"] = {"pct": lim["session_pct"], "resets": lim["session_resets"]}
    lines = [
        "Today %s tok / %d sess" % (human(td["total"]), td["sessions"]),
        "7d %s tok / %d sess%s" % (human(wk["total"]), wk["sessions"],
                                   "" if wk["pct"] is None else " / %d%%" % wk["pct"]),
        "Out %s today" % human(td["output"]),
        "Active: %s" % ("yes" if data["active_now"] else "no"),
        "Days " + " ".join(human(n) for n in days),
    ]
    short = ("%s/%ss 7d %s%s" % (human(td["total"]), td["sessions"], human(wk["total"]),
                                 " *" if data["active_now"] else ""))[:24]
    for k in PRIVATE_KEYS:
        data.pop(k, None)
    data["text_short"] = short
    data["text_lines"] = lines
    data["generated"] = data.get("generated") or time.strftime("%Y-%m-%dT%H:%M:%S%z")
    # usage.ics keeps its original 4-line description (no %, no Days line).
    ics_lines = lines[:1] + ["7d %s tok / %d sess" % (human(wk["total"]), wk["sessions"])] + lines[2:4]
    ics = build_ics(data, ics_lines, short, human)
    return json.dumps(data, indent=1) + "\n", "\n".join(lines) + "\n", ics


def gh(args, input_text=None):
    try:
        p = subprocess.run(["gh"] + args, input=input_text, capture_output=True,
                           text=True, encoding="utf-8", creationflags=NO_WINDOW)
    except FileNotFoundError:
        raise GhError("gh CLI not found on PATH")
    if p.returncode != 0:
        raise GhError("gh %s failed (exit %d):\n%s" % (args[0], p.returncode,
                                                       (p.stderr or p.stdout).strip()))
    return p.stdout


def raw_urls(user, gid):
    base = "https://gist.githubusercontent.com/%s/%s/raw/" % (user, gid)
    return tuple(base + f for f in FILES)


def load_state():
    try:
        with open(STATE, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def save_state(st):
    with open(STATE, "w", encoding="utf-8") as f:
        json.dump(st, f, indent=1)


def publish(json_text, txt_text, ics):
    contents = dict(zip(FILES, (json_text, txt_text, ics)))
    st = load_state()
    if st and st.get("id"):
        # Update all files in one revision (JSON body carries the ICS CRLFs as-is).
        body = json.dumps({"files": {n: {"content": c} for n, c in contents.items()}})
        gh(["api", "-X", "PATCH", "gists/%s" % st["id"], "--input", "-",
            "--jq", ".id"], input_text=body)
        if not st.get("raw_ics"):
            st["raw_ics"] = st["raw_json"].rsplit("/", 1)[0] + "/usage.ics"
            save_state(st)
        return st, False
    with tempfile.TemporaryDirectory(prefix="rea_watch_") as d:
        paths = []
        for n, c in contents.items():
            p = os.path.join(d, n)
            with open(p, "w", encoding="utf-8", newline="") as f:
                f.write(c)
            paths.append(p)
        # First run: secret gist (gh default; no --public).
        out = gh(["gist", "create", "-d", DESC] + paths).strip()
    html_url = out.splitlines()[-1].strip()
    gid = html_url.rstrip("/").rsplit("/", 1)[-1]
    user = gh(["api", "gists/%s" % gid, "--jq", ".owner.login"]).strip()
    rj, rt, ri = raw_urls(user, gid)
    st = {"id": gid, "html_url": html_url, "raw_json": rj, "raw_txt": rt, "raw_ics": ri}
    save_state(st)
    return st, True


def print_urls(st):
    print("gist:     %s" % st["html_url"])
    print("raw_json: %s" % st["raw_json"])
    print("raw_txt:  %s" % st["raw_txt"])
    if st.get("raw_ics"):
        print("raw_ics:  %s" % st["raw_ics"])


def check_ics(ics):
    errs, stats = validate_ics(ics)
    for e in errs:
        print("ICS error: %s" % e, file=sys.stderr)
    return errs, stats


def run_once(dry, weekly_budget=None):
    json_text, txt_text, ics = build(weekly_budget)
    if dry:
        print("--- usage.txt ---")
        sys.stdout.write(txt_text)
        print("--- usage.ics --- (CRLF shown as newlines)")
        sys.stdout.write(ics.replace("\r\n", "\n"))
        print("--- usage.json ---")
        sys.stdout.write(json_text)
        print("(dry run: no gh calls)")
        return 0
    if check_ics(ics)[0]:
        raise RuntimeError("refusing to publish invalid usage.ics")
    st, created = publish(json_text, txt_text, ics)
    print("%s gist %s at %s" % ("created" if created else "updated", st["id"],
                                time.strftime("%H:%M:%S")))
    print_urls(st)
    return 0


def run_validate():
    ics = build()[2]
    errs, stats = check_ics(ics)
    if errs:
        print("usage.ics INVALID (%d errors)" % len(errs))
        return 1
    print("usage.ics OK: %d physical lines, %d events, %d bytes, CRLF, folded <=75 octets"
          % (stats["physical_lines"], stats["events"], len(ics.encode("utf-8"))))
    return 0


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--dry-run", action="store_true", help="build and print files, no gh calls")
    ap.add_argument("--validate", action="store_true",
                    help="build usage.ics, parse it back, exit non-zero on error")
    ap.add_argument("--every", type=float, metavar="N", help="loop, publishing every N minutes")
    ap.add_argument("--print-urls", action="store_true", help="print stored URLs and exit")
    ap.add_argument("--weekly-budget", type=int, metavar="TOKENS",
                    help="fallback weekly token budget for the 7d %% when the OAuth usage endpoint is unavailable")
    a = ap.parse_args(argv)

    if a.print_urls:
        st = load_state()
        if not st:
            print("no gist yet (%s missing); run without flags first" % STATE, file=sys.stderr)
            return 1
        print_urls(st)
        return 0
    try:
        if a.validate:
            return run_validate()
        if not a.every:
            return run_once(a.dry_run, a.weekly_budget)
        if a.every < 1:
            print("--every must be >= 1 minute", file=sys.stderr)
            return 2
        while True:
            try:
                run_once(a.dry_run, a.weekly_budget)
            except GhError as e:  # keep looping on transient network/gh errors
                print(str(e), file=sys.stderr)
            sys.stdout.flush()
            time.sleep(a.every * 60)
    except GhError as e:
        print(str(e), file=sys.stderr)
        return 1
    except RuntimeError as e:
        print(str(e), file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        return 130


if __name__ == "__main__":
    sys.exit(main())
