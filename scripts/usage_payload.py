#!/usr/bin/env python3
"""Build the compact Claude-usage payload rendered by the on-watch app `com.claude.usage`.

Data contract: docs/claude-app-design.md (schema v1). Aggregation is claude_usage.py's (imported, not copied);
this file only reshapes its output into short integer keys and keeps the JSON well under 2 KB.

    {"v":1,"ts":1793480000,"day":20261031,"act":1,
     "today":{"tok":149831552,"in":3546,"out":578818,"cache":149249188,"sess":1},
     "week":{"tok":1260520658,"sess":6,"days":[...7 ints, oldest..today],"day0":20261025,
             "pct":83,"resets":1793566800,"psrc":"api"},
     "sess":{"pct":null,"resets":null},
     "month":{"tok":2900000000},"model":"opus-5","s":"Today 150M tok 1s | 7d 1.3B 83%"}

week.days = 7 ints, oldest -> today (days[6] == today.tok); week.day0 = local YYYYMMDD of days[0] (= day - 6).
week.pct / sess.pct = % of the weekly / 5-hour plan limit used, exactly as Claude Code's /usage shows it
(scripts/claude_limits.py: /api/oauth/usage, floored, 0..100), or null when unknown. week.resets / sess.resets =
unix seconds when that window resets, or null. week.psrc = "api" (endpoint, possibly a <3 h old cached answer) or
"budget" (estimate: week.tok / configured weekly budget; resets null), present only when week.pct is not null.

`today.cost_cents` appears only with --prices FILE (JSON {"model-substring": [in, out, cache_write, cache_read]}
in USD per million tokens; first matching substring wins). No prices are hard-coded here.

Month total: a full 32-day log scan is slow (tens of seconds on this laptop), so it runs at most once per local day;
other runs merge the fast 8-day scan into a per-day cache at ~/.rea_watch_usage_days.json.

Usage:
  python -I scripts/usage_payload.py --print        # build from local logs, print compact JSON
  python -I scripts/usage_payload.py --selftest     # offline: schema check on a fake aggregate
  options: --root DIR  --prices FILE  --no-month  --no-limits  --weekly-budget TOKENS
"""
import argparse
import importlib.util
import json
import os
import re
import sys
import time
from datetime import datetime, timedelta

HERE = os.path.dirname(os.path.abspath(__file__))
SCHEMA_VERSION = 1
MAX_BYTES = 2048          # hard ceiling; real payloads are ~300 bytes
S_MAX = 40                # fallback summary line length
MODEL_MAX = 16
DAYS_CACHE = os.path.join(os.path.expanduser("~"), ".rea_watch_usage_days.json")
MONTH_SCAN_DAYS = 32      # a calendar month is <= 31 days, +1 for the mtime filter edge


def _load_usage_module():
    """Import claude_usage.py by path so this works under `python -I` (no script dir on sys.path)."""
    name = "claude_usage"
    if name in sys.modules:
        return sys.modules[name]
    spec = importlib.util.spec_from_file_location(name, os.path.join(HERE, "claude_usage.py"))
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


cu = _load_usage_module()


def _load_limits_module():
    name = "claude_limits"
    if name in sys.modules:
        return sys.modules[name]
    spec = importlib.util.spec_from_file_location(name, os.path.join(HERE, "claude_limits.py"))
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


cl = _load_limits_module()


# ------------------------------------------------------------------------------------------------ helpers

def short_model(name):
    """claude-opus-5-5 -> opus-5.5, claude-sonnet-4-5-20250929 -> sonnet-4.5, claude-opus-5 -> opus-5."""
    if not name:
        return "?"
    n = name.lower()
    if n.startswith("claude-"):
        n = n[7:]
    n = re.sub(r"-\d{8}$", "", n)
    m = re.match(r"^([a-z]+)-(\d+)-(\d+)$", n)
    if m:
        n = "%s-%s.%s" % m.groups()
    return n[:MODEL_MAX]


def load_prices(path):
    if not path:
        return None
    with open(path, encoding="utf-8") as f:
        table = json.load(f)
    out = []
    for k, v in table.items():
        if not (isinstance(v, list) and len(v) == 4 and all(isinstance(x, (int, float)) for x in v)):
            raise ValueError("prices[%r] must be [in, out, cache_write, cache_read] USD/MTok" % k)
        out.append((k.lower(), v))
    return out


def cost_cents(msgs, day, prices):
    """Today's estimated cost in integer cents, or None if any model has no price."""
    if not prices:
        return None
    usd = 0.0
    for rec in msgs.values():
        if rec[0] != day:
            continue
        model = rec[1].lower()
        p = next((v for k, v in prices if k in model), None)
        if p is None:
            return None
        usd += sum(rec[3 + i] * p[i] for i in range(4)) / 1e6
    return int(round(usd * 100))


def top_model(msgs, today, week_start):
    """Model with the most tokens today; falls back to the last 7 days."""
    for since in (today, week_start):
        acc = {}
        for rec in msgs.values():
            if rec[0] >= since:
                acc[rec[1]] = acc.get(rec[1], 0) + sum(rec[3:7])
        if acc:
            return max(acc.items(), key=lambda kv: kv[1])[0]
    return None


def summary(td_tok, td_sess, wk_tok, wk_pct=None):
    s = "Today %s tok %ds | 7d %s" % (cu.human(td_tok), td_sess, cu.human(wk_tok))
    if wk_pct is not None:
        s += " %d%%" % wk_pct
    return s[:S_MAX]


# ------------------------------------------------------------------------------------------------ month cache

def _read_cache(path):
    try:
        with open(path, encoding="utf-8") as f:
            c = json.load(f)
        if isinstance(c, dict) and isinstance(c.get("days"), dict):
            return c
    except (OSError, ValueError):
        pass
    return {"days": {}, "full_scan": None}


def _write_cache(path, c):
    tmp = path + ".tmp"
    try:
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(c, f, separators=(",", ":"))
        os.replace(tmp, path)
    except OSError:
        pass  # cache is an optimisation only


def month_tokens(root, per_day_recent, today_iso, cache_path=DAYS_CACHE):
    """Calendar-month-to-date tokens. Full 32-day scan once per local day, else merge the fresh 8-day per_day."""
    c = _read_cache(cache_path)
    if c.get("full_scan") != today_iso:
        msgs, stats, latest, now = cu.scan(root, MONTH_SCAN_DAYS, None)
        per_day = cu.aggregate(msgs, stats, latest, now)["per_day"]
        c = {"days": {d: v["total"] for d, v in per_day.items()}, "full_scan": today_iso}
    for d, v in per_day_recent.items():
        c["days"][d] = v["total"]
    cutoff = (datetime.strptime(today_iso, "%Y-%m-%d").date() - timedelta(days=40)).isoformat()
    c["days"] = {d: t for d, t in c["days"].items() if d >= cutoff}
    _write_cache(cache_path, c)
    month = today_iso[:7]
    return sum(t for d, t in c["days"].items() if d.startswith(month))


# ------------------------------------------------------------------------------------------------ payload

def build_payload(agg, msgs, month_tok, now=None, prices=None, limits=None):
    """agg = claude_usage.aggregate(...) output; msgs = claude_usage.scan(...) records (for model / cost);
    limits = claude_limits.resolve(...) output, or None (all limit fields null)."""
    now = now if now is not None else time.time()
    today = datetime.fromtimestamp(now).astimezone().date()
    t_iso = today.isoformat()
    w_iso = (today - timedelta(days=6)).isoformat()
    td, wk = agg["today"], agg["last_7d"]
    per_day = agg.get("per_day") or {}
    days = [int((per_day.get((today - timedelta(days=6 - i)).isoformat()) or {}).get("total", 0))
            for i in range(7)]
    lim = limits or {}
    w_pct, s_pct = _pct_or_none(lim.get("week_pct")), _pct_or_none(lim.get("session_pct"))
    week = {"tok": int(wk["total"]), "sess": int(wk["sessions"]), "days": days,
            "day0": int((today - timedelta(days=6)).strftime("%Y%m%d")),
            "pct": w_pct, "resets": _int_or_none(lim.get("week_resets"))}
    if w_pct is not None:
        week["psrc"] = "budget" if lim.get("source") == "budget" else "api"
    p = {
        "v": SCHEMA_VERSION,
        "ts": int(now),
        "day": int(today.strftime("%Y%m%d")),
        "act": 1 if agg.get("active_now") else 0,
        "today": {
            "tok": int(td["total"]),
            "in": int(td["input"]),
            "out": int(td["output"]),
            "cache": int(td["cache_create"] + td["cache_read"]),
            "sess": int(td["sessions"]),
        },
        "week": week,
        "sess": {"pct": s_pct, "resets": _int_or_none(lim.get("session_resets"))},
        "month": {"tok": int(month_tok)},
        "model": short_model(top_model(msgs, t_iso, w_iso)),
        "s": summary(td["total"], td["sessions"], wk["total"], w_pct),
    }
    cc = cost_cents(msgs, t_iso, prices)
    if cc is not None:
        p["today"]["cost_cents"] = cc
    return p


def _pct_or_none(v):
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        return None
    return max(0, min(100, int(v)))


def _int_or_none(v):
    return int(v) if isinstance(v, (int, float)) and not isinstance(v, bool) and v > 0 else None


def dumps(p):
    """Canonical wire form: compact separators, ASCII only."""
    return json.dumps(p, separators=(",", ":"), ensure_ascii=True)


def validate(p):
    """Return a list of schema errors (empty = valid v1 payload)."""
    errs = []

    def need_int(path, v, minimum=0):
        if not isinstance(v, int) or isinstance(v, bool):
            errs.append("%s must be int, got %r" % (path, type(v).__name__))
        elif v < minimum:
            errs.append("%s must be >= %d" % (path, minimum))

    if not isinstance(p, dict):
        return ["payload is not an object"]
    allowed = {"v", "ts", "day", "act", "today", "week", "sess", "month", "model", "s"}
    extra = set(p) - allowed
    if extra:
        errs.append("unknown top-level keys: %s" % sorted(extra))
    if p.get("v") != SCHEMA_VERSION:
        errs.append("v must be %d" % SCHEMA_VERSION)
    need_int("ts", p.get("ts"), 1)
    need_int("day", p.get("day"), 20000101)
    if p.get("act") not in (0, 1):
        errs.append("act must be 0 or 1")
    shapes = {"today": ("tok", "in", "out", "cache", "sess"), "week": ("tok", "sess"), "month": ("tok",)}
    optional = {"today": ("cost_cents",), "week": ("days", "day0", "pct", "resets", "psrc", "cost_cents", "cdays"),
                "month": ("cost_cents",)}
    for sect, keys in shapes.items():
        d = p.get(sect)
        if not isinstance(d, dict):
            errs.append("%s must be an object" % sect)
            continue
        for k in keys:
            need_int("%s.%s" % (sect, k), d.get(k))
        extra = set(d) - set(keys) - set(optional[sect])
        if extra:
            errs.append("%s has unknown keys %s" % (sect, sorted(extra)))
        if "cost_cents" in d:
            need_int("%s.cost_cents" % sect, d["cost_cents"])
    cdays = (p.get("week") or {}).get("cdays")
    if cdays is not None:
        if not (isinstance(cdays, list) and len(cdays) == 7):
            errs.append("week.cdays must be a list of 7 ints")
        else:
            for i, v in enumerate(cdays):
                need_int("week.cdays[%d]" % i, v)
    days = (p.get("week") or {}).get("days")
    if days is not None:
        if not (isinstance(days, list) and len(days) == 7):
            errs.append("week.days must be a list of 7 ints")
        else:
            for i, v in enumerate(days):
                need_int("week.days[%d]" % i, v)
    w = p.get("week") if isinstance(p.get("week"), dict) else {}
    if "day0" in w:
        need_int("week.day0", w["day0"], 20000101)
        if isinstance(w["day0"], int) and isinstance(p.get("day"), int):
            try:
                want = int((datetime.strptime(str(p["day"]), "%Y%m%d") - timedelta(days=6)).strftime("%Y%m%d"))
                if w["day0"] != want:
                    errs.append("week.day0 must be day - 6 (%d)" % want)
            except ValueError:
                errs.append("day is not a valid YYYYMMDD")

    def pct_ok(path, v):
        if v is not None and (not isinstance(v, int) or isinstance(v, bool) or not 0 <= v <= 100):
            errs.append("%s must be an int 0..100 or null" % path)

    def ts_ok(path, v):
        if v is not None and (not isinstance(v, int) or isinstance(v, bool) or v < 1):
            errs.append("%s must be unix seconds or null" % path)

    pct_ok("week.pct", w.get("pct"))
    ts_ok("week.resets", w.get("resets"))
    if "psrc" in w and (w["psrc"] not in ("api", "budget") or w.get("pct") is None):
        errs.append("week.psrc must be 'api'|'budget' and only with a week.pct")
    if "sess" in p:
        sp = p["sess"]
        if not isinstance(sp, dict):
            errs.append("sess must be an object")
        else:
            extra = set(sp) - {"pct", "resets"}
            if extra:
                errs.append("sess has unknown keys %s" % sorted(extra))
            pct_ok("sess.pct", sp.get("pct"))
            ts_ok("sess.resets", sp.get("resets"))
    t, w, m = (p.get(k) or {} for k in ("today", "week", "month"))
    if isinstance(t.get("tok"), int) and isinstance(w.get("tok"), int) and t["tok"] > w["tok"]:
        errs.append("today.tok > week.tok")
    if isinstance(t.get("tok"), int) and isinstance(m.get("tok"), int) and t["tok"] > m["tok"]:
        errs.append("today.tok > month.tok")
    if not isinstance(p.get("model"), str) or not 0 < len(p["model"]) <= MODEL_MAX:
        errs.append("model must be a 1..%d char string" % MODEL_MAX)
    if not isinstance(p.get("s"), str) or len(p["s"]) > S_MAX:
        errs.append("s must be a string <= %d chars" % S_MAX)
    n = len(dumps(p).encode())
    if n > MAX_BYTES:
        errs.append("serialized payload is %d bytes (> %d)" % (n, MAX_BYTES))
    return errs


def build(root=cu.DEFAULT_ROOT, prices_path=None, with_month=True, weekly_budget=None, with_limits=True):
    """Scan local logs and return the payload dict. Raises RuntimeError if the log dir is missing.

    Plan-limit % (week.pct / sess.pct): claude_limits.resolve() - OAuth usage endpoint (one 10 s HTTPS GET, cached
    120 s), else the weekly budget (weekly_budget / env / config). Never fails the build: unknown -> null."""
    if not os.path.isdir(root):
        raise RuntimeError("no Claude Code logs at %s" % root)
    msgs, stats, latest, now = cu.scan(root, 8, None)
    agg = cu.aggregate(msgs, stats, latest, now)
    today_iso = datetime.fromtimestamp(now).astimezone().date().isoformat()
    month_tok = month_tokens(root, agg["per_day"], today_iso) if with_month else 0
    # month can never be below the fresh window's in-month days (cache write failure, clock skew)
    month_tok = max(month_tok, sum(v["total"] for d, v in agg["per_day"].items() if d.startswith(today_iso[:7])))
    limits = cl.resolve(agg["last_7d"]["total"], weekly_budget, use_oauth=with_limits)
    p = build_payload(agg, msgs, month_tok, now=now, prices=load_prices(prices_path), limits=limits)
    errs = validate(p)
    if errs:
        raise RuntimeError("payload failed schema check: %s" % "; ".join(errs))
    return p


# ------------------------------------------------------------------------------------------------ selftest

def selftest():
    fails = []

    def check(name, cond):
        print("%-46s %s" % (name, "ok" if cond else "FAIL"))
        if not cond:
            fails.append(name)

    now = time.time()
    today = datetime.fromtimestamp(now).astimezone().date()
    d = lambda back: (today - timedelta(days=back)).isoformat()
    # fake scan records: [day, model, session, in, out, cache_create, cache_read]
    msgs = {
        "m1": [d(0), "claude-opus-5-5", "s1", 1200, 34000, 50000, 1900000],
        "m2": [d(0), "claude-opus-5-5", "s2", 800, 12000, 20000, 700000],
        "m3": [d(0), "claude-sonnet-4-5-20250929", "s2", 100, 2000, 0, 50000],
        "m4": [d(2), "claude-fable-5-1", "s3", 5000, 90000, 400000, 9000000],
        "m5": [d(6), "claude-opus-5-5", "s4", 10, 10, 10, 10],
        "m6": [d(9), "claude-opus-5-5", "s5", 1, 1, 1, 1],          # outside the 7-day window
    }
    stats = {"files": 2, "bytes": 0, "lines": 0, "bad_lines": 0, "active_files": 1}
    agg = cu.aggregate(msgs, stats, now - 60, now)
    month_tok = sum(sum(r[3:7]) for r in msgs.values() if r[0][:7] == today.isoformat()[:7])
    month_tok = max(month_tok, agg["last_7d"]["total"])   # fake month spans the whole window
    prices_file = os.path.join(os.environ.get("TEMP") or os.environ.get("TMPDIR") or "/tmp",
                               "rea_usage_prices_selftest.json")
    with open(prices_file, "w", encoding="utf-8") as f:
        json.dump({"opus": [5, 25, 6.25, 0.5], "sonnet": [3, 15, 3.75, 0.3]}, f)
    try:
        prices = load_prices(prices_file)
    finally:
        os.remove(prices_file)

    limits = {"session_pct": 37, "session_resets": 1793523600, "week_pct": 83, "week_resets": 1793566800,
              "source": "oauth", "reason": None}
    p = build_payload(agg, msgs, month_tok, now=now, prices=prices, limits=limits)
    wire = dumps(p)
    print("payload (%d bytes): %s" % (len(wire.encode()), wire))
    errs = validate(p)
    for e in errs:
        print("  schema error: %s" % e)
    check("schema v1 valid", not errs)
    check("size < 2 KB", len(wire.encode()) < MAX_BYTES)
    want_today = sum(sum(msgs[k][3:7]) for k in ("m1", "m2", "m3"))
    check("today.tok == sum of today's records", p["today"]["tok"] == want_today)
    check("today.in/out/cache add up to tok",
          p["today"]["in"] + p["today"]["out"] + p["today"]["cache"] == p["today"]["tok"])
    check("today.sess == 2 distinct sessions", p["today"]["sess"] == 2)
    check("week.sess == 4 (s1..s4, not s5)", p["week"]["sess"] == 4)
    check("week.days[-1] == today.tok", p["week"]["days"][-1] == p["today"]["tok"])
    check("week.days sums to week.tok", sum(p["week"]["days"]) == p["week"]["tok"])
    check("model == opus-5.5 (top today)", p["model"] == "opus-5.5")
    check("s <= 40 chars", len(p["s"]) <= S_MAX)
    check("act == 1", p["act"] == 1)
    check("cost_cents is int", isinstance(p["today"].get("cost_cents"), int))
    check("short_model(sonnet dated) == sonnet-4.5", short_model("claude-sonnet-4-5-20250929") == "sonnet-4.5")
    check("short_model(claude-opus-5) == opus-5", short_model("claude-opus-5") == "opus-5")
    check("json round-trip identical", json.loads(wire) == p)
    # negative cases: the validator must catch shape errors
    bad = json.loads(wire)
    bad["today"]["tok"] = 1.5
    check("rejects float today.tok", bool(validate(bad)))
    bad = json.loads(wire)
    del bad["week"]["sess"]
    check("rejects missing week.sess", bool(validate(bad)))
    bad = json.loads(wire)
    bad["s"] = "x" * 41
    check("rejects 41-char summary", bool(validate(bad)))
    bad = json.loads(wire)
    bad["v"] = 2
    check("rejects schema v2", bool(validate(bad)))
    # no prices -> no cost key
    check("cost_cents omitted without prices",
          "cost_cents" not in build_payload(agg, msgs, month_tok, now=now)["today"])
    # plan-limit fields
    check("week.pct == 83, psrc api", p["week"]["pct"] == 83 and p["week"]["psrc"] == "api")
    check("week.resets unix int", p["week"]["resets"] == 1793566800)
    check("sess.pct == 37, sess.resets set", p["sess"] == {"pct": 37, "resets": 1793523600})
    check("week.day0 == day - 6",
          p["week"]["day0"] == int((today - timedelta(days=6)).strftime("%Y%m%d")))
    check("week.days has 7 ints, oldest first", len(p["week"]["days"]) == 7 and p["week"]["days"][0] == 40)
    check("s carries the weekly %", p["s"].endswith(" 83%") and len(p["s"]) <= S_MAX)
    q = build_payload(agg, msgs, month_tok, now=now)          # no limits known
    check("no limits -> pct/resets null, no psrc",
          q["week"]["pct"] is None and q["week"]["resets"] is None and "psrc" not in q["week"]
          and q["sess"] == {"pct": None, "resets": None} and not validate(q))
    check("null pct serialises as JSON null", '"pct":null' in dumps(q))
    b = build_payload(agg, msgs, month_tok, now=now,
                      limits=cl.resolve(650, budget=1300, fetch=lambda: cl.empty("HTTP 401")))
    check("budget fallback -> pct 50, psrc budget, resets null",
          b["week"]["pct"] == 50 and b["week"]["psrc"] == "budget" and b["week"]["resets"] is None)
    big = build_payload(agg, msgs, month_tok, now=now, limits=dict(limits, week_pct=100, session_pct=100))
    big["week"]["days"] = [99999999999] * 7
    big["week"]["tok"] = big["month"]["tok"] = 7 * 99999999999
    check("worst-case payload still < 2 KB", len(dumps(big).encode()) < MAX_BYTES and not validate(big))
    for path, val in (("week.pct", 101), ("week.pct", 42.5), ("sess.pct", -1), ("week.resets", "x"),
                      ("week.day0", 20200101)):
        bad = json.loads(wire)
        sect, key = path.split(".")
        bad[sect][key] = val
        check("rejects %s = %r" % (path, val), bool(validate(bad)))
    bad = json.loads(wire)
    bad["sess"]["foo"] = 1
    check("rejects unknown sess key", bool(validate(bad)))
    print("SELFTEST %s (%d checks failed)" % ("PASS" if not fails else "FAIL", len(fails)))
    return 0 if not fails else 1


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    g = ap.add_mutually_exclusive_group()
    g.add_argument("--print", action="store_true", help="build from local logs and print the compact JSON")
    g.add_argument("--selftest", action="store_true", help="offline schema check on a fake aggregate")
    ap.add_argument("--root", default=cu.DEFAULT_ROOT, help="Claude projects dir (default %(default)s)")
    ap.add_argument("--prices", metavar="FILE", help="JSON USD/MTok table to add today.cost_cents")
    ap.add_argument("--no-month", action="store_true", help="skip the month total (month.tok = in-window only)")
    ap.add_argument("--no-limits", action="store_true", help="skip the OAuth usage call (pct only from a budget)")
    ap.add_argument("--weekly-budget", type=int, metavar="TOKENS",
                    help="fallback weekly token budget for week.pct (also env %s or %s)"
                    % (cl.BUDGET_ENV, cl.CONFIG_PATH))
    a = ap.parse_args(argv)
    if a.selftest:
        return selftest()
    try:
        p = build(a.root, a.prices, not a.no_month, a.weekly_budget, not a.no_limits)
    except (RuntimeError, ValueError, OSError) as e:
        print(str(e), file=sys.stderr)
        return 1
    print(dumps(p))
    return 0


if __name__ == "__main__":
    sys.exit(main())
