# JerryScript toolchain for the watch (snapshot v17)

Run 10, subagent B. Tags: [C] confirmed from bytes/code, [I] inferred, [?] open. Paths under `jerry-core/` are in
the vendored tree `tools-jerry/jerryscript` (branch `tools-jerry`).

## TL;DR

- Engine: JerryScript commit **d08b46d1** (2018-09-24), `JERRY_SNAPSHOT_VERSION 17u`
  [C] `jerry-core/api/jerry-snapshot.h:44`, `tools-jerry/README-REA.md`.
- Watch build configuration, recovered from the snapshots: **4-byte compressed pointers**, **float64 numbers**,
  **es5.1 profile**, regexp built-in on, **no line info**, not static, all code **strict**.
- Build: `scripts/jerry_build.sh` (copies the vendored tree to `/home/user/jerry-build/src`, adds a `--strict` option
  to the snapshot CLI, builds into `/home/user/jerry-build/build32`).
- Compile an app file:
  ```
  /home/user/jerry-build/build32/bin/jerry-snapshot generate --strict -o OUT.js IN.js
  ```
  The output file is the snapshot itself. The watch stores snapshots under their `.js` names (see below).
- Proof: with source rebuilt from the disassembly, our compiler gives files **byte-identical** to two watch
  modules: `system/lib/js/shutdownGPS.js` (164 B, flags 0x100) and `system/lib/js/systemStorage.js` (710 B,
  flags 0x101, has a regex) [C] (`cmp` gives no difference).
- Every watch snapshot (228 app blobs + 32 `system/lib/js` modules) loads in our `jerry` and runs. The only failures
  are runtime `ReferenceError`s for the missing natives (`module`, `require`, `console`). With a small prelude that
  defines them, the modules run to the end and export their functions [C].
- Plain JS source: **no pulled file is plain-text JS**. All 260 `.js` blobs start with `JRRY` [C]. We cannot tell
  whether the firmware would also accept source, because no firmware binary has been pulled [?]. Ship snapshots.

## 1. Build

```
scripts/jerry_build.sh                      # default: /home/user/jerry/tools-jerry/jerryscript -> /home/user/jerry-build
JERRY_BUILD_REF16=1 scripts/jerry_build.sh  # also build build16/ (2-byte cpointers, flag 0x000) for comparison
```

What the script runs (gcc 13.3, cmake, python3; no network):

```
python3 tools/build.py --builddir=/home/user/jerry-build/build32 \
  --cpointer-32bit=on --profile=es5.1 \
  --snapshot-save=on --snapshot-exec=on --jerry-cmdline=on --jerry-cmdline-snapshot=on \
  --error-messages=on --line-info=off --compile-flag=-Wno-error
```

Outputs:

| Binary | Use |
|---|---|
| `/home/user/jerry-build/build32/bin/jerry-snapshot` | `generate [--strict] [-s] -o OUT IN.js`, `litdump -o OUT SNAP...`, `merge` |
| `/home/user/jerry-build/build32/bin/jerry` | `--exec-snapshot F` (can be repeated; runs in order), REPL, plain `.js` |
| `scripts/snap_disasm.py` (stdlib) | header / literal table / per-function CBC disassembly |

**Patch (only in the build copy, not in the vendored tree).** The stock `generate` command has no strict switch,
although the API has one: `JERRY_SNAPSHOT_SAVE_STRICT = (1u << 1)` [C]
`jerry-core/include/jerryscript-snapshot.h:36`. The script adds `--strict`, which sets that flag in
`jerry-main/main-unix-snapshot.c` `process_generate`. We need it because every top-level watch function has
`CBC_CODE_FLAGS_STRICT_MODE` set, and its literal pool has no `'use strict'` string. Writing `"use strict";` in the
source gives a different file: it adds a `PUSH_LITERAL 'use strict'; POP_BLOCK` and a 12-byte literal [C] (compared
on shutdownGPS). Either form should run on the watch (strictness is not in the header flags), but `--strict` matches
the watch exactly.

## 2. Header and the global flags 0x100 / 0x101

Header layout (all little-endian u32) [C] `jerry-core/api/jerry-snapshot.h:24-34`:
`magic 'JRRY' (0x5952524A, :39)`, `version 17 (:44)`, `global_flags (:30)`, `lit_table_offset`, `number_of_funcs`,
`func_offsets[]`. In each func offset, the lowest bit marks eval context (:33). The header is aligned up to
JMEM_ALIGNMENT (8), so the first function starts at 0x18 [C] (`jerry-snapshot.c:751`, every watch file has
`func_offsets=[0x18]`).

Flag bits [C] `jerry-snapshot.h:49-56`:

| Bit | Name | Set when |
|---|---|---|
| 0x001 | `JERRY_SNAPSHOT_HAS_REGEX_LITERAL` | the code contains a regex literal. Set automatically per file (`jerry-snapshot.c:211`, `:791`) |
| 0x002 | `JERRY_SNAPSHOT_HAS_CLASS_LITERAL` | ES2015 class (never set on the watch; es5.1 cannot produce it) |
| 0x100 | `JERRY_SNAPSHOT_FOUR_BYTE_CPOINTER` | the engine was built with `JERRY_CPOINTER_32_BIT` (`jerry-snapshot.c:45-47`), i.e. cmake `FEATURE_CPOINTER_32_BIT` / `build.py --cpointer-32bit=on` (`jerry-core/CMakeLists.txt:23,177-178`). `--system-allocator=on` forces it too (`CMakeLists.txt:51`) |

So **0x100 = 32-bit cpointer engine, no regex in the file**, and **0x101 = the same plus at least one regex literal**
[C]. Across all 260 watch snapshots the flag matches the content exactly: all 41 files with flags 0x101 contain at least one regex in the disassembly (for example systemStorage `/\./g`), and none of the 219 files with 0x100 does.

How the loader checks the flags [C] `jerry-snapshot.c:64-74` and `:930-932`: it clears the regex/class bits, then
requires the rest to equal the engine's own flags exactly. A snapshot from a default (2-byte cpointer) build has
flags 0x000. **The watch would reject it with "Invalid snapshot version or unsupported features present".** We
reproduced this both ways: build16 `jerry` rejects the watch's shutdownGPS.js, and build32 `jerry` rejects a build16
snapshot [C].

Byte-by-byte for `var x=42;` (build32): `4a525259 11000000 00010000 30000000 01000000 18000000 ...` →
magic/17/0x100/lit@0x30/1 func/@0x18. That is the same header shape as the watch's `globalData.js`
(`... 00010000 68000000 01000000 18000000`) [C].

## 3. Other options that change the bytecode format (none are in the flags; recovered from the content)

| Option | Watch value | Evidence |
|---|---|---|
| `CONFIG_ECMA_NUMBER_TYPE` (`jerry-core/config.h:72-73`) | **FLOAT64** (default) | [C] Each number literal in the table takes 8 bytes (`ecma-literal-storage.c:437`; the gap to the next literal is 8). The values decode exactly as doubles: 4294967295.0 (0xFFFFFFFF colours, which float32 cannot hold), 1.1, 0.96, 4.18585182085. Constant pools also hold direct integers up to 100000000, above the float32 direct-int limit 0x7fffff and below the float64 limit 0x7ffffff (`ecma-globals.h:179,188`). A float32 engine would misread all of these. |
| profile | **es5.1** (default, `CMakeLists.txt:33`) | [C] None of the 260 files has an arrow/class/ES2015 opcode or the `arrow` function flag. [I] es2015-subset would give the same bytes for ES5 code, but es5.1 is what we can show. |
| line info | **off** | [C] There is no `CBC_EXT_LINE` opcode in any disassembly (`byte-code.h:550`). |
| static snapshot | **no** | [C] No function has `CBC_CODE_FLAGS_STATIC_FUNCTION` (`byte-code.h:685`). Do not pass `-s`. |
| strict | **yes, at parse level** | [C] Every function is `strict`. Use `--strict` (section 1). |
| endianness / host word size | little-endian; host 64-bit is fine | [C] The output is byte-identical to the watch's (32-bit ARM) files. Literal values are always u32 `ecma_value_t` (`ecma-globals.h:98`). |
| string encoding | u16 length + UTF-8, padded to 2 bytes | [C] `ecma-literal-storage.c:216-221,440-448`. Direct and magic strings are written out as plain string literals (`:241`), so magic-string ids do not have to match between builds. |

## 4. Verification results

1. **Byte-identical rebuilds** [C]. Inputs: `/home/user/jerry-build/t/gps.js` → `shutdownGPS.js` (164 B) and
   `/home/user/jerry-build/t/ss.js` → `systemStorage.js` (710 B, regex `/\./g`, flags 0x101). Both compiled with
   `generate --strict`; `cmp` gives no difference. The watch's module shape: the top level is an IIFE
   `(function(){ ...; module.exports = {...}; return module.exports; })();`.
2. **Loading the watch's own snapshots** [C]. `jerry --exec-snapshot X` on every Calculator, Timer and launcher
   `.js` and on lib `util`, `mvvm`, `timeFormat`, `common`, `shutdownGPS` and `globalData` gives only
   `ReferenceError: require|module|console is not defined`. That is a runtime error, not a loader error.
3. **Full run with a prelude** [C]. `/home/user/jerry-build/t/prelude.js` defines `module`, `console` and
   `require`; `post.js` lists the exports.
   `jerry --exec-snapshot prelude.snap --exec-snapshot MOD --exec-snapshot post.snap` runs to the end:
   - calcOperation exports getCalcData, spliteStr and getPercentCalcData.
   - util exports isNull, isNumber, … and errnoException.
   - systemStorage exports getItem, setItem, removeItem, onChange and offChange.
4. Our own snapshot `print("answer "+(40+2)+" "+/a(b)/.exec("xab")[1]+" "+0.1*3)` runs on build32 and prints
   `answer 42 b 0.30000000000000004` [C].
5. **Literal dump**:
   - Stock: `jerry-snapshot litdump -o out.list SNAP...` (strings only, merged).
   - Ours: `scripts/snap_disasm.py --lits` (strings and numbers, with table offsets).

Disassemblies of all 260 watch snapshots (lib + Calculator/Timer/launcher/panels, every locale):
`/tmp/claude-0/-home-user-REA-Watch/5317d958-bd00-52db-a068-867395d539da/scratchpad/B/disasm/*.txt`.

## 5. Disassembler (`scripts/snap_disasm.py`)

`python3 -I scripts/snap_disasm.py [--lits|--header] [--float32|--float64] FILE...`

For each function it prints: status flags, stack, args, register_end, ident_end, const_literal_end and literal_end.
Then the literal slots (`r#` registers, `id:` identifiers, `lit:` constants, `func@` nested functions or regexes),
the argument names, and the CBC instruction stream with literal operands resolved and branch targets. Then the
literal table.

Where its rules come from:
- Opcode names and flags: generated by preprocessing `CBC_OPCODE_LIST` / `CBC_EXT_OPCODE_LIST` from
  `parser/js/byte-code.h`, so the opcode numbers match exactly.
- Operand decoding: copied from `parse_print_final_cbc` (`parser/js/js-parser.c`).
- Literal-index encoding: limit 255/delta 0xFE01, or 128/0x8000 with `full_lit_enc` (`vm/vm.c:604-613`).
- Nested function offsets: relative to the parent function (`jerry-snapshot.c` `snapshot_load_compiled_code`).
- Snapshot literal values: `(v&7)==7`, offset `v>>4`, bit 3 = number (`ecma-literal-storage.c:226-231`).
- Number width: inferred from the gaps in the table, or forced with a flag.

## 6. Can the firmware take plain JS source?

- [C] In the pulled data, no: every `.js` entry in all four `.prc` files (228 blobs) and all 32
  `system/lib/js/*.js` files is a `JRRY` v17 snapshot. The only text blobs are `app.json` (JSON) and XML font
  descriptions. The extra hash-named `.snap` blobs are snapshots as well.
- [I] The firmware loads modules through `require('<path without .js>')` (for example `'pages/mainWindow/mainWindow'`,
  `'transitions'`, `'system.screen'` in Calculator `app.js`). That points to a native loader calling
  `jerry_exec_snapshot`, which rejects anything without the JRRY magic and version (`jerry-snapshot.c:930-932`).
- [?] We cannot tell whether the loader falls back to `jerry_parse` for source, or whether the JS parser is built
  into the watch engine at all (`JERRY_DISABLE_JS_PARSER`). There is no firmware image, and no app uses
  `eval`/`Function` (no such literal in any table). **Plan on shipping snapshots**; source is an untested fallback.

## 7. Writing app JS for this engine

- ES5.1 only: `var`/`function`, no `let`/`const`/arrow/class/template strings. The es5.1 compiler rejects them,
  which is what we want.
- Wrap each module the way the watch does: `(function () { ...; module.exports = {...}; return module.exports; })();`
  and compile with `--strict`.
- Each file is compiled separately into one snapshot with one function (`number_of_funcs=1`), stored in the `.prc`
  under its source path (`app.js`, `pages/x/x.js`, `modules/y.js`).
