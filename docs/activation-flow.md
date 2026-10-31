# First-time activation / bind — how to clear the "Add Device" screen from a PC

Owner's own Noise ColorFit Pro 6 Max (`AA:BB:CC:DD:EE:FF`), a DFUTURE / RT-Thread PersimWear watch. The unit ships
stuck on the **"Add Device / ColorFit Pro 6 Max_3300 / Scan the QR code to download the NoiseFit App"** gate and
reports `device_info.activation_time = "None"`. Goal: leave that screen **without creating/logging into a NoiseFit
account and without any Noise cloud round-trip**. This is interoperability work on hardware the owner owns; the link
has no encryption or signing (confirmed below), so nothing here defeats a security control.

**Tags.** **[C]** confirmed in code / by running shipped code. **[I]** inferred. **[?]** unknown.
**Ref prefixes.** `py:` = the watch-side Python shipped in NoiseFit 5.4.8 (`assets/python/…`, plain source,
reconstructed this run from branch `apk-blob`). `so:` = a native lib from `config.arm64_v8a.apk`.
`j:` = jadx facts established in `docs/dfuture-protocol.md` (run 8) — cited through that doc, not re-decompiled here.
`cli:` = `scripts/dfuture_client.py`. `proto:` = `docs/dfuture-protocol.md`.

---

## 0. TL;DR

1. The activation **gate logic is firmware-side** — in the compiled launcher / `com.realthread.Settings` `.prc` apps
   and the native `device_info` handler on the watch. It is **not in any shipped file this session can read** (not in
   the Python daemon, not in `libpersimwear.so`, not in the dex). So the exact field the launcher checks cannot be
   read off the APK; it can only be found by **pulling `/system/apps/launcher/app.prc` off the watch** (`cli: pull`,
   §5) or by live probing. [C] (absence proven below) / [?] (the field itself)
2. There is **no cloud token and no crypto anywhere on the link** (`libpersimwear.so` links no crypto library; no
   key/nonce/HMAC/AES in Python, Java or `.so`). NoiseFit's "bind" is a single plaintext app message carrying an
   **opaque `accountUuid` string the watch never verifies against Noise cloud**. So activation is almost certainly
   **purely on-device**; any stable string works as the account id. [C]
3. The PC-reproducible bind NoiseFit itself performs: **link-up → app-message intent 20700 `ACCOUNT_SET_ID` to
   `com.realthread.Settings` `{"accountUuid": <string>}` → SystemStorage `{"cameraDisplay":1}`**. Shipped as
   `cli: activate [UUID]` (gated). [C for what is sent; I for it clearing the screen — confirm on hardware]
4. Direct state writers exist and are PC-callable (`svc_systemstorage_set` / `svc_settings_set` / `svc_dcm_set`), but
   **none is proven to flip the gate** (the key name is firmware-side). Shipped as `cli: activate --local --field …`
   for once the field is known. There is **no `svc_env_set`** and **no clean reboot** service. [C]

---

## 1. What is NOT in the source (and why that bounds the answer)

A whole-tree grep of the shipped watch Python (`activat`, `activation_time`, `activated`, `bound`, `binded`,
`\bbind\b`, `accountUuid`, `20700`, `factory`, `first.?boot`, `Add Device`, `QR`, `launcher`) returns **zero**
functional matches — the only `bind(` hits are socket binds (`py:urpc/services/sal.py:170-187`,
`py:wearable/boot/service.py:657`) and the only `"active"` hits are daemon connection state
(`py:urpc/services/device.py:25` `DEVICE_STATE=["active","offline"]`). [C]

| Thing | Where it actually lives | Evidence it is not in source |
|---|---|---|
| The producer of `device_info.activation_time` | native watch `device_info` svc handler (compiled C) | `py:wearable/time.py:64-72` `service_device_info` sends an **empty** request to native svc `device_info` and returns its JSON **verbatim** (`values = rpc.exec_svc(1,"device_info",…)`; `output["values"]=json.loads(values)`). Python never builds, defaults or writes `activation_time`. No `device_info` *setter* exists anywhere. [C] |
| The intent-20700 `ACCOUNT_SET_ID` handler | compiled `com.realthread.Settings` `.prc` on the watch | The phone→watch app-message path is a **blind chunked pipe**: `py:wearable/user_app.py:216-262` builds `{from,to,body:{tag:"message",content:{app,total,msg,index,timestamp}}}` and hands the opaque `msg` bytes to native svc `msg_recv_ubjson` at **`py:wearable/user_app.py:254`** (fw>2.4.2) or ffi `msg_recv` at **`py:wearable/user_app.py:204`** (fw≤2.4.2). The intent number and `accountUuid` are **never decoded** in Python. [C] |
| The launcher's "show Add-Device screen?" check | compiled `/system/apps/launcher/app.prc` | not present in APK at all (`.prc` string occurs in **zero** bytes of the APK). [C] |

So the exact persisted field the launcher reads cannot be named from the APK. Everything below is either (a) what
NoiseFit demonstrably sends (fully known), or (b) candidate levers whose *effect* must be confirmed against the live
native layer.

---

## 2. No cloud, no crypto (why a local-only bind is expected to work)

| Fact | Tag / ref |
|---|---|
| `libpersimwear.so` is pure CPython-bootstrap + URPC/LPC JNI glue; its only `DT_NEEDED` are `libc/libdl/liblog/libm/libpython3.11`. **No crypto library linked, zero crypto symbols.** Embedded interpreter is **CPython 3.11.5**. | [C] so:`libpersimwear.so` |
| No key / nonce / token / HMAC / AES in the PersimWear Python (`mcf`,`urpc`,`wearable`), the dex (`com.realthread.**`, `com.qcteam.bt`, rtt) or the protocol `.so`. The APK's crypto libs (`libRtkAesJni`=Realsil DFU, `libble-crypto`=Ryeex pairing, `libssl/libcrypto 1.1`=app HTTPS) sit on unrelated paths, never in the watch-protocol flow. | [C] so: mining; proto:§6 |
| `accountUuid` travels **only** as an opaque string inside the 20700 app message. The watch never parses it in any readable code and there is no network call on the link. NoiseFit's licence check is **phone-local** (`SHA(pkg+SHA1(cert)+"PersimWear core"+salt)` vs a manifest value — nothing goes on air). | [C] proto:§6 (j:) |
| The `activationTime` + bind-handshake vocabulary found in `libVeryFitMulti.so` (`protocol_exec_bind`, `BindAuth`, `not first bind`, `SET_ENCRYPTED_AUTH`, `factory_reset`) belongs to a **different vendor stack (VeryFit / Zh-Jie)** that does **not** drive this RT-Thread PersimWear watch. It is not evidence about this unit's gate. | [C] so:`libVeryFitMulti.so` |

**Conclusion [I, high confidence]:** clearing the Add-Device screen requires **no Noise-cloud-minted token**. There is
no code path, on the watch side visible to us or on the air, that could validate one. The bind is a local fitness-
account *link*, not a security gate. The one thing we cannot prove from source (because it is compiled) is the exact
on-device field the launcher reads — see §4/§5 for how the owner confirms it live.

---

## 3. TASK A — the activation / bind handshake NoiseFit sends (PC-reproducible)

Ordered sequence between BLE connect and the watch leaving the activation screen, as NoiseFit 5.4.8 performs it. The
transport/link-up details are in `proto:§5` (BLE: service `0x0800`, write `0x0814`, notify `0x0813`, re-bond first).

| # | Step | Wire | Tag / ref |
|---|---|---|---|
| 1 | Link-up | ffi `_link_up` → svc `_link_up2 {"version":66560}` → ffi `_dev_info`×3 (`udbd.zlib.decompress`,`udbd.mtu`,`udbd.ver`) | [C] proto:§5; cli:`link_up` |
| 2 | (reads, optional) | `device_info`, `svc_env_get {device_*}`, `svc_systemstorage_get ["systemVersion"]` | [C] proto:§8.1 |
| 3 | **Bind** | **app message intent 20700 `ACCOUNT_SET_ID`** to appId `com.realthread.Settings`, data **`{"accountUuid": "<string>"}`**, reply `values.state` (int) | [C] j: `DFutureConnectHandler.java:229-246`, `RttAccountComponent$setAccount$1.java:225-233` (via proto:§6) |
| 4 | Side-effect | `svc_systemstorage_set {"values":{"cameraDisplay":1}}` | [C] proto:§6 (j:) |

- **What sets `activation_time`:** the native `com.realthread.Settings`/launcher handler for intent 20700, on accepting
  the `accountUuid`. Not observable in source; inferred from the field being `"None"` pre-bind and the fact that 20700
  is the only bind message NoiseFit sends. [I]
- **App-message framing** (how `{"intent":20700,"data":{"accountUuid":…},"taskId":T}` is chunked into
  `msg_recv_ubjson`, and how the watch's reply comes back via the `msg_send_ubjson` service): see `proto:§7.2/§7.3`;
  implemented and selftested in `cli:Session.app_message`.
- **Open question [?]:** whether the watch *refuses service* until 20700 is set, or rejects a second/different
  `accountUuid`. Not visible in phone code (proto:§6). Expected to accept any string once (see §2).

### Client

```
python scripts/dfuture_client.py --ble AA:BB:CC:DD:EE:FF activate --i-understand
```

`activate [UUID]` (gated behind `--i-understand`) runs steps 1→4: link-up, then intent 20700 with `UUID` (default a
self-minted stable string `0cc1a0de-c0de-4ba1-8000-000000000001` — pass your own to override), then
`svc_systemstorage_set {"cameraDisplay":1}` (skip with `--no-camera-display`), then re-reads `device_info` and prints
`activation_time` **before and after** so the owner can see whether the gate flipped. `cli:Session.activate`.
There is **no missing cloud input**; if step 3's reply or the `activation_time` readback shows the watch still
un-activated, that is the live evidence to capture (see §4.4).

---

## 4. TASK A0 — cheapest local bypass (direct field write, no account message)

### 4.1 What the launcher checks
`activation_time` (native `device_info`, `"None"` ⇒ unbound) is the **observable** unbound signal [C]. Whether the
launcher keys its screen off `activation_time` itself, a separate boolean flag, a `/data/cfg`|`/data/storage` file, or
a SystemStorage key is **decided in the compiled launcher `.prc`** and is **[?]** from the APK. No activation/bind key
*literal* appears in the shipped Python or `.so`. [C]

### 4.2 Direct uRPC setters that exist and are PC-callable [C]
| Service | Request shape | Defined | Registered (phone-callable) |
|---|---|---|---|
| `svc_systemstorage_set` | `{"values":{key:value}}` | py:`wearable/system_storage.py:20-23` | py:`wearable/boot/common.py:68-71` |
| `svc_settings_set` | `{key:value,…}` | py:`wearable/settings.py:21-25` | common.py |
| `svc_dcm_set` | `{"values":{key:value},"pool":p}` | py:`wearable/dcm.py:36-44` | common.py |
| `service_file_push` (arbitrary file → arbitrary path, e.g. `/data/cfg/…`) | ffi `open`+`write_by_offset` via `FileSvc` | py:`wearable/files/push.py:246-250`, `urpc/services/file.py:405-528` | common.py:29 |

- **No `svc_env_set`** — `wearable/env.py` defines only `svc_env_get` (`env.py:13-18`); env is read-only from the
  daemon. [C]
- These give **write access**; none is **confirmed** to flip the gate (§4.1). `svc_systemstorage_set` silently stores
  unknown keys, so a wrong guess is harmless but a no-op. [C existence / ? effect]

### 4.3 The one-command bypass
```
# once the gate field is known (see §4.4), e.g. a SystemStorage boolean:
python scripts/dfuture_client.py --ble AA:BB:CC:DD:EE:FF activate --local \
    --store systemstorage --field activated=1 --i-understand
```
`activate --local` (gated) writes **only** the `--field KEY=VALUE` pairs you give, via `--store`
(`settings`|`systemstorage`|`dcm`, default `settings`), sends **no** account/cloud message, and prints
`activation_time` before/after. `cli:Session.set_fields`. It deliberately refuses to run without `--field` because
the correct field is not knowable from the APK.

### 4.4 Finding the field, and the reboot caveat
- **Discover the field:** `cli: pull /system/apps/launcher/app.prc` (TASK B, §5) off the watch and inspect/decompile
  it for the state it reads; cross-check against a `svc_settings_get` / `svc_systemstorage_get` dump before vs. after a
  real NoiseFit bind. This is the only way to name the field with certainty. [I]
- **Reboot:** there is **no clean reboot/reset/factory service** exposed to the phone. The only device-reboot call is
  inside OTA quit (`py:wearable/ota/upgrade/QuitUpgrade.py:68-71` ffi `svc_ota_set_upgrade_quit(reboot)`), which is
  unsafe to invoke outside an OTA session. If a persisted field needs a reboot to take effect, the practical options
  are the watch's own power cycle or the `urpc_shell`/`msh_exec` console (proto:§8.1, "full control; avoid"). [C/I]
- **If it turns out a cloud token *is* required:** we found **no evidence** of that (§2), and cannot show a local-only
  rejection path because the 20700 handler is compiled. If live testing shows 20700 with an arbitrary string is
  rejected, capture the watch's reply code (`values.state`) and any watch→phone message — that reply is the minimal
  evidence, and the single missing input would be whatever NoiseFit's cloud login returns as the `accountUuid` (a
  NoiseFit userId string; NoiseFit obtains it from its own account service, proto:§6). Current evidence says any
  string suffices.

---

## 5. Purely on-device vs. needs-Noise-cloud — verdict per step

| Step | On-device only? | Notes |
|---|---|---|
| Link-up (1) | **Yes** [C] | No account, no cloud. |
| Reads (2) | **Yes** [C] | — |
| 20700 `ACCOUNT_SET_ID` with an arbitrary `accountUuid` (3) | **Yes, expected** [I, high confidence] | No crypto, no verification path, no network on the link (§2). Cloud **not** required to produce the string. Confirm on hardware. |
| `cameraDisplay` write (4) | **Yes** [C] | Plain SystemStorage. |
| Direct field write (`activate --local`) | **Yes** [C writes / ? effect] | Field name is firmware-side; confirm via `pull` (§4.4). |
| Any Noise-cloud round-trip | **None found** [C] | No code path requires one. |

Bottom line: **the whole bypass is purely on-device.** The only unknown is the exact persisted field, which the owner
resolves live with `pull` — not a cloud dependency.

---

## Run 10 addendum: the real Add-Device gate flag

Source: the launcher `app.prc` unpacked in cloud run 10 (`SCRATCH/unpacked/launcher/default/`, file names from the
BKDR name hash; offsets below are byte offsets inside each unpacked JRRY blob). Evidence here is the **snapshot
literal tables** (identifier/string pools) plus page names. Bytecode control flow was **not** reconstructed, so
"which value means matched" stays open. Tags as above; `L:` = unpacked launcher blob.

### A. Which page is the Add-Device screen
- `L:pages__scanCode__scanCode.js` is the "Scan the QR code" page. Its literals include `system.qr_code_info`
  (@3486), `getBleMacSync`, `https://noise-images.s3.ap-south-1.amazonaws.com/qr_code/download_noisefit.html?type=dfuture`
  + `&MAC=`, `QRCode1`, `getBleNameSync` (the "ColorFit Pro 6 Max_3300" label), `monitorPair`, `pairState`. Its layout
  PLB (`L:4588dbf2.plb`) contains `ScanCodeaddDevices` and `QRCode`. [C]
- Route on boot: `L:pages__startUpAnima__startUpAnima.js` references `pages/lngChoose/lngChoose`,
  `pages/scanCode/scanCode` (@5272), `pages/mainWindow/mainWindow`, `pages/wearinghandopen/wearinghandopen`;
  `L:pages__lngChoose__lngChoose.js` references `isMatched` (@6818) and then `pages/scanCode/scanCode` (@6872). [C
  literals] So the sequence is boot anim → language choose → **scanCode if not matched** → otherwise the main page. [I]

### B. The flag: `isMatched`, fed from env key `system_matched_phone`
| Evidence | Tag |
|---|---|
| `L:app.js` keeps a global `isMatched` (@18120, in the App data block with `isUsingGuide`, `hasDials`, ...) and reads `system_matched_phone` (@20106) with the log string `[launcher][appjs][env][system_matched_phone]:` (@20128), i.e. the value comes from the **env** store (`require('system.env')` is imported in the same file). | [C literals] |
| `L:pages__startUpAnima__startUpAnima.js` (@4370 `isMatched`, @4850 `system_matched_phone`), `L:pages__scanCode__scanCode.js` (@4614, @4644) and `L:48ff7bdd.snap` (@1904, @1928) each contain the literal run `hub / channel / ... isMatched / env / key / system_matched_phone / value`: the launcher listens on the system hub, channel `env`, key `system_matched_phone`, and sets `isMatched` from its `value`. | [C literals] / [I shape] |
| `L:pages__scanCode__scanCode.js` `monitorPair` callback: literals `getPagesName`, `getAppId`, `launcher`, `indexOf`, `isMatched`, `mainWindow`, `scanCode`: when the phone becomes matched while scanCode is up, it leaves to the main page. | [I] |
| Helper signals, not the gate: dcm `datatype:"mobile.connect"` and the key `system_new_phone` (subscribed in scanCode/lngChoose/startUpAnima/mainWindow). They describe live link state and a new-phone event. | [I] |
| **Not the gate:** `system.is_using_guide` / `isUsingGuide` (`L:app.js` @20062/@17700) is a systemStorage item for the gesture/button tutorial (`pages/guideMain`: `buttonGuide`, `crownGuide`, `screenGuide`). `activation_time` is not referenced anywhere in the launcher literals. | [C] |
| **Not in the settings FlashDB:** `watch-dump/data/storage/settings/dcm.fdb.0` decoded (FlashDB `KV00` records, UBJSON big-endian values; dump at `SCRATCH/D/dcm_fdb_records.txt`) holds 23 live keys: `brightness`, `brightness_mode`, `raise_to_wake`, `off_screen_*`, `vibration`, `dnd_mode`, `wear_hand`, `anim_*`, `language`="en-US", `time_format`=24, `message_prompt`, `volume`=62, `power_save_mode`, `crown_feedback`, `touch_feedback*`, `silent_mode`, `system_time`, `@settings_init`=true. None of them is bind/match/activation. | [C] |
| Which `value` means matched (`1`, `true`, `"1"`, or the phone MAC/id string), and who writes it natively (the BT-bond / phone-match logic in firmware). | [?] |

### C. Store and persistence
- Store = **env** (the RT-Thread key/value environment), **not** systemStorage, settings or dcm. [I, high]
- `watch-dump/system/etc/boot/init.sh` fills env at every boot with msh commands (`env set area_info "qc_china"`,
  `env set device_model "52001"`, ...), so env can be written from the shell with `env set KEY "VALUE"`. Whether env
  is flash-backed (survives reboot) or rebuilt each boot is **[?]**. If it is RAM-only, the firmware must re-derive
  `system_matched_phone` at boot from a native bond/match record, and only a real bind fixes it for good. [I]

### D. What `dfuture_client.py` can and cannot do
- `activate --local --store {settings|systemstorage|dcm}` (`cli:set_fields`, `scripts/dfuture_client.py:881-890`)
  sends `svc_settings_set` / `svc_systemstorage_set` / `svc_dcm_set`. **None of them writes env.** So no
  `activate --local --field ...` one-liner can set this gate. [C]
- Missing: an **env writer**. There is no `svc_env_set` (§4.2). The only known route is ffi `msh_exec("env set
  system_matched_phone <value>\0")` (proto: `urpc/services/shell.py`; docs/dfuture-protocol.md:563, "full control;
  avoid"). The client does not implement it. Adding it would be a new `--store env` branch that sends that shell line.
  That is a script change, so it is out of scope for this addendum. [C absence / I remedy]
- Safe step available today (read-only): capture the real value before and after a NoiseFit bind, or right now:
  ```
  python scripts/dfuture_client.py --ble AA:BB:CC:DD:EE:FF env system_matched_phone system_new_phone
  ```
  (`env [KEY...]` → `svc_env_get {"keys":[...]}`, `scripts/dfuture_client.py:1153`). [C]
- Also worth doing: the intent-20700 `activate` (§3). It is still the most likely way for the firmware itself to set
  `system_matched_phone` in a way that survives reboots. [I]

**Confidence:** gate = `isMatched` ← env `system_matched_phone`: medium-high (literal co-location in 4 independent
blobs plus the explicit `[env][system_matched_phone]` log tag; no bytecode trace). Matched value and env
persistence: unknown.
