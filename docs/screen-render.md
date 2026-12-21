# Offline screen renderer (`scripts/screen_render.py`)

Shows what an on-watch page or watch-face panel looks like, as a 410 x 502 PNG, straight from the packaged
files. No watch, no Bluetooth, no photo from the owner. It also prints a text dump of the screen (JSON lines), so an
agent can reason about a layout without looking at an image.

Needs Pillow. Everything else is stdlib plus `scripts/pld_tool.py` (layout parser) and `scripts/prc_tool.py` (CR
container parser). Run it with `python -I`.

Tags: **[C]** taken directly from the file format or checked against a photo of the watch. **[I]** an assumption
that no real-device render has confirmed yet.

## Commands

```
python -I scripts/screen_render.py render INPUT [--panel NAME] [--data ID[.PROP]=VALUE ...] [--data-json FILE|JSON]
                                   [--boxes] [--scale N] [--show-hidden] [--time HH:MM[:SS]] [--res PATH] -o OUT.png
python -I scripts/screen_render.py list INPUT [--panel NAME] [--layouts-only] [--images] [--data ...]
python -I scripts/screen_render.py --selftest
```

`INPUT` can be any of these:

| Input | Example |
|---|---|
| CR container (`.prc` app, `.dial` face) | `samples/claude_usage/out/com.claude.usage.prc`, `watch-dump/system/apps/launcher/app.prc`, `assets/dials/com.QC.bolt02.dial`, `samples/faces/out/copper.dial` |
| `prc_tool.py unpack` output dir (files with names, or `%08x.bin`) | `assets/dials/bolt01` |
| App source tree (`pages/<p>/<p>.layout.json` + `images/*.png`) | `samples/claude_usage` |
| Face source dir (`main.json` + `images/*.png`) | `samples/faces/copper` |
| One layout (`.pld` or layout `.json`) | `samples/claude_usage/pages/main/main.layout.json`, `assets/dials/bolt01/panels/main.pld` (its images are looked up in the enclosing app or face dir) |

**`--panel`** picks the layout. It accepts the full name (`pages/days/days.pld`), the short name (`days`, `mainoff`),
the root widget id, or the 8-hex name hash. With no `--panel` the tool tries `pages/mainWindow`, `pages/main`,
`panels/main`, then the face's own panel (`panels/bolt47`), then the first page. To see what a file contains, run
`list --layouts-only`. Layout names inside a container are hashed (BKDR-131). The tool recovers them from
prc_tool's dictionary, or from the layout's root id (`pages/<id>/<id>.pld`, `panels/<id>.pld`).

**`--data`** stands in for the page's JavaScript `setData`. Text that JS sets at runtime is not in the file, so pass
it here (`list` applies it too):

```
--data lbl_big=558M                    text of a label/button/textbox; for an imagebox, the image path
--data lbl_footer.color=#ffe0a040      text colour (#aarrggbb, #rrggbb, 0x..); .bg = background colour or image
--data bar_3.rect=187,330,36,72        rect x,y,w,h (local to the parent); or .x .y .w .h alone
--data dot_live.hide=1                 hide; .visible=1 / .hide=0 shows a widget the layout starts hidden
--data H_S.image=images/HOUR_2.png
--data-json FILE|'{"lbl_big": {"value": "558M", "foreground": 4292311895}, "bar_0": {"rect": {"x":43,"y":400,"width":36,"height":2}}}'
```

`--data-json` accepts the same objects the apps pass to `setData`: `value`, `foreground`/`color`, `background`,
`rect {x,y,width,height}`, `position {x,y}`, `visible`, `hide`, `image`. For a clock widget, `value` is milliseconds
since midnight. Ids that are not in the layout are reported.

**`--boxes`** (inspect mode) outlines every widget in a colour per type (label cyan, button magenta, imagebox green,
panel yellow), writes its id on it, and draws widgets that start hidden as dashed lines. Add `--scale 2` to make
the ids readable. `--show-hidden` draws the hidden widgets as well. `--time` sets the time on analog clock
widgets (default 10:09:30). `--no-placeholders` turns off the dashed boxes drawn for widget types the tool cannot
render. `--res PATH` adds another container or directory to search for images and fonts. `--locale` picks the
container's locale table (default en-US).

**`list`** prints JSON lines. Each layout gets one `{"layout", "panel", "root", "widgets", "hash"}` line, followed by
one line per widget with these fields: `id`, `type`, `depth`, `parent`, `rect` (local), `abs` (on screen, when it
differs), `text` (`text_resolved` for `@key` i18n strings), `image`/`bgimage` plus `*_size` (or `"missing"`), `bg`,
`color`, `font` (`defaultFont 24`), `align`, `hidden` / `hidden_by_parent`, `attrs` (`bindtap` handlers), `other`
(any property without a name), `overflow` (text wider than its rect, so it gets clipped) and `note` (for widgets
whose content JS fills in). `--images` also lists every image in the input with its size, including hashed names
the tool recovered from the container's own code. For a face, this is how you find the files a widget can show.

## Rendering rules

| Rule | Status |
|---|---|
| Container: CR v1/v2, names by `bkdr131(path)`, locale table en-US, falling back to default | [C] prc-format.md |
| Layout: PLB widget tree, decoded by `pld_tool.parse_pld` + `to_json` | [C] |
| Children are drawn in file order, so the first child is at the bottom. Child rects are **relative to the parent** | [C] (Timer `listctrl1` y 82, its panels y 0/126/252/..., absolute rows line up) |
| Background colour `#aarrggbb`. Alpha 0 (the `#00d4d0c8` sentinel) is transparent | [C] |
| A widget with prop 5 (hidden) is not drawn, and neither are its children | [I] faces doc §3 |
| Images: PGF fmt 1 (premultiplied B,G,R,A), fmt 4/6 (8-bit index + premultiplied BGRA palette), LZ4 block; PNG as-is | [C] prc-format.md 7.1, selftest |
| `image` (imagebox prop 7, button prop 12) is **centred** in the rect and clipped to it | [I] Calculator icons 26x27 in 33x33 boxes |
| `bgimage` (prop 2) is drawn from the rect's **top-left** corner and clipped | [I] full-screen backgrounds match either way |
| Text: alignment low nibble 1 left / 2 right / 4 centre, high nibble 1 top / 2 bottom / 4 middle. One line, clipped to the rect. `textbox` wraps words (p8 = line height) | nibbles [C] from pld_tool `ALIGN_NAMES`; clipping [I] |
| `@key` text is looked up in `values/strings.bin` with the djb2-xor hash (Timer `@minute` -> "mins") | [C] |
| Font: `defaultFont` and `Gilroy-*` use the watch's own **Gilroy-Medium.ttf**, taken from the launcher container (`watch-dump/` on disk, or `git show watch-dump:...`). Gilroy-Bold gets a fake 1 px stroke. HONORSansCondensed uses BarlowCondensed-Medium (`assets/fonts`). Font size = pixels per em | file [C]; that `defaultFont` *is* Gilroy-Medium is [I] (glyph shapes and widths match the photo) |
| Analog clock (`clock`, type 0x08): hand images point up, pivot = props 12/13/14, they rotate about the centre of the rect | [C] layout, faces doc |
| `listctrl` / `card` with children in the layout: the children are drawn at scroll 0, clipped to the rect. Without children (JS fills them), and for wheel, anim, dots, slider, switch, canvas, 0x19, 0x1c, 0x25: a dashed placeholder box with type and id | [I] |
| Screen: black, then a 410 x 502 rounded-rect mask with r = 115 (anti-aliased) | [C] device info |

## Fidelity against the owner's photos (2026-12-21)

The Claude usage app (`com.claude.usage`) was rendered with the data visible in three photos of the real watch
(main page, `days`, `dayDetail`). The data files are under the scratchpad `renders/` folder, listed below.

- **Layout geometry, colours, z-order, images: same as the photo.** Header and logo, the big number, the three tiles,
  WEEK 87% with its fill bar, 7 bars + day letters, amber footer, CHAT pill. The days list rows and the
  dayDetail big number and share bar also match.
- **Text size and width match.** The scale was calibrated on the week fill bar (287 px = 394 photo px). Rendered
  text widths are within 0-7 % of the photo: caption 251 vs 258 px, `WEEK 87%` 119 vs 119, footer 202 vs 199,
  `1.4B` 56 vs 57.5. Some of that gap is camera bloom.
- **Vertical text placement is off by about 3-7 px.** On the watch the baselines sit a few px lower inside their
  boxes than in this render (tile labels about 7, caption and `WEEK` about 3-4). The perspective and bloom in the
  photo make it hard to fit a better rule, so the renderer keeps plain line-box centring.
- **The watch's strokes look heavier.** Its rasteriser and gamma, plus bloom in the photo, make text look closer to
  SemiBold. The renderer uses Gilroy-Medium as stored.
- **Colours are drawn exactly as authored, but the real panel (as photographed) shows dark greys much brighter.**
  Track `#2a2a2a` looks about 105/255 in the photo, bars `#3a3a3a` about 135, and grey text `#9a9a9a` looks white.
  So when the render shows a dark grey that is barely visible, it is more visible on the device.

## What it cannot show

- Anything the page's JS computes and that you do not pass with `--data`: dynamic rects, list items, page
  animations, scrolling, pressed states, popups from the launcher (status bar, toasts).
- System-drawn chrome outside the app's layout.
- Widget types with no known drawing rule (see the placeholder row above).
- The exercise/Sport app and the Settings app: the watch dump only has `launcher`, `Calculator`, `Timer` and
  `customPanels.prc`. The launcher's own pages stand in for system screens: `aboutDevice`, `shutdownOrRestart`,
  `charge`, `flashlightPage`, `widgetMgmt`, `sleepModeIndex`, ... To render Sport or Settings, pull their `app.prc`
  first.

## Examples

```
# Claude usage dashboard as photographed (data file sets the JS-driven text, bars, fill)
python -I scripts/screen_render.py render samples/claude_usage/out/com.claude.usage.prc --data-json main.data.json -o main.png
python -I scripts/screen_render.py render samples/claude_usage --panel days --data lbl_day_0="Mon 26" -o days.png
python -I scripts/screen_render.py list samples/claude_usage/out/com.claude.usage.prc --panel main
# system screens from the watch dump
python -I scripts/screen_render.py render watch-dump/system/apps/com.realthread.Calculator/app.prc -o calc.png
python -I scripts/screen_render.py render watch-dump/system/apps/launcher/app.prc --panel shutdownOrRestart -o power.png
# faces: built-in, our own build, AOD panel, inspect mode
python -I scripts/screen_render.py render assets/dials/com.QC.bolt02.dial -o bolt02.png --time 10:09:30
python -I scripts/screen_render.py render samples/faces/out/copper.dial -o copper.png
python -I scripts/screen_render.py render assets/dials/bolt01 --panel mainoff --data TIME_H_S=images/HOUR_1.png -o aod.png
python -I scripts/screen_render.py render assets/dials/com.QC.bolt03.dial --boxes --scale 2 -o bolt03_boxes.png
python -I scripts/screen_render.py list assets/dials/com.QC.bolt07.dial --images
```

Validation renders from 2026-12-21 are in the session scratchpad, not the repo:
`C:\Users\user\AppData\Local\Temp\claude\342c9da6ee7b2552\a2d7eba9-7920-4c2a-94fd-b26fa800b62f\scratchpad\renders\`.
The `cmp_*.png` files there put the photo and the render side by side.
