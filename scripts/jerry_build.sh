#!/usr/bin/env bash
# jerry_build.sh - build the watch-compatible JerryScript toolchain (snapshot v17, commit d08b46d1).
#
# Produces  $OUT/build32/bin/jerry-snapshot  (generate / litdump / merge; adds a --strict option)
#           $OUT/build32/bin/jerry           (REPL / --exec-snapshot)
# Watch-matching configuration (see docs/jerry-toolchain.md):
#   --cpointer-32bit=on  -> snapshot global flag 0x100 (JERRY_SNAPSHOT_FOUR_BYTE_CPOINTER); the watch rejects 0x000
#   profile es5.1 (default), CONFIG_ECMA_NUMBER_TYPE float64 (default), regexp builtin on (flag bit 0 = 0x001)
#   generate with --strict (JERRY_SNAPSHOT_SAVE_STRICT): every watch module is strict without a 'use strict' literal
#
# Usage: scripts/jerry_build.sh [JERRY_SRC] [OUT]
#   JERRY_SRC default: /home/user/jerry/tools-jerry/jerryscript  (vendored tree, branch tools-jerry; copied, not modified)
#   OUT       default: /home/user/jerry-build
# Needs: cmake, gcc, python3. No network.
set -euo pipefail

SRC_IN=${1:-/home/user/jerry/tools-jerry/jerryscript}
OUT=${2:-/home/user/jerry-build}
SRC="$OUT/src"

mkdir -p "$OUT"
rm -rf "$SRC"
cp -a "$SRC_IN" "$SRC"

# --- patch: add `generate --strict` (sets JERRY_SNAPSHOT_SAVE_STRICT, jerry-core/include/jerryscript-snapshot.h).
python3 - "$SRC/jerry-main/main-unix-snapshot.c" <<'PY'
import sys
p = sys.argv[1]
s = open(p).read()
if 'OPT_GENERATE_STRICT' not in s:
    s = s.replace("  OPT_GENERATE_STATIC,\n", "  OPT_GENERATE_STATIC,\n  OPT_GENERATE_STRICT,\n", 1)
    s = s.replace('''               .help = "generate static snapshot"),\n''',
                  '''               .help = "generate static snapshot"),\n'''
                  '''  CLI_OPT_DEF (.id = OPT_GENERATE_STRICT, .longopt = "strict",\n'''
                  '''               .help = "parse in strict mode (JERRY_SNAPSHOT_SAVE_STRICT), as the watch modules are"),\n''', 1)
    s = s.replace('''        snapshot_flags |= JERRY_SNAPSHOT_SAVE_STATIC;\n        break;\n      }\n''',
                  '''        snapshot_flags |= JERRY_SNAPSHOT_SAVE_STATIC;\n        break;\n      }\n'''
                  '''      case OPT_GENERATE_STRICT:\n      {\n        snapshot_flags |= JERRY_SNAPSHOT_SAVE_STRICT;\n        break;\n      }\n''', 1)
    assert s.count('OPT_GENERATE_STRICT') == 3, 'patch failed'
    open(p, 'w').write(s)
PY

cd "$SRC"
# Watch-compatible build (4-byte compressed pointers, es5.1, float64, snapshot save+exec).
python3 tools/build.py --builddir="$OUT/build32" \
  --cpointer-32bit=on --profile=es5.1 \
  --snapshot-save=on --snapshot-exec=on --jerry-cmdline=on --jerry-cmdline-snapshot=on \
  --error-messages=on --line-info=off \
  --compile-flag=-Wno-error

# Reference build with the default 2-byte cpointers (produces flag 0x000 snapshots: NOT watch-compatible).
if [ "${JERRY_BUILD_REF16:-0}" = 1 ]; then
  python3 tools/build.py --builddir="$OUT/build16" \
    --cpointer-32bit=off --snapshot-save=on --snapshot-exec=on --jerry-cmdline-snapshot=on \
    --compile-flag=-Wno-error
fi

ls -l "$OUT/build32/bin/jerry" "$OUT/build32/bin/jerry-snapshot"
echo "compile: $OUT/build32/bin/jerry-snapshot generate --strict -o out.js in.js"
