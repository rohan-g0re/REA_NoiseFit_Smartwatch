# JerryScript v17 toolchain for the watch

How to build the 2018 JerryScript that matches the snapshots on the owner's Noise ColorFit Pro 6 Max, and how to
compile a `.js` file into a snapshot the watch will accept.

Tags: [C] confirmed (cited, or reproduced by a command shown here), [I] inferred, [?] unknown.
Source cites are relative to `tools-jerry/jerryscript/` (vendored commit d08b46d1, 2018-09-24).
Watch files are cited as `watch-dump/...`, from the read-only dump at `/home/user/wd/watch-dump/`.

## TL;DR

```sh
scripts/build_jerry.sh <tools-jerry-worktree> <out-dir>       # about 30 s on 4 cores; ends with a byte-exact self-test
# wrapped.js = (function(){ <module body> return module.exports; })();
<out-dir>/bin/jerry-snapshot generate --strict -o module.bin wrapped.js
<out-dir>/bin/jerry --exec-snapshot module.bin                  # load and run it on the host
```

- [C] Built this way, `generate --strict` gives **byte-identical** output for the reconstructed source of
  `watch-dump/system/lib/js/globalData.js`. Both files have sha1 `9dd48091ac708a25ef4fe11cfd1cc68811fdb491`.
  The fixed sample source is shown in the next line; it is 118 bytes with no trailing newline, and its sha1 is
  `4c69753e914ec2045960ecbf223997483e7530a8`. A trailing newline does not change the snapshot [C].
  `(function(){ module.exports = { sport: { geolocationContro: null, eventControl: null } }; return module.exports; })();`
- [C] `--strict` is a **local patch** that the build script applies to its private copy of
  `jerry-main/main-unix-snapshot.c`. The 2018 command line only offers `--static`
  (`jerry-main/main-unix-snapshot.c:184-199`). The patch sets the library flag `JERRY_SNAPSHOT_SAVE_STRICT`
  (`jerry-core/include/jerryscript-snapshot.h:36`), which reaches `parser_parse_script(..., is_strict)`
  (`jerry-core/api/jerry-snapshot.c:759-764`). The vendored tree itself is not modified.

## Build configuration that matches the watch

| Setting | Value | Evidence |
|---|---|---|
| Snapshot version | 17 | [C] `jerry-core/api/jerry-snapshot.h:44`; every pulled snapshot has version 17 |
| Compressed pointers | **32-bit** (`--cpointer-32bit=on`, `JERRY_CPOINTER_32_BIT`) | [C] header flag 0x100, see below; `jmem/jmem.h:67` |
| Number type | float64 (default, `jerry-core/config.h:70-73`) | [C] number literals take 8 bytes and decode as plausible doubles: `unitConversion.js` has 1.8, 0.62137 and 4.18585182085, each followed by the next literal at +8 |
| Literal alignment | 2 (`JERRY_SNAPSHOT_LITERAL_ALIGNMENT_LOG 1`) | [C] `jerry-core/ecma/base/ecma-literal-storage.c:216-221`; the pulled literal offsets are even but not 4-aligned (+18, +26, ...) |
| Profile | es5.1 (default, `jerry-core/CMakeLists.txt:33`) | [I] all 260 pulled snapshots load and run. The profile is not stored in the header [C] (`jerry-core/api/jerry-snapshot.c:36-56`). No snapshot has the class flag 0x2 [C] |
| Line info | OFF (default, `jerry-core/CMakeLists.txt:28`) | [C] the byte-exact globalData match |
| Mode | regular, not `--static`; global code, not function snapshot | [C] `func_offsets[0]=24`, low bit 0 = global (`jerry-snapshot.h:33`) |
| Top-level parse | strict (`JERRY_SNAPSHOT_SAVE_STRICT`) | [C] see "Shape of the watch's snapshots" |

The error-messages, logging and parser-dump settings do not change snapshot bytes [C]. The build with all three on
still matched globalData exactly.

## Header and flags (`<4sIIII` then the function offsets)

`jerry_snapshot_header_t` (`jerry-core/api/jerry-snapshot.h:24-34`) is laid out as magic `JRRY` (0x5952524A), version,
global_flags, lit_table_offset, number_of_funcs, then `func_offsets[]` (low bit 0 = global code, 1 = eval context).

Flags (`jerry-core/api/jerry-snapshot.h:49-56`, computed in `jerry-core/api/jerry-snapshot.c:36-56`):

- [C] `0x001` `JERRY_SNAPSHOT_HAS_REGEX_LITERAL`: the bytecode contains a regex literal. This is a dynamic flag.
- [C] `0x002` `JERRY_SNAPSHOT_HAS_CLASS_LITERAL`: never seen on the watch.
- [C] `0x100` `JERRY_SNAPSHOT_FOUR_BYTE_CPOINTER`: set when the engine is built with `JERRY_CPOINTER_32_BIT`.
  This is a compile-time flag.

So **256 means a 32-bit-cpointer build**, and **257 means the same build with a regex literal in the module** [C].
On the watch, 257 appears in `filterEncoder`, `musicControl`, `mvvm`, `popupPriority`, `sensorControl`,
`systemStorage`, `unitConversion` and `warnPage`, plus 5 Calculator, 1 Timer and 5 launcher entries.

The loader masks off the regex and class bits and requires the remaining bits to equal its own build's flags
(`jerry-core/api/jerry-snapshot.c:63-74`, checked at `:930-936`).

- [C] A 16-bit-cpointer build (`bin/jerry-snapshot-cp16`) writes flags 0x0.
- [C] A 16-bit-cpointer `jerry` rejects the watch's `util.js` with `TypeError: Invalid snapshot version or
  unsupported features present`.
- [I] The watch firmware is therefore a `JERRY_CPOINTER_32_BIT` build, and a 16-bit snapshot would be refused on
  the watch in the same way.

## Literal table and function encoding

- [C] **Literal table** (`jerry-core/ecma/base/ecma-literal-storage.c:355-461`). Each string is a `u16` length
  followed by its UTF-8 bytes, padded to 2 bytes. Each number is a raw 8-byte `ecma_number_t`.
- [C] **Literal references** in a function's literal array take the form `(offset << 4) | 8·is_number | 7`, where 7 is
  `ECMA_TYPE_SNAPSHOT_OFFSET` (`jerry-core/ecma/base/ecma-literal-storage.c:226-231`,
  `jerry-core/ecma/base/ecma-globals.h:79`, `jerry-core/ecma/base/ecma-literal-storage.c:473-490`).
- [C] **Nested functions and regexps** are stored in the template-literal slots, as byte offsets relative to the
  parent function.
- [C] **Function headers** are `ecma_compiled_code_t {u16 size>>3, u16 refs, u16 status_flags}` followed by the
  `cbc_uint8_arguments_t` or `cbc_uint16_arguments_t` fields (`jerry-core/parser/js/byte-code.h:647-671`).
  The status flags are listed at `jerry-core/parser/js/byte-code.h:678-687`.
- [C] `jerry-snapshot litdump FILE...` works on the pulled snapshots. It writes `len string` lines. Magic strings
  such as `Date` and `getHours` are left out of litdump but are present in the raw table.
- [C] `jerry-snapshot merge -o out a.bin b.bin` also works on them. The result has 2 functions and runs with
  `jerry --exec-snapshot-func out 1`.
- [C] For a full tree and literal dump, use the scratch helper `scratchpad/b/tools/jrry_dump.py`. Opcode names come
  from `scratchpad/b/cbc_names.txt`, which `names.c` generates from the dump build's `cbc_names[]`
  (`jerry-core/parser/js/byte-code.c:67`).

## Shape of the watch's snapshots

- [C] All 260 pulled JRRY blobs have **identical** top-level code. That is 32 `system/lib/js/*.js` files and 76
  blobs × 3 locales from Calculator, Timer, launcher and customPanels, under
  `scratchpad/raw/*/*/*.bin`. The 24-byte top-level code is
  `03 00 01 00 09 00 01 00 00 00 00 01 | 18 00 00 00 | 28 00 b8 46 00 00 00 00`: status 0x9
  (FUNCTION|STRICT), one template literal, then `CBC_PUSH_LITERAL fn; CBC_CALL0_BLOCK; CBC_RETURN_WITH_BLOCK`.
  In source form that is `(function(){...})();` parsed in strict mode.
- [C] Our `generate --strict` on `(function(){ ... })();` reproduces those 24 bytes exactly.
- [C] Putting `'use strict';` in the source instead does not reproduce them. It adds a `"use strict"` string
  literal and `CBC_POP_BLOCK` at the top level.
- [C] Putting `'use strict'` inside the wrapper does not reproduce them either. It leaves the global code at status
  0x1 (sha1 `300ca6a2...` instead of the watch's).
- [C] **Library modules**: 61 of the inner wrappers end in `CBC_PUSH_PROP_LITERAL_LITERAL module.exports;
  CBC_RETURN`, which is `return module.exports;`.
- [C] **App and page modules**, such as Calculator `app.js` (hash 0a2e9022 = BKDR("app.js")), end in
  `CBC_CALL1 …; CBC_RETURN_WITH_BLOCK`, which is a final `App({...})` or `Page({...})` style call with no return.
- [?] Whether the vendor's build tool adds the wrapper and the `return module.exports` itself, or developers write
  them in the source, cannot be told from the bytes. Either way, writing them ourselves gives matching bytes.
- [C] Each app snapshot holds one global function (`number_of_funcs=1`, offset 24). They are not function snapshots;
  `jerry_generate_function_snapshot` exists at `jerry-core/api/jerry-snapshot.c:1798` but is not used.

## Host execution test (format compatibility)

- [C] `bin/jerry --exec-snapshot` loads every one of the 260 pulled snapshots (`jerry-main/main-unix.c:351-353,632`).
  Each fails only with a runtime `ReferenceError: <native> is not defined` (`module`, `require`, `console`, ...),
  never with "Invalid snapshot".
- [C] With a prelude snapshot that defines `module`, `require` and `console`, and a post snapshot that prints the
  export keys, the watch modules run fully on the host. For example, `util.js` exports `isNull, isUndefined, …,
  inherits, mixin, format`; `timeFormat.js` exports `timeFormatInit, timeFormatUnInit, timeFormat`; `assert.js`
  exports a function with `equal`, `strictEqual`, ….

```sh
B=<out-dir>/bin
$B/jerry --exec-snapshot prelude.bin --exec-snapshot watch-dump/system/lib/js/util.js --exec-snapshot post.bin
```

## Binaries produced by `scripts/build_jerry.sh`

| File | Build |
|---|---|
| `bin/jerry-snapshot` | 32-bit cpointer, es5.1, snapshot save+exec, error messages and logging on, `--strict` patch |
| `bin/jerry` | same build: `--exec-snapshot FILE` (repeatable), `--exec-snapshot-func FILE N`, plain `.js` too |
| `bin/jerry-snapshot-dump`, `bin/jerry-dump` | same, plus `--show-opcodes=on --show-regexp-opcodes=on`; `generate --show-opcodes` prints the bytecode |
| `bin/jerry-snapshot-cp16` | control build with 16-bit cpointer (flags 0x0); **not** watch-compatible |

- [C] The build needs cmake 3.28 and gcc, with no network.
- [C] It writes only to `<out-dir>`, copying `jerryscript/` to `<out-dir>/src`, and refuses an out-dir inside the
  worktree.
- [?] Engine settings that the snapshot does not encode, such as the watch's heap size, external context and the
  native module set, cannot be learned from snapshots. They do not affect whether a snapshot is compatible.
