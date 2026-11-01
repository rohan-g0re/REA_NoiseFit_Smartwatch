# Install container for `user_app_install(path, flags)` — what the watch accepts

Cloud run 10, subagent H. Owner's own Noise ColorFit Pro 6 Max (DFUTURE / RT-Thread PersimWear 1.7.0, fw 1.3.2).
Interoperability work on owned hardware; nothing here was run against a watch.

**Live result (2026-10-31 ~23:45 UTC): rank 1 confirmed.** A bare CR `app.prc` built by `scripts/app_build.py`,
pushed to `/download/<id>.prc`, returned `user_app_install -> 0` for `com.claude.hello` and `com.claude.usage`.
`/user/apps/<id>/{app.json, app.prc, <icon>}` appeared, and the app ran [C live, `PROGRESS.md` "Live install
2026-10-31"]. The working launch URI is `prc:///user/apps/<id>/app.prc` (ret 1). The bare id and
`internal://user.apps#<id>/app.prc` both returned 0 [C live].

**Tags.** **[C]** confirmed from bytes / disassembled code (file@offset or file:line given). **[I]** inferred.
**[?]** open. `wd:` = `watch-dump` worktree (`/home/user/wd/watch-dump`, branch `watch-dump`). `L:` = launcher
`app.prc` unpacked (`SCRATCH/unpacked/launcher/default/<name>`, names with `/` written as `__`). `SCRATCH` = the run-10
scratchpad; evidence files are in `SCRATCH/H/`.

**Live trigger (2026-10-31 23:05 UTC).** A ZIP (`PK..`, entries app.json + app.prc + icon) pushed to
`/download/com.claude.hello.zip`, then ffi `user_app_install(path, 0)`, returned **2 = "package not valid"**. The push
worked; `/user/apps` stayed empty (docs/cloud-brief-run10.md:101-113) [C].

---

## 0. Answer

**The install package is the `app.prc` itself.** That is a bare CR v1 container, with the manifest (`app.json`) and
the launcher icon (`images/<icon>`) stored inside it as hashed entries. Nothing wraps it: no ZIP, no outer CR wrapper,
no tar. Push that single file to `/download/…` and call `user_app_install(path, 0)`. The firmware then does the rest.
It validates the CR container, copies the file to a temp dir, extracts `app.json` from it, and deploys `app.json`,
`app.prc` and `<icon>` into `/user/apps/<id>/`.

| Rank | Candidate | Verdict |
|---|---|---|
| **1** | bare CR `app.prc` (same format as `/system/apps/*/app.prc`), staged as `/download/<id>.prc` | **build this first** (evidence §1) |
| 2 | the same bytes under the exact filename the launcher's own dev hook uses: `app.prc` (`/download/app.prc`, or `/download/simulation/apps/app.prc`) | try it if rank 1 returns 2 and the cause is a filename/extension check |
| 3 | an outer CR v1 whose entries are `app.json`, `<icon>` and a nested `app.prc` | unlikely: nothing on the watch nests CR containers, and the installed files are already *inside* the prc |
| ✗ | ZIP / tar / rpk | ZIP was rejected live with ret 2. No tar/rpk/zip handling appears in any launcher string (§1.4) |

---

## 1. Evidence

### 1.1 The launcher installs a bare `app.prc` from `/download` [C]

`L:modules__widgetShowMgmt.js` (JerryScript v17 snapshot) defines `startupInstAppOrDial`. The method name is literal
@18070, and the definition is `SET_LITERAL_PROPERTY <func@12200> 'startupInstAppOrDial'`. Disassembly with
`SCRATCH/H/jdis.py`, saved as `SCRATCH/H/startupInstAppOrDial.dis.txt`, decompiles by hand to:

```js
startupInstAppOrDial: function (x) {
  var that = this,
      dialUri = 'internal://download#simulation/widgets/app.dial',      // lit @21376
      appUri  = 'internal://download#simulation/apps/app.prc';          // lit @21426
  if (fileSysMg.getFileInfoSync({ filePath: appUri }) > 0) {            // fileSysMg = pm.getFileSystemManager()
    var p = '/download/simulation/apps/app.prc';                        // lit @21500
    app.appInstall({ path: p,                                           // lit 'appInstall' @21536
      success: function (res) { appData.hasApp = 1; appData.newInstAppId = res.id;
                                var l = app.listAppInstalled(); /* l[res.id].widgets ... */
                                pm.navigateTo('pages/appList/appList'); },
      fail: function (e) { console.dir(e); }, complete: function () {} });
  }
  if (fileSysMg.getFileInfoSync({ filePath: dialUri }) > 0) {
    var d = '/download/simulation/widgets/app.dial';                    // lit @21548
    var info = dial.parse(dialUri), id = null;
    if (Object.prototype.toString.call(info) === '[object Object]' && info.hasOwnProperty('id')) {
      id = info.id; dial.userUninstall(id); }
    dial.userInstall(d);
  }
}
```

So the firmware's own app-install API (`app.appInstall`) takes a **path to a `.prc` file in `/download`** and
returns the new app's `id` [C]. Nothing in the launcher unpacks, unzips or wraps that file first [C]. The method name
and the `simulation/` path mark this as a developer/simulator hook. No other launcher snapshot references
`startupInstAppOrDial`; the literal appears once in all of `SCRATCH/H/lits_launcher.txt` (7856 literals) [C]. Whether
something native calls it is [?].

The ffi `user_app_install` and the JS `app.appInstall` are almost certainly the same native PersimWear installer
[I]. Both take one path to a file under `/download`. The ffi's error table (§1.3) describes exactly the steps that
installing a `.prc` needs.

### 1.2 The installed files are derived from the prc's own entries [C]

| Installed file (`wd:system/apps/<app>/…`) | Source inside that app's `app.prc` | Check |
|---|---|---|
| `com.realthread.Calculator/calculator_l.png` (4544 B, starts `PGF\0`) | entry hash `0x67f5ae01` = BKDR131(`images/calculator_l.png`) @41948, size 4544 | **byte-identical** (`prc[41948:41948+4544] == file`) [C] |
| `Calculator/app.json` (368 B) | entry `app.json` `0x8b5c306d` @788 (313 B, 2-space source formatting) | file == `json.dumps(json.loads(entry), indent=4)` exactly [C] |
| `Timer/app.json` (409 B) | entry `app.json` @2112 (338 B) | same exact re-serialization [C] |
| `launcher/app.json` (254 B) | entry `app.json` @28772 (255 B, hand-aligned `"id"     :`) | same exact re-serialization [C] |
| `Timer/timer_l.png` (on watch: dir = app.json+app.prc+`<name>_l.png`, docs/cloud-brief-run9.md:24; not pulled) | entry `images/timer_l.png` `0x18261982` @198872.. present | icon present in prc [C]; byte-equality [?] (file not pulled) |
| `launcher` icon `app.png` | entry `images/app.png` `0x4dc0e51d` present | [C] present |

Two conclusions follow from this table:

- The on-disk `app.json` has been **parsed and re-printed** with a 4-space JSON printer. That matches ret 7 "package
  extract json failed" [I strong].
- The on-disk icon is `images/<app.json "icon">` copied out of the prc unchanged. That matches ret 9 "app resource
  file deployment failed" [I strong].

In every case, then, the installed directory can be rebuilt from the prc alone. A package therefore needs only the
prc.

### 1.3 The firmware's ret codes describe a single-file `.prc` installer [C table, I reading]

The table is in `scripts/dfuture_client.py:409-426` (copied from NoiseFit `wearable/user_app.py:38-55`). The steps,
read as a pipeline:

1. 1 not found
2. **2 not valid**: the container check; this is where the ZIP failed
3. 3 info load
4. 4 temp dir
5. 5 copy
6. 6 copy not valid
7. 7 extract json
8. 8 old-app uninstall
9. 9 resource deploy
10. 10 app info load
11. 11 data-store dir
12. 12 app list update

The ZIP was rejected at step 2, before any extraction. So the first check looks at the container itself: most
likely the `CR\x01\x00` magic, possibly also the file extension [I].

### 1.4 What is *not* there [C]

- No launcher literal names `.zip`, `.bin`, `.app`, `.rpk`, `.pkg` or `.tar`. The grep over all 59 launcher
  snapshots' literal tables is in `SCRATCH/H/lits_launcher.txt`. The only package-like literals are `/app.prc`,
  `app.prc` URIs, `.dial`, `/download/simulation/apps/app.prc` and `/download/simulation/widgets/app.dial`.
- No `/system/lib/js/*.js` SDK module mentions install, download, `.prc` or `.dial` (`SCRATCH/H/lits_lib_*.txt`).
  Installation is native, reached from JS only through the global `app` object (`app.appInstall`,
  `app.listAppInstalled`, `app.getInfo`, `app.launch`).
- The NoiseFit APK contains zero `.prc` bytes (docs/app-package.md:§4). The phone app just forwards a file it
  downloaded; the run-9 "ZIP" belief came from unrelated `ZipHandler`/OTA code.

### 1.5 How the launcher consumes an installed app [C]

- **List entry fields.** `app.listAppInstalled()` returns entries keyed by id with fields `id`, `name`, `icon` and
  `internalUri`. The menu builds:
  - icon = `internalUri + '/' + icon`
  - label = `pm.getResString(name, internalUri + '/app.prc')`

  Source: `L:modules__listMenu.js`, ops 50-98, in `SCRATCH/H/listMenu_installedAppList.dis.txt`. So `<icon>` must
  sit next to `app.prc` in the app dir, which the installer handles (§1.2). `name` is a string-resource key looked up
  in the prc's string table. The system apps use `"app_name"`. A plain literal name probably falls back to itself
  [I].
- **Launching a user app.** The launcher calls `app.launch({scheme:'prc', authority:'/user/apps/<id>'})`
  (`L:modules__shortcutBar.js` func@3888-3984, `/user/apps/com.realthread.Youandme`,
  `SCRATCH/H/shortcutBar_Youandme.dis.txt`). This confirms the install target `/user/apps/<id>/`.
- **Install events.** Phone-driven installs and uninstalls are announced to JS on emq hub `system`, channel 7
  (install) and channel 8 (uninstall) (`L:modules__menuManagement.js` func@1056).
- **Dials.** These are single `.dial` files kept whole as `<id>.dial` under `internal://userDials#`
  (= `/user/widgets/dials/`). They are parseable by `dial.parse()` (which returns `{id,…}`) and contain
  `modules/main.js` and `panels/main` (`L:modules__widgetMgmt.js` func@2248; widgetShowMgmt lits @20470/@20488).
  That suggests a `.dial` is also a CR container installed whole [I]. It goes through `svc_dial_install`, not
  `user_app_install`.

---

## 2. Byte layout to build (rank 1 = rank 2 bytes)

Same format as `wd:system/apps/com.realthread.Calculator/app.prc`. The fields below were verified on Calculator,
Timer, launcher and customPanels.prc with `SCRATCH/H` scripts. The authoritative spec and packer are
`docs/prc-format.md` and `scripts/prc_tool.py`, owned by agent A.

```
0x00  "CR" 01 00                       magic, CR v1
0x04  u32 nloc                         3 in every pulled prc (default, en-US, th-TH); 1 (default) is probably enough [?]
0x08  nloc x 20 B  [u32 BKDR131(locale)][u32 table_off][u32 table_size = 8+16*n][8 B locale name, NUL-padded]
      (order default, en-US, th-TH; NOT sorted by hash)
0x08+20*nloc  (=68 for 3 locales)  body: blobs back to back, each start 4-aligned, gaps zero-filled (0..3 bytes)
      ... then locale-specific override blobs (in pulled apps only two hashes differ per locale:
          0xbdd37ee0 (XML fonts description) and 0xbe465ce2 (string table)) ...
table_off(locale k): "CR" 02 00, u32 n, n x 16 B [u32 nameHash][u32 abs_off][u32 size][u32 field4]
      entries SORTED ASCENDING by nameHash (true in all 12 tables) -> firmware likely binary-searches: keep sorted
```

The fields:

- **nameHash** is `h=0; for c in utf8(path): h=(h*131+c)&0xffffffff`, with no trailing NUL.
- **field4** is a "virtual name-pool offset". It starts at `table_size` (0x208 = 520 = Calculator's table size; this
  holds for all four files). In body order it then advances by `len(stored_name)+1`. That rule is exact for every
  named non-image entry in Calculator: `app.js` adds 7, `app.json` adds 9, `modules/calcOperation.js` adds 25, and
  so on. Image entries advance by `len(name)+5`, which suggests the stored name carries a 4-character suffix, for
  example a `.pgf` appended [I]. The pool itself is not present in the file. Whether the firmware ever reads field4 is
  [?]. Agent A's packer should reproduce the rule anyway.

### Minimum entries for an installable app [I, from §1.2/§1.5]

| Path (hashed) | Content | Why |
|---|---|---|
| `app.json` (0x8b5c306d) | UTF-8 JSON: `{"id":"com.claude.hello","name":"…","author":…,"vendor":…,"version":"v1.0.0","tag":[…],"apiLevel":{"min":"2","target":"2"},"icon":"hello_l.png"}` | ret 7 extracts it; the id becomes the dir `/user/apps/<id>` |
| `images/<icon>`, e.g. `images/hello_l.png` | image blob: PGF like the system icons, or PNG (the system prcs also hold raw PNG entries, e.g. Calculator `0x29ad05c1`, launcher 227 PNG) | ret 9 deploys it to `/user/apps/<id>/<icon>` |
| `app.js` (0x0a2e9022) | JerryScript v17 snapshot, flags 0x100 | entry point, like every system app |
| `pages/<p>/<p>.js` (+ its layout blob) | snapshot(s) | the pages that `app.js` / `Page()` reference |
| `0xbe465ce2` string table (optional) | `u32 count; count x [u32 keyHash][u32 off][u32 len]; strings` | lets `"name":"app_name"` resolve; or use a literal name |

Put the identical default table in all three locale slots, as the system apps do, unless agent A shows that one
locale is enough.

---

## 3. Install commands for the owner (BLE; the watch is `AA:BB:CC:DD:EE:FF`)

The `install` command stages to `/download/<basename>` and calls `user_app_install(path, U32 launch)`
(`scripts/dfuture_client.py:826-869`). It needs `--i-understand`. If the file does not start with the CR v1 magic
`43 52 01 00` it prints a warning and continues (`:1702`); a ZIP therefore still goes through, and the watch answers 2. Install **without** `--launch` first (flag 0, as in the live
probe), so an install failure and a launch failure cannot be confused.

```
# Rank 1: bare CR app.prc, named after the app id
python scripts/dfuture_client.py --ble install AA:BB:CC:DD:EE:FF samples/hello_js/out/com.claude.hello.prc --i-understand
#   -> push /download/com.claude.hello.prc ; user_app_install("/download/com.claude.hello.prc\0", 0)
#   expect 0, then svc_user_app_installed_info lists com.claude.hello; verify with
python scripts/dfuture_client.py --ble ls AA:BB:CC:DD:EE:FF /user/apps/com.claude.hello      # app.json, app.prc, hello_l.png

# Rank 2a: same bytes, the launcher's own filename (in case the firmware keys on "app.prc")
cp samples/hello_js/out/com.claude.hello.prc /tmp/app.prc
python scripts/dfuture_client.py --ble install AA:BB:CC:DD:EE:FF /tmp/app.prc --i-understand
#   -> /download/app.prc

# Rank 2b: the exact launcher dev path /download/simulation/apps/app.prc. `install` cannot stage outside
# /download/<basename>, so either add an `install --remote PATH` option (scripts are not owned by H) or:
python scripts/dfuture_client.py --ble push AA:BB:CC:DD:EE:FF samples/hello_js/out/com.claude.hello.prc /download/simulation/apps/app.prc --i-understand
#   ... then call user_app_install("/download/simulation/apps/app.prc", 0) via Session.app_install (needs that option).

# Then launch (app_launch ret 1 = success). Live-confirmed URI form: prc:///user/apps/<id>/app.prc [C];
# the bare id and internal://user.apps#<id>/app.prc return 0
python scripts/dfuture_client.py --ble launch AA:BB:CC:DD:EE:FF prc:///user/apps/com.claude.hello/app.prc --i-understand
```

How to read the return code:

| Code | Meaning | Next step |
|---|---|---|
| 2 again on rank 1 and rank 2a | the CR body was rejected | compare the package byte-for-byte against a re-pack of Calculator via `prc_tool pack(unpack())`, then try Calculator's own `app.prc` renamed, which has an existing id and should give 8 or 0 |
| 3 | the CR tables are unreadable | check that table_off and table_size point inside the file and the entries are sorted |
| 7 | `app.json` is missing or invalid at hash 0x8b5c306d | fix `app.json` |
| 9 | `images/<icon>` is missing | add the icon entry |

---

## 4. Open items

- [?] Whether the first check (ret 2) also looks at the extension, and whether one locale is enough.
- [?] Whether field4 is read.
- [?] The `app_launch` URI string form.
- [?] The name-key hash of the string table: `0x6a3d743c` maps to "Calculator", which is not BKDR131(`app_name`) =
  0xe80094a9.

Evidence and tools in `SCRATCH/H/`:

- `jdis.py`: a JerryScript v17 snapshot disassembler, built from the vendored `byte-code.h` opcode table
  `gen/optab.py`.
- `lits.py`: dumps snapshot literal tables.
- `dis/*.txt`: every launcher snapshot, disassembled.
- `startupInstAppOrDial.dis.txt`, `listMenu_installedAppList.dis.txt`, `shortcutBar_Youandme.dis.txt`,
  `dialOnEvent.dis.txt`: the excerpts cited above.
