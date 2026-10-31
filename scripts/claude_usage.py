#!/usr/bin/env python3
"""Summarise Claude Code token usage from local session logs for a watch widget.

Reads ~/.claude/projects/**/*.jsonl line by line (stdlib only, no network).
Each assistant event carries message.usage; one API message can be logged on
several lines (one per content block) with the same message.id, so usage is
de-duplicated per message id (largest value per field wins).

Usage:
  python -I scripts/claude_usage.py                 # 3-4 short lines
  python -I scripts/claude_usage.py --short         # one line, <= 24 chars
  python -I scripts/claude_usage.py --json          # machine readable
  options: --root DIR  --since-days N  --mtime-days N (default 8)
"""
import argparse
import json
import os
import sys
import time
from datetime import datetime, timedelta, timezone

DEFAULT_ROOT = os.path.join(os.path.expanduser("~"), ".claude", "projects")
FIELDS = ("input", "output", "cache_create", "cache_read")
USAGE_KEYS = ("input_tokens", "output_tokens",
              "cache_creation_input_tokens", "cache_read_input_tokens")
ACTIVE_SECONDS = 10 * 60
NEEDLE_USAGE = b'"usage"'
NEEDLE_ASSISTANT = b'"assistant"'


def iter_files(root, min_mtime):
    """Yield (path, mtime) for *.jsonl files under root newer than min_mtime."""
    for dirpath, _dirs, files in os.walk(root):
        for name in files:
            if not name.endswith(".jsonl"):
                continue
            path = os.path.join(dirpath, name)
            try:
                mt = os.stat(path).st_mtime
            except OSError:
                continue
            if mt >= min_mtime:
                yield path, mt


def parse_ts(ts):
    """ISO timestamp -> aware datetime in local time, or None."""
    if not isinstance(ts, str) or not ts:
        return None
    try:
        if ts.endswith("Z"):
            ts = ts[:-1] + "+00:00"
        dt = datetime.fromisoformat(ts)
    except ValueError:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone()


def scan(root, mtime_days, since_days):
    now = time.time()
    min_mtime = now - mtime_days * 86400 if mtime_days and mtime_days > 0 else 0
    since_dt = None
    if since_days is not None and since_days > 0:
        today0 = datetime.now().astimezone().replace(hour=0, minute=0, second=0, microsecond=0)
        since_dt = today0 - timedelta(days=since_days - 1)

    # msg_key -> [day, model, session, in, out, cc, cr]
    msgs = {}
    anon = 0
    stats = {"files": 0, "bytes": 0, "lines": 0, "bad_lines": 0, "active_files": 0}
    latest_mtime = 0.0

    for path, mt in iter_files(root, min_mtime):
        stats["files"] += 1
        latest_mtime = max(latest_mtime, mt)
        if now - mt <= ACTIVE_SECONDS:
            stats["active_files"] += 1
        try:
            fh = open(path, "rb")
        except OSError:
            continue
        with fh:
            for raw in fh:  # streams one line at a time
                stats["lines"] += 1
                stats["bytes"] += len(raw)
                # cheap pre-filter: only assistant lines with usage get parsed
                if NEEDLE_USAGE not in raw or NEEDLE_ASSISTANT not in raw:
                    continue
                try:
                    ev = json.loads(raw)
                except (ValueError, UnicodeDecodeError):
                    stats["bad_lines"] += 1
                    continue
                if not isinstance(ev, dict) or ev.get("type") != "assistant":
                    continue
                msg = ev.get("message")
                if not isinstance(msg, dict):
                    continue
                usage = msg.get("usage")
                if not isinstance(usage, dict):
                    continue
                model = msg.get("model") or "unknown"
                if model == "<synthetic>":
                    continue
                dt = parse_ts(ev.get("timestamp"))
                if dt is None:
                    continue
                if since_dt is not None and dt < since_dt:
                    continue
                vals = []
                for k in USAGE_KEYS:
                    v = usage.get(k)
                    vals.append(v if isinstance(v, int) else 0)
                key = msg.get("id") or ev.get("requestId")
                if not key:
                    anon += 1
                    key = ("anon", anon)
                rec = msgs.get(key)
                if rec is None:
                    msgs[key] = [dt.date().isoformat(), model,
                                 ev.get("sessionId") or path] + vals
                else:  # retry / multi-block duplicate: keep the largest values
                    for i, v in enumerate(vals):
                        if v > rec[3 + i]:
                            rec[3 + i] = v
    return msgs, stats, latest_mtime, now


def zero():
    return dict.fromkeys(FIELDS, 0)


def add(acc, rec):
    for i, f in enumerate(FIELDS):
        acc[f] += rec[3 + i]


def total(d):
    return sum(d[f] for f in FIELDS)


def aggregate(msgs, stats, latest_mtime, now):
    today = datetime.now().astimezone().date()
    d7 = (today - timedelta(days=6)).isoformat()
    t = today.isoformat()
    per_day, per_model, per_session = {}, {}, {}
    sess_today, sess_7d = set(), set()
    tok_today, tok_7d = zero(), zero()
    for rec in msgs.values():
        day, model, sess = rec[0], rec[1], rec[2]
        add(per_day.setdefault(day, zero()), rec)
        add(per_model.setdefault(model, zero()), rec)
        s = per_session.setdefault(sess, dict(zero(), first=day, last=day, messages=0))
        add(s, rec)
        s["messages"] += 1
        s["first"] = min(s["first"], day)
        s["last"] = max(s["last"], day)
        if day == t:
            add(tok_today, rec)
            sess_today.add(sess)
        if day >= d7:
            add(tok_7d, rec)
            sess_7d.add(sess)
    for d in (per_day, per_model, per_session):
        for v in d.values():
            v["total"] = total(v)
    top_sessions = sorted(per_session.items(), key=lambda kv: -kv[1]["total"])[:20]
    return {
        "generated": datetime.now().astimezone().isoformat(timespec="seconds"),
        "today": dict(tok_today, total=total(tok_today), sessions=len(sess_today)),
        "last_7d": dict(tok_7d, total=total(tok_7d), sessions=len(sess_7d)),
        "active_now": stats["active_files"] > 0,
        "last_activity_min": round((now - latest_mtime) / 60, 1) if latest_mtime else None,
        "per_day": dict(sorted(per_day.items())),
        "per_model": dict(sorted(per_model.items(), key=lambda kv: -kv[1]["total"])),
        "top_sessions": dict(top_sessions),
        "session_count": len(per_session),
        "messages": len(msgs),
        "scan": stats,
    }


def human(n):
    for div, suf in ((1e9, "B"), (1e6, "M"), (1e3, "k")):
        if n >= div:
            v = n / div
            if v >= 100:
                return "%d%s" % (v, suf)
            return ("%.1f" % v).rstrip("0").rstrip(".") + suf
    return str(int(n))


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--root", default=DEFAULT_ROOT, help="projects dir (default %(default)s)")
    ap.add_argument("--since-days", type=int, default=None,
                    help="only count events from the last N local days (1 = today)")
    ap.add_argument("--mtime-days", type=int, default=8,
                    help="skip files not modified in N days (default 8, covers the 7d stat; 0 = all)")
    g = ap.add_mutually_exclusive_group()
    g.add_argument("--json", action="store_true", help="machine readable output")
    g.add_argument("--short", action="store_true", help="one line <= 24 chars")
    a = ap.parse_args(argv)

    if not os.path.isdir(a.root):
        print("no logs: %s" % a.root, file=sys.stderr)
        return 2
    t0 = time.time()
    msgs, stats, latest, now = scan(a.root, a.mtime_days, a.since_days)
    out = aggregate(msgs, stats, latest, now)
    out["scan"]["seconds"] = round(time.time() - t0, 2)
    out["scan"]["mtime_days"] = a.mtime_days
    out["scan"]["since_days"] = a.since_days

    td, wk = out["today"], out["last_7d"]
    if a.json:
        json.dump(out, sys.stdout, separators=(",", ":"))
        sys.stdout.write("\n")
    elif a.short:
        line = "%s/%ss 7d %s%s" % (human(td["total"]), td["sessions"],
                                   human(wk["total"]), " *" if out["active_now"] else "")
        print(line[:24])
    else:
        print("Today %s tok / %d sess" % (human(td["total"]), td["sessions"]))
        print("7d %s tok / %d sess" % (human(wk["total"]), wk["sessions"]))
        print("Out %s today" % human(td["output"]))
        print("Active: %s" % ("yes" if out["active_now"] else "no"))
    return 0


if __name__ == "__main__":
    sys.exit(main())
