# `com.claude.hello` — first-install smoke test

The smallest PersimWear JS app: one page, one 80 px white label showing **42** on black. It exists to prove the
packaging + install path (`scripts/app_build.py` → `dfuture_client.py install`) before `com.claude.usage` is tried.
ES5.1 only; no SDK modules are needed other than `touch`/`transitions` for swipe-to-exit (both in try/catch).

## Files (source only)

| File | Role |
|---|---|
| `app.json` | `com.claude.hello`, same schema as the pulled system apps (`id,name,author,vendor,version "v1.0.0",tag,apiLevel {min:"2",target:"2"},icon`); `name` = i18n key `app_name` |
| `app.js` | `App({data:{canAppQuit:1}, page:'pages/main/main', onLaunch/onShow/onHide/onExit})` — the Calculator `app.js` shape (docs/watch-app-api.md §2) |
| `pages/main/main.js` | `Page({...})`: `onLoad` calls `setData({lbl_42:{value:'42'}})` (main.js:11); swipe-right exits (main.js:18-26) |
| `pages/main/main.layout.json` | layout source of `pages/main/main.pld`: page `main` (bindtouch `onPageTouch`) + label `lbl_42` = "42" (165 B built). The text is already in the layout, so the screen shows 42 even if the JS never runs |
| `values/strings.json` | `{"app_name": "Hello 42"}` → `values/strings.bin` |
| `values/fonts.xml` | verbatim copy of the system apps' `values/fonts.xml` |

## Build

`python scripts/app_build.py samples/hello_js` (agent F). Same build contract as
`samples/claude_usage/README.md` "Build contract": `app.js`, `pages/main/main.js` → `jerry-snapshot generate
--strict`; `pages/main/main.layout.json` → `pages/main/main.pld` via `pld_tool.build_pld_from_json`;
`values/strings.json` → `values/strings.bin` via `prc_tool.build_strings`; `app.json`, `values/fonts.xml` verbatim;
`images/hello_l.png` = `pld_tool.icon_png("hello")` (100x100 RGBA PNG, accent disc with a dark "42").

## Verification done (no watch)

* Both `.js` compile with `jerry-snapshot generate --strict` (290 B and 692 B snapshots, JRRY v17 flags 0x100) [C].
* `python -I scripts/pld_tool.py --selftest` builds and re-parses `main.layout.json` [C].
* `python -I samples/claude_usage/test_harness.py` runs both snapshots in jerry with stubs: `App` gets page
  `pages/main/main`, `onLoad` sends `setData({lbl_42:{value:'42'}})`, no exceptions [C].

## Open risks

* [?] Whether the installer accepts a third-party id / an app without a `setting` block; whether the PNG icon is
  accepted where shipped apps use PGF (see claude_usage README).
* [?] Whether a `.pld` with prop order bg/color/font/align/rect/text (Calculator mainWindow order) and no font
  entry for `/system/fonts/defaultFont` in `fonts.xml` renders (every shipped label uses defaultFont, and no
  shipped fonts.xml declares it).
* [I] Page root id `main` need not equal the page name (Calculator root is `main` for page `mainWindow`).
