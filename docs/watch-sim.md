# Watch simulator (`scripts/watch_sim.py`)

Runs the watch's JS apps **and watch faces** on the laptop, taps and swipes them, and writes every resulting screen
as a PNG. No watch,
no Bluetooth, no photos from the owner. Built on `scripts/screen_render.py` (layout + image + font renderer, see
`docs/screen-render.md`); this tool adds the part that was missing there: **the app's own JavaScript decides what is
on screen**, so you no longer pass `--data` by hand.

Tags: **[C]** confirmed (shipped bytecode, live watch log, or photo), **[I]** simulator assumption.

## Quick start

```
# our app, from source, with the fixture that reproduces the owner's photos
python -I scripts/watch_sim.py run samples/claude_usage --inject usage=photo --inject chat=chat \
    --steps "show; tap btn_week; tap 'Wed 28'; back; back; tap CHAT; tap ASK; wait 4s; back" -o out_dir

# same app in the real JerryScript engine (tools/jerry-win/bin/jerry.exe) instead of Node, plus a compile check
python -I scripts/watch_sim.py run samples/claude_usage --engine jerry --compile-check --inject usage=live -o out_dir

# a COMPILED app (.prc of JerryScript snapshots), e.g. the stock Calculator from the watch dump
python -I scripts/watch_sim.py run watch-dump/system/apps/com.realthread.Calculator/app.prc \
    --steps "tap 7; tap 8; tap btn_add; tap 5; tap btn_eq" -o out_dir

# the stock Timer, real SDK libs instead of mocks: counts down, then the "Timer done" float page
python -I -X utf8 scripts/watch_sim.py run watch-dump/system/apps/com.realthread.Timer/app.prc --real-libs all \
    --steps "tap oneMinute; wait 5s; wait 30s; wait 30s; wait 2s" -o out_dir

# the stock Sport app (big: lazy snapshots in the 8 MB-heap jerry): Weightlifting workout with mocked HR / kcal,
# HR-zone page, top key = pause, end; step files in the "Big compiled apps" section
python -I -X utf8 scripts/watch_sim.py run watch-dump/system/apps/com.realthread.Sport/app.prc --real-libs all \
    --storage scripts/watch_sim/fixtures/sport/storage.json --steps @sport_steps.txt -o out_dir

# a watch face (.dial), its own compiled JS deciding every digit; AOD panel; several times of day
python -I -X utf8 scripts/watch_sim.py face assets/dials/com.QC.bolt01.dial --time 18:45:12 --data steps=9100,hr=64 -o f.png
python -I -X utf8 scripts/watch_sim.py face samples/faces/out/copper.dial --timelapse 6 --data timeformat=12 -o out_dir
python -I -X utf8 scripts/watch_sim.py face assets/dials/com.QC.bolt04.dial --aod --timelapse 10:09,10:10,10:11 -o out_dir

# ES5.1 check only
python -I scripts/watch_sim.py lint samples/claude_usage --compile-check
python -I scripts/watch_sim.py --selftest
```

Output directory: `step_NN.png` (one per step, 410 x 502, the frame *after* the step settled), `contact.png` (all
frames with captions; a red circle/line marks where the **next** step touches that screen), `sim.log` (lifecycle,
every native call with arguments, console output, timers, storage writes, errors with JS stack traces),
`events.jsonl` (the same, raw), `storage_out.json` (final systemStorage; feed it back with `--storage` to continue a
session).

## Steps

`--steps "a; b; c"` (or `--steps @FILE`, one per line, `#` comments). The app is launched first (`App.onLaunch`, first page
`onLoad`/`onShow`, `App.onShow`), then each step runs, then `--settle` ms (default 300) of virtual time pass (due
timers fire), then a frame is taken.

| Step | Meaning |
|---|---|
| `show` | take a frame |
| `tap T` | `T` = widget id (`btn_week`), loose id (`chatBtn` matches `btn_chat`), handler (`onChatTap`, `chat`), visible text (`CHAT`, `'Wed 28'`), id substring, or `x,y`. The point is the target's centre; the **hit test** then picks the topmost visible widget with `bindtap` there (so tapping a label under a transparent button reaches the button, as on the watch) |
| `longpress T [ms]` | touchstart, hold (default 1200 ms), touchend on the page's `bindtouch` widget |
| `swipe left/right/up/down [x,y]` | touchstart, 6 touchmoves over 150 ms, touchend, 240 px |
| `back` | swipe right (the back gesture every page implements) |
| `key` | physical button: apps never subscribe to it; the firmware leaves the app [I] |
| `wait 20s` / `wait 1500ms` / `wait 5m` | advance the virtual clock, firing timers in order |
| `time 14:30` / `time 2026-12-24T09:00` | jump the clock (forward = runs timers) |
| `msg JSON` / `msg @file` | app message from PC/phone to the app's reciver; a bare payload becomes `{"intent":30001,"data":...,"taskId":-1}`; no live subscriber = refused (204) like the firmware [C] |
| `notify Title \| text` | phone notification (ANCS mirror) to all `onNotification` listeners; `\n` = new line |
| `storage key=value`, `storage -key` | external systemStorage write/remove (fires `onChange` watchers) |
| `bt off/on/down/up` | Bluetooth radio off, on+linked, link lost, link back |
| `eval JS` | run JS with `page`, `app` in scope, log the result |
| `crown N` | rotary crown: N detents to every `onEncoderChanged` listener (`{duration: N, value: N}`; `duration` [C], rest [I]) |
| `fire MOD.onX [KEY] [JSON]` | event to callbacks registered with a stubbed native: `fire system.battery.onLevelChange {"level":15}`, `fire service.health.subscribeValueChange target.steps {"changevalue":9000}`, `fire system.emq.onMessage emqDialTime.0`, `fire system.keypad.subscribe {"type":0,"value":1}` (top key released: the Sport app pauses) |
| `dcm POOL/KEY=JSON` | a native writer sets a `system.dcm` item (fires `onChange`): `dcm sports/sports.consumption=88` (the Sport app's workout data pool) |
| `native MOD.fn[:KEY]=JSON` | what a stubbed native getter returns from now on (`native system.battery.getLevelSync=12`, `native service.health.getValueSync:target.steps=9000`) |
| `launch`, `exit` | start again / `app.exit()` |

## Data: fixtures and storage

`--inject NAME=VALUE` writes systemStorage before launch. `NAME` is an alias (`usage` = `claude.usage.last`, stored
as `{"rx", "p"}` with the payload wrapped if needed; `chat` = `claude.chat`; `chatstate`, `raw`, `heartbeat`) or any
raw key. `VALUE` is a fixture name, a file, or inline JSON. Fixtures live in `scripts/watch_sim/fixtures/<app>/`:

| Fixture | What |
|---|---|
| `usage=photo` | the payload behind the owner's photos of 2026-12-21 (`--`, `no data today - last 88M`, SESS 3, 1.4B, MONTH 88M, WEEK 87%, `PC offline - 38d ago`, days Mon 26 .. Sun 01, Wed 28 = 558M = 39%); it carries `_sim.now` so the clock starts 38 days after the push |
| `usage=live` | a fresh payload relative to the sim clock (`@now-240`, `@day`): live dot, big number, 5h %, week bars |
| `chat=chat` | a 4-message You/Claude thread |

Fixture strings `"@now-120"` (secs) and `"@day-6"` (YYYYMMDD, sim-local) are resolved against the sim clock.
`--now` sets the clock (ISO, `Z` for UTC, or epoch), `--tz America/New_York` the watch's time zone (default: laptop).
`--set KEY=STRING`, `--storage FILE` seed more keys.

Time zone: the Node host follows `--tz` (default: the laptop's zone); the host `jerry.exe` has no zone support and
runs in **UTC** (shim, `docs/jerry-toolchain.md` §1a). Use `--tz UTC` when comparing the engines; `face` takes
`--time`/`--date` as the watch's wall clock and runs in UTC on purpose.

## How it works

```
watch_sim.py ──> runtime/*.js (ES5) + config + app files ──> Node vm  (fast path, ES2015 built-ins removed)
                                                         └─> jerry.exe (real JerryScript v17 es5.1 engine)
             <── '@@SIM {json}' lines: lifecycle, calls, frames (top page + its setData override map)
             ──> screen_render.prepare(layout, overrides) -> PNG, contact sheet, logs
```

* **Runtime** `scripts/watch_sim/runtime/` (plain ES5.1, no host API; the same files run in Node and in jerry):
  `core.js` (event log, virtual clock + timer queue, `Date` pinned to the virtual clock, console, module registry,
  auto stubs, snapshot glue), `storage.js` (systemStorage), `ui.js` (App/Page, setData, page stack, lifecycle, pm.*,
  app.*, services, widget tree, hit test, tap/touch dispatch), `mods.js` (hand mocks: touch, transitions,
  mobileConnection, system.notification, bluetooth, system.dcm, system.schedule), `driver.js` (step interpreter,
  frames), `face.js` (watch-face driver).
* **Native API description** `scripts/watch_sim/sys_api.json` (61 modules, 547 exports, every global; reconstructed
  from the bytecode of all 32 SDK libs and the launcher/Calculator/Timer, each entry tagged C/I with a bytecode
  reference). `watch_sim.py` passes a cut-down copy (return defaults only, ~30 KB) to the runtime: the full 360 KB
  file does not fit the host jerry's 512 KB heap (it exits with code 10, out of memory).
* **Hosts**: `host_node.js` (a fresh `vm` context; each app file compiled under its real path so stack traces
  point at source lines; wrapped as `function (module, exports, require) {'use strict'; ...}` because
  `app_build.py` compiles with `jerry-snapshot generate --strict`), or one `bundle.js` for `jerry.exe` (output via
  `print`). Node and jerry produced identical frames for the 8-step claude_usage walk (2026-12-21).
* **ES5.1 fidelity**: `lint` / every `run` scans sources for ES2015+ syntax the watch's es5.1 engine rejects
  (let/const/class, arrows, template strings, `for..of`, method shorthand, default/rest params, trailing call
  commas, `**`, `?.`, `??`, regex `u/y/s`, 0b/0o literals) and stops on errors (`--no-lint` to override). The Node
  context also **deletes** ES2015+ library surface (Promise, Map, Set, Symbol, Object.assign, Array.from,
  `.includes`, `.startsWith`, `.padStart`, `.find`, Number.isInteger, Math.trunc, typed arrays, ...) so a call fails
  as it would on the watch. `--compile-check` (or `--engine jerry`) uses the real compiler/engine.
* **Rendering**: each frame = the top page's layout (`pages/<p>/<p>.layout.json` / `.pld`) with that page's
  accumulated `setData` overrides in canonical form (`value`, `visible`, `foreground`, `background`, `rect`, `image`,
  `bgimage`), drawn by `screen_render.py`. Its fidelity notes apply (fonts slightly lighter, dark greys darker than
  the real panel, baselines 3-7 px high).

## Mock fidelity

| Area | What the simulator does | Basis |
|---|---|---|
| `App({...})` | the def object is the app instance (`app.getInstance()`); `onLaunch(o)` -> first page -> `onShow` | [C] call shapes; order [I] |
| `Page({...})` | the object given to `Page()` **is** the page (gets `setData` at once; `setData` before load is queued): mvvm.js keeps that reference and binds widgets inside its constructor; page file re-run on every load (source mode) | [C] mvvm.js `init`; re-run [I] |
| `setData({id: props})` | merged per widget: `value`/`text`, `hide`/`visible`, `foreground`/`color`, `background`/`bg`, `rect {x,y,width,height}`, `position`, `image`; a plain value = text; `on<event>: fn` registers a handler (`ontap` is hit-tested like `bindtap`); `{data: {child: props}}` and `{panel: {items: [{items}]}}` reach children by id; stock props the renderer ignores (`font`, `scroll`, `gesture`, `progress`, ...) are kept silently, other unknown ids/props logged | [C] prop list from every stock snapshot (research A, `props.txt`) |
| `pm.navigateTo({url, value})` | after the handler returns: top `onHide`, new page `onLoad(value)`, `onShow` | [C] call shape; `value` passed as-is [I] |
| `pm.navigateBack()` | top `onHide`, `onExit`; previous `onShow` (`--resume-on-back` adds `onResume`); on the first page = app exit | [I] |
| `pm.getPageObject()`, `pm.getPageName()` | top instance; layout root id (`main`) | [C] live reply `page:"main"` |
| `pm.getPages()`, `getPagesName()`, `closePage(name)` | stack depth (a number), root ids, close by short name | [C] call shapes |
| `pm.showFloatPage({url, res, value})`, `hideFloatPage`, `floatPageName()` | an own-app float page is pushed on the stack (`onLoad(value)`), hidden again by name or all; names as an array; another app's float page is only logged | shapes [C], same-stack model [I] |
| `pm.getResString('@key')`, `'@key'` texts | looked up in the container's `values/strings.bin` (djb2-xor key hash, as `screen_render`); `tap` resolves visible `@key` texts too | [C] |
| `onEncoderChanged(fn)` / `offEncoderChanged(handle)` | crown listeners (handle returned), `crown` step | [C] sys_api |
| `system.schedule.set({timeout (s), callback, repeat})` / `clear(opts)` | virtual timer, options object = handle | [C] Timer, sys_api |
| `system.dcm` | `getItemSync({pool, key, default})` (last `setItemSync` data, else `default`, else null), `setItemSync({pool, key, data})`, `onChange({pool, key, callback})`, and the older `Open(pool)` db view on the same store; `system/offScreenStatus` seeded `{user, offTime: 15, mode, timeStamp}` | shapes [C], seed values [I] |
| `Object.assign`, `console.dir` | provided (stock faces call `Object.assign` though the engine is ES5.1, so the firmware has it; the host jerry and the ES5 Node context do not) | [C] bolt01 `returnItem` |
| `app.exit()` | every page `onHide`/`onExit`, App `onHide`/`onExit` | [I] |
| `app.serviceStart({uri, arg, success, fail})` | `app://<id>#service/x.js`: runs the service file once, `onCreate`, `onStartCommand(arg)`, `success`; `--service fail|silent` | [C] live (service received pushes) |
| taps | `{type:'tap', target:{id}, x, y}` to the topmost visible `bindtap` widget | [C] `e.target.id`, `e.type==='tap'`; x/y [I] |
| touch / swipes | page `bindtouch` gets `{type, target, touchs:[{type:'touchstart'|'touchmove'|'touchend', x, y}]}` | [C] `touchs[0]` from the SDK touch.js bytecode; the real touch.js snapshot swipes our pages back in `--real-libs touch` runs |
| `require('touch')` | port of the decoded SDK touch.js (vertical first: dy > 50 down, < -50 up, then dx > 50 right, < -50 left; long press 1 s) | [C] |
| `require('transitions')` | records calls (no animation in a still frame) | [C] names |
| `systemStorage` | in-memory; `getItem` of a missing key = `undefined`; `onChange` fires synchronously in `setItem` (`--storage-async` defers) | shape [C], timing [I] |
| timers | virtual queue; nothing runs between steps except the settle window / `wait` | [I] |
| `mobileConnection` | `subscribeMsg`/`unsubscribeMsg`/`sendMsg` (answers `success(205)`), `msg` step delivers | [C] shapes |
| `system.notification` | `onNotification({callback})` / `offNotification`; `notify` step builds `{id, sender, title, text_content, arrived_time, msg_type}` | [C] |
| `bluetooth` | `close()` -> power off, link 0 after 300 ms; `open()` -> power on, link 1 after 3 s; `onStatusChange` events | shapes [C], timings [I] |
| everything else | auto stubs from `scripts/watch_sim/sys_api.json`: record the call; return `ret_default` (or `ret_default_by_key` picked by the call's key: first string arg or `.datatype`/`.key`/`hub.channel`/`.pool`; markers `<Name>` = stub object from `ret_methods`, `self`, `<function>`); `on*`/`subscribe*` register the callback for `fire`, `off*`/`unsubscribe*` remove it; callback objects get `success`/`complete`; `cfg.native` / the `native` step override returns. Hand mocks get their missing members from the same file. Snapshot runs also get "guess" stubs named after the snapshots' literals | values [I] |

## Compiled apps (snapshots) in the real engine

`run X.prc` (or an unpacked dir whose `app.js` starts with `JRRY`) runs the app's **compiled** JerryScript v17
snapshots in `tools/jerry-win/bin/jerry.exe` with the same ES5 mocks:

1. `prc_tool.unpack` the container; collect every `*.js` snapshot; read their string literals
   (`snap_disasm.Snap`) to find `require` dependencies; order: real SDK libs, app modules (dependency order),
   services, `app`, pages.
2. Compile the prelude (host adapter + runtime + config) and a one-line glue (`__sim.glue();`) with
   `jerry-snapshot generate` (not strict: the prelude assigns globals).
3. `jerry.exe --exec-snapshot prelude --exec-snapshot glue --exec-snapshot <file1> --exec-snapshot glue ... <driver.js>`
   (jerry runs all snapshots before any source file, in argument order, in one realm). A watch snapshot is a
   zero-argument strict IIFE that reads the free globals `module` and `require` and calls `App()`/`Page()` at load
   [C]; `glue()` closes the previous file (keeps its `module.exports`; `Page()` defs are recorded per page) and sets a
   fresh `module` and a `require` bound to the next file.
4. Pages are not re-run per navigation (their top level ran once at startup); everything else is as in source mode.

`--real-libs touch,transitions,timeFormat` (or `all`) loads the watch's own `/system/lib/js/*.js` snapshots (from
`watch-dump/` on disk or the `watch-dump` branch) instead of the mocks. Native modules (`system.*`, `emq`, `dcm`,
`bluetooth`, ...) are always mocks.

Validated 2026-12-21: stock **Calculator** (`7 8 + 5 = x 3 =` shows `78+5`, `83`, `83x3`, `249`), our built
`com.claude.usage.prc` with the real `touch.js`/`transitions.js` (tap and swipe-back navigation work), stock
**Timer** with `--real-libs all` (10 real SDK libs: list, tap `oneMinute` -> `timing` page 01:00, 00:55 after 5 s,
00:25 after 35 s, then `warnPage` raises the `endTime` float page "Timer done" counting up; 0 errors). The Timer's
canvas ring (`pm.createCanvasContext`) and the title panel inserted from `customPanels.prc` are recorded, not drawn.

### Big compiled apps: lazy snapshots, dynamic content (stock Sport)

The stock **Sport** app (`com.realthread.Sport`, 82 snapshots, 179 layouts) does not fit the bundle above: the 512 KB
heap runs out (jerry exit 10) and running every module at start-up breaks modules that read `getApp()` at load. So:

* `python -I scripts/jerry_build_win.py --heap 8192` builds a second host jerry into `tools/jerry-win/bin-heap8192/`
  with an 8 MB heap and one extra native, `simLoadSnapshot(path)` (runs a snapshot file from JS, copy-data mode).
  `run` on snapshots picks the biggest `bin-heap*` build by itself (`--lazy auto|on|off`; `--jerry-bin` or
  `--lazy off` keep the old eager bundle).
* Lazy mode [I order, C file roles]: only the prelude runs at start; `require('x')` of an app module or SDK lib runs
  its snapshot then (once, cached); `app.js` runs at launch; a page snapshot runs on **every** load of that page, so
  its top-level code sees the live app. `GetApp` is an alias of `getApp` (Sport spelling) [C].
* Pages and panels: the runtime gets `pages/*` and `panels/*` layouts, plus the system's
  `widgets/panels/customPanels.prc` (`titlePanel`, `scrollBarRight`, ...). setData `{list|card|panel: {items:
  [{xml: 'panels/X', items: {...} | [rows]}]}}` **instantiates** those panel layouts in the container (ui.js
  `S.expandDyn`): list rows stack by height, card pages fill the card and one is visible, a panel item fills its
  container. `props.id` renames a template widget per instance; other ids keep their own name when free (the Sport
  workout page sets `duration_lab` directly) and get `#n` otherwise [I]. A group whose panel layout exists nowhere
  is skipped with a warning (`panels/app_name`: card1's second page, the music page, is not in the dump).
* Cards page themselves on a swipe (firmware): the innermost visible card under the start point whose axis matches
  moves one page (card prop 7: 2 = up/down, 3 = left/right [I]), wraps unless `looping: false`, and its
  `bindchange` gets `{type:'start'}` then `{type:'change', target:{id}, detail:{value}}` [C fields read by
  `onchangeCardBack`].
* Extra widget drawing (in `watch_sim.py`, not `screen_render`): `dots` (props 7/8 normal/selected image, 11 gap;
  setData `num`/`selNum`/`value`), `checkbox` (prop 8 off / 9 on image; setData `value`), the system scroll bar
  `ArcBar1` (kind 0x17; a thin bar at the right edge, thumb = selected card page) [I shapes], a clock with only a
  second hand used as a gauge pointer (`value` = seconds position, Sport HR-zone dial) [I], and resource strings
  with arguments `'@RecoverTime;0;0;'` -> `Recovery Time: {0}h` -> `Recovery Time: 0h` [C strings.bin `{0}`].
* `scripts/watch_sim/pld_kinds.json` adds PLB property kinds `pld_tool.KINDS` lacks (scrollbar 0x02 extra props,
  barcode 0x03, card 0x06, checkbox 0x07, dots 0x09), learned by re-parsing every layout of Sport, launcher, Timer
  and Calculator: 174/179 now parse. Still unknown: kinds 0x1a, 0x17 prop 0xd4, chart 0x22, path view 0x26.
* Mocks added for Sport: `system.tsdb` (`connect` -> handle with `append`/`query` -> `success({query: [rows]})`
  [C dataFileManage]/`count`/`delete`), `systemStorage.getItemSync`, `system.dcm.getItemSync` returns `undefined`
  for a missing key, plain `subscribe(...)` registers callbacks for `fire` (`system.keypad`), success callbacks get
  an export's `success_arg` when sys_api.json has one (`system.epush.publish` -> `{result: 205}`), `app.getAppId()`
  / `getInfo()` report the app's own id; `sys_api.json` gained `system.geolocation`, `system.audio`
  play/setVolume/stop, `system.wear.getStatus`, `system.brightness.getValueSync`, more `fs` methods.
* `scripts/watch_sim/fixtures/sport/storage.json`: systemStorage a set-up watch has (`userPhysicalInfo`,
  `heartRateZone` [114,133,152,171,190], `unitLength` 0). Without `userPhysicalInfo` the workout page dies in onLoad.

Workout data is pull-based [C]: the native sport engine writes the `sports` dcm pool and the page redraws on
`dcm.onChange`; the timer `duration_lab` counts on its own. Feed values with
`dcm sports/sports.consumption=88` (kcal; also `sports.distance` m, `sports.steps_count`, ...) and heart rate with
`fire service.health.subscribeValueChange heartrate.value {"changevalue":{"hrValue":121}}`. The countdown's GO
image is on screen for 100 ms only (`setTimeout(toNewMovingPage, 100)` [C]): use `--settle 0` and short waits to
catch it.

Validated 2026-12-21 against the owner's photos of the real watch (Weightlifting: list, prestart, countdown 2/1/GO,
workout page 1, page 2): every screen is reached by the app's own code with 0 errors and the layout, texts, icons,
colours, HR-zone bar and arc, page dots and scroll bar match. Differences: the green radial glow is much dimmer
than in the photos, the countdown ring's not-yet-elapsed part is drawn dim (the image's own alpha) while the photos
show the whole ring bright, list fonts are a touch lighter, the title clock does not tick (the system's
`titlePanel` dcm feed is not modelled). Pause (`fire system.keypad.subscribe`) opens `movingEventControl`
(resume/end/lock/volume), end asks "End session?", confirm saves the record through `tsdb` and launches
`com.realthread.SportsRecord`, whose summary page is not in the dump.

Requirements of the host jerry (see `docs/jerry-toolchain.md`): v17 snapshot format (upstream d08b46d1),
`--cpointer-32bit=on`, float64, es5.1 profile, RegExp on, line-info **off** for anything used to generate. 1 MiB per
input file and the default 512 KB heap bound the eager bundle size; big apps need the `--heap 8192` build above.

## Watch faces (`face`)

```
python -I -X utf8 scripts/watch_sim.py face DIAL [--time HH:MM[:SS]] [--date YYYY-MM-DD] [--data k=v,k=v]
                 [--aod] [--timelapse HH:MM,HH:MM,... | N] [--panel NAME] [-o FILE.png | DIR] [--scale S]
                 [--boxes] [--set ID.PROP=VALUE] [--jerry-bin DIR]
```

`DIAL` = a `.dial` (stock `assets/dials/com.QC.bolt0N.dial`, ours `samples/faces/out/*.dial`) or an unpacked dir.
The face's **own compiled script** runs in the host jerry; nothing about a face is hard-coded in the simulator:

1. `app.json` picks script + panel [C launcher `widgetMgmt`]: `jsonVersion "1"` -> `modules/main.js` +
   `panels/main`; no `jsonVersion` -> `modules/<id after the 2nd dot>.js` + `panels/<same>` (bolt47); `--aod` ->
   `offScreenDial[0]` (`modules/mainoff.js` + `panels/mainoff`, bolt01-05 only; our faces have none).
2. The real SDK libs the script requires (`timeFormat`, `sensorControl`, `sensor`, `qcConsoleLog`) run as
   snapshots before it; natives are mocks (`system.battery`, `service.health`, `system.wear`, `system.emq`,
   `system.dcm`, `system.schedule`, `systemStorage`, global `dial.parse(uri) -> {id}`).
3. `face.js`: `exports.onLoad({page, uri})`; the returned bag (id -> props) is applied to the panel; `onShow`
   (arms a 30 ms timer that subscribes the listeners), `onReady`. Later updates arrive as
   `page.setData({'<id>p': {data: {...}}})`, mapped onto the panel root [C `setDataHandler`, launcher
   `widgetShowMgmt`].
4. Per requested time: set the clock, apply `--data`, fire the `system.emq` message on hub `emqDialTime` (channel 0,
   AOD 1) that the face redraws on (it ignores the payload and re-reads `new Date()`, `timeFormat`, battery, health,
   storage) [C bolt01 @0x6f0]; frame. Finally `onHide`/`onExit`.
5. Render with `screen_render`: digit images (`HOUR_1.png`...), texts, and analog hands from the `QCCLOCK` value the
   face sets (ms since midnight + pivots) [C].

`--data` keys (defaults so every complication shows: battery 76, steps 6420, kcal 248, hr 72, distance 4.35,
wear 1, locked 1, stand 6, pressure 35, unit 0):

| Key | Where the face reads it |
|---|---|
| `battery` | `system.battery.getLevelSync()`, plus an `onLevelChange {level}` event |
| `steps`, `kcal`, `hr`, `pressure` | `service.health.getValueSync({datatype})` for `target.steps` / `target.calorie` / `heartrateRealValue` / `pressureRealValue`, plus a `subscribeValueChange` event |
| `distance` (km), `unit` (0 km, 1 mi), `stand`, `weather`, `tunit`, `goal` | systemStorage `TodayDistance`, `unitLength`, `ActiveRecord.current_stand_num`, `todayWeather`, `unitTemperature`, `activityGoal` (`{step, calorie}`, faces default to 8000/400) |
| `locked` | systemStorage `screen.isScreenLocked`: the stock faces show `--` for steps/kcal while it is falsy [C bolt01]; what the key means on the watch is not known |
| `timeformat=12` | systemStorage `timeFormat` (12 = 12 h with AM/PM images, else 24 h) [C timeFormat.js] |
| `wear` | `system.wear.getStatusSync() -> {status: 'on'|'off'}` |
| `native:MOD.fn[:KEY]`, anything else | a native return value / a raw systemStorage key |

`--timelapse N` renders N times spread over 24 h from `--time`; a list renders those times. Output: one PNG, or
`face_NN.png` + `contact.png` + `sim.log` + `events.jsonl` in a directory. `--set` overrides widgets after the JS
(screen_render `--data` syntax); `--boxes` outlines widgets. AOD frames show the burn-in shift the script does
(PANEL moves 5 px per tick: y-5, x+5, y+5, x-5 around its origin) [C].

Validated 2026-12-21: all 9 stock faces (bolt01-08, bolt47) and all 15 of ours run with 0 errors; bolt01 at
10:09:30 matches the face's own `dial_preview.png` layout (digits, weekday `MON 21`, `STEP_9` for 6420/8000,
`CALO_7` for 248/400, `4.35 KM`, `76%`); AOD of bolt01-05 render; 12 h mode shows `PM`; bolt08's `21 MON` comes
from `strings.bin` via `getResString`. Our faces run their donor's script (same `modules/main.js` bytes: stripe and
maroon = bolt01, copper/cyber*/grotesk*/red_* = bolt04, ivory/onyx/slate = bolt05), so their preview images in the
layout are replaced by live values.

Without `tools/jerry-win/bin` the face is drawn from its layout with the clock only (the script is not run).

## Gaps and open questions

* Event details not seen in bytecode: `x`/`y` on tap events, `e.type` of touch events (we send the touch type),
  whether a tap on a button also reaches the page's `bindtouch` (we do not send it), when the firmware sends
  `dragExit` (never, unless `cfg.edgeDragExit`).
* Lifecycle order around `navigateBack` (`onShow` vs `onResume`), `onUpdate` (we call it with the argument of
  `navigateBack(data)` [I]), whether pages re-run their top-level code on each load. Nothing about the order has been
  observed on the watch.
* No animations, list scrolling (rows past the bottom are cut), popups/toasts, status bar, or the launcher around
  the app; a closed app is drawn as a black "(app closed)" frame.
* Storage values are kept with their JS type; the native store may stringify.
* System apps: only what the watch dump has (launcher, Calculator, Timer). Calculator and Timer run; the launcher
  is not attempted (larger than the 512 KB heap with its layouts, hundreds of natives).
* Not drawn: canvas (`pm.createCanvasContext`), charts (0x22), path views (0x26), animations, toasts, the launcher
  around an app. Panels from `customPanels.prc` and JS-built list/card/panel contents are drawn (see above).
* Native return values outside the few modelled above are `sys_api.json` defaults: plausible, not measured.
* Faces: the firmware's tick rate (we tick once per frame), how the launcher switches to AOD, and what
  `screen.isScreenLocked` means are not known; weather/AQI complications need `--data weather=...` in the shape the
  face reads (`todayWeather`), which is not documented yet.
