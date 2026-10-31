#!/usr/bin/env bash
# Build watch-compatible JerryScript v17 tools from the vendored tools-jerry worktree.
#
#   scripts/build_jerry.sh <tools-jerry-worktree> <out-dir>
#
# <tools-jerry-worktree> is a checkout of branch tools-jerry (contains jerryscript/ at d08b46d1).
# <out-dir> receives src/ (a private copy of the tree, patched), build-*/ and bin/:
#   bin/jerry-snapshot       generate | litdump | merge   (+ local --strict option, see below)
#   bin/jerry                --exec-snapshot FILE (repeatable), --exec-snapshot-func FILE N
#   bin/jerry-snapshot-dump  same as jerry-snapshot, built with parser dumps (--show-opcodes)
#   bin/jerry-dump           same as jerry, built with --show-opcodes / --show-regexp-opcodes
#   bin/jerry-snapshot-cp16  16-bit-cpointer control build (its snapshots are NOT watch-compatible)
#
# Config that matches the watch (see docs/jerryscript-toolchain.md): 32-bit compressed pointers
# (header flag 0x100), float64 numbers (default), es5.1 profile (default), line info OFF (default).
# The vendored tree is never written to; the build happens in <out-dir>/src.
#
# Watch-compatible compile (byte-identical to the pulled system/lib/js/globalData.js):
#   <out-dir>/bin/jerry-snapshot generate --strict -o out.bin wrapped.js
# where wrapped.js is:  (function(){ <module body> return module.exports; })();
set -euo pipefail

if [ $# -ne 2 ]; then
  echo "usage: $0 <tools-jerry-worktree> <out-dir>" >&2
  exit 2
fi
SRC_ROOT=$(cd "$1" && pwd)
OUT=$(mkdir -p "$2" && cd "$2" && pwd)
JS="$SRC_ROOT/jerryscript"
[ -f "$JS/jerry-core/api/jerry-snapshot.h" ] || { echo "no jerryscript/ under $SRC_ROOT" >&2; exit 1; }
grep -q 'JERRY_SNAPSHOT_VERSION (17u)' "$JS/jerry-core/api/jerry-snapshot.h" \
  || { echo "expected JERRY_SNAPSHOT_VERSION 17" >&2; exit 1; }
case "$OUT/" in "$SRC_ROOT"/*) echo "out-dir must be outside the worktree" >&2; exit 1;; esac

JOBS=${JOBS:-$(nproc 2>/dev/null || echo 2)}
PY=${PYTHON:-python3}

rm -rf "$OUT/src"
cp -a "$JS" "$OUT/src"

# Local patch: expose JERRY_SNAPSHOT_SAVE_STRICT (jerryscript-snapshot.h) as `generate --strict`.
# The 2018 cmdline only exposes --static; the watch's snapshots have a strict global scope
# without a "use strict" literal, which is what this option produces.
"$PY" -I - "$OUT/src/jerry-main/main-unix-snapshot.c" <<'EOF'
import sys
p = sys.argv[1]; s = open(p).read()
if 'OPT_GENERATE_STRICT' not in s:
    s = s.replace("  OPT_GENERATE_STATIC,\n  OPT_GENERATE_SHOW_OP,",
                  "  OPT_GENERATE_STATIC,\n  OPT_GENERATE_STRICT,\n  OPT_GENERATE_SHOW_OP,", 1)
    s = s.replace('               .help = "generate static snapshot"),\n',
                  '               .help = "generate static snapshot"),\n'
                  '  CLI_OPT_DEF (.id = OPT_GENERATE_STRICT, .longopt = "strict",\n'
                  '               .help = "parse source as strict mode code (JERRY_SNAPSHOT_SAVE_STRICT)"),\n', 1)
    s = s.replace("      case OPT_IMPORT_LITERAL_LIST:\n      {",
                  "      case OPT_GENERATE_STRICT:\n      {\n"
                  "        snapshot_flags |= JERRY_SNAPSHOT_SAVE_STRICT;\n        break;\n      }\n"
                  "      case OPT_IMPORT_LITERAL_LIST:\n      {", 1)
    assert s.count('OPT_GENERATE_STRICT') == 3, 'strict patch did not apply'
    open(p, 'w').write(s)
EOF

COMMON=(--snapshot-save=on --snapshot-exec=on --jerry-cmdline=on --jerry-cmdline-snapshot=on
        --profile=es5.1 -j "$JOBS")
cd "$OUT/src"
"$PY" tools/build.py --builddir="$OUT/build-main" --cpointer-32bit=on \
  --error-messages=on --logging=on "${COMMON[@]}"
"$PY" tools/build.py --builddir="$OUT/build-dump" --cpointer-32bit=on \
  --error-messages=on --logging=on --show-opcodes=on --show-regexp-opcodes=on "${COMMON[@]}"
"$PY" tools/build.py --builddir="$OUT/build-cp16" --cpointer-32bit=off "${COMMON[@]}"

mkdir -p "$OUT/bin"
cp "$OUT/build-main/bin/jerry" "$OUT/build-main/bin/jerry-snapshot" "$OUT/bin/"
cp "$OUT/build-dump/bin/jerry" "$OUT/bin/jerry-dump"
cp "$OUT/build-dump/bin/jerry-snapshot" "$OUT/bin/jerry-snapshot-dump"
cp "$OUT/build-cp16/bin/jerry-snapshot" "$OUT/bin/jerry-snapshot-cp16"

# Self-test: the reconstructed globalData.js source must give the watch's exact bytes.
T=$(mktemp -d)
printf '%s' '(function(){ module.exports = { sport: { geolocationContro: null, eventControl: null } }; return module.exports; })();' > "$T/globalData.src.js"
"$OUT/bin/jerry-snapshot" generate --strict -o "$T/globalData.bin" "$T/globalData.src.js" >/dev/null
GOT=$(sha1sum "$T/globalData.bin" | cut -d' ' -f1)
WANT=9dd48091ac708a25ef4fe11cfd1cc68811fdb491
rm -rf "$T"
if [ "$GOT" = "$WANT" ]; then
  echo "self-test OK: globalData snapshot sha1 $GOT (matches watch system/lib/js/globalData.js)"
else
  echo "self-test FAILED: got $GOT want $WANT" >&2; exit 1
fi
ls -l "$OUT/bin"
