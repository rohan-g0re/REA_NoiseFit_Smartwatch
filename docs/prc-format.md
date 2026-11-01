# PersimWear "CR" resource container (`app.prc`, `customPanels.prc`)

Decoded in cloud run 10 from the four containers pulled off the owner's watch (branch `watch-dump`):

| sample | bytes | locales | entries/locale |
|---|---|---|---|
| `system/apps/com.realthread.Calculator/app.prc` | 66 456 | default, en-US, th-TH | 32 |
| `system/apps/com.realthread.Timer/app.prc` | 212 364 | default, en-US, th-TH | 36 |
| `system/apps/launcher/app.prc` | 3 699 376 | default, en-US, th-TH | 645 |
| `system/widgets/panels/customPanels.prc` | 1 542 736 | default, en-US, th-TH | 26 |

Tooling: `scripts/prc_tool.py` (stdlib only): `list`, `unpack`, `pack`, `build`, `snapinfo`, `hash`, `--selftest`.
The selftest checks the hash vectors, a synthetic build/unpack/pack, and, for every pulled `.prc` it can find:
`pack(unpack(x)) == x`, a convention rebuild `== x`, and the ordering/field4 rules for every known name.
It passes on all four [C] (`scripts/prc_tool.py:1195`).

Tags: **[C]** confirmed from bytes or code, **[I]** inferred, **[?]** open. `file@N` is a byte offset in that file.
All integers are little-endian u32.

---

## 1. Layout overview

```
+--------------------------------------+ 0
| CR v1 outer header: 8 + 20*n bytes   |
+--------------------------------------+ 8+20*n   (= 68 for n=3)
| body: blobs, each starting at a      |
| 4-byte boundary, zero padding        |
|  1. default-locale blobs, pool order |
|  2. en-US override blobs             |
|  3. th-TH override blobs             |
+--------------------------------------+ (aligned to 4)
| CR v2 table "default"  8+16*count    |
| CR v2 table "en-US"    8+16*count    |
| CR v2 table "th-TH"    8+16*count    |
+--------------------------------------+ EOF (nothing after the last table)
```

[C] Body begins right after the outer header: first blob at 68 (Calculator@68, Timer@68, launcher@68, panels@68).
[C] Every gap between blobs, and between the last blob and the first table, is the zero padding needed to
reach a 4-byte boundary. No non-zero padding appears anywhere in the 4 files (checked with
`SCRATCH/A/parse.py`; Calculator has 2 pad bytes @64894, launcher 2 @3668390, Timer and panels 0).
[C] The tables are contiguous, in outer-header order, and the last one ends exactly at EOF
(Calculator: 64896+520, 65416+520, 65936+520 = 66456).

## 2. Outer header (CR v1)

| off | size | field |
|---|---|---|
| 0 | 4 | magic `43 52 01 00` ("CR", version 1) [C] Calculator@0 |
| 4 | 4 | `n` = number of locales (3 in every sample) [C] |
| 8+20*i | 4 | `bkdr131(locale name)` [C] (default=0xdc8b8bf9, en-US=0xfbb23af6, th-TH=0x02321785) |
| +4 | 4 | absolute file offset of that locale's CR v2 table [C] |
| +8 | 4 | its size = 8 + 16*count [C] |
| +12 | 8 | locale name, ASCII, NUL padded to 8 bytes (so a locale name is at most 8 bytes) [C] |

[C] Order is `default, en-US, th-TH` in all four files. It is not sorted by hash (0xdc.., 0xfb.., 0x02..), so it is
the packer's locale list order. [I] The firmware picks the table whose name or hash matches the current system
language and falls back to `default`.

## 3. Locale table (CR v2)

| off | size | field |
|---|---|---|
| 0 | 4 | magic `43 52 02 00` ("CR", version 2) [C] Calculator@64896 |
| 4 | 4 | `count` [C] |
| 8+16*j | 4 | `nameHash` = `bkdr131(runtime path)` [C] |
| +4 | 4 | absolute file offset of the blob [C] |
| +8 | 4 | blob size in bytes [C] |
| +12 | 4 | `field4`: name-pool offset (section 4) [C] |

[C] Entries are sorted ascending by `nameHash` (unsigned), which means lookup can be a binary search.
[C] Every locale table lists the full file set. In all four samples the three tables have the same hash set
(launcher/panels checked with `SCRATCH/A` scripts; Calculator 32/32/32, Timer 36/36/36).
[C] An entry that the locale does not override points at the same blob offset as the default table. An override
points at its own copy: Calculator `values/fonts.xml` is at @63428 (default), @63860 (en-US), @64292 (th-TH), and
the three copies are **byte-identical**. Calculator default and en-US `values/strings.bin` are also identical (43 B) but
stored twice. So the packer stores a separate blob whenever the source tree has a locale file, and it does not
deduplicate.
[C] `customPanels.prc` has no overrides: all three tables point at the same `values/strings.bin` @1541412.
[C] Which files get overrides in the samples: only `values/fonts.xml` and `values/strings.bin` (Calculator, Timer,
launcher).

## 4. `field4`: the name-pool offset (solved)

`field4` is the byte offset that each file's **source path string** would have in a NUL-terminated string pool
placed directly after the table. Only the offsets are stored, not the pool [C]. The table's `size` is exactly
8+16*count, and the last table ends at EOF.

```
field4[first in pool order] = 8 + 16*count            (= table size; 0x208 Calculator, 0x248 Timer, 0x1a8 panels, 0x2858 launcher)
field4[next]                = field4[prev] + len(pool_name(prev)) + 1
```

[C] It is strictly increasing in body/file order. The deltas minus 1 give the pool-name lengths. Every one of
the 635 recovered names matches its delta, under this `pool_name` rule (`scripts/prc_tool.py:715`):

| file kind | pool name | evidence |
|---|---|---|
| code: `*.js`, `*.json`, `*.pld` | the runtime path itself | `app.js` delta 7, `app.json` 9, `modules/calcOperation.js` 25, `pages/mainWindow/mainWindow.js` 31 [C] |
| resource (everything else) in default | `"res/" + path` (len + 4) | `images/calculator.png` (21) delta 26, `values/fonts.xml` (16) delta 21, `card_bg_images/red.png` (22) delta 27 [C] for the length; the `res/` spelling is [I] |
| resource override for locale L | `"res/<dir>-L/<rest>"` (len + 4 + len(L) + 1) | en-US/th-TH `values/fonts.xml` delta 27 = 16+4+6+1, so `values/strings.bin` field4 moves by +6 (Calculator 0x518 to 0x51e, Timer 0x5cd to 0x5d3, launcher 30454 to 30460) [C] for the length; the Android-style `values-en-US` spelling is [I] |

So a source tree looked like `app.js, app.json, modules/, pages/, panels/, service/` plus `res/images/...`,
`res/values/{fonts.xml,strings.(xml?)}`, `res/values-en-US/...`, `res/values-th-TH/...`. The packer strips
`res/` and the locale qualifier before hashing [I].

The firmware almost certainly never reads `field4`, since it has no pool to index [I]. `build_prc` still
reproduces it exactly, so generated containers look like the firmware's own.

### 4.1 Re-check against the bytes (2026-11-01): name-pool offset confirmed, pool absent

The parallel run-10 session (branch `origin/cloud/run10`, commit `9e89e75`, where the field is called `extra`)
reached the same conclusion on its own: "offset of the entry's name in a name pool that is not stored in the
file". Both claims were re-tested on the four pulled containers:

| test | result |
|---|---|
| Delta rule above, in all 3 locale tables. Overridden entries use the locale pool name; shared ones use the default name | **1350 consecutive known-name pairs match, 0 mismatch** (Calculator 81, Timer 102, launcher 1113, panels 54; this includes 2 override pairs each in Calculator, Timer and launcher) [C] |
| First field4 in pool order equals the table size, in every table of every file | holds in all 12 tables [C] |
| Is a pool stored anywhere? Mark the outer header, every blob and every table, then look at the rest | every remaining byte is zero alignment padding: Calculator 54 B, Timer 60, launcher 941, panels 35, **none non-zero** [C] |
| Does `field4` point at the entry's own name? Tried as an absolute offset, relative to its table, to the end of the outer header, and to the first table | **0 hits out of 1362 known entries** (tried both the bare and the `res/`-prefixed name) [C]. Calculator `0x264` (exceptionHandler.js): file@612 is snapshot bytes (`mainWindow/mainW…`); table+0x264 = @65508 is an en-US table row |
| Where would a pool start? | table-relative, directly after each table: that is the next table's magic for default and en-US, and **exactly EOF** for th-TH (Calculator 65936+0x208 = 66456 = EOF; Timer 212364, launcher 3699376, panels 1542736, all EOF) [C] |
| Runs of 3 or more NUL-terminated path-like strings anywhere in a file | none in Calculator, Timer or panels. Launcher has 4, all 3-character junk inside PGF blobs, e.g. `GBG\0L-0\0415\0` @3133118 in `imageslist/breathe_l.png` (the others are in `imageslist/timer_l.png` and `ecdc50c4`) [C] |
| Known names that do appear NUL-terminated in the files | they sit inside PLB layouts as image references (Calculator `images/Combined-Shape.png` @17099, inside `pages/mainWindow/mainWindow.pld` @14188+3232), not in a pool [C] |

**Verdict: [C].** `field4` is the offset each entry's name *would* have in a string pool starting right after its
table, which is the name-pool-offset reading (both runs). The pool is **not stored** in any of the four files. The pool
*spellings* (`res/`, `values-en-US`) stay [I]; only their lengths are observable. `build_prc` writes exactly these
values, and `prc_tool.py --selftest` rebuilds all four files byte-exact (round trip + convention rebuild), so the
writer needs no change. The check was an ad-hoc script (not committed) that uses only `prc_tool.parse_prc`,
`pool_name` and `_KNOWN`.

## 5. Body ordering (solved, byte-exact)

[C] Pool order is the same as body order. The rules, checked against every known name in all four files by
`check_conventions` (`scripts/prc_tool.py:1056`):

1. **Code files** (`.js/.json/.pld`), sorted by plain byte-wise `strcmp` of the path. So `app.js` comes before `app.json`,
   then `modules/...`, `pages/<p>/<p>.js` before `pages/<p>/<p>.pld`, then `panels/...`, then `service/...` (Timer).
2. **Resources**, sorted by `strcmp` of their pool name (`res/...`). This gives `card_bg_images/` < `images/` < `values/`.
   Upper case sorts before lower case (`images/Combined-Shape.png` < `images/calculate_BG.png`, Calculator@21104 vs @25332).
3. After all default blobs: each further locale's override blobs, in locale order and pool order
   (Calculator: en-US fonts.xml @63860, en-US strings.bin @64248, th-TH fonts.xml @64292, th-TH strings.bin @64680).
4. Then the tables.

Inside a locale table the pool (field4) order is the default order, with override names swapped in
(fonts.xml before strings.bin in en-US) [C]. [?] When a locale overrides only `strings.bin`, it is unknown whether the
packer re-sorts by the override pool name (`res/values-en-US/strings.bin` < `res/values/fonts.xml`). No sample shows
this case; `build_prc` keeps the default slot.

**Proof:** `build_prc()` given Calculator's own blobs and names rebuilds `com.realthread.Calculator/app.prc`
**byte-exact**. The same holds for Timer. The 4 (Calculator) and 2 (Timer) still-unknown hashes were stood in by
placeholder names of the field4-implied length, slotted at the same sort position
(`SCRATCH/A/verify_build.py`) [C]. `rebuild_from_container()`, which needs no names, rebuilds all four byte-exact [C].

## 6. Name hash

```
def bkdr131(name):            # UTF-8 bytes, no terminating NUL, no leading '/'
    h = 0
    for c in name.encode(): h = (h*131 + c) & 0xffffffff
    return h
```

[C] The same function serves the outer header (locale names) and the tables (runtime paths). Test vectors
(`scripts/prc_tool.py:59`):

| string | hash |
|---|---|
| `default` | `dc8b8bf9` |
| `en-US` | `fbb23af6` |
| `th-TH` | `02321785` |
| `app.js` | `0a2e9022` |
| `app.json` | `8b5c306d` |
| `pages/mainWindow/mainWindow.js` | `9c1ba413` |
| `pages/mainWindow/mainWindow.pld` | `e22684be` |
| `images/calculator.png` | `fb80e100` |
| `service/timerService.js` | `11dcfa45` |
| `values/fonts.xml` | `bdd37ee0` |
| `values/strings.bin` | `be465ce2` |

[C] Hashed paths are relative, with no leading `/`, and include the extension as the runtime references it. Images
keep `.png` even though the payload is PGF. Layouts use **`.pld`**: `pages/mainWindow/mainWindow.plb` hashes to
`…bc`, only the last-character term away from `…be`, which pinned `.pld`. JS uses `.js`.
Runtime references come without extension in places (`require('modules/calcOperation')`, page path
`pages/mainWindow/mainWindow` in the snapshot strings). [I] The loader appends `.js` / `.pld` before hashing.

## 7. Blob types seen

| magic | type | where |
|---|---|---|
| `JRRY` | JerryScript snapshot v17. Header `<4sIIII>` magic, version=17, global_flags, lit_table_offset, number_of_funcs, then u32 func_offsets[n] (bit0 = eval context). Flags 0x100 = `JERRY_SNAPSHOT_FOUR_BYTE_CPOINTER`, 0x101 = that plus `HAS_REGEX_LITERAL` (`jerryscript/jerry-core/api/jerry-snapshot.h:49-55`) [C] | `*.js` (all JS is compiled; **no plain-text JS in any sample** [C]) |
| `PLB\0` | binary layout (widget tree: ids, `bindtap`/`bindtouch` handler names, image paths, font paths, rects, colors) [C] Calculator@14188 | `pages/<p>/<p>.pld`, `panels/*.pld` |
| `PGF\0` | image in PGF (header and pixel formats in section 7.1) [C] | `images/*.png`, `card_bg_images/*.png` |
| `\x89PNG` | plain PNG [C] Calculator@21828 (24x18 RGBA). [I] PNG is accepted as-is. | 1 in Calculator, 1 in launcher |
| `{` | `app.json`, re-serialised by the packer (313 B in the prc vs 368 B on disk; `tag` on one line) [C] Calculator@788 | `app.json` |
| `<?xml` | font description `<body><default .../><face family=..><url>internal://fonts#X.ttfb</url>…` [C] Calculator@63428 | `values/fonts.xml` |
| u32 count | compiled string table (section 8) [C] | `values/strings.bin` |
| other | raw TTF in launcher (`fonts/Gilroy-Medium.ttf`) [I] | |

[C] The on-disk icon `apps/com.realthread.Calculator/calculator_l.png` (4544 B) is PGF, not PNG, and is
byte-identical to the container blob `images/calculator_l.png` (Calculator@41948). `app.json` `icon` names the
on-disk copy next to app.prc; `setting.icon` (`images/calculator.png`) names an in-container path.

### 7.1 PGF image (from run 10 session A, re-verified 2026-11-01)

```
"PGF\0" | 16 x 00 | u32 n_frames (=1) @20 | u32 frame_off (=28) @24
frame @28: u16 w | u16 h | u16 stride | u8 fmt | u8 lz4
           [u16 ncolors   if fmt in (4, 6)]
           u32 raw_size                       (= stride*h + 4*ncolors)
           [u32 lz4_size  if lz4 = 1]
           data: LZ4 *block* (no frame header) if lz4, else raw. raw = pixels (stride*h), then the palette
stride = align16(w) * bytes-per-pixel
```

[C] All 558 distinct PGF blobs in the four containers parse this way, with 1 frame at 28. 471 are LZ4 and all of
them decompress to `raw_size`. Every `raw_size` equals `stride*h + 4*ncolors`. Checked with
`pld_tool.pgf_decode`.
[C] Formats: **fmt 6** (539) = 8-bit index + ARGB palette with alpha; **fmt 1** (12) = 32-bit pixels, byte order
B,G,R,A; **fmt 4** (7) = 8-bit index whose palette is all opaque [C run 10]. None is ETC2, even though the device
reports an etc2 image format [C run 10].
[C] fmt-1 colour is **premultiplied**: no colour byte exceeds alpha in any of the 12 fmt-1 blobs
(`pld_tool.py --selftest`). Run 10 found the same over the palettes of all PGFs.
[C] The one uncompressed fmt-1 blob (Timer `images/sure_butn.png`, 280x80, stride 1152, 92 200 B) re-encodes
byte-exact with `pld_tool.pgf_argb8888()`. `pld_tool.icon_pgf()` turns a PNG into such a PGF. It is optional:
`app_build` still ships a real PNG icon, and that PNG rendered on the watch. Whether the firmware draws a PGF
we built is untested on the device [?].

Resource URLs [C, string literals in Timer and launcher]: package files are named as `internal://<mount>#<path>`,
for example `internal://system.apps#com.realthread.Timer/app.prc`, `internal://widgets#panels/customPanels.prc`,
`internal://fonts#HONORSansCondenseddigit-Regular.ttf`, `internal://download#simulation/apps/app.prc` (launcher).
Inside an app, images are named by their package path (`images/timer2_butn_start.png`).

`snapinfo` example: `app.js: JRRY v17 flags=0x100 FOUR_BYTE_CPOINTER lit_table_offset=416 funcs=1 size=720`.
The literal table is `[u16 len][utf8]` padded to 2 bytes, or 8-byte doubles, interleaved
(`jerryscript/jerry-core/ecma/base/ecma-literal-storage.c:425-445`). `snapinfo` walks it heuristically.

## 8. `values/strings.bin` (i18n string table, hash 0xbe465ce2)

```
u32 count
count x { u32 keyHash; u32 offset (from blob start); u32 byteLen }   sorted ascending by keyHash
UTF-8 text, concatenated in entry order, no NUL terminators, no padding
```

[C] The key hash is **djb2-xor**: `h=5381; h=(h*33) ^ byte`. Vectors: `app_name`=0x6a3d743c (value "Calculator" /
"Timer"), `error`=0x09de11bd ("Error"), `tip`=0x0b8762e8. Calculator default @63816:
`02000000 | bd11de09 1c000000 05000000 | 3c743d6a 21000000 0a000000 | "Error" "Calculator"`.
[C] Text offsets are consecutive (0x1c, 0x21, …). The key set differs per locale: Timer default 17 keys,
en-US 19, th-TH 19. Locale tables differ in content (Timer en-US "Confirm", "Less than 1 minute left",
" {0} min left" with `{0}` placeholders). The pulled Calculator th-TH table holds Chinese text.
[I] `app.json` `"name":"app_name"` is a key in this table. `prc_tool.build_strings({key: text})` produces it.

## 9. App layout convention (from the recovered names)

```
app.js                      entry snapshot (App lifecycle)                    [C] all 4
app.json                    manifest (re-serialised)                          [C] all 4
modules/<name>.js           helpers, require('modules/<name>')                [C] Calculator, Timer, launcher
pages/<page>/<page>.js      page logic (mvvm Page({...}))                     [C]
pages/<page>/<page>.pld     page layout (PLB binary), same dir and stem       [C]
panels/<name>.pld           reusable sub-layouts (list items, title panel)    [C] Timer, launcher, panels
service/<name>.js           background service named in app.json "service"    [C] Timer
images/<name>.png           images (PGF payload)                              [C]
<other dir>/<name>.png      e.g. card_bg_images/, imagescharge/ (launcher)    [C]
values/fonts.xml            per-app font description, per locale              [C]
values/strings.bin          compiled strings, per locale                      [C]
fonts/<name>.ttf            bundled font (launcher)                           [I]
```

[C] The main page is `pages/mainWindow/mainWindow` in Calculator, Timer and launcher.

## 10. Recovered names: coverage

| container | known / entries | unknown hashes |
|---|---|---|
| Calculator | **28 / 32** | `29ad05c1` (PNG, name len 22, sorts between `images/Fill-6.png` and `images/Path_34201.png`), `0615fa71` (22, between `images/calculator_l.png` and `images/kuang_common.png`), `b3152d4c` (24) and `02ccd7f7` (23) (both between `images/lucency_BG_3.png` and `images/xiaofei.png`). Unreferenced leftover images. |
| Timer | **35 / 36** | `19cd817a` (PGF, len 33, between `images/timer1_ico.png` and `images/timer2_butn_start.png`) |
| launcher | **569 / 645** (JS 57/59, PLB 77/77, PGF 431/504) | 76: 73 PGF images, 2 JS snapshots, 1 PNG; list with `prc_tool.py list` |
| customPanels | **20 / 26** | 6 PGF images |

[C] The run-10 session-A dictionary (`known_names()` in `origin/cloud/run10:scripts/prc_tool.py`, 635 names) names
**more**: launcher **569/645**, customPanels **20/26** (Calculator 28, Timer 35, the same as here). It has **0
conflicts** with this file's `KNOWN_NAMES`, and it is a superset of them on all four files. Loaded into this
`prc_tool`, it passes `check_conventions` (hash, field4 length and sort order) on all four with **0 violations**
(checked 2026-11-01). It is now merged into `KNOWN_NAMES` (commit `2b9055e`, +198 names); before the merge this
file had launcher 372 and customPanels 19.

Name recovery: candidate strings from every non-image blob and the SDK modules, combined with directory and
extension variants (`SCRATCH/A/crack2.py`, `crack3.py`), 2-3-word camelCase combos (`combo.py`, `w3.py`, `w4.py`)
and meet-in-the-middle for short unknown runs (`mitm.py`). Every accepted name matches both the hash and the
field4-implied length. Names found only by brute force, and so [I] (the hash and length match, but the name is
not referenced anywhere): `images/xiaofei.png`, `images/baifenbi.png` (pinyin "tip"/"percent", the Calculator tip
page), `modules/privatetoptitle.js`, `panels/titleItem.pld`, `modules/CalcTitlePanel.js`,
`modules/TimerTitlePanel.js`, `values/fonts.xml`, `values/strings.bin`. Everything else is a string that
literally appears in the app's own code or layouts [C].

### Calculator (`com.realthread.Calculator/app.prc`, default table; pool order = file order)

| hash | offset | size | type | name |
|---|---|---|---|---|
| 0a2e9022 | 68 | 720 | JRRY | app.js |
| 8b5c306d | 788 | 313 | json | app.json |
| e6a62062 | 1104 | 836 | JRRY | modules/CalcTitlePanel.js |
| 4a66def9 | 1940 | 2626 | JRRY | modules/calcOperation.js |
| c1fd339a | 4568 | 2744 | JRRY | modules/dataOperation.js |
| 04ef4d1c | 7312 | 534 | JRRY (flags 0x101) | modules/exceptionHandler.js |
| 09f6c819 | 7848 | 1074 | JRRY (0x101) | modules/resultOperation.js |
| 9c1ba413 | 8924 | 5264 | JRRY | pages/mainWindow/mainWindow.js |
| e22684be | 14188 | 3232 | PLB | pages/mainWindow/mainWindow.pld |
| 5d01936b | 17420 | 1602 | JRRY | pages/tip/tip.js |
| 97cffec6 | 19024 | 2077 | PLB | pages/tip/tip.pld |
| 679dd67b | 21104 | 258 | PGF | images/Combined-Shape.png |
| 8fdc7ac4 | 21364 | 294 | PGF | images/Fill-4.png |
| b2f7e766 | 21660 | 166 | PGF | images/Fill-6.png |
| 29ad05c1 | 21828 | 258 | PNG | ? (22 chars) |
| bddcd1e2 | 22088 | 261 | PGF | images/Path_34201.png |
| 7a69991a | 22352 | 2978 | PGF | images/baifenbi.png [I] |
| 4d42b6bc | 25332 | 7690 | PGF | images/calculate_BG.png |
| fb80e100 | 33024 | 4762 | PGF | images/calculator.png |
| e440470e | 37788 | 2251 | PGF | images/calculator_kuang1.png |
| f5cdfd5f | 40040 | 1908 | PGF | images/calculator_kuang2.png |
| 67f5ae01 | 41948 | 4544 | PGF | images/calculator_l.png (= on-disk icon) |
| 0615fa71 | 46492 | 364 | PGF | ? (22) |
| 2b88df68 | 46856 | 347 | PGF | images/kuang_common.png |
| 341d7967 | 47204 | 2795 | PGF | images/lucency_BG_1.png |
| 45ab2fb8 | 50000 | 2812 | PGF | images/lucency_BG_2.png |
| 5738e609 | 52812 | 6002 | PGF | images/lucency_BG_3.png |
| b3152d4c | 58816 | 789 | PGF | ? (24) |
| 02ccd7f7 | 59608 | 1157 | PGF | ? (23) |
| 68b4009b | 60768 | 2658 | PGF | images/xiaofei.png [I] |
| bdd37ee0 | 63428 | 386 | XML | values/fonts.xml (+ en-US @63860, th-TH @64292, identical) |
| be465ce2 | 63816 | 43 | strings | values/strings.bin (+ en-US @64248 43 B, th-TH @64680 214 B) |

### Timer (`com.realthread.Timer/app.prc`, default table)

| hash | offset | size | type | name |
|---|---|---|---|---|
| 0a2e9022 | 68 | 2042 | JRRY | app.js |
| 8b5c306d | 2112 | 338 | json | app.json |
| 94b660b6 | 2452 | 842 | JRRY | modules/TimerTitlePanel.js |
| 2687de75 | 3296 | 2128 | JRRY | modules/privatetoptitle.js [I] |
| ee761723 | 5424 | 4110 | JRRY | pages/custom/custom.js |
| 066f65ee | 9536 | 2905 | PLB | pages/custom/custom.pld |
| a536bd39 | 12444 | 4816 | JRRY | pages/endTime/endTime.js |
| 8b046330 | 17260 | 1702 | PLB | pages/endTime/endTime.pld |
| 9c1ba413 | 18964 | 2582 | JRRY | pages/mainWindow/mainWindow.js |
| e22684be | 21548 | 3475 | PLB | pages/mainWindow/mainWindow.pld |
| 8905b187 | 25024 | 11210 | JRRY | pages/timing/timing.js |
| 1deb671a | 36236 | 1895 | PLB | pages/timing/timing.pld |
| 0898f9fc | 38132 | 705 | PLB | panels/historicalTimeItem.pld |
| d44b4d29 | 38840 | 281 | PLB | panels/privatetitlepanel.pld |
| 11dcfa45 | 39124 | 406 | JRRY | service/timerService.js |
| cf3d7a4e | 39532 | 4233 | PGF | images/Ellipse_340.png |
| d09be9ab | 43768 | 201 | PGF | images/colon.png |
| c9dabef9 | 43972 | 15146 | PGF | images/controlBtn_bg.png |
| 6602314b | 59120 | 1386 | PGF | images/custom.png |
| df29d7e3 | 60508 | 603 | PGF | images/remeasure.png |
| 839e4d93 | 61112 | 92200 | PGF | images/sure_butn.png |
| 7b50d2ed | 153312 | 40959 | PGF | images/sure_butn_gray.png |
| 429d1621 | 194272 | 1240 | PGF | images/timelist.png |
| d7b45021 | 195512 | 1032 | PGF | images/timelist_bg.png |
| 0b36fa31 | 196544 | 731 | PGF | images/timer1_button.png |
| d03659d4 | 197276 | 1187 | PGF | images/timer1_ico.png |
| 19cd817a | 198464 | 407 | PGF | ? (33 chars) |
| c693d11a | 198872 | 312 | PGF | images/timer2_butn_start.png |
| 36935a9c | 199184 | 254 | PGF | images/timer2_butn_stop.png |
| 18261982 | 199440 | 962 | PGF | images/timer_l.png |
| 5a11aa4b | 200404 | 603 | PGF | images/timercancel-gray.png |
| d72a8583 | 201008 | 407 | PGF | images/timercancel.png |
| 1edb3a77 | 201416 | 6359 | PGF | images/timercancel_bg.png |
| a4796677 | 207776 | 298 | PGF | images/yes.png |
| bdd37ee0 | 208076 | 386 | XML | values/fonts.xml (+ en-US @208800, th-TH @209580) |
| be465ce2 | 208464 | 333 | strings | values/strings.bin (+ en-US @209188 392 B, th-TH @209968 644 B) |

### launcher (summary)

645 entries per locale: 504 PGF, 77 PLB, 59 JRRY, 1 PNG, app.json, values/fonts.xml, values/strings.bin and 1
other (font). Known: 372, by top-level dir: `images/` 107, `pages/` 72, `imagesdrainage/` 46, `panels/` 41,
`imagescharge/` 40, `modules/` 18, `imageslist/` 17, `imagessecondcut/` 11, `imageswidgeticon/` 9,
`imagesnotify/` 5, plus `app.js`, `app.json`, `values/*`, `fonts/…`. Full list: `prc_tool.py list
.../launcher/app.prc` or the `KNOWN_NAMES` block in `scripts/prc_tool.py:69`.

### customPanels.prc (summary)

`app.js`, `app.json`, `panels/{mulTextItem,multiValItem,scrollBarRight,switchItem,titleItem,titlePanel}.pld`,
`card_bg_images/{bg,bule,green,orange,red,steel_blue}.png` (130-177 KB PGF each), `images/{kuang_common,
shezhi_lanya_off,shezhi_lanya_on,shezhi_lanya_slider}.png`, and `values/strings.bin`, shared by all locales;
there is no fonts.xml. It is referenced by the launcher as `internal://widgets#panels/customPanels.prc`.

## 11. Building a new container

```python
from prc_tool import build_prc, build_strings, bkdr131
prc = build_prc(
    {"app.js": snap_app, "app.json": manifest_bytes,
     "pages/mainWindow/mainWindow.js": snap_page, "pages/mainWindow/mainWindow.pld": plb,
     "images/icon.png": pgf_or_png,
     "values/strings.bin": build_strings({"app_name": "Claude Usage"})},
    locales=("default", "en-US", "th-TH"),
    per_locale={"en-US": {"values/strings.bin": build_strings({"app_name": "Claude Usage"})}})
```

Signature: `build_prc(files: dict[str, bytes], locales=("default","en-US","th-TH"),
per_locale: dict[str, dict[str, bytes]] | None = None) -> bytes` (`scripts/prc_tool.py:951`). It applies the
rules of sections 2-5 exactly. `prc_tool.py build OUT.prc DIR` does the same from a directory, with `@<locale>/`
subdirectories as overrides. [I] Mirror the firmware apps for maximum fidelity: compiled `JRRY` JS, `.pld` layouts,
`values/fonts.xml` + `values/strings.bin` in all three locales. [?] Which of these the loader strictly requires
(e.g. whether a missing `values/strings.bin` is fatal) is untested on the device.

## 12. Open questions

- [?] The real spelling of the pool names (`res/…`, `values-en-US`) is only confirmed by length.
- [?] The re-sort question for single-file locale overrides (section 5).
- [?] PGF: section 7.1 has the container. It is still open whether fmt 4 and fmt 6 differ in anything besides
  palette alpha, and whether the firmware draws a PGF we built. PLB: see `docs/watch-app-api.md` section 5 and
  `scripts/pld_tool.py`.
- [?] 4 Calculator, 1 Timer, 6 panels and 76 launcher names are still unknown. They are all images except 2
  launcher JS files.
