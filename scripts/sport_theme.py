#!/usr/bin/env python3
"""sport_theme.py - ONE com.realthread.Sport app.prc that looks stock or monochrome, chosen by a system flag.

Offline only: reads the stock Exercise app (watch-dump/system/apps/com.realthread.Sport/app.prc), writes a new
app.prc with the SAME id. It never talks to the watch. Background and the dark spec: docs/exercise-theme.md.

The flag (contract with the Settings toggle "Dark mode for exercises"):
    systemStorage.getItem('sports.darkMode') == 1  -> dark, anything else (0, missing, undefined, error) = stock
(the free global stock modules/eventControl.js reads 'screen.exercise_on_mode' with; loose == so the string '1'
also counts). It is read ONCE, when the app's first module
needs it (app start); switching while the app runs takes effect at the next app start.

Mechanism (every edit to a stock file is an equal-length literal patch; new code is three tiny modules):
  * The stock files all stay in the container under their own names, byte-identical (service/, app.json,
    values/, every page, panel, image, module). Only app.js and the modules listed below are replaced by
    "dispatchers"; their stock bytes move to modulec/<name>.js unchanged.
  * A second, monochrome page set lives beside the stock one: every pages/<p>/<p>.{js,pld} has a twin
    pagem/<p>/<p>.{js,pld}, every panels/<x>.pld a twin panelm/<x>.pld, every images... image a twin imagem...
    The twins are the exercise_mono "dark" recolour of the stock file, plus equal-length renames of the path
    literals inside them (pages/ -> pagem/, panels/ -> panelm/, images -> imagem), so a dark page only ever
    navigates to dark pages and draws dark images/panels. A twin that equals its stock file shares its blob
    (an extra table entry, no extra bytes).
  * Names of ~330 stock images are not known (built at run time), but the twin's name differs from the stock
    name in ONE character at a known index, and the CR table's field4 gives every entry's name length, so the
    twin's BKDR-131 hash is computed without the name: h' = h + (c' - c) * 131^(n-1-i) mod 2^32.
  * app.js (new):        require(theme.dark ? '/modulem/app' : '/modulec/app')   (stock app code / its dark twin;
                          the twin differs only in App({page: 'pagem/mainWindow/mainWindow'}) and one image path)
  * modules/<X>.js (new): module.exports = require(theme.dark ? '/modulem/X' : '/modulec/X')  for each module
                          whose dark twin differs (colours, page/panel/image paths). One instance per run, so app
                          code, stock pages and dark pages share the same module state.
  * modules/sportTheme.js (new): reads the flag once, exports {dark: 0|1}. Any error -> 0 (stock).

Usage:
  python -I scripts/sport_theme.py build [SRC.prc] OUTDIR [--jerry-snapshot EXE]
      writes OUTDIR/app.prc, OUTDIR/app.json (stock bytes), OUTDIR/report.json, OUTDIR/sim_stock/ and
      OUTDIR/sim_theme/ (every table entry materialised under its name, for scripts/watch_sim.py run DIR)
  python -I scripts/sport_theme.py materialize X.prc DIR      same "every entry a file" view of any container
"""
import hashlib
import json
import os
import shutil
import struct
import subprocess
import sys
import tempfile
import zlib

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
sys.path.insert(0, HERE)
import exercise_mono as em  # noqa: E402
import prc_tool  # noqa: E402
import snap_disasm  # noqa: E402

DEFAULT_SRC = os.path.join(REPO, "watch-dump", "system", "apps", "com.realthread.Sport", "app.prc")
JERRY_SNAPSHOT = os.path.join(REPO, "tools", "jerry-win", "bin", "jerry-snapshot.exe")
FLAG_KEY = "sports.darkMode"
M32 = 0xFFFFFFFF

# (stock prefix of the runtime name, twin prefix, index of the one changed character)
TWINS = (("pages/", "pagem/", 4), ("panels/", "panelm/", 5), ("images", "imagem", 5))
STOCK_DIR, DARK_DIR = "modulec", "modulem"          # stock bytes of replaced files / their dark twins

THEME_JS = r"""(function () {
  // sports.darkMode: 1 = dark (monochrome) exercise screens, anything else = stock colours.
  // Written by the Settings toggle into the global systemStorage, read the way modules/eventControl.js reads
  // 'screen.exercise_on_mode'. Missing key -> undefined / 'undefined' -> stock.
  var dark = 0;
  try {
    if (systemStorage.getItem('%s') == 1) { dark = 1; }
  } catch (e) {
    dark = 0;
  }
  module.exports = { dark: dark };
  return module.exports;
})();
""" % FLAG_KEY

APP_JS = r"""(function () {
  require(require('/modules/sportTheme').dark ? '/%s/app' : '/%s/app');
})();
""" % (DARK_DIR, STOCK_DIR)

DISPATCH_JS = r"""(function () {
  module.exports = require(require('/modules/sportTheme').dark ? '/%s/%%s' : '/%s/%%s');
  return module.exports;
})();
""" % (DARK_DIR, STOCK_DIR)


def recompress(pgf):
    """Same PGF, LZ4 block re-encoded with python-lz4 high compression when that is smaller (exercise_mono's
    pure-Python encoder is greedy). Decoded back with pld_tool's decoder before it is accepted."""
    try:
        import lz4.block as L4
    except ImportError:
        return pgf
    import pld_tool
    L, raw = em.pgf_raw(pgf)
    if not L["lz4"]:
        return pgf
    comp = L4.compress(raw, mode="high_compression", compression=12, store_size=False)
    if len(comp) >= L["data_end"] - L["data_at"] or pld_tool.lz4_block_decompress(comp, len(raw)) != raw:
        return pgf
    head = bytearray(pgf[:L["data_at"]])
    struct.pack_into("<I", head, L["csz_at"], len(comp))
    return bytes(head) + comp + pgf[L["data_end"]:]


def twin_hash(h, n, idx, old, new):
    """BKDR-131 hash of a name of length n whose char at idx changes from old to new."""
    return (h + (ord(new) - ord(old)) * pow(131, n - 1 - idx, 1 << 32)) & M32


def compile_js(src_text, exe):
    with tempfile.TemporaryDirectory() as td:
        src = os.path.join(td, "in.js")
        out = os.path.join(td, "out.js")
        with open(src, "w", encoding="utf-8", newline="\n") as f:
            f.write(src_text)
        r = subprocess.run([exe, "generate", "--strict", "-o", out, src], capture_output=True, text=True)
        if r.returncode != 0 or not os.path.isfile(out):
            raise SystemExit("jerry-snapshot failed (rc %d): %s%s" % (r.returncode, r.stdout, r.stderr))
        b = open(out, "rb").read()
    info = prc_tool.snapinfo(b)
    if info["version"] != 17 or info["global_flags"] not in (0x100, 0x101):
        raise SystemExit("compiled snapshot has version %s flags %#x (watch needs v17, 0x100/0x101)"
                         % (info["version"], info["global_flags"]))
    return b


# ---------------------------------------------------------------------------------------------- literal renames
class Renamer(object):
    """Equal-length path renames inside the dark twins. A full path is renamed only when its target is in this
    container (pages/panels/images of OTHER containers, e.g. customPanels' panels/titlePanel, stay)."""

    def __init__(self, hashes):
        self.H = hashes

    def map(self, s):
        H, b = self.H, prc_tool.bkdr131
        if s.startswith("pages/"):
            if s == "pages/" or b(s + ".js") in H:
                return "pagem/" + s[6:]
        elif s.startswith("panels/"):
            if s == "panels/" or b(s + ".pld") in H:
                return "panelm/" + s[7:]
        elif s.startswith("images/") or s.startswith("imagesdrainage/"):
            if not s.endswith(".png") or b(s) in H:
                return "imagem" + s[6:]
        return s

    def js(self, b, log, what):
        s = snap_disasm.Snap(b)
        d = bytearray(b)
        for off, kind, val in s.literal_table():
            if kind != "str":
                continue
            p = s.lit_off + off
            n = struct.unpack_from("<H", d, p)[0]
            try:
                txt = bytes(d[p + 2:p + 2 + n]).decode("utf-8")
            except UnicodeDecodeError:
                continue
            new = self.map(txt)
            if new != txt:
                nb = new.encode("utf-8")
                assert len(nb) == n
                d[p + 2:p + 2 + n] = nb
                log.append({"file": what, "kind": "js-path", "from": txt, "to": new})
        out = bytes(d)
        snap_disasm.Snap(out)
        return out

    def pld(self, b, log, what):
        d = bytearray(b)
        for wid, t, pid, k, off, v in em.pld_walk(b):
            spots = []
            if k == "s":
                spots.append(off)
            elif k == "l":
                q = off + 2
                for _ in range(struct.unpack_from("<H", b, off)[0]):
                    spots.append(q)
                    q += 2 + struct.unpack_from("<H", b, q)[0]
            for q in spots:
                ln = struct.unpack_from("<H", b, q)[0]
                txt = b[q + 2:q + 2 + ln].decode("utf-8")
                new = self.map(txt)
                if new != txt:
                    d[q + 2:q + 2 + ln] = new.encode("utf-8")
                    log.append({"file": what, "kind": "pld-path", "widget": wid, "from": txt, "to": new})
        if bytes(d) == b:
            return b
        struct.pack_into("<I", d, 12, zlib.crc32(bytes(d[32:])) & M32)
        out = bytes(d)
        if [e[:5] for e in em.pld_walk(out)] != [e[:5] for e in em.pld_walk(b)]:
            raise AssertionError("PLB structure changed after path patch: %s" % what)
        return out


# ---------------------------------------------------------------------------------------------- build
def _pool_entries(info):
    """default table in pool (field4) order -> [(entry, name length)]; length from the field4 deltas."""
    L = info["locales"][0]
    es = sorted(L["entries"], key=lambda e: e["field4"])
    out = []
    for i, e in enumerate(es):
        plen = es[i + 1]["field4"] - e["field4"] - 1 if i + 1 < len(es) else None
        out.append((e, plen))
    return out


def build(src, outdir, exe=JERRY_SNAPSHOT):
    os.makedirs(outdir, exist_ok=True)
    work = os.path.join(outdir, "_work")
    orig, mono = os.path.join(work, "orig"), os.path.join(work, "mono")
    data = open(src, "rb").read()
    if os.path.exists(orig):
        shutil.rmtree(orig)
    man = prc_tool.unpack(src, orig)
    if prc_tool.pack(orig) != data:
        raise SystemExit("unpack/pack of the source is not byte-exact; refusing to build")
    cmap = em.ColorMap("dark")
    mrep = em.convert_tree(orig, mono, cmap, "opaque", None, False)
    if mrep["skipped"]:
        raise SystemExit("exercise_mono skipped files: %s" % mrep["skipped"])

    info = prc_tool.parse_prc(data)
    locales = [L["name"] for L in info["locales"]]
    blob_of = {}                                     # (off,size) -> manifest blob
    for b in man["blobs"]:
        blob_of[(b["offset"], b["size"])] = b
    H = {e["hash"] for L in info["locales"] for e in L["entries"]}
    ren = Renamer(H)
    rep = {"source": {"path": src, "bytes": len(data), "sha1": hashlib.sha1(data).hexdigest()},
           "flag": {"api": "global systemStorage.getItem", "key": FLAG_KEY, "dark_when": "== 1"},
           "renames": [], "twins": {"pages": 0, "panels": 0, "images": 0, "shared_blob": 0, "own_blob": 0},
           "skipped_no_twin": [], "dispatched": [], "new_files": {}}

    pool = _pool_entries(info)
    nm_of = {int(x["hash"], 16): x["name"] for x in man["locales"]["default"]["entries"]}

    # class of every default entry: by its name, or (unknown name) by the names around it in pool order (the pool
    # is sorted by name, so an unknown entry between two names that share a prefix has that prefix too)
    seq = [(e, plen, nm_of.get(e["hash"])) for e, plen in pool]
    known_idx = [i for i, (_, _, nm) in enumerate(seq) if nm]

    def neighbours(i):
        prv = max((k for k in known_idx if k < i), default=None)
        nxt = min((k for k in known_idx if k > i), default=None)
        return (seq[prv][2] if prv is not None else None), (seq[nxt][2] if nxt is not None else None)

    stock_bytes = {}
    for e, plen, nm in seq:
        stock_bytes[e["hash"]] = data[e["off"]:e["off"] + e["size"]]

    def file_of(root, e):
        b = blob_of[(e["off"], e["size"])]
        return os.path.join(root, *b["path"].split("/"))

    twin_rows = []
    for i, (e, plen, nm) in enumerate(seq):
        if nm is not None:
            cls_name = nm
        else:
            a, z = neighbours(i)
            cls_name = None
            for pre, _, _ in TWINS:
                if a and z and a.startswith(pre) and z.startswith(pre):
                    cls_name = pre
        tw = next(((pre, new, idx) for pre, new, idx in TWINS if cls_name and cls_name.startswith(pre)), None)
        if tw is None:
            if nm is None:
                blob = stock_bytes[e["hash"]]
                if blob[:4] in (b"PGF\0", b"PLB\0", b"JRRY"):
                    rep["skipped_no_twin"].append({"hash": "%08x" % e["hash"], "type": prc_tool.magic_type(blob),
                                                   "between": list(neighbours(i))})
            continue
        pre, new, idx = tw
        is_res = pre == "images"
        n = len(nm.encode()) if nm else (plen - 4 if is_res else plen)
        h2 = twin_hash(e["hash"], n, idx, pre[idx], new[idx])
        nm2 = (new + nm[len(pre):]) if nm else None
        if nm2 is not None and prc_tool.bkdr131(nm2) != h2:
            raise AssertionError("twin hash mismatch for %s" % nm)
        if h2 in H:
            raise SystemExit("twin hash %08x of %s collides with an existing entry" % (h2, nm or "%08x" % e["hash"]))
        stock = stock_bytes[e["hash"]]
        mono_b = open(file_of(mono, e), "rb").read()
        log = []
        what = nm2 or "%08x" % h2
        if mono_b[:4] == b"JRRY":
            mono_b = ren.js(mono_b, log, what)
        elif mono_b[:4] == b"PLB\0":
            mono_b = ren.pld(mono_b, log, what)
        elif mono_b[:4] == b"PGF\0" and mono_b != stock:
            mono_b = recompress(mono_b)
        rep["renames"].extend(log)
        kind = {"pages/": "pages", "panels/": "panels", "images": "images"}[pre]
        rep["twins"][kind] += 1
        share = mono_b == stock
        rep["twins"]["shared_blob" if share else "own_blob"] += 1
        twin_rows.append({"hash": h2, "name": nm2, "len": n, "is_res": is_res, "blob": None if share else mono_b,
                          "share_of": e["hash"] if share else None, "stock_hash": e["hash"], "new": new, "pre": pre,
                          "idx": idx})
        H.add(h2)

    # modules / app.js: dispatch when the dark twin (colours + path renames) differs from stock
    svc_lits = set()
    for e, plen, nm in seq:
        if nm and nm.startswith("service/") and stock_bytes[e["hash"]][:4] == b"JRRY":
            svc_lits |= {v for _o, k, v in snap_disasm.Snap(stock_bytes[e["hash"]]).literal_table() if k == "str"}
    replaced = {}             # name -> new bytes (dispatcher)
    extra = {}                # new name -> bytes
    for e, plen, nm in seq:
        if not nm or not (nm == "app.js" or (nm.startswith("modules/") and nm.endswith(".js"))):
            continue
        stock = stock_bytes[e["hash"]]
        log = []
        mono_b = ren.js(open(file_of(mono, e), "rb").read(), log, nm)
        if mono_b == stock:
            continue
        base = nm[:-3].split("/")[-1]
        if nm != "app.js" and ("modules/" + base in svc_lits or "/modules/" + base in svc_lits):
            raise SystemExit("%s is required by the service and would change; refusing" % nm)
        rep["renames"].extend(log)
        cdiff = [x for x in mrep["scripts"].get(nm, []) if x.get("kind") in ("color-string", "glow-background-removed")
                 or (x.get("kind") == "number-color?" and x.get("patched"))]
        extra["%s/%s.js" % (STOCK_DIR, base)] = stock
        extra["%s/%s.js" % (DARK_DIR, base)] = mono_b
        src_js = APP_JS if nm == "app.js" else DISPATCH_JS % (base, base)
        replaced[nm] = compile_js(src_js, exe)
        rep["dispatched"].append({"file": nm, "stock_copy": "%s/%s.js" % (STOCK_DIR, base),
                                  "dark_copy": "%s/%s.js" % (DARK_DIR, base),
                                  "colour_edits": len(cdiff), "path_edits": len(log)})
        rep["new_files"][nm] = {"source": src_js, "bytes": len(replaced[nm])}
    extra["modules/sportTheme.js"] = compile_js(THEME_JS, exe)
    rep["new_files"]["modules/sportTheme.js"] = {"source": THEME_JS, "bytes": len(extra["modules/sportTheme.js"])}
    for k in extra:
        if prc_tool.bkdr131(k) in H:
            raise SystemExit("new file %s collides with an existing hash" % k)

    # ------------------------------------------------------------------ assemble (own writer: unknown names)
    # pool order: code files by name, then resources by 'res/'+name (docs/prc-format.md section 5). Unknown names
    # keep their slot after the previous known name; a twin sorts where its renamed name would.
    def key_of(nm, prev_key, i):
        return nm if nm is not None else prev_key + "\x7f%05d" % i

    rows = []                 # (code?, sortkey, hash, name, pool name length, blobkey)
    blobs = {}                # blobkey -> bytes
    prev = {True: "", False: ""}
    stock_key = {}
    for i, (e, plen, nm) in enumerate(seq):
        b = stock_bytes[e["hash"]]
        is_code = (nm is not None and not prc_tool.is_resource(nm)) or (nm is None and b[:4] in (b"JRRY", b"PLB\0"))
        pk = prc_tool.pool_name(nm) if nm is not None else None
        k = key_of(pk, prev[is_code], i)
        prev[is_code] = k
        stock_key[e["hash"]] = k
        bk = ("stock", e["hash"])
        if nm in replaced:
            bk = ("new", nm)
            blobs[bk] = replaced[nm]
        else:
            blobs[bk] = b
        ln = len(pk.encode()) if pk is not None else plen
        rows.append((is_code, k, e["hash"], nm, ln, bk))
    for t in twin_rows:
        sk = stock_key[t["stock_hash"]]
        cut = len("res/") if t["is_res"] else 0
        k2 = sk[:cut + t["idx"]] + t["new"][t["idx"]] + sk[cut + t["idx"] + 1:]
        bk = ("stock", t["share_of"]) if t["share_of"] is not None else ("twin", t["hash"])
        if t["blob"] is not None:
            blobs[bk] = t["blob"]
        ln = (t["len"] + 4) if t["is_res"] else t["len"]
        rows.append((not t["is_res"], k2, t["hash"], t["name"], ln, bk))
    for nm2, b in extra.items():
        bk = ("new", nm2)
        blobs[bk] = b
        rows.append((True, nm2, prc_tool.bkdr131(nm2), nm2, len(nm2.encode()), bk))
    rows.sort(key=lambda r: (0 if r[0] else 1, r[1].encode("utf-8", "surrogatepass")))

    # locale overrides (values/fonts.xml, values/strings.bin): same blobs as the source
    def_ref = {e["hash"]: (e["off"], e["size"]) for e in info["locales"][0]["entries"]}
    ents = {}
    ov_blobs = {}
    for li, L in enumerate(info["locales"]):
        ov = {e["hash"]: e for e in L["entries"] if (e["off"], e["size"]) != def_ref.get(e["hash"])}
        row = []
        for is_code, k, h, nm, ln, bk in rows:
            if h in ov:
                e = ov[h]
                okey = (L["name"], h)
                ov_blobs[okey] = data[e["off"]:e["off"] + e["size"]]
                pn = prc_tool.pool_name(nm, L["name"]) if nm else "x" * ln
                row.append((h, nm or "#%08x" % h, pn, okey))
            else:
                row.append((h, nm or "#%08x" % h, "x" * ln, (locales[0], bk)))
        ents[L["name"]] = row
    base_blobs = {(locales[0], bk): b for bk, b in blobs.items()}
    out = prc_tool._assemble(locales, ents, base_blobs, ov_blobs)
    out_prc = os.path.join(outdir, "app.prc")
    with open(out_prc, "wb") as f:
        f.write(out)
    shutil.copyfile(os.path.join(os.path.dirname(src), "app.json"), os.path.join(outdir, "app.json"))

    rep["output"] = {"path": out_prc, "bytes": len(out), "sha1": hashlib.sha1(out).hexdigest(),
                     "entries_per_locale": len(rows)}
    rep["checks"] = verify(data, out, rep, replaced, nm_of)
    rep["mono_report"] = {"images": len(mrep["images"]), "layouts": len(mrep["layouts"]),
                          "layout_colour_props": sum(len(v) for v in mrep["layouts"].values()),
                          "scripts": {k: v for k, v in mrep["scripts"].items()}}
    with open(os.path.join(outdir, "report.json"), "w", encoding="utf-8") as f:
        json.dump(rep, f, indent=1, default=lambda o: o.hex() if isinstance(o, bytes) else str(o))
    materialize(src, os.path.join(outdir, "sim_stock"))
    materialize(out_prc, os.path.join(outdir, "sim_theme"), extra_names=_names_for(rep, twin_rows, extra, nm_of))
    print("wrote %s  %d bytes (source %d), %d entries per locale" % (out_prc, len(out), len(data), len(rows)))
    print("  twins: %s" % rep["twins"])
    print("  dispatched: %s" % ", ".join(d["file"] for d in rep["dispatched"]))
    print("  path renames in twins: %d   no-twin (name and prefix unknown): %d"
          % (len(rep["renames"]), len(rep["skipped_no_twin"])))
    for k, v in rep["checks"].items():
        print("  check %-40s %s" % (k, v))
    return rep


def _names_for(rep, twin_rows, extra, nm_of):
    names = dict(nm_of)
    for t in twin_rows:
        if t["name"]:
            names[t["hash"]] = t["name"]
    for k in extra:
        names[prc_tool.bkdr131(k)] = k
    return names


# ---------------------------------------------------------------------------------------------- verify
def verify(src_data, out_data, rep, replaced, nm_of):
    res = {}
    si, oi = prc_tool.parse_prc(src_data), prc_tool.parse_prc(out_data)
    res["locales same order"] = [L["name"] for L in si["locales"]] == [L["name"] for L in oi["locales"]]
    for L in oi["locales"]:
        hs = [e["hash"] for e in L["entries"]]
        if hs != sorted(hs) or len(set(hs)) != len(hs):
            res["table sorted+unique " + L["name"]] = False
    ok_same = ok_all = 0
    diff = []
    by_out = [{e["hash"]: out_data[e["off"]:e["off"] + e["size"]] for e in L["entries"]} for L in oi["locales"]]
    for li, L in enumerate(si["locales"]):
        for e in L["entries"]:
            ok_all += 1
            b = src_data[e["off"]:e["off"] + e["size"]]
            o = by_out[li].get(e["hash"])
            nm = nm_of.get(e["hash"])
            if o == b:
                ok_same += 1
            elif nm not in replaced:
                diff.append(nm or "%08x" % e["hash"])
    res["stock entries kept byte-identical (all locales)"] = "%d/%d; replaced by dispatchers: %s" % (
        ok_same, ok_all, sorted(replaced))
    res["unexpected stock changes"] = diff or "none"
    # service/ and app.json byte-identical
    svc = []
    for e in si["locales"][0]["entries"]:
        nm = nm_of.get(e["hash"])
        if nm and (nm.startswith("service/") or nm == "app.json"):
            svc.append("%s %s" % (nm, "identical" if by_out[0].get(e["hash"]) == src_data[e["off"]:e["off"] + e["size"]]
                                   else "DIFFERENT"))
    res["service/ + app.json"] = svc
    res["parse"] = em.verify_package(out_data)
    # every renamed full path resolves in the new container
    H = set(by_out[0])
    bad = []
    for r in rep["renames"]:
        t = r["to"]
        if t.endswith("/"):
            continue
        if t.startswith("pagem/"):
            ok = prc_tool.bkdr131(t + ".js") in H and prc_tool.bkdr131(t + ".pld") in H
        elif t.startswith("panelm/"):
            ok = prc_tool.bkdr131(t + ".pld") in H
        elif t.endswith(".png"):
            ok = prc_tool.bkdr131(t) in H
        else:
            continue
        if not ok:
            bad.append(t)
    res["renamed full paths resolve"] = "all %d" % len(rep["renames"]) if not bad else bad
    return res


# ---------------------------------------------------------------------------------------------- materialise
def materialize(prc, outdir, locale="en-US", extra_names=None):
    """Every entry of one locale table (default + that locale's overrides, what the watch would see) as a file
    under its name (unknown names: %08x.bin, the form screen_render/watch_sim look up by hash); app.json too."""
    data = open(prc, "rb").read()
    info = prc_tool.parse_prc(data)
    tables = {L["name"]: L for L in info["locales"]}
    table = tables.get(locale) or info["locales"][0]
    extra = prc_tool._candidate_names(data, info)
    extra.update(extra_names or {})
    if os.path.exists(outdir):
        shutil.rmtree(outdir)
    os.makedirs(outdir)
    n = 0
    for e in table["entries"]:
        nm = prc_tool.name_for(e["hash"], extra)
        rel = nm if nm and prc_tool.bkdr131(nm) == e["hash"] else "%08x.bin" % e["hash"]
        fp = os.path.join(outdir, *rel.split("/"))
        os.makedirs(os.path.dirname(fp), exist_ok=True)
        with open(fp, "wb") as f:
            f.write(data[e["off"]:e["off"] + e["size"]])
        n += 1
    return n


def main(argv):
    if not argv or argv[0] in ("-h", "--help"):
        print(__doc__)
        return 0
    exe = JERRY_SNAPSHOT
    if "--jerry-snapshot" in argv:
        i = argv.index("--jerry-snapshot")
        exe = argv[i + 1]
        argv = argv[:i] + argv[i + 2:]
    if argv[0] == "build" and len(argv) in (2, 3):
        src, out = (argv[1], argv[2]) if len(argv) == 3 else (DEFAULT_SRC, argv[1])
        build(src, out, exe)
        return 0
    if argv[0] == "materialize" and len(argv) == 3:
        print(materialize(argv[1], argv[2]), "files")
        return 0
    print(__doc__)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
