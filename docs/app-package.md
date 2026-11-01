# Homebrew app package — `app.json` / `app.prc` / install container

How a third-party app is packaged and installed on the owner's Noise ColorFit Pro 6 Max (DFUTURE / RT-Thread
PersimWear), so a custom `com.claude.*` Python app can live permanently in `/user/apps`. Interoperability work on
owned hardware.

**Tags.** **[C]** confirmed in code / by running shipped code. **[I]** inferred. **[?]** unknown.
**Ref prefixes.** `py:` = watch-side Python shipped in NoiseFit 5.4.8 (`assets/python/…`). `so:` = native lib.
`j:` = jadx/dex facts. `cli:` = `scripts/dfuture_client.py`. `proto:` = `docs/dfuture-protocol.md`.
This is the **dfuture/uRPC (SPP/BLE-0x0800)** stack, not the Creek BLE `.bin` path — `docs/applets.md` /
`docs/dial-format.md` describe Creek and do not apply here except as cross-reference.

---

## 0. TL;DR (the honest state of knowledge)

> **Superseded by live results (2026-10-31/11-01).** The three open rows below are answered. Install package = the
> **bare CR v1 `app.prc`** (format: `docs/prc-format.md`; why: `docs/install-container.md`). A ZIP was rejected
> live with ret 2; `scripts/app_build.py` output installed with ret 0, and the app rendered [C live, `PROGRESS.md`
> "Live install 2026-10-31"]. Launch URI = `prc:///user/apps/<id>/app.prc` (ret 1); the bare id and `internal://`
> forms return 0 [C live]. `app.json` schema: pulled from Calculator/Timer and checked by `app_build.py` [C]. The
> table is kept below as the run-9 record.

| Question | Answer | Tag |
|---|---|---|
| On-watch, what is an installed app? | a **directory** holding exactly `app.json` + `app.prc` + `<name>_l.png` (live ground truth; each `/system/apps/*` and `/user/apps/*` dir) | [C] live |
| What is pushed to install? | **one file** (an archive) to a staging path (e.g. `/download/…`), then ffi `user_app_install(path, launch)`. The watch copies it to a temp dir, **extracts a JSON manifest**, deploys resources into the app dir, then the pushed file is deleted | [C] call chain; [I] "archive" |
| Install archive container format? | **not in the APK** — parsed by watch firmware. Strongest evidence = **ZIP** (NoiseFit ships `ZipHandler`/`unzipFile`; PersimWear uses zip paths; OTA uses zip). Confirm by capturing a real install or pulling firmware | [I] |
| `app.prc` byte format? | **not in the APK** (`.prc` occurs in zero bytes). Firmware-side; the runtime is embedded CPython 3.11.5, so it plausibly bundles the app's Python + LVGL resources. Confirm by **pulling a built-in `app.prc`** | [?] |
| `app.json` manifest schema (for a `.prc` app)? | **not in the APK** (the only `app.json` shipped is the dial/watch-face editor template, not an applet manifest). Confirm by **pulling a built-in `app.json`** | [?] |

The decisive move for B is therefore the **`pull` command** (§3): fetch a real built-in app's three files off the
watch to get the true schemas, then finalise `app_build.py`. The packer and sample shipped here (§4) build the
best-current-hypothesis package and are explicitly marked to be validated against a pulled app first.

---

## 1. Install call chain (phone side) [C]

`service_user_app_install(input)` — py:`wearable/user_app.py:96-124`:
1. reads `input['local_path']`, `input['remote_path']`, `input['launch']` (set by the Java caller, not hard-coded).
2. `push(local_path, remote_path, False, continue_write=True, cb)` (py:`user_app.py:122`) — stages **one file** to the
   watch (the staging mechanics are §2).
3. on push success → `__app_install__` (py:`user_app.py:58-93`): builds `app_id = Arg(U8|ARRAY, remote_path+'\0')`,
   `launch = Arg(U32, int(is_launch))`, then
   `rpc.exec_ffi_func(1, "user_app_install", [app_id, launch], need_rsp=True, timeout=30)` (py:`user_app.py:67-68`).
4. on `result == 0` → `remove(remote_path)` (py:`user_app.py:77`) — **the pushed archive is deleted after install.**

Developer-tool variant: `AppSvc.app_install(install_path)` — py:`urpc/services/app.py:27-36` — same ffi, `launch=Arg(U8,1)`, timeout 60. `app_launch(uri)` — py:`urpc/services/app.py:38-40` and py:`user_app.py:152-163` (**ret 1 = success**).

### `user_app_install` return table (watch-reported) [C] py:`wearable/user_app.py:38-55`
| ret | meaning | ret | meaning |
|---|---|---|---|
| 0 | success | 7 | **package extract json failed** |
| 1 | package not found | 8 | old app uninstall failed |
| 2 | package not valid | 9 | app resource file deployment failed |
| 3 | package info load failed | 10 | app info load failed |
| 4 | **package temp dir make failed** | 11 | app data store dir creation failed |
| 5 | **package copy failed** | 12 | app list update failed |
| 6 | package copy not valid | 101/102/103 | nomem / permission / unknown |

Codes 4–7 ("make temp dir", "copy", "extract json") only make sense if `path` is **one packaged archive** the watch
copies and unpacks; 9–11 ("deploy resource files", "app info load", "data store dir") describe extraction of
`app.json`/`app.prc`/`<name>_l.png` into the app dir. [C for the table text; I for the archive reading]

`user_app_uninstall(U8[] id\0)` py:`user_app.py:127-138`; `svc_user_app_installed_info` (svc, empty body, 3 s → JSON,
keys watch-defined) py:`user_app.py:141-149`.

Java/dex corroboration [C] j:: `com.realthread.persimwear.api.ApplicationManager`, `…common.ApplicationType`,
`…common.ZipHandler`(+`unzipFile`), NoiseFit `PwMsgInstallApp.kt`; zip paths `/data/share/com.realthread.Zip/Zip/superFile.zip`, `/zip/wf.zip`, `/dynamic_app/watchface/installer`. `libpersimwear.so` has **no** app.json/prc/install
strings — the parser is in watch firmware, reached over ffi. [C] so:

---

## 2. Staging push — how the archive reaches `/download/…` [C]

`push()` py:`wearable/files/push.py:77-243` → `FileSvc(rpc, block_size-58)` (py:`push.py:29,81`). For a file it calls
`fs_continue_write` py:`urpc/services/file.py:530-580`:
- if the remote already exists, SHA-1 compare (`calc_file_sha1`) and skip if equal; else resume from `<remote>.cache`
  (align down to `block_size`, SHA-1 of the prefix) or restart.
- `data_write` py:`file.py:405-528`: `open(<remote>.cache, O_RDWR|O_CREAT|O_TRUNC)` → `write_by_offset` loop →
  delete any existing target → **rename `<remote>.cache` → `<remote>`** (60×1 s retry). zlib path (`dec_open`/
  `dec_write_by_offset`/`dec_close`) is used when `udbd.zlib.decompress` and the data compresses ≥2×.
- file chunk = `block_size - 58`.

The staging path is **caller-chosen Java-side** (not hard-coded in Python); the dial analog uses `/download/<id>.dial`,
so `/download/<something>` is the expected convention for the app archive. [I]

---

## 3. File-READ path (`pull`) — recover a real app as ground truth [C]

`pull()` py:`wearable/files/pull.py:264-275` → `FileSvc(rpc, block_size-58)`; `data_read` py:`urpc/services/file.py:135-202`:
1. `is_dir(path\0)` ffi → **0 missing / 1 dir / 2 file** (py:`file.py`/`path.py:178`).
2. file → `open(path\0, U32 flags=O_RDONLY=0)` → signed fd (py:`file.py:87-108,29`).
3. `lseek(fd, 0, SEEK_END=2)` → size; `lseek(fd, 0, SEEK_SET=0)` (py:`file.py:142-157`).
4. loop `read_by_offset(fd, U32 off, out U8[n]|EDITABLE, U32 n)` with `n = min(remaining, block_size-58)`; ret = bytes
   read; append the edited buffer; advance (py:`file.py:167-173`).
5. `close(fd)` (py:`file.py:232-236`). Empty file → 0-byte result.
6. Integrity (optional): `calc_file_crc32(path\0, out U8[4]|EDITABLE)` (BE, no final xor) py:`wearable/files/utils.py:304-345`; or `calc_file_sha1(path\0, U32 off, U32 len, out U8[20])` (0,0 = whole) py:`file.py:300-330`.
Directory listing: svc `lsdir_svc` raw `path\0` → JSON `{"count":N,"array":[{name:"DIR"|"FIL"},…]}` (py:`path.py:279-341`).

Implemented and selftested as `cli:Session.read_file` / `cli:Session.is_dir`; the EDITABLE-array and `read_by_offset`
wire framing are locked by `cli:selftest` vectors.

### Usage
```
# grab a known-good built-in app (all three files) to learn the real formats:
python scripts/dfuture_client.py --ble pull AA:BB:CC:DD:EE:FF /system/apps/com.realthread.Calculator            # lists the dir
python scripts/dfuture_client.py --ble pull AA:BB:CC:DD:EE:FF /system/apps/com.realthread.Calculator/app.json app.json
python scripts/dfuture_client.py --ble pull AA:BB:CC:DD:EE:FF /system/apps/com.realthread.Calculator/app.prc  app.prc
python scripts/dfuture_client.py --ble pull AA:BB:CC:DD:EE:FF /system/apps/com.realthread.Calculator/Calculator_l.png icon.png
```
The watch stores the three files **unpacked**, so this retrieves the true `app.json` schema and the real `app.prc`
bytes directly — the fastest path to confirming §0's `[?]` rows.

---

## 4. What ships in the APK (exhaustive) and the resulting package model

- `.prc` / `app.prc`: **zero occurrences** in the Python tree, every `classes*.dex`, assets, and `libpersimwear.so`.
  No packer/builder/manifest-schema for `.prc` apps anywhere. [C]
- The only `app.json` in the APK is `assets/video/app/app.json` — the **dial editor template** (`preview_ratio`,
  `background{widget,serial_number}`, `clock_position{…}`, `color{…,pure_color[19 hex]}`), i.e. the dial `AppJsonModel`,
  **not** the applet manifest. [C]
- OTA packages (closest zip analog, phone-side) are plain `.zip` with `config.json`/`filelist.json`, unpacked by
  stdlib `zipfile` (py:`wearable/ota/load.py:17-57`); OTA only, not user apps. [C]
- Embedded runtime is **CPython 3.11.5** (so:`libpython3.11.so`). [C]

### Working model (to validate with §3)
```
install package (one file, pushed to /download/<name>)          [C live: bare CR app.prc, not ZIP]
└── unpacked by firmware into the app directory /user/apps/<id>/
    ├── app.json            manifest: id/name/version/uri/icon/… (exact keys [?]; pull to learn)
    ├── app.prc             the app program/resource container    (format [?]; pull to learn)
    └── <name>_l.png        launcher icon (ETC2/PNG per device image fmt; screen 410x502) [C live layout]
```
Candidate `app.json` keys (to confirm): `id` (`com.claude.hello`), `name`, `version`, `uri` (launch uri for
`app_launch`), `type`, `vendor`, `icon`. [I]

---

## 5. Confirm-only-on-hardware (explicit)

1. Install archive container format/extension → `pull` a built-in app dir and, separately, capture a NoiseFit
   third-party install, or dump firmware. [?]
2. `app.json` key schema → `pull` a built-in `app.json`. [?]
3. `app.prc` byte layout → `pull` a built-in `app.prc` (stored unpacked, so the read path gets it directly). [?]
4. `svc_user_app_installed_info` JSON keys → call it live (empty body, 3 s). [?]

(1)–(3) are now answered (see the note in §0): (1) the bare `app.prc`, (2) and (3) from the pulled
`watch-dump` files (`docs/prc-format.md`). `scripts/app_build.py` output installs (ret 0) [C live]. (4) is still open.
Originally: until (1)–(3) were confirmed, `scripts/app_build.py` output was a **structural best-effort** package, not a
proven-installable one. See that script's header and `samples/claude_app/README.md`.
