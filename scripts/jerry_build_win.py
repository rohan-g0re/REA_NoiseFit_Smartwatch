#!/usr/bin/env python3
"""jerry_build_win.py - build the watch-compatible JerryScript v17 tools natively on Windows (no admin, no WSL).

    python -I scripts/jerry_build_win.py            # fetch Zig + export source + build + self-test (idempotent)
    python -I scripts/jerry_build_win.py --clean    # wipe tools/jerry-win/obj first (full rebuild)
    python -I scripts/jerry_build_win.py --test     # only run the self-test on the existing binaries
    python -I scripts/jerry_build_win.py --heap 8192  # extra build with an 8 MB JS heap (host simulator only):
                                                    # tools/jerry-win/bin-heap8192/ (obj-heap8192/); bin/ untouched

Produces (tools/ is gitignored):
    tools/jerry-win/bin/jerry-snapshot.exe   generate [--strict] [-s] -o OUT IN.js | litdump | merge
    tools/jerry-win/bin/jerry.exe            --exec-snapshot FILE (repeatable) | plain .js | REPL

Steps (each is skipped when already done):
 1. Portable C compiler: the official Zig zip (pinned version + SHA256 below) from ziglang.org, unpacked to
    tools/zig/zig-<arch>-windows-<ver>/; `zig cc` is clang + mingw-w64 headers/libs, no installer.
 2. Source: `git archive tools-jerry tools-jerry/jerryscript` (JerryScript d08b46d1, JERRY_SNAPSHOT_VERSION 17u)
    extracted to tools/jerry-src/ - the shared working tree is never checked out. The private copy gets the same
    `generate --strict` patch as scripts/jerry_build.sh (sets JERRY_SNAPSHOT_SAVE_STRICT).
 3. Build without cmake: the defines that `tools/build.py --cpointer-32bit=on --profile=es5.1 --snapshot-save=on
    --snapshot-exec=on --jerry-cmdline=on --jerry-cmdline-snapshot=on --error-messages=on --line-info=off` makes
    cmake pass (MinSizeRel, jerry-libm on), with jerry-core compiled as one unit (upstream ENABLE_ALL_IN_ONE, the
    mode cmake forces for MSVC). One compiler process at a time by default (--jobs N to change).
 4. Self-test: the globalData.js source must compile to the watch's exact bytes (sha1 9dd48091...), header
    JRRY / 17 / 0x100; a regex module gives 0x101; jerry.exe runs a snapshot and prints the expected line.

Stdlib only. Needs git on PATH (for the source export) and network once (for the Zig zip).
"""
import argparse
import hashlib
import io
import os
import platform
import shutil
import struct
import subprocess
import sys
import tarfile
import tempfile
import urllib.request
import zipfile
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
TOOLS = REPO / "tools"
DL = TOOLS / "dl"
ZIG_ROOT = TOOLS / "zig"
SRC_ROOT = TOOLS / "jerry-src"
JS = SRC_ROOT / "tools-jerry" / "jerryscript"
OUT = TOOLS / "jerry-win"
OBJ = OUT / "obj"
BIN = OUT / "bin"
SIM_VARIANT = False                     # --heap != 512: simulator build (bin-heap<KB>/, simLoadSnapshot)

ZIG_VERSION = "0.17.1"
# From https://ziglang.org/download/index.json ("0.17.1" -> "<arch>-windows" -> shasum), checked 2026-12-21.
ZIG_SHA256 = {
    "aarch64": "4789895bdb1e312a2ea73b2a7c0a0cc8d2ab62ba6976e834a7c54cf443377c15",
}
JERRY_BRANCH = "tools-jerry"
JERRY_PATH_IN_BRANCH = "tools-jerry/jerryscript"

# --- configuration (mirrors jerry_build.sh's tools/build.py line; see the module docstring) ----------------------
CORE_DEFINES = [
    "JERRY_NDEBUG",                     # MinSizeRel (cmake default build type)
    "NDEBUG",
    "JERRY_CPOINTER_32_BIT",            # --cpointer-32bit=on  -> snapshot flag 0x100 (the watch needs it)
    "JERRY_ENABLE_ERROR_MESSAGES",      # --error-messages=on  (does not change snapshot bytes)
    "CONFIG_DISABLE_ES2015",            # --profile=es5.1      (jerry-core/profiles/es5.1.profile)
    "JERRY_ENABLE_SNAPSHOT_EXEC",       # --snapshot-exec=on
    "JERRY_ENABLE_SNAPSHOT_SAVE",       # --snapshot-save=on / forced by --jerry-cmdline-snapshot
    "CONFIG_MEM_HEAP_AREA_SIZE=524288",  # MEM_HEAP_SIZE_KB 512 (default)
    # not defined: JERRY_ENABLE_LINE_INFO (--line-info=off), JERRY_DEBUGGER, JERRY_SYSTEM_ALLOCATOR, ...
    # number type: float64 is the jerry-core/config.h default (CONFIG_ECMA_NUMBER_TYPE not overridden)
]
PORT_DEFINES = ["_BSD_SOURCE", "_DEFAULT_SOURCE", "HAVE_TIME_H"]
MAIN_DEFINES = ['JERRY_COMMIT_HASH=""']
# Simulator variant only (--heap != 512): jerry.exe gets one extra global, simLoadSnapshot(path), that runs a
# snapshot file when it is called (jerry_exec_snapshot with COPY_DATA, the call --exec-snapshot makes) and returns
# its result. scripts/watch_sim.py uses it to execute a watch app's modules and pages lazily, at require() /
# navigation time, as the firmware does, instead of all up front. Patched into a private copy of main-unix.c in
# obj-heap<KB>/; the shared source and the stock bin/ build are not touched.
SIM_NATIVE_C = r"""
static jerry_value_t
sim_load_snapshot (const jerry_value_t func_value, const jerry_value_t this_value,
                   const jerry_value_t args_p[], const jerry_length_t args_cnt)
{
  (void) func_value; (void) this_value;
  if (args_cnt < 1 || !jerry_value_is_string (args_p[0]))
  {
    return jerry_create_error (JERRY_ERROR_TYPE, (const jerry_char_t *) "simLoadSnapshot(path)");
  }
  char path[2048];
  jerry_size_t n = jerry_string_to_utf8_char_buffer (args_p[0], (jerry_char_t *) path, sizeof (path) - 1);
  path[n] = 0;
  FILE *f = fopen (path, "rb");
  if (f == NULL)
  {
    return jerry_create_error (JERRY_ERROR_COMMON, (const jerry_char_t *) "simLoadSnapshot: cannot open file");
  }
  fseek (f, 0, SEEK_END);
  long size = ftell (f);
  fseek (f, 0, SEEK_SET);
  uint32_t *buf = (uint32_t *) malloc ((size_t) size + 4);
  size_t got = buf ? fread (buf, 1, (size_t) size, f) : 0;
  fclose (f);
  if (buf == NULL || got != (size_t) size)
  {
    free (buf);
    return jerry_create_error (JERRY_ERROR_COMMON, (const jerry_char_t *) "simLoadSnapshot: read error");
  }
  jerry_value_t r = jerry_exec_snapshot (buf, (size_t) size, 0, JERRY_SNAPSHOT_EXEC_COPY_DATA);
  free (buf);
  return r;
}
"""
CFLAGS = ["-std=c99", "-Os", "-fno-builtin", "-fno-stack-protector", "-w"]
# Host-only fix (does not touch snapshot bytes): mingw's gettimeofday() fills `struct timezone` from the Windows
# time zone, glibc leaves it zero. jerry-port/default/default-date.c reads it for Date's local time, so without this
# jerry.exe would run in local time while the WSL/Linux jerry (and samples/claude_usage/test_harness.py) use UTC.
# Force-included into default-date.c only: drop the tz argument so the zero-initialised struct is kept.
UTC_SHIM = """#include <sys/time.h>
static int jerry_win_gettimeofday_utc (struct timeval *tv, struct timezone *tz) { (void) tz; return gettimeofday (tv, 0); }
#define gettimeofday jerry_win_gettimeofday_utc
"""

CORE_DIRS = ["api", "debugger", "ecma/base", "ecma/builtin-objects", "ecma/builtin-objects/typedarray",
             "ecma/operations", "jcontext", "jmem", "jrt", "lit", "parser/js", "parser/regexp", "vm"]
EXT_DIRS = ["arg", "common", "debugger", "handler", "module"]

# self-test vectors (docs/jerryscript-toolchain.md TL;DR; scripts/build_jerry.sh)
GLOBALDATA_SRC = (b"(function(){ module.exports = { sport: { geolocationContro: null, eventControl: null } }; "
                  b"return module.exports; })();")
GLOBALDATA_SHA1 = "9dd48091ac708a25ef4fe11cfd1cc68811fdb491"
EXEC_SRC = b'print("answer "+(40+2)+" "+/a(b)/.exec("xab")[1]+" "+0.1*3);'
EXEC_WANT = "answer 42 b 0.30000000000000004"


def log(msg):
    print(f"[jerry_build_win] {msg}", flush=True)


def die(msg):
    print(f"[jerry_build_win] ERROR: {msg}", file=sys.stderr, flush=True)
    sys.exit(1)


def sha256_file(p: Path) -> str:
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


# ------------------------------------------------------------------------------------------------ 1. Zig
def zig_arch() -> str:
    m = platform.machine().lower()
    if m in ("arm64", "aarch64"):
        return "aarch64"
    if m in ("amd64", "x86_64"):
        return "x86_64"
    die(f"unsupported host machine {platform.machine()!r}")


def ensure_zig() -> Path:
    arch = zig_arch()
    name = f"zig-{arch}-windows-{ZIG_VERSION}"
    exe = ZIG_ROOT / name / "zig.exe"
    if exe.is_file():
        log(f"zig: {exe} (present)")
        return exe
    want = ZIG_SHA256.get(arch)
    if not want:
        die(f"no pinned SHA256 for {arch}; add it from https://ziglang.org/download/index.json")
    DL.mkdir(parents=True, exist_ok=True)
    zpath = DL / f"{name}.zip"
    if not zpath.is_file() or sha256_file(zpath) != want:
        url = f"https://ziglang.org/download/{ZIG_VERSION}/{name}.zip"
        log(f"zig: downloading {url}")
        tmp = zpath.with_suffix(".part")
        with urllib.request.urlopen(url) as r, open(tmp, "wb") as f:
            shutil.copyfileobj(r, f, 1 << 20)
        tmp.replace(zpath)
    got = sha256_file(zpath)
    if got != want:
        die(f"zig zip SHA256 mismatch: got {got}, want {want} ({zpath}); delete it and retry")
    log(f"zig: SHA256 OK {got}")
    with zipfile.ZipFile(zpath) as z:
        for n in z.namelist():
            if not n.startswith(name + "/") or ".." in Path(n).parts:
                die(f"unexpected path in zig zip: {n!r}")
        ZIG_ROOT.mkdir(parents=True, exist_ok=True)
        z.extractall(ZIG_ROOT)
    if not exe.is_file():
        die(f"zig.exe not found after extraction ({exe})")
    log(f"zig: extracted to {exe.parent}")
    return exe


# ------------------------------------------------------------------------------------------------ 2. source + patch
def git(*args) -> bytes:
    g = shutil.which("git")
    if not g:
        die("git not on PATH (needed to export the tools-jerry branch)")
    r = subprocess.run([g, "-C", str(REPO), *args], stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    if r.returncode:
        raise RuntimeError(r.stderr.decode(errors="replace").strip())
    return r.stdout


def ensure_source() -> str:
    ref = None
    for cand in (JERRY_BRANCH, f"origin/{JERRY_BRANCH}"):
        try:
            ref = git("rev-parse", "--verify", f"{cand}^{{commit}}").decode().strip()
            break
        except RuntimeError:
            continue
    if not ref:
        die(f"branch {JERRY_BRANCH} not found (git fetch origin {JERRY_BRANCH}:{JERRY_BRANCH})")
    stamp = SRC_ROOT / ".commit"
    if stamp.is_file() and stamp.read_text().strip() == ref and (JS / "jerry-core").is_dir():
        log(f"source: {JS} (tools-jerry {ref[:10]}, present)")
    else:
        log(f"source: git archive {JERRY_BRANCH} ({ref[:10]}) {JERRY_PATH_IN_BRANCH} -> {SRC_ROOT}")
        if SRC_ROOT.exists():
            shutil.rmtree(SRC_ROOT)
        SRC_ROOT.mkdir(parents=True)
        data = git("archive", "--format=tar", ref, JERRY_PATH_IN_BRANCH)
        with tarfile.open(fileobj=io.BytesIO(data)) as t:
            t.extractall(SRC_ROOT, filter="data")
        stamp.write_text(ref + "\n")
    h = (JS / "jerry-core/api/jerry-snapshot.h").read_text()
    if "JERRY_SNAPSHOT_VERSION (17u)" not in h:
        die("expected JERRY_SNAPSHOT_VERSION (17u) in jerry-core/api/jerry-snapshot.h")
    patch_strict(JS / "jerry-main/main-unix-snapshot.c")
    return ref


def patch_strict(p: Path):
    """Same patch as scripts/jerry_build.sh: `generate --strict` -> JERRY_SNAPSHOT_SAVE_STRICT."""
    s = p.read_text()
    if "OPT_GENERATE_STRICT" in s:
        return
    s = s.replace("  OPT_GENERATE_STATIC,\n", "  OPT_GENERATE_STATIC,\n  OPT_GENERATE_STRICT,\n", 1)
    s = s.replace('''               .help = "generate static snapshot"),\n''',
                  '''               .help = "generate static snapshot"),\n'''
                  '''  CLI_OPT_DEF (.id = OPT_GENERATE_STRICT, .longopt = "strict",\n'''
                  '''               .help = "parse in strict mode (JERRY_SNAPSHOT_SAVE_STRICT), as the watch modules are"),\n''', 1)
    s = s.replace('''        snapshot_flags |= JERRY_SNAPSHOT_SAVE_STATIC;\n        break;\n      }\n''',
                  '''        snapshot_flags |= JERRY_SNAPSHOT_SAVE_STATIC;\n        break;\n      }\n'''
                  '''      case OPT_GENERATE_STRICT:\n      {\n        snapshot_flags |= JERRY_SNAPSHOT_SAVE_STRICT;\n        break;\n      }\n''', 1)
    if s.count("OPT_GENERATE_STRICT") != 3:
        die("--strict patch did not apply to main-unix-snapshot.c")
    p.write_text(s, newline="\n")
    log("source: applied --strict patch to jerry-main/main-unix-snapshot.c")


# ------------------------------------------------------------------------------------------------ 3. compile + link
def units():
    """[(name, [sources], defines, includes, extra flags)] -> one object file each."""
    core_inc = ([JS / "jerry-core/include", JS / "jerry-core"] + [JS / "jerry-core" / d for d in CORE_DIRS]
                + [JS / "jerry-libm/include"])
    pub_inc = [JS / "jerry-core/include", JS / "jerry-libm/include", JS / "jerry-ext/include",
               JS / "jerry-port/default/include"]
    out = []
    # jerry-core as one unit, exactly like cmake ENABLE_ALL_IN_ONE (sorted list of #include lines)
    core_srcs = sorted(str(c).replace("\\", "/") for d in CORE_DIRS for c in (JS / "jerry-core" / d).glob("*.c"))
    allin = OBJ / "jerry-all-in.c"
    text = "".join(f'#include "{c}"\n' for c in core_srcs)
    if not allin.is_file() or allin.read_text() != text:
        allin.write_text(text)
    out.append(("core/jerry-all-in", [allin] + [Path(c) for c in core_srcs], CORE_DEFINES, core_inc, []))
    for c in sorted((JS / "jerry-libm").glob("*.c")):
        out.append((f"libm/{c.stem}", [c], CORE_DEFINES, [JS / "jerry-libm/include"], []))
    shim = OBJ / "utc-shim.h"
    if not shim.is_file() or shim.read_text() != UTC_SHIM:
        shim.write_text(UTC_SHIM)
    for c in sorted((JS / "jerry-port/default").glob("*.c")):
        extra = ["-include", shim] if c.name == "default-date.c" else []
        out.append((f"port/{c.stem}", [c] + ([shim] if extra else []), CORE_DEFINES + PORT_DEFINES, pub_inc, extra))
    for d in EXT_DIRS:
        for c in sorted((JS / "jerry-ext" / d).glob("*.c")):
            out.append((f"ext/{d}-{c.stem}", [c], CORE_DEFINES, pub_inc + [JS / "jerry-ext/common"], []))
    for c in ("main-unix", "main-unix-snapshot", "cli"):
        src = JS / "jerry-main" / f"{c}.c"
        if c == "main-unix" and SIM_VARIANT:
            src = sim_main(src)
            out.append((f"main/{c}", [src, JS / "jerry-main" / f"{c}.c"], CORE_DEFINES + MAIN_DEFINES,
                        pub_inc + [JS / "jerry-main"], []))
            continue
        out.append((f"main/{c}", [src], CORE_DEFINES + MAIN_DEFINES, pub_inc, []))
    return out


def sim_main(orig: Path) -> Path:
    """private copy of jerry-main/main-unix.c with the simLoadSnapshot global (simulator variant only)"""
    s = orig.read_text()
    reg = '  register_js_function ("print", jerryx_handler_print);\n'
    head = "/**\n * Inits the engine"
    if reg not in s or head not in s:
        die("simLoadSnapshot patch does not apply to main-unix.c")
    s = s.replace(head, SIM_NATIVE_C + "\n" + head, 1)
    s = s.replace(reg, reg + '  register_js_function ("simLoadSnapshot", sim_load_snapshot);\n', 1)
    dst = OBJ / "main-unix-sim.c"
    if not dst.is_file() or dst.read_text() != s:
        dst.parent.mkdir(parents=True, exist_ok=True)
        dst.write_text(s, newline="\n")
    return dst



def run(cmd, env):
    r = subprocess.run([str(x) for x in cmd], env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    if r.returncode:
        die(f"command failed (rc {r.returncode}): {' '.join(map(str, cmd))}\n{r.stdout}")
    return r.stdout


def build(zig: Path, ref: str, jobs: int, clean: bool):
    env = dict(os.environ)
    env["ZIG_GLOBAL_CACHE_DIR"] = str(OUT / "zig-cache")
    env["ZIG_LOCAL_CACHE_DIR"] = str(OUT / "zig-cache")
    config = repr((ZIG_VERSION, ref, CORE_DEFINES, PORT_DEFINES, MAIN_DEFINES, CFLAGS, UTC_SHIM,
                   SIM_NATIVE_C if SIM_VARIANT else None))
    cfg_file = OBJ / ".config"
    if clean or not cfg_file.is_file() or cfg_file.read_text() != config:
        if OBJ.exists():
            shutil.rmtree(OBJ)
    OBJ.mkdir(parents=True, exist_ok=True)
    BIN.mkdir(parents=True, exist_ok=True)

    todo = []
    for name, srcs, defs, incs, extra in units():
        obj = OBJ / f"{name}.o"
        if obj.is_file() and obj.stat().st_mtime >= max(s.stat().st_mtime for s in srcs):
            continue
        obj.parent.mkdir(parents=True, exist_ok=True)
        cmd = [zig, "cc", *CFLAGS, *[f"-D{d}" for d in defs], *[f"-I{i}" for i in incs], *extra,
               "-c", srcs[0], "-o", obj]
        todo.append((name, cmd))
    if todo:
        log(f"build: compiling {len(todo)} unit(s) with zig cc (jobs={jobs})")
    if jobs <= 1:
        for i, (name, cmd) in enumerate(todo, 1):
            log(f"  [{i}/{len(todo)}] {name}")
            run(cmd, env)
    else:
        from concurrent.futures import ThreadPoolExecutor
        with ThreadPoolExecutor(jobs) as ex:
            for f in [ex.submit(run, cmd, env) for _, cmd in todo]:
                f.result()
    cfg_file.write_text(config)

    objs = lambda *pats: [p for pat in pats for p in sorted(OBJ.glob(pat))]
    common = objs("core/*.o", "libm/*.o", "port/*.o")
    targets = {
        "jerry-snapshot.exe": common + [OBJ / "main/main-unix-snapshot.o", OBJ / "main/cli.o"],
        "jerry.exe": common + objs("ext/*.o") + [OBJ / "main/main-unix.o", OBJ / "main/cli.o"],
    }
    for exe, ins in targets.items():
        dst = BIN / exe
        if dst.is_file() and dst.stat().st_mtime >= max(p.stat().st_mtime for p in ins):
            log(f"link: {dst} (up to date)")
            continue
        run([zig, "cc", "-s", "-o", dst, *ins], env)
        log(f"link: {dst} ({dst.stat().st_size} B)")


# ------------------------------------------------------------------------------------------------ 4. self-test
def snap_header(b: bytes):
    if len(b) < 20:
        return None
    return struct.unpack_from("<4sIIII", b, 0)


def selftest() -> bool:
    snap, jerry = BIN / "jerry-snapshot.exe", BIN / "jerry.exe"
    ok = True

    def check(name, cond, detail=""):
        nonlocal ok
        ok &= bool(cond)
        log(f"  {'OK  ' if cond else 'FAIL'} {name}{(' - ' + str(detail)) if detail else ''}")

    log("self-test:")
    with tempfile.TemporaryDirectory() as td:
        td = Path(td)
        (td / "gd.js").write_bytes(GLOBALDATA_SRC)
        r = subprocess.run([str(snap), "generate", "--strict", "-o", str(td / "gd.snap"), str(td / "gd.js")],
                           stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        gd = (td / "gd.snap").read_bytes() if (td / "gd.snap").is_file() else b""
        check("generate --strict runs", r.returncode == 0 and gd, f"rc {r.returncode}, {len(gd)} B")
        sha = hashlib.sha1(gd).hexdigest()
        check("globalData snapshot byte-identical to the watch's system/lib/js/globalData.js",
              sha == GLOBALDATA_SHA1, f"sha1 {sha}")
        h = snap_header(gd)
        check("header JRRY / v17 / flags 0x100", h and h[:3] == (b"JRRY", 17, 0x100), repr(h))

        (td / "rx.js").write_bytes(b"(function(){ return /\\./g; })();")
        subprocess.run([str(snap), "generate", "--strict", "-o", str(td / "rx.snap"), str(td / "rx.js")],
                       stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        h = snap_header((td / "rx.snap").read_bytes() if (td / "rx.snap").is_file() else b"")
        check("regex module -> flags 0x101", h and h[:3] == (b"JRRY", 17, 0x101), repr(h))

        (td / "ex.js").write_bytes(EXEC_SRC)
        subprocess.run([str(snap), "generate", "-o", str(td / "ex.snap"), str(td / "ex.js")],
                       stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        r = subprocess.run([str(jerry), "--exec-snapshot", str(td / "ex.snap")],
                           stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        check("jerry.exe --exec-snapshot runs it", r.returncode == 0 and r.stdout.strip() == EXEC_WANT,
              r.stdout.strip())

        if SIM_VARIANT:
            (td / "lazy.js").write_text("print('lazy ' + simLoadSnapshot(%r));" % str(td / "ex.snap").replace("\\", "/"))
            r = subprocess.run([str(jerry), str(td / "lazy.js")], stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                               text=True)
            check("simulator variant: simLoadSnapshot(path) runs a snapshot from JS",
                  r.returncode == 0 and EXEC_WANT in r.stdout, r.stdout.strip().replace("\n", " | "))

        (td / "es6.js").write_bytes(b"var f = () => 1;")
        r = subprocess.run([str(snap), "generate", "-o", str(td / "es6.snap"), str(td / "es6.js")],
                           stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        check("es5.1 profile rejects an arrow function", r.returncode != 0 and "SyntaxError" in r.stderr,
              (r.stderr.strip().splitlines() or [""])[-1])

        (td / "tz.js").write_bytes(b"print(new Date(0).getTimezoneOffset());")
        r = subprocess.run([str(jerry), str(td / "tz.js")], stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                           text=True)
        check("jerry.exe Date runs in UTC like the Linux build", r.stdout.strip() == "0", r.stdout.strip())
    return ok


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--clean", action="store_true", help="wipe tools/jerry-win/obj and rebuild everything")
    ap.add_argument("--jobs", "-j", type=int, default=1, help="parallel compiler processes (default 1)")
    ap.add_argument("--test", action="store_true", help="only run the self-test on the existing binaries")
    ap.add_argument("--heap", type=int, default=512,
                    help="JS heap in KB (default 512 = the stock build in bin/). Any other value builds a separate "
                         "variant in bin-heap<KB>/ for the simulator (large apps such as com.realthread.Sport exit "
                         "with code 10 = out of memory in 512 KB). Snapshot bytes do not depend on the heap size.")
    a = ap.parse_args()
    if a.heap != 512:
        global OBJ, BIN, SIM_VARIANT
        SIM_VARIANT = True
        if a.heap < 64 or a.heap > 512 * 1024:
            die("--heap: 64 .. 524288 KB")
        OBJ, BIN = OUT / f"obj-heap{a.heap}", OUT / f"bin-heap{a.heap}"
        for i, d in enumerate(CORE_DEFINES):
            if d.startswith("CONFIG_MEM_HEAP_AREA_SIZE="):
                CORE_DEFINES[i] = f"CONFIG_MEM_HEAP_AREA_SIZE={a.heap * 1024}"
    if os.name != "nt":
        die("Windows only; on Linux/macOS use scripts/jerry_build.sh")
    if not a.test:
        zig = ensure_zig()
        ref = ensure_source()
        build(zig, ref, a.jobs, a.clean)
    ok = selftest()
    log(f"compile:  {BIN / 'jerry-snapshot.exe'} generate --strict -o OUT.js IN.js")
    log(f"app:      python -I scripts/app_build.py SRC --jerry-snapshot {BIN / 'jerry-snapshot.exe'}")
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()
