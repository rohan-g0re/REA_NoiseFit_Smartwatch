# Exercise theme: a monochrome ("dark mode") look for the exercise app only

Owner's ask (2026-12-21): a dark-mode-like theme, only for the exercise section, that makes it monochrome.

Tags: [C] confirmed from files or live logs, [I] inferred, [?] open.

Tool: `scripts/exercise_mono.py` (offline; it never talks to the watch). The prototype in this document ran on the
pulled Timer and Calculator apps, because **the exercise app has not been pulled yet** (see 1).

## 1. Which app is "the exercise section"

| What | Where | Evidence |
|---|---|---|
| Workout app **`com.realthread.Sport`** | `/system/apps/com.realthread.Sport/` [I: every built-in app sits in `/system/apps/<id>/`; `/user/apps` holds only homebrew apps] | phone enum `SPORT = com.realthread.Sport` (`docs/dfuture-protocol.md` §7.4); intents 10100-10107, 10200-10205 are addressed to it (§7.5) [C] |
| Its background service `service/sportService.js` | inside its `app.prc` | launcher literal `'app://com.realthread.Sport#service/sportService.js'` (launcher `app.js` literal +0x118e, `pages/startUpAnima/startUpAnima.js` +0x040a). The launcher starts it at boot [C literal, I timing] |
| Workout state `sports.status` | system storage | launcher `app.js` +0x16fc, `mainWindow.js` +0x1a5a, `msgpopuppage.js` +0x0b8e, `lockscreenmanager.js` +0x0378. The launcher reads it to change its own behaviour during a workout [C literal, I use] |
| Related, not the workout UI | `com.realthread.ActiveRecord` (activity rings, stand hours), `com.realthread.Heartrate` | `docs/dfuture-dial-format.md`, §7.4 |
| Exercise images owned by the **launcher**, not the Sport app | `launcher/app.prc`: `imageslist/sport_l.png` (app-list icon), `imagessecondcut/Sport0.png`, `Sport1.png` (shortcut cards), `modules/sportReminder.js` | `prc_tool unpack` of the launcher [C] |

**Not known [C absence]:** the Sport app's file list, pages, panels, images and colours. The `watch-dump` branch has
only launcher, Calculator and Timer (`watch-dump/README.md`). Everything below about the Sport app's contents is
by analogy with Timer, which has the same structure: `app.js`, `pages/<p>/<p>.{js,pld}`, `modules/*.js`,
`service/*.js`, `images/*.png` (PGF), `values/strings.bin`, `values/fonts.xml` [C for Timer].

First step of any plan: list and pull it (read-only):

```
python scripts/dfuture_client.py --ble -v ls   AA:BB:CC:DD:EE:FF /system/apps
python scripts/dfuture_client.py --ble -v pull AA:BB:CC:DD:EE:FF /system/apps/com.realthread.Sport          # dir listing
python scripts/dfuture_client.py --ble -v pull AA:BB:CC:DD:EE:FF /system/apps/com.realthread.Sport/app.prc  Sport.prc
python scripts/dfuture_client.py --ble -v pull AA:BB:CC:DD:EE:FF /system/apps/com.realthread.Sport/app.json Sport.json
```
(In Git Bash set `MSYS_NO_PATHCONV=1`. The laptop must be paired first, which evicts the iPhone's bond.)

## 2. Where the colours are, and what "monochrome" takes

Measured on Timer (`exercise_mono.py` report) [C]:

| Place | Timer example | Share of the look | What the tool does |
|---|---|---|---|
| **PGF images** (`images/*.png`, some unnamed `<hash>.bin`) | 19 images. fmt 6 (8-bit index + premultiplied B,G,R,A palette) for most, 2 are fmt 1 (32-bit). Orange gradient buttons, orange ring, icon | most of it | fmt 4/6: recolours only the palette and keeps the pixel indices. fmt 1: recolours every pixel. Re-encodes with the original LZ4 flag |
| **`.pld` colour properties** | 1 non-neutral: `mainWindow.pld` `button1` text colour `#ff3f97e9` (blue). The rest are white, black or the alpha-0 sentinel `#00d4d0c8` | small | maps every colour with alpha > 0, then re-encodes with a new CRC |
| **JS string literals** | `pages/timing/timing.js` `drawCanvas('timerCountDown', that, '#FF6624', 270, ...)`: the canvas progress ring | small but visible (rings, charts) | rewrites the string in place at the same length |
| **JS number literals** | `titleNameColor = 0xffff7800` (4294932480.0) in 4 page scripts | title text | patches literals >= 0xFF000000 in place at the same width. Lower colour-like numbers are only listed (`--js-numbers all` patches them too) |
| Shared `/system/lib/js` modules (`titlePanel`, `promptPage`, `warnPage` ...) | not in the app | title bars, popups | **not changed** (they are in `/system`) |
| Colours built at runtime or small inline ints (< 2^27, e.g. `0x3f97e9`) | none seen in Timer | ? | not detected |

No JerryScript compiler is needed. A v17 snapshot stores literal strings as `u16 len + bytes` with no stored hash,
and numbers as plain float64, so edits at the same size leave every offset intact (`scripts/snap_disasm.py` re-parses
the result). The CR container has no checksum. `prc_tool.pack` recomputes the offsets [C].

Colour map: `gray = 0.5*luma + 0.5*max(r,g,b)` by default (`--mode blend|luma|value`, `--weight`,
`--tint #rrggbb`). Pure luma makes saturated blue or red nearly vanish on black. Pure max turns every accent white,
so heart-rate zones would look the same. Blend keeps both visible and distinct. All three maps are linear, so the
premultiplied palette is mapped exactly. Alpha is never touched.

## 3. Can we change it at all

- **Modify `/system` in place: no.** `dfuture_client.py` refuses `push`/`rm` under `/system` and refuses to
  `uninstall` `com.realthread.*` (client rails, `PROTECTED_PREFIXES` / `PROTECTED_APP_PREFIXES`) [C]. The firmware
  itself refused `svc_dial_uninstall com.QC.bolt08` with **103** (PROGRESS, 2026-12-06) [C]. Whether raw file writes
  under `/system` work is untested [?]. They are not worth testing: the watch has no port, so a broken system app
  or launcher can't be recovered [C devices].
- **Same id as a user app (`com.realthread.Sport` in `/user/apps`): don't.** The installer's code 8, "old app
  uninstall failed" (`docs/app-package.md` §1), shows it first uninstalls any app that already has the id [I].
  For a system app it would either fail or delete the stock copy [?]. A realthread id can live in `/user/apps`:
  the launcher has `'/user/apps/com.realthread.Youandme'` (`shortcutBar.js` +0x0ea2) [C], so ids are not
  namespace-locked.
- **Side by side under a new id: yes. This path is proven.** `com.claude.hello`, `com.claude.usage` and the
  `com.example.*` faces all installed to `/user/*` (`user_app_install -> 0`, launch URI
  `prc:///user/apps/<id>/app.prc`) [C]. Use an id of the **same length** as `com.realthread.Sport` (20 chars),
  e.g. **`com.example.Sport.mono`**. Then the tool can rewrite the app's own id inside JS literals at equal length.
- Behaviour of a copy [I until pulled]:
  - The launcher still starts the **stock** `sportService.js` at boot.
  - Phone messages (GPS linkage 10106/10203, state 10100) still go to `com.realthread.Sport`.
  - A full clone would run a second sport service that competes for the heart-rate sensor (`SportHR` priority 0
    in `sensorControl`) and could record a workout twice.
  - So the default plan is a **skin**: `--keep-service-id` leaves every `...#service/...` literal on the stock id.
    The mono pages then drive the stock service, and records and phone sync stay unchanged.
  - Whether the Sport pages talk to the service through those URIs, or through `subscribeMsg` receiver ids, can
    only be checked after the pull. The tool's `report.json` lists every id, URI and `prc://` / `app://` literal
    for that review.
- **Brick risk:** none from the `/user` path. It writes nothing outside `/user/apps/<new id>` and `/download`, and it
  is undone with `uninstall com.example.Sport.mono` [C mechanism]. Worst realistic case: the mono app throws on
  launch, or a workout started in it misbehaves. Uninstall it.

## 4. "A setting only for exercise": options, ranked

| Rank | Option | Needs | Buildable today? |
|---|---|---|---|
| 1 | **(c) Ship a mono variant app** (`com.example.Sport.mono`, grey icon) beside the stock one. The "toggle" is which app you open; to switch off, uninstall it | the Sport `app.prc` pulled + this tool | **Yes**, once the app is pulled (one laptop session) |
| 2 | **(b) A tiny "Exercise" switcher app**: a page "Theme: Colour / Mono" that saves `systemStorage` key `exercise.theme` and launches `prc:///system/apps/com.realthread.Sport/app.prc` or `prc:///user/apps/com.example.Sport.mono/app.prc` | new JS, so a JerryScript v17 compiler; plus a JS launch API reachable from a user app [?] (the launcher uses `prc://` URIs) | **No.** This laptop has no compiler: `wsl -l` reports no distributions, and there is no gcc/clang/cl and no `jerry-snapshot` binary [C, 2026-12-21]. Build it on the Mac or in a cloud routine (`tools-jerry` branch, `scripts/jerry_build.sh`) |
| 3 | (a) A toggle inside the stock **Settings** app | a modified `com.realthread.Settings` (system app: same-id reinstall risk, see 3), new compiled JS in Settings, **and** code in the Sport app to read the flag | **No**, and not advised: it puts the watch's Settings app at risk for a cosmetic feature |

## 5. Prototype (offline) — dark mode build of the real Sport app (2026-12-21)

```
python -I scripts/exercise_mono.py --selftest                                      # 20 checks
python -I scripts/exercise_mono.py convert SRC.prc OUTDIR [--new-id com.example.Sport.mono] [--keep-service-id]
       [--mode dark|blend|luma|value] [--weight 0.5] [--tint #ffffff] [--js-numbers all|opaque|none] [--no-sheets]
python -I scripts/exercise_mono.py sheet UNPACKED_DIR OUT.png
```
`convert` (default `--mode dark`) unpacks `SRC`, checks the untouched unpack repacks byte-exact, recolours into
`OUTDIR/mono/`, packs `OUTDIR/<id>.prc`, re-parses every PGF, PLD (with CRC check) and snapshot, and writes
`report.json` plus paged `sheet_{before,after,compare}_N.png` (96 thumbnails a page, most colourful first).

Source: `watch-dump/system/apps/com.realthread.Sport/app.prc` (4,420,420 B). Output `com.example.Sport.mono.prc`
5,059,244 B (pure-Python LZ4 compresses worse). 3 locales x 877 entries, same hash list and order as the source.
Changed: 699 PGF (704 counting duplicates across locales), 56 PLD (157 colour props), 32 snapshots (8 colour
strings, 27 colour numbers, 2 background-path swaps), `app.json`. Unchanged: `service/`, xml, strings.

Dark spec (from photos of the stock app) and how the tool maps it:

| Stock | Dark |
|---|---|
| olive-green glow behind every page (comes from the shared `customPanels.prc` image `card_bg_images/dark_olive_green.png`, set by JS `setData` background on 22 pages; `card_bg_images/red.png` on the volume page) | JS path swapped to a name that does not exist → pure black (relies on the firmware drawing nothing for a missing background [I]); `images/BOBackground.png` alpha cleared |
| lime titles/labels `#B5FF00` | `#BDBDBD` |
| icons (any single-hue) | white |
| countdown / progress ring | white, trail dark grey |
| green start pill | `#E6E6E6` filled pill with a black check (chosen over a white outline: reads better through the display lift). On-pill text labels set to black. |
| HR zones red/orange/yellow/green/blue | `#FFFFFF`/`#D0D0D0`/`#A0A0A0`/`#707070`/`#4A4A4A` (light → dark = hard → easy) |
| other saturated text | grey by hue plateau, never below `#707070` |
| wheel picker | selected row white, others `#8C8C8C` |

Tool pieces added for this: a tolerant PLD walker (`pld_walk`, backtracking over unknown widget types, pids 0..6
pinned to their known kinds) so all 95 layouts parse; in-place u32 colour patch plus header CRC32 refresh; image
roles (`icon`, `fg`, `fill`, `pill`, `glow`) chosen from pixel statistics; whole-identifier id rewrite (a plain
substring replace corrupted `SportsRecord`).

Id and URIs (skin mode, `--keep-service-id`): the copy declares no service and ships no `service/` changes; its
pages keep talking to the stock `com.realthread.Sport` service over dcm/emq, so workouts are recorded once. The
`app.json` `service` block is removed (otherwise two services would claim the same work). Own popups are opened as
`internal://user.apps#com.example.Sport.mono/./app.prc` (same length as the system form; relies on the `user.apps`
scheme and `/./` normalisation [I]).

Verified in the simulator (`scripts/watch_sim.py run ... --engine jerry`, steps: list → Weightlifting → start →
countdown → workout page): list, prestart, countdown 3/2/1 and workout page all render with no glow, white ring,
grey zone bar, light pill; the sim flags the swapped background as a missing image, as intended.

Not recoloured (stays in colour): screens the stock service opens itself (phone-started workouts, auto-detect
prompt, EPO prompt, link-drop control), the post-workout summary (separate SportsRecord app), launcher icon and
cards, `/system/lib/js` shared title/popup modules. Small zone-coloured arrows became plain white (icon rule).
The app list shows two entries with the same name (copy shares `app_name`; tag stays `system`).

## 6. Install plan (owner approval needed; nothing below has been run)

One laptop session, because each laptop pairing evicts the iPhone's bond:
1. iPhone Bluetooth off. `python scripts/ble_pair.py pair` (run it from a directory with no local `inspect.py`).
2. (Done: the stock app is already in `watch-dump/system/apps/com.realthread.Sport/`.)
3. Offline build:
   ```
   python -I scripts/exercise_mono.py convert watch-dump/system/apps/com.realthread.Sport/app.prc out/sport_mono --new-id com.example.Sport.mono --keep-service-id
   ```
   Check `report.json`: no `skipped`, and no `id-string-UNPATCHED` / `id-string-REVIEW` entries on a navigation
   path. Look at the sheets. Check `app.json`: if it declares a `service` with `when` other than `manual`, drop
   that entry from the mono copy (skin mode uses the stock service).
4. Install:
   ```
   python scripts/dfuture_client.py --ble -v install AA:BB:CC:DD:EE:FF out/sport_mono/com.example.Sport.mono.prc --launch --i-understand
   ```
   Expect `0`. Then `apps` lists `com.example.Sport.mono`. Install space is 25 MB.
5. Owner checks on the watch: open the mono app, start and stop a short indoor workout, confirm one record (not two)
   in NoiseFit after sync, and that the stock app still works.
6. `python scripts/ble_pair.py unpair`. iPhone Bluetooth on, then re-pair NoiseFit.

Rollback: `python scripts/dfuture_client.py --ble uninstall AA:BB:CC:DD:EE:FF com.example.Sport.mono --i-understand`.
Nothing under `/system` is written at any step.

Risks: the mono app may throw if a page relies on a `system.apps` URI of its own [I]. A workout started from the
mono app may not show the launcher's in-workout state if pages and service disagree [?]. There will be two app-list
entries with the same name: the copy shares `strings.bin` `app_name`. Renaming it is possible with
`prc_tool.build_strings`, but not done. Phone-GPS workouts are only safe in skin mode [I].

## 7. Installed in place (2026-12-21, owner-approved; v2 live since 23:19)

Full backup first: `scripts/watch_backup.py` -> branch `watch-dump`, `watch-dump/full-2026-12-21/` (613 files).
`/system` is its own partition (statfs: 2048 B blocks, 32664 total) and is writable over the normal file service.

| File | Now | Previous kept on the watch |
|---|---|---|
| `/system/apps/com.realthread.Sport/app.prc` | v2 themed build (`scripts/sport_theme.py`), 8,294,144 B, sha1 `6544a643…` | `app.prc.prev` = stock (`df345391…`) |
| `/system/apps/com.realthread.Settings/app.prc` | inline switch v2, systemStorage only (`scripts/settings_toggle.py`, `inline/`), 2,511,640 B, sha1 `53d6943c…` | `app.prc.prev` = inline v1 (`b7210bdf…`, also wrote dcm); `app.prc.stock` = stock (`d0b3512f…`) |

Flag: `sports.darkMode` in systemStorage, 1 = dark (left at 1 after the tests). Both installed with
`scripts/watch_resput.py ... --activate`, read back byte for byte before the switch, then the watch restarted.
Checked after the restart: `app://com.realthread.Sport` launched with the flag at 1, then at 0, then at 1 again; no
JavaScript error in `/logs/system.log` (v1 had logged "Module invalid" x27). The colours were not seen by anyone yet.

What went wrong on the way, and the fix:
* A BLE drop in the middle of a write leaves the filesystem wedged: later /system writes land as 0 bytes, and
  `user_app_install` hangs. Only a watch restart clears it.
* `scripts/watch_resput.py` handles that. It writes REMOTE.part without TRUNC or exception_cleanup, resumes at the
  size the watch reports, and probes /system after every reconnect. If the probe finds the filesystem wedged, it
  restarts the watch itself through `samples/restart_helper` (com.example.restart: its onLaunch calls
  `require('system.power').rebootSync`, installed from /user with launch=1). It ran at ~19 KB/s, against ~1.7 KB/s
  for `watch_sysops.py put/replace`. The helper was uninstalled afterwards; reinstall it with resput when needed.
* App URIs for `app_launch` are `app://<id>` (a bare id or a /system path logs "uri invalid").

Rollback (laptop paired, `MSYS_NO_PATHCONV=1` in Git Bash). A running app holds its file open, so rename, don't remove:
```
python scripts/watch_sysops.py mv /system/apps/com.realthread.Sport/app.prc /system/apps/com.realthread.Sport/app.prc.themed
python scripts/watch_sysops.py mv /system/apps/com.realthread.Sport/app.prc.prev /system/apps/com.realthread.Sport/app.prc
# same two steps for Settings with app.prc.stock; then restart the watch
```
A factory reset does NOT undo these (it wipes /user, not /system).
