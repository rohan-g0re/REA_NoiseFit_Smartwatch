# `com.claude.usage` — on-watch Claude usage dashboard (PersimWear JS app)

The real app for the Noise ColorFit Pro 6 Max (RT-Thread PersimWear, JerryScript snapshot v17). It receives the
usage payload that the PC pushes (`scripts/push_usage_watch.py`, intent **30001 = USAGE_UPDATE**), keeps the last
one in `systemStorage`, and draws the dark 410x502 dashboard of `docs/claude-app-design.md` §5: header, big
today-tokens number, three tiles (sessions / 7 days / month or cost), a weekly-limit row ("WEEK 42%" + bar, optional
"5h 12%" session line), 7 week bars with weekday initials, and a "updated Xm ago · model" footer. Tapping the week
area opens a 7-day list (`pages/days`), and tapping a day opens its detail (`pages/dayDetail`); see Pages and
navigation below. Before anything was ever received it shows "Waiting for PC".

ES5.1 only (var/function; no let/const/arrow/class/template strings). Every native call and every `JSON.parse` is
inside try/catch; missing payload fields render as `--`.

## Files (source only; nothing binary is committed)

| File | Role |
|---|---|
| `app.json` | manifest, same schema as the pulled system apps (`watch-dump/system/apps/*/app.json`): `id, name ("app_name" i18n key), author, vendor, version "v1.0.0", tag, apiLevel {min:"2",target:"2"}, icon` |
| `app.json` service entry | `"service": [{"path": "service/usageService.js", "when": "manual"}]` (same form as Timer's app.json) |
| `app.js` | `App({...})`, first page `pages/main/main`. `onLaunch` starts the background service with `app.serviceStart({uri:'app://com.claude.usage#service/usageService.js', arg:'launch', success, fail})` and does **not** subscribe itself unless the service is unavailable (see Background service). Its fallback subscription (`subscribeSelf`) hands messages to `usageStore.handleMessage` with an `after` hook that calls `pm.getPageObject().refresh()` (`notifyPage`) so the reply carries `shown`/`page`. `onExit` drops the fallback subscription and re-kicks the service with `arg:'resubscribe'` |
| `modules/usageStore.js` | shared by app.js and the service (`require('modules/usageStore')`): `validPayload`, `loadStored`, `handleMessage(text, {holder, after})` (parse, keep only intent 30001, validate, drop older `ts`, write `systemStorage['claude.usage.last'] = JSON.stringify({rx, p})`, reply when `taskId != -1`), `sendReply`, constants `KEY`, `APP_ID`, `SERVICE_URI`, `HEARTBEAT_KEY` |
| `service/usageService.js` | background receiver: `module.exports = {onCreate, onStartCommand(arg), onDestory, onDestroy}`; (re)subscribes `reciver:'com.claude.usage'` on create/start, persists through `usageStore`, replies with `shown:null, page:'service'`, writes the heartbeat `claude.usage.svc` |
| `pages/main/main.js` | `Page({...})`. `view(record, nowMs)` (main.js:87-160) turns the stored record into one `setData` bag keyed by widget id; `refresh()` reads storage and applies it (also on `systemStorage.onChange({key:'claude.usage.last'})`, registered in `onLoad`, removed in `onExit`), then `publishShown()` records the `lbl_big` string in `this.lastShown` (and on `app.getInstance()`) for the reply (main.js:191-223). Ticker: `setInterval(refresh, 60000)` in `onShow`, cleared in `onHide`/`onExit` (main.js:171-189). Swipe-right exits like the system apps (`touch.PageTouch*`) |
| `pages/main/main.layout.json` | layout source of `pages/main/main.pld` (built by `scripts/pld_tool.py`): page `main` + 36 sibling widgets (30 before the weekly-limit row) at absolute coordinates (design §5.3/§5.4, rows shifted up to fit the weekly-limit row) |
| `modules/usageFmt.js` | pure helpers for the day pages (`require('modules/usageFmt')`): `human`, `clampPct`, `pctText`, `validDay`, `addDays`, `weekdayName`, `dd2`, `isoDate`, `weekRows(p)` (7 rows oldest -> today or null), `readStored`, `localDay` |
| `pages/days/days.js` + `.layout.json` | the last 7 days: one tappable row each (weekday + date, tokens, proportional bar), footer `7d 1.3B - WEEK 42%`, "no daily data" when `week.days` is absent |
| `pages/dayDetail/dayDetail.js` + `.layout.json` | one day: weekday title, Today badge (last row), big token number, date, "% of the week" + bar |
| `modules/chatStore.js` | chat thread (`claude.chat`, `claude.chat.state`), notification routing `handleAny` (usage first, then You/Claude), `wrap`/`flatten`/`hhmm` display helpers; see Chat |
| `modules/btlink.js` | Bluetooth Classic off/on (`require('bluetooth').close()/open()`) with an unconditional re-open 1.5 s after `close()` plus up to 3 retries while `isPowerOn()` is not true, `ensureOn`, diag key `claude.chat.bt`, `getState`, `watch`/`unwatch`; see Chat |
| `pages/chat/chat.js` + `.layout.json` | chat thread (11 wrapped lines, scroll, tap for detail), ASK button + Listening overlay, live link line |
| `pages/chatDetail/chatDetail.js` + `.layout.json` | one message in full, 14 lines per page |
| `values/strings.json` | `{"app_name": "Claude"}` → `values/strings.bin` (launcher name "Claude"; id stays `com.claude.usage`) |
| `images/claude_l.png`, `images/claude_s.png` | launcher icon (100x100 RGBA PNG = the Calculator icon's PGF size 0x64 x 0x64: orange #D97757 rounded square, white 8-ray tapered starburst) and the 36x36 header mark `img_logo` on the main page; both made by `tools/make_icon.py` (Pillow, drawn at 4x, LANCZOS downsample; `tools/` is not packaged) |
| `values/fonts.xml` | verbatim copy of the Calculator/Timer `values/fonts.xml` (byte-identical in both, prc hash 0xbdd37ee0) |
| `test_harness.py` | stdlib jerry harness (below); not packaged. 232 checks: PC push path, reply, store module, service, app + service, fallbacks, notification parser/handler/listener guards, weekly-limit row, compact phone line (partial update, merge, rendering), days/dayDetail pages and navigation, chat store/routing incl. Shortcuts "Show Notification" shapes, raw notification ring, btlink cycle with a fake `bluetooth` module (forced re-open, retries, ensureOn, diag key, busy, failures), chat/chatDetail pages (radio guard, debug footer), CHAT entry |

Payload field names used, all from `scripts/usage_payload.py:169-188`: `v, ts, day, act, today.{tok,sess,cost_cents},
week.{tok,days}, month.tok, model`, plus the v1 additions `week.pct` (int 0-100 or null), `sess.pct` (5-hour session
%, int or null), `week.day0` (YYYYMMDD of `days[0]`; absent -> `day - 6`); `week.resets` is accepted but not drawn.
Percentages are rounded and clamped to 0..100 on the watch; null/absent -> `--`. (`today.in/out/cache`, `week.sess` and `s` are accepted but not drawn.) Wire text
= `json.dumps({"intent":30001,"data":payload,"taskId":-1})` (`scripts/push_usage_watch.py:73-75`).

### Widget ids (what `setData` addresses)
`lbl_header`, `dot_live` (12x12 accent panel), `lbl_big` (80 px), `lbl_caption`, `tile_1..3` (#161616 panels),
`lbl_t{1,2,3}_label` / `lbl_t{1,2,3}_value`, `bar_0..bar_6` (36 px panels; `bar_6` = today, accent; height is set at
runtime with `rect:{x,y,width,height}`), `lbl_d0..lbl_d6` (weekday initials), `lbl_footer`, `lbl_wait`, `lbl_wait2`,
`lbl_week` ("WEEK 42%", "WEEK ~83%" for `psrc` budget, "WEEK --"; amber >= 90 %), `lbl_sess` ("5h 12%", hidden when `sess.pct` is absent),
`trk_week` (330x14 track at 40,302), `fill_week` (accent, width = round(330 * pct / 100), hidden below 2 px), `lbl_go`
(">" hint), `btn_week` (transparent button 24,258 362x174 over the week row and bars, `bindtap: onWeekTap`),
`img_logo` (imagebox 66,31 36x36, `images/claude_s.png`, static), `chat_bg` + `lbl_chat` ("CHAT" pill 135,462 140x34)
and `btn_chat` (transparent button 110,456 190x46, `bindtap: onChatTap` -> `pages/chat/chat`); the footer sits at y 434.

`pages/days` ids: `lbl_title`, `lbl_back` ("<"), `rowbg_0..6` (#161616 row panels at y = 84 + 52 i, h 48),
`lbl_day_0..6` ("Mon 26", today's = "Sun 01 *" in accent), `bar_0..6` (x 156, h 10, width = round(96 * day / max),
min 2; `bar_6` accent in the layout because no runtime bg-colour prop is known), `lbl_tok_0..6`, `lbl_week` (footer),
`lbl_empty`, tap targets `btn_back` (`onBackTap`) and `row_0..6` (`onRowTap`), drawn last.
`pages/dayDetail` ids: `lbl_title` ("THURSDAY"), `lbl_back`, `badge_bg` + `lbl_badge` ("Today"), `lbl_big`,
`lbl_caption`, `lbl_date` ("2026-10-29"), `lbl_share` ("44% of the week"), `trk_share` / `fill_share` (290 px = 100 %),
`lbl_hint` ("< back"), `lbl_empty`, tap targets `btn_back`, `btn_back2` (`onBackTap`).

## Pages and navigation

Calls copied from the shipped apps (Calculator/Timer unpacked with `prc_tool.py unpack`, read with `snap_disasm.py --lits`):

* **Forward** [C]: `transitions.appOrPageEnterAnim(true); pm.navigateTo({url: 'pages/<P>/<P>', value: <any>})`, Timer
  `pages/mainWindow` `onTimeBtnClick` func@0x370 ops 0-19 (`value: e.target.id`), Calculator `pages/mainWindow`
  func@0xe38 ops 92-110 (`{url:'pages/tip/tip', value:{res: r1}}`), Timer `custom.js` func@0x538 op 201. Main uses
  `pm.navigateTo({url:'pages/days/days'})`; days uses `{url:'pages/dayDetail/dayDetail', value:{index: i}}`.
* **Parameter** [C]: the target's `onLoad(o)` receives `value` itself: Calculator `tip.js` onLoad func@0xf8 op 5
  `this.expense = o.res`; Timer `timing.js` onLoad func@0x4b0 tests `typeof` string/object/number of its argument;
  launcher msgDetail onLoad func@0x178 reads `r0.detail`. dayDetail reads `o.index`, then `o.value.index`, a bare
  number/numeric string, then `app.getInstance().selDay` (written by the days page before navigating), else 6.
* **Tap targets** [C]: buttons (type 0x04) with `attrs: {bindtap: '<method>'}`, handler `function (e)` with
  `e.target.id` and `e.type === 'tap'` (Timer func@0x370 op 12, Calculator func@0xe38 op 0). Ours are transparent
  (`bg #00d4d0c8`, no text) and carry `"p10": 100` like all 40 shipped buttons (meaning unknown). Timer's
  `oneMinute` is such a transparent button with labels drawn over it and still receives taps; ours are drawn after
  the labels, so they are on top either way. Hidden buttons (`{hide:true}`) are used while waiting / without data.
* **Back** [C]: `transitions.appOrPageEnterAnim(); pm.navigateBack()` (no arg = exit animation, SDK `transitions.js`
  func@0x400), Calculator `tip.js` func@0x340/0x368 and Timer `custom.js` `onClickCancelBtn` func@0x778 (a bindtap
  back button). Swipe right: root `bindtouch: onPageTouch` + `touch.PageTouchEvent(page, e, onLongPress, onSwipeLeft,
  onSwipeRight, onSwipeDown, onSwipeUp)` (SDK `touch.js` func@0x120 decoded: `e.type === 'dragExit'` calls
  onSwipeRight directly; otherwise dx > 50 with |dy| < dx). Each sub-page has a `leaving` flag so a dragExit plus a
  touchend, or a double tap on "<", pops only once (released if `navigateBack` throws, reset in onLoad/onShow);
  forward taps within 800 ms of the last navigation are ignored. The physical key is not handled (the shipped apps
  never register one; only the launcher subscribes `system.keypad`).
* Sub-pages render from the same storage record and also redraw on `systemStorage.onChange('claude.usage.last')`.

[?] on hardware: that a transparent button with no image is hit-testable (Timer's has a background image); that
`navigateTo` from a third-party app resolves `pages/days/days` inside our prc; that `onShow` fires on the main page
after `navigateBack` (it also refreshes on `onResume` and the storage watch); that `appOrPageEnterAnim` is harmless
for us; that `rect.width` updates on a panel resize the bar (seen only for panels/lists in the launcher).

## Reply (design §4.4)

When the incoming message has `taskId != -1` (`push_usage_watch.py --want-reply`, which waits 6 s), `handleMessage`
answers after the payload was persisted and the page's `refresh()` (its `setData`) returned, or right away when no
page object is reachable. It is the launcher's own reply call (docs/sdk-modules.md §2.4):

```js
MC.sendMsg({ packageName: 'local.control', sender: 'com.claude.usage',
             message: { intent: 30001, taskId: <same taskId>,
                        data: { ok: 1, v: 1, ts: <accepted ts>, rx: <watch secs>, shown: '154M', page: <pm.getPageName()> } },
             success: function (code) {}, fail: function (e) {}, complete: function () {} });
```

The SDK `JSON.stringify`s `message`; the firmware wraps it for the phone service `msg_send_ubjson`
(`content.app = 'local.control'`), and `dfuture_client.py` `_serve_app_msg` resolves the waiter whose taskId matches.
`shown` is the exact string the page just set on `lbl_big` (`null` if no page is loaded or the big number is hidden);
`page` is `pm.getPageName()` when it returns a string/number, else `null`. A rejected 30001 message with a taskId gets
`{ok: 0, v: 1, err: 'invalid payload' | 'older ts' | 'bad data' | 'store failed', rx[, ts]}`. Other intents and
unparseable text get no reply (there is no taskId to answer). `success(code)` stores 205/204 in the app's `lastReply`.
[?] whether `sender` is needed or honoured (the launcher omits it; `startLocation` passes its own app id); whether
`setData` has painted by the time it returns; the format of `pm.getPageName()`.

## Background service

Why: the firmware refuses an app message for an app that is not running (`push_usage_watch.py` log:
`REFUSED watch rejected app message (code 204)` once the dashboard is closed, `OK sent (205)` while it is open) and
does not wake the app. A service is the system's way to keep JS alive without a page.

* **Shape** [C]: Timer's `service/timerService.js` (snapshot func@0x30) is
  `module.exports = {removeCustomData, onCreate, onStartCommand(arg), onDestory /* sic */}`, an IIFE that assigns and
  returns `module.exports` (the same shape as Calculator's `modules/calcOperation.js`). `usageService.js` copies it
  and adds `onDestroy` as an alias.
* **Start** [C call shape]: `app.serviceStart({uri: 'app://<id>#service/<file>.js', arg?, success?, fail?})`. The
  launcher starts 21 system services at boot from a hard-coded list (`pages/startUpAnima/startUpAnima.js`
  `openserviehandler` func@0x950 +40..48 and launcher `app.js` func@0xa60 +106: `app.serviceStart(serverarray[i])`
  with `{uri:'app://com.realthread.Timer#service/timerService.js'}`), Settings' `settingService.js` from launcher
  `app.js` func@0x5f0 +384, and FindPhone with `{uri, arg:'stop', success, fail}` (launcher `app.js` func@0x3a98 +10..26);
  `app.serviceStop({uri})` at shutdown/reboot (launcher `app.js` func@0x18c0 +79..99).
* **`when`**: only `"manual"` is ever seen (Timer, the one system app.json with a service) and the launcher starts even
  that one itself, so `"manual"` means "started by an explicit `serviceStart`". No `"auto"`/`"boot"` value is known,
  so we use `"manual"` and **app.js starts it in `onLaunch`** [I].
* **No double subscription**: app.js waits 1.5 s after `serviceStart`, then reads the heartbeat
  `claude.usage.svc` = `{"t": secs, "sub": 1|0, "why"}` that the service writes on every (re)subscribe. It subscribes
  itself only if `app.serviceStart` is missing/throws, its `fail` fires, or no heartbeat with `sub:1` and
  `t >= launch - 5 s` exists. On `onExit` it unsubscribes that fallback and calls `serviceStart(..., arg:'resubscribe')`
  so the service (which always unsubscribes its old object and subscribes anew in `onStartCommand`) ends up as the
  only live receiver, even if the firmware let the app's subscription replace it.
* **Page**: redraws on `systemStorage.onChange({key:'claude.usage.last', callback})`, so a push the service stored
  while the dashboard is open shows at once.
* **Reply from the service**: `{ok:1, v:1, ts, rx, shown:null, page:'service'}` (no page access from a service).

Open [?]: whether a third-party `app.serviceStart` is honoured at all (the shipped callers are the launcher only);
whether `onStartCommand` runs again for an already-running service (FindPhone's `arg:'stop'` suggests yes); whether
the service survives `app.exit()` / swipe-exit of its own app (system services run without their apps, so likely
[I]); whether `require('modules/usageStore')` resolves app-root-relative from `service/` (it does from
`pages/mainWindow/`, Calculator [C]; the service also tries `'../modules/usageStore'`); whether `system.epush`
routes a message to a subscriber that is a service rather than an app (the firmware may check "app running", not
"subscriber exists"). **Not started at boot**: the launcher's boot list is hard-coded, so after a watch reboot the
dashboard must be opened once before background pushes are accepted again [I].

## Second source: phone notifications (iOS Shortcut via ANCS)

With the watch bound to NoiseFit on the iPhone, iOS notifications reach the watch, and their text reaches JS only
through `require('system.notification').onNotification({callback})` / `offNotification(sameObj)`; the event has
`{id, sender, title, text_content, arrived_time (s), msg_type, ...}` and there is no store to read later
(docs/ancs-notifications.md §1b/§1c) [C launcher]. So a scheduled iOS Shortcut that posts a notification updates the
dashboard with no laptop and no sideloaded phone app.

* **Who listens**: the service registers on every start (`onCreate`/`onStartCommand`, after dropping its previous
  handler) and drops it in `onDestory`; heartbeat field `n: 1` says it is registered. While the page is shown it
  waits 1.5 s and registers its own listener only if the heartbeat from this launch lacks `n: 1`; it always calls
  `offNotification` in `onHide`/`onExit`. Every native call is in try/catch (`usageStore.listenNotifications`).
  Off switch: systemStorage `claude.usage.notif` = `"0"` keeps both from registering.
* **Match**: `title` or `text_content` starts with `Claude` (case-insensitive, leading spaces allowed). The parser
  searches `title + "\n" + text_content`, so lines may also arrive joined by spaces.
* **Text format** = `scripts/publish_usage.py` `build()` lines (numbers from `claude_usage.human()`: `512`, `847k`,
  `2.7M`, `199M`, `1.3B`):
  ```
  Today 199M tok / 1 sess        -> today.tok 199000000, today.sess 1      (required)
  7d 1.3B tok / 6 sess           -> week.tok 1300000000, week.sess 6       (required; "7 days"/"week" also accepted)
  Out 847k today                 -> today.out 847000                       (optional)
  Active: yes                    -> act 1 (yes/true/on/1; anything else or missing -> 0)
  Days 0 0 500M 558M 14M 38M 199M -> week.days (7 numbers oldest -> today, k/M/B; optional, else absent)
  ```
  The 7d line may end in `/ 42%` -> `week.pct` (optional; rounded, clamped 0..100). `week.day0` is not set (the pages
  use `day - 6`).
  Regexes (modules/usageStore.js): `\btoday[\s:=-]*N\s*([kmb])?\s*tok[a-z]*(?:[\s,/|;-]*(\d+)\s*sess)?`, the
  same with `(?:\b7\s*d(?:ays?)?|\bweek)`, `\bout(?:put)?[\s:=-]*N\s*([kmb])?`,
  `\bactive[\s:=-]*(yes|no|true|false|on|off|1|0)\b`, `\bdays[\s:=-]*` + 7 x `N\s*([kmb])?` separated by
  `[\s,]+`, the week regex ends in `(?:...sess[a-z]*)?(?:[\s,\/|;-]*(N)\s*%)?`, all case-insensitive,
  `N = [0-9]+(?:\.[0-9]+)?`;
  `k/M/B` multiply by 1e3/1e6/1e9 and round.
* **Payload**: `{v:1, ts: arrived_time (or watch now), day: local YYYYMMDD of ts, act, today:{tok[,sess][,out]},
  week:{tok[,sess]}, s: first non-empty line of text_content verbatim, src:'notif'}`; no `model`, `month`,
  `week.days` (tile 3 shows `MONTH --`, bars hidden). Stored as `{rx, p}` in `claude.usage.last` only when `ts` is
  strictly newer than the stored payload's (`'not newer'` otherwise), so a re-delivered notification is a no-op; the
  page redraws via its storage onChange. PC pushes are now stored with `src:'push'`.

### Compact phone line (iOS Shortcut "Claude Usage (phone)", partial update)

The iPhone can ask the plan-usage endpoint itself (docs/ios-usage-shortcut.md) but has no token counts, so it posts a
single line under the title `Claude usage` (<= 60 chars; `--` = unknown, `5h NN%` may be a number):

```
Today -- | 7d 89% | 5h -- | resets Sun 16:59
```

* **Regex** (modules/usageStore.js `RE_COMPACT`, searched in `title + "\n" + text_content`, case-sensitive,
  whitespace-tolerant; the `| 5h ..` segment may be missing):
  `\bToday\s+--\s*\|\s*7d\s+(\d{1,3}%|--)(?:\s*\|\s*5h\s+(\d{1,3}%|--))?\s*\|\s*resets\s+((?:[A-Z][a-z]{2}\s+)?\d{1,2}:\d{2}|--)(?![0-9])`
  Group 1 -> `week.pct`, group 2 -> `sess.pct` (`--` or missing -> `null`), group 3 -> `week.resets_txt`
  (`--` -> `null`). Percentages are clamped to 0..100. A text that does not match (e.g. `7d 89` without `%`, no
  `resets`, `1000%`) is ignored (`unparsed`); a title of exactly `You` / `Claude` (chat) is never read as compact.
* **Partial update** (`handleNotification` tries the full gist text first, then the compact line): the stored payload
  is copied and only `week.pct`, `week.psrc` (`'api'`, removed when the % is unknown), `week.resets_txt`,
  `week.resets` (next occurrence of that weekday + time in watch local time, unix secs; `null` when unknown) and
  `sess.pct` change. `ts` = `arrived_time` (or watch now), `src: 'notif-compact'`, `s` = first text line, and
  `tts` = the ts of the token data that was kept. Everything else (`today.*`, `week.tok/sess/days/day0`, `month`,
  `day`, `act`, `model`) stays as it was, so `day` does not advance and the new-day rule still applies to the token
  numbers. Nothing stored yet -> a minimal payload `{v:1, act:0, today:{tok:0}, week:{tok:0, ...}, partial:1}`.
  Accepted only when `arrived_time` is strictly newer than the stored `ts` (a re-delivered line is `not newer`).
* **Ordering against PC pushes**: a push is compared with `tts` (not the phone's ts) when the stored payload is
  `notif-compact`, so the watch-clock ts of a phone line never makes the next PC push `older ts`. Any full payload
  (push or gist notification) replaces the compact one entirely.
* **Display** (`pages/main`): `WEEK 89%` (amber >= 90) and the bar as usual; `week.resets_txt` sits right of the
  WEEK label in `lbl_sess` when there is no 5-hour %, otherwise it is appended to the footer
  (`phone 5m ago - Sun 16:59`). The footer says `phone <age>` for a compact payload; number dimming and the live dot
  follow the age of the kept token data (`tts`). With `partial: 1` the big number, `SESS` and `7 DAYS` show `--`
  and the caption reads `no token data`. `pages/days` shows `no daily data` (no `week.days`) and `7d -- - WEEK 89%`.

### Shortcuts title shapes and the raw notification log

What ANCS/NoiseFit hands over for a Shortcuts "Show Notification" is unconfirmed: iOS showed the banner with the app
line "Show Notification", then the title, then the body, so the watch may get `title: "Show Notification"` (or
`Shortcuts`, or empty) with our title as the first text line. Both handlers therefore treat an event as **generic**
when its title is empty / `Shortcuts` / `Show Notification` / `com.apple.shortcuts` or its sender is `Shortcuts` /
`com.apple.shortcuts`. For a generic event a first text line that repeats the app name is skipped, and the next line
acts as the title: `Claude usage...` -> usage parser (full or compact) and never chat; `You` / `You: q` / `You q` ->
chat `you`; `Claude` / `Claude: a` -> chat `claude` (marker removed from the text). Titles that start with `Claude`
but are not exactly `Claude` (e.g. the shortcut name `Claude Watch`) still mean `claude`, unless the first text line
is only a marker (`You`, `You:`, `Claude`), which wins. Other apps' notifications are untouched.

Every event a listener receives (service or page fallback, `usageStore.listenNotifications`) is first appended,
**before any matching**, to systemStorage `claude.notif.raw`: a JSON array of the last 3
`{sender, title, text (first 120 chars), arrived_time}`, newest last. `pages/chat` shows the newest one as a two-line
debug footer (`lbl_dbg1` `last: <title> | <sender>`, `lbl_dbg2` the text head with newlines as ` / `, 38 chars each,
16 px), so the owner can read on the wrist what actually arrived.

Open [?]: whether a `/user/apps` app may load `system.notification`; whether a second `onNotification` replaces the
launcher's listener (then the watch's own message centre stops getting notifications while ours is registered;
use the off switch); which `sender` tag a Shortcuts notification gets (irrelevant to us, we match on text) and
whether the launcher's gates (`notificationEnable == 1`, iOS `senders` map) also apply natively before our callback;
whether `arrived_time` is the watch clock (assumed); whether iOS truncates `text_content` (all four lines are about
90 characters).

## Chat ("Claude Watch" Shortcut thread)

The owner's iPhone Shortcut **Claude Watch** does: Dictate Text, then **Ask Claude** (the Claude iOS app's own
Shortcut action, on his subscription), then Show Notification (title `Claude`, body = answer), then Speak Text.
Optionally a first Show Notification titled `You` carries the dictated question. NoiseFit mirrors both notifications
to the watch, and the app keeps them as a chat thread. An iOS automation **"When <watch> connects (Bluetooth) ->
run Claude Watch"** starts the Shortcut. The watch's ASK button triggers it by switching the watch's Bluetooth
Classic radio off and on again.

```
 watch: CHAT pill (main) -> pages/chat -> tap ASK
   |  btlink.cycle(): bluetooth.close() -> link down (<=3 s) -> 0.5 s -> bluetooth.open() -> link up (<=15 s)
   |                  (open() again 1.5 s after close() no matter what, then up to 3 retries 2 s apart while
   |                   isPowerOn() is not true; state 'listening' busy 1 -> overlay "Reconnecting...")
   v
 iPhone: HFP link reconnects -> automation "Bluetooth connected" -> Shortcut "Claude Watch"
   |  Dictate Text (owner speaks; overlay "Listening... speak now", 20 s after the link is back)
   |  [Show Notification title "You", body = question]   -> watch: thread += YOU,    phase 'waiting'
   |  Ask Claude -> Show Notification title "Claude", body = answer
   v                                                     -> watch: thread += CLAUDE, phase 'answered'
 watch: system.notification.onNotification (service, or the visible page as fallback)
        -> chatStore.handleAny(ev): usageStore.handleNotification first (unchanged), then You/Claude -> 'claude.chat'
        -> pages/chat redraws on systemStorage.onChange('claude.chat' / 'claude.chat.state')
```

* **Files**: `modules/chatStore.js` (store, routing, wrap/flatten helpers), `modules/btlink.js` (radio cycle),
  `pages/chat/chat.js` + `.layout.json`, `pages/chatDetail/chatDetail.js` + `.layout.json`. The service and the main
  page's fallback listener call `chatStore.handleAny` (and fall back to `usageStore.handleNotification` when the
  module is missing).
* **Routing** (in this order): (1) `usageStore.handleNotification` runs first; any result except `unparsed` /
  `not claude` means the notification was a usage one, and it stays on that path. (2) Title trimmed and lowercased:
  exactly `you` -> `who: you`, exactly `claude` -> `who: claude`, `claude usage` -> not chat. (3) Generic events
  (empty / `Shortcuts` / `Show Notification` title or a Shortcuts sender) use the first text line as the title (see
  "Shortcuts title shapes" above). (4) Any other title starting with `claude` -> `who: claude`.
  Results: `chat you`, `chat claude`, `dup`, `empty`, `store failed`, `not chat`. An unparsable `Claude usage`
  notification is ignored.
* **Keys**: `claude.chat` = JSON array, oldest first, at most **40** `{t: secs, who: "you"|"claude", text}`. `t` is
  `arrived_time`, or the watch clock when that is missing. Text is trimmed and cut to **600** chars. The same `who` +
  `text` within **60 s** of an existing entry is dropped (`dup`). `claude.chat.state` = `{phase:
  "idle"|"listening"|"waiting"|"answered", t, busy: 0|1}`.
* **Thread layout** (`pages/chat`): `lbl_title` "CLAUDE CHAT", `lbl_back` + `btn_back`, `lbl_link` (live link
  state), `ln_0..ln_10` (11 single-line labels, x 30, y 92 + 26 i, 312x26, 22 px, left), `tap_0..tap_10`
  (transparent buttons over the lines, `onLineTap`), `lbl_up`/`btn_up` and `lbl_dn`/`btn_dn` (right column, 5 lines
  per tap), `lbl_empty`/`lbl_empty2`, `ask_bg` + `lbl_ask` + `btn_ask` (`onAskTap`), `lbl_phase`, and the overlay
  `ov_bg`, `lbl_ov1..lbl_ov5`, `btn_ov` (`onOverlayTap`). The overlay covers the thread only, so ASK stays
  reachable. Swipe right goes back; swipe down/up scrolls.
* **Text wrapping**: labels are treated as single-line [I] (no shipped layout shows a wrapping label; type 0x0d
  "multi-line text box" exists but its props are unverified). So `chatStore.flatten()` turns each message into a tag
  line (`YOU  09:41` / `CLAUDE  09:42`, blue / accent) plus its text, word-wrapped by `chatStore.wrap()` to **26
  chars** per line. Words longer than 26 chars are cut. A message shows at most 8 lines here, and if it is longer
  the 8th reads `... tap for more`. Curly quotes, dashes, the ellipsis and nbsp become ASCII; markdown `**`, `__`,
  backticks and heading `#`s are dropped. The page shows the last 11 lines of that flat list (newest at the bottom),
  and a new message scrolls back to the bottom.
* **Detail** (`pages/chatDetail`): `lbl_title`, `ln_0..ln_13` (14 lines, y 80 + 26 i), `lbl_up`/`btn_up`,
  `lbl_dn`/`btn_dn` (12 lines per step), `lbl_pos` ("lines 1-14 of 20"), `lbl_empty`, `lbl_back` + `btn_back`.
  `navigateTo` passes `value: {index}`, and the page also leaves the index in `app.getInstance().selMsg`. An index
  out of range shows the newest message.
* **ASK safety** (`modules/btlink.js`, the launcher's own calls: `systemStorage.setItem('btFlag', 0|1)` +
  `require('bluetooth').close()` / `.open()`, `getLinkState() == 1`, `isPowerOn()`,
  `onStatusChange`/`offStatusChange`, all [C] from launcher bytecode). This toggles the **whole Classic radio**, not
  one link. (1) **1.5 s after `close()`** (attempted or thrown) `open()` is called **unconditionally**, whatever the
  callbacks, waits or the cycle's own `open()` did; a redundant `open()` on a radio that is already on is what the
  launcher does on every load (`mainWindow.js@0x7d8 +79` [C]). Then every 2 s, up to **3 more** `open()` calls while
  `isPowerOn()` is not true; a last check 2 s later only records the result. If `setTimeout` throws, these run at
  once. (1b) `pages/chat` `onHide`/`onExit` and the service's `onDestory`/`onDestroy` call `btlink.ensureOn()`, which
  calls `open()` when `isPowerOn()` reads false. (1c) Diagnosis: systemStorage `claude.chat.bt` =
  `{t, close: {t, ok, err}, open: {t, ok, err, why, n}, check: {t, n, power}, ensure: {t, why, power, did}}` (watch
  secs; `why` = `cycle` / `force` / `retry1..3` / `connect` / `ensure-hide|exit|svc`; `n` = `open()` calls since the
  last `close()`).
  (2) If `require('bluetooth')` is missing or `getState()` reports an error, the tap shows `BT API unavailable` and
  changes nothing. (3) A tap while a cycle runs is ignored: state `listening` with `busy: 1` younger than 30 s, or
  `btlink.busy()`. A second `cycle()` answers `{ok:false, err:'busy'}`. (4) The link state comes from `getState()`
  on load, every 30 s and after a cycle, plus `btlink.watch()` (= `onStatusChange`), which is registered in `onShow`
  and removed in `onHide`/`onExit`. (5) After the cycle the overlay shows "Listening... / speak now" for 20 s, or
  until a `You`/`Claude` message arrives, or until it is tapped.
* **Limits**: 40 messages, 600 chars each, 8 lines per message in the thread, 26 chars per line. iOS/ANCS may
  truncate `text_content` [?]. There is no reply path to Claude from the watch; the question is spoken to the phone.

Open [?]: whether `require('bluetooth')` is reachable from a `/user/apps` app (the launcher is the only caller seen);
whether the iPhone automation fires on an HFP reconnect started by the watch (iOS lists the watch as a Bluetooth
device, so expected, untested); whether Dictate Text starts without unlocking the phone; which title ANCS reports for
a Shortcuts "Show Notification" (we assume the title set in the action, and also accept `You:`/`Claude:` body
prefixes under an empty/`Shortcuts` title); whether the official Claude app's own notifications (title "Claude") also
arrive and would be added as `claude` messages (expected and harmless); the real pixel width of defaultFont at 22 px
(26 chars per 312 px assumes about 12 px/char; change `WRAP` in chat.js/chatDetail.js); swipe direction naming in
`touch.PageTouchEvent` (down = older lines assumed); whether a hidden transparent button still takes taps (same
assumption as the rest of the app); whether a second `onStatusChange` listener replaces the launcher's.

## Build

```
python scripts/app_build.py samples/claude_usage          # agent F's builder; output in samples/claude_usage/out/
python -I scripts/pld_tool.py build samples/claude_usage/pages/main/main.layout.json /tmp/main.pld   # layout only
python -I samples/claude_usage/tools/make_icon.py                                                  # icon only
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
| `images/claude_l.png` (app.json `icon`), `images/claude_s.png` | same names | bytes verbatim (100x100 / 36x36 RGBA PNG from `tools/make_icon.py`; until 2026-11-01 the icon was the generated `usage_l.png` = `pld_tool.icon_png("usage")`, which rendered on the watch). Generic rule: if `images/<icon>` exists in the sample dir use that file, else `icon_png(<last dot-part of app id>)` |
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

Note: `.gitignore` covers `samples/claude_app/out/` only; `samples/claude_usage/out/` is now covered too.

## Verification done (cloud run 10, no watch)

* `jerry-snapshot generate --strict` compiles `app.js` (2248 B) and `pages/main/main.js` (4976 B) [C].
* `python -I scripts/pld_tool.py --selftest`: this layout builds (2002 B) and parses back; the tool round-trips all
  89 parseable `.pld` blobs in the watch dump byte-exactly (raw and through the JSON form) [C].
* `python -I samples/claude_usage/test_harness.py` → **HARNESS PASS, 42 checks** (10 added for the reply:
  envelope, ordering after setItem/setData, no page, page wrapper fallback, rejected payloads, other intent,
  sendMsg throwing; local run: `wsl python3 -I samples/claude_usage/test_harness.py --jerry-bin
  /home/user/jerry17s/build32/bin`, since the jerry binaries are Linux builds). It runs the real snapshots in the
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
* [?] Message for a non-running app (design §1): live result was code 204 while the app was closed, so the receiver
  moved into `service/usageService.js` (see Background service). Untested on the watch whether the firmware accepts
  pushes for a service-only subscriber, and the service is not restarted after a watch reboot.
* [I] `pm.getPageObject()` returns the page object whose methods we call (Timer app.js reads `.isBack/.isTiming`
  from it); app.js:43. If it is a different wrapper, the screen still updates on the next 60 s tick/onShow.
* [?] `systemStorage` survival across reboot is unproven (docs/sdk-modules.md §3.1); the namespace looks global,
  hence the `claude.usage.` prefix.
* [I] Reply for `taskId != -1` goes to `'local.control'` (the launcher's reply target); the PC answers that service
  itself, so it should arrive, but it is untested on the watch (see Reply).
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

## Built artifact (reply version, 2026-10-31)

`python -I scripts/app_build.py samples/claude_usage --jerry-snapshot <jerry17_build/jerry-snapshot.cmd>` ->
`out/com.claude.usage.prc` (= `out/app.prc`): sha1 `f1f581740d477f92839c34d3b3cb666928529809`, 12576 B; snapshots
JRRY v17 flags 0x100 (`app.js` 3234 B, `pages/main/main.js` 5220 B); `prc_tool list`: names known 7/7 in all 3
locales. Not yet installed on the watch.

## Built artifact (background service version, 2026-10-31)

`python -I scripts/app_build.py samples/claude_usage --jerry-snapshot <jerry17_build/jerry-snapshot.cmd>` ->
`out/com.claude.usage.prc` (= `out/app.prc`): sha1 `a8b4bb4bd6ef1376572f1344e7cd63a9b15714c9`, 17656 B; 4 snapshots
JRRY v17 flags 0x100 (`app.js` 3102 B, `modules/usageStore.js` 2552 B, `pages/main/main.js` 5546 B,
`service/usageService.js` 2140 B); `prc_tool list`: names known 9/9 in all 3 locales. Harness: **HARNESS PASS,
63 checks** (21 new: store module, service alone, app + service, fallbacks). Not yet installed on the watch.

## Built artifact (notification source, 2026-10-31)

Same build command -> `out/com.claude.usage.prc` (= `out/app.prc`): sha1 `f836aa3494c1c3d91a70d2835383be0d33024737`, 22084 B; snapshots `app.js` 3102 B, `modules/usageStore.js` 5432 B (flags 0x101 = has regex literals, like Calculator's `calcOperation.js`), `pages/main/main.js` 6620 B, `service/usageService.js` 2616 B; `prc_tool list`:
names known 9/9 in all 3 locales. Harness: **HARNESS PASS, 81 checks**. Not yet installed on the watch.

## Built artifact (interactive week/day pages, 2026-11-01)

`python -I -X utf8 scripts/app_build.py samples/claude_usage --jerry-snapshot <jerry17_build/jerry-snapshot.cmd>` ->
`out/com.claude.usage.prc` (= `out/app.prc`): sha1 `f64fd7556cb83402eebcf605e2daad42b2bec05f`, 39068 B; 7 snapshots
(`app.js` 3102 B, `modules/usageFmt.js` 2938 B, `modules/usageStore.js` 6160 B, `pages/main/main.js` 7774 B,
`pages/days/days.js` 3812 B, `pages/dayDetail/dayDetail.js` 3722 B, `service/usageService.js` 2616 B) and 3 layouts
(`main.pld` 2419 B, `days.pld` 2809 B, `dayDetail.pld` 1155 B); `prc_tool list`: names known 14/14 in all 3 locales.
Harness: **HARNESS PASS, 127 checks** (46 new: notification pct/Days parser, week.psrc budget "~83%", usageFmt helpers, weekly-limit row, tap
-> navigateTo, days rows/bars/taps/back/empty/redraw, detail index sources/badge/share/back). Not yet installed on
the watch.

## Built artifact (chat + Claude icon, 2026-11-01)

`python -I -X utf8 scripts/app_build.py samples/claude_usage --jerry-snapshot <jerry17_build/jerry-snapshot.cmd>` ->
`out/com.claude.usage.prc` (= `out/app.prc`): sha1 `012d631c8982c6429f49040831a86f66814a1ea5`, 71952 B; 11 snapshots
(`app.js` 3102, `modules/btlink.js` 3096, `modules/chatStore.js` 4354, `modules/usageFmt.js` 2938,
`modules/usageStore.js` 6160, `pages/chat/chat.js` 8960, `pages/chatDetail/chatDetail.js` 3408,
`pages/dayDetail/dayDetail.js` 3722, `pages/days/days.js` 3812, `pages/main/main.js` 8094, `service/usageService.js`
2854 B), 5 layouts (`chat.pld` 3810, `chatDetail.pld` 1937, `dayDetail.pld` 1155, `days.pld` 2809, `main.pld` 2697 B),
icons `images/claude_l.png` 5393 B (100x100) and `images/claude_s.png` 1782 B (36x36); `prc_tool list`: names known
21/21 in all 3 locales. Harness: **HARNESS PASS, 173 checks**. Not yet installed on the watch.

## Built artifact (compact phone line, radio re-open guarantees, Shortcuts shapes, 2026-11-01)

Same command -> `out/com.claude.usage.prc` (= `out/app.prc`): sha1 `1355d30c9837c2f63df307459fdea535cb41afd9`,
92140 B; 11 snapshots (`modules/btlink.js` 4470, `modules/chatStore.js` 5018, `modules/usageStore.js` 9576,
`pages/chat/chat.js` 10158, `pages/main/main.js` 8368, `pages/days/days.js` 3838, `service/usageService.js` 3146 B;
others unchanged), `chat.pld` 3968 B (ASK button 50 px high, `lbl_phase` y 440, `lbl_dbg1/2` y 460/478);
`prc_tool list`: names known 21/21 in all 3 locales. Harness: **HARNESS PASS, 232 checks**. Not yet installed on the
watch.
