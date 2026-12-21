# Seeing the watch screen from the laptop (research, 2026-12-21)

Question: can the laptop get a real screenshot of the watch, or at least read what is on screen (which app or page, which
texts), over the existing BLE uRPC link, so the owner does not have to photograph the watch?

Short answer: **no screenshot route has been confirmed yet.** Nothing on the phone side asks for a screenshot.
The JS SDK has no way to save the screen to a file, and no uRPC service for one is known. Two routes should give a
**text answer to "what is on screen"**, and one probe could turn up a real screenshot command. All of it is offline
research. Nothing below was run against the watch.

Tags: [C] confirmed from a file, [I] inferred, [?] unknown until probed.

## Evidence

### E1. uRPC services: no screen service is named anywhere on the phone side
- The NoiseFit Python stack (`com.noisefit.apk` `assets/python/{mcf,urpc,wearable}`, 108 `.py`) calls or serves these
  names, collected with grep over every `exec_svc` / `exec_ffi_func` / `Service(...)` [C]:
  `_dev_info _echo _link_up _link_up2 _lost _null _ping access app_launch app_ping calc_file_crc32 calc_file_sha1 cin
  close connect dec_* device_info directory_info distribute_id exception_cleanup fal_* heartbeat is_dir lsdir_r
  lsdir_svc lseek mkdir_r msg_recv msg_recv_ubjson msh_exec open read_by_offset remove rename statdir statfs
  svc_contacts_* svc_dcm_get/set svc_dial_* svc_env_get svc_notification_push svc_ota_* svc_profiling_control
  svc_set_dial_order_info svc_settings_get/set svc_systemstorage_get/set svc_user_app_installed_info time_sync(_svc)
  tsdb_query(_count) udbd_log_export_start/finish udbd_log_register/unregister urpc_shell_start/end
  urpc_shell_input_test user_app_install/uninstall write_by_offset`; watch→phone: `cout putlog msg_send(_ubjson)
  exec_py_patch heartbeat udbd_socket* udbd_http_*` and a few more.
- **None of them mentions screen, capture, snapshot, lcd, framebuffer or foreground.** uRPC has no service
  enumeration call (`dfuture_client.py` `caps` note, line ~1417), so firmware-only services can only be found by
  guessing names.
- Java / native side of the APK: see "APK code scan" below.

### E2. Remote shell over uRPC exists, with output returned [C code]
`assets/python/urpc/services/shell.py`:
- `urpc_shell_start` (svc, empty input, need_rsp): redirects the watch console to the phone.
- `cin` (svc, raw bytes such as `b"help\n"`): types into the watch's msh.
- the watch sends console output back as watch→phone REQ **`cout`** (raw text; the phone's handler echoes it back).
- `urpc_shell_end` (svc) restores the console. `shell_test()` in the same file does exactly `start; "ps\n"; sleep 1; end`.
- ffi `msh_exec(cmd\0, U32 len)` (need_ack only) runs one command, but its output goes to the console, so you
  only see it while a shell session is open.

That is RT-Thread's FinSH/msh. Its `help` lists every command built into the firmware. **This is the only
place a firmware screenshot command would show up** (RT-Thread and PersimWear boards often have GUI or LCD
debug commands). `dfuture_client.py` cannot do this today: it answers every watch REQ (including `cout`) with an
empty reply and keeps the body only in `sess.unsolicited` (`on_bytes`, lines ~570-587). The `call` command runs one
service per session and disconnects straight away. So this needs a small new `shell` subcommand (start, cin, collect
`cout` for N s, end, in one session, echoing each `cout` body as its reply, as `shell.py` does).

### E3. Live log stream and log export [C code]
- ffi `udbd_log_register(U8 dst_did)` makes the watch stream its log to the phone as `putlog` REQs (raw text).
  ffi `udbd_log_unregister` stops it (`urpc/services/log.py`).
- svc `udbd_log_export_start {"format":<need_clean>}` → `{"result","output":"/download/logs/<t>.zip","time"}`,
  then pull the zip, then `udbd_log_export_finish` (`wearable/log.py:72-294`). On the watch: `/download/logs/`,
  `log_20*.zip`, and a top-level `/logs` directory (`ls /` in PROGRESS 2026-10-31) [C].
- What the logs would contain: the launcher and the system apps log their UI state through `console.log/dir`. The
  launcher's `modules/notification.js` literals include `"current_id   = "`, `"current_page = "`,
  `"screen_mode      = "`, `"screen_status    = "`, `"aodscreen_status = "`. `app.js` logs
  `"[launcher][appjs][custombushandler]:"`, `"[launcher][widgetShowMgme][card1CurrentIndex]"` and similar [C literals].
  Whether JS `console.*` reaches the RT-Thread log or ulog sink that `putlog` / the zip export carry is [?].
- App-log verbosity is switched by SystemStorage **`qcLogRank`**. `system/lib/js/qcConsoleLog.js` returns without
  logging when `systemStorage.getItem('qcLogRank') == 0` [C disasm]. `qcCustomLog.js` also has `app_logflag`,
  `open_qcLog`, `openAllApplogs`, and a per-app list (Launcher, Settings, Sport, ... DevelopersMode) [C literals].

### E4. JS can ask "which app and page is in front" [C bytecode, I scope]
The launcher's side-button handler (`launcher/app.js` func@0x3648, `custombushandler` path) runs while *other*
apps are in front. It calls:
`pm.getPageName()` → compared with `'languageSettiing'` (a Settings page) and `'startPage'` (a Sport page);
`app.getAppId()` → compared with `'com.realthread.Settings'`, `'com.realthread.Sport'`, `'com.realthread.FlappyBird'`,
and `.slice(15)` (strips `com.realthread.`); `pm.floatPageName()` → scanned for `'lockscreenpage'`,
`'powersavefloatpage'`, `'sosflaotpage'` (func@0x3ed0). So `app.getAppId()` / `pm.getPageName()` /
`pm.floatPageName()` return the **foreground** app, page and pop-up, not just the caller's own [I, strong]. The SDK also
has `pm.getPagesName()`, `pm.getPages()`, `pm.getPageObject()`, `pm.floatPageCount()`, `pm.floatPageObject()`
(docs/sdk-modules.md §pm) and `require('system.screen').getStatusSync()` / `getAodStatusSync()` [C literals].
Whether a third-party **service** context (our `com.claude.usage/service/usageService.js`) has `pm`/`app` as globals,
and whether `pm.getPageObject().data` of another app can be read (texts set by `setData`), is [?].

### E5. No JS API saves pixels to a file [C, negative]
I dumped the literal tables of all 32 `/system/lib/js` snapshots, 59 launcher snapshots, customPanels, Timer
and Calculator. `snapshot` appears only as a **widget render-cache flag** set through `setData`:
`setData({Drawer1:{snapshot:false, snapshotFormat:0, panelTransparent:false}})` (launcher mainWindow func@0xf30),
`setData({<panel>:{snapshot:false}})` in `followTouch.js` around panel animations, and `widgetSnapshot(idx)` / `snapshotIndex`
(mainWindow func@0x3380), which toggles `snapshot`/`scale` on widget cards for the zoom animation. `getScreenshotId`
in followTouch returns a panel id, not an image. Canvas (`pm.createCanvasContext`, Timer `drawCanvas`) is draw-only.
No `toDataURL` / `getImageData` / `toTempFilePath` / `save` was found. File APIs seen: `readdirSync`, `unlinkSync`,
`copyFileSync`, `accessSync`, `getFileInfoSync`. So an on-watch app can at most draw its own canvas. It cannot read
the screen and cannot encode an image to a file [C as far as the pulled code goes].

### E6. Hidden built-in Developers Mode app [C literal]
`launcher/modules/menuManagement.js` filters `com.realthread.DevelopersMode` (and FactoryTest) out of the app list.
`system.debug.getMonkey()` and sysinfo `monkey.running` exist (the launcher ignores key and emq events while a "monkey"
UI-test is running; `app.js` func@0x18c0) [C]. The DevelopersMode `.prc` has never been pulled. It is the most
likely place for an on-device screenshot or debug toggle [?].

### E7. /dev framebuffer [?, speculative]
RT-Thread exposes devices under `/dev` (devfs) and the file ffis (`open`/`read_by_offset`) go through DFS. If the
display driver is registered with a `read` op, reading `/dev/lcd` (name [?]) could return raw pixels (410x502,
format [?]; the GPU is a GCNano). Most RT-Thread LCD drivers have no `read`, so expect 0 bytes.

## Ranked routes

| # | Route | Gives | Confidence | Probe (once a laptop BLE session is allowed) | Risk of the probe |
|---|---|---|---|---|---|
| 1 | **msh over uRPC: `help`** (E2), then any screenshot/lcd/gui/persim command it lists | a real screenshot if the firmware ships a command for it; otherwise `ps`/`list_device` show which app threads run and what the display device is called | that the shell works: high [C code]; that a screenshot cmd exists: low-medium [?] | new `dfuture_client.py shell <MAC> --ble --i-understand "help"` = `urpc_shell_start` → `cin "help\n"` → collect `cout` 3 s → `urpc_shell_end`. Then the same with `list_device`, `ps`, `version`. Only run commands the `help` text says are read-only | **medium.** A full root console: a typo could run `reboot`/`rm`/`mkfs` (only send whitelisted words). If the link drops before `urpc_shell_end`, the console may stay redirected until the owner restarts the watch. Must answer every `cout` (echo), or the watch's console writer may stall. |
| 2 | **Foreground query from our own app** (E4): add intent e.g. 30099 to `com.claude.usage`'s service/app; reply `{app: app.getAppId(), page: pm.getPageName(), pages: pm.getPagesName(), float: pm.floatPageName(), floats: pm.floatPageCount(), screen: system.screen.getStatusSync(), aod: ...getAodStatusSync(), dial: systemStorage 'dial_name_current' / dcm 'sys.dial_index'}` + try `JSON.stringify(pm.getPageObject().data)` for texts | app id + page name + pop-up + screen on/off, maybe the page's `setData` texts | medium-high for the app/page name [I from launcher bytecode]; low for texts [?] | `dfuture_client.py --ble send <MAC> com.claude.usage 30099 '{}' --i-understand` (existing `send`, waits for the taskId reply) | **low.** It is our own app, but it needs a rebuild and reinstall, and **a JerryScript compiler, which this laptop lacks** (cloud routine or Mac). A wrong call throws inside our app only (wrap it in try). |
| 3 | **Log stream / export** (E3), optionally after `svc_systemstorage_set {"qcLogRank":1}` | timeline of page changes, popups, notifications as the system apps log them | medium [?] (depends on console → ulog wiring) | read-only first: `ls /logs`, `ls /download/logs`, `pull` any text files. Then a new `logcat` subcommand: ffi `udbd_log_register(U8 PHONE_DID)` → print `putlog` bodies N s → `udbd_log_unregister`. Then `udbd_log_export_start {"format":false}` → pull zip → `_finish` | **low** for ls/pull/logcat. `qcLogRank` is one SystemStorage write (revert to 0). Log export writes a zip under `/download/logs` (delete after). |
| 4 | **Pull and read the Developers Mode app** (E6) | tells whether an on-device screenshot or debug feature exists | low-medium [?] | `ls /system/apps/com.realthread.DevelopersMode` then `pull .../app.prc` (read-only), unpack offline with `prc_tool.py unpack` + `snap_disasm.py` | **none** (read-only). Launching it (`app_launch prc:///system/apps/com.realthread.DevelopersMode/app.prc`) is a separate step for the owner to OK. |
| 5 | **Guess-probe firmware services** | a screenshot service, if one exists under a guessable name | low | `call <name>` with empty input for names like `svc_screenshot`, `screenshot`, `svc_screen_capture`, `udbd_screencap`, `svc_lcd_dump`, `svc_page_info`, `svc_app_get_current`; and ffi probes through `ffi` with no args. An empty RSP means "not found" (`exec_svc`, line ~653) | **low-medium.** Missing names are harmless. If a guessed name exists, it runs with an empty input (could crash a handler that expects args; restart fixes it). |
| 6 | **Read `/dev/<lcd>`** (E7) | raw framebuffer | low [?] | `ls /dev` (read-only); if an lcd/fb node is listed: `stat`, then a one-block `open`(RDONLY)/`read_by_offset`/`close` via a small client addition (do not use `pull`, which reads the whole file) | **medium.** Opening and closing the display device from DFS changes its open count. If the driver's `close` runs, the screen could blank until a restart. Do this only after route 1 shows the device name and flags. |
| 7 | **Offline "virtual screenshot"** | a rendered picture of a known app page or face, from its `.pld` layout + PGF images (`pld_tool.py`, `face_build.py`, `make_faces.py` already render face mock-ups) combined with route 2's app/page answer | high for our own apps and faces, partial for system pages (dynamic texts unknown) | none on the watch | none |

Recommended order for the first session (all low risk first): 4 (pull DevelopersMode) → 3 read-only (`ls /logs`,
`ls /download/logs`) → 1 (`help` only) → decide. Route 2 is the dependable "what is on screen" answer, but it waits on a
JerryScript compiler (cloud or Mac).

## Exact commands (for when the owner allows a laptop session)

Pair first (`python scripts/ble_pair.py pair`, iPhone Bluetooth off), unpair after (`ble_pair.py unpair`). From bash,
set `MSYS_NO_PATHCONV=1`.

```
# read-only
python scripts/dfuture_client.py --ble ls AA:BB:CC:DD:EE:FF /logs
python scripts/dfuture_client.py --ble ls AA:BB:CC:DD:EE:FF /download/logs
python scripts/dfuture_client.py --ble ls AA:BB:CC:DD:EE:FF /dev
python scripts/dfuture_client.py --ble ls AA:BB:CC:DD:EE:FF /system/apps/com.realthread.DevelopersMode
python scripts/dfuture_client.py --ble pull AA:BB:CC:DD:EE:FF /system/apps/com.realthread.DevelopersMode/app.prc dev.prc
python scripts/dfuture_client.py --ble pull AA:BB:CC:DD:EE:FF /system/apps/com.realthread.DevelopersMode/app.json dev.json
# service guess (call is gated; each name is one session)
python scripts/dfuture_client.py --ble call AA:BB:CC:DD:EE:FF svc_screenshot --i-understand
# needs new client code (not written): shell / logcat subcommands, see E2/E3
```

## APK code scan

(Java / native results: see the section appended below.)
