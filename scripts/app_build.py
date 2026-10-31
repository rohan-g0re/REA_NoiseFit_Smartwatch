#!/usr/bin/env python3
"""app_build.py - build an installable PersimWear (JerryScript) user app for the Noise ColorFit Pro 6 Max.

    python scripts/app_build.py SRC_DIR [--jerry-snapshot PATH] [-o OUT] [--format prc|bin|both|zip]
    python scripts/app_build.py --selftest            # offline; green even without jerry-snapshot

Pipeline (docs/app-package.md, docs/prc-format.md):
  1. every *.js under SRC_DIR (excluding test/, tests/, tools/, out/) is compiled to a JerryScript v17 snapshot with
     `jerry-snapshot generate -o OUT.snapshot IN.js` (the vendored tools-jerry build) and stored under its relative
     path, e.g. app.js, pages/main/main.js, modules/x.js -- the same in-.prc names Calculator uses [C].
  2. app.json is stored verbatim as `app.json`; the icon named by app.json "icon" is stored as `images/<icon>` (the
     on-watch <icon> beside app.prc is byte-identical to the .prc's images/<icon> for Calculator [C]); every other
     file (images/, layouts, fonts xml, i18n ...) is stored verbatim under its relative path.
  3. app.prc = prc_tool.build_prc(files, locales) -- the CR v1 locale container ("default", "en-US", "th-TH").
  4. install container:
       prc  (default, H2)  out/<id>.prc = app.prc itself. The launcher's own installer path is literally
                           /download/simulation/apps/app.prc -> appInstall [C launcher snapshot strings]; the pushed
                           package is therefore the .prc, from which the firmware extracts app.json + icon.
       bin  (H1, fallback) out/<id>.bin = a CR v1 container whose entries are app.json, <icon>, app.prc.
       zip  (legacy)       out/<id>.zip = run-9 ZIP of app.json + app.prc + icon. REJECTED LIVE: user_app_install
                           returned 2 "package not valid" (2026-10-31). Kept only for reference.
     `both` = prc + bin.

Install (owner, on the real watch; this tool never installs):
    python scripts/dfuture_client.py --ble <ADDR> install samples/<x>/out/<id>.prc --launch --i-understand

stdlib only. JerryScript is optional only for --selftest (a clearly fake "compiler" stands in when it is missing).
"""
from __future__ import annotations

import argparse
import hashlib
import io
import json
import os
import shutil
import struct
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parent
sys.path.insert(0, str(HERE))
try:
    import prc_tool  # worker-a library: bkdr_hash, build_prc, parse_prc
except ImportError as _e:  # pragma: no cover
    prc_tool = None
    _PRC_IMPORT_ERROR = _e

JERRY_MAGIC = b"JRRY"
JERRY_SNAPSHOT_VERSION = 17          # watch-dump system/lib/js/*.js and every app .js entry [C]
EXCLUDE_DIRS = {"out", "test", "tests", "tools", "node_modules", "__pycache__", ".git"}
EXCLUDE_NAMES = {"app.json"}          # handled explicitly
EXCLUDE_SUFFIXES = {".md", ".py", ".pyc", ".snapshot", ".zip", ".prc", ".bin", ".sh", ".ps1"}
FORMATS = ("prc", "bin", "both", "zip")


class BuildError(Exception):
    pass


# --------------------------------------------------------------------------------------------------- jerry compile
def find_jerry_snapshot(explicit: str | None = None) -> str | None:
    """--jerry-snapshot PATH > $JERRY_SNAPSHOT > `jerry-snapshot` on PATH > tools/jerry-build/bin/jerry-snapshot."""
    cands = [explicit, os.environ.get("JERRY_SNAPSHOT"), shutil.which("jerry-snapshot"),
             str(REPO / "tools" / "jerry-build" / "bin" / "jerry-snapshot")]
    for c in cands:
        if c and os.path.isfile(c) and os.access(c, os.X_OK):
            return c
    if explicit:
        raise BuildError(f"--jerry-snapshot {explicit!r} is not an executable file")
    return None


def jerry_compiler(binary: str):
    """Return compile(src_path, js_bytes) -> snapshot bytes using `jerry-snapshot generate -o OUT IN`."""
    def compile_js(src: Path, _data: bytes) -> bytes:
        with tempfile.TemporaryDirectory() as td:
            out = Path(td) / "out.snapshot"
            r = subprocess.run([binary, "generate", "-o", str(out), str(src)],
                               stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
            if r.returncode != 0 or not out.is_file():
                raise BuildError(f"jerry-snapshot failed on {src} (rc {r.returncode}):\n{r.stdout.strip()}")
            snap = out.read_bytes()
        check_snapshot(snap, str(src))
        return snap
    return compile_js


def check_snapshot(snap: bytes, what: str) -> None:
    if len(snap) < 8 or snap[:4] != JERRY_MAGIC:
        raise BuildError(f"{what}: compiler output is not a JerryScript snapshot (no 'JRRY' magic)")
    ver = struct.unpack_from("<I", snap, 4)[0]
    if ver != JERRY_SNAPSHOT_VERSION:
        raise BuildError(f"{what}: snapshot version {ver} != {JERRY_SNAPSHOT_VERSION} (the watch's JerryScript); "
                         f"use the vendored tools-jerry build")


def _fake_compiler(_src: Path, data: bytes) -> bytes:
    """SELFTEST ONLY: a header-shaped placeholder, never a runnable snapshot."""
    return JERRY_MAGIC + struct.pack("<I", JERRY_SNAPSHOT_VERSION) + b"FAKE" + hashlib.sha1(data).digest()


# --------------------------------------------------------------------------------------------------- gather
def _icon_name(manifest: dict) -> str:
    if manifest.get("icon"):
        return str(manifest["icon"])
    stem = str(manifest["id"]).split(".")[-1].lower() or "app"
    return f"{stem}_l.png"


def gather(src: Path, compile_js) -> dict:
    """Walk SRC and return {"manifest", "app_json", "icon_name", "icon", "files" {name: bytes}, "js": [names]}."""
    src = Path(src)
    appj = src / "app.json"
    if not appj.is_file():
        raise BuildError(f"{src}: missing app.json")
    app_json = appj.read_bytes()
    try:
        manifest = json.loads(app_json.decode("utf-8"))
    except Exception as e:
        raise BuildError(f"{appj}: invalid JSON: {e}") from e
    for key in ("id", "name", "version", "apiLevel"):
        if key not in manifest:
            raise BuildError(f"{appj}: missing {key!r} (Calculator's app.json has id/name/author/vendor/version/tag/"
                             f"apiLevel/icon)")
    files: dict[str, bytes] = {"app.json": app_json}
    js: list[str] = []
    for p in sorted(src.rglob("*")):
        rel = p.relative_to(src)
        if not p.is_file() or any(part in EXCLUDE_DIRS or part.startswith(".") for part in rel.parts):
            continue
        name = rel.as_posix()
        if name in EXCLUDE_NAMES or p.suffix.lower() in EXCLUDE_SUFFIXES or p.name.lower().startswith("readme"):
            continue
        data = p.read_bytes()
        if p.suffix.lower() == ".js":
            files[name] = compile_js(p, data)
            js.append(name)
        else:
            files[name] = data
    if "app.js" not in files:
        raise BuildError(f"{src}: no app.js (the entry module every app has; Calculator hash 0a2e9022 [C])")
    icon_name = _icon_name(manifest)
    icon_key = f"images/{icon_name}"
    icon = files.get(icon_key)
    if icon is None and icon_name in files:          # icon kept at SRC root: move it to images/<icon>
        icon = files.pop(icon_name)
        files[icon_key] = icon
    if icon is None:
        print(f"# warning: icon {icon_key} not found in {src}; installer step 9 (resource deploy) may fail",
              file=sys.stderr)
    return {"manifest": manifest, "app_json": app_json, "icon_name": icon_name, "icon": icon,
            "files": files, "js": js}


def split_locales(files: dict[str, bytes]):
    """Optional per-locale overrides: a file under locales/<locale>/<path> replaces <path> in that locale's table
    only (Calculator's tables differ only in the strings entry [C]). Returns (common_files, locales|None)."""
    common, locales = {}, {}
    for name, data in files.items():
        parts = name.split("/", 2)
        if parts[0] == "locales" and len(parts) == 3:
            locales.setdefault(parts[1], {})[parts[2]] = data
        else:
            common[name] = data
    return common, (locales or None)


# --------------------------------------------------------------------------------------------------- containers
def _need_prc_tool():
    if prc_tool is None:
        raise BuildError(f"scripts/prc_tool.py not importable ({_PRC_IMPORT_ERROR})")
    return prc_tool


def make_prc(g: dict) -> bytes:
    common, locales = split_locales(g["files"])
    return _need_prc_tool().build_prc(common, locales)


def make_bin(g: dict, prc: bytes) -> bytes:
    """H1: CR v1 container whose entries are the deployed app-dir files (app.json, <icon>, app.prc)."""
    entries = {"app.json": g["app_json"], "app.prc": prc}
    if g["icon"] is not None:
        entries[g["icon_name"]] = g["icon"]
    return _need_prc_tool().build_prc(entries)


def make_zip(g: dict, prc: bytes) -> bytes:
    """LEGACY (rejected live with code 2): deterministic ZIP of app.json + app.prc + icon."""
    members = [("app.json", g["app_json"]), ("app.prc", prc)]
    if g["icon"] is not None:
        members.append((g["icon_name"], g["icon"]))
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for name, data in members:
            zi = zipfile.ZipInfo(name, date_time=(1980, 1, 1, 0, 0, 0))
            zi.compress_type = zipfile.ZIP_DEFLATED
            zi.external_attr = 0o644 << 16
            z.writestr(zi, data)
    return buf.getvalue()


def build(src, out=None, fmt: str = "both", compile_js=None, jerry: str | None = None) -> dict:
    """Build SRC into out/<id>.<ext> for the requested formats. `out` is a directory, or a file path when a single
    format is requested. Returns a report dict."""
    if fmt not in FORMATS:
        raise BuildError(f"--format must be one of {FORMATS}")
    if compile_js is None:
        binary = find_jerry_snapshot(jerry)
        if not binary:
            raise BuildError("jerry-snapshot not found: pass --jerry-snapshot PATH (build: docs/prc-format.md / "
                             "tools-jerry README-REA.md) or set $JERRY_SNAPSHOT")
        compile_js = jerry_compiler(binary)
    src = Path(src)
    g = gather(src, compile_js)
    app_id = g["manifest"]["id"]
    prc = make_prc(g)
    want = {"both": ["prc", "bin"]}.get(fmt, [fmt])
    blobs = {"prc": prc}
    if "bin" in want:
        blobs["bin"] = make_bin(g, prc)
    if "zip" in want:
        blobs["zip"] = make_zip(g, prc)
    out_dir = src / "out"
    single = None
    if out:
        out = Path(out)
        if len(want) == 1 and out.suffix:
            single, out_dir = out, out.parent
        else:
            out_dir = out
    out_dir.mkdir(parents=True, exist_ok=True)
    outputs = []
    for ext in want:
        path = single or (out_dir / f"{app_id}.{ext}")
        path.write_bytes(blobs[ext])
        outputs.append({"format": ext, "path": str(path), "bytes": len(blobs[ext]),
                        "sha1": hashlib.sha1(blobs[ext]).hexdigest(),
                        "remote": f"/download/{path.name}"})
    return {"id": app_id, "version": g["manifest"].get("version"), "js_compiled": g["js"],
            "prc_entries": sorted(g["files"]), "icon": f"images/{g['icon_name']}" if g["icon"] else None,
            "app_prc_sha1": hashlib.sha1(prc).hexdigest(), "outputs": outputs}


# --------------------------------------------------------------------------------------------------- selftest
def _tiny_png() -> bytes:
    import zlib

    def chunk(t, d):
        return struct.pack(">I", len(d)) + t + d + struct.pack(">I", zlib.crc32(t + d) & 0xffffffff)
    raw = b"".join(b"\0" + b"\x20\x20\x20\xff" * 4 for _ in range(4))
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", 4, 4, 8, 6, 0, 0, 0)) +
            chunk(b"IDAT", zlib.compress(raw, 9)) + chunk(b"IEND", b""))


def _entry_names(parsed) -> dict:
    """Normalise prc_tool.parse_prc output to {locale: {hash:int -> bytes}}."""
    locs = parsed.get("locales", parsed) if isinstance(parsed, dict) else parsed
    out = {}
    items = locs.items() if isinstance(locs, dict) else ((l.get("name"), l) for l in locs)
    for lname, tab in items:
        ents = tab.get("entries", tab) if isinstance(tab, dict) else tab
        m = {}
        if isinstance(ents, dict):
            for k, v in ents.items():
                m[int(k, 16) if isinstance(k, str) else int(k)] = v.get("data") if isinstance(v, dict) else v
        else:
            for e in ents:
                m[int(e["hash"])] = e.get("data")
        out[str(lname)] = m
    return out


def selftest() -> int:
    ok = True

    def check(name, cond, detail=""):
        nonlocal ok
        ok &= bool(cond)
        print(f"[{'PASS' if cond else 'FAIL'}] {name}" + (f"  ({detail})" if detail and not cond else ""))

    if prc_tool is None:
        print(f"[FAIL] scripts/prc_tool.py not importable: {_PRC_IMPORT_ERROR}")
        return 1
    H = prc_tool.bkdr_hash
    check("bkdr_hash('app.json') == 0x8b5c306d (Calculator)", H("app.json") == 0x8b5c306d)
    check("bkdr_hash('app.js') == 0x0a2e9022 (Calculator)", H("app.js") == 0x0a2e9022)
    jerry = None
    try:
        jerry = find_jerry_snapshot()
    except BuildError:
        pass
    try:
        with tempfile.TemporaryDirectory() as td:
            src = Path(td) / "synth"
            (src / "pages" / "main").mkdir(parents=True)
            (src / "images").mkdir()
            (src / "test").mkdir()
            (src / "tools").mkdir()
            (src / "locales" / "th-TH").mkdir(parents=True)
            manifest = {"id": "com.claude.selftest", "name": "app_name", "author": "claude", "vendor": "claude",
                        "version": "v1.0.0", "tag": ["app"], "apiLevel": {"min": "2", "target": "2"},
                        "icon": "selftest_l.png"}
            (src / "app.json").write_text(json.dumps(manifest, indent=2) + "\n")
            (src / "app.js").write_text("var app = { onLaunch: function () { return 42; } };\n")
            (src / "pages/main/main.js").write_text("var n = 42;\n")
            (src / "images/selftest_l.png").write_bytes(_tiny_png())
            (src / "fonts.xml").write_text('<?xml version="1.0"?><body/>\n')
            (src / "locales/th-TH/fonts.xml").write_text('<?xml version="1.0"?><body th="1"/>\n')
            (src / "test/skip.js").write_text("throw 1;\n")
            (src / "tools/gen.js").write_text("throw 1;\n")
            (src / "README.md").write_text("x\n")
            comp = jerry_compiler(jerry) if jerry else _fake_compiler
            print(f"# compiler: {jerry or 'FAKE placeholder (jerry-snapshot not found)'}")
            rep = build(src, Path(td) / "o1", "both", compile_js=comp)
            rep2 = build(src, Path(td) / "o2", "both", compile_js=comp)
            zrep = build(src, Path(td) / "o3", "zip", compile_js=comp)
            outs = {o["format"]: Path(o["path"]) for o in rep["outputs"]}
            prc = outs["prc"].read_bytes()
            check("prc starts with CR v1", prc[:4] == b"CR\x01\x00")
            locs = _entry_names(prc_tool.parse_prc(prc))
            check("prc has 3 locale tables", len(locs) == 3, str(list(locs)))
            want = {H(n): n for n in ("app.json", "app.js", "pages/main/main.js", "images/selftest_l.png",
                                      "fonts.xml")}
            for lname, ents in locs.items():
                missing = [n for h, n in want.items() if h not in ents]
                check(f"[{lname}] app.json/app.js/page/icon/xml present", not missing, f"missing {missing}")
                check(f"[{lname}] test/ tools/ README excluded",
                      not {H("test/skip.js"), H("tools/gen.js"), H("README.md"), H("selftest_l.png")} & set(ents))
                if ents.get(H("app.json")) is not None:
                    check(f"[{lname}] app.json verbatim", ents[H("app.json")] == (src / "app.json").read_bytes())
                if ents.get(H("images/selftest_l.png")) is not None:
                    check(f"[{lname}] icon is the PNG", ents[H("images/selftest_l.png")][:8] == b"\x89PNG\r\n\x1a\n")
                if ents.get(H("app.js")) is not None:
                    check(f"[{lname}] app.js is a v17 snapshot", ents[H("app.js")][:8] == b"JRRY\x11\x00\x00\x00")
            th = [k for k in locs if "th" in k.lower()]
            dflt = [k for k in locs if k.lower().startswith("default")]
            if th and dflt and locs[th[0]].get(H("fonts.xml")) is not None:
                check("locale override only in th-TH",
                      locs[th[0]][H("fonts.xml")] != locs[dflt[0]][H("fonts.xml")])
            check("deterministic (prc+bin sha1 stable)",
                  [o["sha1"] for o in rep["outputs"]] == [o["sha1"] for o in rep2["outputs"]])
            binb = outs["bin"].read_bytes()
            bl = _entry_names(prc_tool.parse_prc(binb))
            any_tab = next(iter(bl.values()), {})
            check("bin (H1) holds app.json + app.prc + icon",
                  {H("app.json"), H("app.prc"), H("selftest_l.png")} <= set(any_tab))
            if any_tab.get(H("app.prc")) is not None:
                check("bin's app.prc == the .prc output", any_tab[H("app.prc")] == prc)
            with zipfile.ZipFile(zrep["outputs"][0]["path"]) as z:
                check("legacy zip members", sorted(z.namelist()) == ["app.json", "app.prc", "selftest_l.png"])
            try:
                build(Path(td) / "nope", Path(td) / "o4", compile_js=comp)
                check("missing app.json rejected", False)
            except BuildError:
                check("missing app.json rejected", True)
            # real samples, only when the compiler is present
            if jerry:
                for sample in ("hello_js", "claude_usage"):
                    sdir = REPO / "samples" / sample
                    if not (sdir / "app.json").is_file():
                        print(f"# skip real build of samples/{sample} (not present)")
                        continue
                    r = build(sdir, Path(td) / sample, "both", compile_js=comp)
                    check(f"samples/{sample} builds with jerry-snapshot ({len(r['js_compiled'])} js)",
                          r["outputs"] and r["icon"] is not None)
            else:
                print("# skip real sample builds (no jerry-snapshot)")
    except Exception as e:
        import traceback
        traceback.print_exc()
        print(f"[FAIL] selftest raised: {e!r}")
        ok = False
    print("\napp_build selftest", "OK" if ok else "FAILED")
    return 0 if ok else 1


# --------------------------------------------------------------------------------------------------- CLI
def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("src", nargs="?", help="app source dir (app.json, app.js, pages/, images/, ...)")
    ap.add_argument("--jerry-snapshot", metavar="PATH", help="jerry-snapshot binary (vendored tools-jerry build)")
    ap.add_argument("-o", "--out", help="output dir (default SRC/out), or a file path with a single --format")
    ap.add_argument("--format", choices=FORMATS, default="both",
                    help="prc = the app.prc itself (primary); bin = CR wrapper of app.json+icon+app.prc (fallback); "
                         "both (default) = prc+bin; zip = legacy, rejected live with code 2")
    ap.add_argument("--selftest", action="store_true", help="offline self-test (no watch)")
    a = ap.parse_args(argv)
    if a.selftest:
        return selftest()
    if not a.src:
        ap.error("SRC_DIR required (or --selftest)")
    try:
        rep = build(a.src, a.out, a.format, jerry=a.jerry_snapshot)
    except BuildError as e:
        raise SystemExit(f"app_build: {e}")
    print(json.dumps(rep, indent=2, ensure_ascii=False))
    for o in rep["outputs"]:
        print(f"{o['sha1']}  {o['path']}  ({o['bytes']} bytes)")
    first = rep["outputs"][0]
    print(f"\n# install (owner, real watch): python scripts/dfuture_client.py --ble <ADDR> install {first['path']} "
          f"--launch --i-understand   (stages {first['remote']}); see docs/app-package.md", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
