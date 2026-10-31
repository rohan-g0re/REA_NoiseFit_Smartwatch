# `com.claude.usage` — on-watch Claude usage dashboard (PersimWear JS app)

The real app for the Noise ColorFit Pro 6 Max (RT-Thread PersimWear, JerryScript snapshot v17). It receives the
usage payload that the PC pushes (`scripts/push_usage_watch.py`, intent **30001 = USAGE_UPDATE**), keeps the last
one in `systemStorage`, and draws the single dark 410x502 screen of `docs/claude-app-design.md` §5: header, big
today-tokens number, three tiles (sessions / 7 days / month or cost), 7 week bars with weekday initials, and a
"updated Xm ago · model" footer. Before anything was ever received it shows "Waiting for PC".

ES5.1 only (var/function; no let/const/arrow/class/template strings). Every native call and every `JSON.parse` is
inside try/catch; missing payload fields render as `--`.

## Files (source only; nothing binary is committed)

| File | Role |
|---|---|
| `app.json` | manifest, same schema as the pulled system apps (`watch-dump/system/apps/*/app.json`): `id, name ("app_name" i18n key), author, vendor, version "v1.0.0", tag, apiLevel {min:"2",target:"2"}, icon` |
| `app.js` | `App({...})`, first page `pages/main/main`. `onLaunch` subscribes with `require('mobileConnection').subscribeMsg({reciver:'com.claude.usage', callback, fail})` (app.js:82-92); the callback parses the text, keeps only intent 30001 (app.js:50-56), validates (app.js:24-31), drops older `ts` (app.js:61), writes `systemStorage['claude.usage.last'] = JSON.stringify({rx, p})` (app.js:63) and calls `pm.getPageObject().refresh()` (app.js:41-48). `onExit` unsubscribes with the same object (app.js:96-101) |
| `pages/main/main.js` | `Page({...})`. `view(record, nowMs)` (main.js:87-160) turns the stored record into one `setData` bag keyed by widget id; `refresh()` reads storage and applies it (main.js:190-207). Ticker: `setInterval(refresh, 60000)` in `onShow`, cleared in `onHide`/`onExit` (main.js:171-189). Swipe-right exits like the system apps (`touch.PageTouch*`) |
| `pages/main/main.layout.json` | layout source of `pages/main/main.pld` (built by `scripts/pld_tool.py`): page `main` + 37 sibling widgets at absolute coordinates from design §5.3/§5.4 |
| `values/strings.json` | `{"app_name": "Claude Usage"}` → `values/strings.bin` |
| `values/fonts.xml` | verbatim copy of the Calculator/Timer `values/fonts.xml` (byte-identical in both, prc hash 0xbdd37ee0) |
| `test_harness.py` | stdlib jerry harness (below); not packaged |

Payload field names used, all from `scripts/usage_payload.py:169-188`: `v, ts, day, act, today.{tok,sess,cost_cents},
week.{tok,days}, month.tok, model`. (`today.in/out/cache`, `week.sess` and `s` are accepted but not drawn.) Wire text
= `json.dumps({"intent":30001,"data":payload,"taskId":-1})` (`scripts/push_usage_watch.py:73-75`).

### Widget ids (what `setData` addresses)
`lbl_header`, `dot_live` (12x12 accent panel), `lbl_big` (80 px), `lbl_caption`, `tile_1..3` (#161616 panels),
`lbl_t{1,2,3}_label` / `lbl_t{1,2,3}_value`, `bar_0..bar_6` (36 px panels; `bar_6` = today, accent; height is set at
runtime with `rect:{x,y,width,height}`), `lbl_d0..lbl_d6` (weekday initials), `lbl_footer`, `lbl_wait`, `lbl_wait2`.

## Build

```
python scripts/app_build.py samples/claude_usage          # agent F's builder; output in samples/claude_usage/out/
python -I scripts/pld_tool.py build samples/claude_usage/pages/main/main.layout.json /tmp/main.pld   # layout only
python -I scripts/pld_tool.py icon usage /tmp/usage_l.png                                           # icon only
```

### Build contract (for `scripts/app_build.py`)

| Source in `samples/claude_usage/` | Name inside `app.prc` | How |
|---|---|---|
| `app.json` | `app.json` | bytes verbatim (also the manifest the installer reads) |
| `app.js` | `app.js` | `jerry-snapshot generate --strict -o OUT app.js` (gives JRRY v17, flags 0x100 = same as shipped Calculator `app.js`) |
| `pages/main/main.js` | `pages/main/main.js` | same snapshot command |
| `pages/main/main.layout.json` | `pages/main/main.pld` | `pld_tool.build_pld_from_json(path) -> bytes` |
| `values/strings.json` | `values/strings.bin` | `prc_tool.build_strings(json.load(f)) -> bytes` (djb2-xor key table, docs/watch-app-api.md §8) |
| `values/fonts.xml` | `values/fonts.xml` | bytes verbatim |
| *(generated)* | `images/usage_l.png` (= `images/` + app.json `icon`) | `pld_tool.icon_png("usage") -> bytes` (100x100 RGBA PNG). Generic rule: if `images/<icon>` exists in the sample dir use that file, else `icon_png(<last dot-part of app id>)` |
| `README.md`, `test_harness.py`, `out/`, `*.layout.json`, `strings.json` | — | not packaged |

Generic rule that covers both samples: every `*.js` → snapshot at the same relative path; every `X.layout.json` →
`X.pld`; `values/strings.json` → `values/strings.bin`; other `values/*` copied; `app.json` copied; icon as above.
Python API (stdlib, import with `sys.path.insert(0, "scripts")`):

```python
from pld_tool import build_pld_from_json, icon_png    # scripts/pld_tool.py
from prc_tool import build_strings, build_prc         # scripts/prc_tool.py (agent A)
files = {"app.json": ..., "app.js": snap, "pages/main/main.js": snap,
         "pages/main/main.pld": build_pld_from_json("samples/claude_usage/pages/main/main.layout.json"),
         "values/strings.bin": build_strings({"app_name": "Claude Usage"}),
         "values/fonts.xml": ..., "images/usage_l.png": icon_png("usage")}
```

Note: `.gitignore` covers `samples/claude_app/out/` only; `samples/claude_usage/out/` and `samples/hello_js/out/`
still need an entry (not a file this agent owns).

## Verification done (cloud run 10, no watch)

* `jerry-snapshot generate --strict` compiles `app.js` (2248 B) and `pages/main/main.js` (4976 B) [C].
* `python -I scripts/pld_tool.py --selftest`: this layout builds (2002 B) and parses back; the tool round-trips all
  89 parseable `.pld` blobs in the watch dump byte-exactly (raw and through the JSON form) [C].
* `python -I samples/claude_usage/test_harness.py` → **HARNESS PASS, 32 checks**. It runs the real snapshots in the
  vendored `jerry` with stubs for `App/Page/require/pm/app/systemStorage/setInterval` and a pinned clock:
  empty storage → `Waiting for PC` + data widgets hidden + subscription `reciver:'com.claude.usage'`; delivering the
  wire text → storage `claude.usage.last` = `{rx, p}` with `p` identical to the payload, `lbl_big "154M"`, tiles
  `1 / 1.3B / 4.4B`, footer `updated 2m ago - fable-5.1`, bar heights `[2,2,63,70,2,5,19]`, initials `M..S`;
  relaunch from storage alone → same screen (late, amber footer); ticker → age text advances; design §6 fixtures
  (stale 5h / 3d, new day, 12.3B, v=2 hint, cost `$2.94`, missing fields, clock behind) render as specified; older
  ts, malformed `today.tok`, missing `v`, other intent, non-JSON, non-object data are all ignored with storage
  untouched; a payload built by `usage_payload.build_payload` (the selftest's fake aggregate) passes
  `usage_payload.validate` and is accepted and rendered. Also covers `samples/hello_js`.

## Open risks

* [?] Hide/show: the app uses `{hide:true}` to hide and `{visible:true}` to show (both seen in Calculator tip,
  docs/watch-app-api.md §4.2), main.js:91-147. Whether `visible:true` undoes `hide:true` is untested on hardware.
* [I] `rect:{x,y,width,height}` via `setData` on a plain widget is seen in the launcher
  (`launcher/modules/cellularMenu.js` `appList.setData({rect:{x:0,y:0,width:410,height:502}})`, G/adis +33..48), but
  only on panels/lists; the bars are type-0x0f panels (main.layout.json `bar_*`), main.js:143.
* [I] A panel (0x0f) with only `bg` + `rect` paints a filled rectangle (Timer `panels/privatetitlepanel.pld` has
  bg 0xff010101). Tile corner radius 16 / bar top radius 6 of the design are not expressible (no radius prop known).
* [I] 80 px is used for the big number (design asks 96, fallback ≥72): 80 is the largest defaultFont size in any
  shipped layout. Whether defaultFont has `B`, `M`, `k`, `$` at 80 px is untested.
* [?] Glyphs: ASCII `--` and ` - ` stand in for `—` and `·` (main.js:9-10) because defaultFont coverage of
  U+2014/U+00B7 is unknown; switch the two constants once checked on the watch.
* [?] `Date` local time on the watch: "New day" compares the payload `day` with `getFullYear/getMonth/getDate`
  (main.js:106). If the firmware's jerry port returns UTC, New-day flips at UTC midnight instead of local.
* [?] Message for a non-running app (design §1): the subscription lives only while the app runs; the screen is
  correct from storage on next start, but pushes while the app is closed may be dropped.
* [I] `pm.getPageObject()` returns the page object whose methods we call (Timer app.js reads `.isBack/.isTiming`
  from it); app.js:43. If it is a different wrapper, the screen still updates on the next 60 s tick/onShow.
* [?] `systemStorage` survival across reboot is unproven (docs/sdk-modules.md §3.1); the namespace looks global,
  hence the `claude.usage.` prefix.
* [?] Reply for `taskId != -1` (design §4.4) is not implemented: the watch-side reply target for a PC sender is
  unknown (`'local.control'` is NoiseFit's).
* [?] Icon: shipped icons are PGF (Calculator `images/calculator_l.png` = 100x100 PGF, byte-identical to the file
  the installer put next to `app.prc`). We ship a real PNG (RGBA, 8-bit, the same encoding as the one PNG entry in
  Calculator's prc, hash 0x29ad05c1, 24x18). The launcher loads `<internalUri>/<icon>` (H/listMenu_installedAppList
  +55..66); if its decoder only accepts PGF the icon shows blank but the app should still run. PGF encoding is not
  decoded (docs/watch-app-api.md §10).
* [?] `canAppQuit` and swipe-exit via `touch.PageTouchEvent` are copied from the system apps; unknown for a
  third-party id.

## Built artifact (cloud run 10, 2026-10-31)

`python scripts/app_build.py samples/claude_usage` -> `out/com.claude.usage.prc` (same bytes as `out/app.prc`): sha1 `a442c4cc2b2f8cac2fc84a616efe9e88eade60a8`, 11336 B. Not committed (out/ is gitignored). Untested on the watch.

Install (owner, on the laptop, watch connected): `python scripts/dfuture_client.py install <MAC> samples/claude_usage/out/com.claude.usage.prc --ble --i-understand` (add `--launch` once install returns 0). If it returns 2 ("package not valid"), retry with `out/app.prc` (stages `/download/app.prc`); see docs/install-container.md.
