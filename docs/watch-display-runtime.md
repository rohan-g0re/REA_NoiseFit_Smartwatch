# Noise ColorFit Pro 6 Max — Display, Image, Animation & JS Runtime Capability Sheet

Evidence-based hardware and runtime reference for building UIs on the owner's Noise ColorFit Pro 6 Max (DFUTURE / RT-Thread 4.1.1 / PersimWear OS 1.7.0 / Persimmon v4.1.1, firmware 1.3.2, hardware `Bolt_chn_01`, build 2024-11-26) `[C]` (`watch-dump:logs/system_0.log:170,266-271,490`).

**Sources:** Full watch backup `watch-dump/full-2026-12-21/` (38 `/system/apps/*.prc`, `customPanels.prc`, 10 `/system/widgets/dials/*.dial`, 32 `/system/lib/js/*.js`, `/system/fonts/*`, `/system/images/*`, `/system/etc/boot/init.sh`, `/user/*`, `/logs/*`), NoiseFit 5.4.8 APK (`apk/`), and repo build/sim tooling (`scripts/app_build.py`, `scripts/pld_tool.py`, `scripts/prc_tool.py`, `scripts/face_build.py`, `scripts/watch_sim/`).

**Tags:** **[C]** confirmed directly from watch bytes, bytecode, or logs (file + offset/line cited) · **[I]** inferred (basis stated) · **[?]** unknown / untested on device.

---

## 1. Display

| Property | Value | Tag & Evidence |
|---|---|---|
| Resolution | **410 × 502 px** | `[C]` `system/images/bootloader/powerOn.bin` = 411,640 B (`410×502×2`); `system/lib/js/scrollBar.js@0x30` literals `'410'`,`'502'`; `FactoryTest:480fa147@0x578` `rectTo(410,502)`; every page PLB `[0,0,410,502]` |
| Shape & corner radius | **Rectangle**, **border radius 115 px** | `[C]` `logs/system_0.log:398-399` (`screen_shape : rectangle`, `screen_border_radius : 115`); safe inset at top/bottom edge `d < 115`: `115 - sqrt(115^2 - (115-d)^2)` |
| Panel / driver IC | **Chipone ICNA3311** AMOLED controller (`LCD_ID: DA=33, DB=11, DC=0`) | `[C]` `logs/system_0.log:14-18` (`ICNA3311 initialize!!!`) |
| 2D GPU | **VeriSilicon Vivante VGLite** (`persim using gpu`) | `[C]` `logs/system_0.log:13` (`VGlite Initialization successfully.`), `:397,400` (`set graphics devices:lcd`, `persim using gpu`) |
| Bootloader / phone-dial pixel format | **16-bit LE RGB565** | `[C]` `system/images/bootloader/powerOn.bin` (411,640 B = `410×502×2`; white=`0xffff`, neutral AA greys `0x52aa`/`0xf7be`/`0xdedb` decode neutrally only as LE RGB565); NoiseFit DIY photo dials convert to `Bitmap.Config.RGB_565` (`apk/jadx-out/.../DFutureUpdateDeviceUnitsHandler.java:478`) |
| UI asset & compositing pixel format | **32-bit premultiplied B,G,R,A** (PGF fmt 1 & fmt 6 palettes); UI colours `0xAARRGGBB` | `[C]` 4,110/4,110 system PGFs (§2); PLB `c` props & JS `foreground`/`setFillStyle` (`docs/watch-app-api.md` §5.4). Live scanout buffer depth to ICNA3311 is `[I]` RGB565 (matches `powerOn.bin` & 411 KB/frame PSRAM footprint); exact scanout register config is `[?]` |
| Brightness & tone curve | Linear 0–100 → 0–255 (`50→127`, `53→135`). **Dark greys are lifted on glass** (`#2a2a2a` ≈ 105/255, `#3a3a3a` ≈ 135/255, `#9a9a9a` ≈ white in photos) | `[C]` `logs/system_0.log:318-319,530-531`; `docs/screen-render.md` ("Fidelity against the owner's photos") |
| Always-On Display (AOD) | **Supported** (AMOLED idle mode, separate `offScreenDial` panels, 5 px burn-in pixel shift) | `[C]` `system/widgets/dials/com.QC.offScreenDial.dial` (`tag: ["offScreenDial"]`); `bolt01..05` `modules/mainoff.js` shifts `PANEL` ±5 px on `emqDialTime` ch 1; `system.screen.getAodStatusSync()`/`setAodStatus()`; `logs/crash_4.log:297` (`aod_info.scheduled_switch`) |
| Refresh rate | Native panel Hz not logged `[?]` (ICNA3311 AMOLED supports 60 Hz active / low-Hz AOD `[I]`); live on-watch FPS overlay exists in `system.debug.setFps()` | `[C]` `DevelopersMode:9c1ba413` (`getFps`/`setFps`). App-side frame pacing: `page.requestAnimationFrame` `[C]`; `0x01 anim` runs down to 60 ms (~16.7 fps); `flappy_bird` runs `setInterval(..., 50)` (20 Hz) |

---

## 2. Images (PGF, PNG & the `ui_bubble.png` Diagnosis)

### 2.1 PGF container & every format id across the entire watch backup

PGF header `[C]` (verified on all **4,110/4,110** system PGF blobs across 38 system apps, `customPanels.prc`, 10 system dials, 37 loose app icons, and 48 boot logo frames; **0 parse errors, 0 `hdr[4:20]` non-zero bytes, `n_frames == 1` in all 4,110**):

```
0x00: "PGF\0" | 16 × 0x00 | u32 n_frames (=1) | u32 frame_off (=28)
0x1c: u16 w | u16 h | u16 stride | u8 fmt | u8 lz4
      [u16 ncolors          if fmt in (4, 6)]
      u32 raw_size          (= stride * h + 4 * ncolors)
      [u32 lz4_size         if lz4 == 1]
      payload               (raw LZ4 block without frame header if lz4 == 1; else raw)
stride = ((w + 15) // 16) * 16 * bytes_per_pixel
raw    = pixel_bytes[stride * h]  +  palette[ncolors * 4]  (each palette entry: B, G, R, A)
```

| `fmt` | Total (system) | LZ4 / Raw | Pixel layout | Palette | Alpha & premultiplication | Where used |
|---|---:|---:|---|---|---|---|
| **6** | **3,715** (90.4%) | 3,283 / 432 | 8-bit index (`bpp=1`) | 1–256 × **B,G,R,A** | **Full 8-bit alpha (0..255), strictly premultiplied** (`0` violations across all 3,715 blobs) `[C]` | Default for almost all UI graphics & **609/622 (97.9%) of small icons ≤48 px** |
| **4** | **365** (8.9%) | 314 / 51 | 8-bit index (`bpp=1`) | 1–256 × **B,G,R,255** | **Opaque only** (`min_a == 255` in all 365 blobs) `[C]` | Opaque backgrounds, cards, **all 48 boot logo frames** (`system/images/logo/logo1..48.png`, 333×109, LZ4=1), 6 app icons |
| **1** | **29** (0.7%) | 28 / 1 | 32-bit **B,G,R,A** (`bpp=4`) | None | **Full 8-bit alpha (0..255), strictly premultiplied** (`0` violations across all 29 blobs) `[C]` | True-colour / >256-colour alpha art (e.g. `Timer/images/sure_butn.png` 280×80 raw, `Alarm`, `CallAdress`, `Menuapplication`, 10 dial/panel blobs) |
| **2** | **1** (0.02%) | 1 / 0 | 24-bit 3 B/px (`bpp=3`) | None | **Opaque, no alpha** (`com.realthread.RemoteControl/app.prc@110296`, `images/warning.png`, 96×96, `stride=288`, `raw_size=27648`, LZ4=1) `[C]`; byte order RGB888 `[I]` (mid-row `(247,99,33)` = warning orange-red) | Single occurrence in `RemoteControl` |

**Plain PNGs on the watch:**
- Inside all 49 system `.prc`/`.dial` containers: only **10** raw `\x89PNG` blobs exist, and **0/10 are referenced** by any PLB or JS (`ActiveRecord`×3, `Calculator`×1, `Musicplayer`×2, `Settings`×2, `Weather`×1, `launcher`×1 — unreferenced leftovers) `[C]`.
- Outside containers: `/system/images/bootloader/*.png` (73 PNGs: 4 RGB 165×165 backgrounds + 69 RGBA digits/circles) and `/system/images/emoji/*.png` (162 RGBA PNGs at 28×28 and 32×32) `[C]`. DIY photo watch faces from NoiseFit upload RGB565-quantised PNGs (`system/etc/boot/init.sh` `imageWatchFaceConvention "{\"maxCount\":8,\"imageTypes\":[0]}"`; `DFutureUpdateDeviceUnitsHandler.java:478` + `ExtendToolKt.java:51`) `[C]`.
- Launcher app icon (`app.json` `"icon"`): deployed next to `app.prc`; stock apps use PGF (`31` fmt 6, `6` fmt 4) `[C]`, while our raw PNG icon (`claude_l.png`) also renders `[C]` (`scripts/app_build.py:372`).
- Note: device env reports `etc2` as a capability string, yet **0 ETC2 blobs** exist anywhere on the watch `[C]`.

### 2.2 What `scripts/app_build.py` produces (before vs. after commit `4183fa7`)

| Build | What `app_build.py` puts in `app.prc` for `images/*.png` | Evidence |
|---|---|---|
| **Before `4183fa7`** (e.g. `d10f594`, and the watch backup's `/user/apps/com.claude.usage/app.prc`) | Raw **straight-alpha PNG** verbatim (`0` PGFs; `watch-dump/user/apps/com.claude.usage/app.prc` has `b'\x89PNG': 2`, `b'PGF\0': 0`) | `[C]` `git show d10f594:scripts/app_build.py`; backup `app.prc` |
| **Current `HEAD` (`4183fa7`+)** (`scripts/app_build.py:296-384`) | Converts every `*.png` (except `app.json` launcher `icon`) via `rgba_to_pgf()`: **PGF fmt 6** (≤256 distinct premultiplied BGRA colours, exact, no dithering) else **PGF fmt 1** (32-bit premultiplied BGRA), **LZ4 block** when smaller (`--keep-png` disables). `samples/claude_usage/out/com.claude.usage.prc` now has **61 PGF blobs + 1 PNG icon** | `[C]` `scripts/app_build.py:338-384`; `samples/claude_usage/out/com.claude.usage.prc` |

### 2.3 Diagnosis: why `ui_bubble.png` looked pixelated on the watch

Decoded pixel-by-pixel comparison of `images/ui_bubble.png` (34×30, hash `0xba51ee47`, layout rect `[66, 388, 34, 30]`) across pre-fix (`d10f594`), post-fix (`HEAD` `4183fa7`), and stock small anti-aliased icons:

| Asset | Encoding in `.prc` | Size | Total / Trans (`a=0`) / Semi (`1..254`) / Opaque (`255`) | Low-alpha halo (`1≤a≤15`) | Premul violations (`max(rgb)>a`) | Distinct RGBA / α |
|---|---|---:|---|---:|---:|---:|
| **`d10f594` `ui_bubble.png`** (broken build seen on watch) `[C]` | Raw **straight-alpha PNG** (1,506 B) | 34×30 | 1,020 / 580 / **360** / 80 | **146** (top: `(255,255,255,1)`×43, `(…,2)`×31, `(…,3)`×25, `(…,4)`×21) | **327** | 168 / 112 |
| **`HEAD` (`4183fa7`) `ui_bubble.png` in `com.claude.usage.prc`** `[C]` | **PGF fmt 6**, LZ4=1, stride 48 (814 B) | 34×30 | 1,020 / 710 / 205 / 105 | 16 (`(4,4,4,4)`..`(14,14,14,15)`) | **0** | 60 / 60 |
| Stock `Calculator/images/Combined-Shape.png` `@21104` `[C]` | **PGF fmt 6**, LZ4=1, stride 32 (258 B) | 26×27 | 702 / 517 / **45** / **140** | **0** | **0** | 19 / 19 |
| Stock `Calculator/images/Fill-4.png` `@21364` `[C]` | **PGF fmt 6**, LZ4=1, stride 32 (294 B) | 20×20 | 400 / 140 / **94** / **166** | **0** | **0** | 16 / 16 |
| Stock `Timer/images/yes.png` `@207776` `[C]` | **PGF fmt 6**, LZ4=1, stride 48 (298 B) | 36×36 | 1,296 / 1,016 / **100** / **180** | **0** | **0** | 17 / 17 |
| Stock `Timer/images/timercancel.png` `@201008` `[C]` | **PGF fmt 6**, LZ4=1, stride 48 (407 B) | 40×40 | 1,600 / 1,046 / **197** / **357** | **0** | **0** | 18 / 18 |
| Stock `Settings/h=0159f011` `@2033196` `[C]` | **PGF fmt 6**, LZ4=1, stride 48 (294 B) | 35×26 | 910 / 547 / **49** / **314** | **0** | **0** | 18 / 18 |

**Root causes:**
1. **Primary — Straight-alpha PNG composited as premultiplied (or alpha-cut) `[C bytes / I blitter]`:** `d10f594` shipped a raw straight-alpha PNG containing **327 pixels where `RGB > alpha`**, including **146 faint halo pixels with `RGB=(255,255,255)` and `alpha=1..15`**. Persimmon/VGLite expects premultiplied PGF pixels (`out = src_rgb + dst*(1 - src_a)`): fed straight-alpha `(255,255,255,1)` on a black background, `src_rgb` adds **full-intensity `(255,255,255)`** regardless of `a=1`, blowing out the entire 360-pixel anti-alias + ringing skirt into a thick, chunky, jagged white blob.
2. **Secondary — `Image.LANCZOS` ringing `[C bytes]`:** LANCZOS downsampling in the pre-`4183fa7` `make_art.py` created 146 low-alpha ringing pixels (`a=1..15`) and 40 noisy RGB shades around a 34×30 shape.
3. **Tertiary (still relevant in `HEAD` `4183fa7`) — Thin stroke + panel dark-grey lift `[C bytes + photos]`:** Commit `4183fa7` fixed causes 1 & 2 (PGF fmt 6 premultiplied + 8× `BOX` filter → 0 premul violations, 60 colours). However, `HEAD`'s 2.4 px stroke still has **205 semi-transparent vs 105 opaque pixels** (2:1 semi-to-opaque, incl. 16 pixels at `a=4..15`), whereas stock 26–40 px icons have **1:1.8 to 1:3 semi-to-opaque** and **378/609 (62%) have zero pixels at `1 ≤ a ≤ 15`** (268/609 use clean ~16-step alpha: `0, 16, 32, …, 239, 255`). Because the AMOLED panel lifts dark greys (§1), keeping `a=1..15` fringe pixels and thin strokes still looks fuzzier/fatter on glass than stock icons.

### 2.4 Exact recipe for crisp stock-grade small icons

1. **Draw at exact 1:1 widget rect size** (`imagebox` does not scale; it centres and clips to rect `[I]` `docs/screen-render.md`).
2. **Author at 4×–8× supersampling in a single solid RGB** with stroke width **≥ 3.0–3.5 px** (so the core has a solid opaque spine, targeting ≥ 1.5:1 opaque-to-semi pixels like stock icons).
3. **Downsample alpha with `Image.BOX` (area coverage)** — never `LANCZOS` or `BICUBIC` (both ring). Keep constant RGB across all pixels and put coverage in alpha only.
4. **Clamp ultra-low fringe alpha (`a < 16 → 0`, optional 16-level alpha quantisation)** to match stock icons (`0, 16, 32, …, 239, 255`) and avoid AMOLED dark-grey lift on faint edge pixels.
5. **Pack as PGF fmt 6 (8-bit index + premultiplied B,G,R,A palette, `stride = align16(w)`, LZ4=1)** — automatic in current `scripts/app_build.py` (never pass `--keep-png` for in-app icons). For multi-colour images >256 colours, either quantise cleanly to ≤256 premultiplied colours (fmt 6) or let `app_build.py` emit lossless **PGF fmt 1** (32-bit premultiplied BGRA, LZ4=1).

---

## 3. Animation

Six distinct animation mechanisms exist across stock firmware `[C]`:

| Mechanism | PLB / JS API | Stock examples | Capabilities & limits |
|---|---|---|---|
| **1. Bootloader raw splash** | `/system/images/bootloader/powerOn.bin` | Static Noise logo before PersimWear starts `[C]` | Raw 410×502 LE RGB565; firmware bootloader only |
| **2. `0x01` `anim` (`animatedImage`) widget** | PLB type `0x01`: `prop 7` (flag `e`: auto-loop `[I]`), `prop 8` (`u32`: frame interval ms), `prop 9` (`l`: list of PGF paths), attr `bindend` (completion handler). Runtime `setData`: `{id: 'start'}` or `{id: {value: 'start'\|'stop'\|['images/...'], interval: ms, index: 0, hide: bool}}` | **45 instances** across system apps `[C]`: **SpO2** (`BloodOxygen` `check.pld`: 48 frames `spo2_00000..00047.png` @ 100 ms); **spinners** (`BTheadset`/`Musicplayer`: 22 frames `loading0000..0021.png` @ 150 ms); **BreathingTraining** (two `animatedImage` alternating via `bindend` `onBreathingAnimatedEnd`); **Heartrate** (18 frames @ 170 ms); **DrinkWater** (48 frames @ 100 ms); **FindPhone** (40 frames @ 100 ms); **flappy_bird** (3-frame bird @ 200 ms) | Native frame-sequence player, zero JS per-frame overhead. Intervals observed: **60–1,000 ms** (up to 48 frames in stock apps). Frame list & interval can be set dynamically in `setData` (`BreathingTraining:6c6a9011`) |
| **3. `pm.createAnimator` + `matrix()`** | **Slide/translate form:** `pm.createAnimator(ms).direction('normal'\|'reverse'\|'alternate'\|'alternate-reverse').timing('ease-in'\|'ease-out'\|'ease-in-out').interpolator('linear'\|'accelerate'\|'negexp'\|'bounce'\|'anticipate').bind(id).translateX(px)\|.translateY(px)\|.x(px)\|.y(px)\|.repeat(n)\|.finished(cb).start()` <br>**Keyframe transform form:** `pm.createAnimator().duration(ms).bind(id).keyframes({from:{transform: matrix().scale(s,s).rotate(deg)}, to:{...}}).finished(cb).start()` (also `.reverse()`) | **5 files** `[C]`: `launcher` arc-menu slide (`c6fa9024@0x510`, 300 ms), drawer follow-touch (`9abe8191@0x228`), charging shake (`9c1ba413@0x3af8`, 50 ms `alternate` `repeat(2)`); **WhackMole** mole pop-up `translateY` (`327fcfcf@0x788,@0x970`); **BreathingTraining** smooth petal scale+rotate (`3dfd0f37@0x128,@0x270`) | Hardware-accelerated GPU property/affine animation; no per-frame JS work. `matrix()` is a native global supporting `.scale(sx, sy)` and `.rotate(deg)` `[C]` |
| **4. `page.requestAnimationFrame(cb)` + Canvas 2D** | `page.requestAnimationFrame(function (tsMs) { ... })` driving eased `pm.createCanvasContext` draws | **4 apps** `[C]`: **BloodOxygen** (`3dfd0f37@0x1e8,@0x230`), **BreathingTraining** (`4db336c3@0x938,@0x980`), **OnekeyHealthQuery** (`3dfd0f37`), **Pressure** (`ee9db555`) | Native method on `Page`; passes monotonic ms timestamp `tsMs` to callback; used for smooth 1,000 ms eased arc rings |
| **5. JS `setInterval`/`setTimeout` + `setData` / Canvas** | Swapping `imagebox` paths, widget rects/positions, or redrawing a `canvas` | **Boot logo animation** (`launcher/pages/startUpAnima/startUpAnima.pld` + `.js@0x3d8,@0x458`): `setInterval(fn, 80)` cycles 48 PGF fmt-4 frames `internal://images#logo/logo1..48.png` onto `imagebox` `animateImg` (12.5 fps, 3.84 s) `[C]`. **Sport 3-2-1-GO countdown** (`Sport:71e50c2f@0x418,@0x468`): `setInterval(fn, 1000)` swaps `sport_count_down_3/2/1/0.png` + `label1`, then `setTimeout(toNewMovingPage, 100)` shows `sport_GO.png` `[C]`; Sport swim-stop ring (`Sport:47b74ce3`) + **Timer** ring (`timing.js`): `setInterval(fn, 100)` redrawing canvas arc `[C]`. **flappy_bird** (`9c1ba413`): `setInterval(fn, 50)` fall physics, `setInterval(fn, 150)` pipes `[C]` | Flexible, works on any widget; keep frame updates lightweight (≤20 Hz) to avoid starving UI thread |
| **6. Transitions, `PanelPlus` & marquee** | `pm.transitions({enterAnim, exitAnim, zoomAnim, duration})` (`require('transitions')`: `fade-in`, `zoom-in/out`, `zoom-fade-out`, `slide-in/out-left/right`); `PanelPlus` (`0x1b`) scroll/press `scale`+`opacity` (`Sport:b06d90fe`, `Settings:6706bafb`, `launcher:84d743a5`); `label` marquee `scroll: {pitch: 2, time: 1}` | Page/app launches, Settings button press (`scale: 0.96`), launcher/Sport card scroll (`scale: 0.8, opacity: 0.2`), long titles `[C]` | Built-in native transitions & scroll-linked effects |

**No Lottie / GIF / video player widget** exists in any of the 607 PLBs or 618 JS snapshots `[C]`.

**Timer granularity evidence `[C]`:**
- `setTimeout`: used down to **`1 ms`** (`launcher:9ed221cf`, `Sport:9bdab3ed`), `3 ms`, `5 ms`, `10 ms`, `30 ms`.
- `setInterval`: used down to **`50 ms`** (20 Hz, `flappy_bird`), **`80 ms`** (12.5 Hz, boot logo), **`100 ms`** (10 Hz, `Timer`, `Sport`).
- `0x01 anim` `prop 8`: used down to **`60 ms`** (~16.7 fps, 2 stock widgets), `70 ms`, `80 ms`, `83 ms` (~12 fps), typical `100–200 ms`.
- `system.schedule.set({timeout, callback, repeat})`: **seconds** (`logs/system_0.log:516,518`, `ui_track.log:40`: `timeout [2]`, `[10]`, `[57]`, `[3600]`).
- For VSync-smooth drawing, prefer `page.requestAnimationFrame` or `pm.createAnimator` over tight `setInterval`.

---

## 4. Drawing & Fonts

### 4.1 Canvas 2D API (`0x05 canvas` + `pm.createCanvasContext(widgetId, page)`)

Exhaustive scan of all **37** system JS files calling `pm.createCanvasContext` (every exact `ctx.<method>` call and arity verified from bytecode `[C]`):

| Method | Signature | Calls | Notes & Citation |
|---|---|---:|---|
| `ctx.setFillStyle` | `(color: '#RRGGBB' \| '#AARRGGBB' \| u32)` | 65 | Sets colour for **both** `fill()` and `stroke()` (`ActiveRecord:9c1ba413`, `Timer:timing.js`, `FactoryTest:480fa147`) `[C]` |
| `ctx.setLineWidth` | `(px: number)` | 49 | Stroke width in px (`ActiveRecord:9c1ba413`, `Timer:timing.js`) `[C]` |
| `ctx.setLineCap` | `('round')` | 47 | Line end cap (`ActiveRecord:9c1ba413`, `Timer:timing.js`) `[C]` |
| `ctx.arc` | `(cx, cy, rx, ry, startDeg, endDeg)` | 34 | **6 arguments**; elliptical radii `rx, ry` and angles in **degrees** (`Timer:timing.js@0x1980+34`, `ActiveRecord:9c1ba413`) `[C]` |
| `ctx.moveTo` | `(x, y)` | 33 | Sets path / rect / text origin (`ActiveRecord:9c1ba413`, `FactoryTest:480fa147`, `Sport:76df488c`) `[C]` |
| `ctx.lineTo` | `(x, y)` | 19 | Line segment (`ActiveRecord:9c1ba413`, `Heartrate:3dfd0f37`) `[C]` |
| `ctx.rectTo` | `(w, h)` | 13 | **2 arguments** (relative width/height from `moveTo(x, y)` — **not** `rect(x,y,w,h)`!) (`FactoryTest:480fa147@0x578+84`) `[C]` |
| `ctx.stroke` | `()` | 23 | Strokes current path using `setFillStyle` colour (`ActiveRecord:9c1ba413`, `Timer:timing.js`) `[C]` |
| `ctx.fill` | `()` | 13 | Fills current path / `rectTo` / `text` (`FactoryTest:480fa147`, `Pressure:e5e17185`, `Sport:76df488c`) `[C]` |
| `ctx.scale` | `(sx, sy)` | 1 | 2D scale transform (`Sport:76df488c@10248+40`: `scale(2, 2)`) `[C]` |
| `ctx.rotate` | `(deg)` | 1 | 2D rotation in **degrees** (`Sport:76df488c@10248+62`: `angle = 90`) `[C]` |
| `ctx.setFontSize` | `(px)` | 1 | Font size for `ctx.text()` (`Sport:76df488c@10248+48`: `setFontSize(17)`) `[C]` |
| `ctx.text` | `(str)` | 1 | Text path at `moveTo(x, y)`, rendered by `fill()` (`Sport:76df488c@10248+68..82`) `[C]` |
| `ctx.draw` | `()` | 55 | Commits drawn buffer to the `canvas` widget; always called last `[C]` |

- **Anti-aliasing:** Canvas runs on Vivante VGLite (`logs/system_0.log:13,400`), so vector arcs/lines are hardware anti-aliased `[I]`.
- **NOT observed anywhere in all 618 system snapshots (`0` occurrences `[C]`):** `beginPath`, `closePath`, `bezierCurveTo`, `quadraticCurveTo`, `arcTo`, `fillRect`, `strokeRect`, `clearRect`, `drawImage`, `fillText`, `strokeText`, `measureText`, `createLinearGradient`, `createCircularGradient`, `createRadialGradient`, `addColorStop`, `clip`, `save`, `restore`, `setStrokeStyle`, `setLineJoin`, `setLineDash`, `setGlobalAlpha`, `setShadow`, `translate`, `transform`, `clear`. Do not assume any of these exist `[?]`.

### 4.2 Transforms, opacity, gradients, clipping & caching outside Canvas

| Feature | Support | Tag & Evidence |
|---|---|---|
| Image rotate / scale | **Yes** via: (a) `pm.createAnimator` `keyframes` + `matrix().scale(sx,sy).rotate(deg)` (`BreathingTraining:3dfd0f37@0x128`), (b) `clock` (`0x08`) hand images around `hourPivot`/`minutePivot`/`secondPivot` (`bolt02/04/05/47`), (c) `PanelPlus` (`0x1b`) `scale` (`0.8`, `0.96`, `scaleProStart: 1.1`), (d) Canvas `ctx.scale`/`ctx.rotate`. Static `setData({img:{rotate:...}})` on plain `imagebox` is untested `[?]` | `[C]` for (a)–(d) |
| Opacity | **Per-pixel 8-bit alpha** in PGF fmt 6/1 and `#AARRGGBB` colours; **widget opacity** via `PanelPlus` (`0x1b`) `{opacity: 0.2}` and `{progress: {opacity: {start, end}}}` (`Sport:b06d90fe`, `Settings:6706bafb`, `launcher:84d743a5`); page fade via `pm.transitions` `fade-in`/`zoom-fade-out` | `[C]` |
| Gradients | **No native gradient API** in PLB, `setData`, or Canvas (`0` hits in 618 snapshots). Stock apps pre-render all gradients/glows as PGF images (`customPanels.prc` `card_bg_images/*.png`, `Sport` `BOBackground.png`, pill buttons) | `[C]` |
| Clipping & rounded corners | Children clip to parent (`listctrl`/`card`/panel); screen clips to `410×502 r=115`; **`borderRadius`** supported via `setData` on `imagebox` (9 files: `Calculator`, `Settings`, `Sport`, `FactoryTest`). No canvas `clip()` or arbitrary mask path observed `[?]` | `[C]` |
| Off-screen render cache | `setData({panel: {snapshot: false/true, snapshotFormat: 0, panelTransparent: false}})` used by `launcher` (`9c1ba413`, `9abe8191`) during zoom/drawer animations | `[C]` |

### 4.3 Fonts (`/system/fonts/`, `fonts.xml`) & text measurement

- **Scalable TrueType vector engine `[C]`:** All **16** files in `/system/fonts/` are TrueType outline fonts (`glyf` table present, **0** bitmap tables `EBDT`/`EBLC`/`sbix`/`CBDT`). System PLBs use **51 distinct pixel sizes from 8 px to 190 px** `[C]`, and `com.claude.usage` renders **224 px** live on the watch `[C]`. Any integer pixel size works.
- **Default fallback chain (`/system/fonts/fonts.xml`) `[C]`:** `/system/fonts/defaultFont` resolves in order through: `Gilroy-Medium.ttf` → `Gilroy-Bold.ttf` → `Gilroy-Heavy.ttf` → `Gilroy-Light.ttf` → `Gilroy-Regular.ttf` → `HONORSansCN-Medium.ttf` → `HONORSansTC-Medium.ttf` → `LEELAWUI.TTF` → `NotoSansThai-Condensed.ttf` → `HONORSansCondensed-M.ttf` → `Hindi-Font.TTF` → `TiroDevanagariHindi-Regular.ttf` → `defaultFont.emoji` (backed by 162 PNGs in `/system/images/emoji/` at 28 px and 32 px).
- **Per-app `values/fonts.xml`:** 24/38 system apps declare `/system/fonts/HONORSansCondenseddigit-Regular`; apps may also bundle a `.ttf` inside their `.prc` (e.g. `launcher` `fonts/Gilroy-Medium.ttf`) `[C]`.

| Font file (`/system/fonts/`) | Size | Glyphs | Scripts / Coverage (`cmap`) `[C]` |
|---|---:|---:|---|
| `Gilroy-{Light,Regular,Medium,Bold,Heavy}.ttf` (5 weights) | 127–147 KB each | 556 | ASCII (95), Latin Ext (193), Cyrillic (94), Punct/Sym (48) |
| `HONORSansCondenseddigit-Regular.ttf` | 4 KB | 78 | Condensed digits + basic ASCII (71) |
| `HONORSansCondensed-M.TTF` | 161 KB | 1,177 | ASCII (95), Latin Ext (270), Cyrillic (130), Punct/Sym (164) |
| `HONORSansCN-Medium.ttf` / `HONORSansTC-Medium.ttf` | 158 / 89 KB | 1,230 / 859 | ASCII, Latin Ext, Cyrillic, Punct/Sym (295/172), **CJK stripped** (only 2–3 glyphs!), 6 emoji |
| `TiroDevanagariHindi-Regular.ttf` / `Hindi-Font.TTF` | 415 / 61 KB | 1,388 / 214 | Devanagari (128) / Kruti Dev 010 legacy Hindi |
| `LEELAWUI.TTF` / `NotoSansThai-Condensed.ttf` | 160 / 47 KB | 1,023 / 237 | Thai (87) + Latin |
| `NotoNaskhArabic-Regular.ttf` / `HONORSansArabicUI-M.ttf` | 245 / 162 KB | 1,616 / 750 | Arabic (394 / 293) |
| `ASCII.ttf` (Open Sans Hebrew Regular) | 34 KB | 307 | ASCII (95), Latin Ext (101), Punct/Sym (18) |

- **Text measurement API:** **None** (`measureText` / `getTextWidth` = `0` hits across all 618 snapshots `[C]`).
- **Stock workaround `[C]`:** Set `automatic: true` when updating a `textbox` (`0x0d`) or `label` (`0x0b`), then read back its laid-out bounding box with **`this.getData(widgetId, 'rect')`** (returns `{x, y, width, height}` — used in `BloodOxygen`, `Sleep:9c1ba413`, `DailyBrief`, `DevelopersMode`, `Timer`).

---

## 5. JS Engine & Runtime Limits

### 5.1 JerryScript build & language surface

| Item | Value | Tag & Evidence |
|---|---|---|
| Engine & snapshot | **JerryScript commit `d08b46d1`** (2018-09-24), **snapshot v17** (`JRRY`, version `17`) | `[C]` all **618/618** system snapshots (`docs/jerry-toolchain.md`) |
| Header `global_flags` | **`0x100`** (`FOUR_BYTE_CPOINTER`, 530 files) or **`0x101`** (`+HAS_REGEX_LITERAL`, 88 files). Loader rejects `0x000` (2-byte cpointer) | `[C]` 618/618 snapshots; `docs/jerry-toolchain.md` §2 |
| Syntax profile & build opts | **ES5.1 syntax** (`0` arrow/class/let/const/template opcodes in 618 files), **float64 numbers**, **no line info**, **non-static**, **strict mode** (`jerry-snapshot generate --strict`) | `[C]` `docs/jerry-toolchain.md` §1–3; byte-exact rebuilds of `shutdownGPS.js` & `systemStorage.js` |
| Builtins confirmed present | `JSON`, `Date`, `RegExp` (88 files), `Math`, `Number`, `String`, `Array`, `Object` (`keys`, `defineProperty`, `create`, **`Object.assign`** in 7 stock dials), **`eval()`** (`Calculator:4a66def9` `EVAL` opcode — JS parser IS compiled in!), **`Uint8Array`** (`BBCNews:49be85ef@0x718`), **`Int8Array`** (`Sport:76df488c`), `parseInt`, `parseFloat`, `isNaN`, `isFinite`, `decodeURIComponent`, `decodeURI`, `escape`, `Error` | `[C]` bytecode scan of all 618 system snapshots |
| Builtins absent (`0` hits) | `Promise`, `Symbol`, `Map`, `Set`, `WeakMap`, `WeakSet`, `Proxy`, `Reflect`, `ArrayBuffer`, `DataView`, `Function`, `globalThis` | `[C]` 0/618 snapshots (do not rely on them) |
| Runtime globals | `App`, `Page`, `require`, `module` (`.exports`), `pm`, `app`, `systemStorage` (sync), **`localStorage`** (`getItem`/`setItem`, `BBCNews:49be85ef` + `logs/system_0.log:403`), `console` (`log`/`dir`/`error`/`info`), `setTimeout` (optional 3rd debug-name arg), `clearTimeout`, `setInterval`, `clearInterval`, `GetApp` (`Sport`), `dial`, `URI`, `matrix` (`BreathingTraining`) | `[C]` bytecode scan & `system_0.log` |

### 5.2 Hardware memory pools & observed container ceilings

| Resource | Exact value / Observed max | Tag & Evidence |
|---|---|---|
| **JerryScript JS heap** | **3,145,688 B (3.00 MiB)** — with launcher idle: 1.60 MB allocated, 1.66 MB peak (**~1.49 MB headroom**) | `[C]` `logs/crash.log:241-253` (`js heap show`) |
| **Persimmon UI heap** | **8,716,280 B (8.31 MiB)** — with launcher idle: 5.28 MB used, 6.11 MB peak (**~2.6–3.4 MB headroom**) | `[C]` `logs/crash.log:254-258` (`pm ui show`) |
| Combined `[ui]` pool / `persim` thread stack | `11,861,968 B` (11.31 MiB) / **`48 KiB`** (`0xc000`, 12% peak used); `js_async` stack `8 KiB` | `[C]` `logs/crash.log:224,297,306` |
| Other RT-Thread heaps | `c++`: 2.00 MiB · `sys`: 2.00 MiB · `kernel`: 328 KiB | `[C]` `logs/crash.log:225-227` |
| Max `.prc` size (stock) | **5,342,840 B** (`com.realthread.BreathingTraining`, 155 entries) | `[C]` backup survey (hard firmware cap `[?]`) |
| Max entries in one `.prc` (stock) | **877 entries** (`com.realthread.Sport`, 4,420,420 B) | `[C]` backup survey (hard cap `[?]`) |
| Max single JS snapshot / literals (stock) | **34,876 B / 687 literals** (`com.realthread.Settings:e739211c`); max literal table **11,598 B** (`launcher:0a2e9022`); always 1 top-level func | `[C]` 618-snapshot survey (note: 16-bit literal encoding supports >255 literals via `full_lit_enc`, `scripts/snap_disasm.py`) |

### 5.3 `/system/lib/js` module list (all 32 preinstalled SDK snapshots `[C]`)

| Category | Modules (filename = `require('<stem>')`) |
|---|---|
| UI / Navigation / Input | `mvvm` (9.4 KB), `touch` (1.2 KB), `transitions` (2.0 KB), `pageAnimator` (1.1 KB), `scrollBar` (1.0 KB), `titlePanel` (5.0 KB), `promptPage` (2.2 KB), `warnPage` (6.7 KB), `popupPriority` (4.0 KB), `filterEncoder` (0.9 KB) |
| Device / Sensors / Audio | `hardware` (4.9 KB), `cfgm` (1.5 KB), `vibratorModule` (3.4 KB), `sensor` (16.7 KB), `sensorControl` (7.9 KB), `shutdownGPS` (0.2 KB), `PlayerManagement` (10.8 KB), `RingtoneMgn` (9.6 KB), `musicControl` (8.3 KB), `musicGlobalData` (1.2 KB) |
| Comms / Storage / Data | `mobileConnection` (3.4 KB), `systemStorage` (0.7 KB), `weatherModule` (5.4 KB), `globalData` (0.2 KB) |
| Formatting / Utils / Debug | `timeFormat` (0.8 KB), `unitConversion` (1.7 KB), `util` (2.2 KB), `common` (0.3 KB), `assert` (3.6 KB), `jTest` (0.4 KB), `qcConsoleLog` (0.4 KB), `qcCustomLog` (5.7 KB) |

### 5.4 Page, router & module path rules `[C]`

- **Container paths:** Relative, no leading `/`, hashed with BKDR-131 (`docs/prc-format.md` §6): `app.js`, `app.json`, `pages/<P>/<P>.js` + `.pld`, `panels/<name>.pld`, `modules/<m>.js`, `service/<s>.js`, `images/<name>.png` (PGF payload), `values/strings.bin`, `values/fonts.xml`.
- **Pages & router:** `App({ page: 'pages/<P>/<P>' })`, `pm.navigateTo('pages/<P>/<P>')` or `pm.navigateTo({url, value})`, `pm.redirectTo(...)`, `pm.navigateBack([data])`, `pm.closePage('<shortName>')`, `pm.showFloatPage({url, res, value, index})`, `pm.hideFloatPage('<name>')`. 334/339 stock page paths follow 3-segment `pages/<dir>/<stem>` (directory and stem normally match; `FactoryTest` has 1 case-differing path `pages/Megaphone_Test/megaphone_test`). `pm.getPageName()` / `closePage()` use the short page name (root id).
- **Module `require()`:** Bare name → `/system/lib/js/<name>.js`; dotted `system.*`/`service.*` → native firmware module; `modules/<x>` → app-local snapshot (must return an object via `module.exports = {...}` — returning non-object raises `"Module invalid"` on the watch `[C]` commit `f219b97`).
- **Cross-container resource URIs:** `internal://system.apps#<id>/app.prc`, `internal://user.apps#<id>/app.prc`, `internal://widgets#panels/customPanels.prc`, `internal://images#<subpath>`, `internal://fonts#<file>`, passed as the 2nd arg to `setData(obj, prcUri)` or `pm.getResString(key, prcUri)`.

---

## 6. Practical UI Authoring Checklist

| To make UI X on this watch… | Do Y |
|---|---|
| **Crisp small icon / glyph** (≤48 px) | Draw 1:1 to its `imagebox` rect at 4×–8× SS in one RGB, stroke ≥ 3–3.5 px, downsample alpha with **`Image.BOX`** (never LANCZOS), clamp `a < 16 → 0`, let `app_build.py` pack as **PGF fmt 6** (premultiplied BGRA palette, LZ4). Never ship raw straight-alpha PNGs inside `.prc` (only `app.json`'s launcher icon stays PNG). |
| **Full-bleed / rounded-corner layout** | Target `410×502`, keep text/controls clear of the **115 px corner radius** (≥ 40 px top/bottom margin, ≥ 24 px side margin). Remember dark greys lift brightly on glass (`#161616`–`#2a2a2a` read as medium-dark grey). |
| **Gradients, shadows, glows, pill buttons** | Pre-render as PGF (fmt 6 if ≤256 premul colours, else fmt 1) — there is no native gradient/shadow API. |
| **Typography & dynamic sizing** | Use `/system/fonts/defaultFont` (Gilroy-Medium + fallbacks) or explicit `/system/fonts/Gilroy-{Light,Regular,Medium,Bold,Heavy}.ttf` at **any integer px size** (8–224+ px). Avoid CJK (stripped). To measure wrapped height/width at runtime, set `automatic: true` then call `this.getData(id, 'rect')`. |
| **Spinner / frame-by-frame icon animation** | Use a PLB **`0x01` `anim`** widget (`prop 8` = 80–150 ms, `prop 9` = PGF fmt 6 frames, `prop 7` = true to loop, or `bindend` for one-shot). Start/stop via `setData({id: {value: 'start'\|'stop', index: 0}})`. |
| **Smooth slide, bounce, scale, or rotate** | Use **`pm.createAnimator(ms)`** (`translateX`/`translateY`/`x`/`y` with `timing`/`interpolator`, or `.keyframes({from:{transform: matrix().scale(s,s).rotate(deg)}, to:...})`) — GPU-accelerated, no JS frame loop. |
| **Dynamic rings, gauges, progress arcs, bars** | Put a **`0x05` `canvas`** widget in the `.pld`, draw with `pm.createCanvasContext(id, this)` using only the 14 confirmed methods (`setFillStyle`, `setLineWidth`, `setLineCap('round')`, `arc(cx,cy,rx,ry,startDeg,endDeg)`, `moveTo`, `lineTo`, `rectTo(w,h)`, `scale`, `rotate`, `setFontSize`, `text`, `stroke`, `fill`, `draw`). Animate with **`page.requestAnimationFrame(cb)`** or `setInterval(fn, 100)`. |
| **Dynamic rows / reusable cards** | Declare a `panels/<name>.pld` template and instantiate it via `setData({containerId: {panel\|list\|card: {items: [{xml: 'panels/<name>', items: [{...}]}]}}})`. |
| **Watch JS that never crashes at load** | Write strict **ES5.1** (`var`, `function`, no `let`/`const`/arrows/templates/`Promise`), wrap each module in `(function(){ ...; module.exports = {...}; return module.exports; })();`, compile with `jerry-snapshot generate --strict` (v17, flags `0x100`/`0x101`), stay well inside the **~1.5 MB JS / ~2.6 MB UI heap headroom**, and verify with `scripts/watch_sim.py --engine jerry --compile-check`. |
