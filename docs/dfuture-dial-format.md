# DFUTURE watch-face ("dial") script contract: the 9 on-watch faces

Goal: build custom faces **without compiling JavaScript** by reusing a shipped face's compiled `modules/*.js`
unchanged and supplying our own `images/*` and our own `panels/*.pld`. This document records exactly what each
face script writes, which image names it asks for, and what our layout must contain.

Sources: the 9 faces pulled off the watch on 2026-12-05 (`com.QC.bolt01..08.dial`, `com.QC.bolt47.dial`),
disassembled with `scripts/snap_disasm.py`; layouts decoded by hand (format in section 3); launcher
`widgetMgmt` / `widgetShowMgmt` disassembly (`faces_B/`). Scratch work (not in the repo): `js_work/` next to
`dials/` in the session scratchpad (`*.dis.txt`, `layouts.txt`, `recovered.json`, `pldparse.py`, `recover.py`).

Tags: **[C]** = read directly in the bytecode or layout bytes. **[I]** = inferred (not directly observed; reason
given). Screen 410 x 502. Coordinates are `x, y, w, h`.

---

## 1. How the launcher drives a face [C unless marked]

| Step | What happens |
|---|---|
| Find the script | `app.json` `jsonVersion` parsed with `parseInt`. `1` -> `modules/main.js` + `panels/main`. Absent -> `modules/<id after the 2nd dot>.js` + `panels/<same>` (`com.QC.bolt47` -> `bolt47`). `>1` -> "The dial version is too high!", face not loaded. (`widgetMgmt @0x638`) |
| `tag` | If `tag[0]` contains `"offScreenDial"` the entry is treated as an always-on-display dial instead (`offscreenDialdateinit`). Normal faces use `["dial"]`. |
| Load | `require(jsPath)`; then `onLoad({page, uri})`. **The return value of `onLoad` is the initial widget data.** The launcher builds `{<id>+'p': {panel: {items: [{xml: xmlPath, items: <onLoad result>}]}}}`; when `version==1` it also sets `<onLoad result>.main = {id: <dial id>}`, i.e. the root panel of the layout must be named **`main`** for jsonVersion 1 faces. (`widgetShowMgmt @0xeb0`, ops 98-334) |
| Updates | every face calls `page.setData({ [dial.parse(uri).id + 'p']: data })` (`setDataHandler`). `data` is a flat object keyed by widget id. Widgets nested inside sub-panels are still addressed by their bare id (bolt04 writes `DIS1_G`, which lives inside panel `DIS_PAN`). |
| Lifecycle | `onLoad` -> `onShow` (refresh + `setTimeout(openDailListen, 30)`) -> `onReady` (refresh clock) -> `onHide` (unsubscribe, close HR sensor) -> `onExit` (no-op in every face). `onExit` is wrapped in try/catch by the launcher. |
| Clock tick | the face subscribes `emq.onMessage({hub:"emqDialTime", channel:0})` (AOD scripts: channel 1) and rebuilds the clock items on every message. The tick rate is decided by firmware, not the face [I: bolt01 shows seconds, so at least 1 Hz while the screen is on]. |
| Data feeds | `battery.onLevelChange`, `health.subscribeValueChange({datatype})` for `target.steps`, `target.calorie`, `heartrateRealValue`, `pressureRealValue`; `systemStorage.onChange({key})` for `activityGoal`, `TodayDistance`, `unitLength`, `unitTemperature`, `todayWeather`, `screen.isScreenLocked`, `ActiveRecord.current_stand_num`. Each callback rebuilds only its own items and calls `setData`. |
| HR sensor | faces 01/02/03/04/06/07 send `system.emq {hub:"sensor_hr_mode", channel:0, data:{mode:0}}` and `sensorControl.openSensor(system.dcm, "Bolt", 0)` on load/show, `closeSensor` on hide. 05/08/47 do not. |

### 1.1 Value forms accepted by `setData` (observed across the 9 scripts) [C]

| Form | Meaning | Seen in |
|---|---|---|
| `ID: "images/X.png"` | image widget source (bare string) | bolt01 `H_S`, bolt03 `TIME_H_S` |
| `ID: "10"` | label text (bare string) | bolt07 `HOUR`, `MIN` |
| `ID: ""` | blank the widget (used on purpose for unused digit slots) | bolt01 `APM` in 24 h, bolt03/04 `BPM_*` |
| `ID: {value: ...}` | image source **or** label text | `BATTERY {value:"80%"}`, `APM {value:"images/AM.png"}`, `MONTH {value:"images/0mon_4.png"}` |
| `ID: {visible: bool, position: {x}}` | show/hide + move (x only, or x and y) | bolt04 `BAT_1..4`, `DU_*`, `SP_4`; AOD `PANEL {position:{x,y}}` |
| `ID: {hide: bool}` | show/hide (panels and images) | bolt04 `DU`, `DIS_PAN`, `DIS_PAN_1` |
| `ID: {ontap: fn}` | tap handler on a button | all `BUT_*` |
| `ID: {background: "images/X.png"}` | panel background | bolt08 `panel1` |
| `QCCLOCK: {value: ms-since-midnight, millisecond: true, hour:{x,y}, minute:{x,y}, second:{x,y}}` | analog clock: time and hand pivots | bolt02/04/05/47 |

### 1.2 Helpers shared by bolt01/02/03/04/06/07 [C]

- `fn_len(n, k) = (n / 10^k).toFixed(k).substr(2)` -> `n` zero-padded to `k` digits (`fn_len(7,2) = "07"`).
- `returnProgressBar(v, goal)` -> percent, rounded **up**, capped at 100 (`v >= goal` -> 100).
- **11-level progress images** (`STEP_`, `CALO_`, `BAT_`): `level = ceil(percent / 10)`, range 0..10.
  percent 0 -> `_0`, 1-10 -> `_1`, 11-20 -> `_2`, ... 91-99 -> `_10`, 100 -> `_10`.
  Battery percent = `battery.getLevelSync()`. Steps goal = `systemStorage.activityGoal.step` (default 8000).
  Calorie goal = `activityGoal.calorie` (default 400). Steps value = `health target.steps`, calories =
  `health target.calorie` (despite the name these are today's totals).
- **Gate**: steps/calories show a number only when `systemStorage "screen.isScreenLocked"` is truthy; otherwise
  the text is `"--"` and the progress image is level 0. For steps/calories an *undefined* key counts as 0
  (shows `--`); for heart rate/distance/activity an undefined key counts as 1 (shows the value). [C; meaning of
  the key is unknown, the name looks inverted]
- **Heart rate** (03/04): `heartrateRealValue` capped at 999, shown only if the gate is truthy **and**
  `wear.getStatusSync().status == "on"`; otherwise a dash image.
- **Time**: `timeFormat.timeFormat(Date.now())` -> `{hour, minute, second, timeType, timeFlag}`. Digit widgets take
  `hour[0]`/`hour[1]` etc., so the strings are always 2 chars [I: otherwise the shipped faces would request
  `..._undefined.png`]. 12/24 h follows the system setting (`timeType == 12`). **There is no leading-zero
  suppression anywhere**: 9 o'clock is `0`,`9` from the same digit set, so the tens image cannot be blanked
  without also blanking the units zero.
- **Weekday index** = `Date.getDay()`, **0 = Sunday ... 6 = Saturday**. Month = `getMonth()+1` (1..12).
  Day of month = `fn_len(getDate(), 2)` -> always 2 digits (`"01"`).
- **Language prefixes are dead**: bolt01 (`0WEEK_`/`1WEEK_`) and bolt04 (`0WEEK`/`1WEEK`, `0mon_`/`1mon_`) ship
  Thai `1*` images, but the scripts hard-code the `0` prefix (the `returnlanguage()` result is computed and never
  used). Only the `0*` set is ever requested. [C]

---

## 2. Per-face contracts

Legend for "sets": `src` = bare image path, `{value}` = object form, `txt` = label text.

### 2.1 bolt01 - digital, the main donor (`com.QC.bolt01`, alias 60001002)

Shows: big HH, MM, small SS, AM/PM, weekday image, day-of-month (no month), battery level + %, steps progress +
count, calorie progress + count, distance text. Opens the HR sensor but **displays no heart rate**.
Tap targets launch `app com.realthread.ActiveRecord pages/mainWindow/mainWindow` with `query.value` 1/2/3.

| Widget id | Type | Layout rect | Script sets | Values / file names requested | Range / rule |
|---|---|---|---|---|---|
| `H_S`, `H_G` | image | 104,108,120,144 / 224,108,120,144 | src | `images/HOUR_<d>.png` | tens, units of `hour` (00-23 or 01-12) |
| `M_S`, `M_G` | image | 48,251,116,140 / 174,251,116,140 | src | `images/MINUTE_<d>.png` | minute digits |
| `S_S`, `S_G` | image | 300,345,30,42 / 330,345,30,42 | src | `images/SECOND_<d>.png` | second digits |
| `APM` | image | 55,132,38,82 | `{value}` or `""` | `images/AM.png` / `images/PM.png` | only when 12 h; `""` in 24 h |
| `WEEK` | image | 195,48,100,32 | src | `images/0WEEK_<0-6>.png` | 0 = SUN |
| `DAY_S`, `DAY_G` | image | 297,52,18,24 / 315,52,18,24 | src | `images/SMALL_<d>.png` | `01`..`31` |
| `BAT` | image | 79,51,40,22 | src | `images/BAT_<0-10>.png` | ceil(level/10) |
| `BATTERY` | label | 132,46,62,32 | `{value}` txt | `"<level>%"` | 0-100 |
| `STEP` | image | 170,4,236,378 | src | `images/STEP_<0-10>.png` | steps / goal |
| `STEPS` | label | 72,6,92,32 | `{value}` txt | integer (capped 999999) or `--` | |
| `CALO` | image | 4,128,236,378 | src | `images/CALO_<0-10>.png` | kcal / goal |
| `CALOR` | label | 243,471,98,32 | `{value}` txt | `Math.round(kcal)` or `--` | |
| `DISTAN` | label | 173,423,134,37 | `{value}` txt | `"0.00 KM"`, `"1.23 MI"`, `"12.34 KM"` (`--` when gated) | `TodayDistance`, `unitLength != 0` -> MI |
| `BUT_STRPS` | button | 43,1,192,47 | `{ontap}` | ActiveRecord value 1 | |
| `BUT_CALO` | button | 136,467,206,33 | `{ontap}` | ActiveRecord value 2 | |
| `BUT_DISTAN` | button | 136,420,192,43 | `{ontap}` | ActiveRecord value 3 | |

Root panel `main` (bg `images/Background.png`, 0,0,410,502), 20 children, exactly the ids above - the script
writes every widget the layout has and nothing else.

Refresh: clock items (H/M/S, APM, WEEK, DAY) on every `emqDialTime` tick; battery on level change; steps on
`target.steps` or `activityGoal`; calories on `target.calorie` (and `activityGoal`, which also re-sends steps);
distance on `TodayDistance` / `unitLength`; everything on `screen.isScreenLocked`. No timers other than the 30 ms
deferred `openDailListen`.

**AOD (`modules/mainoff.js` + `panels/mainoff`)**: root `mainoff` (bg `0xff000000`), child panel `PANEL`
(48,108,310,312) holding `TIME_H_S`, `TIME_H_G`, `TIME_M_S`, `TIME_M_G`, sourced from the same `images/HOUR_<d>` and
`images/MINUTE_<d>` sets. On every channel-1 tick it also moves `PANEL` around a fixed origin **(48,108)** by 5 px
(burn-in shift: y-5, x+5, y+5, x-5). The origin is hard-coded, so a reused mainoff layout must put `PANEL` there.

### 2.2 bolt02 - analog + text (`com.QC.bolt02`, alias 60001003)

Analog `QCCLOCK` (hands `hour/min/sec.png`, pivots set by script: hour 20,152; min 22,212; sec 22,253 per layout).
Text labels: `HEART` (bpm; script also moves it `position.y = 240`), `STEPS`, `KCAL`, `WEEK` (`SUN`..`SAT` from
`weekarry_US`), `DATE` (`"MM/DD"`), `Temperature` (`"24°C"`, °F if `unitTemperature == 0`). Buttons `BUT_HEART`
(Heartrate app), `BUT_STEP`, `BUT_KCAL` (ActiveRecord), `BUT_WEATHER` (Weather app). Layout also has `STEP` and
`WEATHER_IMG` images flagged hidden (prop 5) that the script never writes. AOD: `QCCLOCK` only; its `onLoad` data
also carries `Date_01`/`Date_02` keys that **do not exist** in the AOD layout (see section 5). No digit images.

### 2.3 bolt03 - digital, 4 progress gauges, HR, weather (`com.QC.bolt03`, alias 60001004)

| Widget id | Type | Sets | Files requested | Rule |
|---|---|---|---|---|
| `TIME_H_S/G`, `TIME_M_S/G` | image | src | `images/TIME_<d>.png` (one set for hours **and** minutes) | no seconds |
| `APM` | image | `{value}` / `""` | `images/AM.png`, `images/PM.png` | 12 h only |
| `MON_S`, `MON_G` | image | src | `images/NUM_<d>.png` | month `01`..`12` |
| `DAY_S`, `DAY_G` | image | src | `images/NUM_<d>.png` | `01`..`31` |
| `TIME_W` | label | `{value}` txt | `Sunday`..`Saturday` (`weekarry_US`, always English) | |
| `BPM_0/1/2` | image | `{value}` / `""` | `images/NUM_<d>.png`; no reading -> `BPM_0=""`, `BPM_1=BPM_2=images/T.png` | **right-aligned**: <100 blanks `BPM_0`, <10 blanks `BPM_0/1` |
| `STEP`, `CALO`, `BAT` | image | src | `images/STEP_/CALO_/BAT_<0-10>.png` | ceil(pct/10) |
| `ACT` | image | src | `images/ACT_<0-10>.png` | stand hours `ActiveRecord.current_stand_num` 0-24: 0->0, 1-2->1, 3-5->2, 6-8->3, 9-11->4, 12-14->5, 15-17->6, 18-20->7, 21->9, 22-23->10, **24->0** (script bug; `ACT_8` unreachable) |
| `WEATHER_IMG` | image | `{value}` / src | `images/<condition>.png`, `images/not.png` when no data, `images/unknown.png` for an unknown code (**not shipped**) | |
| `WEATHER_1`, `WEATHER_2` | label | `{value}` | min / max temperature + `°C`/`°F`, `"-- "` without data | |
| buttons `ACT_1`, `STEP_1`, `CALO_1` | button | `{ontap}` | ActiveRecord value 5 / 1 / 2 | |
| buttons `BPM`, `WTH` | button | `{ontap}` | `app://com.realthread.Heartrate`, `app://com.realthread.Weather` | |

AOD: `PANEL` at fixed origin (59,119) with `TIME_H_*`, `TIME_M_*` (`images/TIME_`) and label `TIME_W`.

### 2.4 bolt04 - dense digital (`com.QC.bolt04`, alias 60001005)

| Group | Widget ids | Files requested | Notes |
|---|---|---|---|
| Hours | `TIME_H_S`, `TIME_H_G` | `images/TIME_<d>.png` | |
| Minutes | `TIME_M_S`, `TIME_M_G` | `images/M_<d>.png` | separate set: can be drawn any size |
| Seconds | `TIME_S_S`, `TIME_S_G` | `images/S_<d>.png` | |
| AM/PM | `APM` | `{value: images/AM.png / PM.png}` or `""` | |
| Weekday | `WEEK` | `images/0WEEK<0-6>.png` (**no underscore**) | 0 = Sunday |
| Month | `MONTH` | `{value: images/0mon_<1-12>.png}` | **month name image** |
| Day | `DAY_S`, `DAY_G` | `images/NUM_<d>.png` | always 2 digits |
| Heart rate | `BPM_0/1/2` | `{value: images/BPM_<d>.png}`; no reading -> `BPM_0=BPM_1=images/T2.png`, `BPM_2=""` | **left-aligned**: 62 -> `6`,`2`,`""` |
| Steps | `STEP_1..STEP_6` | `{value: images/SMALL_<d>.png}` / `""` | left-aligned, no leading zeros; `T.png` when gated |
| Battery gauge | `BAT` | `images/BAT_<0-10>.png` | ceil(level/10) |
| Battery % | `BAT_1..BAT_4` | `{value: images/BATT_<d>.png, visible, position:{x}}`; `BAT_4 = images/BATT_P.png` (the % sign) | **script moves them**: x = 72/86/100/114 (100 %), 78/92/106 (10-99 %), 86/100 (0-9 %); unused slots `visible:false` |
| Calories | `KCAL_1..5` | `images/COLA_<d>.png`, `T3.png` when gated | |
| SpO2 | `SP_1..4` | `images/SPO_<d>.png`, `SPO_P/SPO_T.png`; moves `SP_4` (x 372/380) | |
| Distance | panels `DIS_PAN`, `DIS_PAN_1` (`hide` toggled) + `DIS1_*`, `DIS2_*` | `images/DIS_<d>.png`, `P.png`, `KM.png`/`MI.png`, `T1.png` | |
| Weather / temp | `WEATHER_IMG`, `DU` (`hide` toggled), `DU_0..DU_13` | condition icons, `images/WEATHER_<d>`, `WTH_<d>`, `WEATHER_T`, `WTH_T`, `WTH_BO`, `T_C/T_CC/T_F/T_FF` | many `position.x` writes |
| Small analog clock | `QCCLOCK` (7,176,150,150) | hands `images/hour.png`, `images/min.png` (layout) | value = ms since midnight |
| Buttons | `BUT_DIS`(3), `BUT_STEP`(1), `BUT_KCAL`(2), `BUT_BPM` (Heartrate), `BUT_WTH_1/2` (Weather), `BUT_SPO` (BloodOxygen) | | |

AOD: `PANEL` at fixed origin (184,270) with `TIME_H_*` (`TIME_`) and `TIME_M_*` (`M_`).

### 2.5 bolt05 - analog + date (`com.QC.bolt05`, alias 60001006)

`QCCLOCK_1` analog with seconds (pivots hour 18,135; minute 18,173; second 13,204), `WEEK` =
`images/0WEEK<0-6>.png`, `DAY_S/DAY_G` = `images/NUM_<d>.png`. No sensors. AOD: `QCCLOCK_1` without second hand.

### 2.6 bolt06 - digital "style picker" (`com.QC.bolt06`, alias 60001007, no AOD)

`TIME_H/M_*` = `images/time_<d>.png`; `TIME_S_*`, `MONTH_1/2`, `DAY_1/2` = `images/num_<d>.png`; `WEEK` =
`images/week_<0-6>.png`; `STEP_2..7` and `CALO_2..5` = `images/digit_<d>.png` with per-digit `position.x`
centring. Five tappable decorative images `YEA_1..5` cycle through `images/a_1..3`, `b_1..3` ... `e_1..3` when the
invisible buttons `IMAGE_1..5` are tapped. Static: `HENG`, `GAN_1`, `STEP`, `CALO` icons.

### 2.7 bolt07 - text clock + stress mood (`com.QC.bolt07`, alias 60001008, no AOD)

Labels (Gilroy fonts): `HOUR`, `MIN` (bare strings `"10"`), `DAY` (`"01"`), `WEEK` (`SUN`..`SAT`). `MOOD` full-screen
image from `pressureRealValue`: `--`/1-29 `Relaxed`, 30-59 `Normal`, 60-79 `Medium`, 80-99+ `Stressed`.

### 2.8 bolt08 - text clock + air quality (`com.QC.bolt08`, alias 60001009, no AOD)

`panel1 {background: images/bg_<level>.png}`, `emote_icon`, textbox `aqiMtx` (`"<aqi>\n<level name>"` from
`strings.bin` `air_1..6`), label `timeLabel` (`"HH:MM"`), label `dayAndWeek` (`"<date> <weekday>"`). Only updates on
the clock tick and `todayWeather`.

### 2.9 bolt47 - analog (user-installed NoiseFit download, `com.QC.bolt47`, no alias, no jsonVersion)

Root panel `bolt47`; `BG_BOX` image; labels `DAY_S`, `DAY_G` (`{value: digit}` text); `QCCLOCK` hands
`images/hour/min/sec.png` (pivots 24,164 / 20,192 / 16,280). Supports an optional `Slide` animation
(`showSlide`, off). No sensors, no timers.

---

## 3. Layout (`.pld`) format as used by faces [C]

`scripts/pld_tool.py` documents the container (`"PLB\0"`, `00 00 01 00`, u32 body length, u32 zlib CRC-32 of the
body, 16 zero bytes, then one root widget record). Records seen in the faces (all little-endian):
`u16 type | u16 len + id | u16 nAttrs (always 0 in faces) | u16 nProps x (u16 prop, payload) | u16 nChildren`.

| Type | Name | Props used by faces |
|---|---|---|
| 0x0f | panel (root and groups) | 0 bg colour u32, 2 bg image str, 5 hidden flag (no payload), 6 rect, 7 u16 |
| 0x0a | image | 0 bg colour, 5 hidden flag, 6 rect, 7 image path str |
| 0x0b | label | 0 bg, 1 text colour (ARGB), 3 font (u16 size + path), 4 align (0x44 centre, 0x41 left, 0x42 right), 6 rect, 7 text |
| 0x0d | textbox | as label + 8 u32 (meaning unknown) |
| 0x04 | button | 0 bg, 1 colour, 3 font, 4 align, 6 rect, 7 text, 10 u32 (=200) |
| 0x08 | clock | 7/8/9 hour/minute/second image, 11 u32 (0), 12/13/14 pivot 2 x i32 |

Notes: colour `0x00d4d0c8` (alpha 0) is the "transparent" background every widget uses, so buttons are invisible
hit areas. Prop 5 marks a widget hidden at start [I: bolt02 `STEP`/`WEATHER_IMG` and bolt04 `DIS_PAN` carry it,
and bolt04's script toggles `DIS_PAN` with `hide`]. Positions written by scripts (`position`) are relative to the
parent panel [I: AOD scripts move `PANEL` with absolute screen numbers while its children keep small local rects].
Fonts seen: `/system/fonts/defaultFont`, `/system/fonts/Gilroy-Bold.ttf`, `/system/fonts/Gilroy-Medium.ttf`.

---

## 4. Unknown container entries recovered (BKDR-131 over the path)

Candidates = every `images/...` literal in the 14 scripts, each non-`.png` prefix plus `0..99`, `00..99` and common
suffixes (`P`, `T`, `T1..T3`, `BO`, `C`, `CC`, `F`, `FF` ...), plus all names already known in any face.

| Face | Hashed (unknown) names | Recovered | Coverage |
|---|---|---|---|
| bolt01 | 60 | 60 | 100 % |
| bolt02 | 0 | - | names all known |
| bolt03 | 36 | 36 | 100 % |
| bolt04 | 150 | 150 | 100 % |
| bolt05 | 24 | 24 | 100 % |
| bolt06 | 37 | 37 | 100 % |
| bolt07 | 0 | - | names all known |
| bolt08 | 0 | - | names all known |
| bolt47 | 0 | - | names all known |

Full image inventories (digits `#`):
- **bolt01**: `0WEEK_#`(0-6), `1WEEK_#`(0-6, unused), `AM`, `PM`, `BAT_#`(0-10), `CALO_#`(0-10), `STEP_#`(0-10),
  `HOUR_#`, `MINUTE_#`, `SECOND_#`, `SMALL_#`(0-9), `Background`, `dial_preview`.
- **bolt03**: `ACT_#`, `BAT_#`, `CALO_#`, `STEP_#` (0-10), `NUM_#`, `TIME_#` (0-9), `AM`, `PM`, `T`, ~37 weather
  icons + `not`, `Background`, `dial_preview` (no `unknown.png`).
- **bolt04**: `0WEEK#`, `1WEEK#` (0-6), `0mon_#`, `1mon_#` (1-12), `TIME_#`, `M_#`, `S_#`, `NUM_#`, `SMALL_#`,
  `BPM_#`, `BATT_#`+`BATT_P`, `COLA_#`+`COLA_P`, `DIS_#`, `SPO_#`+`SPO_P`+`SPO_T`, `WEATHER_#`+`WEATHER_T`,
  `WTH_#`+`WTH_T`+`WTH_BO`, `BAT_#`(0-10), `T`, `T1..T3`, `T_C`, `T_CC`, `T_F`, `T_FF`, `P`, `KM`, `MI`, `AM`, `PM`,
  `hour`, `min`, ~37 weather icons + `not`, `Background`, `dial_preview`.
- **bolt05**: `0WEEK#`, `1WEEK#`, `NUM_#`, `Hour`, `Min`, `sec`, `dian`, `Background`, `dial_preview`.
- **bolt06**: `time_#`, `num_#`, `digit_#`+`digit_p`, `week_#`, `a_1..3` ... `e_1..3`, `background`, `calo`,
  `step`, `gan`, `heng`, `dial_preview`.

---

## 5. What happens if a widget id or an image is missing

- **No face script has any try/catch** (zero `TRY_CREATE` in all 14 modules) [C]. Every data object is built in
  plain JS from system values; nothing reads back from the layout, so building the data cannot throw because of
  our layout [C]. The only possible failure point is the native `page.setData`.
- **Absent widget id**: shipped bolt02 AOD passes `Date_01`/`Date_02` (value `undefined`) in its `onLoad` data,
  but its layout has no such widgets, and that face ships and works [C for the bytes; I that it works]. bolt03
  `WEATHER_IMG` can be set to `images/unknown.png`, which is not in the container. So the native side most likely
  ignores unknown ids and missing files. **Confidence: medium.** Recommendation: keep every id the donor writes,
  with the same widget type, and ship every file it can request (a 1x1 transparent PGF is enough). This removes
  the question entirely.
- **Wrong widget type** is the real risk: e.g. making `BATTERY` an image would get `src = "80%"`. Keep labels as
  labels and images as images.
- Widgets the script never writes (backgrounds, static icons, labels with fixed text) can be added freely.

---

## 6. `app.json` across the faces [C]

| Face | version | jsonVersion | alias | offScreenDial | module / layout |
|---|---|---|---|---|---|
| bolt01 | qxlsdz.2.0.1 | "1" | 60001002 | yes | main / main, mainoff |
| bolt02 | qxlsdz.2.0.1 | "1" | 60001003 | yes | main / main, mainoff |
| bolt03 | qxlsdz.2.0.1 | "1" | 60001004 | yes | main / main, mainoff |
| bolt04 | qxlsdz.2.0.1 | "1" | 60001005 | yes | main / main, mainoff |
| bolt05 | qxlsdz.2.0.1 | "1" | 60001006 | yes | main / main, mainoff |
| bolt06 | v1.0.0 | "1" | 60001007 | no | main / main |
| bolt07 | v1.0.0 | "1" | 60001008 | no | main / main |
| bolt08 | v1.0.0 | "1" | 60001009 | no | main / main |
| bolt47 | qxlsdz.2.0.5 | (absent) | (absent) | no | bolt47 / bolt47 |

All have `"tag":["dial"]`, `"apiLevel":{"min":"2","target":"2"}`, `"icon":"dial_preview.png"`.
Every `offScreenDial` entry is identical: `{"id":"com.QC.mainoff","name":"@mainoff",
"previewImage":"images/dial_preview.png","jsPath":"modules/mainoff.js","xmlPath":"panels/mainoff"}`. The launcher
code we have does not read this block (it only checks `tag[0]` for "offScreenDial"); the AOD consumer is elsewhere
[I]. `alias` in `app.json` only fills `insteDials[id].alias` (default `""`) [C]. The `alias` that
`svc_dial_install` checks (error 6 "bad alias") is the **ffi argument**, which the vendor app sets to
`str(time.time())` (`scripts/dfuture_client.py`); the only user-installed face, bolt47, has no `alias` key.

Template for a new face reusing a jsonVersion-1 donor script:

```json
{
  "id": "com.example.face1",
  "name": "face1",
  "version": "qxlsdz.2.0.1",
  "tag": ["dial"],
  "jsonVersion": "1",
  "apiLevel": {"min": "2", "target": "2"},
  "icon": "dial_preview.png",
  "offScreenDial": [{"id": "com.QC.mainoff", "name": "@mainoff", "previewImage": "images/dial_preview.png",
                     "jsPath": "modules/mainoff.js", "xmlPath": "panels/mainoff"}]
}
```

Keep `jsonVersion` "1" (module must be `modules/main.js`, layout `panels/main.pld`, root panel id `main`). Keep the
version in the `qxlsdz.2.0.x` family (the watch reports `maxVersion qxlsdz.2.0`). Drop `offScreenDial` (and
`mainoff.*`) if no AOD is wanted; bolt06/07/08 ship without it. Omit `alias` like bolt47 and pass a non-empty
alias such as `str(time.time())` to `svc_dial_install`. A `com.example.*` id has not been tested; if
`svc_dial_install` returns 1 ("id"), fall back to `com.QC.<name>` [I].

---

## 7. Recommendations

### Face A - "WED APR 1", giant 10:09, three round readouts (steps, "62 BPM", battery gauge + number)

**Donor: bolt04.** It is the only face with a weekday image, a **month-name image** and day digits, plus heart-rate
digits, step digits and a battery gauge with a % number. bolt01 has no month and no heart rate; bolt03 has a
numeric month and a full-word weekday label.

| Populate with our images | Ids | Files |
|---|---|---|
| Date line | `WEEK`, `MONTH`, `DAY_S`, `DAY_G` | `0WEEK0..6` ("SUN".."SAT"), `0mon_1..12` ("JAN".."DEC"), `NUM_0..9` |
| Time | `TIME_H_S/G`, `TIME_M_S/G` | `TIME_0..9`, `M_0..9` (draw both sets the same size for equal digits) |
| Steps readout | `STEP_1..6` | `SMALL_0..9`, `T.png` (shown when gated); static ring/icon in the background |
| Heart readout | `BPM_0..2` | `BPM_0..9`, `T2.png` (no reading); "BPM" text baked into the background |
| Battery readout | `BAT`, `BAT_1..4` | `BAT_0..10` (arc), `BATT_0..9`, `BATT_P` (% sign) |
| Taps (optional) | `BUT_STEP`, `BUT_BPM` | rects over the readouts |

Keep but hide (put them inside one "junk" panel with the hidden flag, placed off-screen, e.g. 0,600,410,200, and
ship 1x1 transparent images): `TIME_S_S/G` (`S_*`), `APM` (`AM/PM`), `WEATHER_IMG`, `DU`, `DU_0..13`, `SP_1..4`,
`KCAL_1..5`, `DIS_PAN` + `DIS1_*`, `DIS_PAN_1` + `DIS2_*`, `QCCLOCK` (transparent `hour.png`/`min.png`), and the
unused buttons (`BUT_WTH_1/2`, `BUT_SPO`, `BUT_DIS`, `BUT_KCAL`) as 0-size rects. Script-driven `position.x` on
`DU_*`/`SP_4` then moves them inside the off-screen panel only.

Gotchas: (1) `BAT_1..4` get `position.x` = 72..114 from the script, so wrap them in their own sub-panel whose left
edge is offset so that those x values land inside the battery circle (y comes from our rect). (2) Day is always 2
digits ("WED APR 01"). (3) Heart digits are left-aligned. (4) Minutes use a different set from hours; that is a
feature here. (5) AOD: bolt04 `mainoff` uses `TIME_`/`M_` and a fixed PANEL origin (184,270); design the AOD rects
around that or drop the AOD.

### Face B - "Wed 01", big HH, small MM, three tick-mark arc gauges (steps, battery, third)

**Donor: bolt01.** Weekday image + 2-digit day, separate `HOUR_` (big) and `MINUTE_` (small) sets, and exactly
three 11-level progress images (`STEP_`, `BAT_`, `CALO_`). The third gauge is therefore **calories**. No sensor
values are lost by switching designs, and the layout has no script-driven positions.

| Populate | Ids | Files |
|---|---|---|
| "Wed 01" | `WEEK`, `DAY_S`, `DAY_G` | `0WEEK_0..6` (Sun..Sat), `SMALL_0..9` |
| Time | `H_S`, `H_G`, `M_S`, `M_G` | `HOUR_0..9` (big), `MINUTE_0..9` (small) |
| Gauges | `STEP`, `BAT`, `CALO` | `STEP_0..10`, `BAT_0..10`, `CALO_0..10` (arc ticks + icon per level, or icon in background) |
| Optional numbers under gauges | labels `STEPS`, `BATTERY` ("80%"), `CALOR` | system font, set size/colour/align in our layout |
| Taps (optional) | `BUT_STRPS`, `BUT_CALO`, `BUT_DISTAN` | ActiveRecord pages 1/2/3 |

Keep but hide: `S_S`, `S_G` (`SECOND_0..9` as 1x1 transparent, or show them small), `APM` (`AM`/`PM`, only shown
in 12 h mode; make transparent or tiny), `DISTAN` label (hidden flag or empty off-screen rect), any of the three
number labels you do not want. Ship `1WEEK_*` only if you want byte-parity; the script never requests them.
AOD (optional): reuse `mainoff.js` + a `mainoff.pld` whose `PANEL` sits at (48,108) with `TIME_H_S/G`,
`TIME_M_S/G`; it shows the same `HOUR_`/`MINUTE_` images.

### Risks

- `setData` behaviour for unknown ids / missing files is inferred, not tested (section 5). Mitigation: full id set,
  full file set.
- Whether the hidden flag (prop 5) on a panel hides its children, and whether `position` is parent-relative, are
  inferred. The fallback for both is transparent images, which works regardless.
- Image sizes: digit widgets do not scale images [I]; draw each PNG/PGF at its widget's rect size.
- The steps/calories gate key `screen.isScreenLocked` can make the gauges read 0 / `--`; this is donor behaviour
  and cannot be changed without recompiling.
- `com.example.*` ids and the 10-dial slot cap are untested for user installs (the watch already holds 10 faces).
