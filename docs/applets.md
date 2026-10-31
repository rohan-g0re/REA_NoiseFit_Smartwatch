# Applets, mini-programs and watch faces on the ColorFit Pro 6 Max

Cloud session 6, 2026-10-31. Static analysis only: **nothing in this file has been checked against the real watch
yet.** Sources are the blutter decompiles of Fitbeing 2.8.10 (`fb`, Creek's own reference app, primary) and NoiseFit
5.4.8 (`nf`, cross-check), the native libraries and assets of both APKs, and Creek's public GitHub repos (CreekSDK,
OCCreekSDK, androidSDKDemo, CreekDeveloperGuide, static, flutter_creek_sdk). None of those inputs is committed.

**Evidence tags:** **[C]** = seen directly in code, bytes or a public file. **[I]** = inference, labelled as such.
**[?]** = unknown. Addresses are fb `libapp.so` addresses unless marked `nf`. Frame layout, CRC and fragmentation are
as in `docs/protocol.md` §3; message schemas are in `docs/creek.proto`.

Companion tool: `scripts/applet_tool.py` (every command below is `python scripts/applet_tool.py ...`, and every
subcommand that talks to the watch takes `--addr <MAC>`).

---

## 0. Summary

**Possible now (concrete, runnable):**

- **Watch faces (dials).** The whole chain is known byte for byte: the source zip layout, the `.bin` container the
  phone compiles (header, file table, LVGL image headers, raw LZ4 blocks, CRC-32), the BLE file-transfer layer
  (D1/D2/D4 frames, PRN acks, CRC-16/XMODEM), the file name convention (`<name>.bin`) and the dial SET/DELETE
  commands. Creek's public `androidSDKDemo` ships source dial zips (e.g. `a12345.zip`) that we can compile in pure
  Python and upload. A dial is already a "mini-program" of type DIAL in the firmware's bookkeeping.
- **Listing and deleting mini-programs.** The `applets` command (0,40) and its schema are known. Neither app sends
  it, but the request is a two-field protobuf, so we can build it ourselves [I].
- **Launching built-in apps.** `skillAppList` (7,43) with `protocol_skill_app_jump_operate` opens one of 40 system
  apps (weather, timer, compass, ...). It cannot launch an installed program.
- **Capability queries** (device info, function table, connect status, dial inquire, quick cards, app list) and
  **bind** (NORMAL, then ENCRYPTED re-check of the watch's `competent_data`). No RSA or cloud data is involved in BLE
  bind.

**Not possible from what the apps reveal:**

- **Installing a GENERAL (non-dial) mini-program.** There is no install opcode, no packer, no manifest schema, no
  sample package and no file-name convention for one, in either app or in any public Creek repo. **The GENERAL
  package format and the watch-side runtime are UNKNOWN.** No WebAssembly, WAMR, Lua or JerryScript runtime appears
  anywhere on the phone side; QuickJS exists only as a phone-side Flutter JS engine.
- **Giving an applet internet access through the stock apps.** The watch can send `protocol_http_request` (0,41),
  but both apps only log it. `protocol_http_reply` is not even compiled into the Dart code. A bridge of our own could
  answer it, but the watch-side contract is unverified.
- **An applet store in the cloud.** Fitbeing's 231 cloud paths include 5 dial endpoints and nothing for programs.

---

## 1. Command table

All frames use seq = 1, prioflag 01, version 01, code 00. `frameLen` is u32 little-endian = 11 + payload length.
"Body sent" means the request class is on `_isSkipCrc` (@0x2264e90 fb, @0x84ffac nf), so its protobuf body goes out;
a request whose class is not on the list goes out header-only (`frameLen 0x0b` + `00 00`, 13 bytes). For a PC client
the rule is simply: send the body when there is one [I].

### 1a. Command frames (11-byte header)

| CmdId | (b4,b5) | dir | request message → exact bytes | reply message, key fields | body sent? | who sends it |
|---|---|---|---|---|---|---|
| device | (00,01) | tx+rx | none (header-only) → `c1 01 01 01 00 01 0b 00 00 00 00 00 00` | `protocol_device_info`: tag 6 platform, 7 shape, 19 size_info, 27 bind methods, 29 | n/a | fb `getDeviceInfo` @0x21e35fc [C] |
| binding NORMAL | (00,05) | tx+rx | `protocol_bind_operate{1:NORMAL,2:REQUEST,3:ANDROID}` → `c1 01 01 01 00 05 11 00 00 00 00 08 01 10 00 18 00` | `protocol_bind_reply{1 bind_method, 2 bind_flag, 3 competent_data, 4 pairing_code}` | yes (cid 10998) | fb `FoundationCommand.bindingDevice` @0x21e5634 (bindType 1) [C] |
| binding ENCRYPTED (auth) | (00,05) | tx+rx | `{1:0,2:0,3:0}` → `c1 01 01 01 00 05 11 00 00 00 00 08 00 10 00 18 00` | same; app compares `competent_data` with its saved copy | yes | fb bindingDevice (bindType 0), called @0x21e3498 on reconnect [C] |
| binding REMOVE | (00,05) | tx+rx | `{1:2,2:0,3:0}` → `c1 01 01 01 00 05 11 00 00 00 00 08 02 10 00 18 00` | flag SUCCESS = unbound | yes | fb `GeneralController.unBind` → bindingDevice(2) [C] |
| binding PAIRING_CODE | (00,05) | tx+rx | request `{1:3,2:0,3:0}` → `... 00 05 11 00 00 00 00 08 03 10 00 18 00`; confirm `{1:3,2:SUCCESS(2),3:0}` → `... 08 03 10 02 18 00` | reply carries `pairing_code` (4) and maybe `competent_data` (3) | yes | fb bindingDevice(3, pairCode) [C]; confirm bytes [I] from field values |
| binding getAuthorizationCode | (00,05) | tx+rx | `{1:0,3:0}` → `c1 01 01 01 00 05 0f 00 00 00 00 08 00 18 00` | `competent_data` | yes | nf only, @nf 0xd07e1c [C] |
| table | (00,1e) | tx+rx | none → `c1 01 01 01 00 1e 0b 00 00 00 00 00 00` | `protocol_function_table` (88 fields; no applet/http flag) | n/a | fb `getTable` @0x20ec704 [C] |
| appTable | (01,1e) | tx | `protocol_app_function_table` (caller-built) | – | yes (cid 11002) | fb `FoundationCommand.setAppTable` @0x2163454 [C] |
| watchDial INQUIRE | (00,16) | tx+rx | `{1:INQUIRE(0)}` → `c1 01 01 01 00 16 0d 00 00 00 00 08 00` | `protocol_watch_dial_plate_inquire_reply`: 3 plate_version, 10 list_item{dial_type,version,dial_size,dial_name}, 11 total_size, 14 now_show_plate_name, 15 enable_compress (4 = LZ4), 18 all_plate_support_max | yes (cid 10766) | fb `getWatchDial` @0x21e82e4; also `onInstallSuccess` @0x2a5d484 [C] |
| watchDial SET | (00,16) | tx+rx | `{1:SET(1),2:"a12345.bin"}` → `c1 01 01 01 00 16 19 00 00 00 00 08 01 12 0a 61 31 32 33 34 35 2e 62 69 6e` | head.code 0 = OK | yes | fb `onSetPressed` @0x3555038 → `CreekInterface.setWatchDial` [C]; bytes [I] |
| watchDial DELETE | (00,16) | tx+rx | `{1:DELETE(2),2:"a12345.bin"}` → `... 00 16 19 00 00 00 00 08 02 12 0a 61 31 32 33 34 35 2e 62 69 6e` | head.code 0 = OK | yes | fb `onRemovePressed` @0x35528d4 → `delWatchDial` [C]; bytes [I] |
| mtu (connect status) | (00,22) | tx+rx | `{1:INQUIRE(1)}` → `c1 01 01 01 00 22 0d 00 00 00 00 08 01` | `protocol_connect_status_inquire_reply`: 2 get_tran_mtu_size, 6 spp_file_tran_prn, 8 ble_file_tran_prn | yes (cid 10883) | fb `getMtuSize` @0x22456b0 [C] |
| card (quick cards) | (00,1a) | tx+rx | `{1:INQUIRE(1)}` → `c1 01 01 01 00 1a 0d 00 00 00 00 08 01` | `protocol_quick_card_inquire_reply` (`quick_card_type` 0..25) | yes (cid 10986) | fb `getCard` @0x269ad10 [C] |
| app (button-shortcut list) | (00,26) | tx+rx | `protocol_app_list_operate{1:INQUIRE(1)}` → `c1 01 01 01 00 26 0d 00 00 00 00 08 01`; SET = `08 02` + `10 <app_list>` per entry [I: packed or not] | `protocol_app_list_inquire_reply` | nf yes (cid 1421), fb no (class tree-shaken) | nf `FoundationCommand.getAppList` @nf 0xd15118, `setAppList` @nf 0xd14e14; fb parse only (@0x20edfd0) [C] |
| **applets INQUIRE** | (00,28) | tx+rx | `protocol_min_program_operate{1:INQUIRE(0)}` → header-only `c1 01 01 01 00 28 0b 00 00 00 00 00 00`, or explicit `c1 01 01 01 00 28 0d 00 00 00 00 08 00` | `protocol_min_program_inquire_reply` (fields in §2) | class absent from both apps | **never sent by either app**; reply parsed @0x20ee104 [C]; bytes [I] from the schema |
| **applets DELETE** | (00,28) | tx+rx | `{1:DELETE(1),2:"test"}` → `c1 01 01 01 00 28 13 00 00 00 00 08 01 12 04 74 65 73 74` (general: `08 01` + `12 <len> <utf8>` per name) | same reply class [I] | class absent | **never sent by either app** [C]; bytes [I] |
| http (watch → phone) | (00,29) | rx-notify | watch sends `protocol_http_request{1 method,2 version,3 timeout,4 headers,5 url,6 body}` | phone reply `protocol_http_reply` is **never sent** (class absent) | – | parse @0x20ee13c; handler only logs, @0x21ecefc [C]; see §5 |
| skillAppList INQUIRE | (07,2b) | tx+rx | `protocol_skill_app_jump_operate{1:INQUIRE(1)}` → `c1 01 01 01 07 2b 0d 00 00 00 00 08 01` | `protocol_skill_app_list_inquire_reply{1 operate, 2 func_table, 3 repeated app_list}` | yes (cid 10827) | fb `AlexaCommand.getSkillAppList` @0x24e3290 [C] |
| skillAppList JUMP | (07,2b) | tx+rx | `{1:SET(2),2:<app_list>}`, e.g. weather 0x18 → `c1 01 01 01 07 2b 0f 00 00 00 00 08 02 10 18` | head.code | yes | fb `setSkillAppList` @0x25816a8, built by `CreekFirmwareCommand.controlSystemApp` @0x2581474 [C] |
| skill (exercise) | (00,2b) | tx+rx | `protocol_skill_control_exercise_operate`, operate=SET + caller fields | same class | yes (10841) | fb `setSkill` @0x2587190 [C] |
| skillTime | (01,2b) | tx+rx | `protocol_skill_timer_operate`, SET | `protocol_skill_timer_inquire_reply` | yes (10839) | fb `setSkillTime` @0x258ab64 [C] |
| skillStopwatch | (02,2b) | tx | `protocol_skill_control_template_operate`, SET | – | yes (10837) | fb `setSkillStopwatch` @0x25810dc [C] |
| skillWeather | (04,2b) | tx | `protocol_skill_weather_operate`, SET | – | yes (10831) | fb `setSkillWeather` @0x2577004 [C] |
| skillCall | (06,2b) | tx | `protocol_skill_phone_call_operate`, SET | – | yes (10828) | fb `setSkillCall` @0x257fc10 [C] |
| fileTran (multifile progress) | (00,42) | tx | `protocol_multifile_tran_control_operate` (types NONE/MUSIC/MAP/ACTION/COURSE/AI_PLAN) | – | fb yes (10881), nf no | offline-map upload only [C] |
| activeOta | (00,3c) | tx+rx | `protocol_active_ota_operate` | same | yes (11049) | out of scope here |

The "skill" family belongs to the voice assistant ("kriki"): it controls built-in apps (timer, weather, stopwatch,
exercise, call). It is not an applet or package concept [C].

### 1b. File-transfer frames (no 11-byte header)

These are raw `[type, seq] + body` writes on the same write characteristic (0x0814), one write-without-response
each, never fragmented. Replies are single notifications on 0x0813 whose byte 0 is the same type [C]. Full layouts
are in §3.

| type | name | sent by the phone? | body |
|---|---|---|---|
| D1 | start | yes, CreekUpload | `u32 fileSize, u32 originalSize, u8 PRN, name\0` |
| D2 | middle | yes | raw chunk of `tranMtu` bytes |
| D3 | queryIndex | yes, OTA resume only | none |
| D4 | end | yes | `00 + u32 crc16(file)` |
| D5 | help | Alexa/voice uploads only | [?] |
| D6/D7/D8 | noCrcStart/Middle/End | Alexa/voice uploads only (`file.pcm`) | D6 = D1 layout with fileSize ≠ originalSize |
| DA/DB/DC | downStart/Middle/End | watch-initiated (watch → phone transfer, log "固件请求上传") | [?] |

D9 does not exist; an unknown byte decodes as `start` [C].

---

## 2. A. Applet code paths in the Dart SDK

**min_program (`applets`, 0,40).** Both apps can decode the reply but cannot build the request [C]:

- `applets.pb.dart` in fb contains only `protocol_http_request` (cid 10999), `protocol_min_program_inquire_reply`
  (cid 11000) and `protocol_min_program_list_item` (cid 11001). `protocol_min_program_operate` was tree-shaken away:
  no class id, no `create`, no pool string. nf is the same. The iOS `App.framework` AOT in CreekSDK also lacks it.
- `CmdId.applets` is referenced in exactly two places: `CmdIdMapper._map` @0x212b284 (group 40, item 0) and
  `parsingData` @0x20ee104, which calls `protocol_min_program_inquire_reply.fromBuffer` and hands it to a pending
  callback. No getter of the reply survives, so no app code reads its fields.
- There is no `getMinProgram`/`delMinProgram`-style API in the iOS wrapper, the Android `CreekManager`, any of the
  seven `flutter_release` builds, or the developer guide [C].

Reply schema (`docs/creek.proto` L423-447; Chinese comments from `CreekSDK/.../applets.pb.swift`):

| # | field | meaning |
|---|---|---|
| 1 | operate | INQUIRE 0 / DELETE 1 |
| 2 | formula_mode | 0 = count by memory size, 1 = count by number |
| 3 | framework_version | "1 byte framework version" |
| 4 / 5 | total_num / used_num | all programs |
| 6 / 7 | used_dial_num / user_general_num | DIAL / GENERAL programs in use |
| 8 / 9 / 10 | total_size / used_dial_size / used_general_size | bytes |
| 11 | enable_compress | 0 none, 4 = LZ4 |
| 12 | all_support_max_num | maximum number of programs |
| 13 | list_item[] | `{1 type (NULL 0, GENERAL 1, DIAL 2), 2 version, 3 size, 4 name (max 30 bytes)}` |

The layout mirrors `protocol_watch_dial_plate_inquire_reply` (framework_version ↔ plate_version, same LZ4 flag 4).

**List and delete for our own client [I].** The request frames in §1a are built from the schema. Two forms of
INQUIRE exist because operate = 0 is the proto3 default: a standard encoder emits no body, while Dart protobuf would
emit `08 00` if the field were set explicitly. Whether the firmware answers the header-only form is [?]; the tool
tries header-only first, then the explicit form.

**Launch.** The only "open an app" path is `skillAppList` (7,43) with `protocol_skill_app_jump_operate
{operate=SET(2), app_type=<app_list>}` [C]:

- Caller chain: `CreekAiFuncCaller._handleSystemAppControl` @0x2580570 (JSON keys `operation` "open"/"close",
  `system_app_type`, `value`; gated on `protocol_voice_assistant_function_table.aiApplicationSkillSupport`) →
  `CreekFirmwareCommand.controlSystemApp` @0x2581474 (looks the key up in `AiAppConfig.systemAppMap`) →
  `setSkillAppList` @0x25816a8.
- The app first fetches the allowed list with `getSkillAppList` and refuses apps not in it ("kriki 打开app
  不支持跳转当前APP").
- `app_list` enum (40 entries): activity 0, workout 1, workout records 2, heart rate 3, sleep 4, body temperature 5,
  stress 6, blood oxygen 7, menstrual cycle 8, health snapshot 9, cardio fitness 10, training load 11, voice memos 12,
  breathing 13, hydration 14, alipay 15, schedule 16, alarm 17, timer 18, stopwatch 19, calculator 20,
  phone call 21, compass 22, altimeter & barometer 23, weather 24, camera controller 25, music 26, world clock 27,
  find phone 28, settings 29, sos 30, headphone connect 31, qr code 32, pomodoro 33, prayer 34, whatsapp 35,
  ai translation 36, nfc 37, ai dial 38, training plan 39 (`APP_LIST_TRAINING_PLAN`, missing from `creek.proto`).
  None of them is a mini-program slot [C].

**App list (0,38)** is the button-shortcut list ("按键快捷获取/设置"), not an applet list. nf sends it, fb only parses
it [C].

**Skills** (`skill.pb.dart`, (x,43)) are voice-assistant controls: exercise START/STOP/PAUSE/RESUME, timers,
templates (stopwatch ... sleep data), weather, music, phone call, app jump [C]. Fitbeing has `SkillHub.svg` and
`ProgramClose.svg` icons, which suggest a "Skill Hub"/"Program" UI [I], but the route
`/firmware/application-view` is an empty stub page [C].

**`appletInstanceId`** is field 12 of `nfc_card_item` (`nfcCard.pb.dart:511`): the NFC bank-card secure-element AID.
Unrelated [C]. `shareMiniProgram`/`entranceMiniProgram*` are WeChat (fluwx) strings [C].

**No install path.** `CreekUpload.upLoadFile` (creek_upload.dart) switches on the file-name suffix: `.track .ota .zip
.contact_icon .course .geobin .user_icon .fs .bin .agnss .gnss`. No applet type, no reference to
`MINPROGRAM_TYPE_GENERAL` [C]. `app.json`/`AppJsonModel` is the watch-face editor template, not a program manifest
(§4). `/creek/ide.sh` is a phone-side debug copy written when the upload name matches "phone" (the `.phone`
phone-book upload) [C for the write; I for the match semantics]; it does not change what is sent.

---

## 3. Install path (BLE file transfer) and the dial install chain

### 3a. Transport facts [C]

- File frames are **not** wrapped in the C1 header and are not fragmented. Each is `[type, seq] + body`, written as
  one write-without-response by `characteristicToWriteValue` @0x20df8fc on the command characteristic (0x0814).
- The notify dispatcher (closure @0x21e895c) sends byte 0 ∈ {C1,C2,C3,CC,CD} to the command reassembler, {D1..D8} to
  `CreekUploadNotice`, {DA,DB,DC} to the download notice.
- Reply layout (`CreekReplyModel.uint8ListToModel` @0x21bd938):

  | off | size | field |
  |---|---|---|
  | 0 | 1 | type echo (D1..D4) |
  | 1 | 1 | seq |
  | 2 | 1 | status (if len > 2): 0 = OK, else error code (§3e) |
  | 3 | 4 | u32 LE value1 (if len > 6): bytes received so far (D2/D3) |
  | 7 | 4 | u32 LE value2 (if len > 10): CRC-16/XMODEM of `file[0:value1]`, zero-extended (D2/D3) |

### 3b. Frames the phone sends [C]

**D1 start** (built in `startUpFile` @0x21be35c):

```
D1 00                  type, seq 0
u32 LE fileSize        = len(file)
u32 LE originalSize    = len(file) again (differs only for compressed Alexa audio)
u8     PRN             packets per ack group
name   UTF-8 + 00      only if the name is < 64 UTF-16 units; otherwise no name bytes at all
```

Quirk @0x21be79c: if the name plus terminator is exactly 64 bytes, one more `00` is added. No CRC, type or path field.

**D2 middle** (`middleUpFile` @0x21bee38, packet closure @0x21bfcec): `D2 seq` + raw chunk, no length or offset.

- Chunk size = `tranMtu`, from connect-status field 2 `v`: v > 450 → 440, v > 180 → v − 10, else v − 2 (@0x2247160).
  A D2 write is `tranMtu + 2` bytes (442 for a large MTU, so ATT MTU ≥ 445).
- `packets = ceil(len / tranMtu)`, `groups = ceil(packets / PRN)`. seq = `10*g + i` (group g, packet i), so it collides
  and overflows on big files; the watch almost certainly ignores it [I].
- Per group: send PRN packets back-to-back, then wait for **one** D2 ack (20 s timeout). The ack's value1/value2 are
  the cumulative offset and cumulative CRC; the app recomputes CRC-16 over the new range continuing from the previous
  value (`getNewCRC` @0x21c12e8) and compares.

**D3 queryIndex** (`queryPosition` @0x21bba4c): `D3 00`. Used only to resume `.ota` uploads.

**D4 end** (`endUpFile` @0x21bcde4): `D4 00 00` + u32 LE `crc16(whole file)` = 7 bytes.

### 3c. PRN, timing and retries [C]

- Default PRN = 50 (`CreekUpload._internal` @0x21cd870), replaced on connect: `ble_file_tran_prn` (connect-status
  field 8) **only if the platform is JX_3085S**; any other platform forces PRN = 15 (@0x224714c). Which variant our
  watch is: [?] (expect 15).
- `startUpFile` waits 2 s before D1 (app quirk, not required by the protocol [I]).
- Each step has a 20 s timeout. Write retries: D1/D3/D4 up to 20× with 1 ms pauses; D2 up to 30× with backoff
  1/10/30/100/200 ms.
- A D1 or D4 timeout, or a failed D2 group, restarts the whole upload from a fresh D1 (offset 0 for non-OTA), up to
  3 attempts.
- Guards: not connected → error 18; another upload running → error 16.

### 3d. Step outcomes [C]

| step | expected reply | app check | on failure |
|---|---|---|---|
| D1 | `D1 seq status` | status 0 → send data | "开始帧失败", error = status |
| D2 group | `D2 seq 00 off32 crc32` | CRC-16 over the new range matches value2 | "发送帧失败" / "crc校验失败" → group fails |
| D3 | `D3 seq status off32 crc32` | status 0 and CRC matches → continue from off | CRC mismatch: 17; else fresh D1 |
| D4 | `D4 seq status` | status 0 → success ("上传成功的文件") | "结束帧失败", error = status |

### 3e. Error codes [C]

Watch status byte (`CreekUpCode.errerMap` @0x21cd1b8, Nordic-style; also in Creek's `file-upload-errors.md`):
0 success, 1 SVC handler missing, 2 SoftDevice not enabled, 3 internal, 4 no memory, 5 not found, 6 not supported,
7 invalid parameter, 8 invalid state, 9 invalid length, 10 invalid flags, 11 invalid data, 12 invalid data size,
13 timeout, 14 null pointer, 15 forbidden.
App-side: 16 upload busy, 17 aborted / CRC fail, 18 not connected / timeout / cancelled, 200 invalid OTA package,
210 BT not connected, 211 timeout, 212 failed to send.

### 3f. Name conventions per upload kind

The watch picks the kind **only from the name suffix**; there is no path or type field [C for the phone side; I for
the watch side].

| kind | name | notes |
|---|---|---|
| dial (regular, photo, video, custom) | `<fileName>.bin` | demos: `"$titleName.bin"`, `photo.bin`, `video.bin`, Flutter doc `res.bin` |
| firmware OTA | `*.ota` (default part `res.ota`); a `.zip` is unpacked and each part uploaded | resume via D3 |
| music | `music.track` | SPP on Android; end status ignored |
| ephemeris | `ephemeris.agnss`, `ephemeris.gnss` | |
| sport guide / courses | `sport.course`, `*.course` | |
| maps | `*.geobin`, `*.map.NAND.1.fs`, `*.bmap.NAND.5.fs` | offline map also uses fileTran (0,66) for progress |
| icons | `*.contact_icon`, `*.user_icon` | |
| phone book | `*.phone` | iOS doc comment |
| logs / raw data | `*.log`, `*.rawdata` | iOS doc comment |
| Alexa voice | `file.pcm` | D6/D7/D8 |
| **GENERAL program** | **none known** | [?] |

**Correction to `docs/protocol.md` §8:** `/creek/dial.bin`, `/creek/offline.agnss`, `/creek/offline.gnss`,
`/creek/user.user_icon` and `/creek/ide.sh` are **phone-side debug copies** written to the app's documents directory
inside `upLoadFile` (@0x21bae28 etc.), not paths on the watch [C].

### 3g. Worked example

Dial file F, name `test.bin`, length 0x1234 (4660), crc16(F) = 0xABCD, tranMtu 440, PRN 15:

```
TX  D1 00 34 12 00 00 34 12 00 00 0F 74 65 73 74 2E 62 69 6E 00        (20 bytes)
RX  D1 xx 00                                                             status 0 = accepted
TX  D2 00 <F[0:440]>  D2 01 <F[440:880]>  ...  D2 09 <F[3960:4400]>  D2 0A <F[4400:4660]>   (11 packets, 1 group)
RX  D2 xx 00 34 12 00 00 CD AB 00 00                                     offset 0x1234, crc 0xABCD
TX  D4 00 00 CD AB 00 00                                                 (7 bytes)
RX  D4 xx 00                                                             status 0 = stored
```

### 3h. Dial install chain (how the app does it) [C]

1. Cloud gives a **zip** (`packageUrl`). The app saves it as `<app>/dial/<x>/<fileName>.zip`
   (`dialZipPath` @0x2a7f898); `fileName` = the URL basename without `.zip` (`DialModel.getFileName` @0x3539568).
2. It extracts the zip (`Archives.extract`) and compiles `<dir>/firmware/**` into a `.bin` with
   `CreekRegularDialSDK.encodeDial` → `DialTool.encode` (or `encodeActRes` on JX_3085E). Photo, video and custom
   dials take the same route through their SDK classes.
3. `DialBaseController.installDial` @0x2a5c750 checks free space locally against the last dial INQUIRE (offering
   to delete a dial if full), writes `<fileName>.bin`, and queues `UploadModel(name = "<fileName>.bin", bytes)`.
   No BLE command precedes the upload.
4. D1/D2/D4 as above.
5. `onInstallSuccess` @0x2a5d484 sends a dial INQUIRE. **The app sends no SET after install** [C]; the watch
   applies or lists the dial by itself [I].
6. SET and DELETE (`onSetPressed` @0x3555038, `onRemovePressed` @0x35528d4) send `dial_name = "<fileName>.bin"`.
   So **`dial_name` must equal the transferred file name, including `.bin`** [C for the app; I that the watch
   requires it]. The 30-byte `name` inside the `.bin` header (from dial.json) is a separate field.

---

## 4. Package formats

### 4a. Dial `.bin` container (`DialTool.encode` @0x2a5f158, nf @0xb0fa1c) [C]

All integers little-endian, no padding between header fields.

**Header (40 bytes) + CRC (4 bytes):**

| off | size | field |
|---|---|---|
| 0x00 | 30 | `name` from dial.json, UTF-8, truncated to 30, zero-padded |
| 0x1E | 4 | magic `21 43 A5 5A` |
| 0x22 | 1 | `dial_type` (dial.json; enum 1 GENERAL, 2 PHOTO, 3 WALLPAPER, 4 CUSTOM, 5 GENERAL_AOD, 6 AOD; samples also use 9 = video) |
| 0x23 | 2 | `dial_version` (dial.json) |
| 0x25 | 2 | file count N |
| 0x27 | 1 | compression: 4 = LZ4 (`encode`), 0 = none (`encodeActRes`) |
| 0x28 | 4 | CRC-32 over bytes `[0x2C .. EOF]` |

The CRC (`crc_check.dart` @0x2a61170) is a nibble-table CRC-32, poly 0xEDB88320 reflected, init and xorout
0xFFFFFFFF, which is standard **CRC-32/IEEE = `zlib.crc32`**. This is separate from the CRC-16/XMODEM of the
transfer layer.

**File table** at 0x2C, N × 38 bytes: `name[30]` (basename with extension, zero-padded), `u32 absolute offset`,
`u32 size`. The first data offset is `44 + 38*N`; each next one is previous offset + previous size (no alignment).

**Order** (= data order): `dial.json` first, `file.json` second, other `.json` files, then every non-JSON file in
directory-listing order [I: not sorted]. The listing (`FileTool.dialFileList` @0x2a74148) walks only `<dir>/firmware`
recursively and skips `.DS_Store`, `.lz4` and `app_preview.png`.

**Data:** JSON files raw (not compressed). Images are chosen by name substring, checked in this order:

| name contains | encoder | payload | cf |
|---|---|---|---|
| `_8888.` | `encodeARGB8888` @0x2a69b64 | header + LZ4(4 B/px; order B,G,R,A [I], alpha 255 if none) | 0x18 |
| `_0888.` | `encodeRGB888` @0x2a69668 | header + LZ4(3 B/px) | 0x0C |
| `_0008.` | `encodeIndex0008` @0x2a6906c | header + native `creek_index_convert` output (not LZ4) [I: palette inside] | 0x0A |
| `_0565.` and `.jpg/.jpeg` | `encodeJPEG` @0x2a68fc4 | header + raw JPEG bytes | 0x07 |
| `_0565.` otherwise | `encodeRGB565` @0x2a6125c | header + LZ4(RGB565 little-endian, 2 B/px, row-major) | 0x04 |
| none of these | – | zero-length entry [I] | – |

Pre-processing: `background*.jpg` files are re-saved [I]; `.bmp` and `preview` files are cropped to the dial size.

**Image header** (`_encodeImageHeader` @0x2a61f78), 4 bytes, LVGL v8 `lv_img_header_t`: as a u32 LE,
`cf | w << 10 | h << 21` (w and h 11 bits each).

**LZ4** = `package:lz4` → `LZ4_compress_default`: a raw LZ4 **block**, no frame, no size prefix. The uncompressed size
comes from `w*h*bpp`.

### 4b. ActRes variant (JX_3085E only)

`CreekRegularDialSDK.encodeDial` @0x354ec64 calls `encodeActRes` @0x2a75414 only when the dial platform is
JX_3085E (enum 0 JX_3085C, 1 JX_3085L, 2 JX_3085E, 3 JX_3085S). Differences [C]: byte 0x27 = 0; every payload
zero-padded to a multiple of 4 with the padded size stored; the table region aligned to 4; images via the native
`Actres.encodeImage`; the CRC-32 covers the aligned tables plus the data. **NoiseFit 5.4.8 has no `encodeActRes` and
hard-codes LZ4**, so our watch should take the plain `encode` path [I: confirm byte 0x27 = 0x04 and the platform tag
in device info].

### 4c. Actions `.res` native container (`libcreekActRes.so` fb, `libactRes.so` nf) [C]

Used by the native image encoder and the `.sty`/`.res` template editor. No such file exists in either APK.

Header, 16 bytes: `"RES\x19"` (`52 45 53 19`), u16 entry count, u16 `0xC000`, u8 0, u8 string format, u16 SaveFile
arg2, u8 0, u8 extended-entry flag (fb), u8 compression mode (fb), u8 0.

Entries (count × 16 at offset 16): `u32 offset`, `u16 len_lo`, `u8 type`, `char name[8]`, `u8 len_hi`
(`len = len_lo | len_hi << 16`). Picture payloads start with `u16 w, u16 h`.

LZ4 stage (`ResLZ4::res_pic_compress` @0xb4250): per entry `LZ4_compress_HC(level 12)`, raw block; type remapped
1→0x0E, 0x0B→0x0F, 0x1E→0x1F, 0x20→0x21, 0x22→0x23, 0x24→0x25; 0x26 = raw JPEG (payload starts `JPEG`); 0x27 = custom
tile compression; payloads padded to 4; `len = compressed + 4`.

`.sty` (partial): 8-byte header (u32 scene count, u32), 36-byte scene records, names hashed as FNV-1 32-bit over the
uppercased name with a zero basis.

### 4d. Source dial zip layout [C from the samples and Dart paths]

```
<fileName>/firmware/dial.json   required; first table entry
<fileName>/firmware/file.json   optional; second entry: item[]{name, format}, fade_item[]
<fileName>/firmware/**          images: *_0565.png|.bmp|.jpg, *_8888.png, *_0888.png, *_0008.png, preview_0565.bmp
<fileName>/app/app.json         phone-side editor manifest; NOT sent to the watch
<fileName>/app/app_preview.png, app/sn/, app/sn_bg/, app/clock_position/ ...
```

- **dial.json** head keys (`DialJsonHeadModel.fromJson` @0x2a73118): `frame_version`, `dial_version`, `name`,
  `preview`, `screed_preview`, `dial_type`, `resolution_ratio` (e.g. "466x466"), `platform` ("ats3085c"/"ats3085s"),
  `size`, `describe_name`, `cur_sn`, `sn_draw_bg`, `sn_count`, `sn_list`, `preview_list`, `enable_pic_compress`,
  `app_preview` (`compress_size` also appears in the NoiseFit sample). Body: `item[]`, `fade_item[]` of widgets
  `{widget, type, serial_number, x, y, w, h, centerx, centery, radius, rotation, color, color_list, count, file,
  picture, position_list}` plus `font`, `fontnum`, `array_img`, `anim_img`, `frame`, `duration`, `align`, ...
- **app.json** keys (`AppJsonModel`): `preview_ratio`, `background`, `data`, `file`, `sn`, `scale`, `planet`,
  `color`, `fade_color`, `sn_color`, `sn_color_sel`, `clock_position`. Used only by the custom/photo/video editors
  to rewrite dial.json and swap images. **It is not an applet manifest.**

Public samples (`androidSDKDemo/app/src/main/assets/`, also in the CreekSDK/OCCreekSDK examples): `a12345.zip`
(dial "Col06_1206_03", frame_version 1, dial_type 1, 466×466, ats3085c), `S6L8UQJij6O78LFmcwr03gykzn02.zip`
(frame 6, type 6, ats3085s, has app.json), `CW06G_TITAD101_01.zip` (frame 10, ats3085c, enable_pic_compress 1),
several more type-6 dials, `video.zip` (type 9, 480×480). **No compiled `.bin` sample exists in any repo or APK.**
NoiseFit's `gui_dial*.bin`, `header*.bin` and `dial/style/*` are TopStep (`TOPSTEP\x01`), not Creek.

### 4e. OTA container identification [C]

- `.ota`: magic `fa ee eb de`, then an inner entry named `zephyr.bin` whose image starts `5a 87 78 a5`
  (Zephyr-based firmware [I]).
- OTA `.zip`: `Upgrade Package/ota.json` `{otaFrameVersion, otaFileType, otaWatchBatteryRequire,
  otaPhoneBatteryRequire, rule[{name, version}]}` + the `.ota` parts.
- `unpack` only identifies these; firmware modification is out of scope.

### 4f. GENERAL programs: what the apps reveal

**The GENERAL program package format is UNKNOWN from the apps.** What exists is:

- the type enum (`MINPROGRAM_TYPE_GENERAL = 1`, "普通小程序"), the INQUIRE/DELETE operations, and the reply fields
  `framework_version`, `user_general_num`, `used_general_size`, `enable_compress`;
- nothing else: no packer, no manifest model, no sample, no install opcode, no file suffix, no cloud endpoint [C].

Runtime evidence [C]: no WAMR, `iwasm`, WebAssembly runtime, Lua VM or JerryScript in any native library or dex of
either app. The only `.wasm` files are Flutter-web AVIF codecs. QuickJS (`libfastdev_quickjs_runtime.so`,
`package:flutter_js`) runs **on the phone** in Fitbeing; nothing ties it to the watch. The "Actions 2nd-gen chips
support WebAssembly" claim in the brief is marketing, not evidence from these inputs.

For comparison only: NoiseFit also bundles other vendors' program installers (RT-Thread Persimwear
`user_app_install` over urpc with a JSON-manifest archive; IDO `MINIPROGRAM_CONTROL_START/GET/DELETE`). Neither is
Creek, and neither applies to this watch [C].

---

## 5. B. HTTP proxy (watch → phone, `http` 0,41)

**There is no phone handler.** [C]

- `parsingData` @0x20ee13c decodes `protocol_http_request`. Watch-initiated frames go to `UpdateNotice.getNotice`
  @0x21eb314; the http branch (@0x21ecefc..0x21ecfbc) type-tests the message, logs `"固件http通知" +
  msg.toDebugString()` (tag zx040a) and returns. No other call.
- The only gate is `head.code == code0`. No allowlist, no size limit, no header handling, no function-table flag.
- `protocol_http_reply` is absent from both Dart binaries and from the iOS AOT. NoiseFit's dex has generated Java
  classes `Applets$protocol_http_reply`, but nothing calls them [I].
- `creek_blue_manage/http/http_request.dart` is the SDK's own dio client for `open.creekcould.com`; it is never
  called from this branch.

**Schema** (`creek.proto` L407-421; comments from the Swift protos):

| message | fields |
|---|---|
| `protocol_http_request` (watch → phone) | 1 method (POST 0, GET 1, DELETE 2, PUT 3), 2 version ("http version"), 3 timeout ("2 bytes, seconds"), 4 headers (bytes), 5 url (bytes, "128 bytes"), 6 body (bytes) |
| `protocol_http_reply` (phone → watch) | 1 status ("2 bytes HTTP status"), 2 headers (bytes), 3 body (bytes), 4 filename ("file name, optional") |

**What a bridge would have to send [I].** Reply on CmdId http (00,29) with a body (the stock `seedData` path would
drop it, since the class is not on `_isSkipCrc`). Example: status 200, no headers, body "hi":

```
payload  08 C8 01 1A 02 68 69                       status=200, body="hi"   (7 bytes)
frame    C1 01 01 01 00 29 12 00 00 00 00 08 C8 01 1A 02 68 69
```

With explicit empty headers the payload is `08 C8 01 12 00 1A 02 68 69` and frameLen 0x14. Bodies larger than one
write are fragmented as in `protocol.md` §3c. The phone's seq is its own counter, never an echo [C]. Unknowns: the
encoding of url/headers, the unit of timeout, whether the reply really uses (00,29), and whether `filename` makes
the watch save the body as a file. Which watch feature sends these requests is also unknown; a BLE capture while an
on-watch program runs would settle it.

---

## 6. D. Cloud

| host | use |
|---|---|
| `https://cloud-global.creekcould.com` (test `http://cloud-global-test.creekcould.com:9501`), `cloud-frankfurt` | Fitbeing app backend; region node from `/service-user/v1/country/serverNode` |
| `https://open.creekcould.com` | Creek SDK "open" API: `/v1/upgrade`, `/v1/flp/key`, `/v1/route/gpx`, `/v1/chat*`, `/v1/voiceAssistant`, `/v1/azure/tts|stt`, `/v1/asr/realtime`, `/v2/ephemeris/*`. Headers `Key-Id` + `Signature` (RSA-encrypted UTC time [I]) |
| `https://cloud-nanjing.creekcould.com/v1/chat` | AI chat |
| OSS `oss-creekcould-com.oss-cn-shenzhen.aliyuncs.com` | banners only |

Dial endpoints (Fitbeing, POST JSON, header `Authorization` token when logged in) [C]:

| path | body | response |
|---|---|---|
| `/service-parts/v1/dial/classify/pb/list` | firmwareId, appFrameVersion, firmwareFrameVersion, customerCode, snCode | protobuf `DailMallList{DailMall{..., dialPageDTOList[{packageUrl, packageSize, previewUrl, fileName, dialVersion, ...}]}}` |
| `/service-parts/v1/dial/pages` | dialClassifyId, pageNum, pageSize + the above | JSON list of DialModel |
| `/service-parts/v1/dial/listFirmware` | the 5 keys above | AllDialModel |
| `/service-parts/v1/dial/profile` | same | ProfileDialModel |
| `/service-parts/v1/dial/classify/isUpdate` | + lastUpdateTime | {isUpdate, updateTime} |

**No applet, mini-program, skill-market or app-store endpoint** exists among Fitbeing's 231 `/service-*` paths or in
the SDK strings [C]. Real dials come from the signed `packageUrl` returned by these endpoints (needs a login) or,
for us, from the public source zips in `androidSDKDemo` (§4d). Creek's guide says a cloud dial matches when the
watch's `plate_version` ≥ the dial's and the device id is listed [C, `flutter/watch-faces.md`].

---

## 7. Bind

**Flow** (`FoundationCommand.bindingDevice` @0x21e5634; sequence in `deviceToDiscoverServices` @0x21e2d5c) [C]:

1. Connect, discover 0x0814 (write) and 0x0813 (notify), enable notifications.
2. If this is a reconnect to an already-bound watch: send bind **ENCRYPTED** (bindType 0). Otherwise skip.
3. `getDeviceInfo` (header-only).
4. If a new bind is wanted: send bind **NORMAL** (bindType 1). On success: function table → OS BLE pair (if
   `function_table.ble_hid_pair`) or classic BT socket → save `competent_data` → device info → dial INQUIRE.
5. Then connect-status (MTU) inquiry. No MTU inquiry happens before bind.

Request: `bind_method` from bindType (0 ENCRYPTED, 1 NORMAL, 2 REMOVE, else PAIRING_CODE; CONFIRM 4 is never sent),
`bind_flag = REQUEST(0)`, `bind_phone = ANDROID(0)` hard-coded with no platform branch (so the iOS build also sends
ANDROID [I]). `userid` and `accountid` are never set: **no cloud or account data is in the BLE bind**. Dart writes
fields even when they are 0, so `10 00 18 00` is on the wire. Frames are in §1a. Timeout 20 s, no retry.

**Outcomes** (reply handler @0x21e6e08) [C]:

| reply `bind_flag` | meaning | app action |
|---|---|---|
| SUCCESS (2), NORMAL | bound | table → pair/socket → save `competent_data` → device info → dial inquire |
| SUCCESS (2), REMOVE | unbound | delete local bind, remove OS bond |
| FAILED (1) | refused | fail callback |
| BOUND (3) | **bound to another phone** [C for the enum; I for the meaning, matching Creek's guide "check the watch is not bound to another phone"] | fail callback, no special handling |
| NEED_CHARGERING (6) | must be on charger | `BindError.NOTCHARGED` |
| head.code ≠ 0 | error | fail callback |

**Authorization = ENCRYPTED re-check.** The ENCRYPTED request carries no token. The watch answers with
`competent_data` (tag 3); the app compares `jsonEncode(competent_data)` with the copy it saved at the first bind
("授权码匹配成功" / "授权码匹配失败"). A mismatch deletes the local bind and removes the OS bond. So
`competent_data` is a watch-generated token handed out on first bind and checked on reconnect [I].

**Pairing code** (bindType 3): the first reply carries `pairing_code` (and maybe `competent_data`); the UI shows or
asks for the code; the app then sends PAIRING_CODE again with `bind_flag = SUCCESS(2)` if the code matches.

**No RSA in BLE bind.** `protocol_public_key_operate` and the RSA keys serve the HTTP/cloud side only [C].

Whether the firmware refuses ordinary requests before bind is [?]; the pre-bind gating seen is app-side only
("未绑定不发送给固件").

---

## 8. Roadblocks (most severe first)

1. **GENERAL package format unknown, no sample.** No packer, manifest, suffix or install opcode in either app or any
   public Creek repo. Blocks GENERAL applets outright.
2. **Watch-side runtime unknown.** No WASM/JS/Lua runtime evidence on the phone side; `framework_version` is the
   only hint, and its meaning is unknown. Even with a package format we would not know what code to put in it.
3. **Possible signing of GENERAL packages [?].** Dial `.bin` files carry only a CRC-32 and no signature field [C];
   nothing is known for GENERAL programs. OTA images likely have secure-boot checks [I], which stay out of scope.
4. **HTTP proxy contract unverified.** No phone implementation exists to copy; reply CmdId, field encodings and the
   trigger are guesses.
5. **Bind and single connection.** The watch is bound to the owner's iPhone. A laptop BIND_NORMAL may return BOUND,
   or may succeed and displace the phone bind [?]. The phone's Bluetooth must be off during laptop sessions.
6. **iOS path.** The official CreekSDK iOS/Android wrappers have no applet API and no raw-command API
   (`sendCommand` exists only in Flutter); applet list/delete from our iOS app needs either the Flutter API or our
   own BLE stack.
7. **Platform variant.** JX_3085C/L/S/E changes PRN (15 unless 3085S) and the dial encoder (ActRes for 3085E). The
   device-info reply settles it.
8. **Laptop BLE limits.** D2 writes are `tranMtu + 2` bytes; a small negotiated ATT MTU on Windows ARM64 means smaller
   chunks, whose acceptance by the watch is untested [?].

---

## 9. Feasibility verdict

- **Watch faces: feasible now.** Every byte from source zip to activated dial is documented and implemented in
  `applet_tool.py` (`dial-pack`, `dial-upload`, `--set`). It needs one live run to confirm the CRC/LZ4/naming
  details. A dial is also the only known way to put our own content on the watch.
- **Listing/deleting mini-programs: probably feasible**, with frames built from the schema. The reply will show
  whether the firmware has a GENERAL-program framework at all (`framework_version`, `all_support_max_num`,
  `user_general_num`).
- **GENERAL ("hello world") applets: blocked.** The package format and runtime are unknown and nothing in the apps,
  the SDK or the cloud reveals them. Progress needs an outside source: a real GENERAL package from a device that has
  one installed, firmware-side knowledge, or Creek documentation.
- **HTTP proxy: unusable with the stock apps** (they never reply). A bridge of our own could reply, but only after a
  capture shows a real request; until then it serves nothing because nothing we can install would use it.

---

## 10. First three experiments

Before each: turn the iPhone's Bluetooth off (or quit NoiseFit) so the watch accepts the laptop's connection. Run
`python scripts/applet_tool.py selftest` once first (offline: frame builders, CRC vectors, LZ4 round trip).

### Experiment 1: read-only capabilities

```
python scripts/applet_tool.py caps --addr <MAC>
```

Sends device info, function table, app-list inquire, quick-card inquire, min_program inquire (header-only, then
explicit `08 00`), watch-dial inquire, connect status. Nothing is written to the watch.

Look for:
- **device info**: platform (tag 6: 3085C/S/E), size (tag 19), supported bind methods (tag 27).
- **min_program reply**: does one arrive at all, and to which form? `framework_version`, `total_num`,
  `all_support_max_num`, `user_general_num`, `total_size`, `enable_compress`, and the list items (type 1 vs 2, names).
- **watch dial reply**: `plate_version`, `enable_compress` (expect 4), `now_show_plate_name`, list names (do they end
  in `.bin`?), free space (`total_size` vs used).
- **connect status**: `get_tran_mtu_size`, `ble_file_tran_prn`.
- Any reply with head.code ≠ 0, or silence, on every command.

Decides: whether the firmware has a mini-program framework (no reply or all zeros → GENERAL applets are not in this
firmware); which dial encoder and PRN to use; the dial naming convention; whether a bind is needed first (refusals
everywhere → Experiment 2 before anything else).

### Experiment 2: bind if needed, then list programs

```
python scripts/applet_tool.py bind --i-will-bind --addr <MAC>        # BIND_NORMAL; saves competent_data
python scripts/applet_tool.py bind --auth --addr <MAC>               # ENCRYPTED re-check on a later connect
python scripts/applet_tool.py bind --pairing-confirm --addr <MAC>    # only if the watch asked for a pairing code
python scripts/applet_tool.py programs --addr <MAC>
python scripts/applet_tool.py launch 24 --launch --addr <MAC>        # optional: open Weather via skillAppList
```

Skip `bind` if Experiment 1 got normal replies. Bind may displace the iPhone's bind; re-pairing in NoiseFit may be
needed afterwards.

Look for: `bind_flag` (SUCCESS / BOUND / FAILED / NEED_CHARGERING), a `competent_data` value, a `pairing_code`; then
the program list, especially whether installed dials appear as DIAL items and under what names, and any GENERAL
items (a GENERAL item on a stock watch would be the first real sample name). `programs delete NAME --delete` exists
but should be used only on something we installed.

Decides: whether the laptop can be a bound client without the phone; whether `.auth` works for reconnects; whether
dials and programs share one namespace (and thus whether a GENERAL program would be named like `<name>.<suffix>`).

### Experiment 3: compile and install a public sample dial

```
python scripts/applet_tool.py dial-pack <path>/a12345.zip -o a12345.bin
python scripts/applet_tool.py unpack a12345.bin --out unpacked/                 # check header, table, CRC, images
python scripts/applet_tool.py dial-upload a12345.bin --name a12345.bin --addr <MAC>          # dry run: prints D1, packet count, D4
python scripts/applet_tool.py dial-upload a12345.bin --name a12345.bin --send --addr <MAC>   # transmit
python scripts/applet_tool.py caps --addr <MAC>                                  # watch-dial + min_program inquire
python scripts/applet_tool.py dial-set a12345.bin --set --addr <MAC>                       # SET dial_name = a12345.bin
# (or in one go: dial-upload a12345.bin --name a12345.bin --send --set)
```

`a12345.zip` is from Creek's public `androidSDKDemo/app/src/main/assets/` (466×466, ats3085c, frame_version 1). If
Experiment 1 reported 3085S, the `S6L8UQJij6O78LFmcwr03gykzn02.zip` sample matches the platform better; if it
reported 3085E, the ActRes encoder would be needed and this experiment should wait.

Look for: D1 status 0; one D2 ack per PRN group with offsets that grow and CRCs that match; D4 status 0 (a non-zero
status maps to §3e: 6 not supported, 11 invalid data, 12 invalid size ...). Then a new `a12345.bin` in the dial list
and possibly a new DIAL item in the program list; after SET, `now_show_plate_name` = `a12345.bin` and the face on
screen.

Decides: the dial pipeline end to end (container, LZ4, CRC-32, naming, transfer layer). If it works, our own dials
(e.g. a status face) are possible. If D4 fails with "invalid data", the container or platform is wrong; compare with
`unpack` and the platform tag.

---

## 11. Evidence index and unknowns

### Evidence index

| section | where |
|---|---|
| frame, CRC, cmdIds | `docs/protocol.md` §3, §3d; `_isSkipCrc` @0x2264e90 (fb), @nf 0x84ffac; `seedData` @0x2263838 / @0x22635cc |
| applets (0,40) | `CmdIdMapper._map` @0x212b284; `parsingData` @0x20ee104; reply `_i` @~0x29dbc24, list_item `_i` @0x29db958; `creek.proto` L406-447, enums L1495-1503; `CreekSDK/Classes/proto/applets.pb.swift` |
| skillAppList, launch | `getSkillAppList` @0x24e3290; `setSkillAppList` @0x25816a8; `controlSystemApp` @0x2581474; `_handleSystemAppControl` @0x2580570; `AiAppConfig.systemAppMap` (ai_func_models.dart:245); `_map` @0x212b990 |
| app list | fb parse @0x20edfd0; nf `getAppList` @nf 0xd15118, `setAppList` @nf 0xd14e14 |
| upload layer | `creek_upload.dart` (`upLoadFile` ~0x21ba690, `startUpFile` @0x21be35c, `middleUpFile` @0x21bee38, `queryPosition` @0x21bba4c, `endUpFile` @0x21bcde4, `CreekReplyModel` @0x21bd938, `getNewCRC` @0x21c12e8, error map @0x21cd1b8, PRN @0x21cd870 / @0x224714c, tranMtu @0x2247160); notify dispatcher @0x21e895c |
| dial chain | `DialBaseController.installDial` @0x2a5c750, `onInstallSuccess` @0x2a5d484, `dialZipPath` @0x2a7f898, `onSetPressed` @0x3555038, `onRemovePressed` @0x35528d4, `DialModel.getFileName` @0x3539568 |
| dial container | `DialTool.encode` @0x2a5f158 (nf @0xb0fa1c), `encodeActRes` @0x2a75414, `CrcCheck` @0x2a61170, `_encodeImageHeader` @0x2a61f78, image encoders @0x2a69b64 / 0x2a69668 / 0x2a6906c / 0x2a68fc4 / 0x2a6125c, `dialFileList` @0x2a74148, `DialJsonHeadModel.fromJson` @0x2a73118 |
| .res native | `libcreekActRes.so` `CActRes::SaveFile` @0xba8c8, `ResLZ4::res_pic_compress` @0xb4250, `parseSty` @0xbdec8; nf `libactRes.so` SaveFile @0x4f864 |
| samples | `androidSDKDemo/app/src/main/assets/*.zip`; NoiseFit `assets/video.zip` |
| http proxy | parse @0x20ee13c; notice branch @0x21ecefc..0x21ecfbc; `getNotice` @0x21eb314; request `_i` @0x29dc004 |
| cloud | `server_node.dart`, `base_request.dart`, `device_dao.dart`, `dial_base.controller.dart:3350`; `creek_blue_manage/http/http_request.dart` |
| bind | `bindingDevice` @0x21e5634, reply closure @0x21e6e08, `deviceToDiscoverServices` @0x21e2d5c, nf `getAuthorizationCode` @nf 0xd07e1c; `binding.pb.swift`; Creek guide bind pages |
| runtime sweep | `strings`/dex sweep of all native libs and dex in both APKs (wasm, wamr, iwasm, jerry, lua, quickjs) |

### Unknowns

1. The GENERAL program package format, suffix, manifest, and how it is installed (upload suffix? a separate opcode?).
2. The watch-side runtime for GENERAL programs and the meaning of `framework_version`.
3. Whether GENERAL packages are signed or verified.
4. Whether the firmware answers `min_program` INQUIRE, and in which form (header-only or `08 00`).
5. Whether the watch requires `dial_name` with `.bin`, and whether it activates a new dial without SET.
6. The platform variant (3085C/L/S/E) and therefore PRN and encoder; BES2700 vs Actions remains open (`protocol.md` §6).
7. The HTTP proxy: which watch feature sends requests, the reply CmdId, url/header encodings, timeout unit, `filename`.
8. Whether a laptop bind displaces the iPhone's, and whether unbound requests are refused.
9. Whether D2 chunks smaller than `tranMtu` are accepted; whether the watch uses the D2 seq.
10. The index8 (`_0008`) payload layout from the native `creek_index_convert`.
11. Pixel byte order inside ARGB8888 (B,G,R,A assumed).
12. The `DA/DB/DC` watch-to-phone transfer and the `D5` help frame.
