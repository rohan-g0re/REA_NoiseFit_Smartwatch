#!/usr/bin/env python3
"""Run samples/claude_usage and samples/hello_js as JerryScript snapshots against recording stubs.  Stdlib only.

Each scenario = one `jerry --exec-snapshot prelude [--exec-snapshot modules/usageStore.js glue]
[--exec-snapshot service/usageService.js glue] [--exec-snapshot app.js --exec-snapshot main.js] --exec-snapshot
driver` run.  The module snapshot's module.exports is registered as require('modules/usageStore'); the service's
module.exports becomes SVC.  app.serviceStart is absent (svc_mode 'none', the pre-service scenarios), or starts SVC
(onCreate once, then onStartCommand(arg), 'run'), or calls fail ('fail'), or does nothing ('silent').
systemStorage.setItem fires onChange watchers synchronously; setTimeout callbacks run only on runTimeouts().  The prelude stubs the PersimWear globals the apps use (App, Page, require, pm, app,
systemStorage, setInterval/clearInterval, console) and pins the clock (Date with no arguments = the scenario's
`now`).  require('system.notification') records onNotification handlers; notify(ev) calls them.  Page({...}) gets a setData that prints its argument; systemStorage is an in-memory map seeded per
scenario and printed at the end; require('mobileConnection').subscribeMsg records the subscription so the driver
can deliver the wire text the PC sends ({"intent": 30001, "data": <payload>, "taskId": -1}, json.dumps default
separators, scripts/push_usage_watch.py:73-75); sendMsg prints its options object (the taskId reply) and answers
success(205).

    python -I samples/claude_usage/test_harness.py [--jerry-bin DIR] [-v]
Exit 0 = all checks pass, 1 = a check failed, 2 = jerry binaries missing.
"""
import calendar
import json
import os
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
SAMPLES = os.path.dirname(HERE)
DEFAULT_BIN = os.environ.get("JERRY_BIN", "/home/user/jerry-build/build32/bin")
KEY = "claude.usage.last"
NOW = 1793493423                     # 2026-11-01 00:37:03 UTC (a Sunday)
DAY = 20261101                       # the jerry host build uses UTC as local time, so this is "today"

# docs/claude-app-design.md 2 example, with ts/day moved next to NOW (field names = scripts/usage_payload.py:169-185)
PAYLOAD = {"v": 1, "ts": NOW - 120, "day": DAY, "act": 1,
           "today": {"tok": 154459232, "in": 3694, "out": 622050, "cache": 153833488, "sess": 1},
           "week": {"tok": 1265148338, "sess": 6,
                    "days": [0, 0, 500352195, 558208590, 14475017, 37653304, 154459232]},
           "month": {"tok": 4353325709}, "model": "fable-5.1", "s": "Today 154M tok 1s | 7d 1.3B"}

PRELUDE = r"""
var OUT = function (tag, v) { print(tag + ' ' + JSON.stringify(v)); };
var RealDate = Date;
var NOW_MS = %(now_ms)d;
Date = function (a) { return arguments.length === 0 ? new RealDate(NOW_MS) : new RealDate(a); };
Date.UTC = RealDate.UTC; Date.now = function () { return NOW_MS; }; Date.prototype = RealDate.prototype;
var STORE = %(store)s;
var WATCH = [];
var systemStorage = {
  getItem: function (k) { return STORE.hasOwnProperty(k) ? STORE[k] : undefined; },
  setItem: function (k, v) {
    var i, ws = WATCH.slice(0);
    OUT('SETITEM', [k, v]); STORE[k] = v;
    for (i = 0; i < ws.length; i++) { if (ws[i].key === k) { ws[i].callback({ key: k, new_value: v }); } }
  },
  removeItem: function (k) { delete STORE[k]; },
  onChange: function (w) { OUT('ONCHANGE', w.key); WATCH.push(w); },
  offChange: function (w) { var i = WATCH.indexOf(w); OUT('OFFCHANGE', i >= 0); if (i >= 0) { WATCH.splice(i, 1); } }
};
var module = { exports: {} };
var NOTIFS = [];
var SUBS = [], A = null, P = null, TIMERS = {}, TOUTS = {}, NEXT_T = 1, SVC = null, SVC_CREATED = false;
var SVC_MODE = '%(svc_mode)s';
var console = { log: function (s) { OUT('LOG', String(s)); }, error: function (s) { OUT('LOG', String(s)); } };
function setInterval(f, ms) { var id = NEXT_T++; TIMERS[id] = f; OUT('SETINTERVAL', ms); return id; }
function clearInterval(id) { OUT('CLEARINTERVAL', id); delete TIMERS[id]; }
function setTimeout(f, ms) { var id = NEXT_T++; TOUTS[id] = f; OUT('SETTIMEOUT', ms); return id; }
function clearTimeout(id) { OUT('CLEARTIMEOUT', id); delete TOUTS[id]; }
function runTimeouts() { var k, t = TOUTS; TOUTS = {}; for (k in t) { if (t.hasOwnProperty(k)) { t[k](); } } }
var MODS = {
  mobileConnection: {
    subscribeMsg: function (s) { SUBS.push(s); OUT('SUBSCRIBE', s.reciver); },
    unsubscribeMsg: function (s) { var i = SUBS.indexOf(s); OUT('UNSUBSCRIBE', i >= 0); if (i >= 0) { SUBS.splice(i, 1); } },
    sendMsg: function (s) { OUT('SENDMSG', s); if (typeof s.success === 'function') { s.success(205); } }
  },
  'system.notification': {
    onNotification: function (h) { NOTIFS.push(h); OUT('ONNOTIF', 1); },
    offNotification: function (h) { var i = NOTIFS.indexOf(h); OUT('OFFNOTIF', i >= 0); if (i >= 0) { NOTIFS.splice(i, 1); } }
  },
  touch: { PageTouchInit: function () {}, PageTouchUninit: function () {},
           PageTouchEvent: function (pg, e, a, b, cb) { if (e && e.swipe === 'right' && typeof cb === 'function') { cb(); } } },
  transitions: { applist2App: function () {}, appOrPageEnterAnim: function (x) { OUT('ANIM', x === undefined ? null : x); } }
};
%(extra)s
function require(n) { if (!MODS.hasOwnProperty(n)) { throw new Error('no module ' + n); } return MODS[n]; }
function App(o) { A = o; OUT('APP', o.page); }
var PAGES = {}, CUR_PAGE = 'pages/main/main', PAGE_TAG = 'SETDATA';
function Page(o) {
  var tag = PAGE_TAG;
  PAGES[CUR_PAGE] = o;
  if (CUR_PAGE === 'pages/main/main') { P = o; }
  o.setData = function (d) { OUT(tag, d); };
}
var pm = { getPageObject: function () { return P; }, getPageName: function () { return 'pages/main/main'; },
           navigateTo: function (o) { OUT('NAV', o); }, navigateBack: function () { OUT('BACK', 1); } };
var app = { exit: function () { OUT('EXIT', 1); }, getInstance: function () { return A; } };
if (SVC_MODE !== 'none') {
  app.serviceStart = function (o) {
    OUT('SERVICESTART', { uri: o.uri, arg: o.arg });
    if (SVC_MODE === 'silent') { return; }
    if (SVC_MODE === 'fail' || !SVC) { if (typeof o.fail === 'function') { o.fail({ code: -1 }); } return; }
    if (!SVC_CREATED) { SVC_CREATED = true; SVC.onCreate(); }
    SVC.onStartCommand(o.arg);
    if (typeof o.success === 'function') { o.success(); }
  };
  app.serviceStop = function (o) { OUT('SERVICESTOP', o.uri); if (SVC && SVC_CREATED) { SVC_CREATED = false; SVC.onDestory(); } };
}
function notify(ev) {
  var i, s = NOTIFS.slice(0);
  if (!s.length) { OUT('NONOTIF', 1); return; }
  for (i = 0; i < s.length; i++) { s[i].callback(ev); }
}
function deliver(text) {
  var i, s = SUBS.slice(0);
  if (!s.length) { OUT('NOSUB', 1); return; }
  for (i = 0; i < s.length; i++) { s[i].callback(text); }
}
function tick() { var k; for (k in TIMERS) { if (TIMERS.hasOwnProperty(k)) { TIMERS[k](); } } }
"""


def _exe(path):
    """Windows builds (scripts/jerry_build_win.py) carry a .exe suffix."""
    if os.name == "nt" and not os.path.exists(path) and os.path.exists(path + ".exe"):
        return path + ".exe"
    return path


class Harness(object):
    def __init__(self, jbin, verbose=False):
        self.gen = _exe(os.path.join(jbin, "jerry-snapshot"))
        self.run_bin = _exe(os.path.join(jbin, "jerry"))
        self.tmp = tempfile.mkdtemp(prefix="cu_harness_")
        self.verbose = verbose
        self.fails = 0
        self._snaps = {}

    def snap(self, src, strict=True, name=None):
        out = os.path.join(self.tmp, (name or os.path.relpath(src, SAMPLES).replace(os.sep, "__")) + ".snap")
        cmd = [self.gen, "generate"] + (["--strict"] if strict else []) + ["-o", out, src]
        r = subprocess.run(cmd, capture_output=True, text=True)
        if r.returncode != 0:
            raise RuntimeError("jerry-snapshot failed for %s:\n%s%s" % (src, r.stdout, r.stderr))
        return out

    def js(self, name, text, strict=False):
        p = os.path.join(self.tmp, name + ".js")
        with open(p, "w") as f:
            f.write(text)
        return self.snap(p, strict=strict, name=name)

    def run(self, app_dir, driver, store=None, now=NOW, label="x", svc_mode="none", service=False, app=True,
            extra=""):
        pre = self.js("pre_" + label, PRELUDE % {"now_ms": now * 1000, "store": json.dumps(store or {}),
                                                 "svc_mode": svc_mode, "extra": extra})
        drv = self.js("drv_" + label, driver + "\nOUT('STORE', STORE);\n")
        snaps = [pre]
        mod = os.path.join(app_dir, "modules", "usageStore.js")
        if os.path.exists(mod):
            snaps += [self.snap(mod), self.js("glue_mod", "MODS['modules/usageStore'] = module.exports;\n"
                                                          "module = { exports: {} };\n")]
        fmt = os.path.join(app_dir, "modules", "usageFmt.js")
        if os.path.exists(fmt):
            snaps += [self.snap(fmt), self.js("glue_fmt", "MODS['modules/usageFmt'] = module.exports;\n"
                                                          "module = { exports: {} };\n")]
        for name in ("chatStore", "btlink"):
            src = os.path.join(app_dir, "modules", name + ".js")
            if os.path.exists(src):
                snaps += [self.snap(src), self.js("glue_" + name, "MODS['modules/%s'] = module.exports;\n"
                                                                    "module = { exports: {} };\n" % name)]
        if service:
            snaps += [self.snap(os.path.join(app_dir, "service", "usageService.js")),
                      self.js("glue_svc", "SVC = module.exports;\nmodule = { exports: {} };\n")]
        if app:
            snaps += [self.snap(os.path.join(app_dir, "app.js")),
                      self.snap(os.path.join(app_dir, "pages", "main", "main.js"))]
            for name, tag in (("days", "SETDATA_DAYS"), ("dayDetail", "SETDATA_DETAIL"), ("chat", "SETDATA_CHAT"),
                              ("chatDetail", "SETDATA_CHATD")):
                src = os.path.join(app_dir, "pages", name, name + ".js")
                if os.path.exists(src):
                    snaps += [self.js("glue_pg_" + name, "CUR_PAGE = 'pages/%s/%s'; PAGE_TAG = '%s';\n"
                                      % (name, name, tag)), self.snap(src)]
        snaps.append(drv)
        cmd = [self.run_bin]
        for s in snaps:
            cmd += ["--exec-snapshot", s]
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=60)
        ev = []
        for line in (r.stdout + r.stderr).splitlines():
            tag, _, rest = line.partition(" ")
            try:
                ev.append((tag, json.loads(rest)))
            except ValueError:
                ev.append(("RAW", line))
        if self.verbose:
            print("--- %s (rc %d)" % (label, r.returncode))
            for e in ev:
                print("   ", e[0], json.dumps(e[1])[:300])
        return r.returncode, ev

    def check(self, name, ok, extra=""):
        print("%-62s %s %s" % (name, "ok" if ok else "FAIL", extra))
        if not ok:
            self.fails += 1


def last_setdata(ev, which="SETDATA"):
    """Merge of every setData call of one page (tag SETDATA = main, SETDATA_DAYS, SETDATA_DETAIL), later calls win
    per widget; a later 'visible' drops an earlier 'hide' and vice versa, so the merge is the widget's final state."""
    m = {}
    for tag, v in ev:
        if tag == which:
            for k, props in v.items():
                d = m.setdefault(k, {})
                if "visible" in props:
                    d.pop("hide", None)
                if "hide" in props:
                    d.pop("visible", None)
                d.update(props)
    return m


def final(ev, tag):
    vals = [v for t, v in ev if t == tag]
    return vals[-1] if vals else None


def wire(payload, intent=30001, task_id=-1):
    return json.dumps({"intent": intent, "data": payload, "taskId": task_id})


def stored(p, rx=NOW - 100):
    return {KEY: json.dumps({"rx": rx, "p": p})}


def load_usage_payload():
    """Import scripts/usage_payload.py by path (it imports claude_usage.py the same way)."""
    import importlib.util
    path = os.path.join(SAMPLES, "..", "scripts", "usage_payload.py")
    if not os.path.exists(path):
        return None
    spec = importlib.util.spec_from_file_location("usage_payload", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def real_payload(up):
    """Same fake scan records as usage_payload.selftest(). claude_usage.aggregate() uses the real wall clock for
    'today', so this payload is built at time.time() and its scenario runs at ts + 60 s."""
    import time
    from datetime import datetime, timedelta
    # The jerry host build uses UTC as local time; build the payload's 'day'/'today' in UTC too, or the page sees a
    # "new day" whenever local and UTC dates differ (e.g. 20:00-24:00 EDT) and shows '--'.
    if hasattr(time, "tzset"):
        os.environ["TZ"] = "UTC"
        time.tzset()
    now = int(time.time())
    today = datetime.fromtimestamp(now).astimezone().date()
    d = lambda back: (today - timedelta(days=back)).isoformat()
    msgs = {"m1": [d(0), "claude-opus-5-5", "s1", 1200, 34000, 50000, 1900000],
            "m2": [d(0), "claude-opus-5-5", "s2", 800, 12000, 20000, 700000],
            "m4": [d(2), "claude-fable-5-1", "s3", 5000, 90000, 400000, 9000000],
            "m5": [d(6), "claude-opus-5-5", "s4", 10, 10, 10, 10]}
    stats = {"files": 2, "bytes": 0, "lines": 0, "bad_lines": 0, "active_files": 1}
    agg = up.cu.aggregate(msgs, stats, now - 60, now)
    return up.build_payload(agg, msgs, agg["last_7d"]["total"], now=now)


def big_of(week):
    """Expected home big number for a payload's week (pages/main view)."""
    v = week.get("pct")
    if not isinstance(v, (int, float)):
        return "--"
    v = max(0, min(100, int(round(v))))
    return ("~" if week.get("psrc") == "budget" else "") + str(v)


def main(argv):
    jbin = DEFAULT_BIN
    if "--jerry-bin" in argv:
        jbin = argv[argv.index("--jerry-bin") + 1]
    if not os.path.exists(_exe(os.path.join(jbin, "jerry"))):
        print("jerry binaries not found in %s (pass --jerry-bin DIR)" % jbin)
        return 2
    h = Harness(jbin, verbose="-v" in argv)
    cu = os.path.join(SAMPLES, "claude_usage")
    lifecycle = "A.onLaunch({}); P.onLoad({}); P.onShow();\n"
    q = json.dumps

    # 1. first launch, nothing stored -> waiting screen, subscription made with the app id
    rc, ev = h.run(cu, lifecycle, label="empty")
    sd = last_setdata(ev)
    h.check("empty: subscribeMsg reciver == 'com.claude.usage'", final(ev, "SUBSCRIBE") == "com.claude.usage")
    h.check("empty: phone hint shown ('No usage yet' / 'iPhone: run Claude Usage (phone)'), no PC wording",
            sd.get("lbl_wait", {}).get("value") == "No usage yet" and sd["lbl_wait"].get("visible") is True
            and sd.get("lbl_wait2", {}).get("value") == "iPhone: run Claude Usage (phone)"
            and "PC" not in json.dumps([sd.get("lbl_wait"), sd.get("lbl_wait2")]))
    h.check("empty: big number is a dim '--', other data widgets hidden, chat bubble shown",
            sd.get("lbl_big", {}).get("value") == "--" and sd["lbl_big"].get("visible") is True
            and all(sd.get(i, {}).get("hide") for i in ("lbl_big3", "lbl_pct", "lbl_v1", "btn_week", "lbl_footer"))
            and sd.get("img_chat", {}).get("visible") is True and sd.get("btn_chat", {}).get("visible") is True)
    h.check("empty: 60 s ticker started in onShow", final(ev, "SETINTERVAL") == 60000)
    h.check("empty: nothing written to storage", final(ev, "STORE") == {} and rc == 0)

    # 2. deliver intent 30001 -> persisted verbatim, screen redrawn through pm.getPageObject().refresh()
    rc, ev = h.run(cu, lifecycle + "deliver(%s);\nP.onHide(); A.onExit({});\n" % q(wire(PAYLOAD)), label="msg")
    st = final(ev, "STORE") or {}
    rec = json.loads(st.get(KEY, "null") or "null")
    h.check("msg: storage key claude.usage.last = {rx, p: payload + src:'push'}",
            rec is not None and rec.get("p") == dict(PAYLOAD, src="push") and rec.get("rx") == NOW)
    sd = last_setdata(ev)
    want = {"lbl_big": "--", "lbl_v1": "--", "lbl_footer": "updated 2m ago"}
    got = dict((k, sd.get(k, {}).get("value")) for k in want)
    h.check("msg: texts after delivery (no week.pct -> '--', no resets -> '--')", got == want,
            "" if got == want else q(got))
    h.check("msg: wait labels hidden, '%' hidden for '--', rows + week button shown",
            sd["lbl_wait"].get("hide") and sd["lbl_pct"].get("hide") is True and sd["lbl_big3"].get("hide") is True
            and sd["lbl_k1"].get("visible") is True and sd["btn_week"].get("visible") is True
            and sd["lbl_footer"].get("foreground") == 0xff6a6a6a)
    RES = calendar.timegm((2026, 11, 5, 9, 0, 0))      # Thu 09:00 (the jerry host runs in UTC)
    sd = last_setdata(h.run(cu, lifecycle, store=stored(dict(PAYLOAD, week=dict(PAYLOAD["week"], pct=87, resets=RES))),
                            label="pct87")[1])
    h.check("msg: week.pct 87 -> big '87' + '%', resets unix -> 'Thu 09:00'",
            sd["lbl_big"].get("value") == "87" and sd["lbl_big"].get("foreground") == 0xfff0ede8
            and sd["lbl_pct"].get("visible") is True and sd["lbl_pct3"].get("hide") is True
            and sd["lbl_v1"].get("value") == "Thu 09:00", q([sd.get("lbl_big"), sd.get("lbl_v1")]))
    h.check("msg: onHide clears ticker, onExit unsubscribes same object",
            final(ev, "CLEARINTERVAL") is not None and final(ev, "UNSUBSCRIBE") is True)
    h.check("msg: taskId -1 -> no reply (sendMsg not called)", not [1 for t, _ in ev if t == "SENDMSG"])
    good_store = st

    # 2a. reply when taskId != -1 (docs/claude-app-design.md 4.4): after persist + page setData, same taskId
    def replies(ev):
        return [v for t, v in ev if t == "SENDMSG"]
    rc, ev = h.run(cu, lifecycle + "deliver(%s);\n" % q(wire(PAYLOAD, task_id=7)), label="reply")
    rs = replies(ev)
    want_r = {"packageName": "local.control", "sender": "com.claude.usage",
              "message": {"intent": 30001, "data": {"ok": 1, "v": 1, "ts": PAYLOAD["ts"], "rx": NOW, "shown": "--",
                                                    "page": "pages/main/main"}, "taskId": 7}}
    h.check("reply: one sendMsg to local.control {ok,v,ts,rx,shown:'--',page}, taskId 7",
            len(rs) == 1 and rs[0] == want_r, "" if rs == [want_r] else q(rs))
    tags = [t for t, _ in ev]
    i_set = max(i for i, t in enumerate(tags) if t == "SETITEM")
    i_sd = max(i for i, t in enumerate(tags) if t == "SETDATA")
    i_msg = tags.index("SENDMSG") if "SENDMSG" in tags else -1
    h.check("reply: fires after setItem and after the page's setData", i_msg > i_set and i_msg > i_sd)
    h.check("reply: shown == lbl_big actually set", rs and rs[0]["message"]["data"]["shown"]
            == last_setdata(ev)["lbl_big"].get("value"))
    rc, ev = h.run(cu, "A.onLaunch({}); P = null;\ndeliver(%s);\n" % q(wire(PAYLOAD, task_id=8)), label="nopage")
    rs = replies(ev)
    h.check("reply without a page: persisted, shown null",
            len(rs) == 1 and rs[0]["message"]["data"].get("ok") == 1 and rs[0]["message"]["data"]["shown"] is None
            and rs[0]["message"]["taskId"] == 8 and KEY in (final(ev, "STORE") or {}))
    rc, ev = h.run(cu, lifecycle + "var PO = P; pm.getPageObject = function () { return { refresh: function () "
                   "{ PO.refresh(); } }; };\ndeliver(%s);\n" % q(wire(PAYLOAD, task_id=9)), label="wrapper")
    rs = replies(ev)
    h.check("reply via page wrapper: shown from app.getInstance().lastShown",
            len(rs) == 1 and rs[0]["message"]["data"]["shown"] == "--")
    rc, ev = h.run(cu, lifecycle + "deliver(%s);\n" % q(wire(dict(PAYLOAD, ts=NOW - 9999), task_id=10)),
                   store=stored(PAYLOAD), label="rejreply")
    rs = replies(ev)
    h.check("rejected (older ts) with taskId: reply {ok:0, err:'older ts'}, storage unchanged",
            len(rs) == 1 and rs[0]["message"] == {"intent": 30001, "taskId": 10, "data":
                                                  {"ok": 0, "v": 1, "err": "older ts", "rx": NOW, "ts": NOW - 9999}}
            and final(ev, "STORE") == stored(PAYLOAD), q(rs))
    rc, ev = h.run(cu, lifecycle + "deliver(%s);\n" % q(wire({"v": 1}, task_id=11)), label="rejinv")
    rs = replies(ev)
    h.check("rejected (invalid payload) with taskId: ok 0, err 'invalid payload'",
            len(rs) == 1 and rs[0]["message"]["data"].get("err") == "invalid payload"
            and rs[0]["message"]["taskId"] == 11)
    rc, ev = h.run(cu, lifecycle + "deliver(%s);\n" % q(wire(PAYLOAD, intent=20300, task_id=12)), label="othint")
    h.check("other intent with taskId: no reply", not replies(ev))
    rc, ev = h.run(cu, lifecycle + "MODS.mobileConnection.sendMsg = function () { throw new Error('x'); };\n"
                   "deliver(%s);\nOUT('RESULT', A.lastResult);\n" % q(wire(PAYLOAD, task_id=13)), label="throw")
    h.check("sendMsg throwing: no exception, payload still stored, result 'ok'",
            rc == 0 and final(ev, "RESULT") == "ok" and KEY in (final(ev, "STORE") or {}))

    # 2b. a payload produced by the real PC code (scripts/usage_payload.py build_payload on a fake aggregate)
    up = load_usage_payload()
    if up is not None:
        p_real = real_payload(up)
        rc, ev = h.run(cu, lifecycle + "deliver(%s);\n" % q(wire(p_real)), now=p_real["ts"] + 60,
                       label="real")
        rec = json.loads((final(ev, "STORE") or {}).get(KEY, "null") or "null")
        sd = last_setdata(ev)
        h.check("usage_payload.build_payload output: valid, accepted, rendered",
                up.validate(p_real) == [] and rec is not None and rec["p"] == dict(p_real, src="push")
                and (sd.get("lbl_big", {}).get("value") if not sd.get("lbl_big", {}).get("hide")
                     else sd.get("lbl_big3", {}).get("value")) == big_of(p_real["week"])
                and sd["lbl_footer"].get("value", "").startswith("updated "),
                q([big_of(p_real["week"]), sd.get("lbl_big"), sd.get("lbl_big3"), sd.get("lbl_footer")]))

    # 3. relaunch from storage only (no message) -> same screen
    rc, ev = h.run(cu, lifecycle, store=good_store, now=NOW + 47 * 60, label="relaunch")
    sd = last_setdata(ev)
    h.check("relaunch(+47m): renders the stored record, amber late footer",
            sd["lbl_big"].get("value") == "--" and sd["lbl_footer"].get("value") == "updated 49m ago"
            and sd["lbl_footer"].get("foreground") == 0xffe0a040 and sd["lbl_k1"].get("visible") is True)
    h.check("relaunch: no storage write", not [1 for t, _ in ev if t == "SETITEM"])
    rc, ev = h.run(cu, lifecycle + "TIMERS_FIRED = 1; NOW_MS += 3600000; tick();\n", store=good_store,
                   label="tick")
    sd = last_setdata(ev)
    h.check("ticker: +1h -> footer updates to 1h ago", sd["lbl_footer"].get("value") == "updated 1h ago")

    # 4. design-doc fixtures (docs/claude-app-design.md 6)
    def screen(p, now=NOW, label="f"):
        return last_setdata(h.run(cu, lifecycle, store=stored(p), now=now, label=label)[1])
    P42 = dict(PAYLOAD, week=dict(PAYLOAD["week"], pct=42))
    sd = screen(P42, now=PAYLOAD["ts"] + 5 * 3600, label="stale")
    h.check("stale(5h): 'PC offline - 5h ago' amber, number dimmed",
            sd["lbl_footer"].get("value") == "PC offline - 5h ago" and sd["lbl_footer"].get("foreground") == 0xffe0a040
            and sd["lbl_big"].get("value") == "42" and sd["lbl_big"].get("foreground") == 0xff8e8e8e)
    sd = screen(PAYLOAD, now=PAYLOAD["ts"] + 3 * 86400, label="days")
    h.check("stale(3d): '3d ago'", sd["lbl_footer"].get("value") == "PC offline - 3d ago")
    sd = screen(dict(P42, day=DAY - 1), label="newday")
    h.check("new day: the weekly % still shows ('42')", sd["lbl_big"].get("value") == "42")
    sd = screen(dict(PAYLOAD, week=dict(PAYLOAD["week"], pct=100)), label="p100")
    h.check("pct 100 -> 3 chars: lbl_big3 '100' amber + lbl_pct3, lbl_big hidden",
            sd["lbl_big3"].get("value") == "100" and sd["lbl_big3"].get("foreground") == 0xffe0a040
            and sd["lbl_pct3"].get("visible") is True and sd["lbl_big"].get("hide") is True
            and sd["lbl_pct"].get("hide") is True)
    p = dict(PAYLOAD, v=2, extra={"x": 1})
    h.check("v=2 + unknown keys: renders, 'update app' hint",
            screen(p, label="v2")["lbl_footer"].get("value") == "updated 2m ago - update app")
    sd = screen(dict(PAYLOAD, week=dict(PAYLOAD["week"], pct=83, psrc="budget")), label="budget")
    h.check("psrc budget -> '~83' (lbl_big3)", sd["lbl_big3"].get("value") == "~83" and sd["lbl_big"].get("hide"))
    p = json.loads(q(PAYLOAD)); del p["week"]["days"]; del p["model"]; del p["today"]["sess"]
    sd = screen(p, label="missing")
    h.check("missing days/model/sess: renders, footer 'updated 2m ago'",
            sd["lbl_big"].get("value") == "--" and sd["lbl_footer"].get("value") == "updated 2m ago")
    sd = screen(dict(PAYLOAD, ts=NOW + 3600), label="future")
    h.check("clock behind payload (age < -300 s): 'updated --'", sd["lbl_footer"].get("value") == "updated --")

    # 5. messages that must be ignored (state and storage unchanged)
    newer = dict(PAYLOAD, ts=NOW - 10)
    bad_tok = json.loads(q(PAYLOAD)); bad_tok["today"]["tok"] = "x"
    for name, text in (("older ts", wire(dict(PAYLOAD, ts=NOW - 9999))),
                       ("malformed today.tok", wire(bad_tok)),
                       ("missing v", wire(dict((k, v) for k, v in PAYLOAD.items() if k != "v"))),
                       ("other intent 20300", wire(PAYLOAD, intent=20300)),
                       ("not JSON", "{oops"), ("data not an object", wire([1, 2]))):
        rc, ev = h.run(cu, lifecycle + "deliver(%s);\n" % q(text), store=stored(newer), label="ign")
        h.check("ignored: %s (no setItem, storage unchanged)" % name,
                rc == 0 and not [1 for t, _ in ev if t == "SETITEM"] and final(ev, "STORE") == stored(newer))
    rc, ev = h.run(cu, lifecycle + "deliver(%s);\n" % q(wire(newer)), store=stored(PAYLOAD), label="newer")
    h.check("newer ts replaces stored payload",
            json.loads(final(ev, "STORE")[KEY])["p"]["ts"] == NOW - 10)
    rc, ev = h.run(cu, lifecycle + "deliver(%s);\n" % q(q(wire(PAYLOAD))[1:-1]), label="garbage")
    h.check("non-JSON garbage string does not throw", rc == 0)

    # 5b. shared store module on its own (modules/usageStore.js, required by app.js and the service)
    rc, ev = h.run(cu, "var S = MODS['modules/usageStore'];\nOUT('K', [S.KEY, S.APP_ID, S.INTENT_USAGE_UPDATE, "
                   "S.SERVICE_URI, S.HEARTBEAT_KEY]);\nOUT('V', [S.validPayload(%s), S.validPayload({v: 1}), "
                   "S.validPayload(null)]);\nOUT('R1', S.handleMessage(%s, null));\nOUT('R2', S.handleMessage('{oops'));\n"
                   "OUT('R3', S.handleMessage(%s));\nOUT('L', S.loadStored());\n"
                   % (q(PAYLOAD), q(wire(PAYLOAD)), q(wire(dict(PAYLOAD, ts=NOW - 9999), task_id=5))),
                   app=False, label="store")
    h.check("usageStore: exports KEY/APP_ID/intent/SERVICE_URI/HEARTBEAT_KEY",
            final(ev, "K") == [KEY, "com.claude.usage", 30001, "app://com.claude.usage#service/usageService.js",
                               "claude.usage.svc"], q(final(ev, "K")))
    h.check("usageStore: validPayload true/false/false", final(ev, "V") == [True, False, False])
    rs = [v for t, v in ev if t == "SENDMSG"]
    h.check("usageStore: handleMessage ok/'bad json'/'older ts' (reply ok 0, no ctx)",
            final(ev, "R1") == "ok" and final(ev, "R2") == "bad json" and final(ev, "R3") == "older ts"
            and final(ev, "L") == {"rx": NOW, "p": dict(PAYLOAD, src="push")} and len(rs) == 1
            and rs[0]["message"]["data"]["err"] == "older ts" and rs[0]["message"]["taskId"] == 5, q(rs))

    # 6. background service alone (service/usageService.js): boot-style start, deliveries, destroy
    HB = "claude.usage.svc"

    def hb_writes(ev):
        return [json.loads(v[1]) for t, v in ev if t == "SETITEM" and v[0] == HB]
    rc, ev = h.run(cu, "SVC.onCreate(); SVC.onStartCommand('boot');\nOUT('ACTIVE', SUBS.length);\n"
                   "deliver(%s);\ndeliver(%s);\ndeliver(%s);\nOUT('SVCSTATE', SVC.state);\n"
                   "SVC.onDestory();\ndeliver(%s);\nOUT('ACTIVE2', SUBS.length);\n"
                   % (q(wire(PAYLOAD, task_id=21)), q(wire(dict(PAYLOAD, ts=NOW - 9999), task_id=22)),
                      q(wire({"v": 1})), q(wire(dict(PAYLOAD, ts=NOW - 10)))),
                   app=False, service=True, label="svc")
    subs = [v for t, v in ev if t == "SUBSCRIBE"]
    h.check("svc: onCreate+onStartCommand -> one live subscription reciver 'com.claude.usage'",
            rc == 0 and final(ev, "ACTIVE") == 1 and subs and all(x == "com.claude.usage" for x in subs))
    hbs = hb_writes(ev)
    h.check("svc: heartbeat {t: now, sub: 1, n: 1, why: 'boot'}, then sub 0 n 0 'destroy'",
            any(x == {"t": NOW, "sub": 1, "n": 1, "why": "boot"} for x in hbs) and hbs
            and hbs[-1] == {"t": NOW, "sub": 0, "n": 0, "why": "destroy"}, q(hbs))
    rs = [v for t, v in ev if t == "SENDMSG"]
    h.check("svc: reply taskId 21 {ok:1,v:1,ts,rx,shown:null,page:'service'}",
            len(rs) == 2 and rs[0] == {"packageName": "local.control", "sender": "com.claude.usage", "message":
                                       {"intent": 30001, "taskId": 21, "data": {"ok": 1, "v": 1, "ts": PAYLOAD["ts"],
                                        "rx": NOW, "shown": None, "page": "service"}}}, q(rs))
    h.check("svc: older ts with taskId 22 -> {ok:0, err:'older ts'}; invalid ignored",
            len(rs) == 2 and rs[1]["message"]["taskId"] == 22 and rs[1]["message"]["data"]["err"] == "older ts")
    st = final(ev, "STORE") or {}
    h.check("svc: stored record == app.js's {rx, p}; push after onDestory dropped",
            json.loads(st.get(KEY, "null") or "null") == {"rx": NOW, "p": dict(PAYLOAD, src="push")}
            and final(ev, "NOSUB") == 1
            and final(ev, "ACTIVE2") == 0)
    sv = final(ev, "SVCSTATE") or {}
    h.check("svc: state count 3, lastResult 'invalid payload', lastReply 205",
            sv.get("count") == 3 and sv.get("lastResult") == "invalid payload" and sv.get("lastReply") == 205, q(sv))
    rc, ev = h.run(cu, "delete MODS['modules/usageStore'];\nSVC.onCreate();\nOUT('ACTIVE', SUBS.length);\n",
                   app=False, service=True, label="svcnostore")
    h.check("svc: usageStore not loadable -> no throw, no sub, hb 'nostore'",
            rc == 0 and final(ev, "ACTIVE") == 0 and hb_writes(ev) == [{"t": NOW, "sub": 0, "n": 0, "why": "nostore"}])

    # 7. app + service together: app starts the service and does not subscribe itself; page redraws on onChange
    newer2 = dict(PAYLOAD, ts=NOW - 10)
    rc, ev = h.run(cu, lifecycle + "runTimeouts();\nOUT('APPSUB', A.usageSub);\nOUT('ACTIVE', SUBS.length);\n"
                   "OUT('NLIST', NOTIFS.length);\ndeliver(%s);\nP.onHide(); P.onExit(); A.onExit({});\n"
                   "OUT('ACTIVE2', SUBS.length);\n"
                   "OUT('MARK', 1);\ndeliver(%s);\n" % (q(wire(PAYLOAD, task_id=23)), q(wire(newer2))),
                   svc_mode="run", service=True, label="svcapp")
    starts = [v for t, v in ev if t == "SERVICESTART"]
    h.check("app+svc: onLaunch serviceStart({uri:'app://com.claude.usage#service/usageService.js', arg:'launch'})",
            bool(starts) and starts[0] == {"uri": "app://com.claude.usage#service/usageService.js", "arg": "launch"},
            q(starts))
    h.check("app+svc: 1.5 s checks -> app not subscribed, page no own notif listener",
            final(ev, "SETTIMEOUT") == 1500 and final(ev, "APPSUB") is None and final(ev, "ACTIVE") == 1
            and final(ev, "NLIST") == 1)
    tags = [t for t, _ in ev]
    i_set = [i for i, (t, v) in enumerate(ev) if t == "SETITEM" and v[0] == KEY]
    i_big = [i for i, (t, v) in enumerate(ev) if t == "SETDATA"
             and v.get("lbl_footer", {}).get("value") == "updated 2m ago" and v.get("lbl_big", {}).get("visible")]
    h.check("app+svc: service-received push redraws page via onChange ('updated 2m ago')",
            "ONCHANGE" in tags and bool(i_set) and bool(i_big) and i_big[-1] > i_set[0])
    rs = [v for t, v in ev if t == "SENDMSG"]
    h.check("app+svc: reply from the service, page 'service', shown null",
            len(rs) == 1 and rs[0]["message"]["taskId"] == 23 and rs[0]["message"]["data"]["page"] == "service"
            and rs[0]["message"]["data"]["shown"] is None, q(rs))
    mark = tags.index("MARK")
    h.check("app+svc: onExit re-kicks service ('resubscribe'), offChange, 1 sub",
            starts[-1]["arg"] == "resubscribe" and final(ev, "OFFCHANGE") is True and final(ev, "ACTIVE2") == 1)
    h.check("app+svc: push after app exit stored by the service, no redraw",
            json.loads(final(ev, "STORE")[KEY])["p"]["ts"] == NOW - 10 and "SETDATA" not in tags[mark:]
            and "SETITEM" in tags[mark:])

    # 8. fallbacks: serviceStart fail callback / silent start without heartbeat / stale vs fresh heartbeat
    rc, ev = h.run(cu, lifecycle + "deliver(%s);\nA.onExit({});\n" % q(wire(PAYLOAD, task_id=24)),
                   svc_mode="fail", label="svcfail")
    rs = [v for t, v in ev if t == "SENDMSG"]
    h.check("fallback: serviceStart fail -> app subscribes, page reply = the big number",
            final(ev, "SUBSCRIBE") == "com.claude.usage" and len(rs) == 1
            and rs[0]["message"]["data"]["shown"] == big_of(PAYLOAD["week"]) and rs[0]["message"]["data"]["page"] == "pages/main/main"
            and final(ev, "UNSUBSCRIBE") is True, q(rs))
    rc, ev = h.run(cu, lifecycle + "OUT('BEFORE', SUBS.length);\nrunTimeouts();\nOUT('AFTER', SUBS.length);\n",
                   svc_mode="silent", label="svcsilent")
    h.check("fallback: silent serviceStart, no heartbeat -> app subscribes at 1.5 s",
            final(ev, "BEFORE") == 0 and final(ev, "AFTER") == 1 and final(ev, "SUBSCRIBE") == "com.claude.usage")
    rc, ev = h.run(cu, lifecycle + "runTimeouts();\nOUT('AFTER', SUBS.length);\n", svc_mode="silent",
                   store={HB: q({"t": NOW - 3600, "sub": 1, "why": "launch"})}, label="svcstale")
    h.check("fallback: stale heartbeat (1 h old) -> app subscribes", final(ev, "AFTER") == 1)
    rc, ev = h.run(cu, lifecycle + "runTimeouts();\nOUT('AFTER', SUBS.length);\n", svc_mode="silent",
                   store={HB: q({"t": NOW, "sub": 1, "why": "launch"})}, label="svcfresh")
    h.check("fresh heartbeat -> app trusts the service, no own sub", final(ev, "AFTER") == 0)
    rc, ev = h.run(cu, "MODS.mobileConnection.subscribeMsg = function () { throw new Error('x'); };\n"
                   "SVC.onCreate();\n", app=False, service=True, label="svcthrow")
    h.check("svc: subscribeMsg throwing -> no exception, hb sub 0 'threw'",
            rc == 0 and json.loads((final(ev, "STORE") or {}).get(HB, "null") or "null")
            == {"t": NOW, "sub": 0, "n": 1, "why": "threw"})

    # 10. second source: phone notifications (system.notification) parsed from the publish_usage.py gist text
    GIST = "Today 199M tok / 1 sess\n7d 1.3B tok / 6 sess\nOut 847k today\nActive: yes"
    EV_A = {"id": 7, "sender": "default", "title": "Claude", "text_content": GIST, "arrived_time": NOW - 30,
            "msg_type": "TextMsg"}
    WANT_A = {"v": 1, "ts": NOW - 30, "day": DAY, "act": 1,
              "today": {"tok": 199000000, "sess": 1, "out": 847000}, "week": {"tok": 1300000000, "sess": 6},
              "s": "Today 199M tok / 1 sess", "src": "notif"}
    samples = [
        ("gist 4 lines, title 'Claude'", EV_A, WANT_A),
        ("missing Out/Active lines, 'Claude usage' header in body",
         {"title": "", "text_content": "Claude usage\nToday 2.7M tok / 3 sess\n7d 12.3B tok / 40 sess",
          "arrived_time": NOW},
         {"v": 1, "ts": NOW, "day": DAY, "act": 0, "today": {"tok": 2700000, "sess": 3},
          "week": {"tok": 12300000000, "sess": 40}, "s": "Claude usage", "src": "notif"}),
        ("one line, 'CLAUDE:' prefix, title not Claude, Active: no",
         {"title": "Shortcuts", "text_content": "CLAUDE: Today 154M tok / 1 sess 7d 1.3B tok / 6 sess Out 999 today "
          "Active: no", "arrived_time": NOW - 5},
         {"v": 1, "ts": NOW - 5, "day": DAY, "act": 0, "today": {"tok": 154000000, "sess": 1, "out": 999},
          "week": {"tok": 1300000000, "sess": 6},
          "s": "CLAUDE: Today 154M tok / 1 sess 7d 1.3B tok / 6 sess Out 999 today Active: no", "src": "notif"}),
        ("no arrived_time -> ts = now; plain 512 / 1k, no sess",
         {"title": "claude", "text_content": "Today 512 tok\n7d 1k tok"},
         {"v": 1, "ts": NOW, "day": DAY, "act": 0, "today": {"tok": 512}, "week": {"tok": 1000},
          "s": "Today 512 tok", "src": "notif"}),
        ("not Claude (WhatsApp)", {"title": "WhatsApp", "text_content": GIST, "arrived_time": NOW}, None),
        ("Claude but 7d line missing", {"title": "Claude", "text_content": "Today 199M tok / 1 sess\nOut 847k today"},
         None),
        ("Claude but no numbers", {"title": "Claude", "text_content": "usage unavailable"}, None),
        ("event as JSON string", q(EV_A), WANT_A),
    ]
    drv = "var S = MODS['modules/usageStore'];\nOUT('X', [S.expand('1.3', 'B'), S.expand('847', 'k'), " \
          "S.expand('199', 'M'), S.expand('2.7', 'm'), S.expand('42'), S.expand('x', 'k')]);\n"
    for i, (_, ev_in, _) in enumerate(samples):
        drv += "OUT('P%d', S.parseNotification(%s, %d));\n" % (i, q(ev_in), NOW)
    rc, ev = h.run(cu, drv, app=False, label="nparse")
    h.check("notif: expand 1.3B/847k/199M/2.7m/42/x", final(ev, "X") == [1300000000, 847000, 199000000, 2700000, 42,
                                                                          None], q(final(ev, "X")))
    for i, (name, _, want) in enumerate(samples):
        got = final(ev, "P%d" % i)
        h.check("notif parse: %s" % name, got == want, "" if got == want else q(got))

    rc, ev = h.run(cu, "var S = MODS['modules/usageStore'];\nOUT('H1', S.handleNotification(%s));\n"
                   "OUT('H2', S.handleNotification(%s));\nOUT('H3', S.handleNotification(%s));\n"
                   "OUT('H4', S.handleNotification(%s));\nOUT('H5', S.handleNotification(%s));\n"
                   "OUT('H6', S.handleNotification(null));\n"
                   % (q(EV_A), q(EV_A), q(dict(EV_A, arrived_time=NOW - 500)), q({"title": "Mail", "text_content": "x"}),
                      q({"title": "Claude", "text_content": "?"})),
                   store=stored(PAYLOAD), app=False, label="nhandle")
    rec = json.loads((final(ev, "STORE") or {}).get(KEY, "null") or "null")
    h.check("notif handle: newer -> stored {rx, p(src notif)}; same/older 'not newer'",
            [final(ev, "H%d" % i) for i in range(1, 7)] == ["ok", "not newer", "not newer", "not claude", "unparsed",
                                                             "not claude"]
            and rec == {"rx": NOW, "p": WANT_A}, q([final(ev, "H%d" % i) for i in range(1, 7)]))

    rc, ev = h.run(cu, "SVC.onCreate();\nOUT('NL', NOTIFS.length);\nnotify(%s);\nOUT('SVCSTATE', SVC.state);\n"
                   "SVC.onDestory();\nOUT('NL2', NOTIFS.length);\n" % q(EV_A), app=False, service=True, label="nsvc")
    rec = json.loads((final(ev, "STORE") or {}).get(KEY, "null") or "null")
    sv = final(ev, "SVCSTATE") or {}
    h.check("notif svc: onCreate registers onNotification, event stored (src notif)",
            final(ev, "NL") == 1 and rec == {"rx": NOW, "p": WANT_A} and sv.get("notifResult") == "ok")
    h.check("notif svc: onDestory offNotification(same object), 0 listeners",
            final(ev, "OFFNOTIF") is True and final(ev, "NL2") == 0)
    rc, ev = h.run(cu, "delete MODS['system.notification'];\nSVC.onCreate();\nOUT('ACTIVE', SUBS.length);\n"
                   "SVC.onDestory();\n", app=False, service=True, label="nnomod")
    hbs = hb_writes(ev)
    h.check("notif guarded: require('system.notification') throws -> no throw, msgs still subscribed, n 0",
            rc == 0 and final(ev, "ACTIVE") == 1 and hbs and hbs[0]["n"] == 0 and hbs[0]["sub"] == 1, q(hbs))
    rc, ev = h.run(cu, "MODS['system.notification'].onNotification = function () { throw new Error('x'); };\n"
                   "MODS['system.notification'].offNotification = function () { throw new Error('y'); };\n"
                   "SVC.onCreate();\nOUT('ACTIVE', SUBS.length);\nSVC.onDestory();\n",
                   app=False, service=True, label="nthrow")
    hbs = hb_writes(ev)
    h.check("notif guarded: onNotification/offNotification throwing -> no throw, n 0",
            rc == 0 and final(ev, "ACTIVE") == 1 and hbs and hbs[0]["n"] == 0, q(hbs))
    rc, ev = h.run(cu, "SVC.onCreate();\nOUT('NL', NOTIFS.length);\n", store={"claude.usage.notif": "0"},
                   app=False, service=True, label="noff")
    h.check("notif off switch: systemStorage claude.usage.notif = '0' -> no listener",
            final(ev, "NL") == 0 and "ONNOTIF" not in [t for t, _ in ev] and hb_writes(ev)[0]["n"] == 0)

    rc, ev = h.run(cu, lifecycle + "OUT('NL0', NOTIFS.length);\nrunTimeouts();\nOUT('NL', NOTIFS.length);\n"
                   "notify(%s);\nOUT('PR', P.notifResult);\nP.onHide();\nOUT('NL2', NOTIFS.length);\nOUT('MARK', 1);\n"
                   "notify(%s);\n" % (q(EV_A), q(dict(EV_A, arrived_time=NOW - 1))), svc_mode="silent",
                   label="npage")
    sd = last_setdata(ev)
    tags = [t for t, _ in ev]
    h.check("notif page fallback: no service listener -> page registers after 1.5 s, renders it",
            final(ev, "NL0") == 0 and final(ev, "NL") == 1 and final(ev, "PR") == "ok"
            and sd.get("lbl_big", {}).get("value") == "--" and sd.get("lbl_footer", {}).get("value") == "updated just now")
    h.check("notif page fallback: onHide offNotification(same object), later events not received",
            final(ev, "NL2") == 0 and final(ev, "OFFNOTIF") is True and "NONOTIF" in tags[tags.index("MARK"):])
    rc, ev = h.run(cu, lifecycle + "MODS['system.notification'].onNotification = function () { throw new Error('x'); };"
                   "\nrunTimeouts();\nP.onHide(); P.onExit();\n", svc_mode="silent", label="npagethrow")
    h.check("notif page fallback: onNotification throwing -> no exception", rc == 0)

    # 12. notification text v1 additions: "/ 42%" on the 7d line (week.pct) and the optional "Days" line (week.days)
    GIST5 = GIST.replace("7d 1.3B tok / 6 sess", "7d 1.3B tok / 6 sess / 42%") + "\nDays 0 0 500M 558M 14M 38M 199M"
    WANT5 = json.loads(q(WANT_A))
    WANT5["week"].update({"pct": 42, "days": [0, 0, 500000000, 558000000, 14000000, 38000000, 199000000]})
    nsamples = [
        ("5 lines: pct 42 + Days line", dict(EV_A, text_content=GIST5), WANT5),
        ("pct without Days line -> no week.days", dict(EV_A, text_content=GIST.replace("6 sess", "6 sess / 7%")),
         dict(WANT_A, week={"tok": 1300000000, "sess": 6, "pct": 7})),
        ("pct 137% clamps to 100, 41.6% rounds to 42",
         dict(EV_A, text_content="Today 1k tok\n7d 2k tok / 137%"),
         {"v": 1, "ts": NOW - 30, "day": DAY, "act": 0, "today": {"tok": 1000}, "week": {"tok": 2000, "pct": 100},
          "s": "Today 1k tok", "src": "notif"}),
        ("41.6% -> 42, Days with commas and 1.5k",
         dict(EV_A, text_content="Today 1k tok\n7d 2k tok / 3 sess / 41.6%\nDays: 0, 1.5k, 2, 3M, 4B, 5, 6"),
         {"v": 1, "ts": NOW - 30, "day": DAY, "act": 0, "today": {"tok": 1000},
          "week": {"tok": 2000, "sess": 3, "pct": 42, "days": [0, 1500, 2, 3000000, 4000000000, 5, 6]},
          "s": "Today 1k tok", "src": "notif"}),
        ("Days line with 6 numbers -> ignored",
         dict(EV_A, text_content=GIST + "\nDays 1 2 3 4 5 6"), WANT_A),
        ("one-line joined text with pct + Days",
         dict(EV_A, title="Claude", text_content=GIST5.replace("\n", " ")),
         dict(WANT5, s=GIST5.replace("\n", " "))),
    ]
    drv = "var S = MODS['modules/usageStore'];\nOUT('C', [S.clampPct(42), S.clampPct(41.6), S.clampPct(150), " \
          "S.clampPct(-3), S.clampPct(null), S.clampPct('57'), S.clampPct('x'), S.clampPct(NaN)]);\n"
    for i, (_, ev_in, _) in enumerate(nsamples):
        drv += "OUT('P%d', S.parseNotification(%s, %d));\n" % (i, q(ev_in), NOW)
    rc, ev = h.run(cu, drv, app=False, label="nparse2")
    h.check("store clampPct 42/41.6/150/-3/null/'57'/'x'/NaN",
            final(ev, "C") == [42, 42, 100, 0, None, 57, None, None], q(final(ev, "C")))
    for i, (name, _, want) in enumerate(nsamples):
        got = final(ev, "P%d" % i)
        h.check("notif parse v1+: %s" % name, got == want, "" if got == want else q(got))
    rc, ev = h.run(cu, lifecycle + "runTimeouts();\nnotify(%s);\n"
                   "PAGES['pages/days/days'].onLoad({});\n" % q(dict(EV_A, text_content=GIST5)),
                   svc_mode="silent", label="nrender")
    sd = last_setdata(ev)
    sdd = last_setdata(ev, "SETDATA_DAYS")
    h.check("notif with pct + Days -> main big '42', days page rows from the notification",
            sd.get("lbl_big", {}).get("value") == "42" and sdd.get("lbl_tok_3", {}).get("value") == "558M"
            and sdd.get("lbl_wd_6", {}).get("value") == "Sun" and sdd.get("lbl_dd_6", {}).get("value") == "01"
            and sdd.get("lbl_dd_6", {}).get("foreground") == 0xffda7353, q([sd.get("lbl_big"), sdd.get("lbl_tok_3")]))

    # 12b. compact phone line (iOS Shortcut "Claude Usage (phone)", docs/ios-usage-shortcut.md 4): partial update
    utc = lambda y, mo, d, hh, mi: calendar.timegm((y, mo, d, hh, mi, 0, 0, 0, 0))
    SUN1659 = utc(2026, 11, 1, 16, 59)
    CEV = {"sender": "Shortcuts", "title": "Claude usage", "text_content": "Today -- | 7d 89% | 5h -- | resets Sun 16:59",
           "arrived_time": NOW - 20}
    csamples = [
        ("doc example (5h --)", CEV, {"wk": 89, "s5": None, "rt": "Sun 16:59", "ts": NOW - 20,
                                      "s": "Today -- | 7d 89% | 5h -- | resets Sun 16:59"}),
        ("with 5h 12%", dict(CEV, text_content="Today -- | 7d 41% | 5h 12% | resets Wed 09:05"),
         {"wk": 41, "s5": 12, "rt": "Wed 09:05", "ts": NOW - 20, "s": "Today -- | 7d 41% | 5h 12% | resets Wed 09:05"}),
        ("without the 5h segment", dict(CEV, text_content="Today -- | 7d 7% | resets 16:59"),
         {"wk": 7, "rt": "16:59", "ts": NOW - 20, "s": "Today -- | 7d 7% | resets 16:59"}),
        ("all unknown '--'", dict(CEV, text_content="Today -- | 7d -- | 5h -- | resets --"),
         {"wk": None, "s5": None, "rt": None, "ts": NOW - 20, "s": "Today -- | 7d -- | 5h -- | resets --"}),
        ("worst case 100% / 100%", dict(CEV, text_content="Today -- | 7d 100% | 5h 100% | resets Wed 23:59"),
         {"wk": 100, "s5": 100, "rt": "Wed 23:59", "ts": NOW - 20,
          "s": "Today -- | 7d 100% | 5h 100% | resets Wed 23:59"}),
        ("999% clamps to 100, extra spaces", dict(CEV, text_content="Today  --  |  7d 999%  |  5h 3%  |  resets  Sun  7:05"),
         {"wk": 100, "s5": 3, "rt": "Sun 7:05", "ts": NOW - 20,
          "s": "Today  --  |  7d 999%  |  5h 3%  |  resets  Sun  7:05"}),
        ("body with 'Claude usage' header line, generic title", dict(CEV, title="Show Notification",
         text_content="Claude usage\nToday -- | 7d 89% | 5h -- | resets Sun 16:59"),
         {"wk": 89, "s5": None, "rt": "Sun 16:59", "ts": NOW - 20, "s": "Claude usage"}),
        ("malformed: '7d 89' without %", dict(CEV, text_content="Today -- | 7d 89 | 5h -- | resets Sun 16:59"), None),
        ("malformed: no resets", dict(CEV, text_content="Today -- | 7d 89% | 5h --"), None),
        ("malformed: 4-digit %", dict(CEV, text_content="Today -- | 7d 1000% | 5h -- | resets Sun 16:59"), None),
        ("malformed: resets 16:599", dict(CEV, text_content="Today -- | 7d 89% | 5h -- | resets 16:599"), None),
        ("chat title 'Claude' is never compact", dict(CEV, title="Claude"), None),
    ]
    drv = "var S = MODS['modules/usageStore'];\n"
    for i, (_, cev, _) in enumerate(csamples):
        drv += "OUT('C%d', S.parseCompact(%s, %d));\n" % (i, q(cev), NOW)
    drv += ("OUT('RS', [S.nextResets('Sun 16:59', %d), S.nextResets('16:59', %d), S.nextResets('Sun 00:10', %d), "
            "S.nextResets('Sat 23:00', %d), S.nextResets('Sun 00:37', %d), S.nextResets('Xyz 10:00', %d), "
            "S.nextResets('25:00', %d), S.nextResets('--', %d)]);\n" % ((NOW,) * 8))
    drv += "OUT('RE', String(S.RE_COMPACT.source));\n"
    rc, ev = h.run(cu, drv, app=False, label="cparse")
    for i, (name, _, want) in enumerate(csamples):
        got = final(ev, "C%d" % i)
        h.check("compact parse: %s" % name, got == want, "" if got == want else q(got))
    h.check("compact nextResets: next Sun 16:59 / today 16:59 / passed -> +7 d / Sat / this minute / bad -> null",
            final(ev, "RS") == [SUN1659, SUN1659, utc(2026, 11, 8, 0, 10), utc(2026, 11, 7, 23, 0),
                                utc(2026, 11, 1, 0, 37), None, None, None], q(final(ev, "RS")))
    print("    RE_COMPACT = /%s/" % final(ev, "RE"))

    WANT_MIN = {"v": 1, "ts": NOW - 20, "act": 0, "today": {"tok": 0},
                "week": {"tok": 0, "pct": 89, "psrc": "api", "resets_txt": "Sun 16:59", "resets": SUN1659},
                "partial": 1, "sess": {"pct": None}, "src": "notif-compact",
                "s": "Today -- | 7d 89% | 5h -- | resets Sun 16:59"}
    rc, ev = h.run(cu, "var S = MODS['modules/usageStore'];\nOUT('H1', S.handleNotification(%s));\n"
                   "OUT('H2', S.handleNotification(%s));\nOUT('H3', S.handleNotification(%s));\n"
                   % (q(CEV), q(CEV), q(dict(CEV, text_content="Today -- | 7d 89 | resets --", arrived_time=NOW))),
                   app=False, label="cnone")
    rec = json.loads((final(ev, "STORE") or {}).get(KEY, "null") or "null")
    h.check("compact, nothing stored: minimal payload (tok 0 + partial 1), week 89 api, resets, sess null",
            final(ev, "H1") == "ok" and rec == {"rx": NOW, "p": WANT_MIN}, q(rec))
    h.check("compact: same arrived_time again -> 'not newer'; malformed -> 'unparsed', storage kept",
            final(ev, "H2") == "not newer" and final(ev, "H3") == "unparsed" and rec["p"]["ts"] == NOW - 20)

    c12 = dict(CEV, text_content="Today -- | 7d 91% | 5h 12% | resets Sun 16:59", arrived_time=NOW - 10)
    rc, ev = h.run(cu, "var S = MODS['modules/usageStore'];\nOUT('H1', S.handleNotification(%s));\n"
                   "OUT('P1', S.loadStored().p);\nOUT('H2', S.handleNotification(%s));\nOUT('P2', S.loadStored().p);\n"
                   % (q(CEV), q(c12)), store=stored(PAYLOAD), app=False, label="cmerge")
    p1 = final(ev, "P1") or {}
    p2 = final(ev, "P2") or {}
    keep = dict(PAYLOAD)
    h.check("compact merge over a PC payload: today/week.tok/sess/days/month/day/act/model kept, tts = old ts",
            p1.get("today") == PAYLOAD["today"] and p1["week"]["tok"] == PAYLOAD["week"]["tok"]
            and p1["week"]["days"] == PAYLOAD["week"]["days"] and p1["week"]["sess"] == 6
            and p1.get("month") == PAYLOAD["month"] and p1.get("day") == DAY and p1.get("act") == 1
            and p1.get("model") == "fable-5.1" and p1.get("tts") == PAYLOAD["ts"] and "partial" not in p1, q(p1))
    h.check("compact merge: ts = arrived, src notif-compact, week.pct 89 psrc api, resets_txt + resets, sess.pct null",
            final(ev, "H1") == "ok" and p1["ts"] == NOW - 20 and p1["src"] == "notif-compact"
            and p1["week"]["pct"] == 89 and p1["week"]["psrc"] == "api" and p1["week"]["resets_txt"] == "Sun 16:59"
            and p1["week"]["resets"] == SUN1659 and p1["sess"] == {"pct": None}, q(p1))
    h.check("compact merge twice: 91% / 5h 12%, tts stays the PC payload's ts, token fields still kept",
            final(ev, "H2") == "ok" and p2["week"]["pct"] == 91 and p2["sess"]["pct"] == 12
            and p2["tts"] == PAYLOAD["ts"] and p2["ts"] == NOW - 10 and p2["today"] == keep["today"], q(p2))
    p2m = json.loads(q(p2))
    rc, ev = h.run(cu, lifecycle + "deliver(%s);\nOUT('A', A.lastResult);\n" % q(wire(dict(PAYLOAD, ts=NOW - 60))),
                   store=stored(p2m), label="cpush")
    rec = json.loads((final(ev, "STORE") or {}).get(KEY, "null") or "null")
    h.check("PC push after a compact update: compared with tts (not the phone ts) -> accepted, full payload back",
            rec["p"] == dict(PAYLOAD, ts=NOW - 60, src="push") and last_setdata(ev)["lbl_footer"].get("value")
            == "updated 1m ago", q(rec["p"].get("src")))
    rc, ev = h.run(cu, lifecycle + "deliver(%s);\n" % q(wire(dict(PAYLOAD, ts=PAYLOAD["ts"] - 1))),
                   store=stored(p2m), label="cpushold")
    h.check("PC push older than the kept token data (tts) -> still 'older ts', storage unchanged",
            final(ev, "STORE") == stored(p2m))
    rc, ev = h.run(cu, "var S = MODS['modules/usageStore'];\nOUT('H', S.handleNotification(%s));\nOUT('P', S.loadStored().p);\n"
                   % q(dict(EV_A, arrived_time=NOW)), store=stored(p2m), app=False, label="cfull")
    h.check("full gist notification after a compact one -> replaces it (src notif, no tts/resets_txt)",
            final(ev, "H") == "ok" and (final(ev, "P") or {}).get("src") == "notif" and "tts" not in (final(ev, "P") or {}))

    # rendering
    sd = screen(WANT_MIN, label="cpage")
    h.check("main, compact only: big '89' + '%', resets 'Sun 16:59'",
            sd["lbl_big"].get("value") == "89" and sd["lbl_pct"].get("visible") is True
            and sd["lbl_v1"].get("value") == "Sun 16:59", q([sd.get("lbl_big"), sd.get("lbl_v1")]))
    h.check("main, compact only: footer 'phone just now' (no 'PC offline', no model)",
            sd["lbl_footer"].get("value") == "phone just now", q(sd.get("lbl_footer")))
    sd = screen(dict(WANT_MIN, week={"tok": 0, "pct": None, "resets_txt": None, "resets": None}, sess={"pct": None}),
                label="cpageunk")
    h.check("main, compact all '--': big '--', '%' hidden, resets '--', no crash",
            sd["lbl_big"].get("value") == "--" and sd["lbl_pct"].get("hide") is True
            and sd["lbl_v1"].get("value") == "--")
    sd = screen(dict(WANT_MIN, week={"tok": 0, "pct": 100, "psrc": "api"}), label="cpage100")
    h.check("main, compact 100%: lbl_big3 '100' amber, no resets field -> '--'",
            sd["lbl_big3"].get("value") == "100" and sd["lbl_big3"].get("foreground") == 0xffe0a040
            and sd["lbl_v1"].get("value") == "--")
    sd = screen(p2m, now=NOW + 300, label="cpagemerge")
    h.check("main, compact merged over PC data: big '91' amber, resets 'Sun 16:59', footer 'phone 5m ago'",
            sd["lbl_big"].get("value") == "91" and sd["lbl_big"].get("foreground") == 0xffe0a040
            and sd["lbl_v1"].get("value") == "Sun 16:59" and sd["lbl_footer"].get("value") == "phone 5m ago",
            q([sd.get("lbl_big"), sd.get("lbl_footer")]))
    sd = screen(dict(p2m, tts=NOW - 5 * 3600), label="cpagestale")
    h.check("main, compact over 5 h old tokens: the fresh % is not dimmed, footer still 'phone ..'",
            sd["lbl_big"].get("foreground") == 0xffe0a040 and sd["lbl_footer"].get("value").startswith("phone "),
            q(sd.get("lbl_footer")))
    sd = screen(dict(p2m, day=DAY - 1), label="cpagenewday")
    h.check("main, compact on a new day: the % still shows ('91')", sd["lbl_big"].get("value") == "91")
    rc, ev = h.run(cu, lifecycle + "PAGES['pages/days/days'].onLoad({});\nPAGES['pages/dayDetail/dayDetail'].onLoad({index: 6});\n",
                   store=stored(WANT_MIN), label="cdays")
    sdd = last_setdata(ev, "SETDATA_DAYS")
    sdt = last_setdata(ev, "SETDATA_DETAIL")
    h.check("days page, compact only: 'no daily data', total '--'; day detail 'no daily data'",
            sdd["lbl_empty"].get("value") == "no daily data" and sdd["lbl_total"].get("value") == "--"
            and sdd["row_0"].get("hide") is True and sdt["lbl_empty"].get("value") == "no daily data" and rc == 0,
            q([sdd.get("lbl_total"), sdt.get("lbl_empty")]))
    rc, ev = h.run(cu, lifecycle + "PAGES['pages/days/days'].onLoad({});\n", store=stored(p2m), label="cdays2")
    sdd = last_setdata(ev, "SETDATA_DAYS")
    h.check("days page, compact merged: rows from the kept days, total '1.3B'",
            sdd["lbl_tok_3"].get("value") == "558M" and sdd["lbl_total"].get("value") == "1.3B",
            q(sdd.get("lbl_total")))
    rc, ev = h.run(cu, "SVC.onCreate();\nnotify(%s);\nOUT('R', SVC.state.notifResult);\n" % q(CEV),
                   app=False, service=True, label="csvc")
    h.check("compact through the service + chat routing: usage 'ok', nothing in the chat thread",
            final(ev, "R") == "ok" and "claude.chat" not in (final(ev, "STORE") or {}))
    rc, ev = h.run(cu, lifecycle + "runTimeouts();\nnotify(%s);\n" % q(CEV), store=stored(PAYLOAD),
                   svc_mode="silent", label="clive")
    sd = last_setdata(ev)
    h.check("compact via the page listener redraws: big '89', 'phone just now'",
            sd["lbl_big"].get("value") == "89" and sd["lbl_footer"].get("value") == "phone just now")

    # 13. modules/usageFmt.js helpers (day formatting, pct, rows)
    rc, ev = h.run(cu, "var F = MODS['modules/usageFmt'];\n"
                   "OUT('PCT', [F.clampPct(42), F.clampPct(99.5), F.clampPct(101), F.clampPct(-1), F.clampPct(null), "
                   "F.clampPct(undefined), F.clampPct('12'), F.clampPct({}), F.pctText(42), F.pctText(null)]);\n"
                   "OUT('DAYS', [F.addDays(20261101, -6), F.addDays(20260301, -1), F.addDays(20240301, -1), "
                   "F.addDays(20261231, 1), F.addDays(20261332, 0), F.addDays(null, 1)]);\n"
                   "OUT('WD', [F.weekdayName(20261101), F.weekdayName(20261026), F.weekdayName(0), F.dd2(20261105), "
                   "F.isoDate(20261029), F.isoDate(1), F.validDay(20261101), F.validDay(20261301), F.validDay('x')]);\n"
                   "OUT('HU', [F.human(0), F.human(999), F.human(14475017), F.human(1265148338), F.human(null)]);\n"
                   "OUT('R0', [F.weekRows(null), F.weekRows({week: {days: [1, 2, 3]}}), "
                   "F.weekRows({week: {days: [1, 2, 3, 4, 5, 6, -7]}}), F.weekRows({week: {days: [1, 2, 3, 4, 5, 6, 'x']}})]);\n"
                   "OUT('R1', F.weekRows(%s));\nOUT('R2', F.weekRows({week: {days: [0, 0, 0, 0, 0, 0, 0]}}));\n"
                   "OUT('R3', F.weekRows({day: 20261101, week: {day0: 20261025, days: [1, 1, 1, 1, 1, 1, 1]}}));\n"
                   % q(PAYLOAD), app=False, label="fmt")
    h.check("fmt: clampPct 42/99.5/101/-1/null/undef/'12'/{} + pctText",
            final(ev, "PCT") == [42, 100, 100, 0, None, None, 12, None, "42%", "--"], q(final(ev, "PCT")))
    h.check("fmt: addDays (month/leap/year rollover, invalid -> null)",
            final(ev, "DAYS") == [20261026, 20260228, 20240229, 20270101, None, None], q(final(ev, "DAYS")))
    h.check("fmt: weekdayName/dd2/isoDate/validDay",
            final(ev, "WD") == ["Sun", "Mon", "", "05", "2026-10-29", "", True, False, False], q(final(ev, "WD")))
    h.check("fmt: human 0/999/14.5M/1.3B/--", final(ev, "HU") == ["0", "999", "14.5M", "1.3B", "--"])
    h.check("fmt: weekRows null for missing/short/negative/non-numeric days", final(ev, "R0") == [None] * 4)
    r1 = final(ev, "R1") or []
    h.check("fmt: weekRows labels from day - 6 (Mon 26 .. Sun 01)",
            [r["label"] for r in r1] == ["Mon 26", "Tue 27", "Wed 28", "Thu 29", "Fri 30", "Sat 31", "Sun 01"]
            and [r["day"] for r in r1][::6] == [20261026, 20261101], q([r.get("label") for r in r1]))
    h.check("fmt: weekRows texts/shares/last",
            [r["text"] for r in r1] == ["0", "0", "500M", "558M", "14.5M", "37.7M", "154M"]
            and [r["share"] for r in r1] == [0, 0, 40, 44, 1, 3, 12] and [r["last"] for r in r1] == [False] * 6 + [True]
            and r1[3]["frac"] == 1, q([r.get("share") for r in r1]))
    r2 = final(ev, "R2") or []
    h.check("fmt: all-zero week, no day -> labels 'Day -6'..'Today', share null, frac 0",
            [r["label"] for r in r2] == ["Day -6", "Day -5", "Day -4", "Day -3", "Day -2", "Day -1", "Today"]
            and all(r["share"] is None and r["frac"] == 0 for r in r2), q([r.get("label") for r in r2]))
    r3 = final(ev, "R3") or []
    h.check("fmt: explicit week.day0 wins over day - 6",
            [r["label"] for r in r3][::6] == ["Sun 25", "Sat 31"], q([r.get("label") for r in r3]))

    # 14. main page weekly-limit row (week.pct / sess.pct) + tap -> pages/days/days
    P2 = json.loads(q(PAYLOAD))
    P2["week"].update({"pct": 42, "resets": NOW + 3 * 86400, "day0": 20261026})
    P2["sess"] = {"pct": 12}
    sd = screen(P2, label="pct")
    h.check("main pct: big '42' + '%', resets 'Wed 00:37' (week.resets, watch-local), tap area shown",
            sd["lbl_big"].get("value") == "42" and sd["lbl_pct"].get("visible") is True
            and sd["lbl_v1"].get("value") == "Wed 00:37" and sd["btn_week"].get("visible") is True
            and sd["lbl_k2"].get("visible") is True and sd["lbl_v2"].get("hide") is True
            and sd["img_go"].get("visible") is True,
            q([sd.get("lbl_big"), sd.get("lbl_v1")]))
    h.check("main: no week.cost_cents -> 7-day cost '--', 7-day tokens = week.tok",
            sd["lbl_k3"].get("visible") is True and sd["lbl_v3"].get("value") == "--"
            and sd["lbl_v4"].get("value") not in (None, "", "--"), q([sd.get("lbl_v3"), sd.get("lbl_v4")]))
    P3 = json.loads(q(P2))
    P3["week"].update({"cost_cents": 218804, "tok": 6519196400})
    sd = screen(P3, label="cost")
    h.check("main: 7-day cost '$2,188' (week.cost_cents), 7-day tokens '6.5B'",
            sd["lbl_v3"].get("value") == "$2,188" and sd["lbl_v4"].get("value") == "6.5B",
            q([sd.get("lbl_v3"), sd.get("lbl_v4")]))
    P3["week"]["cost_cents"] = 4567
    sd = screen(P3, label="cost2")
    h.check("main: small cost keeps cents '$45.67'", sd["lbl_v3"].get("value") == "$45.67", q(sd.get("lbl_v3")))
    sd = screen(PAYLOAD, label="nopct")
    h.check("main no pct: big '--', '%' hidden", sd["lbl_big"].get("value") == "--" and sd["lbl_pct"].get("hide") is True)
    p = json.loads(q(P2)); p["week"]["pct"] = 150; p["sess"]["pct"] = None
    sd = screen(p, label="pct150")
    h.check("main pct 150 -> '100' (lbl_big3) amber", sd["lbl_big3"].get("value") == "100"
            and sd["lbl_big3"].get("foreground") == 0xffe0a040 and sd["lbl_big"].get("hide") is True)
    p = json.loads(q(P2)); p["week"]["pct"] = -4
    sd = screen(p, label="pctneg")
    h.check("main pct -4 -> '0'", sd["lbl_big"].get("value") == "0" and sd["lbl_pct"].get("visible") is True)
    p = json.loads(q(P2)); p["week"]["pct"] = None
    h.check("main pct null -> '--'", screen(p, label="pctnull")["lbl_big"].get("value") == "--")
    p = json.loads(q(P2)); p["week"]["pct"] = 83; p["week"]["psrc"] = "budget"
    rc, ev = h.run(cu, lifecycle + "PAGES['pages/days/days'].onLoad({});\n", store=stored(p), label="psrc")
    h.check("week.psrc 'budget' -> main '~83' (lbl_big3), days total '1.3B'",
            last_setdata(ev)["lbl_big3"].get("value") == "~83"
            and last_setdata(ev, "SETDATA_DAYS")["lbl_total"].get("value") == "1.3B")
    rc, ev = h.run(cu, lifecycle, label="emptypct")
    sd = last_setdata(ev)
    h.check("main empty: ledger rows and tap area hidden",
            all(sd.get(i, {}).get("hide") for i in ("lbl_k1", "lbl_v1", "lbl_k2", "lbl_v2", "img_go", "btn_week")))
    rc, ev = h.run(cu, lifecycle + "P.onWeekTap({type: 'tap', target: {id: 'btn_week'}});\n"
                   "P.onWeekTap({type: 'longpress', target: {id: 'btn_week'}});\n"
                   "P.onWeekTap({type: 'tap', target: {id: 'btn_week'}});\n", store=stored(P2), label="weektap")
    navs = [v for t, v in ev if t == "NAV"]
    h.check("main tap week -> pm.navigateTo({url:'pages/days/days'}) once (non-tap and double tap ignored)",
            navs == [{"url": "pages/days/days"}], q(navs))
    tags = [t for t, _ in ev]
    h.check("main tap week: transitions.appOrPageEnterAnim(true) right before navigateTo",
            "NAV" in tags and ev[tags.index("NAV") - 1] == ("ANIM", True))

    # 15. pages/days
    DAYS_PG = "PAGES['pages/days/days']"
    rc, ev = h.run(cu, lifecycle + "%s.onLoad({}); %s.onShow();\n" % (DAYS_PG, DAYS_PG), store=stored(P2), label="days")
    sd = last_setdata(ev, "SETDATA_DAYS")
    labels = [(sd.get("lbl_wd_%d" % i, {}).get("value") or "") + " " + (sd.get("lbl_dd_%d" % i, {}).get("value") or "")
              for i in range(7)]
    toks = [sd.get("lbl_tok_%d" % i, {}).get("value") for i in range(7)]
    widths = [sd.get("bar_%d" % i, {}).get("rect", {}).get("width") for i in range(7)]
    h.check("days: rows 'Mon 26'..'Sun 01' (oldest -> today)",
            labels == ["Mon 26", "Tue 27", "Wed 28", "Thu 29", "Fri 30", "Sat 31", "Sun 01"], q(labels))
    h.check("days: tokens 0/0/500M/558M/14.5M/37.7M/154M",
            toks == ["0", "0", "500M", "558M", "14.5M", "37.7M", "154M"], q(toks))
    h.check("days: bar widths snapped to 42 ticks (4 n - 2), zero days hidden",
            widths == [None, None, 150, 166, 2, 10, 46] and sd["bar_0"].get("hide") is True, q(widths))
    h.check("days: bar_3 rect, today's labels + tokens accent, total '1.3B', today dot, empty hidden",
            sd["bar_3"]["rect"] == {"x": 125, "y": 170 + 45 * 3 - 10, "width": 166, "height": 20}
            and sd["lbl_wd_6"].get("foreground") == 0xffda7353 and sd["lbl_tok_6"].get("foreground") == 0xffda7353
            and sd["lbl_wd_0"].get("foreground") == 0xff8a8a8a and sd["lbl_total"].get("value") == "1.3B"
            and sd["dot_today"].get("visible") is True
            and sd["lbl_empty"].get("hide") is True and sd["row_0"].get("visible") is True, q(sd.get("lbl_total")))
    h.check("days: watches claude.usage.last (main + days onChange)",
            len([1 for t, v in ev if t == "ONCHANGE" and v == KEY]) == 2)
    rc, ev = h.run(cu, lifecycle + "%s.onLoad({});\n%s.onRowTap({type: 'tap', target: {id: 'row_3'}});\n"
                   "%s.onRowTap({type: 'tap', target: {id: 'lbl_tok_3'}});\nOUT('SEL', A.selDay);\n"
                   "%s.onRowTap({type: 'tap', target: {id: 'row_5'}});\n"
                   "NOW_MS += 1000;\n%s.onRowTap({type: 'tap', target: {id: 'row_5'}});\n"
                   "%s.onBackTap({type: 'tap', target: {id: 'btn_back'}});\n%s.onPageTouch({swipe: 'right'});\n"
                   "OUT('B1', 1);\n%s.onShow();\n%s.onPageTouch({swipe: 'right'});\n"
                   "%s.onExit();\n" % ((DAYS_PG,) * 10), store=stored(P2), label="daystap")
    navs = [v for t, v in ev if t == "NAV"]
    h.check("days: tap row_3 -> navigateTo({url:'pages/dayDetail/dayDetail', value:{index:3}}), selDay 3; "
            "2nd tap within 800 ms ignored, after 1 s accepted",
            navs == [{"url": "pages/dayDetail/dayDetail", "value": {"index": 3}},
                     {"url": "pages/dayDetail/dayDetail", "value": {"index": 5}}] and final(ev, "SEL") == 3, q(navs))
    tags = [t for t, _ in ev]
    h.check("days: back button + swipe right -> one pm.navigateBack() (leaving guard); after onShow swipe works; "
            "onExit offChange",
            tags[:tags.index("B1")].count("BACK") == 1 and tags.count("BACK") == 2 and final(ev, "OFFCHANGE") is True)
    p = json.loads(q(P2)); del p["week"]["days"]
    rc, ev = h.run(cu, lifecycle + "%s.onLoad({});\n" % DAYS_PG, store=stored(p), label="daysnone")
    sd = last_setdata(ev, "SETDATA_DAYS")
    h.check("days: no week.days -> 'no daily data', rows + tap targets hidden, total kept",
            sd["lbl_empty"].get("value") == "no daily data" and sd["lbl_empty"].get("visible") is True
            and all(sd["row_%d" % i].get("hide") and sd["lbl_tok_%d" % i].get("hide") for i in range(7))
            and sd["lbl_total"].get("value") == "1.3B")
    rc, ev = h.run(cu, lifecycle + "%s.onLoad({});\n" % DAYS_PG, label="daysempty")
    sd = last_setdata(ev, "SETDATA_DAYS")
    h.check("days: empty storage -> 'no data yet', total hidden",
            sd["lbl_empty"].get("value") == "no data yet" and sd["lbl_total"].get("hide") is True and rc == 0)
    rc, ev = h.run(cu, lifecycle + "%s.onLoad({});\nOUT('MARK', 1);\nsystemStorage.setItem(%s, %s);\n"
                   % (DAYS_PG, q(KEY), q(q({"rx": NOW, "p": dict(P2, ts=NOW - 5, week=dict(P2["week"],
                                                                                        days=[1, 2, 3, 4, 5, 6, 7000]))}))),
                   store=stored(P2), label="dayschg")
    tags = [t for t, _ in ev]
    after = [v for t, v in ev[tags.index("MARK"):] if t == "SETDATA_DAYS"]
    h.check("days: storage change while open -> redraw (today 7k)",
            bool(after) and after[-1].get("lbl_tok_6", {}).get("value") == "7k")

    # 16. pages/dayDetail
    DET = "PAGES['pages/dayDetail/dayDetail']"
    rc, ev = h.run(cu, lifecycle + "%s.onLoad({index: 3}); %s.onShow();\n" % (DET, DET), store=stored(P2), label="det3")
    sd = last_setdata(ev, "SETDATA_DETAIL")
    want = {"lbl_big": "558", "lbl_unit": "M", "lbl_date": "Thu 29"}
    got = dict((k, sd.get(k, {}).get("value")) for k in want)
    h.check("detail index 3: 558 / M / Thu 29, no '% of week' line", got == want and "lbl_share" not in sd
            and "img_sep" not in sd, q(got))
    Pc = json.loads(q(P2)); Pc["week"]["cdays"] = [0, 0, 81785, 15273, 99, 123456, 13489]
    rc, ev = h.run(cu, lifecycle + "%s.onLoad({index: 3});\n" % DET, store=stored(Pc), label="detcost")
    sdc = last_setdata(ev, "SETDATA_DETAIL")
    rc, ev = h.run(cu, lifecycle + "%s.onLoad({index: 5});\n" % DET, store=stored(Pc), label="detcost5")
    sdc5 = last_setdata(ev, "SETDATA_DETAIL")
    h.check("detail: week.cdays -> date line 'Thu 29   $152.73', '$1,235' for >= $1,000",
            sdc["lbl_date"].get("value") == "Thu 29   $152.73" and sdc5["lbl_date"].get("value") == "Sat 31   $1,235",
            q([sdc.get("lbl_date"), sdc5.get("lbl_date")]))
    vis = [i for i in range(48) if sd.get("tkw_%d" % i, {}).get("visible")]
    org = [i for i in range(48) if sd.get("tko_%d" % i, {}).get("visible")]
    h.check("detail index 3: dial 21 of 48 ticks lit (20 white + tick 20 orange), unit right of the number",
            vis == list(range(20)) and org == [20] and sd["dial_base"].get("visible") is True
            and sd["lbl_unit"]["rect"]["x"] > 230, q([len(vis), org, sd["lbl_unit"].get("rect")]))
    rc, ev = h.run(cu, lifecycle + "%s.onLoad({index: 6});\n%s.onBackTap({type: 'tap'});\n%s.onPageTouch({swipe: "
                   "'right'});\n" % (DET, DET, DET), store=stored(P2), label="det6")
    sd = last_setdata(ev, "SETDATA_DETAIL")
    h.check("detail index 6: 'Today', 154 M",
            sd["lbl_date"].get("value") == "Today" and sd["lbl_big"].get("value") == "154"
            and sd["lbl_unit"].get("value") == "M")
    h.check("detail: back button + swipe right -> one navigateBack (leaving guard)",
            len([1 for t, _ in ev if t == "BACK"]) == 1)
    rc, ev = h.run(cu, lifecycle + "pm.navigateBack = function () { OUT('BACKFAIL', 1); throw new Error('x'); };\n"
                   "%s.onLoad({index: 6});\n%s.onBackTap({type: 'tap'});\n%s.onPageTouch({swipe: 'right'});\n"
                   % (DET, DET, DET), store=stored(P2), label="detbackfail")
    h.check("detail: navigateBack throwing -> no exception, guard released (2 attempts)",
            rc == 0 and len([1 for t, _ in ev if t == "BACKFAIL"]) == 2)
    rc, ev = h.run(cu, "var D = %s;\nA = {selDay: 5};\nOUT('IDX', [D.pickIndex({index: 0}), D.pickIndex({value: {index: 2}}), "
                   "D.pickIndex('4'), D.pickIndex(1), D.pickIndex({}, {selDay: 5}), D.pickIndex({index: 9}), "
                   "D.pickIndex(null), D.pickIndex('btn_x', null)]);\n" % DET, label="detidx")
    h.check("detail pickIndex: o.index / o.value.index / number / string / app selDay / default 6",
            final(ev, "IDX") == [0, 2, 4, 1, 5, 6, 6, 6], q(final(ev, "IDX")))
    rc, ev = h.run(cu, lifecycle + "A.selDay = 2;\n%s.onLoad(undefined);\n" % DET, store=stored(P2), label="detsel")
    h.check("detail onLoad(undefined) falls back to app.getInstance().selDay",
            last_setdata(ev, "SETDATA_DETAIL")["lbl_big"].get("value") == "500")
    p = json.loads(q(P2)); p["day"] = 20261031; del p["week"]["day0"]
    rc, ev = h.run(cu, lifecycle + "%s.onLoad({index: 6});\n" % DET, store=stored(p), label="detold")
    sd = last_setdata(ev, "SETDATA_DETAIL")
    h.check("detail: last row is yesterday (payload day != watch day) -> 'Sat 31', not 'Today'",
            sd["lbl_date"].get("value") == "Sat 31")
    p = json.loads(q(P2)); del p["week"]["days"]
    rc, ev = h.run(cu, lifecycle + "%s.onLoad({index: 2});\n" % DET, store=stored(p), label="detnone")
    sd = last_setdata(ev, "SETDATA_DETAIL")
    h.check("detail: no week.days -> 'no daily data', number + footer hidden, dial ticks off",
            sd["lbl_empty"].get("value") == "no daily data" and sd["lbl_big"].get("hide") is True
            and sd["lbl_date"].get("hide") is True and sd["tko_0"].get("hide") is True and rc == 0)
    p = json.loads(q(P2)); p["week"]["days"] = [0] * 7; del p["day"]; del p["week"]["day0"]
    rc, ev = h.run(cu, lifecycle + "%s.onLoad({index: 1});\n" % DET, store=stored(p), label="detzero")
    sd = last_setdata(ev, "SETDATA_DETAIL")
    h.check("detail: zero week, no dates -> 'Day -5', '0' (no unit), no ticks",
            sd["lbl_date"].get("value") == "Day -5" and sd["lbl_big"].get("value") == "0"
            and sd["lbl_unit"].get("hide") is True
            and not any(sd.get("tkw_%d" % i, {}).get("visible") or sd.get("tko_%d" % i, {}).get("visible")
                        for i in range(48)), q([sd.get("lbl_date")]))

    # 17. chat: modules/chatStore.js (thread store, routing), modules/btlink.js (BT off/on with a fake 'bluetooth'),
    #     pages/chat + pages/chatDetail, main CHAT entry
    CK = "claude.chat"
    SK = "claude.chat.state"

    def chat_of(ev):
        return json.loads((final(ev, "STORE") or {}).get(CK, "[]") or "[]")

    def state_of(ev):
        return json.loads((final(ev, "STORE") or {}).get(SK, "null") or "null")

    long_text = "x" * 700
    drv = ("var CS = MODS['modules/chatStore'];\n"
           "OUT('R', [CS.push('you', ' What is 2+2? ', %d), CS.push('claude', 'Four.', %d), "
           "CS.push('claude', 'Four.', %d), CS.push('claude', 'Four.', %d), CS.push('bot', 'x', %d), "
           "CS.push('you', '   ', %d), CS.push('claude', %s, %d)]);\n"
           "OUT('L', CS.load());\n"
           % (NOW - 100, NOW - 90, NOW - 40, NOW + 30, NOW, NOW, q(long_text), NOW))
    rc, ev = h.run(cu, drv, app=False, label="chatpush")
    lst = final(ev, "L") or []
    h.check("chatStore push: ok/ok/dup(<60 s)/ok(>=60 s)/bad who/empty/ok",
            final(ev, "R") == ["ok", "ok", "dup", "ok", "bad who", "empty", "ok"], q(final(ev, "R")))
    h.check("chatStore push: order oldest first, text trimmed, 700 chars cut to 600",
            [m["who"] for m in lst] == ["you", "claude", "claude", "claude"] and lst[0]["text"] == "What is 2+2?"
            and lst[0]["t"] == NOW - 100 and len(lst[3]["text"]) == 600)
    seed = [{"t": NOW - 1000 + i, "who": "you" if i % 2 == 0 else "claude", "text": "m%d" % i} for i in range(40)]
    rc, ev = h.run(cu, "var CS = MODS['modules/chatStore'];\nOUT('R', CS.push('claude', 'newest', %d));\n" % NOW,
                   store={CK: q(seed)}, app=False, label="chatmax")
    lst = chat_of(ev)
    h.check("chatStore push: 41st message drops the oldest (max 40)",
            final(ev, "R") == "ok" and len(lst) == 40 and lst[0]["text"] == "m1" and lst[-1]["text"] == "newest")
    rc, ev = h.run(cu, "var CS = MODS['modules/chatStore'];\nOUT('L', CS.load());\nOUT('S', CS.getState());\n",
                   store={CK: "not json", SK: q({"phase": "bogus", "t": 1})}, app=False, label="chatbad")
    h.check("chatStore: garbage storage -> [] and phase idle",
            final(ev, "L") == [] and final(ev, "S") == {"phase": "idle", "t": 0, "busy": 0})
    rc, ev = h.run(cu, "var CS = MODS['modules/chatStore'];\n"
                   "OUT('W', [CS.wrap('the quick brown fox jumps over the lazy dog', 10), CS.wrap('abcdefghijklmnop', 6), "
                   "CS.wrap('a\\n\\n\\nb\\n', 10), CS.wrap('\\u201cHi\\u201d \\u2014 it\\u2019s **bold**\\u2026', 30), "
                   "CS.wrap('', 10)]);\n"
                   "OUT('F', CS.flatten([{t: %d, who: 'you', text: 'hi there'}, {t: %d, who: 'claude', "
                   "text: 'one two three four five six seven eight nine ten'}], 10, 3));\n" % (NOW, NOW + 60),
                   app=False, label="chatwrap")
    h.check("chatStore wrap: words <= width, long word cut, blank runs collapsed, ASCII quotes/dash, md dropped",
            final(ev, "W") == [["the quick", "brown fox", "jumps over", "the lazy", "dog"],
                               ["abcdef", "ghijkl", "mnop"], ["a", "", "b"], ['"Hi" - it\'s bold...'], []],
            q(final(ev, "W")))
    fl = final(ev, "F") or []
    h.check("chatStore flatten: tag line 'YOU  00:37' + text, per-message cap with '... tap for more'",
            [x["s"] for x in fl] == ["YOU  00:37", "hi there", "CLAUDE  00:38", "one two", "three four",
                                     "... tap for more"]
            and [x["idx"] for x in fl] == [0, 0, 1, 1, 1, 1] and fl[0]["kind"] == "tag", q([x["s"] for x in fl]))

    # routing through the service: You -> chat, Claude answer -> chat, Claude usage gist -> usage path unchanged
    EV_YOU = {"id": 1, "sender": "Shortcuts", "title": " You ", "text_content": "What's the weather?",
              "arrived_time": NOW - 20}
    EV_CL = {"id": 2, "sender": "Shortcuts", "title": "Claude", "text_content": "Sunny, 21 C.", "arrived_time": NOW - 10}
    EV_USE = dict(EV_A, title="Claude usage")
    rc, ev = h.run(cu, "SVC.onCreate();\nnotify(%s);\nOUT('R1', SVC.state.notifResult);\nnotify(%s);\n"
                   "OUT('R2', SVC.state.notifResult);\nnotify(%s);\nOUT('R3', SVC.state.notifResult);\nnotify(%s);\n"
                   "OUT('R4', SVC.state.notifResult);\nnotify(%s);\nOUT('R5', SVC.state.notifResult);\n"
                   "notify(%s);\nOUT('R6', SVC.state.notifResult);\nnotify(%s);\nOUT('R7', SVC.state.notifResult);\n"
                   % (q(EV_YOU), q(EV_CL), q(EV_USE), q(EV_CL),
                      q({"title": "Claude usage", "text_content": "usage unavailable"}),
                      q({"title": "WhatsApp", "text_content": "Claude: hi"}),
                      q({"title": "", "text_content": "Claude: from the body", "arrived_time": NOW})),
                   app=False, service=True, label="chatroute")
    res = [final(ev, "R%d" % i) for i in range(1, 8)]
    lst = chat_of(ev)
    rec = json.loads((final(ev, "STORE") or {}).get(KEY, "null") or "null")
    h.check("route: You -> 'chat you', Claude -> 'chat claude', 'Claude usage' gist -> usage 'ok', repeat -> dup",
            res[:4] == ["chat you", "chat claude", "ok", "dup"], q(res))
    h.check("route: unparsable 'Claude usage' and WhatsApp ignored; empty title + 'Claude:' body -> chat",
            res[4:] == ["not chat", "not chat", "chat claude"], q(res))
    h.check("route: thread = you/claude/claude, usage record stored as before (src notif)",
            [(m["who"], m["text"]) for m in lst] == [("you", "What's the weather?"), ("claude", "Sunny, 21 C."),
                                                     ("claude", "from the body")]
            and rec is not None and rec["p"]["today"]["tok"] == 199000000 and rec["p"]["src"] == "notif")
    h.check("route: state answered after the Claude message", (state_of(ev) or {}).get("phase") == "answered")
    rc, ev = h.run(cu, "delete MODS['modules/chatStore'];\nSVC.onCreate();\nnotify(%s);\nOUT('R', SVC.state.notifResult);\n"
                   "notify(%s);\nOUT('R2', SVC.state.notifResult);\n" % (q(EV_A), q(EV_YOU)),
                   app=False, service=True, label="chatnomod")
    h.check("route without chatStore: usage path still works, You ignored ('not claude')",
            final(ev, "R") == "ok" and final(ev, "R2") == "not claude" and CK not in (final(ev, "STORE") or {}))

    # 17b. defensive routing of Shortcuts "Show Notification" shapes (ANCS title may be the app name) + raw ring
    COMPACT = "Today -- | 7d 89% | 5h -- | resets Sun 16:59"
    shapes = [
        ("sender com.apple.shortcuts, title 'Show Notification', text 'You\\n..' -> you",
         {"sender": "com.apple.shortcuts", "title": "Show Notification", "text_content": "You\nWhat is 2+2?",
          "arrived_time": NOW - 50}, "chat you", ("you", "What is 2+2?")),
        ("title 'Show Notification', text 'Claude\\n..' -> claude",
         {"sender": "", "title": "Show Notification", "text_content": "Claude\nFour.", "arrived_time": NOW - 49},
         "chat claude", ("claude", "Four.")),
        ("title 'Shortcuts', text 'Claude Usage\\n<compact>' -> usage",
         {"title": "Shortcuts", "text_content": "Claude Usage\n" + COMPACT, "arrived_time": NOW - 48}, "ok", None),
        ("sender Shortcuts, title 'Claude Watch', 'You\\nhello' -> you",
         {"sender": "Shortcuts", "title": "Claude Watch", "text_content": "You\nhello", "arrived_time": NOW - 47},
         "chat you", ("you", "hello")),
        ("title 'Claude Watch' (not Shortcuts), 'You:' line alone -> you",
         {"sender": "other", "title": "Claude Watch", "text_content": "You:\nhow far is the moon",
          "arrived_time": NOW - 46}, "chat you", ("you", "how far is the moon")),
        ("title 'Claude Watch' (not Shortcuts), 'You can ..' -> claude (strict marker)",
         {"sender": "other", "title": "Claude Watch", "text_content": "You can try again.", "arrived_time": NOW - 45},
         "chat claude", ("claude", "You can try again.")),
        ("'Show Notification' repeated as first text line, then 'You: hi there'",
         {"title": "Show Notification", "text_content": "Show Notification\nYou: hi there", "arrived_time": NOW - 44},
         "chat you", ("you", "hi there")),
        ("empty title, sender Shortcuts, one line 'You what time is it'",
         {"sender": "Shortcuts", "title": "", "text_content": "You what time is it", "arrived_time": NOW - 43},
         "chat you", ("you", "what time is it")),
        ("'Show Notification' + 'Claude usage' + full gist -> usage",
         {"title": "Show Notification", "text_content": "Claude usage\n" + GIST, "arrived_time": NOW - 42}, "ok", None),
        ("Mail 'You have mail' -> not chat",
         {"sender": "com.apple.mobilemail", "title": "Mail", "text_content": "You have mail", "arrived_time": NOW - 41},
         "not chat", None),
        ("'Show Notification' + 'Claude usage' + error text -> not chat (usage line, unparsed)",
         {"title": "Show Notification", "text_content": "Claude usage\nPhone token error: x", "arrived_time": NOW - 40},
         "not chat", None),
    ]
    drv = "SVC.onCreate();\n"
    for i, (_, sev, _, _) in enumerate(shapes):
        drv += "notify(%s);\nOUT('R%d', SVC.state.notifResult);\n" % (q(sev), i)
    rc, ev = h.run(cu, drv, app=False, service=True, label="shapes")
    lst = chat_of(ev)
    want_chat = [c for _, _, _, c in shapes if c]
    for i, (name, _, want, _) in enumerate(shapes):
        h.check("shape: %s" % name, final(ev, "R%d" % i) == want, q(final(ev, "R%d" % i)))
    h.check("shapes: thread holds exactly the chat shapes, markers stripped",
            [(m["who"], m["text"]) for m in lst] == want_chat, q([(m["who"], m["text"]) for m in lst]))
    rawl = json.loads((final(ev, "STORE") or {}).get("claude.notif.raw", "null") or "null")
    h.check("raw ring claude.notif.raw: last 3 events {sender, title, text, arrived_time}, newest last",
            rawl == [{"sender": "", "title": "Show Notification", "text": "Claude usage\n" + GIST,
                      "arrived_time": NOW - 42},
                     {"sender": "com.apple.mobilemail", "title": "Mail", "text": "You have mail", "arrived_time": NOW - 41},
                     {"sender": "", "title": "Show Notification", "text": "Claude usage\nPhone token error: x",
                      "arrived_time": NOW - 40}], q(rawl))
    rc, ev = h.run(cu, "SVC.onCreate();\nnotify(%s);\nnotify('not json');\n"
                   % q({"title": "You", "text_content": "y" * 300, "arrived_time": NOW}),
                   app=False, service=True, label="rawcut")
    tags = [(t, v[0] if t == "SETITEM" else None) for t, v in ev]
    rawl = json.loads((final(ev, "STORE") or {}).get("claude.notif.raw", "null") or "null") or []
    h.check("raw ring: written BEFORE matching (raw setItem precedes the chat setItem), text cut to 120, sender ''",
            tags.index(("SETITEM", "claude.notif.raw")) < tags.index(("SETITEM", CK)) and len(rawl) == 2
            and rawl[0] == {"sender": "", "title": "You", "text": "y" * 120, "arrived_time": NOW}
            and rawl[1] == {"sender": "", "title": "", "text": "not json", "arrived_time": None}, q(rawl))
    rc, ev = h.run(cu, lifecycle + "runTimeouts();\nnotify(%s);\n" % q(EV_YOU), svc_mode="silent", label="rawpage")
    rawl = json.loads((final(ev, "STORE") or {}).get("claude.notif.raw", "null") or "null") or []
    h.check("raw ring from the main page's fallback listener too",
            len(rawl) == 1 and rawl[0]["title"] == " You " and rawl[0]["sender"] == "Shortcuts")

    # btlink with a fake require('bluetooth'): close/open recorded, getLinkState scripted
    FAKE_BT = r"""
var BT_LOG = [], BT_LINK = 1, BT_POWER = 1, BT_LIS = [], BT_FAIL = {}, BT_AUTOLINK = true, BT_STICKY = false;
MODS.bluetooth = {
  close: function () { BT_LOG.push('close'); OUT('BT', 'close'); if (BT_FAIL.close) { throw new Error('close'); }
                       BT_POWER = 0; if (!BT_STICKY) { BT_LINK = 0; } },
  open: function () { BT_LOG.push('open'); OUT('BT', 'open');
                      if (BT_FAIL.open) { BT_FAIL.open--; throw new Error('open'); }
                      BT_POWER = 1; if (BT_AUTOLINK) { BT_LINK = 1; } },
  getLinkState: function () { if (BT_FAIL.get) { throw new Error('get'); } return BT_LINK; },
  isPowerOn: function () { return BT_POWER; },
  onStatusChange: function (f) { BT_LIS.push(f); OUT('BTON', 1); },
  offStatusChange: function (f) { var i = BT_LIS.indexOf(f); OUT('BTOFF', i >= 0); if (i >= 0) { BT_LIS.splice(i, 1); } }
};
"""
    cyc_drv = "var B = MODS['modules/btlink'];\nvar RES = [];\nfunction cb(r) { RES.push(r); OUT('CB', r); }\n"
    rc, ev = h.run(cu, cyc_drv + "OUT('S0', B.getState());\nOUT('AV', B.available());\nB.cycle(cb);\n"
                   "OUT('BUSY', B.busy());\nrunTimeouts();\nOUT('LOG', BT_LOG);\nOUT('BUSY2', B.busy());\nrunTimeouts();\n"
                   "OUT('LOG2', BT_LOG);\nOUT('FLAG', STORE.btFlag);\n", app=False, extra=FAKE_BT, label="btok")
    s0 = final(ev, "S0") or {}
    cbs = [v for t, v in ev if t == "CB"]
    h.check("btlink getState: {ok, power, link 1, connected} from isPowerOn/getLinkState; available()",
            s0.get("ok") is True and s0.get("connected") is True and s0.get("link") == 1 and s0.get("power") is True
            and final(ev, "AV") is True, q(s0))
    h.check("btlink cycle: close -> link down -> open -> link up, cb once {ok:true}, busy only while running",
            final(ev, "LOG")[:2] == ["close", "open"] and len(cbs) == 1 and cbs[0]["ok"] is True
            and final(ev, "BUSY") is True and final(ev, "BUSY2") is False, q([final(ev, "LOG"), cbs]))
    h.check("btlink cycle: 1.5 s forced open() runs too (unconditional); no retry once isPowerOn(); btFlag 1",
            final(ev, "LOG") == ["close", "open", "open"] and final(ev, "LOG2") == ["close", "open", "open"]
            and final(ev, "FLAG") == 1, q(final(ev, "LOG2")))
    dg = json.loads((final(ev, "STORE") or {}).get("claude.chat.bt", "null") or "null") or {}
    h.check("btlink diag key claude.chat.bt: close ok, last open 'force' n 2, check n 1 power true, timestamps",
            dg.get("close") == {"t": NOW, "ok": 1, "err": None}
            and dg.get("open") == {"t": NOW, "ok": 1, "err": None, "why": "force", "n": 2}
            and dg.get("check") == {"t": NOW, "n": 1, "power": True} and dg.get("t") == NOW, q(dg))
    # power reads on and the link never drops, clock frozen: the cycle's callbacks stall; the forced open still runs
    rc, ev = h.run(cu, cyc_drv + "BT_STICKY = true;\nMODS.bluetooth.isPowerOn = function () { return 1; };\n"
                   "B.cycle(cb);\nB.cycle(cb);\nrunTimeouts();\nOUT('LOG', BT_LOG);\n"
                   "OUT('N', RES.length);\nNOW_MS += 4000;\nrunTimeouts();\nrunTimeouts();\nrunTimeouts();\n"
                   "OUT('LOG2', BT_LOG);\nOUT('BUSY', B.busy());\n", app=False, extra=FAKE_BT, label="btstall")
    cbs = [v for t, v in ev if t == "CB"]
    h.check("btlink stall: callbacks stalled -> forced open() on the first timer run (1.5 s)",
            final(ev, "LOG") == ["close", "open"] and final(ev, "N") == 1, q(final(ev, "LOG")))
    h.check("btlink busy: 2nd cycle during a running one -> {ok:false, err:'busy'}, radio untouched",
            cbs and cbs[0] == {"ok": False, "err": "busy"} and final(ev, "LOG")[:1] == ["close"])
    h.check("btlink fallback: cycle completes later without a second open(), busy cleared",
            final(ev, "LOG2") == ["close", "open"] and len(cbs) == 2 and cbs[1]["ok"] is True
            and final(ev, "BUSY") is False, q([final(ev, "LOG2"), cbs]))
    rc, ev = h.run(cu, cyc_drv + "BT_FAIL.open = 1;\nB.cycle(cb);\nrunTimeouts();\nOUT('LOG', BT_LOG);\n"
                   "OUT('P', BT_POWER);\n", app=False, extra=FAKE_BT, label="btopenfail")
    cbs = [v for t, v in ev if t == "CB"]
    h.check("btlink: open() throws once -> cb {ok:false, err:'open failed'}, fallback retries open, radio on",
            final(ev, "LOG") == ["close", "open", "open"] and final(ev, "P") == 1 and cbs
            and cbs[0]["ok"] is False and cbs[0]["err"] == "open failed", q([final(ev, "LOG"), cbs]))
    rc, ev = h.run(cu, cyc_drv + "BT_FAIL.close = true;\nB.cycle(cb);\nrunTimeouts();\nOUT('LOG', BT_LOG);\n",
                   app=False, extra=FAKE_BT, label="btclosefail")
    h.check("btlink: close() throws -> still open() (cycle + forced), no exception",
            rc == 0 and final(ev, "LOG") == ["close", "open", "open"], q(final(ev, "LOG")))
    rc, ev = h.run(cu, cyc_drv + "setTimeout = function () { throw new Error('no timers'); };\nB.cycle(cb);\n"
                   "OUT('LOG', BT_LOG);\n", app=False, extra=FAKE_BT, label="btnotimer")
    cbs = [v for t, v in ev if t == "CB"]
    h.check("btlink: setTimeout throwing -> open() (cycle + forced) called at once, cb ok",
            rc == 0 and final(ev, "LOG") == ["close", "open", "open"] and cbs and cbs[0]["ok"] is True,
            q(final(ev, "LOG")))
    # open() returns but does nothing (radio stays off): retries every 2 s while isPowerOn() is false
    deaf = ("var REAL_OPEN = MODS.bluetooth.open, DEAF = %d;\n"
            "MODS.bluetooth.open = function () { if (DEAF > 0) { DEAF--; BT_LOG.push('noop'); return; } REAL_OPEN(); };\n")
    rc, ev = h.run(cu, cyc_drv + deaf % 3 + "B.cycle(cb);\nrunTimeouts();\nOUT('L1', BT_LOG.slice(0));\nrunTimeouts();\n"
                   "OUT('L2', BT_LOG.slice(0));\nrunTimeouts();\nrunTimeouts();\nrunTimeouts();\nrunTimeouts();\n"
                   "OUT('L3', BT_LOG);\nOUT('P', BT_POWER);\n", app=False, extra=FAKE_BT, label="btretry")
    dg = json.loads((final(ev, "STORE") or {}).get("claude.chat.bt", "null") or "null") or {}
    h.check("btlink retry: open() ineffective twice + forced -> retry1 (noop), retry2 real -> radio on, then stop",
            final(ev, "L1") == ["close", "noop", "noop"] and final(ev, "L2") == ["close", "noop", "noop", "noop"]
            and final(ev, "L3") == ["close", "noop", "noop", "noop", "open"] and final(ev, "P") == 1,
            q([final(ev, "L1"), final(ev, "L2"), final(ev, "L3")]))
    h.check("btlink retry diag: open why 'retry2' n 4, check n 3 power true",
            (dg.get("open") or {}).get("why") == "retry2" and (dg.get("open") or {}).get("n") == 4
            and dg.get("check") == {"t": NOW, "n": 3, "power": True}, q(dg))
    rc, ev = h.run(cu, cyc_drv + deaf % 99 + "B.cycle(cb);\n" + "runTimeouts();\n" * 9 + "OUT('L', BT_LOG);\n",
                   app=False, extra=FAKE_BT, label="btretrycap")
    dg = json.loads((final(ev, "STORE") or {}).get("claude.chat.bt", "null") or "null") or {}
    h.check("btlink retry cap: radio never comes on -> cycle + forced + 3 retries = 5 open() calls, last check recorded",
            final(ev, "L") == ["close"] + ["noop"] * 5 and dg.get("check") == {"t": NOW, "n": 4, "power": False}
            and rc == 0, q([final(ev, "L"), dg.get("check")]))
    rc, ev = h.run(cu, cyc_drv + "BT_POWER = 0;\nOUT('E1', B.ensureOn('hide'));\nOUT('L1', BT_LOG.slice(0));\n"
                   "OUT('E2', B.ensureOn('exit'));\nOUT('L2', BT_LOG);\n", app=False, extra=FAKE_BT, label="btensure")
    dg = json.loads((final(ev, "STORE") or {}).get("claude.chat.bt", "null") or "null") or {}
    h.check("btlink ensureOn: radio off -> open() 'opened' (diag ensure + open why ensure-hide); on -> 'on', no call",
            final(ev, "E1") == "opened" and final(ev, "L1") == ["open"] and final(ev, "E2") == "on"
            and final(ev, "L2") == ["open"] and dg.get("ensure") == {"t": NOW, "why": "hide", "power": False, "did": 1}
            and (dg.get("open") or {}).get("why") == "ensure-hide", q([final(ev, "E1"), final(ev, "E2"), dg]))
    rc, ev = h.run(cu, cyc_drv + "OUT('E', B.ensureOn('hide'));\n", app=False, label="btensurenone")
    h.check("btlink ensureOn without require('bluetooth'): 'unknown', nothing written, no throw",
            final(ev, "E") == "unknown" and "claude.chat.bt" not in (final(ev, "STORE") or {}) and rc == 0)
    rc, ev = h.run(cu, "SVC.onCreate();\nBT_POWER = 0;\nSVC.onDestory();\nOUT('R', SVC.state.radio);\nOUT('L', BT_LOG);\n"
                   "BT_LOG = [];\nSVC.onDestory();\nOUT('R2', SVC.state.radio);\nOUT('L2', BT_LOG);\n",
                   app=False, service=True, extra=FAKE_BT, label="btsvc")
    h.check("service onDestory: radio off -> btlink.ensureOn('svc') opens it; radio on -> nothing",
            final(ev, "R") == "opened" and final(ev, "L") == ["open"] and final(ev, "R2") == "on"
            and final(ev, "L2") == [], q([final(ev, "R"), final(ev, "L")]))
    rc, ev = h.run(cu, cyc_drv + "var W = [];\nvar hd = B.watch(function (s) { W.push(s.connected); });\n"
                   "BT_LINK = 0; BT_LIS[0]({power: 1, link: 0});\nB.unwatch(hd);\nOUT('W', W);\nOUT('NL', BT_LIS.length);\n",
                   app=False, extra=FAKE_BT, label="btwatch")
    h.check("btlink watch/unwatch: onStatusChange -> fn(state), offStatusChange(same fn)",
            final(ev, "W") == [False] and final(ev, "NL") == 0 and final(ev, "BTOFF") is True)
    rc, ev = h.run(cu, cyc_drv + "OUT('S', B.getState());\nOUT('AV', B.available());\nB.cycle(cb);\nrunTimeouts();\n",
                   app=False, label="btnone")
    s0 = final(ev, "S") or {}
    cbs = [v for t, v in ev if t == "CB"]
    h.check("btlink without require('bluetooth'): getState ok false + error, available false, no throw",
            s0.get("ok") is False and "bluetooth" in str(s0.get("error")) and final(ev, "AV") is False and rc == 0)

    # pages/chat
    CH = "PAGES['pages/chat/chat']"
    thread = [{"t": NOW - 300, "who": "you", "text": "What is the capital of France?"},
              {"t": NOW - 290, "who": "claude", "text": "Paris is the capital of France. It is also its largest city."},
              {"t": NOW - 100, "who": "you", "text": "And of Spain?"},
              {"t": NOW - 90, "who": "claude", "text": "Madrid."}]
    chat_life = lifecycle + "P.onHide(); %s.onLoad({}); %s.onShow();\n" % (CH, CH)   # navigateTo hides main
    rc, ev = h.run(cu, chat_life + "%s.onLineTap({type: 'tap', target: {id: 'tap_7'}});\n"
                   "%s.onLineTap({type: 'tap', target: {id: 'tap_0'}});\n" % (CH, CH),
                   store={CK: q(thread)}, label="chatpage")
    sd = last_setdata(ev, "SETDATA_CHAT")
    def slots(sd):
        out = []
        for i in range(8):
            if sd.get("div_%d" % i, {}).get("visible"):
                out.append("--")
            elif sd.get("tgy_%d" % i, {}).get("visible"):
                out.append("Y:" + sd["tgy_%d" % i].get("value"))
            elif sd.get("tgc_%d" % i, {}).get("visible") and sd.get("spk_%d" % i, {}).get("visible"):
                out.append("C:" + sd["tgc_%d" % i].get("value"))
            elif sd.get("ln_%d" % i, {}).get("visible"):
                out.append(sd["ln_%d" % i].get("value"))
            else:
                out.append(None)
        return out
    lines = slots(sd)
    navs = [v for t, v in ev if t == "NAV"]
    h.check("chat page: 8 slots = divider / tag / wrapped text, newest at the bottom",
            lines == ["France. It is also its", "largest city.", "--", "Y:You", "And of Spain?", "--", "C:Claude",
                      "Madrid."], q(lines))
    h.check("chat page: text colours (you light grey, claude warm white), scroll thumb, empty hint hidden, "
            "link 'BT API unavailable' shown",
            sd["ln_4"].get("foreground") == 0xffdcdad6 and sd["ln_7"].get("foreground") == 0xfff0ede8
            and sd["scr_thumb"].get("visible") is True and sd["btn_up"].get("visible") is True
            and sd["btn_dn"].get("hide") is True and sd["lbl_phase"].get("value") == "Tap to ask"
            and sd["img_ring"].get("visible") is True and sd["img_ring_on"].get("hide") is True
            and sd["lbl_empty"].get("hide") is True and sd["lbl_link"].get("value") == "BT API unavailable"
            and sd["lbl_link"].get("visible") is True and sd["ov_bg"].get("hide") is True)
    h.check("chat page: tap line -> navigateTo chatDetail {index}; double tap within 800 ms ignored",
            navs == [{"url": "pages/chatDetail/chatDetail", "value": {"index": 3}}], q(navs))
    many = [{"t": NOW - 1000 + 10 * i, "who": "you" if i % 2 == 0 else "claude", "text": "msg %d" % i}
            for i in range(10)]
    rc, ev = h.run(cu, chat_life + "OUT('M', 1);\n%s.onUpTap({type: 'tap'});\nOUT('M2', 1);\n%s.onUpTap({type: 'tap'});\n"
                   "%s.onUpTap({type: 'tap'});\n%s.onUpTap({type: 'tap'});\n%s.onUpTap({type: 'tap'});\n"
                   "%s.onUpTap({type: 'tap'});\nOUT('M3', 1);\n%s.onDnTap({type: 'tap'});\n"
                   "OUT('OFF', %s.offset);\nsystemStorage.setItem(%s, %s);\nOUT('OFF2', %s.offset);\n"
                   % (CH, CH, CH, CH, CH, CH, CH, CH, q(CK), q(q(many + [{"t": NOW, "who": "claude", "text": "new"}])), CH),
                   store={CK: q(many)}, label="chatscroll")
    seg = lambda a, b: last_setdata([e for e in ev[[t for t, _ in ev].index(a):[t for t, _ in ev].index(b)]],
                                    "SETDATA_CHAT")
    s1 = last_setdata(ev[:[t for t, _ in ev].index("M")], "SETDATA_CHAT")
    s2 = seg("M", "M2")
    s3 = seg("M2", "M3")
    h.check("chat scroll: bottom shows msg 9 last, up shown, down hidden, thumb at the bottom",
            s1["ln_7"].get("value") == "msg 9" and s1["btn_up"].get("visible") and s1["btn_dn"].get("hide")
            and s1["scr_thumb"]["rect"]["y"] + s1["scr_thumb"]["rect"]["height"] == 46 + 240, q(s1.get("scr_thumb")))
    h.check("chat scroll: up 4 lines -> down shown; up past the top clamps (offset 21, first slot 'You' of msg 0)",
            s2["btn_dn"].get("visible") is True and s3["tgy_0"].get("value") == "You" and s3["ln_1"].get("value") == "msg 0"
            and s3["btn_up"].get("hide") is True and s3["scr_thumb"]["rect"]["y"] == 46, q([s3.get("tgy_0"), s3.get("ln_1")]))
    h.check("chat scroll: down 4 -> offset 17; a new message jumps back to the bottom (offset 0)",
            final(ev, "OFF") == 17 and final(ev, "OFF2") == 0, q([final(ev, "OFF"), final(ev, "OFF2")]))
    rc, ev = h.run(cu, chat_life, label="chatempty")
    sd = last_setdata(ev, "SETDATA_CHAT")
    h.check("chat page: empty thread -> 'No messages yet' / 'tap the mic and speak', lines hidden, mic shown",
            sd["lbl_empty"].get("value") == "No messages yet" and sd["lbl_empty2"].get("value") == "tap the mic and speak"
            and sd["ln_0"].get("hide") is True and sd["tgy_0"].get("hide") is True and sd["scr_thumb"].get("hide") is True
            and sd["btn_ask"].get("visible") is True and sd["img_ring"].get("visible") is True
            and sd["lbl_phase"].get("value") == "Tap to ask" and rc == 0)
    # ASK without the bluetooth module: message, nothing else
    rc, ev = h.run(cu, chat_life + "OUT('A', %s.onAskTap({type: 'tap'}));\n" % CH, label="chatasknone")
    sd = last_setdata(ev, "SETDATA_CHAT")
    h.check("chat ASK without require('bluetooth'): 'unavailable', 'BT API unavailable', no state write, no overlay",
            final(ev, "A") == "unavailable" and sd["lbl_link"].get("value") == "BT API unavailable"
            and SK not in (final(ev, "STORE") or {}) and sd["ov_bg"].get("hide") is True)
    rc, ev = h.run(cu, chat_life + "BT_FAIL.get = true;\nOUT('A', %s.onAskTap({type: 'tap'}));\n" % CH,
                   extra=FAKE_BT, label="chataskerr")
    h.check("chat ASK when getLinkState throws: 'unavailable', radio untouched",
            final(ev, "A") == "unavailable" and "BT" not in [t for t, _ in ev])
    # ASK with the fake module: reconnecting overlay, busy guard, listening 20 s, closed by a message / timeout
    rc, ev = h.run(cu, chat_life + "OUT('A1', %s.onAskTap({type: 'tap'}));\nOUT('ST1', JSON.parse(STORE[%s]));\n"
                   "OUT('M1', 1);\nNOW_MS += 1000;\nOUT('A2', %s.onAskTap({type: 'tap'}));\nrunTimeouts();\n"
                   "OUT('ST2', JSON.parse(STORE[%s]));\nOUT('M2', 1);\nNOW_MS += 21000;\n%s.tick();\nOUT('M3', 1);\n"
                   "%s.onHide();\nOUT('NBT', BT_LIS.length);\n"
                   % (CH, q(SK), CH, q(SK), CH, CH), extra=FAKE_BT, label="chatask")
    tags = [t for t, _ in ev]
    s1 = last_setdata(ev[:tags.index("M1")], "SETDATA_CHAT")
    s2 = last_setdata(ev[tags.index("M1"):tags.index("M2")], "SETDATA_CHAT")
    s3 = last_setdata(ev[tags.index("M2"):tags.index("M3")], "SETDATA_CHAT")
    st1 = final(ev, "ST1") or {}
    st2 = final(ev, "ST2") or {}
    h.check("chat ASK: 'cycling', state listening busy 1, close() called, overlay 'Reconnecting...'",
            final(ev, "A1") == "cycling" and st1.get("phase") == "listening" and st1.get("busy") == 1
            and s1["lbl_ov1"].get("value") == "Reconnecting..." and s1["lbl_phase"].get("value") == "reconnecting..."
            and s1["img_ring_on"].get("visible") is True and s1["img_ring"].get("hide") is True
            and "close" in [v for t, v in ev[:tags.index("M1")] if t == "BT"], q([st1, s1.get("lbl_ov1")]))
    h.check("chat ASK: 2nd tap while the cycle runs -> 'busy' (no 2nd close)",
            final(ev, "A2") == "busy" and [v for t, v in ev if t == "BT"].count("close") == 1)
    h.check("chat ASK: after the cycle busy 0, overlay 'Listening...' / 'speak now', link connected",
            st2.get("busy") == 0 and st2.get("t") == NOW + 1 and s2["lbl_ov1"].get("value") == "Listening..."
            and s2["lbl_ov2"].get("value") == "speak now" and s2["lbl_ov3"].get("value") == "link back: connected"
            and s2["lbl_link"].get("value") == "link: connected", q([st2, s2.get("lbl_ov1"), s2.get("lbl_link")]))
    h.check("chat ASK: overlay hidden 21 s after the cycle; onShow watch registered, onHide unregisters",
            s3["ov_bg"].get("hide") is True and s3["btn_ov"].get("hide") is True and final(ev, "NBT") == 0
            and "BTON" in tags and final(ev, "BTOFF") is True)
    rc, ev = h.run(cu, chat_life + "%s.onAskTap({type: 'tap'});\nrunTimeouts();\nrunTimeouts();\nOUT('M1', 1);\n"
                   "runTimeouts();\nCS0 = MODS['modules/chatStore'];\nCS0.handleAny(%s, MODS['modules/usageStore']);\n"
                   "OUT('M2', 1);\nCS0.handleAny(%s, MODS['modules/usageStore']);\nOUT('M3', 1);\n"
                   % (CH, q(EV_YOU), q(EV_CL)), svc_mode="silent", extra=FAKE_BT + "var CS0;\n", label="chatmsg")
    tags = [t for t, _ in ev]
    s1 = last_setdata(ev[:tags.index("M1")], "SETDATA_CHAT")
    s2 = last_setdata(ev[tags.index("M1"):tags.index("M2")], "SETDATA_CHAT")
    s3 = last_setdata(ev[tags.index("M2"):tags.index("M3")], "SETDATA_CHAT")
    h.check("chat: 'You' notification closes the overlay, shows the question, 'Claude is thinking...'",
            s1["ov_bg"].get("visible") is True and s2["ov_bg"].get("hide") is True
            and s2["tgy_0"].get("value") == "You" and s2["ln_1"].get("value") == "What's the weather?"
            and s2["lbl_phase"].get("value") == "Claude is thinking...", q([s2.get("ln_1"), s2.get("lbl_phase")]))
    h.check("chat: 'Claude' notification -> answer line, phase 'answered 00:36'",
            s3["tgc_3"].get("value") == "Claude" and s3["ln_4"].get("value") == "Sunny, 21 C."
            and s3["lbl_phase"].get("value") == "answered 00:36",
            q([s3.get("ln_4"), s3.get("lbl_phase")]))
    rc, ev = h.run(cu, chat_life + "%s.onAskTap({type: 'tap'});\nrunTimeouts();\nOUT('M', 1);\n"
                   "%s.onOverlayTap({type: 'tap'});\nOUT('ST', JSON.parse(STORE[%s]));\n%s.onBackTap({type: 'tap'});\n"
                   "%s.onPageTouch({swipe: 'right'});\n" % (CH, CH, q(SK), CH, CH), extra=FAKE_BT, label="chatclose")
    h.check("chat: overlay tap after the cycle -> phase idle; back button + swipe -> one navigateBack",
            (final(ev, "ST") or {}).get("phase") == "idle" and len([1 for t, _ in ev if t == "BACK"]) == 1)
    rc, ev = h.run(cu, chat_life + "runTimeouts();\nOUT('NL', NOTIFS.length);\nnotify(%s);\nOUT('PR', %s.notifResult);\n"
                   "%s.onHide();\nOUT('NL2', NOTIFS.length);\n" % (q(EV_CL), CH, CH), svc_mode="silent",
                   label="chatfallback")
    h.check("chat page fallback listener (no service): Claude notification stored, listener dropped on hide",
            final(ev, "PR") == "chat claude" and final(ev, "NL2") == 0
            and chat_of(ev) == [{"t": NOW - 10, "who": "claude", "text": "Sunny, 21 C."}], q(final(ev, "PR")))

    # chat page radio guard: onHide / onExit switch the radio back on when it reads off
    rc, ev = h.run(cu, chat_life + "BT_POWER = 0;\n%s.onHide();\nOUT('G1', %s.guardResult);\nOUT('L1', BT_LOG.slice(0));\n"
                   "BT_POWER = 0;\n%s.onExit();\nOUT('G2', %s.guardResult);\nOUT('L2', BT_LOG.slice(0));\n"
                   "%s.onHide();\nOUT('G3', %s.guardResult);\nOUT('L3', BT_LOG);\n" % (CH, CH, CH, CH, CH, CH),
                   extra=FAKE_BT, label="chatguard")
    h.check("chat page onHide/onExit with the radio off -> open() each time; radio on -> no call",
            final(ev, "G1") == "opened" and final(ev, "L1") == ["open"] and final(ev, "G2") == "opened"
            and final(ev, "L2") == ["open", "open"] and final(ev, "G3") == "on" and final(ev, "L3") == ["open", "open"],
            q([final(ev, "G1"), final(ev, "G2"), final(ev, "G3"), final(ev, "L3")]))
    rc, ev = h.run(cu, chat_life + "%s.onHide();\n%s.onExit();\nOUT('G', %s.guardResult);\n" % (CH, CH, CH),
                   label="chatguardnone")
    h.check("chat page guard without require('bluetooth'): 'unknown', no throw", final(ev, "G") == "unknown" and rc == 0)
    # debug footer: newest raw notification
    RAWK = "claude.notif.raw"
    rc, ev = h.run(cu, chat_life, label="chatdbgnone")
    sd = last_setdata(ev, "SETDATA_CHAT")
    h.check("chat debug footer: no raw notification -> 'last notif: none', line 2 hidden",
            sd.get("lbl_dbg1", {}).get("value") == "last notif: none" and sd.get("lbl_dbg2", {}).get("hide") is True)
    raw_seed = [{"sender": "x", "title": "old", "text": "old", "arrived_time": NOW - 99},
                {"sender": "com.apple.shortcuts", "title": "Show Notification",
                 "text": "Claude Usage\nToday -- | 7d 89% | 5h -- | resets Sun 16:59", "arrived_time": NOW - 5}]
    rc, ev = h.run(cu, chat_life + "runTimeouts();\nOUT('M', 1);\nnotify(%s);\n"
                   % q({"sender": "Shortcuts", "title": "Show Notification", "text_content": "You\nWhat is 2+2?",
                        "arrived_time": NOW}),
                   store={RAWK: q(raw_seed)}, svc_mode="silent", label="chatdbg")
    tags = [t for t, _ in ev]
    s1 = last_setdata(ev[:tags.index("M")], "SETDATA_CHAT")
    s2 = last_setdata(ev, "SETDATA_CHAT")
    h.check("chat debug footer: 'last: <title> | <sender>' / text head with ' / ' for newlines (38 chars)",
            s1.get("lbl_dbg1", {}).get("value") == "last: Show Notification | com.apple.shortcuts"[:38]
            and s1.get("lbl_dbg2", {}).get("value") == ("Claude Usage / " + COMPACT)[:38].rstrip(),
            q([s1.get("lbl_dbg1"), s1.get("lbl_dbg2")]))
    h.check("chat debug footer: a new notification (page listener) redraws it; 'You' line routed to the thread",
            s2.get("lbl_dbg1", {}).get("value") == "last: Show Notification | Shortcuts"
            and s2.get("lbl_dbg2", {}).get("value") == "You / What is 2+2?"
            and chat_of(ev) == [{"t": NOW, "who": "you", "text": "What is 2+2?"}], q([s2.get("lbl_dbg1"), chat_of(ev)]))

    # main CHAT entry
    rc, ev = h.run(cu, lifecycle + "P.onChatTap({type: 'tap'});\n", label="mainchat")
    sd = last_setdata(ev)
    h.check("main: chat bubble shown even in the empty state; tap -> navigateTo pages/chat/chat",
            sd.get("img_chat", {}).get("visible") is True and sd.get("btn_chat", {}).get("visible") is True
            and [v for t, v in ev if t == "NAV"] == [{"url": "pages/chat/chat"}])
    rc, ev = h.run(cu, lifecycle + "runTimeouts();\nnotify(%s);\nOUT('PR', P.notifResult);\nnotify(%s);\n"
                   "OUT('PR2', P.notifResult);\n" % (q(EV_YOU), q(EV_A)), svc_mode="silent", label="mainroute")
    h.check("main page fallback listener: You -> 'chat you', usage gist -> 'ok' (rendered: no week % -> '--', "
            "'updated just now')",
            final(ev, "PR") == "chat you" and final(ev, "PR2") == "ok"
            and last_setdata(ev).get("lbl_big", {}).get("value") == "--"
            and last_setdata(ev).get("lbl_footer", {}).get("value") == "updated just now",
            q(last_setdata(ev).get("lbl_footer")))

    # pages/chatDetail
    CD = "PAGES['pages/chatDetail/chatDetail']"
    words = " ".join("word%02d" % i for i in range(60))
    rc, ev = h.run(cu, lifecycle + "%s.onLoad({index: 1});\nOUT('M', 1);\n%s.onDnTap({type: 'tap'});\nOUT('M2', 1);\n"
                   "%s.onDnTap({type: 'tap'});\n%s.onDnTap({type: 'tap'});\nOUT('M3', 1);\n"
                   "%s.onUpTap({type: 'tap'});\n%s.onUpTap({type: 'tap'});\n%s.onUpTap({type: 'tap'});\n"
                   % (CD, CD, CD, CD, CD, CD, CD),
                   store={CK: q([thread[0], {"t": NOW - 60, "who": "claude", "text": words}])}, label="chatd")
    tags = [t for t, _ in ev]
    s1 = last_setdata(ev[:tags.index("M")], "SETDATA_CHATD")
    s2 = last_setdata(ev[tags.index("M"):tags.index("M2")], "SETDATA_CHATD")
    s2b = last_setdata(ev[tags.index("M2"):tags.index("M3")], "SETDATA_CHATD")
    s3 = last_setdata(ev, "SETDATA_CHATD")
    h.check("chatDetail: header spark + 'Claude', time '00:36', 8 lines of 20, up hidden, thumb at the top",
            s1["lbl_title"].get("value") == "Claude" and s1["img_spark"].get("visible") is True
            and s1["lbl_you"].get("hide") is True and s1["lbl_time"].get("value") == "00:36"
            and s1["ln_0"].get("value") == "word00 word01 word02" and s1["ln_7"].get("value") == "word21 word22 word23"
            and s1["btn_up"].get("hide") is True and s1["btn_dn"].get("visible") is True
            and s1["scr_thumb"]["rect"]["y"] == 125,
            q([s1.get("lbl_title"), s1.get("ln_0"), s1.get("scr_thumb")]))
    h.check("chatDetail: down 6 lines; down past the end clamps (line 13 first, down hidden); up -> back to the top",
            s2["ln_0"].get("value") == "word18 word19 word20" and s2["btn_up"].get("visible") is True
            and s2b["ln_0"].get("value") == "word36 word37 word38" and s2b["ln_7"].get("value") == "word57 word58 word59"
            and s2b["btn_dn"].get("hide") is True
            and s2b["scr_thumb"]["rect"]["y"] + s2b["scr_thumb"]["rect"]["height"] == 125 + 295
            and s3["ln_0"].get("value") == "word00 word01 word02", q([s2.get("ln_0"), s2b.get("ln_0"), s3.get("ln_0")]))
    rc, ev = h.run(cu, "var D = %s;\nOUT('IDX', [D.pickIndex({index: 2}), D.pickIndex({value: {index: 1}}), "
                   "D.pickIndex('3'), D.pickIndex(0), D.pickIndex({}, {selMsg: 4}), D.pickIndex(null), "
                   "D.pickIndex('x', null)]);\n" % CD, label="chatdidx")
    h.check("chatDetail pickIndex: o.index / o.value.index / string / number / app selMsg / newest (-1)",
            final(ev, "IDX") == [2, 1, 3, 0, 4, -1, -1], q(final(ev, "IDX")))
    rc, ev = h.run(cu, lifecycle + "%s.onLoad({index: 9});\n" % CD, store={CK: q(thread)}, label="chatdlast")
    sd = last_setdata(ev, "SETDATA_CHATD")
    h.check("chatDetail: out-of-range index -> newest message ('Madrid.'), no pos line",
            sd["ln_0"].get("value") == "Madrid." and sd["ln_1"].get("hide") is True and sd["scr_thumb"].get("hide") is True)
    rc, ev = h.run(cu, lifecycle + "%s.onLoad({index: 0});\n" % CD, label="chatdnone")
    sd = last_setdata(ev, "SETDATA_CHATD")
    h.check("chatDetail: empty thread -> 'no message'", sd["lbl_empty"].get("value") == "no message" and rc == 0)

    # 11. hello_js
    rc, ev = h.run(os.path.join(SAMPLES, "hello_js"), "A.onLaunch({}); P.onLoad({}); P.onShow(); P.onExit();\n",
                   label="hello")
    h.check("hello_js: App page 'pages/main/main', setData lbl_42 = '42'",
            final(ev, "APP") == "pages/main/main" and last_setdata(ev).get("lbl_42", {}).get("value") == "42"
            and rc == 0)

    print("HARNESS %s (%d failed)" % ("PASS" if not h.fails else "FAIL", h.fails))
    return 1 if h.fails else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
