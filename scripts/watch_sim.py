#!/usr/bin/env python3
"""Local simulator for the watch's (DFUTURE / RT-Thread PersimWear) JS apps and watch faces: run, tap, swipe, and get
every screen as a PNG.  No watch, no Bluetooth, no photos.  Doc: docs/watch-sim.md.

    python -I scripts/watch_sim.py run APP_DIR|APP.prc [--steps "show; tap btn_week; tap Wed; back; back"] [-o DIR]
                                   [--inject usage=photo|FILE] [--inject KEY=FILE|JSON] [--storage FILE]
                                   [--now ISO|EPOCH] [--tz ZONE] [--settle MS] [--engine node|jerry]
                                   [--compile-check] [--no-render] [--scale S] [--real-libs all|touch,...]
    python -I scripts/watch_sim.py face DIAL [--time HH:MM[:SS]] [--date YYYY-MM-DD] [--data steps=..,hr=..,battery=..]
                                   [--aod] [--timelapse 08:00,12:30,23:59 | --timelapse 6] [-o DIR]
    python -I scripts/watch_sim.py lint APP_DIR          ES5.1 syntax/API check of an app's sources
    python -I scripts/watch_sim.py --selftest

`run` executes the app's JS SOURCE (pages/*/*.js, app.js, modules/, service/) in Node inside an ES5 runtime mock of
PersimWear (scripts/watch_sim/runtime/*.js: App/Page/setData, page stack, lifecycle, pm.*, app.*, systemStorage,
timers on a virtual clock, require() of app modules and of mocked system modules, mobileConnection, notifications,
bluetooth), then renders each step's widget state with scripts/screen_render.py.  A compiled app (app.prc, or a
directory of JerryScript snapshots) runs in tools/jerry-win/bin/jerry.exe with the same runtime as a prelude.
`face` runs a .dial's own compiled face script in jerry (scripts/watch_sim_face.py).

Steps (separated by ';' or newlines; --steps @FILE reads them from a file, '#' = comment):
    show                       just take a frame
    tap TARGET                 TARGET = widget id (btn_week), words (chatBtn ~ btn_chat), handler (onChatTap / chat),
                               visible text (CHAT, 'Wed 28'), or x,y.  Hit test = topmost visible widget with bindtap.
    longpress TARGET [MS]      touch held MS (default 1000) on the page's bindtouch widget
    swipe left|right|up|down [X,Y]
    back                       swipe right (the back gesture);  key = physical button (leaves the app [I])
    wait 1500ms|20s|5m|1h      advance the virtual clock, running timers
    time ISO|HH:MM             jump the clock (forward runs timers)
    msg JSON|@FILE             app message (PC/phone push) to the app's reciver; a bare payload is wrapped as
                               {"intent":30001,"data":payload,"taskId":-1}
    notify TITLE | TEXT        phone notification (ANCS mirror) to every onNotification listener ('\\n' = newline)
    storage KEY=VALUE          external systemStorage write (fires onChange); storage -KEY removes
    bt off|on|down|up          Bluetooth: radio off / on+linked / link down / link up
    eval JS                    run JS (args page, app) and log the result
    crown N                    rotary crown: N detents to the onEncoderChanged listeners
    fire MOD.onX [KEY] [JSON]  event to callbacks registered with a stubbed native (system.battery.onLevelChange
                               {"level":15}; service.health.subscribeValueChange target.steps {"changevalue":9000})
    native MOD.fn[:KEY]=JSON   what a stubbed native getter returns from now on
    dcm POOL/KEY=JSON          a native writer sets a system.dcm item (dcm sports/sports.consumption=88)
    launch | exit | key        start the app again / app.exit / physical key
Output (-o DIR): step_NN.png per step, contact.png (all frames, tap/swipe marks, captions), sim.log (native calls,
console, lifecycle, errors), events.jsonl (raw), storage_out.json (final systemStorage, reusable with --storage).
"""
import argparse
import datetime as dt
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
SIM = os.path.join(HERE, "watch_sim")
sys.path.insert(0, HERE)
import screen_render as SR  # noqa: E402


def _merge_pld_kinds():
    """scripts/watch_sim/pld_kinds.json -> pld_tool.KINDS (widget types the stock Sport app uses; see its _doc)"""
    import pld_tool
    p = os.path.join(SIM, "pld_kinds.json")
    if not os.path.isfile(p):
        return
    with open(p, encoding="utf-8") as f:
        extra = json.load(f)
    for t, props in extra.items():
        if t.startswith("_"):
            continue
        pld_tool.KINDS.setdefault(int(t, 16), {}).update({int(k): v for k, v in props.items()})


_merge_pld_kinds()

RUNTIME_FILES = ["core.js", "storage.js", "ui.js", "mods.js", "driver.js", "face.js"]
SKIP_DIRS = {"out", "tools", "node_modules", "__pycache__", ".git", "images", "values"}
# literal names never turned into guess stubs (Object.prototype / Function members)
NOT_GUESS = {"prototype", "constructor", "length", "toString", "valueOf", "hasOwnProperty", "isPrototypeOf",
             "propertyIsEnumerable", "toLocaleString", "__proto__", "call", "apply", "bind", "name", "arguments",
             "caller"}
JERRY_DIRS = [os.path.join(REPO, "tools", "jerry-win", "bin")]
# simulator builds of jerry (scripts/jerry_build_win.py --heap KB): bigger heap + simLoadSnapshot (lazy loading)
JERRY_SIM_GLOB = os.path.join(REPO, "tools", "jerry-win", "bin-heap*")
# --inject NAME=... aliases: name -> (storage key, how to store)
ALIASES = {"usage": ("claude.usage.last", "rxp"), "chat": ("claude.chat", "json"),
           "chatstate": ("claude.chat.state", "json"), "raw": ("claude.notif.raw", "json"),
           "heartbeat": ("claude.usage.svc", "json")}


class SimError(Exception):
    pass


# ============================================================================================ ES5.1 lint
ES6_WORDS = {"let", "const", "class", "import", "export", "yield", "await", "async", "of", "static", "super"}
ES6_API = re.compile(r"\.(startsWith|endsWith|includes|padStart|padEnd|repeat|findIndex|fill|assign|entries|"
                     r"fromEntries|trimStart|trimEnd|codePointAt|flatMap|flat)\s*\(|"
                     r"\b(Promise|Map|Set|WeakMap|WeakSet|Symbol|Proxy|Reflect|Uint8Array|ArrayBuffer|globalThis)\b"
                     r"\s*[.(]|\bArray\.(from|of)\b|\bNumber\.(isInteger|isFinite|isNaN|parseFloat|parseInt)\b|"
                     r"\bMath\.(trunc|sign|log10|log2|hypot|cbrt)\b|\bObject\.(assign|entries|values|is)\b")
PUNCT = ["===", "!==", ">>>=", "...", "**=", "<<=", ">>=", ">>>", "=>", "==", "!=", "<=", ">=", "&&", "||", "??",
         "?.", "++", "--", "+=", "-=", "*=", "/=", "%=", "&=", "|=", "^=", "<<", ">>", "**"]
REGEX_BEFORE = set("(,=:[!&|?{};+-*%<>~^") | {"return", "typeof", "instanceof", "in", "of", "new", "delete", "void",
                                              "throw", "case", "do", "else", "=>", "==", "===", "!=", "!==", "&&", "||"}


def tokenize(src):
    """Very small JS lexer: -> [(kind, text, line)], kinds id/num/str/tpl/re/p.  Comments dropped."""
    out, i, n, line = [], 0, len(src), 1
    prev = None
    while i < n:
        c = src[i]
        if c == "\n":
            line += 1
            i += 1
            continue
        if c in " \t\r\f\v\ufeff\u00a0":
            i += 1
            continue
        if src.startswith("//", i):
            j = src.find("\n", i)
            i = n if j < 0 else j
            continue
        if src.startswith("/*", i):
            j = src.find("*/", i + 2)
            j = n if j < 0 else j + 2
            line += src.count("\n", i, j)
            i = j
            continue
        if c in "'\"`":
            j, start = i + 1, line
            while j < n and src[j] != c:
                if src[j] == "\\":
                    j += 1
                elif src[j] == "\n":
                    line += 1
                j += 1
            tok = ("tpl" if c == "`" else "str", src[i:j + 1], start)
            out.append(tok)
            prev = tok
            i = j + 1
            continue
        if c == "/" and (prev is None or (prev[0] == "p" and prev[1] in REGEX_BEFORE) or
                         (prev[0] == "id" and prev[1] in REGEX_BEFORE)):
            j, cls = i + 1, False
            while j < n and src[j] != "\n":
                if src[j] == "\\":
                    j += 2
                    continue
                if src[j] == "[":
                    cls = True
                elif src[j] == "]":
                    cls = False
                elif src[j] == "/" and not cls:
                    break
                j += 1
            j += 1
            while j < n and (src[j].isalnum() or src[j] == "_"):
                j += 1
            tok = ("re", src[i:j], line)
            out.append(tok)
            prev = tok
            i = j
            continue
        if c.isdigit() or (c == "." and i + 1 < n and src[i + 1].isdigit()):
            m = re.match(r"0[xXbBoO][0-9a-fA-F_]+|[0-9_]*\.?[0-9_]+(?:[eE][+-]?[0-9]+)?n?", src[i:])
            tok = ("num", m.group(0), line)
            out.append(tok)
            prev = tok
            i += len(m.group(0))
            continue
        if c.isalpha() or c in "_$" or ord(c) > 127:
            m = re.match(r"[\w$\u0080-\uffff]+", src[i:])
            tok = ("id", m.group(0), line)
            out.append(tok)
            prev = tok
            i += len(m.group(0))
            continue
        for p in PUNCT:
            if src.startswith(p, i):
                break
        else:
            p = c
        tok = ("p", p, line)
        out.append(tok)
        prev = tok
        i += len(p)
    return out


def lint_es5(src, fname="?"):
    """-> [(line, severity, message)]: ES2015+ syntax the watch's es5.1 JerryScript rejects (error) and ES2015+
    library calls that do not exist there (warning)."""
    issues = []
    try:
        toks = tokenize(src)
    except Exception as e:                                   # noqa: BLE001
        return [(0, "warn", "lint tokenizer failed: %s" % e)]
    NOT_METHOD = {"if", "while", "for", "switch", "catch", "function", "with", "return", "typeof"}

    def err(line, msg):
        issues.append((line, "error", msg))
    for k, (kind, text, line) in enumerate(toks):
        nxt = toks[k + 1] if k + 1 < len(toks) else ("", "", line)
        prv = toks[k - 1] if k > 0 else ("", "", line)
        dotted = prv[1] == "." and prv[0] == "p"
        if kind == "tpl":
            err(line, "template literal (`...`) is ES2015")
        elif kind == "num" and re.match(r"0[bBoO]|.*n$|.*_", text):
            err(line, "numeric literal %s is ES2015+" % text)
        elif kind == "str" and re.search(r"\\u\{", text):
            err(line, "\\u{...} escape is ES2015")
        elif kind == "re" and re.search(r"/[a-z]*[uys][a-z]*$", text):
            err(line, "regex flag u/y/s is ES2015+: %s" % text)
        elif kind == "p" and text in ("=>", "...", "**", "**=", "??", "?."):
            err(line, "'%s' is ES2015+" % text)
        elif kind == "id" and not dotted and nxt[1] != ":":
            if text in ("const", "class", "import", "export") or (text == "let" and nxt[0] == "id" or
                                                                    text == "let" and nxt[1] in ("[", "{")):
                err(line, "'%s' is ES2015 (use var/function)" % text)
            elif text == "of" and prv[0] == "id" and k >= 3 and any(t[1] == "for" for t in toks[max(0, k - 5):k]):
                err(line, "for ... of is ES2015")
            elif text in ("async", "await", "yield") and nxt[0] in ("id", "p") and nxt[1] not in (")", ",", ";", "=", "."):
                err(line, "'%s' is ES2015+" % text)
        if kind == "p" and text == "," and nxt[1] == ")":
            err(line, "trailing comma in a call/parameter list is ES2017")
        # method shorthand  { name(...) { ... } }  /  , name(...) {
        if kind == "id" and nxt[1] == "(" and prv[1] in ("{", ",") and text not in NOT_METHOD and \
                not (k >= 2 and toks[k - 2][1] in ("get", "set")):
            depth, j = 0, k + 1
            while j < len(toks):
                if toks[j][1] == "(":
                    depth += 1
                elif toks[j][1] == ")":
                    depth -= 1
                    if depth == 0:
                        break
                j += 1
            if j + 1 < len(toks) and toks[j + 1][1] == "{":
                err(line, "method shorthand '%s() {}' in an object literal is ES2015" % text)
        # default / rest / destructured parameters
        if kind == "id" and text == "function":
            j = k + 1
            if j < len(toks) and toks[j][0] == "id":
                j += 1
            if j < len(toks) and toks[j][1] == "(":
                depth, j2 = 0, j
                while j2 < len(toks):
                    t = toks[j2][1]
                    if t == "(":
                        depth += 1
                    elif t == ")":
                        depth -= 1
                        if depth == 0:
                            break
                    elif depth == 1 and t in ("=", "{", "[", "..."):
                        err(toks[j2][2], "default/destructured/rest parameter is ES2015")
                        break
                    j2 += 1
    for no, ln in enumerate(src.splitlines(), 1):
        code = ln.split("//")[0]
        m = ES6_API.search(code)
        if m:
            issues.append((no, "warn", "ES2015+ library call %r (absent in the es5.1 engine; the simulator "
                                       "removes it too)" % m.group(0).strip()))
    seen, out = set(), []
    for it in sorted(issues):
        if it not in seen:
            seen.add(it)
            out.append(it)
    return out


# ============================================================================================ app loading
def app_files(app_dir):
    """-> [(name, path)] of every .js of an app source tree (name = app-root relative path without .js)."""
    out = []
    for dp, dns, fns in os.walk(app_dir):
        dns[:] = sorted(d for d in dns if d not in SKIP_DIRS and not d.startswith("."))
        for fn in sorted(fns):
            if fn.endswith(".js") and not fn.startswith("test_"):
                p = os.path.join(dp, fn)
                out.append((os.path.relpath(p, app_dir).replace("\\", "/")[:-3], p))
    return out


def norm_tree(w):
    """screen_render layout tree -> {id, type, attrs, props(dict), children} with type names resolved."""
    p = SR._props(w)
    out = {"id": w.get("id"), "type": SR._type(w), "attrs": w.get("attrs") or {}, "props": {}}
    for k in ("rect", "hidden", "text", "image", "bgimage"):
        if k in p:
            out["props"][k] = p[k]
    if out["type"] == "card" and "p7" in p:
        out["props"]["p7"] = p["p7"]          # card paging axis for ui.js S.cardSwipe (2 = up/down [I])
    out["children"] = [norm_tree(c) for c in (w.get("children") or [])]
    return out


def load_layouts(app_dir):
    primary, layouts = SR.open_source(app_dir)
    by = {}
    for L in layouts:
        name = L.name[:-4] if L.name.endswith(".pld") else L.name
        by[name] = L
    return primary, by


# ============================================================================================ values / fixtures
def parse_when(s, tz_note=None):
    """ISO date-time ('2026-12-09T12:00:00Z', '2026-12-09 12:00' = local), epoch secs/ms, or 'now' -> epoch ms."""
    s = str(s).strip()
    if s in ("", "now"):
        return int(time.time() * 1000)
    if re.match(r"^\d{9,10}$", s):
        return int(s) * 1000
    if re.match(r"^\d{12,13}$", s):
        return int(s)
    t = s.replace("Z", "+00:00")
    d = dt.datetime.fromisoformat(t)
    if d.tzinfo is None:
        return int(time.mktime(d.timetuple()) * 1000 + d.microsecond // 1000)   # laptop local (TZ env of the sim)
    return int(d.timestamp() * 1000)


def subst(v, now_ms):
    """Replace '@now[+-N]' (secs) and '@day[+-N]' (sim-local YYYYMMDD) strings inside fixture JSON."""
    if isinstance(v, dict):
        return {k: subst(x, now_ms) for k, x in v.items() if not k.startswith("_")}
    if isinstance(v, list):
        return [subst(x, now_ms) for x in v]
    if isinstance(v, str):
        m = re.match(r"^@(now|day)\s*([+-]\s*\d+)?$", v)
        if m:
            off = int(m.group(2).replace(" ", "")) if m.group(2) else 0
            if m.group(1) == "now":
                return now_ms // 1000 + off
            d = dt.datetime.fromtimestamp(now_ms / 1000.0) + dt.timedelta(days=off)
            return d.year * 10000 + d.month * 100 + d.day
    return v


def fixture_path(app_dir, name):
    if os.path.isfile(name):
        return name
    base = os.path.basename(os.path.normpath(app_dir))
    root = os.path.join(SIM, "fixtures")
    dirs = [base] + sorted(d for d in os.listdir(root) if d != base) if os.path.isdir(root) else []
    for d in dirs:                                       # the app's own fixtures first, then any app's
        for cand in (name, "%s.json" % name, "usage_%s.json" % name):
            p = os.path.join(root, d, cand)
            if os.path.isfile(p):
                return p
    return None


def read_json_arg(app_dir, val):
    p = fixture_path(app_dir, val)
    if p:
        with open(p, encoding="utf-8") as f:
            return json.load(f), p
    try:
        return json.loads(val), None
    except ValueError:
        raise SimError("--inject value %r is neither a file, a fixture name nor JSON" % val)


def build_storage(a, now_ms, injects):
    store = {}
    if a.storage:
        with open(a.storage, encoding="utf-8") as f:
            store.update({k: v for k, v in json.load(f).items() if not k.startswith("_")})
    for key, how, doc in injects:
        if isinstance(doc, dict) and "_value" in doc:
            doc = doc["_value"]
        doc = subst(doc, now_ms)
        if how == "rxp":
            if not (isinstance(doc, dict) and "p" in doc and "rx" in doc):
                ts = doc.get("ts") if isinstance(doc, dict) and isinstance(doc.get("ts"), int) else now_ms // 1000
                doc = {"rx": ts + 9, "p": doc}
            store[key] = json.dumps(doc, separators=(",", ":"))
        elif how == "json":
            store[key] = doc if isinstance(doc, str) else json.dumps(doc, separators=(",", ":"))
        else:
            store[key] = doc
    return store


# ============================================================================================ steps
DUR = re.compile(r"^\s*(\d+(?:\.\d+)?)\s*(ms|s|m|min|h)?\s*$")


def dur_ms(s):
    m = DUR.match(s)
    if not m:
        raise SimError("bad duration %r (e.g. 1500ms, 20s, 5m)" % s)
    return int(float(m.group(1)) * {"ms": 1, None: 1, "s": 1000, "m": 60000, "min": 60000, "h": 3600000}[m.group(2)])


def parse_steps(text, app_dir, app_id, now_ms):
    steps = []
    for raw in re.split(r"[;\n]", text or ""):
        s = raw.strip()
        if not s or s.startswith("#"):
            continue
        cmd, _, rest = s.partition(" ")
        cmd, rest = cmd.lower(), rest.strip()
        st = {"cmd": cmd, "text": s}
        if cmd in ("show", "launch", "exit", "key", "back", "shot", "screenshot"):
            st["cmd"] = "show" if cmd in ("shot", "screenshot") else cmd
        elif cmd in ("tap", "click", "press"):
            st["cmd"], st["target"] = "tap", rest.strip("'\"")
            if not rest:
                raise SimError("tap needs a target: %r" % s)
        elif cmd in ("longpress", "hold"):
            parts = rest.rsplit(" ", 1)
            st["cmd"] = "longpress"
            if len(parts) == 2 and DUR.match(parts[1]):
                st["target"], st["ms"] = parts[0].strip("'\""), dur_ms(parts[1])
            else:
                st["target"] = rest.strip("'\"")
        elif cmd == "swipe":
            parts = rest.split()
            if not parts:
                raise SimError("swipe left|right|up|down")
            st["dir"] = parts[0].lower()
            if len(parts) > 1:
                st["from"] = [int(x) for x in parts[1].split(",")]
        elif cmd in ("wait", "sleep"):
            st["cmd"], st["ms"] = "wait", dur_ms(rest or "1s")
        elif cmd == "time":
            if re.match(r"^\d{1,2}:\d{2}(:\d{2})?$", rest):
                d = dt.datetime.fromtimestamp(now_ms / 1000.0)
                hh, mm, *ss = [int(x) for x in rest.split(":")]
                d = d.replace(hour=hh, minute=mm, second=ss[0] if ss else 0, microsecond=0)
                st["ms"] = int(time.mktime(d.timetuple()) * 1000)
            else:
                st["ms"] = parse_when(rest)
        elif cmd == "msg":
            if rest.startswith("@"):
                doc, _ = read_json_arg(app_dir, rest[1:])
            else:
                doc, _ = read_json_arg(app_dir, rest)
            doc = subst(doc, now_ms)
            if isinstance(doc, dict) and "intent" not in doc:
                doc = {"intent": 30001, "data": doc, "taskId": -1}
            st["label"] = "msg " + (rest if len(rest) < 60 else rest[:57] + "...")
            st["text"] = doc if isinstance(doc, str) else json.dumps(doc)
            st["reciver"] = app_id
        elif cmd in ("notify", "notif", "notification"):
            st["cmd"] = "notify"
            title, _, body = rest.partition("|")
            st["ev"] = {"title": title.strip(), "text_content": body.strip().replace("\\n", "\n")}
        elif cmd == "storage":
            if rest.startswith("-"):
                st["key"], st["remove"] = rest[1:], True
            else:
                k, _, v = rest.partition("=")
                st["key"], st["value"] = k.strip(), v
        elif cmd == "bt":
            st["power"], st["link"] = {"off": (False, 0), "on": (True, 1), "down": (None, 0),
                                       "up": (True, 1)}.get(rest.lower(), (None, None))
            if st["power"] is None and st["link"] is None:
                raise SimError("bt off|on|down|up")
        elif cmd == "eval":
            st["code"] = rest
        elif cmd == "crown":                                # rotary crown: crown 3 / crown -2 (detents)
            st["n"] = int(rest or "1")
        elif cmd == "fire":                                 # fire system.battery.onLevelChange [key] {json}
            parts = rest.split(None, 2)
            if not parts:
                raise SimError("fire MODULE.onXxx [KEY] [JSON]")
            st["sub"] = parts[0]
            tail = parts[1:]
            if tail and not tail[0].startswith(("{", "[")):
                st["key"] = tail.pop(0)
            st["ev"] = json.loads(" ".join(tail)) if tail else {}
        elif cmd == "native":                               # native service.health.getValueSync:target.steps=9000
            k, _, v = rest.partition("=")
            try:
                st["name"], st["value"] = k.strip(), json.loads(v)
            except ValueError:
                st["name"], st["value"] = k.strip(), v
        elif cmd == "dcm":                                  # dcm sports/sports.duration1=754 (native writer)
            k, _, v = rest.partition("=")
            pool, _, key = k.strip().partition("/")
            try:
                val = json.loads(v)
            except ValueError:
                val = v
            st["pool"], st["key"], st["value"] = pool, key, val
        else:
            raise SimError("unknown step %r (see --help)" % s)
        steps.append(st)
    return steps or [{"cmd": "show", "text": "show"}]


# ============================================================================================ running
def find_node():
    n = shutil.which("node")
    if not n:
        raise SimError("node is not on PATH")
    return n


def find_jerry(name, explicit=None):
    exe = name + (".exe" if os.name == "nt" else "")
    cands = [explicit] if explicit else []
    cands += [os.environ.get("JERRY_BIN", "")] + JERRY_DIRS
    for d in cands:
        if not d:
            continue
        for p in (d, os.path.join(d, exe), os.path.join(d, name)):
            if os.path.isfile(p) and os.path.basename(p).startswith(name):
                return p
    return None


def sim_jerry_dir():
    """largest tools/jerry-win/bin-heap<KB>/ that has jerry + jerry-snapshot, else None"""
    import glob
    best = None
    for d in glob.glob(JERRY_SIM_GLOB):
        m = re.search(r"bin-heap(\d+)$", d)
        if m and find_jerry("jerry", d) and find_jerry("jerry-snapshot", d):
            if best is None or int(m.group(1)) > best[0]:
                best = (int(m.group(1)), d)
    return best[1] if best else None


def jerry_has_lazy(jerry, work):
    """True when this jerry has the simLoadSnapshot global (simulator build)"""
    probe = os.path.join(work, "_probe_lazy.js")
    with open(probe, "w", encoding="utf-8") as f:
        f.write("print(typeof simLoadSnapshot);\n")
    try:
        r = subprocess.run([jerry, probe], capture_output=True, text=True, timeout=20)
    except (OSError, subprocess.SubprocessError):
        return False
    return r.stdout.strip() == "function"


def config_js(cfg, layouts, api):
    return ("__sim.cfg = %s;\n__sim.layouts = %s;\n__sim.api = %s;\n__sim.init();\n" %
            (json.dumps(cfg), json.dumps(layouts, separators=(",", ":")), json.dumps(api, separators=(",", ":"))))


def layout_chunks(layouts, limit=100000):
    """Big layout sets -> ['__sim.layouts["x"] = {...};' ...] sources of <= limit bytes each. A jerry v17 snapshot
    fails above ~256 KB ("Cannot allocate memory for literals"), which a two-page-set container (sport_theme.py)
    passes when every layout sits in the prelude."""
    out, cur = [], ""
    for name in sorted(layouts):
        line = "__sim.layouts[%s] = %s;\n" % (json.dumps(name), json.dumps(layouts[name], separators=(",", ":")))
        if cur and len(cur) + len(line) > limit:
            out.append(cur)
            cur = ""
        cur += line
    return out + ([cur] if cur else [])


def _slim_exports(ex):
    out = {}
    for k, d in (ex or {}).items():
        if not isinstance(d, dict):
            continue
        e = {}
        for f in ("ret_default", "ret_default_by_key", "value", "success_arg"):
            if f in d:
                e[f] = d[f]
        if isinstance(d.get("ret_methods"), dict):
            e["ret_methods"] = _slim_exports(d["ret_methods"])
        out[k] = e
    return out


def load_api():
    """scripts/watch_sim/sys_api.json cut down to what the stubs use (the full file is 360 KB, too big for the
    512 KB heap of the host jerry): {modules: {name: {exports: {fn: {ret_default...}}}}, globals: {...}}."""
    p = os.path.join(SIM, "sys_api.json")
    if not os.path.isfile(p):
        return {}
    try:
        with open(p, encoding="utf-8") as f:
            full = json.load(f)
    except ValueError as e:
        print("warning: %s does not parse (%s); auto stubs disabled" % (p, e))
        return {}
    mods = {n: {"exports": _slim_exports(m.get("exports"))} for n, m in (full.get("modules") or {}).items()
            if isinstance(m, dict)}
    gl = {}
    for n, g in (full.get("globals") or {}).items():
        if isinstance(g, dict):
            gl[n] = _slim_exports(g.get("exports", g) if isinstance(g.get("exports"), dict) else g)
    return {"modules": mods, "globals": gl}


def run_engine(engine, work, cfg, layouts, api, files, steps, env, jerry=None, timeout=120):
    runtime = [os.path.join(SIM, "runtime", f) for f in RUNTIME_FILES]
    if engine == "node":
        man = {"runtime": runtime, "config": config_js(cfg, layouts, api),
               "app": [{"name": n, "path": p} for n, p in files], "steps": steps, "es5": True,
               "timeoutMs": timeout * 1000}
        mp = os.path.join(work, "manifest.json")
        with open(mp, "w", encoding="utf-8") as f:
            json.dump(man, f)
        cmd = [find_node(), os.path.join(SIM, "host_node.js"), mp]
    else:
        bundle = os.path.join(work, "bundle.js")
        write_jerry_bundle(bundle, runtime, config_js(cfg, layouts, api), files, steps)
        cmd = [jerry, bundle]
    r = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", env=env,
                       timeout=timeout + 30)
    return r


def write_jerry_bundle(path, runtime, config, files, steps):
    """One ES5 script for a host jerry: host adapter (print), runtime, config, app files as __sim.define wrappers."""
    parts = ["var __host = { name: 'jerry', emit: function (line) { print(line); } };\n"]
    for p in runtime:
        with open(p, encoding="utf-8") as f:
            parts.append(f.read())
    parts.append(config)
    for name, p in files:
        with open(p, encoding="utf-8") as f:
            src = f.read().lstrip("\ufeff")
        parts.append("__sim.define(%s, function (module, exports, require) {'use strict';%s\n});\n" % (json.dumps(name), src))
    parts.append("__sim.main(%s);\n" % json.dumps(steps))
    with open(path, "w", encoding="utf-8") as f:
        f.write("\n".join(parts))


def parse_output(stdout):
    events, stray = [], []
    for ln in stdout.splitlines():
        if ln.startswith("@@SIM "):
            try:
                events.append(json.loads(ln[6:]))
            except ValueError:
                stray.append(ln)
        elif ln.strip():
            stray.append(ln)
    return events, stray


def fmt_event(e):
    k, t = e.get("k"), e.get("t", 0)
    head = "%8.3fs s%-2s %-8s" % (t / 1000.0, e.get("s", ""), k)
    rest = {x: y for x, y in e.items() if x not in ("k", "t", "s")}
    if k == "call":
        return "%s %s(%s)%s" % (head, rest.pop("fn"), ", ".join(json.dumps(a, ensure_ascii=False) for a in rest.pop("args", [])),
                                ("  " + json.dumps(rest, ensure_ascii=False)) if rest else "")
    if k == "console":
        return "%s [%s] %s" % (head, rest.get("level"), rest.get("text"))
    if k == "error":
        return "%s !! %s: %s" % (head, rest.get("where"), rest.get("error"))
    return "%s %s" % (head, json.dumps(rest, ensure_ascii=False))


# ============================================================================================ snapshot mode
SDK_LIBS = ["PlayerManagement", "RingtoneMgn", "assert", "cfgm", "common", "filterEncoder", "globalData", "hardware",
            "jTest", "mobileConnection", "musicControl", "musicGlobalData", "mvvm", "pageAnimator", "popupPriority",
            "promptPage", "qcConsoleLog", "qcCustomLog", "scrollBar", "sensor", "sensorControl", "shutdownGPS",
            "systemStorage", "timeFormat", "titlePanel", "touch", "transitions", "unitConversion", "util",
            "vibratorModule", "warnPage", "weatherModule"]


def is_snapshot_file(p):
    try:
        with open(p, "rb") as f:
            return f.read(4) == b"JRRY"
    except OSError:
        return False


def snap_strings(path):
    """String literals of a JerryScript snapshot (scripts/snap_disasm.py)."""
    import snap_disasm
    with open(path, "rb") as f:
        s = snap_disasm.Snap(f.read())
    return {v for _o, k, v in s.literal_table() if isinstance(v, str)}


def sdk_lib(name, work):
    """/system/lib/js/<name>.js snapshot from the on-disk watch-dump/ or the watch-dump branch -> path or None."""
    disk = os.path.join(REPO, "watch-dump", "system", "lib", "js", name + ".js")
    if os.path.isfile(disk):
        return disk
    dst = os.path.join(work, "_lib", name + ".js")
    if os.path.isfile(dst):
        return dst
    r = subprocess.run(["git", "-C", REPO, "show", "refs/heads/watch-dump:watch-dump/system/lib/js/%s.js" % name],
                       capture_output=True)
    if r.returncode != 0 or r.stdout[:4] != b"JRRY":
        return None
    os.makedirs(os.path.dirname(dst), exist_ok=True)
    with open(dst, "wb") as f:
        f.write(r.stdout)
    return dst


def _page_form(n):
    """'<dir>/<p>/<p>' (the watch's page path shape, any page-set directory)."""
    parts = n.split("/")
    return len(parts) == 3 and parts[1] == parts[2] and bool(parts[1])


def snapshot_plan(app_dir, work, real_libs):
    """-> ordered [(name, kind, path)]: real SDK libs, app modules (dependency order), services, app, pages."""
    files = []
    for dp, dns, fns in os.walk(app_dir):
        dns[:] = sorted(d for d in dns if not d.startswith(("@", ".")) and d not in ("images", "values", "_lib"))
        for fn in sorted(fns):
            p = os.path.join(dp, fn)
            if fn.endswith(".js") and is_snapshot_file(p):
                files.append((os.path.relpath(p, app_dir).replace("\\", "/")[:-3], p))
    names = {n for n, _ in files}
    deps, kinds, paths = {}, {}, {}
    for n, p in files:
        # page = pages/<p>/<p> or any other <dir>/<p>/<p> page set (sport_theme.py's dark twins: pagem/<p>/<p>)
        kinds[n] = ("app" if n == "app" else "page" if n.startswith("pages/") or _page_form(n) else
                    "service" if n.startswith("service/") else "module")
        paths[n] = p
    # "all" = every SDK lib except the ones whose job the simulator does itself (storage, mvvm, test hooks)
    want = set([x for x in SDK_LIBS if x not in ("systemStorage", "mvvm", "jTest", "assert")]
               if real_libs == ["all"] else (real_libs or []))
    todo = list(files)
    while todo:
        n, p = todo.pop()
        lits = snap_strings(p)
        d = set()
        for x in lits:
            xs = x[:-3] if x.endswith(".js") else x
            if xs in names and xs != n:
                d.add(xs)
            lib = xs.replace("/system/lib/js/", "")
            if lib in want and "lib:" + lib not in paths:
                lp = sdk_lib(lib, work)
                if lp:
                    paths["lib:" + lib], kinds["lib:" + lib] = lp, "lib"
                    todo.append(("lib:" + lib, lp))
            if lib in want and "lib:" + lib != n:
                d.add("lib:" + lib)
        deps[n] = d
    order, state = [], {}

    def visit(n):
        if state.get(n) == 2 or n not in paths:
            return
        if state.get(n) == 1:                               # cycle: load order as found
            return
        state[n] = 1
        for m in sorted(deps.get(n, ())):
            if kinds.get(m) in ("lib", "module"):
                visit(m)
        state[n] = 2
        order.append(n)
    rank = {"lib": 0, "module": 1, "service": 2, "app": 3, "page": 4}
    for n in sorted(paths, key=lambda x: (rank[kinds[x]], x)):
        visit(n)
    return [(n[4:] if n.startswith("lib:") else n, kinds[n], paths[n]) for n in order]


def run_jerry_snapshots(work, cfg, layouts, api, plan, steps, env, jerry, gen, timeout=120, main_call=None):
    runtime = [os.path.join(SIM, "runtime", f) for f in RUNTIME_FILES]
    pre = os.path.join(work, "prelude.js")
    big = len(json.dumps(layouts, separators=(",", ":"))) > 150000
    with open(pre, "w", encoding="utf-8") as f:
        f.write("var __host = { name: 'jerry', emit: function (line) { print(line); } };\n")
        for p in runtime:
            with open(p, encoding="utf-8") as g:
                f.write(g.read() + "\n")
        f.write(config_js(cfg, {} if big else layouts, api))
        f.write("__sim.snapOrder = %s;\n" % json.dumps([{"name": n, "kind": k} for n, k, _ in plan]))
    lay_srcs = []
    for i, src_text in enumerate(layout_chunks(layouts) if big else []):    # run right after the prelude
        lay_srcs.append(os.path.join(work, "layouts_%02d.js" % i))
        with open(lay_srcs[-1], "w", encoding="utf-8") as f:
            f.write(src_text)
    glue = os.path.join(work, "glue.js")
    with open(glue, "w", encoding="utf-8") as f:
        f.write("__sim.glue();\n")
    drv = os.path.join(work, "driver_main.js")
    with open(drv, "w", encoding="utf-8") as f:
        f.write(main_call or "__sim.main(%s);\n" % json.dumps(steps))
    snaps = []
    for src in [pre, glue] + lay_srcs:
        out = src[:-3] + ".snapshot"
        r = subprocess.run([gen, "generate", "-o", out, src], capture_output=True, text=True, errors="replace")
        if r.returncode != 0:
            raise SimError("jerry-snapshot could not compile %s:\n%s%s" % (src, r.stdout, r.stderr))
        snaps.append(out)
    cmd = [jerry, "--exec-snapshot", snaps[0]]
    for p in snaps[2:]:
        cmd += ["--exec-snapshot", p]
    for _n, _k, p in plan:
        cmd += ["--exec-snapshot", snaps[1], "--exec-snapshot", p]
    cmd += ["--exec-snapshot", snaps[1], drv]
    with open(os.path.join(work, "jerry_cmd.txt"), "w", encoding="utf-8") as f:
        f.write(subprocess.list2cmdline(cmd) + "\n")
    return subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", env=env,
                          timeout=timeout + 30)


def res_strings(source):
    """{str(djb2x hash): text} of a source's values/strings.bin (pm.getResString / '@key' texts; hashed in JS)"""
    import prc_tool
    blob = source.get("values/strings.bin") if hasattr(source, "get") else None
    if not blob:
        return {}
    try:
        return {str(h): t for h, t in prc_tool.parse_strings(blob)}
    except Exception:                                       # noqa: BLE001 - a broken table just means no strings
        return {}


# ============================================================================================ rendering
class _FmtRenderer(SR.Renderer):
    """'@key;arg0;arg1;' (PersimWear resource string with arguments, e.g. '@RecoverTime;0;0;' -> 'Recovery Time: {0}h'
    -> 'Recovery Time: 0h') [C strings.bin texts use {0} {1}; the ';'-joined call form is what the stock Sport app
    sets]; arguments that are '@keys' themselves are resolved too [I]"""
    ov = None                               # the frame's override map (set by FrameRenderer.render)

    def tr(self, text):
        if isinstance(text, str) and text.startswith("@") and ";" in text:
            parts = text[1:].split(";")
            base = SR.Renderer.tr(self, "@" + parts[0])
            if base != "@" + parts[0]:
                for i, arg in enumerate(parts[1:]):
                    base = base.replace("{%d}" % i, SR.Renderer.tr(self, arg) if arg.startswith("@") else arg)
                return base
        return SR.Renderer.tr(self, text)

    def draw(self, canvas, w, ox=0, oy=0, clip=(0, 0, SR.W, SR.H), depth=0):
        """dots (page indicator): props 7/8 = normal/selected image, 11 = gap px [I from DotIndicator1 in the Sport
        app: indictor_normal.png / indicator_selected.png, 8]; setData num/selNum = count/selected [C]; drawn as a
        centred row [I]"""
        if SR._type(w) == "0x17" and str(w.get("id", "")).startswith("ArcBar"):
            return self._draw_scrollbar(canvas, w, depth)
        if SR._type(w) == "checkbox" and (SR._props(w).get("p8") or SR._props(w).get("p9")):
            return self._draw_checkbox(canvas, w, ox, oy, clip, depth)
        if SR._type(w) == "switch":
            return self._draw_switch(canvas, w, ox, oy, clip, depth)
        if SR._type(w) != "dots":
            return SR.Renderer.draw(self, canvas, w, ox, oy, clip, depth)
        p = SR._props(w)
        r = p.get("rect") or [0, 0, 0, 0]
        rect = [int(r[0]) + ox, int(r[1]) + oy, int(r[2]), int(r[3])]
        self.boxes.append((rect, w.get("id", ""), "dots", bool(p.get("hidden")), depth))
        if p.get("hidden") and not self.show_hidden:
            return
        n, sel = p.get("_num", p.get("p9", 0)), p.get("_selNum", p.get("p10", 0))
        ims = [self.image(p.get("p8") if i == sel else p.get("p7")) for i in range(int(n or 0))]
        if not ims or any(im is None for im in ims):
            return SR.Renderer.draw(self, canvas, w, ox, oy, clip, depth)
        gap = p.get("p11") if isinstance(p.get("p11"), int) else 8
        total = sum(im.width for im in ims) + gap * (len(ims) - 1)
        x = rect[0] + (rect[2] - total) // 2
        for im in ims:
            self._paste(canvas, im, x, rect[1] + (rect[3] - im.height) // 2, clip)
            x += im.width + gap


    def _draw_checkbox(self, canvas, w, ox, oy, clip, depth):
        """checkbox: prop 8 = image when off, 9 = when on [I: moving_unclock.png / moving_clock.png and
        sport_Off.png / sport_On.png in the Sport app]; setData value = checked [C]"""
        p = SR._props(w)
        r = p.get("rect") or [0, 0, 0, 0]
        rect = [int(r[0]) + ox, int(r[1]) + oy, int(r[2]), int(r[3])]
        self.boxes.append((rect, w.get("id", ""), "checkbox", bool(p.get("hidden")), depth))
        if p.get("hidden") and not self.show_hidden:
            return
        path = p.get("p9") if p.get("_checked") else p.get("p8")
        if path:
            self.draw_image(canvas, rect, path, clip)

    def _draw_switch(self, canvas, w, ox, oy, clip, depth):
        """switch: prop 8 = off image, 9 = on image (itemSwitch: swich_off.png / swich_on.png) [I]; setData
        value = on, offImage / onImage replace them [C Settings exercise.js, outwristlock.js, brightness.js]"""
        p = SR._props(w)
        r = p.get("rect") or [0, 0, 0, 0]
        rect = [int(r[0]) + ox, int(r[1]) + oy, int(r[2]), int(r[3])]
        self.boxes.append((rect, w.get("id", ""), "switch", bool(p.get("hidden")), depth))
        if p.get("hidden") and not self.show_hidden:
            return
        off = p.get("_offImage") or p.get("p8")
        path = (p.get("_onImage") or p.get("p9") or off) if p.get("_on") else off
        if path:
            self.draw_image(canvas, rect, path, clip)

    def _draw_scrollbar(self, canvas, w, depth):
        """ArcBar1 (widget kind 0x17, the scrollbar of the system panel scrollBarRight) is drawn by the firmware:
        here a thin bar at the right edge below the title, track = the widget's height, thumb = 1/pages of it at the
        selected card page (or at the top for a list) [I: shape and place read off the owner's photos of the Sport
        app, not decoded]"""
        p = SR._props(w)
        r = p.get("rect") or [0, 0, 8, 120]
        th = int(r[3]) or 120
        self.boxes.append(([SR.W - 14, 86, 6, th], w.get("id", ""), "0x17", bool(p.get("hidden")), depth))
        if p.get("hidden") and not self.show_hidden:
            return
        idx, n = 0, 3
        for o in (self.ov or {}).values():
            if isinstance(o, dict) and isinstance(o.get("cardPages"), int) and o["cardPages"] > 1 and o.get("visible", True):
                idx, n = o.get("cardIndex", 0), o["cardPages"]
        x, y0 = SR.W - 14, 86
        self.fill(canvas, [x, y0, 6, th], (255, 255, 255, 60), (0, 0, SR.W, SR.H))
        tl = max(12, th // n)
        self.fill(canvas, [x, y0 + min(th - tl, idx * tl), 6, tl], (255, 255, 255, 230), (0, 0, SR.W, SR.H))


def _carry_props(tree, ov):
    """setData props screen_render.apply_data does not know but this renderer draws (dots num/selNum)"""
    def walk(w):
        o = ov.get(w.get("id"))
        if isinstance(o, dict):
            for k in ("num", "selNum"):
                if isinstance(o.get(k), (int, float)):
                    w.setdefault("props", {})["_" + k] = int(o[k])
            pp = w.get("props") or {}
            if (SR._type(w) == "clock" and isinstance(o.get("value"), (int, float)) and 0 <= o["value"] < 3600
                    and pp.get("secondImage") and not pp.get("hourImage") and not pp.get("minuteImage")):
                # a clock with only a second hand used as a gauge pointer: value = seconds position (0..59 = one
                # turn) [I: Sport zone_Clock gets 48 for HR 121 in zone 1 (left of the arc), 0 for no HR (top)]
                pp["_time_ms"] = int(o["value"]) * 1000
            if SR._type(w) == "checkbox" and "value" in o:
                w.setdefault("props", {})["_checked"] = bool(o["value"])  # setData {clockScreenBtn: {value}} [C]
            if SR._type(w) == "switch":                                  # setData {Switch1: {value, offImage, onImage}} [C]
                pw = w.setdefault("props", {})
                if "value" in o:
                    pw["_on"] = bool(o["value"]) and o["value"] not in ("false", "0")
                for k in ("offImage", "onImage"):
                    if isinstance(o.get(k), str):
                        pw["_" + k] = o[k]
            if SR._type(w) == "dots" and isinstance(o.get("value"), (int, float)):
                w.setdefault("props", {})["_selNum"] = int(o["value"])   # setData {DotIndicator1: {value}} [C]
        for c in w.get("children") or []:
            walk(c)
    walk(tree)


class FrameRenderer(object):
    def __init__(self, primary, layouts, scale=1.0, extra_sources=()):
        self.primary, self.layouts, self.scale = primary, layouts, scale
        self.sources = [primary] + list(extra_sources)
        self.fonts = SR.Fonts(self.sources, None)

    def render(self, page, ov, clock=(10, 9, 30), boxes=False, dyn=None):
        L = self.layouts.get(page)
        if L is None:
            return blank("no layout for %s" % page), ["no layout"]
        base = expand_dyn(L.tree, dyn, self.layouts) if dyn else L.tree
        tree, unmatched = SR.prepare(base, ov or {})
        _carry_props(tree, ov or {})
        rnd = _FmtRenderer(self.sources, self.fonts, clock_time=clock)
        rnd.ov = ov or {}
        img = SR.render(tree, rnd, scale=self.scale, boxes=boxes)
        notes = []
        if rnd.missing:
            notes.append("missing images: " + ", ".join(sorted(rnd.missing)))
        if unmatched:
            notes.append("setData ids not in layout: " + ", ".join(unmatched))
        return img, notes


def expand_dyn(tree, dyn, layouts):
    """clone the panel layouts the page's JS instantiated (runtime ui.js S.expandDyn: pg.dyn = {containerId: {kind,
    inst: [{xml, idmap}]}}) into a copy of the page tree, ids renamed per instance; placement and per-instance props
    come with the frame's override map"""
    tree = json.loads(json.dumps(tree))
    index = {}

    def walk(w):
        if w.get("id") is not None:
            index[w["id"]] = w
        for c in w.get("children") or []:
            walk(c)
    walk(tree)
    for cid, d in (dyn or {}).items():
        host = index.get(cid)
        if host is None:
            continue
        host.setdefault("children", [])
        for inst in d.get("inst") or []:
            L = layouts.get(inst.get("xml"))
            if L is None:
                continue
            sub = json.loads(json.dumps(L.tree))
            idmap = inst.get("idmap") or {}

            def ren(w):
                if w.get("id") in idmap:
                    w["id"] = idmap[w["id"]]
                for c in w.get("children") or []:
                    ren(c)
            ren(sub)
            host["children"].append(sub)
    return tree


def blank(text, sub=""):
    from PIL import ImageDraw
    img = SR.Image.new("RGB", (SR.W, SR.H), (0, 0, 0))
    d = ImageDraw.Draw(img)
    try:
        f = SR.ImageFont.load_default(size=20)
    except TypeError:                                         # old Pillow
        f = SR.ImageFont.load_default()
    for i, t in enumerate([text, sub]):
        if t:
            w = d.textlength(t, font=f)
            d.text(((SR.W - w) / 2, SR.H / 2 - 20 + 30 * i), t, fill=(150, 150, 150), font=f)
    return img


def fit(d, text, font, width):
    """text cut with '...' to fit width pixels"""
    if d.textlength(text, font=font) <= width:
        return text
    while text and d.textlength(text + "...", font=font) > width:
        text = text[:-1]
    return text + "..."


def contact_sheet(frames, path, cols=4, tw=205):
    from PIL import ImageDraw
    th = int(tw * SR.H / SR.W)
    cap = 46
    rows = (len(frames) + cols - 1) // cols
    sheet = SR.Image.new("RGB", (cols * (tw + 10) + 10, rows * (th + cap + 10) + 10), (32, 32, 32))
    d = ImageDraw.Draw(sheet)
    try:
        f = SR.ImageFont.load_default(size=13)
    except TypeError:
        f = SR.ImageFont.load_default()
    # each frame shows where the NEXT step touches it (red), so the mark sits on the screen it was made on
    for i, (img, title, sub, _m) in enumerate(frames):
        mark = frames[i + 1][3] if i + 1 < len(frames) else None
        x, y = 10 + (i % cols) * (tw + 10), 10 + (i // cols) * (th + cap + 10)
        im = img.resize((tw, th), SR.Image.LANCZOS)
        sheet.paste(im, (x, y))
        k = tw / float(SR.W)
        if mark:
            if mark.get("type") in ("tap", "longpress"):
                cx, cy = x + mark["x"] * k, y + mark["y"] * k
                d.ellipse((cx - 9, cy - 9, cx + 9, cy + 9), outline=(255, 60, 60), width=3)
            elif mark.get("path"):
                (x0, y0), (x1, y1) = mark["path"]
                d.line((x + x0 * k, y + y0 * k, x + x1 * k, y + y1 * k), fill=(255, 60, 60), width=3)
                d.ellipse((x + x1 * k - 5, y + y1 * k - 5, x + x1 * k + 5, y + y1 * k + 5), fill=(255, 60, 60))
        d.text((x, y + th + 3), fit(d, title, f, tw), fill=(235, 235, 235), font=f)
        d.text((x, y + th + 20), fit(d, sub, f, tw), fill=(150, 150, 150), font=f)
        if mark:
            lw = d.textlength("next", font=f)
            d.rectangle((x + tw - lw - 8, y + 2, x + tw - 2, y + 18), fill=(0, 0, 0))
            d.text((x + tw - 5 - lw, y + 3), "next", fill=(255, 90, 90), font=f)
    sheet.save(path)


# ============================================================================================ run command
def compile_check(files, explicit=None):
    gen = find_jerry("jerry-snapshot", explicit)
    if not gen:
        print("compile-check: skipped (no jerry-snapshot in %s; set JERRY_BIN or --jerry-bin)" % ", ".join(JERRY_DIRS))
        return None
    bad = 0
    tmp = tempfile.mkdtemp(prefix="watchsim_cc_")
    for name, p in files:
        out = os.path.join(tmp, name.replace("/", "_") + ".snapshot")
        r = subprocess.run([gen, "generate", "--strict", "-o", out, p], capture_output=True, text=True, errors="replace")
        ok = r.returncode == 0 and os.path.isfile(out)
        bad += 0 if ok else 1
        print("compile-check: %-4s %s%s" % ("ok" if ok else "FAIL", name,
                                            "" if ok else "\n    " + (r.stdout + r.stderr).strip().replace("\n", "\n    ")))
    shutil.rmtree(tmp, ignore_errors=True)
    return bad == 0


def cmd_run(a):
    src = os.path.abspath(a.app)
    container, snap_mode = None, False
    if os.path.isfile(src):
        with open(src, "rb") as f:
            if f.read(4) != SR.CR1:
                raise SimError("%s: not a CR container (.prc) nor an app directory" % a.app)
        container, snap_mode = src, True
    elif not os.path.isfile(os.path.join(src, "app.js")):
        raise SimError("%s has no app.js (run wants an app source tree, an unpacked .prc or a .prc)" % a.app)
    elif is_snapshot_file(os.path.join(src, "app.js")):
        snap_mode = True
    out = os.path.abspath(a.output or (os.path.join(src, "out", "sim") if not container else
                                       os.path.join(os.getcwd(), "sim_out")))
    os.makedirs(out, exist_ok=True)
    for fn in os.listdir(out):
        if re.match(r"^step_\d+\.png$", fn):
            os.remove(os.path.join(out, fn))
    if container:
        import prc_tool
        app_dir = os.path.join(out, "_unpacked")
        shutil.rmtree(app_dir, ignore_errors=True)
        prc_tool.unpack(container, app_dir)
    else:
        app_dir = src
    app_json = {}
    for cand in (os.path.join(app_dir, "app.json"), os.path.join(os.path.dirname(src), "app.json") if container else ""):
        if cand and os.path.isfile(cand):
            with open(cand, encoding="utf-8") as f:
                app_json = json.load(f)
            break
    app_id = app_json.get("id", os.path.basename(os.path.dirname(src) if container else app_dir))
    if snap_mode:
        a.engine = "jerry"
        files = []
    else:
        files = app_files(app_dir)

    # ES5 lint (errors stop the run unless --no-lint)
    nerr = 0
    lint_lines = []
    for name, p in files:
        with open(p, encoding="utf-8") as f:
            for line, sev, msg in lint_es5(f.read(), name):
                lint_lines.append("%s.js:%d: %s: %s" % (name, line, sev, msg))
                nerr += sev == "error"
    for ln in lint_lines:
        print("lint: " + ln)
    if nerr and not a.no_lint:
        raise SimError("%d ES5.1 error(s): the watch would not compile these files (use --no-lint to run anyway)" % nerr)
    if a.compile_check:
        compile_check(files, a.jerry_bin)

    # time, storage, fixtures
    injects, now_hint = [], None
    for item in a.inject or []:
        name, _, val = item.partition("=")
        if not val:
            raise SimError("--inject NAME=FILE|fixture|JSON")
        doc, path = read_json_arg(app_dir, val)
        if isinstance(doc, dict) and isinstance(doc.get("_sim"), dict) and doc["_sim"].get("now") and now_hint is None:
            now_hint = doc["_sim"]["now"]
        key, how = ALIASES.get(name, (name, "json" if not isinstance(doc, str) else "raw"))
        injects.append((key, how, doc))
    env = dict(os.environ)
    if a.tz:
        env["TZ"] = a.tz
        os.environ["TZ"] = a.tz
        if hasattr(time, "tzset"):
            time.tzset()
    now_ms = parse_when(a.now if a.now else (now_hint or "now"))
    store = build_storage(a, now_ms, injects)
    for kv in a.set or []:
        k, _, v = kv.partition("=")
        store[k] = v
    st_text = a.steps
    if st_text and st_text.startswith("@") and os.path.isfile(st_text[1:]):      # --steps @FILE (one step a line)
        with open(st_text[1:], encoding="utf-8") as f:
            st_text = f.read()
    steps = parse_steps(st_text, app_dir, app_id, now_ms)

    primary, lay = load_layouts(container or app_dir)
    extra_src = []
    cp = os.path.join(REPO, "watch-dump", "system", "widgets", "panels", "customPanels.prc")
    if os.path.isfile(cp):          # system panels (titlePanel, scroll bars) + their images, 'internal://widgets#...'
        cprim, clay = load_layouts(cp)
        extra_src.append(cprim)
        for name, L in clay.items():
            lay.setdefault(name, L)
    layouts = {name: norm_tree(L.tree) for name, L in lay.items()
               if name.startswith(("pages/", "panels/", "panelm/")) or _page_form(name)}
    cfg = {"appId": app_id, "now": now_ms, "storage": store, "settleMs": a.settle, "launch": not a.no_launch,
           "resumeOnBack": a.resume_on_back or snap_mode, "resumeOnLoad": snap_mode, "edgeDragExit": False, "storageAsync": a.storage_async,
           "serviceStart": a.service, "btUpMs": 3000, "btDownMs": 300, "logReads": a.log_reads,
           "firstPage": None, "traceSnapshots": True, "resStrings": res_strings(primary),
           # the app's own id from app.getAppId()/getInfo() (the sys_api default is a placeholder) [I: own app]
           "native": {"app.getAppId": app_id, "app.getInfo": {"id": app_id}}}
    api = load_api()
    jerry = None
    if snap_mode and not a.jerry_bin and getattr(a, "lazy", "auto") != "off":
        a.jerry_bin = sim_jerry_dir()       # big-heap simulator build when there is one (see jerry_build_win --heap)
    if a.engine == "jerry":
        jerry = find_jerry("jerry", a.jerry_bin)
        if not jerry:
            raise SimError("--engine jerry: no jerry executable found in %s (set JERRY_BIN)" % ", ".join(JERRY_DIRS))
    t0 = time.time()
    if snap_mode:
        gen = find_jerry("jerry-snapshot", a.jerry_bin)
        if not gen:
            raise SimError("snapshot apps need jerry-snapshot too (tools/jerry-win/bin)")
        real = [x for x in (a.real_libs or "").split(",") if x]
        plan = snapshot_plan(app_dir, out, real)
        guess = set()
        for _n, _k, sp in plan:
            guess |= {x for x in snap_strings(sp) if re.match(r"^[A-Za-z_][A-Za-z0-9_]{2,40}$", x)}
        cfg["guessNames"] = sorted(guess - NOT_GUESS)
        lazy = a.lazy == "on" or (a.lazy == "auto" and jerry_has_lazy(jerry, out))
        if a.lazy == "on" and not jerry_has_lazy(jerry, out):
            raise SimError("--lazy on: %s has no simLoadSnapshot; build one with "
                           "python -I scripts/jerry_build_win.py --heap 8192" % jerry)
        print("snapshot plan%s (%s): %s" % (" [lazy: run at require/launch/navigation]" if lazy else "", jerry,
                                            ", ".join("%s(%s)" % (n, k) for n, k, _ in plan)))
        if lazy:
            cfg["snapFiles"] = {("lib:" + n if k == "lib" else n): {"kind": k, "path": os.path.abspath(pth).replace("\\", "/")}
                                for n, k, pth in plan}
            plan = []
        r = run_jerry_snapshots(out, cfg, layouts, api, plan, steps, env, jerry, gen, timeout=a.timeout)
    else:
        r = run_engine(a.engine, out, cfg, layouts, api, files, steps, env, jerry, timeout=a.timeout)
    events, stray = parse_output(r.stdout)
    with open(os.path.join(out, "events.jsonl"), "w", encoding="utf-8") as f:
        for e in events:
            f.write(json.dumps(e, ensure_ascii=False) + "\n")
    logl = [fmt_event(e) for e in events if e.get("k") not in ("frame", "start", "end")]
    if stray:
        logl += ["[host stdout] " + s for s in stray]
    if r.stderr.strip():
        logl += ["[host stderr] " + s for s in r.stderr.splitlines()]
    with open(os.path.join(out, "sim.log"), "w", encoding="utf-8") as f:
        f.write("\n".join(lint_lines + logl) + "\n")
    fatal = [e for e in events if e.get("k") == "fatal"]
    end = [e for e in events if e.get("k") == "end"]
    if end:
        with open(os.path.join(out, "storage_out.json"), "w", encoding="utf-8") as f:
            json.dump(end[-1].get("storage", {}), f, indent=1, ensure_ascii=False)
    frames = [e for e in events if e.get("k") == "frame"]
    errors = [e for e in events if e.get("k") == "error"]
    print("sim: %s %d steps, %d events, %d errors, %.1fs (%s)" % (app_id, len(steps), len(events), len(errors),
                                                                   time.time() - t0, a.engine))
    for e in fatal:
        print("FATAL: " + e.get("error", ""))
    for e in errors[:10]:
        print("error: %s: %s" % (e.get("where"), e.get("error", "").splitlines()[0] if e.get("error") else ""))
    if r.returncode not in (0, None) and not fatal:
        print("host exit %s: %s" % (r.returncode, r.stderr.strip()[-2000:]))
        if r.returncode == 10 and a.engine == "jerry":
            print("  (exit 10 = JerryScript out of memory: build a bigger-heap host with "
                  "python -I scripts/jerry_build_win.py --heap 8192; snapshot runs then pick tools/jerry-win/bin-heap*/)")
    if a.no_render:
        for fr in frames:
            print("frame %02d %-28s %s" % (fr["i"], fr["cmd"][:28], fr["page"]))
        return 0 if not fatal else 3

    fr_r = FrameRenderer(primary, lay, scale=a.scale, extra_sources=extra_src)
    sheet = []
    for fr in frames:
        if not fr.get("running") or not fr.get("page"):
            img, notes = blank("(app closed)", "watch face / launcher"), []
        else:
            img, notes = fr_r.render(fr["page"], fr.get("ov"), dyn=fr.get("dyn"))
        pth = os.path.join(out, "step_%02d.png" % fr["i"])
        img.save(pth)
        sub = "t+%.1fs %s" % (fr.get("t", 0) / 1000.0, (fr.get("page") or "-").split("/")[-1])
        sheet.append((img, "%02d %s" % (fr["i"], fr["cmd"]), sub, fr.get("mark")))
        print("frame %02d %-30s -> %-28s %s%s" % (fr["i"], fr["cmd"][:30], fr.get("page") or "(closed)",
                                                 os.path.basename(pth), ("  [" + "; ".join(notes) + "]") if notes else ""))
    if sheet:
        contact_sheet(sheet, os.path.join(out, "contact.png"))
    print("out: %s (step_NN.png, contact.png, sim.log, events.jsonl, storage_out.json)" % out)
    return 0 if not fatal else 3


def cmd_lint(a):
    files = app_files(os.path.abspath(a.app))
    n = 0
    for name, p in files:
        with open(p, encoding="utf-8") as f:
            for line, sev, msg in lint_es5(f.read(), name):
                print("%s.js:%d: %s: %s" % (name, line, sev, msg))
                n += sev == "error"
    print("lint: %d file(s), %d error(s)" % (len(files), n))
    if a.compile_check:
        compile_check(files, a.jerry_bin)
    return 1 if n else 0


# ============================================================================================ faces
def cmd_face(a):
    import watch_sim_face as F                              # scripts/watch_sim_face.py
    return F.cmd_face(a)


# ============================================================================================ selftest
def selftest():
    fails = []

    def check(name, ok, extra=""):
        print("%-4s %s%s" % ("ok" if ok else "FAIL", name, ("  " + extra) if extra and not ok else ""))
        if not ok:
            fails.append(name)
    es6 = "let a = 1;\nconst b = () => 2;\nvar s = `x`;\nvar o = { f() { return 1; } };\nfunction g(a = 1) {}\n" \
          "for (var x of y) {}\nvar t = 'abc'.startsWith('a');\nf(a, b,);\n"
    got = lint_es5(es6)
    lines = {l for l, sev, m in got if sev == "error"}
    check("lint flags ES2015 syntax", lines >= {1, 2, 3, 4, 5, 6, 8}, str(got))
    check("lint warns ES2015 API", any(sev == "warn" and l == 7 for l, sev, m in got), str(got))
    ok5 = "var a = /=>/g, b = 'let x = 1', c = { get x() { return 1; }, y: function () {} };\n" \
          "if (a) { b(); } // const x\nvar r = x / y / z;\n"
    got = lint_es5(ok5)
    check("lint passes ES5", not [g for g in got if g[1] == "error"], str(got))
    check("steps parse", [s["cmd"] for s in parse_steps("show; tap btn_week; wait 2s; back; swipe up; bt off; notify Claude | hi",
                                                         ".", "x", 0)] ==
          ["show", "tap", "wait", "back", "swipe", "bt", "notify"])
    check("dur", dur_ms("1.5s") == 1500 and dur_ms("2m") == 120000 and dur_ms("250ms") == 250)
    check("subst", subst({"a": "@now-10", "b": ["@day"], "_doc": 1}, 1793533200000) ==
          {"a": 1793533190, "b": [int(dt.datetime.fromtimestamp(1793533200).strftime("%Y%m%d"))]})
    sample = os.path.join(REPO, "samples", "claude_usage")
    if os.path.isdir(sample) and shutil.which("node"):
        tmp = tempfile.mkdtemp(prefix="watchsim_st_")
        try:
            ns = argparse.Namespace(app=sample, output=tmp, steps="show; tap btn_week; tap row_2; back; back; tap btn_chat",
                                    inject=["usage=photo", "chat=chat"], storage=None, set=None, now=None, tz=None,
                                    settle=300, engine="node", compile_check=False, jerry_bin=None, no_render=True,
                                    scale=1.0, no_launch=False, resume_on_back=False, storage_async=False,
                                    service="run", log_reads=False, timeout=60, no_lint=False,
                                    real_libs=None)
            rc = cmd_run(ns)
            ev = [json.loads(l) for l in open(os.path.join(tmp, "events.jsonl"), encoding="utf-8")]
            fr = [e for e in ev if e["k"] == "frame"]
            pages = [f["page"] for f in fr]
            check("run claude_usage rc", rc == 0)
            check("navigation main->days->dayDetail->back->back->chat", pages == [
                "pages/main/main", "pages/days/days", "pages/dayDetail/dayDetail", "pages/days/days",
                "pages/main/main", "pages/chat/chat"], str(pages))
            ov = fr[0]["ov"]
            check("main values from the photo fixture", ov.get("lbl_big", {}).get("value") == "87" and
                  ov.get("lbl_footer", {}).get("value", "").startswith("PC offline"), json.dumps(ov)[:300])
            check("dayDetail Wednesday 39%", fr[2]["ov"].get("lbl_share", {}).get("value") == "39% of week" and
                  fr[2]["ov"].get("lbl_date", {}).get("value") == "Wed 28")
            check("no runtime errors", not [e for e in ev if e["k"] in ("error", "fatal")],
                  str([e for e in ev if e["k"] in ("error", "fatal")])[:500])
        finally:
            shutil.rmtree(tmp, ignore_errors=True)
    else:
        print("skip run checks (no node or no samples/claude_usage)")
    jerry = find_jerry("jerry")
    if os.path.isdir(sample) and jerry and shutil.which("node"):
        frames = {}
        for eng in ("node", "jerry"):
            tmp = tempfile.mkdtemp(prefix="watchsim_eng_")
            try:
                ns = argparse.Namespace(app=sample, output=tmp, steps="show; tap btn_week; tap row_2; back; back",
                                        inject=["usage=photo"], storage=None, set=None, now=None, tz="UTC",
                                        settle=300, engine=eng, compile_check=False, jerry_bin=None, no_render=True,
                                        scale=1.0, no_launch=False, resume_on_back=False, storage_async=False,
                                        service="run", log_reads=False, timeout=60, no_lint=False, real_libs=None)
                cmd_run(ns)
                frames[eng] = [json.loads(l)["ov"] for l in open(os.path.join(tmp, "events.jsonl"), encoding="utf-8")
                               if '"k": "frame"' in l]
            finally:
                shutil.rmtree(tmp, ignore_errors=True)
        check("node and jerry engines give identical frames", frames["node"] == frames["jerry"] and frames["node"])
    else:
        print("skip engine comparison (no jerry in %s)" % ", ".join(JERRY_DIRS))
    dial =os.path.join(REPO, "assets", "dials", "com.QC.bolt01.dial")
    if os.path.isfile(dial) and jerry and find_jerry("jerry-snapshot"):
        import watch_sim_face as F
        tmp = tempfile.mkdtemp(prefix="watchsim_face_")
        try:
            ns = argparse.Namespace(dial=dial, time="18:45:12", date="2026-12-21", data=["steps=6420,kcal=248"],
                                    aod=False, timelapse=None, panel=None, output=tmp, scale=1.0, boxes=False,
                                    set=None, jerry_bin=None, timeout=60)
            rc = F.cmd_face(ns)
            ev = [json.loads(l) for l in open(os.path.join(tmp, "events.jsonl"), encoding="utf-8")]
            ov = [e for e in ev if e["k"] == "frame"][-1]["ov"]
            want = {"H_S": "images/HOUR_1.png", "H_G": "images/HOUR_8.png", "M_S": "images/MINUTE_4.png",
                    "M_G": "images/MINUTE_5.png", "WEEK": "images/0WEEK_1.png", "STEP": "images/STEP_9.png",
                    "CALO": "images/CALO_7.png", "DISTAN": "4.35 KM"}
            check("face bolt01 runs its own JS (time, weekday, goals, distance)",
                  rc == 0 and all((ov.get(k) or {}).get("value") == v for k, v in want.items()),
                  str({k: ov.get(k) for k in want}))
        finally:
            shutil.rmtree(tmp, ignore_errors=True)
    else:
        print("skip face check (no assets/dials/com.QC.bolt01.dial or no jerry)")
    sport = os.path.join(REPO, "watch-dump", "system", "apps", "com.realthread.Sport", "app.prc")
    if os.path.isfile(sport) and sim_jerry_dir():
        # the stock Sport app (compiled, lazy snapshots, real SDK libs): list -> Weightlifting -> countdown ->
        # in-workout page with mocked HR / kcal -> swipe to the HR-zone page -> top key = pause float page
        tmp = tempfile.mkdtemp(prefix="watchsim_sport_")
        try:
            ns = argparse.Namespace(app=sport, output=tmp, steps="show; tap 1startWeightlifting; tap start_btn; wait 4s; "
                                    "fire service.health.subscribeValueChange heartrate.value {\"changevalue\":{\"hrValue\":121}}; "
                                    "dcm sports/sports.consumption=4; swipe up; fire system.keypad.subscribe "
                                    "{\"type\":0,\"value\":1}",
                                    inject=[], storage=os.path.join(SIM, "fixtures", "sport", "storage.json"), set=None,
                                    now=None, tz="UTC", settle=300, engine="jerry", compile_check=False, jerry_bin=None,
                                    no_render=True, scale=1.0, no_launch=False, resume_on_back=False,
                                    storage_async=False, service="run", log_reads=False, timeout=120, no_lint=True,
                                    real_libs="all", lazy="auto")
            cmd_run(ns)
            ev = [json.loads(l) for l in open(os.path.join(tmp, "events.jsonl"), encoding="utf-8")]
            fr = [e for e in ev if e["k"] == "frame"]
            pages = [f.get("page") for f in fr]
            ov = fr[5]["ov"] if len(fr) > 5 else {}
            check("Sport: list -> prestart -> countdown -> workout -> pause",
                  pages[:4] == ["pages/mainWindow/mainWindow", "pages/movingPreparePage/movingPreparePage",
                                "pages/startPage/startPage", "pages/newMovingPage/newMovingPage"] and
                  pages[-1] == "pages/movingEventControl/movingEventControl", str(pages))
            check("Sport: HR and kcal reach the workout page", (ov.get("data_lab_01") or {}).get("value") == 121 and
                  str((ov.get("data_lab_03") or {}).get("value")) == "4", json.dumps({k: ov.get(k) for k in
                                                                                   ("data_lab_01", "data_lab_03")}))
            check("Sport: swipe up pages card2 to the HR-zone panel",
                  (fr[6]["ov"].get("moving_data_panel03") or {}).get("visible") is True if len(fr) > 6 else False)
            check("Sport: no runtime errors", not [e for e in ev if e["k"] in ("error", "fatal")],
                  str([e for e in ev if e["k"] in ("error", "fatal")])[:500])
        finally:
            shutil.rmtree(tmp, ignore_errors=True)
    else:
        print("skip Sport check (no watch-dump Sport app.prc or no heap-variant jerry: jerry_build_win.py --heap 8192)")
    print("selftest: %s" % ("FAILED " + ", ".join(fails) if fails else "all ok"))
    return 1 if fails else 0


# ============================================================================================ main
def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0], formatter_class=argparse.RawDescriptionHelpFormatter,
                                 epilog=__doc__.split("\n", 2)[2] if __doc__ else "")
    ap.add_argument("--selftest", action="store_true")
    sub = ap.add_subparsers(dest="cmd")

    r = sub.add_parser("run", help="run an app source tree through steps and render every frame")
    r.add_argument("app")
    r.add_argument("--steps", default="show", help="'show; tap btn_week; back' (see module doc), or @FILE: one step a "
                   "line, '#' comments")
    r.add_argument("--steps-file", help="file with one step per line")
    r.add_argument("-o", "--output", help="output dir (default APP/out/sim)")
    r.add_argument("--inject", action="append", help="NAME=FILE|fixture|JSON; NAME = usage|chat|chatstate|raw|"
                                                       "heartbeat or a raw systemStorage key")
    r.add_argument("--storage", help="JSON file {key: value} to seed systemStorage (e.g. a previous storage_out.json)")
    r.add_argument("--set", action="append", help="KEY=STRING systemStorage seed")
    r.add_argument("--now", help="sim clock start: ISO ('2026-12-09T12:00:00Z'; no zone = --tz/local) or epoch")
    r.add_argument("--tz", help="time zone of the simulated watch, e.g. America/New_York, Asia/Kolkata, UTC")
    r.add_argument("--settle", type=int, default=300, help="virtual ms run after each step before the frame (300)")
    r.add_argument("--engine", choices=("node", "jerry"), default="node")
    r.add_argument("--jerry-bin", help="dir or path of jerry / jerry-snapshot (default tools/jerry-win/bin, $JERRY_BIN)")
    r.add_argument("--compile-check", action="store_true", help="also compile every .js with jerry-snapshot --strict")
    r.add_argument("--no-render", action="store_true")
    r.add_argument("--no-lint", action="store_true", help="run even when the ES5 lint finds errors")
    r.add_argument("--no-launch", action="store_true")
    r.add_argument("--scale", type=float, default=1.0)
    r.add_argument("--resume-on-back", action="store_true", help="call onResume (after onShow) on navigateBack")
    r.add_argument("--storage-async", action="store_true", help="fire systemStorage.onChange after the handler")
    r.add_argument("--service", choices=("run", "fail", "silent"), default="run",
                   help="app.serviceStart behaviour: run the service / call fail / do nothing")
    r.add_argument("--log-reads", action="store_true", help="log systemStorage.getItem too")
    r.add_argument("--timeout", type=int, default=60)
    r.add_argument("--real-libs", help="snapshot apps: run these real /system/lib/js snapshots instead of mocks "
                                       "(comma list, or 'all'), e.g. touch,transitions,timeFormat")
    r.add_argument("--lazy", choices=("auto", "on", "off"), default="auto",
                   help="snapshot apps: run each file when it is required / launched / navigated to, as the watch "
                        "does (needs a jerry with simLoadSnapshot: jerry_build_win.py --heap N). auto = when the "
                        "host has it; off = all files up front with the stock tools/jerry-win/bin")

    f = sub.add_parser("face", help="render a watch face (.dial) at given times/data")
    f.add_argument("dial")
    f.add_argument("--time", default=None, help="HH:MM[:SS] (default 10:09:30)")
    f.add_argument("--date", default=None, help="YYYY-MM-DD (default today)")
    f.add_argument("--data", action="append", help="steps=8421,hr=72,battery=80,kcal=310,distance=5.2,...")
    f.add_argument("--aod", action="store_true", help="always-on (mainoff) panel")
    f.add_argument("--timelapse", help="comma list of HH:MM, or N = N evenly spaced times over a day")
    f.add_argument("--panel", help="panel name override")
    f.add_argument("-o", "--output", help="output PNG (single) or dir (timelapse)")
    f.add_argument("--scale", type=float, default=1.0)
    f.add_argument("--boxes", action="store_true")
    f.add_argument("--set", action="append", help="raw widget override ID[.PROP]=VALUE (screen_render --data)")
    f.add_argument("--jerry-bin", help="dir or path of jerry / jerry-snapshot (default tools/jerry-win/bin)")
    f.add_argument("--timeout", type=int, default=60)

    li = sub.add_parser("lint", help="ES5.1 check of an app's sources")
    li.add_argument("app")
    li.add_argument("--compile-check", action="store_true")
    li.add_argument("--jerry-bin")
    a = ap.parse_args(argv)
    if a.selftest:
        return selftest()
    try:
        if a.cmd == "run":
            if a.steps_file:
                with open(a.steps_file, encoding="utf-8") as fh:
                    a.steps = fh.read()
            return cmd_run(a)
        if a.cmd == "face":
            return cmd_face(a)
        if a.cmd == "lint":
            return cmd_lint(a)
    except (SimError, SR.RenderError) as e:
        print("error: %s" % e)
        return 2
    ap.print_help()
    return 2


if __name__ == "__main__":
    sys.exit(main())
