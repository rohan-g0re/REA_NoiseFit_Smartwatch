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
  touch: { PageTouchInit: function () {}, PageTouchUninit: function () {}, PageTouchEvent: function () {} },
  transitions: { applist2App: function () {}, appOrPageEnterAnim: function () {} }
};
function require(n) { if (!MODS.hasOwnProperty(n)) { throw new Error('no module ' + n); } return MODS[n]; }
function App(o) { A = o; OUT('APP', o.page); }
function Page(o) { P = o; o.setData = function (d) { OUT('SETDATA', d); }; }
var pm = { getPageObject: function () { return P; }, getPageName: function () { return 'pages/main/main'; } };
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


class Harness(object):
    def __init__(self, jbin, verbose=False):
        self.gen = os.path.join(jbin, "jerry-snapshot")
        self.run_bin = os.path.join(jbin, "jerry")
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

    def run(self, app_dir, driver, store=None, now=NOW, label="x", svc_mode="none", service=False, app=True):
        pre = self.js("pre_" + label, PRELUDE % {"now_ms": now * 1000, "store": json.dumps(store or {}),
                                                 "svc_mode": svc_mode})
        drv = self.js("drv_" + label, driver + "\nOUT('STORE', STORE);\n")
        snaps = [pre]
        mod = os.path.join(app_dir, "modules", "usageStore.js")
        if os.path.exists(mod):
            snaps += [self.snap(mod), self.js("glue_mod", "MODS['modules/usageStore'] = module.exports;\n"
                                                          "module = { exports: {} };\n")]
        if service:
            snaps += [self.snap(os.path.join(app_dir, "service", "usageService.js")),
                      self.js("glue_svc", "SVC = module.exports;\nmodule = { exports: {} };\n")]
        if app:
            snaps += [self.snap(os.path.join(app_dir, "app.js")),
                      self.snap(os.path.join(app_dir, "pages", "main", "main.js"))]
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


def last_setdata(ev):
    """Merge of every setData call, later calls win per widget."""
    m = {}
    for tag, v in ev:
        if tag == "SETDATA":
            for k, props in v.items():
                m.setdefault(k, {}).update(props)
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


def main(argv):
    jbin = DEFAULT_BIN
    if "--jerry-bin" in argv:
        jbin = argv[argv.index("--jerry-bin") + 1]
    if not os.path.exists(os.path.join(jbin, "jerry")):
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
    h.check("empty: 'Waiting for PC' shown", sd.get("lbl_wait", {}).get("value") == "Waiting for PC"
            and sd["lbl_wait"].get("visible") is True)
    h.check("empty: data widgets hidden", all(sd.get(i, {}).get("hide") for i in ("lbl_big", "bar_6", "tile_1")))
    h.check("empty: 60 s ticker started in onShow", final(ev, "SETINTERVAL") == 60000)
    h.check("empty: nothing written to storage", final(ev, "STORE") == {} and rc == 0)

    # 2. deliver intent 30001 -> persisted verbatim, screen redrawn through pm.getPageObject().refresh()
    rc, ev = h.run(cu, lifecycle + "deliver(%s);\nP.onHide(); A.onExit({});\n" % q(wire(PAYLOAD)), label="msg")
    st = final(ev, "STORE") or {}
    rec = json.loads(st.get(KEY, "null") or "null")
    h.check("msg: storage key claude.usage.last = {rx, p: payload + src:'push'}",
            rec is not None and rec.get("p") == dict(PAYLOAD, src="push") and rec.get("rx") == NOW)
    sd = last_setdata(ev)
    want = {"lbl_big": "154M", "lbl_caption": "tokens today", "lbl_t1_value": "1", "lbl_t2_value": "1.3B",
            "lbl_t3_label": "MONTH", "lbl_t3_value": "4.4B", "lbl_footer": "updated 2m ago - fable-5.1",
            "lbl_d6": "S", "lbl_d0": "M"}
    got = dict((k, sd.get(k, {}).get("value")) for k in want)
    h.check("msg: texts after delivery", got == want, "" if got == want else q(got))
    h.check("msg: wait labels hidden, live dot visible", sd["lbl_wait"].get("hide") and sd["dot_live"].get("visible"))
    bars = [sd["bar_%d" % i]["rect"]["height"] for i in range(7)]
    h.check("msg: bar heights (70 * day / max, min 2)", bars == [2, 2, 63, 70, 2, 5, 19], q(bars))
    h.check("msg: bar_3 rect", sd["bar_3"]["rect"] == {"x": 187, "y": 340, "width": 36, "height": 70})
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
              "message": {"intent": 30001, "data": {"ok": 1, "v": 1, "ts": PAYLOAD["ts"], "rx": NOW, "shown": "154M",
                                                    "page": "pages/main/main"}, "taskId": 7}}
    h.check("reply: one sendMsg to local.control {ok,v,ts,rx,shown:'154M',page}, taskId 7",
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
            len(rs) == 1 and rs[0]["message"]["data"]["shown"] == "154M")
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
                and sd["lbl_big"].get("value") == up.cu.human(p_real["today"]["tok"])
                and sd["lbl_t2_value"].get("value") == up.cu.human(p_real["week"]["tok"]),
                "today %s" % up.cu.human(p_real["today"]["tok"]))

    # 3. relaunch from storage only (no message) -> same screen
    rc, ev = h.run(cu, lifecycle, store=good_store, now=NOW + 47 * 60, label="relaunch")
    sd = last_setdata(ev)
    h.check("relaunch(+47m): renders stored 154M, amber late footer",
            sd["lbl_big"].get("value") == "154M" and sd["lbl_footer"].get("value") == "updated 49m ago - fable-5.1"
            and sd["lbl_footer"].get("foreground") == 0xffe0a040 and sd["dot_live"].get("hide") is True)
    h.check("relaunch: no storage write", not [1 for t, _ in ev if t == "SETITEM"])
    rc, ev = h.run(cu, lifecycle + "TIMERS_FIRED = 1; NOW_MS += 3600000; tick();\n", store=good_store,
                   label="tick")
    sd = last_setdata(ev)
    h.check("ticker: +1h -> footer updates to 1h ago", sd["lbl_footer"].get("value") == "updated 1h ago - fable-5.1")

    # 4. design-doc fixtures (docs/claude-app-design.md 6)
    def screen(p, now=NOW, label="f"):
        return last_setdata(h.run(cu, lifecycle, store=stored(p), now=now, label=label)[1])
    sd = screen(PAYLOAD, now=PAYLOAD["ts"] + 5 * 3600, label="stale")
    h.check("stale(5h): 'PC offline - 5h ago', numbers dimmed",
            sd["lbl_footer"].get("value") == "PC offline - 5h ago" and sd["lbl_big"].get("foreground") == 0xff9a9a9a)
    sd = screen(PAYLOAD, now=PAYLOAD["ts"] + 3 * 86400, label="days")
    h.check("stale(3d): '3d ago'", sd["lbl_footer"].get("value") == "PC offline - 3d ago")
    p = dict(PAYLOAD, day=DAY - 1)
    sd = screen(p, label="newday")
    h.check("new day: big '--', caption 'no data today - last 154M'",
            sd["lbl_big"].get("value") == "--" and sd["lbl_caption"].get("value") == "no data today - last 154M")
    p = dict(PAYLOAD, month={"tok": 12345678901})
    h.check("huge month.tok -> 12.3B", screen(p, label="huge")["lbl_t3_value"].get("value") == "12.3B")
    p = dict(PAYLOAD, v=2, extra={"x": 1})
    h.check("v=2 + unknown keys: renders, 'update app' hint",
            screen(p, label="v2")["lbl_caption"].get("value") == "tokens today - update app")
    p = json.loads(q(PAYLOAD)); p["today"]["cost_cents"] = 294
    sd = screen(p, label="cost")
    h.check("cost_cents=294 -> tile 3 'COST' '$2.94'",
            sd["lbl_t3_label"].get("value") == "COST" and sd["lbl_t3_value"].get("value") == "$2.94")
    p = json.loads(q(PAYLOAD)); del p["week"]["days"]; del p["model"]; del p["today"]["sess"]
    sd = screen(p, label="missing")
    h.check("missing days/model/sess: bars hidden, '--' sess, footer w/o model",
            sd["bar_0"].get("hide") and sd["lbl_t1_value"].get("value") == "--"
            and sd["lbl_footer"].get("value") == "updated 2m ago")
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
    i_big = [i for i, (t, v) in enumerate(ev) if t == "SETDATA" and v.get("lbl_big", {}).get("value") == "154M"]
    h.check("app+svc: service-received push redraws page via onChange (154M)",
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
    h.check("fallback: serviceStart fail -> app subscribes, page reply 154M",
            final(ev, "SUBSCRIBE") == "com.claude.usage" and len(rs) == 1
            and rs[0]["message"]["data"]["shown"] == "154M" and rs[0]["message"]["data"]["page"] == "pages/main/main"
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
    h.check("notif page fallback: no service listener -> page registers after 1.5 s, renders 199M",
            final(ev, "NL0") == 0 and final(ev, "NL") == 1 and final(ev, "PR") == "ok"
            and sd.get("lbl_big", {}).get("value") == "199M" and sd.get("lbl_t2_value", {}).get("value") == "1.3B")
    h.check("notif page fallback: onHide offNotification(same object), later events not received",
            final(ev, "NL2") == 0 and final(ev, "OFFNOTIF") is True and "NONOTIF" in tags[tags.index("MARK"):])
    rc, ev = h.run(cu, lifecycle + "MODS['system.notification'].onNotification = function () { throw new Error('x'); };"
                   "\nrunTimeouts();\nP.onHide(); P.onExit();\n", svc_mode="silent", label="npagethrow")
    h.check("notif page fallback: onNotification throwing -> no exception", rc == 0)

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
