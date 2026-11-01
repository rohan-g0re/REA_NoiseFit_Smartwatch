# iOS notifications on the watch (ANCS) — findings 2026-11-01

Live result: a plain iPhone Settings pairing gives classic HFP/PBAP only (calls ring, contacts sync); iOS shows no "Share System Notifications" toggle, so there is no LE bond and no ANCS link without a companion app. Below: how the launcher ingests notifications, from the disassembled bytecode.

# ANCS / notification path on the ColorFit Pro 6 Max: what the launcher bytecode shows

Read-only analysis, 2026-10-31. Inputs: `watch-dump/system/apps/launcher/app.prc` unpacked with `scripts/prc_tool.py`
into `SCRATCH/ancs/launcher/` (649 blobs, 376 named), every JRRY blob disassembled with `scripts/snap_disasm.py` into
`SCRATCH/ancs/dis/launcher/*.txt`, and the 32 `watch-dump/system/lib/js/*.js` into `SCRATCH/ancs/dis/lib/*.txt`
(`SCRATCH` = this session's scratchpad). Run the disassembler as `python -I -X utf8 ...`, because without `-X utf8`
it crashes on the CJK test strings under cp1252.

**Citation format.** `N.js@0xF +k` = the function whose header is at 0xF in unpacked file N, bytecode offset k.
`lit+0xNN` = offset in that file's literal table. `modules/notification.js` starts at app.prc offset 0xef20, and its
literal table is at 0x3410. Tags: [C] read from bytecode, [I] inferred, [?] open.

## TL;DR

* The launcher module that handles `emq_ancs_1` is **`modules/notification.js`**. Hub `ancs`, channel 1 carries
  **only "notification removed" events** (`data.sender`). It carries no title or text. Its handler turns each event
  into a "delete all from this sender" record in dcm `system/msgdetehandle`. This is the same thing the Android
  path does with NoiseFit intent 20500. [C]
* Notification **content**, whether from iOS/ANCS or Android/NoiseFit, reaches JS through one native API:
  `require('system.notification').onNotification({callback})`. The event object carries
  `{id, sender, title, text_content, arrived_time(sec), msg_type, notification_way, icon_path, image_context_path,
  priority}`. [C]
* **There is no persistent, JS-readable notification store.** The message centre is an in-RAM object
  (`manageMsgcluster`) inside the launcher's own module instance. The launcher also calls
  `system.notification.deleteAll()` on every 21st notification. No `get`/`list`/`query` method of
  `system.notification` is used anywhere in the 59 launcher or 32 SDK snapshots. So polling is not possible from what
  we have. [C absence / I meaning]
* There is **no JS gating on bind/match state** (`isMatched`, `system_matched_phone`, `system_new_phone`,
  `mobile.connect`) anywhere in the notification pipeline. The only gates are SystemStorage `notificationEnable == 1`,
  a non-empty `text_content`, and, when `phoneConfig.phoneType == 2` (iOS), the per-sender permission map
  SystemStorage `senders`. [C]
* For live parsing, `com.claude.usage` would register its own
  `require('system.notification').onNotification({callback})`. Whether user apps can reach this module, and whether
  the native side supports more than one listener or replaces the launcher's, is [?]. **Test it, and keep the
  current PC push path as the fallback.**

---

## 1. ANCS ingestion, fields, storage

### 1a. `emq_ancs_1` = the deletion channel [C]
`modules/notification.js@0x680` (`iosMsgdeletminitor`), called from `initialMsg` (`@0x958 +154`):
```js
this.iosMsgdelet_obj = { hub: 'ancs', channel: 1, callback: fn@0x6c8 };   // lit+0x83a 'ancs', +0x822
emq.onMessage(this.iosMsgdelet_obj);                                     // emq = require('system.emq')
// fn@0x6c8:
console.dir('emq_ancs_1:' + JSON.stringify(e.data));                     // lit+0x87c
dcm.setItemSync({ pool: 'system', key: 'msgdetehandle',                  // lit+0x8b8
  data: { type: 'all',
          sender: e.data.sender == 'WECHAT' ? 'wechat' : e.data.sender == 'default' ? 'default1' : e.data.sender,
          deteid: new Date().getTime() } });
```
* The Android twin is `app.js@0x2f48 +87..159`: mobileConnection intent **20500** from NoiseFit writes the same
  `system/msgdetehandle {type:'all', sender, deteid}` record, with the same WECHAT/default remap [C]. So hub `ancs`,
  channel 1 = the ANCS "NotificationRemoved" event, mapped to a sender tag [I, strong].
* No other `emq_ancs_*` hub/channel and no `ancs` dcm key or datatype exists in any launcher or SDK snapshot [C, grep
  over all disassemblies].
* `Tfiosx` is a false hit inside PNG data (`imagescharge/charging8.png`, `charginglow8.png`) [C].
* `GD_IOS` is a sender tag. Its icon is `massage_app` (`appNameList`, `notification.js@0x30 +185`, lit+0x2ca/+0x2bc),
  and the string tables hold the literal text "GD_IOS" (`values/strings.bin@0x18b8`). Which iOS app it stands for is
  [?].

### 1b. Content ingestion: `system.notification.onNotification` [C]
`initialMsg` (`notification.js@0x958 +157..177`) does
`this.notification_obj = {callback: fn@0xbb8.bind(this)}; notification.onNotification(this.notification_obj)`, with
`notification = require('system.notification')` (`@0x30 +2`, lit+0xb6). The callback `@0xbb8` runs these steps:
1. `if (ev.sender == 'default') ev.sender = 'default1'` (+0..11).
2. `emq.send({hub:'drv_spp_act', channel:0, data:'msg_push'})` (+37..50).
3. If `sender == 'missedcall'`: `dcm.setItemSync({pool:'system', key:'missedcall', data:{value:1, timestap:now}})`
   (+51..83).
4. `if (systemStorage.getItem('notificationEnable') != 1) { handleDeleteCount(); return; }` (+84..107). **Every
   notification is dropped unless SystemStorage `notificationEnable` == 1.**
5. `if (systemStorage.getItem('phoneConfig').phoneType == 2 && this.Msgpermissionlist[ev.sender] == 0)
   { handleDeleteCount(); return; }` (+108..147).
6. `if (ev && !ev.text_content) return;` (+148..158). **Notifications with an empty body are ignored.**
7. If the sender has no bucket in `manageMsgcluster`, set `ev.sender = 'default1'` (+159..199).
8. `Msgmanagehandler(page, ev)` stores it, `msgctrLoaderhandler(page, ev)` adds the list row,
   `msgPopuphandler(ev)` shows the popup, then `handleDeleteCount()` and return (+210..275). The code after +275
   (old `msgList` / `msgDetail` float path) is unreachable.

**Event fields actually read** [C]: `sender`, `id`, `arrived_time` (seconds: `new Date(ev.arrived_time*1000)` in
`@0x1560 +12..19`), `title`, `text_content`, `msg_type` (`TextMsg` / `PictureMsg` / `ScheduleMsg`, `@0x778 +3..17`).
The debug injector `appendMsg` (`@0x508`, which calls `notification.pushMsgSync(obj)` in `@0x640`) builds the full
object `{id, title, msg_type, notification_way, icon_path, sender, image_context_path, text_content, priority,
arrived_time}` (lit+0x770..0x7f6). This matches the 7 strings + 2 U32 of the phone-side `svc_notification_push`
(`docs/dfuture-protocol.md:533`) [C].
* No field holds an iOS **bundle id**. `sender` is already a short tag (`whatsapp`, `default`, ...), so the
  bundle → tag mapping happens in native code [I]. What tag an iOS **Shortcuts** notification gets (most likely
  `default` → `default1`) is [?].
* No ANCS `AppIdentifier`, `Subtitle`, `Date` string or `NotificationUID` field appears. `id` is the only
  identifier, and whether it is the ANCS UID is [?].

### 1c. Where it is stored [C]
* **In RAM only, in the launcher's module instance:** `manageMsgcluster[sender] = [ev, ...]`. There are 28 sender
  buckets plus `ota` (`@0x30 +374..462`). The cap is **30 per sender and 200 in total** (`hasMsgnum`): the oldest
  entry is spliced out (`Msgmanagehandler @0x778 +83..135`). Unread state lives in SystemStorage `msg_read_flag` and
  `msg_red_flag` (`@0x778 +245..306`).
* **Native queue:** `handleDeleteCount` (`@0x1018`) counts to 20 and then calls
  `notification.deleteAll({success,fail})`. The native layer therefore keeps its own copy that the launcher flushes
  [I]. There is no read call for it [C absence].
* **dcm `system` pool:** `msgdetehandle` holds only `{type:'all'|'single', sender, deteid}` deletion commands, and
  `missedcall` holds `{value:1, timestap}`. Neither holds message text [C].
* Nothing in `watch-dump` (only `data/storage/settings/dcm.fdb.0` was pulled) contains `text_content` or
  `arrived_time` [C].

**What a user app can call:** not a store read. The only content API is
```js
var N = require('system.notification');
var h = { callback: function (ev) { /* ev.sender, ev.title, ev.text_content, ev.arrived_time (s), ev.id */ } };
N.onNotification(h);   /* ... */   N.offNotification(h);      // same object, as launcher removeListener @0x3318 +42..54
```
For deletions, use `require('system.dcm').getItemSync({pool:'system', key:'msgdetehandle'})` or
`.onChange({pool:'system', key:'msgdetehandle', callback})` (the shape is from `manageMsgdete @0x1f70`) [C shape].

## 2. Message centre page, dedupe and clear

* **List** = mainWindow **card index 1**, list widget `msgListctrl1` inside `msg_panel`
  (`notification.js@0x958 +246..256`). It is wired in `pages/mainWindow/mainWindow.js@0x9a0` (onResume) `+38
  notify.initialMsg(this)` and torn down in onExit `@0x1928 +49 notify.removeListener` [C]. There is one row per
  sender (`panels/msgItem` or `msgItemHide`; the item id is the sender, and `msg_temp_obj`/`msg_insert_obj` hold
  `sender+'p'`).
* **Tap** (`onMsgTouch @0x2ef0 +668..735`): if the bucket has more than one entry, the launcher navigates to
  `pages/msglistctrl/msglistctrl` with `{msgarray: manageMsgcluster[sender]}`. Otherwise it opens
  `pages/msgDetail/msgDetail` with `{msgarray, detail: bucket[0]}`. `msglistctrl@0x168 +32` just copies
  `msgarray` from the query [C]. **No page reads a store. Everything is passed in from `manageMsgcluster`.**
* **Popup** = `pages/msgpopuppage/msgpopuppage` float page (`msgPopuphandler @0x1c58`, lit 74). It is suppressed
  by screen, AOD, lock and active-page checks.
* **Dedupe** is per-sender bucketing plus the 30/200 caps. There is no content or id dedupe on insert
  (`getMatchMsgItem` is only in the dead path) [C].
* **Clear/delete:** `dcm system/msgdetehandle` onChange (`manageMsgdete @0x1f70`, handler `@0x1fc8`):
  `type:'all'` empties `manageMsgcluster[sender]` and removes its row (+18..~300). `type:'single'` removes the entry
  whose `id == deteid` (`deteReadmsghandler @0x2470`, +304..). The producers are:
  - `iosMsgdelet*` (ANCS removal, §1a): `all`.
  - Android NoiseFit intent 20500 (`app.js@0x2f48`): `all`.
  - Reading a message on the watch (`msgDetail.js@0x590 +20..50`): `single` with `deteid = msgobj.id`.
* **Android vs iOS: one store.** Both arrive through the same `onNotification` callback into the same
  `manageMsgcluster` [C]. The only differences are the extra iOS-side permission filter (`phoneType == 2` → `senders`
  map, §1b step 5) and the source of deletions (emq `ancs/1` vs MC 20500) [C].

## 3. Connection model and gating

* **No bind or link gating in JS** [C]. `isMatched`, `system_matched_phone`, `system_new_phone`, `mobile.connect`,
  `bluetooth` and `linkStatus` occur **0 times** in `modules/notification.js`, `msgDetail`, `msglistctrl`,
  `msgpopuppage` and `msgTips`. `mainWindow.onResume @0x9a0 +38` calls `initialMsg` unconditionally. The launcher
  only reaches mainWindow after the guide/bind gate in `docs/activation-flow.md`, and that gate is already bypassed
  on this watch (`system.is_using_guide=0`).
* **Gates that do apply** [C]:
  - SystemStorage `notificationEnable == 1`, or everything is dropped.
  - `phoneConfig.phoneType == 2` → `Msgpermissionlist[sender] == 0` drops that sender. `Msgpermissionlist` is
    SystemStorage `senders` (`initialMsg +137..152`), and its onChange (`@0x1218`) maps `default:'0'|'1'` onto
    `default1`, `dingtalk`, `linkedin`, `viber`, `skype`, `kakaotalk`, `vk`, `alipay`, `signal`, `telegram` and
    `tiktok`.
  - Body non-empty.
  - The DND/`notification.message_display` switches affect only the popup.

  `phoneConfig` and `senders` are phone-written SystemStorage keys (`docs/dfuture-protocol.md:567-570`) [C]. They
  can be set from the PC with `svc_systemstorage_set` [I].
* **phoneType encoding:** 1 = Android, 2 = iOS inside `musicControl.js` (`@0x430` sets 1 on the Android path, and
  `@0x748` sets 2 on `ios_music_control` events) [C]. That `phoneConfig.phoneType` uses the same encoding is [I,
  strong].
* **iOS link is tracked natively, apart from NoiseFit's link:** `musicControl.js` takes Android link state from
  health datatype `mobile.connect` (`@0x820`) but iOS link state from emq `ios_music_control` channel 1
  `data.Type 1/0` = connect/disconnect (`@0x748`) [C]. This suggests the iOS BLE link (ANCS/AMS) is a native client
  that runs independently of NoiseFit's `mobile.connect` [I].
* **Advertising/solicitation:** the passive scan shows "no service UUIDs, no manufacturer data", only service data
  0xFCF8 (`docs/gatt-dump.txt:29-31`). bleak/WinRT does not report Service-Solicitation AD types, so whether the
  watch solicits ANCS (7905F431-…) is **[?]**. Who initiates the iPhone BLE bond (iOS Settings pairing vs NoiseFit
  via CoreBluetooth), and whether the native ANCS client needs NoiseFit to have bound first, is **[?]**: the client
  lives in `rtthread.rbl`, which was not pulled.

## 4. Can `com.claude.usage` subscribe live?

* **Hub `ancs`, channel 1: possible but useless.** The shape is `require('system.emq').onMessage({hub:'ancs',
  channel:1, callback})` / `offMessage(sameObj)` [C, `notification.js@0x680`, `@0x3318 +98..107`], but it carries
  only removals (`e.data.sender`), not text.
* **The useful hook is `system.notification.onNotification({callback})`** (§1c). The callback gets the full event
  with `title` and `text_content`, so the app can parse `"Claude: 198M ..."` live. Filter on `ev.title` or
  `ev.text_content` starting with "Claude", because `sender` will be a generic tag [I].
* **Reachability from a user app:** `/user/apps` apps already reach native `system.*` modules. `com.claude.usage`
  uses `mobileConnection` → `system.epush`, live and confirmed (`PROGRESS.md:685-695`) [C]. `app.json` has no
  permission field (apiLevel `{min:"2",target:"2"}` only; `docs/watch-app-api.md:278-283`) [C]. So
  `require('system.notification')` and `require('system.emq')` *should* load [I]. This is untested [?].
* **The emq style in docs** is `require('emq').createEP().onMessage('time.1', cb)` (old `emq`,
  `docs/watch-app-api.md` §4.4; `hardware.js` channels `key.0`, `hws.1..4`, `docs/sdk-modules.md` §4). The newer
  `system.emq.onMessage({hub, channel, callback})` object form is what the launcher, `titlePanel` and
  `musicControl` use [C].
* **Risks [?]:**
  - It is unknown whether native `onNotification` supports several listeners. If a second registration replaces
    the launcher's, the launcher loses notifications until its next mainWindow onResume re-registers. Always call
    `offNotification(sameObj)` in onHide/onExit.
  - The app only receives notifications while it is running. A third-party "manual" service is not started by the
    launcher (`docs/watch-app-api.md` §7).
  - Because no store read exists, a notification that arrived while the app was closed is lost to the app.
    Mitigation: cache the last match in `systemStorage` (`claude.usage.last`) and keep the PC push path.

## 5. Bonus: `musicControl.js` `ios_music_control`
iOS music uses a native emq hub, not the NoiseFit message channel. Commands go out on `system.emq.send({hub:
'ios_music_control', channel:0, data:'musicStart'|<button>})` (`@0x478`, `buttonMsgIOS`), and state comes back on
channel 1 (`@0x708` / `@0x748`). Android instead uses MC intent 21200 to `local.control` (`@0x4b0`) [C]. That the
native transport is AMS is [I]: the JS never names AMS.

## Unknowns (explicit)
1. The native bundle id → `sender` mapping, and the tag a Shortcuts notification gets.
2. Whether `id` is the ANCS NotificationUID. The only ANCS fields exposed are those in §1b.
3. Whether `system.notification` / `system.emq` load in a `/user/apps` app, and multi-listener semantics.
4. Whether the native ANCS client needs a NoiseFit bind or an iOS-initiated BLE bond. ANCS solicitation in the
   advertisement is not visible to bleak.
5. What `GD_IOS` stands for.
6. Whether the native notification queue has a read API that no shipped JS uses.
