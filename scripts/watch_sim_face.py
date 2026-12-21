#!/usr/bin/env python3
"""watch_sim face: render a watch face (.dial) by running its own compiled JS in the host jerry.

Called by `python -I scripts/watch_sim.py face ...` (see docs/watch-sim.md, "Watch faces").

What happens [research C, docs/dfuture-dial-format.md]:
  * the .dial (CR container) is unpacked; app.json picks the script and panel: jsonVersion "1" ->
    modules/main.js + panels/main, no jsonVersion -> modules/<id after the 2nd dot>.js + panels/<same>;
    --aod -> app.json offScreenDial[0] (modules/mainoff.js + panels/mainoff);
  * the face snapshot and the real /system/lib/js libs it require()s (timeFormat, sensorControl, ...) run in
    tools/jerry-win/bin/jerry.exe after the simulator prelude (scripts/watch_sim/runtime/*.js, face.js);
  * the driver calls exports.onLoad({page, uri}), applies the returned items, calls onShow/onReady, then for every
    requested time sets the clock, applies --data and fires the emqDialTime tick the face redraws on;
  * each frame's widget overrides are drawn by screen_render (analog QCCLOCK hands from the ms the face sets).
Time: the host jerry's Date is UTC, so --time/--date are taken as the watch's wall clock directly.
"""
import calendar
import datetime as dt
import json
import os
import re
import shutil
import time

import watch_sim as WS
import screen_render as SR

# defaults so every complication shows something; 'locked' = systemStorage screen.isScreenLocked, which the stock
# faces require to be truthy before they show steps/kcal (they draw '--' otherwise) [C bolt01 returnstepsItem]
DEFAULT_DATA = {"battery": 76, "steps": 6420, "kcal": 248, "hr": 72, "distance": 4.35, "wear": 1, "locked": 1,
                "stand": 6, "pressure": 35, "unit": 0}
ALIAS = {"bat": "battery", "batt": "battery", "step": "steps", "cal": "kcal", "calorie": "kcal", "calories": "kcal",
         "heart": "hr", "bpm": "hr", "dist": "distance", "km": "distance", "stress": "pressure", "h12": "timeformat"}


def parse_value(v):
    v = v.strip()
    try:
        return json.loads(v)
    except ValueError:
        return v


def parse_data(items):
    out = {}
    for it in items or []:
        for part in re.split(r",(?![^{\[]*[}\]])", it):
            if not part.strip():
                continue
            if "=" not in part:
                raise WS.SimError("--data wants key=value[,key=value], got %r" % part)
            k, v = part.split("=", 1)
            k = ALIAS.get(k.strip().lower(), k.strip())
            v = parse_value(v)
            if k == "timeformat" and v in (1, True, "1", "12"):
                v = 12
            elif k == "timeformat" and v in (0, False, "0", "24"):
                v = 24
            out[k] = v
    return out


def parse_hms(s):
    m = re.match(r"^\s*(\d{1,2}):(\d{2})(?::(\d{2}))?\s*$", s or "")
    if not m:
        raise WS.SimError("time wants HH:MM[:SS], got %r" % s)
    return int(m.group(1)) % 24, int(m.group(2)), int(m.group(3) or 0)


def times_for(a):
    """-> [(h, m, s)] from --time and --timelapse"""
    start = parse_hms(a.time or "10:09:30")
    if not a.timelapse:
        return [start]
    tl = a.timelapse.strip()
    if re.match(r"^\d+$", tl):
        n = max(1, int(tl))
        base = start[0] * 3600 + start[1] * 60 + start[2]
        step = 86400 // n
        return [((base + i * step) // 3600 % 24, (base + i * step) // 60 % 60, (base + i * step) % 60) for i in range(n)]
    return [parse_hms(x) for x in tl.split(",") if x.strip()]


def face_files(work, src):
    """.dial file or unpacked dial dir -> (dial_dir with plain files, container path or None)"""
    if os.path.isfile(src):
        with open(src, "rb") as f:
            if f.read(4) != SR.CR1:
                raise WS.SimError("%s: not a CR container (.dial)" % src)
        import prc_tool
        d = os.path.join(work, "_dial")
        shutil.rmtree(d, ignore_errors=True)
        prc_tool.unpack(src, d)
        return d, src
    if os.path.isdir(src):
        return src, None
    raise WS.SimError("%s: no such .dial or directory" % src)


def pick_script(dial_dir, app_json, aod, panel_override):
    did = app_json.get("id", "")
    if aod:
        off = app_json.get("offScreenDial") or []
        if not off:
            raise WS.SimError("%s has no always-on face (no offScreenDial in app.json)" % (did or dial_dir))
        js = off[0].get("jsPath", "modules/mainoff.js")
        xml = off[0].get("xmlPath", "panels/mainoff")
        chan = 1                                                   # AOD listens on emqDialTime channel 1 [C]
    elif str(app_json.get("jsonVersion", "")) == "1":
        js, xml, chan = "modules/main.js", "panels/main", 0
    else:
        short = did.split(".", 2)[2] if did.count(".") >= 2 else did
        js, xml, chan = "modules/%s.js" % short, "panels/%s" % short, 0
    if panel_override:
        xml = panel_override if "/" in panel_override else "panels/" + panel_override
    mod = js[:-3] if js.endswith(".js") else js
    if not os.path.isfile(os.path.join(dial_dir, mod + ".js")):
        raise WS.SimError("face script %s.js missing in %s" % (mod, dial_dir))
    return mod, xml.replace(".pld", ""), chan


def face_plan(work, dial_dir, mod):
    """-> [(name, kind, path)]: the real SDK libs the face needs (dependency order), then the face module."""
    want = set(x for x in WS.SDK_LIBS if x not in ("systemStorage", "mvvm", "jTest", "assert"))
    order, seen = [], set()

    def visit(name, path):
        for x in sorted(WS.snap_strings(path)):
            lib = (x[:-3] if x.endswith(".js") else x).replace("/system/lib/js/", "")
            if lib in want and lib not in seen:
                lp = WS.sdk_lib(lib, work)
                seen.add(lib)
                if lp:
                    visit(lib, lp)
                    order.append((lib, "lib", lp))
    p = os.path.join(dial_dir, mod + ".js")
    visit(mod, p)
    return order + [(mod, "module", p)]


def cmd_face(a):
    src = os.path.abspath(a.dial)
    multi = bool(a.timelapse)
    if a.output and not multi and a.output.lower().endswith(".png"):
        out_png, out = os.path.abspath(a.output), os.path.dirname(os.path.abspath(a.output))
    else:
        out = os.path.abspath(a.output or os.path.join(os.getcwd(), "sim_face"))
        out_png = None
    os.makedirs(out, exist_ok=True)
    work = os.path.join(out, "_work")
    os.makedirs(work, exist_ok=True)
    dial_dir, container = face_files(work, src)
    app_json = {}
    for cand in (os.path.join(dial_dir, "app.json"),):
        if os.path.isfile(cand):
            with open(cand, encoding="utf-8") as f:
                app_json = json.load(f)
    did = app_json.get("id") or os.path.splitext(os.path.basename(src))[0]
    mod, panel, chan = pick_script(dial_dir, app_json, a.aod, a.panel)

    primary, lay = WS.load_layouts(container or dial_dir)
    if panel not in lay:
        raise WS.SimError("no layout %s in %s (have: %s)" % (panel, a.dial, ", ".join(sorted(lay))))
    layouts = {panel: WS.norm_tree(lay[panel].tree)}

    date = dt.date.today() if not a.date else dt.date.fromisoformat(a.date)
    times = times_for(a)
    data = dict(DEFAULT_DATA)
    data.update(parse_data(a.data))
    stamp = lambda hms: calendar.timegm((date.year, date.month, date.day, hms[0], hms[1], hms[2])) * 1000
    steps = [{"cmd": "at", "ms": stamp(t), "label": "%02d:%02d:%02d" % t} for t in times]
    now0 = stamp(times[0]) - 1000

    jerry = WS.find_jerry("jerry", getattr(a, "jerry_bin", None))
    gen = WS.find_jerry("jerry-snapshot", getattr(a, "jerry_bin", None))
    events, notes_run = [], []
    t0 = time.time()
    if jerry and gen:
        plan = face_plan(work, dial_dir, mod)
        guess = set()
        for _n, _k, sp in plan:
            guess |= {x for x in WS.snap_strings(sp) if re.match(r"^[A-Za-z_][A-Za-z0-9_]{2,40}$", x)}
        cfg = {"resStrings": WS.res_strings(primary), "appId": did, "now": now0,
               "storage": {}, "settleMs": 100, "launch": False, "traceSnapshots": False,
               "faceData": data, "native": {}, "btUpMs": 3000, "btDownMs": 300,
               "guessNames": sorted(guess - WS.NOT_GUESS)}
        spec = {"module": mod, "layout": panel, "uri": "%s.dial" % did, "dialId": did,
                "jsonVersion": app_json.get("jsonVersion"), "hub": "emqDialTime", "channel": chan, "steps": steps}
        print("face %s: %s + %s, libs: %s" % (did, mod, panel, ", ".join(n for n, k, _ in plan if k == "lib") or "-"))
        r = WS.run_jerry_snapshots(work, cfg, layouts, WS.load_api(), plan, [], dict(os.environ), jerry, gen,
                                   timeout=a.timeout, main_call="__sim.faceMain(%s);\n" % json.dumps(spec))
        events, stray = WS.parse_output(r.stdout)
        logl = [WS.fmt_event(e) for e in events if e.get("k") not in ("frame", "start", "end")]
        logl += ["[host stdout] " + s for s in stray]
        if r.stderr.strip():
            logl += ["[host stderr] " + s for s in r.stderr.splitlines()]
        if r.returncode not in (0, None) and not any(e.get("k") == "end" for e in events):
            logl.append("[host exit %s]" % r.returncode)
            notes_run.append("jerry exit %s (%s)" % (r.returncode, "out of memory" if r.returncode == 10 else
                                                       "see sim.log"))
        with open(os.path.join(out, "events.jsonl"), "w", encoding="utf-8") as f:
            for e in events:
                f.write(json.dumps(e, ensure_ascii=False) + "\n")
        with open(os.path.join(out, "sim.log"), "w", encoding="utf-8") as f:
            f.write("\n".join(logl) + "\n")
    else:
        notes_run.append("no jerry/jerry-snapshot in %s: layout drawn with the clock only (face JS not run)"
                         % ", ".join(WS.JERRY_DIRS))
    frames = {e["i"]: e for e in events if e.get("k") == "frame"}
    errors = [e for e in events if e.get("k") in ("error", "fatal")]
    print("face: %d frame(s), %d events, %d errors, %.1fs" % (len(times), len(events), len(errors), time.time() - t0))
    for e in errors[:8]:
        print("error: %s: %s" % (e.get("where"), (e.get("error") or "").splitlines()[0] if e.get("error") else ""))
    for n in notes_run:
        print("note: " + n)

    extra = SR.parse_data_args(a.set or [], [])
    fr_r = WS.FrameRenderer(primary, lay, scale=a.scale)
    sheet = []
    for i, t in enumerate(times):
        ov = dict((frames.get(i) or {}).get("ov") or {})
        for wid, props in extra.items():
            ov[wid] = dict(ov.get(wid, {}), **props)
        img, notes = fr_r.render(panel, ov, clock=t, boxes=a.boxes)
        pth = out_png if (out_png and not multi) else os.path.join(out, "face_%02d.png" % i)
        img.save(pth)
        lab = "%02d:%02d:%02d" % t
        sheet.append((img, "%s%s" % (lab, " AOD" if a.aod else ""), did.split(".")[-1], None))
        print("frame %02d %s -> %s%s" % (i, lab, pth, ("  [" + "; ".join(notes) + "]") if notes else ""))
    if multi:
        WS.contact_sheet(sheet, os.path.join(out, "contact.png"), cols=min(4, len(sheet)))
        print("out: %s (face_NN.png, contact.png, sim.log, events.jsonl)" % out)
    return 0 if not errors else 3
