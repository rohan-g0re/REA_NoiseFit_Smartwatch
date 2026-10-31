# PersimWear watch-app API: app / page structure and UI (run 10, subagent C)

How a JS app on the Noise ColorFit Pro 6 Max (RT-Thread PersimWear, JerryScript snapshot v17) is built, reconstructed
from the two pulled system apps **Calculator** and **Timer** (plus the launcher and system panels for the layout
format). SDK modules (`systemStorage`, `mobileConnection`, `hardware`, `system.dcm`, ...) are documented in
`docs/sdk-modules.md` (agent G). Container packing (CR v1/v2, name hash) is in `docs/prc-format.md`.

Tags: **[C]** confirmed from bytes/bytecode, **[I]** inferred, **[?]** open. Source abbreviations:

| Abbrev | Path (all under the run-10 scratchpad `/tmp/claude-0/-home-user-REA-Watch/5317d958-bd00-52db-a068-867395d539da/scratchpad/`) |
|---|---|
| `U/calc/`, `U/timer/`, `U/launcher/`, `U/panels/` | `unpacked/com.realthread.Calculator/default/`, `unpacked/com.realthread.Timer/default/`, `unpacked/launcher/default/`, `unpacked/panels/default/` |
| `D/` | `B/disasm/` (agent B's snapshot disassembly, `scripts/snap_disasm.py`), e.g. `D/calc.app.js` = `B/disasm/com.realthread.Calculator__default__app.js.txt` |
| `C/` | `SCRATCH/C/` (this agent's tools: `plb.py` parser, `plbenc.py` encoder, `i18n.py`, `harness.py` + `h/` = dynamic-trace harness, `sample/`) |
| `trace` | output of `C/harness.py`: runs the real snapshot in the vendored `jerry` (`/home/user/jerry-build/build32/bin/jerry --exec-snapshot prelude --exec-snapshot X`) with recording stubs for `App/Page/require/pm/app/systemStorage`, then calls every lifecycle / handler. Every `setData(...)`, `require(...)`, `pm.*` call below that is tagged "trace" was printed by the real watch bytecode. |

---

## 1. Files inside an app `.prc` (naming convention)

All names are hashed with BKDR-131 over the UTF-8 path (`docs/prc-format.md`). Names below were recovered by hash match
[C] (`C/h.py`, `C/bf.py`, `C/bf2.py`):

| Path in package | Kind | Example hash | Notes |
|---|---|---|---|
| `app.json` | plain JSON text | 0x8b5c306d | manifest (section 6) [C] |
| `app.js` | JRRY snapshot | 0x0a2e9022 | calls `App({...})` [C] |
| `pages/<P>/<P>.js` | JRRY snapshot | 0x9c1ba413 = `pages/mainWindow/mainWindow.js` | calls `Page({...})` [C] |
| `pages/<P>/<P>.pld` | **PLB** layout | 0xe22684be = `pages/mainWindow/mainWindow.pld`, 0x97cffec6 = `pages/tip/tip.pld`, Timer 0x1deb671a `pages/timing/timing.pld`, 0x8b046330 `pages/endTime/endTime.pld`, 0x066f65ee `pages/custom/custom.pld`, launcher 0x4b94f2f6 `pages/startUpAnima/startUpAnima.pld` | the extension is **`.pld`**, not `.plb` (the `.plb` hash is off by exactly 2, `.pld` matches every page) [C] |
| `panels/<name>.pld` | PLB panel template | Timer 0x0898f9fc `panels/historicalTimeItem.pld`, 0xd44b4d29 `panels/privatetitlepanel.pld`; system `customPanels.prc` 0x2259a32e `panels/titlePanel.pld`, 0xc956f5b9 `panels/switchItem.pld` | instantiated at runtime via `setData({... panel:{items:[{xml:'panels/<name>'}]}})` (section 4.5) [C] |
| `modules/<m>.js`, `service/<s>.js` | JRRY snapshot | 0x4a66def9 `modules/calcOperation.js`, 0x11dcfa45 `service/timerService.js` | CommonJS-style: `module.exports = {...}` [C] |
| `images/<x>.png` | **PGF** image (not PNG) | 0xfb80e100 `images/calculator.png` | section 7 |
| `images/<icon>` | PGF | Calculator 0x67f5ae01 `images/calculator_l.png`, Timer 0x18261982 `images/timer_l.png` | app.json `"icon":"calculator_l.png"` resolves to `images/calculator_l.png` [C name match, I resolution] |
| `values/strings.bin` | i18n string table | 0xbe465ce2 | section 8; one per locale table [C] |
| `values/fonts.xml` | XML font faces | 0xbdd37ee0 | section 9 [C] |

Unresolved names (still hash-only): Calculator 0xe6a62062 (a "title time" helper module exporting
`CalcStartListen/CalcCloseListen/CalcMeasureTime/...`), Timer 0x94b660b6 (same shape, `Timer*`), Timer 0x2687de75
(private title-panel helper, `addprivateTitle`, uses `panels/privatetitlepanel`), several PGFs and one real PNG
(Calculator 0x29ad05c1, 24x18) [?].

Root id of a page layout does **not** have to equal the page name: Calculator `pages/mainWindow/mainWindow.pld` root is
`main` (`U/calc/e22684be.plb@0x20`), Timer's is `mainWindow` (`U/timer/e22684be.plb@0x20`) [C].

---

## 2. `app.js` — `App({...})`

Bytecode of Calculator `app.js` (`D/calc.app.js`, function @0x30) decompiles to [C]:

```js
(function () {                       // every file is one strict-mode IIFE (top func @0x18: PUSH func; CALL0_BLOCK)
  var transitions = require('transitions');
  var screen = require('system.screen');
  var emq = require('system.emq');
  var KEY_UP = 1, KEY_LONG_UP = 4, LCD_ON = 1;
  App({
    data: { canAppQuit: 1 },
    page: 'pages/mainWindow/mainWindow',   // <- FIRST PAGE (no extension)
    onLaunch: function (o) {},
    onShow: function (o) { var keyHandler = function (k) { /* pm.floatPageCount/getPageName, app.exit */ }; },
    onHide: function (o) {},
    onExit: function (o) {}
  });
})();
```

- `App` is a native global; the first page is the string `page` (path without `.js`) [C `D/calc.app.js` `SET_LITERAL_PROPERTY 'pages/mainWindow/mainWindow' 'page'`]. The page loader evidently opens `<page>.js` + `<page>.pld` [I: naming convention in every app].
- App lifecycle names: **`onLaunch`, `onShow`, `onHide`, `onExit`** (each takes one argument) [C both apps; trace].
- `data` is an arbitrary object; `canAppQuit:1` appears in both apps, Timer adds `timeQuit:false` [C trace]. Other
  top-level keys are free (Timer: `timer_historicalData:[]`, `changeLng`, `languageChangeHandler`) [C trace].
- Timer `app.js` (trace): `onLaunch` opens `require('dcm').Open('system')`, reads `systemStorage.getItem('timer_historicalData')` + `JSON.parse`;
  `onShow` subscribes `dcm.Open('system').onChange('system.timingState', cb)`; `onHide` `offChange`; `onExit`
  `require('system.dcm').getItemSync({pool:'health',key:'SPOWranStatus'})`, `close()`, `pm.offLanguageChanged(null)`.
- `require` names: SDK modules by bare name (`'touch'`, `'transitions'`, `'timeFormat'`, `'vibratorModule'`,
  `'scrollBar'`, `'warnPage'`), native modules with a dot (`'system.screen'`, `'system.emq'`, `'system.dcm'`,
  `'system.schedule'`, `'dcm'`, `'emq'`), app-local modules by package path without `.js` (`'modules/calcOperation'`) [C trace + literals].

## 3. Page files — `Page({...})` (native, *not* mvvm)

Both shipped apps call the **native global `Page`** with a flat options object; page state lives as top-level
fields and is read through `this.<field>` [C trace, `D/calc.pages.mainWindow` `PUSH_PROP_THIS_LITERAL 'showNumber'`].
No shipped app (Calculator, Timer, all 59 launcher snapshots, the system-panel snapshot) requires `mvvm` or uses
`$widgets`/`computed`/`getElementById` [C: literal scan of every snapshot, `C/` grep]. `mvvm.js` exports a constructor
that itself calls `Page(...)` (trace), so it is an optional wrapper; do not depend on it.

Calculator `pages/mainWindow/mainWindow.js` options (trace): fields `displayNumber:"0", showNumber:"0",
lastClickEqual:false, featureSetting:0` + methods `onLoad, onResume, onShow, onHide, onExit, onPageTouch,
numberPress, symbolPress, dotPress, equalPress, fallbackPress, clearPress, minusPress, percentPress, tipPress, xd_test`.

| Item | Value | Evidence |
|---|---|---|
| Page lifecycle | `onLoad(options)`, `onShow`, `onResume`, `onHide`, `onExit` (Timer also has `onRestore` on endTime) | [C] both apps |
| Event handlers | any method name, wired from the layout attribute `bindtap` / `bindchange` / `bindtouch` (section 5.3) | [C] PLB attrs |
| Event object | `e.target.id` (widget id), `e.detail.value` (wheel/slider value on `bindchange`), `e.type` (`'tap'`) | [C] Timer `onTimeBtnClick` uses `e.target.id`; tip `onNumberChange` uses `e.detail.value`; Calculator `tipPress` tests `e.type !== 'tap'` (`D/calc.pages.mainWindow` func@0xe38) |
| Swipe-to-exit | root `bindtouch:"onPageTouch"` + `touch.PageTouchInit(this)` in onLoad, `touch.PageTouchEvent(this, e, 0, 0, cb, 0, 0)` in the handler, `PageTouchUninit(this)` in onExit; cb does `transitions.applist2App(); app.exit()` (first page) or `transitions.appOrPageEnterAnim(); pm.navigateBack()` | [C] trace (Calculator, Timer) |
| Globals used without `require` | `App`, `Page`, `require`, `module`, `pm`, `app`, `systemStorage`, `console`, `setInterval`, `clearInterval`, `setTimeout`, `clearTimeout`, `JSON`, `Date`, `Number` | [C] free identifiers (`id:'systemStorage'` in `D/timer.service`, ReferenceError in trace when stub absent) |

### 3.1 Navigation (`pm` = page manager global)

| Call | Seen in | Evidence |
|---|---|---|
| `pm.navigateTo('pages/custom/custom')` | Timer mainWindow `onClickCustomBtn` | [C] trace |
| `pm.navigateTo({url:'pages/tip/tip', value:{res: x}})` → target `onLoad(o)` reads `o.res` | Calculator `tipPress` → tip `onLoad` | [C] `D/calc.pages.mainWindow` func@0xe38 ops 97-110; trace `GET arg0.res` [I that `value` becomes onLoad arg] |
| `pm.navigateTo({url:'pages/timing/timing', value: e.target.id})` | Timer `onTimeBtnClick` | [C] trace |
| `pm.redirectTo({url:'pages/mainWindow/mainWindow'})` | Timer endTime | [C] literals |
| `pm.navigateBack()`, `pm.closePage('custom')`, `pm.getPageName()`, `pm.getPageObject()`, `pm.floatPageCount()`, `pm.hideFloatPage()` | both apps | [C] trace/literals |
| `pm.getResString('@everyone')` → localised string | Calculator tip | [C] trace |
| `pm.onLanguageChanged(cb)` / `pm.offLanguageChanged(cb)` | Timer app.js | [C] trace/literals |
| `app.exit()`, `app.getInstance()`, `app.getAppId()`, `app.launch({scheme,authority:'com.realthread.Timer',...})` | both apps | [C] trace/literals |

## 4. How the UI is declared and updated

### 4.1 Declaration: always a PLB layout, never JS constructors

Widgets are **declared only in the page's `.pld` layout** (binary PLB, section 5). No snapshot of any pulled app,
module, launcher page or system panel contains a widget-constructor name (`createWidget`, `new Label`, ...); the only
`create*` literals are `emq.createEP` and local helpers [C literal scan]. Extra widgets are added at runtime only by
instantiating another PLB *panel template* (4.5). **An app page therefore needs a `.pld`** [I, strong: every one of the
4+2+35 pages in the dump has one; there is no JS path that builds widgets]. A minimal one is 147 bytes (section 5.6).

### 4.2 Runtime update: `this.setData({ <widgetId>: { <prop>: value, ... } }, [resourcePrc])`

`setData` is keyed by **widget id** (the PLB widget name), the value is a property bag [C, trace of real bytecode]:

```js
this.setData({ btn_res: { value: '0' }, btn_res_1: { value: '0', font: { family: f, size: s } } });   // Calculator onLoad
this.setData({ tip_every: { visible: true, value: pm.getResString('@everyone') + n, scroll: { pitch: 2, time: 1 } },
               tipTotal_3: { hide: true } });                                                         // Calculator tip
this.setData({ titlelefttimerMainHeader: { value: '@timer', foreground: 0xFFFF7800 } });              // Timer header
this.setData({ mainWindow: { background: 'card_bg_images/orange.png' } }, 'internal://widgets#panels/customPanels.prc'); // root id, 2nd arg = prc to load the resource from (D/timer.pages.mainWindow func@0x140 CALL2_PROP)
this.setData({ result: this.expense });   // shorthand: plain value -> text (D/calc.pages.tip func@0x170 op 0-7) [C call; I meaning]
```

Runtime property names seen in `setData` [C trace + literals]:

| Property | Type | Widgets | Meaning |
|---|---|---|---|
| `value` | string / number | label, button, wheel | text (labels/buttons); selected index (wheel `tipPercent:{value:9}`) |
| `foreground` | u32 0xAARRGGBB | label | text colour |
| `font` | `{family, size}` | label | font path + px |
| `visible` / `hide` | `true` | any | show / hide |
| `background` | image path | page root, panel | background image (2nd arg selects the prc it comes from) |
| `borderRadius` | int | imagebox | corner radius |
| `scroll` | `{pitch, time}` | label | marquee for long text (always `{pitch:2,time:1}`) |
| `scrollable` | bool | wheel | enable/disable wheel scrolling |
| `position` | `{x, y}` | panel instance | placement of an instantiated panel |
| `panel` | `{page?, items:[{xml, items:[{...}]}]}` | panel | instantiate a template (4.5) |

`this.getData(id, 'rect')` reads a widget property back [C trace, Timer 0x2687de75]. Text values beginning with `@` are
i18n keys (`'@timer'`, `'@app_name'`, `'@time_up'`) resolved through `values/strings.bin` (section 8) [C presence; I
that setData resolves them like the PLB does].

### 4.3 Data binding

There is no template binding in the PLB (no `{{...}}` strings, no `bind`/`text` directive attributes, only event
attributes) [C: attribute scan of all 270 PLBs]. Page fields and widget ids share names when convenient
(`tipPercent`, `number` are both fields and wheel ids in tip) but are independent: the screen changes only through
`setData` [C].

### 4.4 Timers, clock ticks, storage, vibration, log

| Feature | Usage in shipped code | Evidence |
|---|---|---|
| `setInterval(fn, ms)` / `clearInterval(id)` | Timer endTime `setInterval(fn, 600)`; timing page | [C] trace, literals |
| `setTimeout` / `clearTimeout` | SDK `touch.js`, `common.js` (debounce), endTime `clearTimeout` | [C] literals |
| Minute tick | `require('emq').createEP().onMessage('time.1', cb)` / `.offMessage('time.1', cb)` / `.close()` | [C] trace (Timer 0x94b660b6, 0x2687de75, Calculator 0xe6a62062) |
| Scheduler | `require('system.schedule').set({timeout:1, callback:cb, repeat:true})` / `.clear(sameObj)` | [C] trace endTime (unit of `timeout` [?]) |
| Persist | global `systemStorage.getItem(k)` / `setItem(k, v)` / `removeItem(k)`; Calculator saves `calculator.showNumber` on `onExit`, restores in `onLoad` | [C] trace; API in `docs/sdk-modules.md` |
| Shared state | `require('system.dcm').setItemSync({pool:'system',key:'scardstatus',data:{...}})`, `getItemSync({pool,key})`, `onChange({pool,key,callback})` / `offChange(sameObj)` | [C] trace Timer |
| Vibration | `require('vibratorModule').setRegularVibratePlus('type4', 200)`, `.closeEncoderChange()` | [C] trace Timer |
| Log | `console.log(...)`, `console.dir(...)` | [C] trace |

### 4.5 Panel templates (dynamic sub-layouts)

```js
this.setData({ timerMainHeader: { panel: { items: [ { xml: 'panels/titlePanel', items: [ {
    titlePanel:     { id: 'titletimerMainHeader', position: { x: 0, y: 0 } },
    titlepaneltime: { id: 'titletimetimerMainHeader', value: hh + ':' + mm },
    titlepanelleft: { id: 'titlelefttimerMainHeader', scroll: { pitch: 2, time: 1 } } } ] } ] } } },
  'internal://widgets#panels/customPanels.prc');                 // Timer mainWindow addTitlePanel [C trace + D/ func@0x2c8 CALL2_PROP]
```

`xml` names a `panels/<name>.pld` (in the app's own prc when the 2nd argument is omitted: Timer's
`panels/privatetitlepanel`; in `customPanels.prc` when given) [C names, I resolution]. Each item maps a template
widget name to a **new runtime id** plus initial props; afterwards the new ids are addressed with normal `setData`.
The target (`timerMainHeader`) is a `panel` (type 0x0f) in the page PLB [C `U/timer/e22684be.plb@0x5c`].

---

## 5. Layout (PLB) format

Status: **fully decoded structurally**. `C/plb.py` parses 270 of 273 PLB blobs in the dump (all Calculator, Timer
and system-panel files; 3 launcher files use unknown widget types) and `C/plbenc.py` re-encodes **every parsed file
byte-exactly** (267/267 round-trip [C]). Property *meanings* are partly inferred.

### 5.1 Header (32 bytes) [C, all 273 files]

| Off | Size | Value |
|---|---|---|
| 0 | 4 | `"PLB\0"` |
| 4 | 4 | `00 00 01 00` (version; constant in all 273) |
| 8 | u32 | body length = file size − 32 |
| 12 | u32 | **CRC-32 (zlib/IEEE) of the body** (verified on every file) |
| 16 | 16 | zero |
| 32 | … | body = exactly one root widget record (recursive) |

### 5.2 Widget record (little-endian, no padding) [C]

```
u16 type
u16 idLen, idLen bytes UTF-8 id            (no NUL; the widget id used by setData)
u16 attrCount, attrCount x { u16 len, key ; u16 len, value }      e.g. "bindtap" -> "numberPress"
u16 propCount, propCount x { u16 propId, payload (type-specific, see 5.4) }
u16 childCount, childCount x <widget record>
```

Example `U/timer/d44b4d29.plb` (`panels/privatetitlepanel.pld`, 281 B): `@0x20 0f00 1100 "privatetitlepanel" 0000
0200 | 0000 0101 01ff | 0600 0000 0000 ae00 4600 | 0200` = panel, 0 attrs, 2 props (bg 0xff010101, rect 0,0,174,70),
2 children (labels `timertoptime` @0x4b, `timertoptitle` @0xbc).

### 5.3 Attributes (event bindings) [C, scan of all files]

`bindtap` (button 0x04 x93, listctrl, wheel, ...), `bindchange` (wheel 0x14, switch 0x12, slider 0x11, card 0x06),
`bindtouch` (page root 0x0e x31, panel), `bindend` (animation 0x01), `change` (drawer 0x25). Value = page method name.

### 5.4 Widget types and properties

Payload kinds: `c` u32 colour 0xAARRGGBB (stored LE: bytes `c8 d0 d4 00` = 0x00D4D0C8 = transparent "none", `00 00 00 ff`
= opaque black); `r` rect 4 x i16 `x,y,w,h` (screen 410x502); `s` u16 len + UTF-8; `f` font = u16 px size + `s` path;
`h` u16; `w` u32; `e` flag, **no payload**; `l` u16 count + count x `s`.

Common props (all types) [C]: **0 = background colour `c`**, **2 = background image `s`**, **5 = flag `e`** (on initially
hidden widgets such as Timer `TimerPage/TimerTime/TimerTitle`, Calculator `btn_ShowRes`; [I] = "hidden"), **6 = rect `r`**.

| Type | Name [I from ids] | Type-specific props (kind) | Evidence |
|---|---|---|---|
| 0x0e | **page** (root of `pages/*.pld`) | only common (0 bg, 2 bg image, 6 rect = 0,0,410,502) | [C] all 6 app pages |
| 0x0f | **panel** (container; root of `panels/*.pld`) | 7 `h` (0 in 39 files, 1, 2) [?] | [C] |
| 0x0b | **label** | 1 text colour `c`, 3 font `f`, 4 align `h`, 7 text `s` (initial; may be `@key`), 8 `e` [?] | [C] `U/calc/e22684be.plb@0x56` |
| 0x04 | **button** | 1 `c`, 3 `f`, 4 `h`, 7 text `s`, 10 `w` (100/200/300/1000) [?], 12 `s` image, 13 `s` pressed image, 8/9/11 `e` | [C] `@0xa7` |
| 0x0a | **imagebox** | 7 image `s` (`images/x.png`); may have no image | [C] `U/calc/e22684be.plb@0xb3a` |
| 0x0d | multi-line text box | 1 `c`, 3 `f`, 4 `h`, 7 `s`, 8 `w` | [C] Timer endTime `TImerEn` |
| 0x14 | **wheel / picker** | 1,3,4 as label, 7 `h`, 8 `w` item h, 9 `w`, 10 `w`, 11/12 `c`, 13/14 `f` (normal/selected font), 15 `l` items, 16 `e` [?], 17 `w` selected index | [C] `U/calc/97cffec6.plb@0x226` (100 items "1%".."100%", index 9) |
| 0x0c | list control (scroll container) | 7 `h`, 8 `w`, 9 `h`, 10 `w`, 11 `w` | [C] Timer `listctrl1` @0x19c |
| 0x08 | clock/arc (Timer `TimerClock1`) | 11 `w`, 12/13/14 8-byte blobs | [C structure, ? meaning] |
| 0x05 | canvas | common only | [C] |
| 0x01 anim, 0x06 card, 0x07 checkbox, 0x09 dot indicator, 0x11 slider, 0x12 switch, 0x16 dial wheel, 0x17 arc bar, 0x19, 0x1b panelPlus, 0x1c waterfall menu, 0x25 drawer | launcher only | kinds learned by a backtracking fit (`C/learn.py`, `C/extra.json`) | [I] |

Align (prop 4, u16): low nibble horizontal 1 = left, 2 = right, 4 = centre; high nibble vertical 1 = top, 2 = bottom,
4 = centre. Observed: 0x44 x220, 0x41 x55 (`btn_0` text `"    0"`), 0x42 (right, `btn_res_1`), 0x22 (`btn_res`), 0x14, 0x12, 0x11 [I].
Fonts used: `/system/fonts/defaultFont` (323), `/system/fonts/HONORSansCondenseddigit-Regular` (4), app-local `fonts/Gilroy-Medium.ttf` (launcher) [C].

### 5.5 Writing a PLB

`C/plbenc.py` `build(root)` produces header + CRC; widgets are dicts `{type, id, attrs, plist:[(propId, value)], children}`.
Property order inside a record varies between files (Calculator `tip.pld` writes 6,1,0,3,7,4; mainWindow writes
0,1,3,4,6,7) so the firmware reads by id [I].

### 5.6 Minimal layout (147 bytes, generated, parses with `C/plb.py`)

Page `mainWindow` (black, 410x502) with one centred white label `lbl` = "Hello" (`C/sample/minimal.pld`):

```
50 4c 42 00 00 00 01 00 73 00 00 00 25 67 b0 d6 00*16           header (body 115 B, crc 0xd6b06725)
0e 00 0a 00 "mainWindow" 00 00                                     page, 0 attrs
02 00 00 00 00 00 00 ff 06 00 00 00 00 00 9a 01 f6 01 01 00        2 props (bg black, rect 0,0,410,502), 1 child
0b 00 03 00 "lbl" 00 00 06 00                                      label, 0 attrs, 6 props:
00 00 c8 d0 d4 00 | 01 00 ff ff ff ff | 03 00 2c 00 19 00 "/system/fonts/defaultFont"
04 00 44 00 | 06 00 00 00 c8 00 9a 01 3c 00 | 07 00 05 00 "Hello" | 00 00   (0 children)
```

Smallest real ones for comparison: launcher `pages/startUpAnima/startUpAnima.pld` (106 B, page + one imagebox),
`d194aa8b` (104 B, panel + imagebox without image) [C].

---

## 6. `app.json`

```json
{ "id": "com.realthread.Timer", "name": "app_name", "author": "realthread", "vendor": "realthread",
  "version": "v1.0.0", "tag": ["Timer", "system"], "apiLevel": { "min": "2", "target": "2" },
  "icon": "timer_l.png",
  "service": [ { "path": "service/timerService.js", "when": "manual" } ] }
```
Calculator adds `"setting": {"icon": "images/calculator.png"}` and has no `service` [C `U/*/app.json`].
`"name":"app_name"` is an i18n key: `values/strings.bin` holds `app_name` → "Calculator" / "Timer" / "เครื่องคิดเลข" [C].

## 7. Background service (Timer)

- Declared in app.json `service: [{path, when:"manual"}]` [C].
- `service/timerService.js` (`D/timer.service`, func@0x30) is `module.exports = { removeCustomData, onCreate,
  onStartCommand, onDestory /* sic */ }`; `onCreate` and `onDestory` call `removeCustomData`, which does
  `systemStorage.getItem('timer_customData')` and `removeItem` if set [C].
- Service ↔ page communication is indirect: shared `systemStorage` keys, `system.dcm` pools with `onChange`, and
  `emq` endpoints [C usage; I that no direct channel exists].
- Who starts it: the launcher `app.js` hard-codes the list `app://com.realthread.Timer#service/timerService.js`, ...
  (20 system URIs) next to the literals `serviceStart`, `uri` [C literals `U/launcher/app.js`], i.e. something like
  `X.serviceStart({uri})` [I]. A third-party "manual" service would not be in that list, so **do not rely on a
  service** for the Claude app; do the work in the page [I].

## 8. i18n table `values/strings.bin` (0xbe465ce2) [C]

```
u32 count
count x { u32 keyHash, u32 offset (from blob start), u32 byteLen }     sorted by keyHash
UTF-8 string pool (no NULs)
```
**keyHash = djb2-xor**: `h = 5381; for b in utf8(key): h = ((h*33) ^ b) & 0xffffffff` (verified: `app_name` 0x6a3d743c,
`error` 0x09de11bd, `tip` 0x0b8762e8, `number` 0x644bf646, `everyone` 0x75fe67fc, `timer` 0x0aebff82, `time_up`
0x75eab54a, `settime` 0x95b38c12, `custom` 0x5c729376; `C/i18n.py`). Calculator `default`: 2 entries
(`Error`, `Calculator`, 43 B). Each locale (`default`, `en-US`, `th-TH`) has its own table; keys missing from
`default` exist only in other locales [C]. Used by `app.json` `name`, PLB text props `"@tip"`, `setData` values
`"@timer"`, and `pm.getResString('@key')`; `{0}` is a format placeholder (`" {0} min left"`) [C].

## 9. `values/fonts.xml` (0xbdd37ee0) [C]

```xml
<body>
  <default style="normal" weight="400" size="12">/system/fonts/HONORSansCondenseddigit-Regular</default>
  <face family="/system/fonts/HONORSansCondenseddigit-Regular">
    <url>internal://fonts#HONORSansCondenseddigit-Regular.ttfb</url>
    <url>internal://fonts#HONORSansCondenseddigit-Regular.ttf</url></face>
</body>
```
Identical in Calculator and Timer; the launcher adds `<face family="fonts/Gilroy-Medium.ttf"><url>fonts/Gilroy-Medium.ttf</url></face>`
for a font shipped inside its prc. It maps PLB font paths (`/system/fonts/...`) to font files. Whether
`/system/fonts/defaultFont` needs an entry is [?] (no app declares it, and every label uses it), so copy this file verbatim.

## 10. PGF images (can be skipped)

Header [C, all 885 PGFs]: `"PGF\0"`, 16 zero bytes, u32 1 (frame count?), u32 0x1c (offset of the image header), then at
0x1c `u16 width, u16 height, u16 stride` (width rounded up to 16: 24→32, 83→96, 100→112), u8 6 (format), u8
compressed flag, then sizes and data (body format not decoded; `docs/claude-app-design.md` says etc2) [I].
A page can have **no images at all**: labels and buttons need no image props and an imagebox may omit its image
(`d194aa8b@0x45`) [C]. Only the launcher icon (`app.json` `icon` → `images/<icon>`) is likely required; the Calculator
`images/calculator_l.png` icon is a 100x100 PGF (`U/calc/67f5ae01.pgf`) [C size, I requirement].

---

## 11. Minimal app skeleton (ES5.1, compile each `.js` with `jerry-snapshot generate --strict`)

Files: `app.json`, `app.js`, `pages/mainWindow/mainWindow.js`, `pages/mainWindow/mainWindow.pld`,
`values/strings.bin` (`app_name`), `values/fonts.xml` (copy), `images/<icon>` (PGF). Ready-made copies are in
`C/sample/` (the `.pld` is generated by `C/plbenc.py`; both `.js` compile to snapshots and run in the trace harness).

`app.js`
```js
(function () {
  App({
    data: { canAppQuit: 1 },
    page: 'pages/mainWindow/mainWindow',
    onLaunch: function (o) {}, onShow: function (o) {}, onHide: function (o) {}, onExit: function (o) {}
  });
})();
```

`pages/mainWindow/mainWindow.js`
```js
(function () {
  var touch = require('touch');
  var transitions = require('transitions');
  Page({
    count: 0,
    ticker: null,
    onLoad: function (options) {
      touch.PageTouchInit(this);
      var saved = systemStorage.getItem('hello.count');
      if (saved) { this.count = Number(saved); }
      this.render();
    },
    onShow: function () {
      var that = this;
      this.ticker = setInterval(function () { that.count++; that.render(); }, 1000);
    },
    onHide: function () { if (this.ticker !== null) { clearInterval(this.ticker); this.ticker = null; } },
    onExit: function () { touch.PageTouchUninit(this); systemStorage.setItem('hello.count', String(this.count)); },
    render: function () { this.setData({ lbl_big: { value: String(this.count) } }); },
    onTapBig: function (e) { this.count = 0; this.setData({ lbl_big: { value: '0', foreground: 0xffff7800 } }); },
    onPageTouch: function (e) {
      touch.PageTouchEvent(this, e, 0, 0, function () { transitions.applist2App(); app.exit(); }, 0, 0);
    }
  });
})();
```

`pages/mainWindow/mainWindow.pld` (285 B, `C/sample/pages/mainWindow/mainWindow.pld`):
```
page   0x0e "mainWindow"  attrs {bindtouch: onPageTouch}  props 0=#ff000000 6=[0,0,410,502]
  label  0x0b "lbl_title" props 0=#00d4d0c8 1=#ffb3b3b3 3={28,/system/fonts/defaultFont} 4=0x44 6=[0,60,410,40] 7="@app_name"
  button 0x04 "lbl_big"   attrs {bindtap: onTapBig}
                          props 0=#00d4d0c8 1=#ffffffff 3={80,/system/fonts/defaultFont} 4=0x44 6=[0,180,410,120] 7="0" 10=100
```

Open points for the first on-watch test [?]: whether a third-party app id may use `canAppQuit`; whether
`defaultFont` renders without a fonts.xml entry; whether the page loader tolerates a missing icon; exact unit of
`system.schedule` `timeout`; the meaning of prop 5 (hidden?) and button prop 10.
