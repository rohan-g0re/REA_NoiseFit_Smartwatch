#!/usr/bin/env python3
"""app_build.py - build an installable PersimWear (JerryScript) user app for the Noise ColorFit Pro 6 Max.

    python scripts/app_build.py SRC_DIR [--jerry-snapshot PATH] [-o OUT_DIR|OUT.prc] [--bin] [--no-compile]
    python scripts/app_build.py --selftest     # offline; green without jerry-snapshot and without a watch dump

Tags: [C] confirmed from bytes/code, [I] inferred, [?] open.

What the watch installs [C docs/install-container.md 0-1]: the install package IS the app's `app.prc`, a bare CR v1
container (docs/prc-format.md) with app.json and images/<icon> stored inside it as hashed entries. No ZIP (a ZIP was
rejected live with user_app_install ret 2 "package not valid", docs/cloud-brief-run10.md:101-113 [C]), no outer
wrapper. The launcher's own installer hook pushes `/download/simulation/apps/app.prc` to app.appInstall [C launcher
modules/widgetShowMgmt.js, install-container.md 1.1]; the firmware then deploys app.json (re-printed with 4-space
indent), app.prc and the icon (byte copy of images/<icon>) into /user/apps/<id>/ [C install-container.md 1.2].

Outputs (SRC/out/ unless -o):
    <id>.prc   primary install artifact (rank 1: push as /download/<id>.prc)
    app.prc    identical bytes, alternate name (rank 2: the launcher hook's literal filename)
    <id>.bin   only with --bin: rank-3 outer CR v1 of {app.json, <icon>, app.prc} [I unlikely, install-container.md 0]
    snap/      compiled snapshots cache (same relative paths) + _sources.json; reused when no compiler is found

Source tree -> container entries (layout convention: docs/prc-format.md 9, docs/watch-app-api.md):
    *.js                      -> compiled with `jerry-snapshot generate --strict -o OUT IN.js`, stored under the
                                 same path (app.js, pages/<P>/<P>.js, modules/<m>.js, service/<s>.js) [C every
                                 shipped .js entry is a JRRY v17 snapshot, prc-format.md 7]. A .js that already
                                 starts with 'JRRY' is taken as a precompiled snapshot (used by the repack proof).
                                 Each snapshot must be JRRY, version 17, global_flags 0x100 or 0x101 [C
                                 docs/jerry-toolchain.md 2: the loader rejects anything else].
    <P>.layout.json           -> <P>.pld via scripts/pld_tool.py build_pld_from_json (PLB\\0 binary) [C format
                                 watch-app-api.md 5]; a prebuilt .pld is copied as-is.
    values/strings.json       -> values/strings.bin via prc_tool.build_strings (djb2-xor keyed table) [C
                                 prc-format.md 8]. Flat {key: text}, or {"default": {...}, "<locale>": {...}}.
    app.json                  -> parsed, validated and re-serialised in the system apps' in-prc style (2-space
                                 indent, scalar arrays on one line, trailing newline): byte-identical to the
                                 Calculator and Timer app.json entries [C selftest]. Required: id, name, version,
                                 apiLevel {"min": "2", "target": "2"}, icon -> images/<icon> must be present
                                 [C fields: watch-app-api.md 6; I which are mandatory].
    images/<icon> missing     -> generated: pld_tool.icon_png(<last dot-part of id>) (agent E's build contract,
                                 samples/claude_usage/README.md "Build contract"); --no-gen-icon makes it an error.
    *.png with PNG bytes      -> PGF under the same name (convert_pngs / rgba_to_pgf): fmt 6 = 8-bit index +
                                 premultiplied B,G,R,A palette when <= 256 colours (the stock encoding of antialiased
                                 icons), else fmt 1 = 32-bit premultiplied B,G,R,A; LZ4 block when smaller [C format
                                 prc-format.md 7.1].  Exception: the app.json icon stays PNG (rendered on the watch
                                 [C]).  --keep-png ships every PNG verbatim (old behaviour, straight alpha: the
                                 antialias fringe of glyphs drew blocky on the watch, 2026-12-21).
    everything else           -> verbatim (values/fonts.xml, prebuilt .pld, values/strings.bin, PGF payloads).
    locale overrides          -> '@<loc>/<path>', 'values-<loc>/<file>' or 'locales/<loc>/<path>' stored as that
                                 locale's own blob (like Calculator's en-US/th-TH values/*) [C prc-format.md 3].
    skipped                   -> out/ test/ tests/ tools/ dot-dirs, *.md *.py *.sh *.ps1 *.prc *.zip, _manifest.json,
                                 _index.tsv, README*.
    Locales: default, en-US, th-TH (outer order of every shipped .prc [C prc-format.md 2]).
    Packing: prc_tool.build_prc (byte-exact firmware conventions [C prc-format.md 5]); the selftest repacks Calculator
    from its unpacked files through this module's own packaging path and asserts byte equality.

Validation also requires app.js and the App page target (`page: 'pages/<P>/<P>'` in app.js source, or the
'pages/...' literal after 'page' in a precompiled app.js) to have both <target>.js and <target>.pld [C Calculator
app.js literals; I that the loader needs both].

jerry-snapshot lookup: --jerry-snapshot, $JERRY_SNAPSHOT, /home/user/jerry-build/build32/bin/jerry-snapshot, PATH.
Without one, cached snapshots in OUT/snap (or SRC/out/snap) are used; otherwise the build fails and points at
scripts/jerry_build.sh.

Install (owner, on the real watch; this tool never installs; argument order per scripts/dfuture_client.py main()):
    python scripts/dfuture_client.py install <MAC> SRC/out/<id>.prc --ble --launch --i-understand
dfuture_client prints a "does not start with 'PK'" warning for a .prc (scripts/dfuture_client.py:1702); ignore it.

stdlib only (+ scripts/prc_tool.py, scripts/pld_tool.py).
"""
from __future__ import annotations

import argparse
import contextlib
import hashlib
import json
import os
import re
import shutil
import struct
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parent
sys.path.insert(0, str(HERE))
import prc_tool  # noqa: E402

try:
    import pld_tool  # noqa: E402  (agent E: layout JSON -> .pld)
except Exception as _e:  # pragma: no cover
    pld_tool = None
    _PLD_IMPORT_ERROR = _e

LOCALES = ("default", "en-US", "th-TH")
JERRY_VERSION = 17
JERRY_FLAGS = (0x100, 0x101)
DEFAULT_JERRY = "/home/user/jerry-build/build32/bin/jerry-snapshot"
WIN_JERRY = str(REPO / "tools" / "jerry-win" / "bin" / "jerry-snapshot.exe")  # scripts/jerry_build_win.py
EXCLUDE_DIRS = {"out", "test", "tests", "tools", "node_modules", "__pycache__"}
EXCLUDE_SUFFIXES = {".md", ".py", ".pyc", ".sh", ".ps1", ".prc", ".zip", ".snapshot", ".snap"}
EXCLUDE_NAMES = {"_manifest.json", "_index.tsv"}
LAYOUT_SUFFIX = ".layout.json"


class BuildError(Exception):
    pass


# ------------------------------------------------------------------------------------------------ jerry-snapshot
def find_jerry_snapshot(explicit=None):
    if explicit:
        if os.path.isfile(explicit) and os.access(explicit, os.X_OK):
            return str(Path(explicit).resolve())
        raise BuildError(f"--jerry-snapshot {explicit!r} is not an executable file")
    for c in (os.environ.get("JERRY_SNAPSHOT"), WIN_JERRY, DEFAULT_JERRY, shutil.which("jerry-snapshot")):
        if c and os.path.isfile(c) and os.access(c, os.X_OK):
            return str(Path(c).resolve())
    return None


def compile_js(binary, src: Path) -> bytes:
    with tempfile.TemporaryDirectory() as td:
        out = Path(td) / "out.snap"
        r = subprocess.run([binary, "generate", "--strict", "-o", str(out), str(src)],
                           stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        if r.returncode != 0 or not out.is_file():
            raise BuildError(f"jerry-snapshot failed on {src} (rc {r.returncode}):\n{r.stdout.strip()}")
        return out.read_bytes()


def check_snapshot(snap: bytes, what: str) -> dict:
    try:
        s = prc_tool.snapinfo(snap)
    except Exception as e:
        raise BuildError(f"{what}: not a JerryScript snapshot ({e})") from e
    if s["version"] != JERRY_VERSION:
        raise BuildError(f"{what}: snapshot version {s['version']} != {JERRY_VERSION} (the watch's JerryScript)")
    if s["global_flags"] not in JERRY_FLAGS:
        raise BuildError(f"{what}: snapshot global_flags {s['global_flags']:#x} not in 0x100/0x101 (needs the "
                         f"32-bit-cpointer build from scripts/jerry_build.sh; docs/jerry-toolchain.md 2)")
    return s


# ------------------------------------------------------------------------------------------------ app.json
def format_app_json(obj) -> bytes:
    """The in-prc app.json style of the system apps (byte-identical for Calculator and Timer [C selftest])."""
    def fmt(v, ind):
        pad = " " * ind
        if isinstance(v, dict):
            if not v:
                return "{}"
            return "{\n" + ",\n".join(f"{pad}  {json.dumps(k, ensure_ascii=False)}: {fmt(x, ind + 2)}"
                                      for k, x in v.items()) + f"\n{pad}}}"
        if isinstance(v, list):
            if all(not isinstance(x, (dict, list)) for x in v):
                return "[" + ", ".join(json.dumps(x, ensure_ascii=False) for x in v) + "]"
            return "[\n" + ",\n".join(f"{pad}  {fmt(x, ind + 2)}" for x in v) + f"\n{pad}]"
        return json.dumps(v, ensure_ascii=False)
    return (fmt(obj, 0) + "\n").encode("utf-8")


def validate_manifest(m) -> list:
    errs = []
    if not isinstance(m, dict):
        return ["app.json is not an object"]
    for k in ("id", "name", "version", "apiLevel", "icon"):
        if k not in m:
            errs.append(f"app.json: missing {k!r} (system apps have id/name/author/vendor/version/tag/apiLevel/icon)")
    if "id" in m and not (isinstance(m["id"], str) and re.fullmatch(r"[A-Za-z0-9_]+(\.[A-Za-z0-9_]+)+", m["id"])):
        errs.append(f"app.json: id {m.get('id')!r} must be reverse-DNS like com.claude.usage")
    al = m.get("apiLevel")
    if "apiLevel" in m and al != {"min": "2", "target": "2"} and not (
            isinstance(al, dict) and al.get("min") == "2" and al.get("target") == "2"):
        errs.append(f"app.json: apiLevel {al!r} != {{'min': '2', 'target': '2'}} (Calculator/Timer)")
    if "icon" in m and not (isinstance(m["icon"], str) and m["icon"] and "/" not in m["icon"]):
        errs.append(f"app.json: icon {m.get('icon')!r} must be a bare file name (resolved as images/<icon>)")
    return errs


# ------------------------------------------------------------------------------------------------ source walk
def _locale_split(rel: str):
    """-> (locale, path). '@en-US/x', 'values-en-US/x' (-> values/x), 'locales/en-US/x'."""
    parts = rel.split("/")
    if parts[0].startswith("@") and len(parts) > 1:
        return parts[0][1:], "/".join(parts[1:])
    if parts[0] == "locales" and len(parts) > 2:
        return parts[1], "/".join(parts[2:])
    mo = re.fullmatch(r"values-([A-Za-z]{2}(?:-[A-Za-z0-9]+)?)", parts[0])
    if mo and len(parts) > 1:
        return mo.group(1), "values/" + "/".join(parts[1:])
    return "default", rel


def _strings_maps(doc, where):
    if not isinstance(doc, dict):
        raise BuildError(f"{where}: strings JSON must be an object")
    if doc and all(isinstance(v, dict) for v in doc.values()):
        return doc                                   # {"default": {...}, "en-US": {...}}
    if not all(isinstance(v, str) for v in doc.values()):
        raise BuildError(f"{where}: strings JSON values must all be strings (or all locale objects)")
    return {"default": doc}


def collect(src: Path, out_dir: Path, binary=None, gen_icon=True):
    """Walk SRC -> (manifest dict, {locale: {path: bytes}}, notes). Compiles .js (or reuses cached snapshots)."""
    src = Path(src)
    if not (src / "app.json").is_file():
        raise BuildError(f"{src}: missing app.json")
    try:
        manifest = json.loads((src / "app.json").read_text("utf-8"))
    except Exception as e:
        raise BuildError(f"{src / 'app.json'}: invalid JSON: {e}") from e
    tree = {loc: {} for loc in LOCALES}
    origin = {}
    notes = {"compiled": [], "cached": [], "precompiled": [], "layouts": [], "strings": [], "icon": None}
    snap_dirs = [out_dir / "snap", src / "out" / "snap"]
    srcmap = {}
    for d in snap_dirs:
        try:
            srcmap.update(json.loads((d / "_sources.json").read_text()))
        except Exception:
            pass
    new_srcmap = {}

    def put(loc, path, data, fp):
        if loc not in tree:
            raise BuildError(f"{fp}: locale {loc!r} not in {LOCALES}")
        if path in tree[loc]:
            raise BuildError(f"{fp}: {loc}/{path} also produced by {origin[(loc, path)]}")
        tree[loc][path] = data
        origin[(loc, path)] = fp

    for p in sorted(src.rglob("*")):
        rel = p.relative_to(src)
        if not p.is_file() or any(x in EXCLUDE_DIRS or x.startswith(".") for x in rel.parts[:-1]):
            continue
        name = rel.as_posix()
        if (name == "app.json" or p.name in EXCLUDE_NAMES or p.name.startswith(".")
                or p.suffix.lower() in EXCLUDE_SUFFIXES or p.name.lower().startswith("readme")):
            continue
        loc, path = _locale_split(name)
        data = p.read_bytes()
        if path.endswith(".js"):
            if data[:4] == b"JRRY":
                notes["precompiled"].append(name)
                snap = data
            else:
                sha = hashlib.sha1(data).hexdigest()
                new_srcmap[name] = sha
                if binary:
                    snap = compile_js(binary, p)
                    notes["compiled"].append(name)
                    cache = out_dir / "snap" / name
                    cache.parent.mkdir(parents=True, exist_ok=True)
                    cache.write_bytes(snap)
                else:
                    cached = next((d / name for d in snap_dirs if (d / name).is_file()), None)
                    if cached is None:
                        raise BuildError(f"jerry-snapshot not found and no cached snapshot for {name} in "
                                         f"{snap_dirs[0]} or {snap_dirs[1]}. Build the compiler with "
                                         f"scripts/jerry_build_win.py (Windows, -> {WIN_JERRY}) or scripts/jerry_build.sh (-> {DEFAULT_JERRY}), or pass --jerry-snapshot "
                                         f"PATH / set $JERRY_SNAPSHOT")
                    if srcmap.get(name) not in (None, sha):
                        print(f"# warning: cached snapshot {cached} is STALE (source {name} changed since it was "
                              f"compiled); rebuild with jerry-snapshot", file=sys.stderr)
                    snap = cached.read_bytes()
                    notes["cached"].append(name)
            check_snapshot(snap, name)
            put(loc, path, snap, name)
        elif path.endswith(LAYOUT_SUFFIX):
            if pld_tool is None:
                raise BuildError(f"{name}: scripts/pld_tool.py not importable ({_PLD_IMPORT_ERROR})")
            try:
                pld = pld_tool.build_pld_from_json(str(p))
            except Exception as e:
                raise BuildError(f"{name}: layout build failed: {e}") from e
            put(loc, path[:-len(LAYOUT_SUFFIX)] + ".pld", pld, name)
            notes["layouts"].append(name)
        elif path.endswith("/strings.json") and path.startswith("values/"):
            try:
                maps = _strings_maps(json.loads(data.decode("utf-8")), name)
            except ValueError as e:
                raise BuildError(f"{name}: invalid JSON: {e}") from e
            for l2, mp in maps.items():
                put(loc if l2 == "default" else l2, path[:-5] + ".bin", prc_tool.build_strings(mp), name)
            notes["strings"].append(name)
        else:
            put(loc, path, data, name)
    if binary:
        d = out_dir / "snap"
        d.mkdir(parents=True, exist_ok=True)
        (d / "_sources.json").write_text(json.dumps(new_srcmap, indent=1, sort_keys=True) + "\n")
    icon = manifest.get("icon") if isinstance(manifest, dict) else None
    if icon and f"images/{icon}" not in tree["default"] and icon in tree["default"]:
        tree["default"][f"images/{icon}"] = tree["default"].pop(icon)   # icon kept at SRC root
    if icon and f"images/{icon}" not in tree["default"] and gen_icon and pld_tool is not None:
        # agent E's build contract (samples/claude_usage/README.md "Build contract"): no images/<icon> in the tree
        # -> pld_tool.icon_png(<last dot-part of app id>), a 100x100 RGBA PNG ('usage' / 'hello' designs)
        kind = str(manifest.get("id", "app")).split(".")[-1]
        tree["default"][f"images/{icon}"] = pld_tool.icon_png(kind)
        notes["icon"] = f"generated images/{icon} = pld_tool.icon_png({kind!r})"
    return manifest, tree, notes


# ------------------------------------------------------------------------------------------------ validate + pack
def page_target(files) -> str | None:
    app = files.get("app.js", b"")
    if app[:4] == b"JRRY":
        lits = [x for x in prc_tool.snapinfo(app)["literals"] if isinstance(x, str)]
        for i, x in enumerate(lits[:-1]):
            if x == "page" and lits[i + 1].startswith("pages/"):
                return lits[i + 1]
        return next((x for x in lits if x.startswith("pages/")), None)
    mo = re.search(rb"""\bpage\s*:\s*['"]([^'"]+)['"]""", app)
    return mo.group(1).decode() if mo else None


def validate(manifest, tree, src_app_js: bytes | None = None) -> list:
    errs = validate_manifest(manifest)
    files = tree["default"]
    if "app.js" not in files:
        errs.append("no app.js (the entry module of every app; Calculator hash 0a2e9022)")
    else:
        tgt = page_target({"app.js": src_app_js} if src_app_js else files)
        if not tgt:
            errs.append("app.js: cannot find the App page target (page: 'pages/<P>/<P>')")
        else:
            for ext in (".js", ".pld"):
                if tgt + ext not in files:
                    errs.append(f"App page target {tgt!r}: {tgt + ext} missing")
    icon = manifest.get("icon") if isinstance(manifest, dict) else None
    if icon and f"images/{icon}" not in files:
        errs.append(f"app.json icon {icon!r}: images/{icon} not in the tree (the installer copies it out of the prc; "
                    f"make one with: python -I scripts/pld_tool.py icon usage SRC/images/{icon})")
    for loc, fs in tree.items():
        for n, b in fs.items():
            if n.endswith(".pld") and b[:4] != b"PLB\0":
                errs.append(f"{loc}/{n}: not a PLB layout (magic {b[:4]!r})")
            if n.endswith(".js") and b[:4] != b"JRRY":
                errs.append(f"{loc}/{n}: not a JerryScript snapshot")
    return errs


def package(manifest, tree, locales=LOCALES) -> bytes:
    """The one packing path: app.json re-serialised + prc_tool.build_prc(default files, per-locale overrides)."""
    files = dict(tree.get(locales[0], {}))
    files["app.json"] = format_app_json(manifest)
    per = {loc: dict(fs) for loc, fs in tree.items() if loc != locales[0] and fs}
    return prc_tool.build_prc(files, locales, per)


# ------------------------------------------------------------------------------------------------ PNG -> PGF
# Why (2026-12-21): images used to ship as the source PNG bytes.  Stock apps never draw a PNG: every image they use is
# PGF, and small antialiased icons are fmt 6 (8-bit index + PREMULTIPLIED B,G,R,A palette, mostly LZ4) [C survey of
# Settings/Sport/launcher/Alarm/Calculator/Timer/Weather/StopWatch, docs/prc-format.md 7.1].  Our straight-alpha PNG
# glyphs (com.claude.usage chat bubble, sparks, chevrons) came out blocky on the real watch: the faint antialias
# fringe was drawn as solid pixels [owner report; mechanism I: PNG pixels blended as if premultiplied, or alpha cut].
# Converting at build time puts every glyph in the stock, premultiplied encoding (same encoder shape as
# scripts/face_build.image_to_pgf, whose fmt-6 faces render correctly on the watch [C owner photos 2026-12-06]).
def lz4_block_compress(src) -> bytes:
    """Greedy LZ4 *block* encoder (no frame), stdlib only; same algorithm as scripts/exercise_mono.py (accepted by
    python-lz4 there).  Honours the end-of-block rules: last 5 bytes are literals, no match starts in the last 12."""
    src = bytes(src)
    n = len(src)
    out = bytearray()
    table = {}
    anchor = i = 0
    mflimit = n - 12
    last_lit = n - 5

    def emit(lit, off=0, ml=0):
        ll = len(lit)
        tok_m = (15 if ml - 4 >= 15 else ml - 4) if off else 0
        out.append(((15 if ll >= 15 else ll) << 4) | tok_m)
        if ll >= 15:
            r = ll - 15
            while r >= 255:
                out.append(255)
                r -= 255
            out.append(r)
        out.extend(lit)
        if off:
            out.extend(struct.pack("<H", off))
            if ml - 4 >= 15:
                r = ml - 4 - 15
                while r >= 255:
                    out.append(255)
                    r -= 255
                out.append(r)

    while i < mflimit:
        key = src[i:i + 4]
        cand = table.get(key)
        table[key] = i
        if cand is not None and i - cand <= 0xFFFF:
            ml = 4
            maxml = last_lit - i
            while ml < maxml and src[cand + ml] == src[i + ml]:
                ml += 1
            emit(src[anchor:i], i - cand, ml)
            j = i + ml - 2
            if j < mflimit:
                table[src[j:j + 4]] = j
            i += ml
            anchor = i
        else:
            i += 1
    emit(src[anchor:])
    return bytes(out)


def _premul(r, g, b, a):
    if a == 0:
        return (0, 0, 0, 0)
    return ((b * a + 127) // 255, (g * a + 127) // 255, (r * a + 127) // 255, a)      # B,G,R,A premultiplied


def rgba_to_pgf(w: int, h: int, rgba: bytes, lz4=True) -> tuple[bytes, int]:
    """Straight RGBA (rows top-down) -> (PGF bytes, fmt).  <= 256 distinct premultiplied colours: fmt 6 (8-bit index
    + premultiplied B,G,R,A palette, exact, the stock encoding for antialiased icons); otherwise fmt 1 (32-bit
    premultiplied B,G,R,A, lossless).  stride = align16(w) * bytes-per-pixel; LZ4 block when it is smaller."""
    px = [_premul(*rgba[i:i + 4]) for i in range(0, w * h * 4, 4)]
    index = {}
    for c in px:
        if c not in index:
            index[c] = len(index)
            if len(index) > 256:
                break
    a16 = (w + 15) // 16 * 16
    if len(index) <= 256:
        fmt, stride, ncol = 6, a16, len(index)
        rows = bytearray()
        for y in range(h):
            rows += bytes(index[c] for c in px[y * w:(y + 1) * w]) + bytes(stride - w)
        raw = bytes(rows) + b"".join(bytes(c) for c in index)
    else:
        fmt, stride, ncol = 1, a16 * 4, 0
        rows = bytearray()
        for y in range(h):
            for c in px[y * w:(y + 1) * w]:
                rows += bytes(c)
            rows += bytes(stride - w * 4)
        raw = bytes(rows)
    comp = lz4_block_compress(raw) if lz4 else None
    if comp is not None and pld_tool is not None and pld_tool.lz4_block_decompress(comp, len(raw)) != raw:
        raise BuildError("lz4 encoder round trip failed")
    use = comp is not None and len(comp) + 4 < len(raw)
    head = b"PGF\0" + bytes(16) + struct.pack("<II", 1, 28)
    head += struct.pack("<HHHBB", w, h, stride, fmt, 1 if use else 0)
    if fmt == 6:
        head += struct.pack("<H", ncol)
    head += struct.pack("<I", len(raw))
    if use:
        return head + struct.pack("<I", len(comp)) + comp, fmt
    return head + raw, fmt


def convert_pngs(manifest, tree) -> list:
    """In place: every PNG-payload entry *.png except the launcher icon (app.json 'icon', which the installer copies
    out next to app.prc and which renders as PNG [C]) becomes a PGF under the SAME name (stock apps also name PGF
    payloads *.png [C prc-format.md 7]).  Needs pld_tool.png_decode (8-bit RGB/RGBA); anything else is kept as PNG
    with a note.  -> list of note strings."""
    notes = []
    icon = manifest.get("icon") if isinstance(manifest, dict) else None
    skip = {f"images/{icon}", icon} if icon else set()
    for loc, files in tree.items():
        for path in sorted(files):
            data = files[path]
            if not path.lower().endswith(".png") or data[:8] != b"\x89PNG\r\n\x1a\n" or path in skip:
                continue
            if pld_tool is None:
                notes.append(f"{loc}/{path}: kept PNG (pld_tool not importable)")
                continue
            try:
                w, h, rgba = pld_tool.png_decode(bytes(data))
            except Exception as e:
                notes.append(f"{loc}/{path}: kept PNG ({e})")
                continue
            pgf, fmt = rgba_to_pgf(w, h, rgba)
            files[path] = pgf
            notes.append(f"{loc}/{path}: PNG {len(data)} B -> PGF fmt {fmt} {w}x{h} {len(pgf)} B")
    return notes


def build(src, out=None, jerry=None, want_bin=False, no_compiler=False, gen_icon=True, png_to_pgf=True) -> dict:
    src = Path(src)
    single = None
    if out:
        out = Path(out)
        if out.suffix == ".prc":
            single, out_dir = out, out.parent
        else:
            out_dir = out
    else:
        out_dir = src / "out"
    binary = None if no_compiler else find_jerry_snapshot(jerry)
    manifest, tree, notes = collect(src, out_dir, binary, gen_icon)
    notes["pgf"] = convert_pngs(manifest, tree) if png_to_pgf else []
    app_src = (src / "app.js").read_bytes() if (src / "app.js").is_file() else None
    errs = validate(manifest, tree, app_src if app_src and app_src[:4] != b"JRRY" else None)
    if errs:
        raise BuildError("validation failed:\n  - " + "\n  - ".join(errs))
    prc = package(manifest, tree)
    out_dir.mkdir(parents=True, exist_ok=True)
    primary = single or out_dir / f"{manifest['id']}.prc"
    blobs = [(primary, prc)]
    if primary.name != "app.prc":
        blobs.append((primary.parent / "app.prc", prc))
    if want_bin:
        icon = manifest["icon"]
        blobs.append((primary.parent / f"{manifest['id']}.bin", prc_tool.build_prc(
            {"app.json": format_app_json(manifest), icon: tree["default"][f"images/{icon}"], "app.prc": prc})))
    outputs = []
    for path, data in blobs:
        path.write_bytes(data)
        outputs.append({"path": str(path), "bytes": len(data), "sha1": hashlib.sha1(data).hexdigest()})
    return {"id": manifest["id"], "version": manifest.get("version"), "compiler": binary,
            "entries": {loc: sorted(fs) for loc, fs in tree.items() if fs}, "notes": notes, "outputs": outputs}


# ------------------------------------------------------------------------------------------------ selftest
CALC_PLACEHOLDERS = {   # unknown Calculator names: field4-implied length, same sort slot (SCRATCH/A/verify_build.py)
    0x29ad05c1: "images/Fill-7xxxxx.png", 0x0615fa71: "images/calculatorz.png",
    0xb3152d4c: "images/lucency_BG_4x.png", 0x02ccd7f7: "images/lucency_BG_5.png"}
WATCH_DUMP = Path("/home/user/wd/watch-dump/system/apps")


@contextlib.contextmanager
def _hash_override(fixed):
    orig = prc_tool.bkdr131
    prc_tool.bkdr131 = lambda n: fixed.get(n) if n in fixed else orig(n)
    try:
        yield
    finally:
        prc_tool.bkdr131 = orig


def fake_snapshot(flags=0x100, tag=b""):
    """SELFTEST ONLY: a header-valid v17 snapshot (no literals), never runnable."""
    body = struct.pack("<I", 24) + tag + b"\0" * ((-len(tag)) % 4)
    return struct.pack("<4sIIII", b"JRRY", JERRY_VERSION, flags, 20 + len(body), 1) + body


def _tiny_png():
    import zlib

    def chunk(t, d):
        return struct.pack(">I", len(d)) + t + d + struct.pack(">I", zlib.crc32(t + d) & 0xffffffff)
    raw = b"".join(b"\0" + b"\x20\x20\x20\xff" * 4 for _ in range(4))
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", 4, 4, 8, 6, 0, 0, 0)) +
            chunk(b"IDAT", zlib.compress(raw, 9)) + chunk(b"IEND", b""))


def _png(w, h, rgba):
    """SELFTEST helper: 8-bit RGBA PNG from straight RGBA bytes."""
    import zlib

    def chunk(t, d):
        return struct.pack(">I", len(d)) + t + d + struct.pack(">I", zlib.crc32(t + d) & 0xffffffff)
    raw = b"".join(b"\0" + bytes(rgba[y * w * 4:(y + 1) * w * 4]) for y in range(h))
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 6, 0, 0, 0)) +
            chunk(b"IDAT", zlib.compress(raw, 9)) + chunk(b"IEND", b""))


def _pgf_to_premul(b):
    """SELFTEST helper: PGF fmt 1/6 -> list of premultiplied (B,G,R,A) per pixel."""
    info, raw = pld_tool.pgf_decode(b)
    w, h, st = info["w"], info["h"], info["stride"]
    if info["fmt"] == 6:
        pal = raw[st * h:]
        return [tuple(pal[raw[y * st + x] * 4:raw[y * st + x] * 4 + 4]) for y in range(h) for x in range(w)]
    return [tuple(raw[y * st + x * 4:y * st + x * 4 + 4]) for y in range(h) for x in range(w)]


def read_prc(data):
    """{locale: {hash: bytes}} via prc_tool.parse_prc."""
    info = prc_tool.parse_prc(data)
    return {L["name"]: {e["hash"]: data[e["off"]:e["off"] + e["size"]] for e in L["entries"]} for L in info["locales"]}


def selftest() -> int:
    ok = True

    def check(name, cond, detail=""):
        nonlocal ok
        ok &= bool(cond)
        print(f"[{'PASS' if cond else 'FAIL'}] {name}" + (f"  ({detail})" if detail and not cond else ""))

    def raises(fn, needle=""):
        try:
            fn()
        except BuildError as e:
            return needle in str(e)
        return False

    H = prc_tool.bkdr131
    check("bkdr131 vectors app.json/app.js", (H("app.json"), H("app.js")) == (0x8b5c306d, 0x0a2e9022))
    try:
        with tempfile.TemporaryDirectory() as td:
            td = Path(td)
            # ---- 1. synthetic tree, packaging path only (no compiler: cached snapshots in out/snap)
            src = td / "synth"
            for d in ("pages/main", "images", "values", "@th-TH/values", "test", "out/snap/pages/main"):
                (src / d).mkdir(parents=True)
            man = {"id": "com.claude.selftest", "name": "app_name", "author": "claude", "vendor": "claude",
                   "version": "v1.0.0", "tag": ["Selftest"], "apiLevel": {"min": "2", "target": "2"},
                   "icon": "selftest_l.png"}
            (src / "app.json").write_text(json.dumps(man, indent=4))
            (src / "app.js").write_text("(function(){ App({ data: {}, page: 'pages/main/main' }); })();\n")
            (src / "pages/main/main.js").write_text("(function(){ Page({}); })();\n")
            (src / "out/snap/app.js").write_bytes(fake_snapshot(0x100, b"app"))
            (src / "out/snap/pages/main/main.js").write_bytes(fake_snapshot(0x101, b"main"))
            if pld_tool is not None:
                (src / "pages/main/main.layout.json").write_text(json.dumps(
                    {"type": "page", "id": "main", "props": {"bg": "#ff000000", "rect": [0, 0, 410, 502]},
                     "children": []}))
            else:
                (src / "pages/main/main.pld").write_bytes(b"PLB\0\0\0\x01\0" + b"\0" * 24)
            (src / "images/selftest_l.png").write_bytes(_tiny_png())
            # an antialiased one-colour glyph (alpha ramp, straight colour) and a > 256-colour image
            glyph = bytes(v for i in range(24 * 9) for v in (0xE6, 0xE6, 0xE6, (i * 37) % 256))
            photo = bytes(v for i in range(40 * 20) for v in (i % 256, i // 256 * 60, 9, 255))
            (src / "images/glyph.png").write_bytes(_png(24, 9, glyph))
            (src / "images/photo.png").write_bytes(_png(40, 20, photo))
            (src / "values/fonts.xml").write_text('<?xml version="1.0"?><body/>\n')
            (src / "values/strings.json").write_text(json.dumps({"app_name": "Selftest"}))
            (src / "@th-TH/values/strings.json").write_text(json.dumps({"app_name": "Th"}))
            (src / "test/skip.js").write_text("throw 1;\n")
            (src / "README.md").write_text("x\n")
            rep = build(src, no_compiler=True)
            outs = [Path(o["path"]) for o in rep["outputs"]]
            check("outputs out/<id>.prc + out/app.prc",
                  [p.name for p in outs] == ["com.claude.selftest.prc", "app.prc"] and outs[0].parent == src / "out")
            prc = outs[0].read_bytes()
            check("app.prc copy identical", outs[1].read_bytes() == prc)
            check("used cached snapshots (no compiler)", sorted(rep["notes"]["cached"]) == ["app.js", "pages/main/main.js"])
            locs = read_prc(prc)
            check("parse_prc: 3 locales default/en-US/th-TH", list(locs) == list(LOCALES), str(list(locs)))
            names = ["app.json", "app.js", "pages/main/main.js", "pages/main/main.pld", "images/selftest_l.png",
                     "images/glyph.png", "images/photo.png", "values/fonts.xml", "values/strings.bin"]
            for loc, ents in locs.items():
                check(f"[{loc}] entries == expected names", set(ents) == {H(n) for n in names},
                      f"{len(ents)} entries")
            d = locs["default"]
            check("app.json re-serialised in system style", d[H("app.json")] == format_app_json(man)
                  and d[H("app.json")].startswith(b'{\n  "id": "com.claude.selftest",\n'))
            check("app.js snapshot v17/0x100", prc_tool.snapinfo(d[H("app.js")])["global_flags"] == 0x100)
            check("layout -> PLB", d[H("pages/main/main.pld")][:4] == b"PLB\0")
            check("strings.json -> strings.bin", prc_tool.parse_strings(d[H("values/strings.bin")]) ==
                  [(prc_tool.djb2x("app_name"), "Selftest")])
            check("th-TH override only in th-TH", prc_tool.parse_strings(locs["th-TH"][H("values/strings.bin")])[0][1]
                  == "Th" and locs["en-US"][H("values/strings.bin")] == d[H("values/strings.bin")])
            check("test/ and README excluded", H("test/skip.js") not in d and H("README.md") not in d)
            check("app.json icon kept as PNG", d[H("images/selftest_l.png")] == _tiny_png())
            if pld_tool is not None:
                g, ph = d[H("images/glyph.png")], d[H("images/photo.png")]
                gi, pi = pld_tool.pgf_decode(g)[0], pld_tool.pgf_decode(ph)[0]
                want_g = [_premul(*glyph[i:i + 4]) for i in range(0, len(glyph), 4)]
                want_p = [_premul(*photo[i:i + 4]) for i in range(0, len(photo), 4)]
                check("AA glyph PNG -> PGF fmt 6, stride 32, premultiplied palette, pixel-exact",
                      g[:4] == b"PGF\0" and (gi["fmt"], gi["w"], gi["h"], gi["stride"]) == (6, 24, 9, 32)
                      and _pgf_to_premul(g) == want_g, str(gi))
                check("> 256-colour PNG -> PGF fmt 1 (premultiplied B,G,R,A), pixel-exact",
                      (pi["fmt"], pi["stride"], pi["lz4"]) == (1, 48 * 4, 1) and _pgf_to_premul(ph) == want_p, str(pi))
                big = bytes(range(256)) * 64 + bytes(1000)
                check("lz4 encoder round trip", pld_tool.lz4_block_decompress(lz4_block_compress(big), len(big)) == big)
                r_keep = build(src, td / "keep", no_compiler=True, png_to_pgf=False)
                dk = read_prc(Path(r_keep["outputs"][0]["path"]).read_bytes())["default"]
                check("png_to_pgf=False (--keep-png) ships PNG bytes", dk[H("images/glyph.png")][:4] == b"\x89PNG")
            rep2 = build(src, td / "o2", no_compiler=True)
            check("deterministic", rep2["outputs"][0]["sha1"] == rep["outputs"][0]["sha1"])
            rep3 = build(src, td / "o3" / "x.prc", no_compiler=True, want_bin=True)
            b = read_prc(Path(rep3["outputs"][-1]["path"]).read_bytes())["default"]
            check("--bin: outer CR {app.json, icon, app.prc}", b.get(H("app.prc")) == prc
                  and H("selftest_l.png") in b and H("app.json") in b)
            # negative cases
            (src / "out/snap/app.js").write_bytes(fake_snapshot(0x000))
            check("flags 0x000 snapshot rejected", raises(lambda: build(src, td / "n1", no_compiler=True), "0x100"))
            (src / "out/snap/app.js").unlink()
            check("no compiler + no cache -> points at jerry_build.sh",
                  raises(lambda: build(src, td / "n2", no_compiler=True), "scripts/jerry_build.sh"))
            (src / "out/snap/app.js").write_bytes(fake_snapshot(0x100, b"app"))
            (src / "images/selftest_l.png").rename(src / "images/other.png")
            check("missing icon rejected (--no-gen-icon)",
                  raises(lambda: build(src, td / "n3", no_compiler=True, gen_icon=False), "images/selftest_l"))
            if pld_tool is not None:
                r = build(src, td / "n3b", no_compiler=True)
                ic = read_prc(Path(r["outputs"][0]["path"]).read_bytes())["default"].get(H("images/selftest_l.png"))
                check("missing icon generated via pld_tool.icon_png (E's contract)",
                      ic == pld_tool.icon_png("selftest") and r["notes"]["icon"])
            (src / "images/other.png").rename(src / "images/selftest_l.png")
            (src / "app.js").write_text("App({ page: 'pages/nope/nope' });\n")
            check("missing page target rejected", raises(lambda: build(src, td / "n4", no_compiler=True), "nope.pld"))
            m2 = dict(man, apiLevel={"min": "1", "target": "2"})
            (src / "app.json").write_text(json.dumps(m2))
            check("bad apiLevel rejected", raises(lambda: build(src, td / "n5", no_compiler=True), "apiLevel"))
            check("missing app.json rejected", raises(lambda: build(td / "nope", td / "n6", no_compiler=True), "app.json"))

            # ---- 2. real firmware: app.json style + Calculator repack through package()
            if WATCH_DUMP.is_dir():
                for app in ("com.realthread.Calculator", "com.realthread.Timer"):
                    data = (WATCH_DUMP / app / "app.prc").read_bytes()
                    aj = read_prc(data)["default"][H("app.json")]
                    check(f"format_app_json == {app} in-prc app.json", format_app_json(json.loads(aj)) == aj)
                calc = (WATCH_DUMP / "com.realthread.Calculator" / "app.prc").read_bytes()
                up = td / "calc_unpacked"
                mf = prc_tool.unpack(str(WATCH_DUMP / "com.realthread.Calculator" / "app.prc"), str(up))
                tree_dir = td / "calc_src"
                for bl in mf["blobs"]:
                    h = int(bl["hash"], 16)
                    loc, rel = ("default", bl["path"])
                    if rel.startswith("@"):
                        loc, rel = rel[1:].split("/", 1)
                    nm = bl["name"] or CALC_PLACEHOLDERS[h]
                    dst = tree_dir / (nm if loc == "default" else f"@{loc}/{nm}")
                    dst.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copyfile(up / bl["path"], dst)
                with _hash_override({v: k for k, v in CALC_PLACEHOLDERS.items()}):
                    r = build(tree_dir, td / "calc_out", no_compiler=True, png_to_pgf=False)
                re_prc = Path(r["outputs"][0]["path"]).read_bytes()
                check(f"Calculator repack via app_build (collect/validate/package) byte-exact "
                      f"({len(re_prc)} B, {len(r['notes']['precompiled'])} precompiled js)", re_prc == calc,
                      f"{len(re_prc)} vs {len(calc)}")
            else:
                print(f"# skip firmware repack ({WATCH_DUMP} not present)")

            # ---- 3. real samples with the real compiler
            jerry = find_jerry_snapshot()
            if jerry:
                for sample in ("hello_js", "claude_usage"):
                    sdir = REPO / "samples" / sample
                    if not (sdir / "app.json").is_file():
                        print(f"# skip samples/{sample} (not present)")
                        continue
                    try:
                        r = build(sdir, td / sample, jerry=jerry)
                    except BuildError as e:
                        check(f"samples/{sample} builds", False, str(e))
                        continue
                    ents = read_prc(Path(r["outputs"][0]["path"]).read_bytes())
                    snaps = [b for b in ents["default"].values() if b[:4] == b"JRRY"]
                    check(f"samples/{sample}: {len(r['notes']['compiled'])} js compiled, all v17 0x100/0x101",
                          snaps and len(snaps) == len(r["notes"]["compiled"]) and all(
                              prc_tool.snapinfo(s)["version"] == 17 and prc_tool.snapinfo(s)["global_flags"]
                              in JERRY_FLAGS for s in snaps))
            else:
                print("# skip real sample builds (no jerry-snapshot)")
    except Exception as e:
        import traceback
        traceback.print_exc()
        print(f"[FAIL] selftest raised: {e!r}")
        ok = False
    print("\napp_build selftest", "OK" if ok else "FAILED")
    return 0 if ok else 1


# ------------------------------------------------------------------------------------------------ CLI
def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("src", nargs="?", help="app source dir (app.json, app.js, pages/, images/, values/ ...)")
    ap.add_argument("--jerry-snapshot", metavar="PATH", help="jerry-snapshot binary (scripts/jerry_build.sh)")
    ap.add_argument("-o", "--out", help="output dir (default SRC/out) or OUT.prc")
    ap.add_argument("--bin", action="store_true", help="also write rank-3 <id>.bin (outer CR of app.json+icon+app.prc)")
    ap.add_argument("--no-gen-icon", action="store_true", help="fail instead of generating a missing images/<icon>")
    ap.add_argument("--no-compile", action="store_true", help="never run jerry-snapshot; use cached OUT/snap snapshots")
    ap.add_argument("--keep-png", action="store_true",
                    help="ship *.png images as PNG bytes (old behaviour); default converts them to stock-style PGF")
    ap.add_argument("--selftest", action="store_true", help="offline self-test (no watch, no compiler needed)")
    a = ap.parse_args(argv)
    if a.selftest:
        return selftest()
    if not a.src:
        ap.error("SRC_DIR required (or --selftest)")
    try:
        rep = build(a.src, a.out, a.jerry_snapshot, a.bin, no_compiler=a.no_compile,
                    gen_icon=not a.no_gen_icon, png_to_pgf=not a.keep_png)
    except BuildError as e:
        raise SystemExit(f"app_build: {e}")
    n = rep["notes"]
    print(f"# {rep['id']} {rep['version']}: compiled {len(n['compiled'])} js, cached {len(n['cached'])}, "
          f"precompiled {len(n['precompiled'])}, layouts {len(n['layouts'])}, strings {len(n['strings'])}; "
          f"compiler {rep['compiler'] or '-'}")
    if n["icon"]:
        print(f"# {n['icon']}")
    if n["pgf"]:
        conv = [x for x in n["pgf"] if "kept PNG" not in x]
        fmts = sorted({re.search(r"PGF (fmt \d)", x).group(1) for x in conv})
        print(f"# images: {len(conv)} PNG -> PGF ({', '.join(fmts) or '-'}); app.json icon stays PNG")
        for x in n["pgf"]:
            if "kept PNG" in x:
                print(f"#   {x}")
    for loc, ents in rep["entries"].items():
        print(f"#   [{loc}] {', '.join(ents)}")
    for o in rep["outputs"]:
        print(f"{o['sha1']}  {o['bytes']:>8}  {o['path']}")
    p = rep["outputs"][0]["path"]
    print(f"\n# install (owner, real watch; rank 1 = /download/{os.path.basename(p)}):\n"
          f"#   python scripts/dfuture_client.py install <MAC> {p} --ble --launch --i-understand\n"
          f"# rank 2 if that returns 2: same command with {os.path.join(os.path.dirname(p), 'app.prc')}\n"
          f"# (ignore dfuture_client's \"does not start with 'PK'\" warning; the package is a CR container)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
