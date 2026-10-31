# Noise ColorFit Pro 6 Max (DFUTURE / RT-Thread PersimWear): wire protocol

Byte-level reference for the owner's own watch as NoiseFit 5.4.8 drives it. NoiseFit's onboarding QR for this unit says
`type=dfuture`, and NoiseFit routes that type to the RT-Thread "PersimWear" stack.

**Tags.** **[C]** confirmed in code (or by running the shipped code). **[I]** inferred. **[?]** unknown.
**Ref prefixes.** `py:` = `/home/user/work/py/assets/python/` (NoiseFit's bundled Python, which is plain source).
`j:` = `/home/user/work/jout/sources/` (jadx). `so:` = `lib/arm64-v8a/libpersimwear.so`. `cli:` = `scripts/dfuture_client.py`.
`[A]`…`[E]` = the reader reports this file was built from (A MCF, B uRPC, C wearable, D1 Java pipe, D2 dfuture glue,
D3/D4 RTT components, E native). Line numbers come from those reports.

---

## 0. TL;DR

| Layer | What it is | Tag |
|---|---|---|
| Transport | **Bluetooth Classic SPP / RFCOMM** (UUID `00001101-…`), bonded first. **Not BLE GATT.** | [C] D1, D2 |
| Link (MCF) | `FC · len16 BE · frameId · 00 · payload · CRC-16/MODBUS BE · CF`, sliced into raw 994-byte writes (ntu 999 − 5) | [C] A, D1 |
| Trans | `payload[0] = 01` (D2D) | [C] A |
| D2D | `src · dst · pktId · info` + body. Phone did 0, watch did 1. A reply reuses the pktId. | [C] A, B |
| uRPC | `name\0 · ver(01) · input`. The reply is the raw output; an empty reply means "not found". `ffi` = remote C call with typed args. | [C] B |
| Link-up | ffi `_link_up` → `_link_up2 {"version": 66560}` → ffi `_dev_info` × 3 (zlib, mtu, ver) | [C] B, C |
| Auth | **None cryptographic.** After link-up the app sends a plain app message: intent 20700 `{"accountUuid": <NoiseFit userId>}` | [C] D1, D3 |
| Features | Named uRPC services (JSON / UBJSON bodies), ffi calls, and JSON "app messages" `{"intent","data","taskId"}` to watch apps | [C] C, D3, D4 |

**This replaces the Creek work for this unit.** `docs/protocol.md` / `docs/creek.proto` describe the Creek SDK, which
NoiseFit also bundles and which earlier sessions linked to the BLE service 0x0800. NoiseFit drives *this* watch
(QR `type=dfuture`) through `com.noisefit_sdk_dfuture` → `com.qcteam.protocol` (RT_THREAD mode) → PersimWear. Creek
frames sent to 0x0814 earlier got no answer (PROGRESS.md), which fits this picture [I].

**Sources.** NoiseFit 5.4.8. The whole protocol stack ships as readable Python under `assets/python/{mcf,urpc,wearable}`
[C] A–C. `libpersimwear.so` (20 KB) is only JNI glue around an embedded **CPython 3.11.5**. Its only extras are C
accelerators for CRC16/CRC32, and it contains no crypto [C] E. The Java (`com.qcteam.*`, `com.realthread.persimwear.*`)
moves bytes and builds the app-level JSON [C] D1–D4.

---

## 1. Transport

### 1.1 What NoiseFit does [C]

| Item | Value | Ref |
|---|---|---|
| Device descriptor | `setType(RT_THREAD)`, `setBleDevice(FALSE)`, service `00001101-0000-1000-8000-00805F9B34FB`, rx `0000ff02-…`, tx `0000ff03-…` | j:`com/noisefit_sdk_dfuture/handler/DFutureConnectHandler.java:173-185` |
| Profile choice | `isBleDevice != TRUE` → `BluetoothProfileSPP`, which keeps **only** the service UUID. ff02/ff03 are discarded. | j:`com/qcteam/bt/BaseBluetoothProfile.java:65-76` |
| Bonding | If not BLE and not bonded: `createBond(1)` (TRANSPORT_BREDR) via reflection, then connect | j:`…/rtt/device/RttDevice.java:118-140`; j:`com/qcteam/bt/BtManager.java:549-555` |
| Socket | **secure** `createRfcommSocketToServiceRecord(0x1101)` (an SDP lookup), `connect()` after 200 ms, 25 s timeout, 1 retry, then error 702 | j:`com/qcteam/bt/BluetoothProfileSPP.java:49,100`; `BaseBluetoothProfile.java:124-184` |
| ntu | `onSuccess(999)`, **hard-coded** for SPP. It becomes `daemon_connected {"type":"UART","args":"","mtu":999}` | `BluetoothProfileSPP.java:144`; j:`com/realthread/persimwear/WearService.java:65-96` |
| RX | blocking `read(byte[999])` → `URPC.portingInput` → py `mcf.link.char_dev.porting_input`. No Java reassembly. | `BluetoothProfileSPP.java:167-174`; so:`URPC_portingInput` |
| TX | Python slices the frame → native `output` → Java `writeByte` → `OutputStream.write`. **No Java framing, queue or pacing.** | `BluetoothProfileSPP.java:186-191`; so:0x365c |
| MTU exchange | none on SPP. DCM `compass/qc.mtu.value` is read only when BLE. | j:`RttDevice.java:300-310` |
| Disconnect | `notice_device_status_change {"connect": false}` | j:`PersimWear.java:311-315` |

### 1.2 The BLE GATT seen in `docs/gatt-dump.txt`

| Fact | Tag |
|---|---|
| The unit advertises over LE as `ColorFit Pro 6 Max_3300` (`AA:BB:CC:DD:EE:FF`) with vendor service `0x0800`: `0x0813` "Data tx Path" (write-no-rsp, read, **notify**), `0x0814` "Data rx Path" (write-no-rsp, read), `0x0815` (write-no-rsp, read). There is no ff02/ff03 and no 0x1101 on GATT. | [C] live dump |
| Reads on 0x0813/0x0814/0x0815 fail with ATT error 6. 0x0813 notify, held for 8 s + 45 s + 30 s with no writes, gave 0 notifications. | [C] live dump |
| Advertisement: service data 0xFCF8 `0101001200000000040111feff1606aabbccddeeff` (contains "XXXX" and the MAC). No service UUIDs. | [C] live dump |
| NoiseFit never uses GATT for this device (§1.1). The BLE code path that exists (ff02 notify, ff03 write-no-rsp, CCCD, `requestMtu(512)`, 6 ms write gap, ntu = raw ATT MTU) is unreachable with this descriptor. | [C] D1 |
| Role of 0x0800: either the vendor's LE data path (possibly the same MCF stream) or a leftover from another SDK. Untested. | [?] |
| The dump was taken **unpaired** and over LE only. Whether the watch publishes an SDP record for 0x1101 can only be seen over BR/EDR. | [?] |

### 1.3 Detecting the transport at runtime

| Path | How | Tag |
|---|---|---|
| SPP (primary) | Pair at OS level. Then SDP-browse for UUID 0x1101 / "Serial Port" (Linux `sdptool browse <MAC>`; Windows shows an **Outgoing** COM port under *More Bluetooth settings → COM Ports*). Open it and run link-up (§5). A reply to `_link_up` confirms the path. | [I] |
| BLE (experimental) | `cli:pick_chars` tries, in order: (1) `0x0800` with rx `0x0814` / tx `0x0813`; (2) `0x1101` with `ff02`/`ff03`; (3) `ff02`/`ff03` under any service; (4) heuristic: any non-standard service with one notify char and one write char. `--service/--rx/--tx` override all of these. | [C] cli:598-660 |

### 1.4 How a PC connects [I]

- **Windows 11.** Settings → Bluetooth → add the watch (classic pairing). Open *More Bluetooth settings → COM Ports* and
  note the **Outgoing** port for the watch. Then run `python dfuture_client.py --serial COM5 linkup`. The baud setting
  is ignored on a virtual BT COM port. Alternative: Winsock `AF_BTH`/`BTHPROTO_RFCOMM` to the SPP UUID.
- **Linux.** `bluetoothctl pair/trust <MAC>`. Find the channel with `sdptool browse <MAC>` and run
  `dfuture_client.py --rfcomm <ch> <MAC> linkup` (stdlib `AF_BLUETOOTH` RFCOMM socket).
- Keep the phone's NoiseFit disconnected. Whether the watch accepts more than one SPP client at once is [?].

---

## 2. MCF link frame

### 2.1 Layout [C] py:`mcf/link/char_dev.py:25-30, 83-101` (A §1.2)

| Off | Size | Value | Meaning |
|---|---|---|---|
| 0 | 1 | `FC` | head |
| 1 | 2 | u16 **BE** | **total frame length including head and tail** = 5 + payload + 2 (CRC) + 1 (`CF`). An empty payload gives the minimum frame, 8. |
| 3 | 1 | frameId | `gen_frame_id()`: pre-incremented, so the first frame after start carries `01`, then …255, 0, 1. One counter covers all devices. **The receiver never checks it.** (py:`mcf/link/link.py:44-48`) |
| 4 | 1 | `00` | always 0 on send, ignored on receive. Purpose [?] (reserved/flags). |
| 5 | n | payload | TransPacket (§3) |
| −3 | 2 | CRC16 **BE** (high byte first) | over bytes `[1 : −3]` = len_hi, len_lo, frameId, `00`, payload. `FC` is excluded. |
| −1 | 1 | `CF` | tail |

- **The CRC is always present on this path.** `need_crc16 = crc16` stores the *function*, which is always truthy
  (char_dev.py:45; confirmed at runtime) [C]. (The socket/USB variants of the generic `LinkDevice` omit the CRC and use
  length 6 + n. They are not used here.)
- `MCFLinkDeviceChar` handles the SPP "UART" daemon too: `MCFLinkDeviceChar(link, DAEMON_ID=1, True, mtu-5)`
  (py:`wearable/boot/service.py:218-221`) [C].

### 2.2 CRC-16/MODBUS [C] py:`mcf/mcf_utils.py:21-85`; so:0x3bb8 (E §2)

Poly 0x8005 (reflected 0xA001), init 0xFFFF, refin = refout = true, xorout 0. The Python and the native tables match
byte for byte. **Byte order differs from Modbus RTU:** the frame carries the CRC high byte first.

```python
def crc16(data):
    crc = 0xFFFF
    for b in data:
        crc ^= b
        for _ in range(8):
            crc = (crc >> 1) ^ 0xA001 if crc & 1 else crc >> 1
    return crc
```

| Input | CRC | On the wire |
|---|---|---|
| `00 01 02 03 04 05` | 0xA00E | `A0 0E` |
| `"123456789"` | 0x4B37 | `4B 37` |
| empty | 0xFFFF | — |
| `00 12 00 00 01 00 01 00 00 68 65 6c 6c 6f` | 0xEED0 | `EE D0` (§2.5) |

CRC-32 (used for file and OTA integrity, never for framing): standard reflected 0xEDB88320 table, init 0xFFFFFFFF,
**no final XOR**, so the result is `zlib.crc32(x) ^ 0xFFFFFFFF`. `00..05` → 0xCF1430B5 and `"123456789"` → 0x340BC6D9 [C] A, E.

### 2.3 Chunking [C] char_dev.py:103-119

The whole frame (CRC and `CF` included) is built first and then cut into plain slices of `self.mtu = ntu − 5` bytes.
On SPP that is **994**. A slice carries **no header**: only the first starts with `FC` and only the last ends with
`CF`. On BLE, ntu would be the ATT MTU [C], updated by the `update_mtu` LPC.

### 2.4 Reassembly and resync [C] char_dev.py:122-327 (A §2)

- No byte stuffing or escaping. `FC`/`CF` can appear inside the payload. Framing relies on length + CRC.
- Per received chunk:
  - **Starts `FC` and ends `CF`.** Check length == chunk length and the CRC. If both pass, emit the frame and discard
    any partial buffer. If the declared length is shorter than the chunk, split there (frames glued together) and
    recurse. Otherwise treat the chunk as a continuation.
  - **Starts `FC` with an empty buffer.** A new frame starts. **With a non-empty buffer it is appended**, so a stale
    partial frame swallows a new start.
  - **Does not start with `FC`.** With an empty buffer it is dropped ("recv frame error"). Otherwise it is appended.
  - **Buffer ≥ declared length.** Cut at the length, check `CF` + CRC, and reprocess the remainder.
- A bad CRC means a silent drop. **There is no link-layer ACK/NAK, retransmit or window.** Byte 4 stays 0 and the
  `support_ack` flags are inert [C]. A from-scratch receiver should resync by scanning for `FC` and checking the length
  and CRC [I].
- Max size: 16-bit length, so ≤ 65535 per frame. There is no send-side check. Upper layers keep messages ≤ block_size
  (§5.3) [C].

### 2.5 Worked example: `hello` [C] (produced by running the shipped code; cli selftest PASS)

D2D REQ did 0 → did 1, pktId 0, attr 0x00, body `hello`, frameId 0:

```
fc 00 12 00 00 01 00 01 00 00 68 65 6c 6c 6f ee d0 cf        (18 bytes)
fc        head
00 12     length = 18 (whole frame)
00        frameId
00        reserved
01        TransPacket proto = D2D
00 01     D2D src = 0 (phone), dst = 1 (watch)
00        D2D pktId
00        D2D info: REQ, no ack, no rsp
68..6f    "hello"
ee d0     CRC16/MODBUS over 00 12 00 00 01 00 01 00 00 68 65 6c 6c 6f = 0xEED0
cf        tail
```

With the usual uRPC flags (info `0x10`) the same frame is `fc 00 12 00 00 01 00 01 00 10 68 65 6c 6c 6f 7e d2 cf`.

---

## 3. Trans + D2D

### 3.1 TransPacket [C] py:`mcf/trans/packet.py`, `mcf/mcf.py:34-37`
`payload[0]` = proto: `01` D2D, `02` ARP, `03` USER. Only D2D is handled; anything else hits `assert 0` in the RX
thread (py:`mcf/trans/trans.py:51-54`).

### 3.2 D2D header (4 bytes) [C] py:`mcf/trans/d2d.py:196-214`

| Byte | Field |
|---|---|
| 0 | src did |
| 1 | dst did |
| 2 | pktId u8, a per-`D2DProto` counter starting at **0**, post-increment, wraps 255→0 (d2d.py:129-136) |
| 3 | info, bits below |

| info bits | Field | Values |
|---|---|---|
| 7–6 | type | 0 REQ, 1 RSP, 2 ACK, 3 BROADCAST (`PROXY=4` is local only and cannot be encoded) |
| 5 | need_ack | |
| 4 | need_rsp | |
| 3–2 | priority | always 0 here |
| 1–0 | reserve | 0 |

Common values: `10` = normal uRPC REQ, `40` = RSP, `80` = ACK (empty body), `30` = REQ + ack + rsp, `20` = `msh_exec` (ack only) [C].
There is no fragmentation bit: one D2D packet = one MCF frame [C]. The `Index` enum in d2d.py:174-180 describes a
6-byte header from some other version, but the code uses 4 [C].

### 3.3 Device ids [C]

| did | Who | Ref |
|---|---|---|
| 0 | phone server (NoiseFit), and the PC client | py:`wearable/boot/service.py:716` |
| 1 | watch daemon (`DAEMON_ID`) | py:`urpc/server/daemon.py:30`, `urpc/src/urpc.py:49` |
| 254 | `PUBLIC_ID`, temporary id for local phone apps (localhost:41729, not on air) | B, C |
| 64–128 | ids the phone server hands to local apps | py:`service.py:668-679` |
| 255 | broadcast (sending is a stub; RX drops it) | d2d.py:29, 89-91 |

### 3.4 Matching, ACKs, known bugs [C] d2d.py:61-162; py:`mcf/trans/event.py`

- An RSP reuses the request's **pktId** with src/dst swapped. It copies need_ack from the request and sets need_rsp = 0.
- **Waiters are keyed only by `str(pktId)`**, with no src/dst check. A late reply after a timeout is dropped
  ("event has not found").
- Incoming REQ with need_ack: an ACK goes out first, then the handler runs (64-thread pool), then the RSP if need_rsp.
  An incoming RSP with need_ack is ACKed.
- Sender ACK wait: 0.5 s × (1 + 2) attempts (`MCF_ACK_TIMOUT`, `MCF_*_RERTY_TIMES`, py:`mcf/mcf.py:23-25`).
- **Bug 1:** `elif retry == 0: raise` fires even when the ACK arrived on the last attempt (d2d.py:76-83).
- **Bug 2:** `__pkt_send` deletes the event after the ACK wait, so a later `recv()` on the same id asserts. In practice
  uRPC uses `need_ack=False`, which avoids both bugs.
- A packet whose dst is not the local did is treated as PROXY and re-sent unchanged (d2d.py:144-147).
- Link routing inside the phone (server mode, `pkt[5]` when dst = 254) is irrelevant to a direct client. A send with
  no matching device is **silently dropped** (A §5.4).
- When the link status goes false, the send thread clears all pending events (trans.py:56-60).

---

## 4. uRPC

### 4.1 Request / reply [C] py:`urpc/src/urpc.py:70-113` (B §1)

```
REQ body  = name (UTF-8) · 00 · ver (1 byte, always 01) · input (raw, length = rest of packet)
RSP body  = raw service output. There is no status byte.
```

| Situation | Meaning | Ref |
|---|---|---|
| empty RSP, named service | `UrpcSvcNotFoundException` | urpc.py:101-103 |
| empty RSP, `ffi` | "ffi function not found" | urpc.py:153-155 |
| no RSP after all retries | `UrpcTimeoutException` plus local event 408 (not for `_ping`) | urpc.py:104-110 |
| phone serving an unknown name | replies the literal bytes `service not found` (non-empty!) | urpc.py:166-167 |
| app-level status | inside the payload (JSON `code`, ffi return int, UBJSON `result`, …) | |

- Defaults: `exec_svc(timeout=10, retry=5)`, so up to 6 sends. **Retries resend the identical packet (same pktId).**
- **Gate:** until link-up completes, the phone itself refuses every call except `_link_up`, `_link_up2`, `_ping 0xFF`
  and `_dev_info` (urpc.py:29-33, 91-96). This is a phone-side rule; whether the watch enforces a similar gate is [?].

### 4.2 FFI Arg encoding [C] py:`urpc/src/ffi.py:20-59`

`ffi` is a named service. Its input is a concatenation of Args. **The first Arg is the C function name as `U8|ARRAY`,
without a NUL.**

| Tag bit | Meaning |
|---|---|
| low nibble | element width: `01` U8, `02` U16, `04` U32 |
| `0x80` | ARRAY: followed by **u16 LE byte length**, then the elements LE |
| `0x40` | EDITABLE (out-param): **the value is not sent**. An array sends tag + len only; a scalar sends the tag only. |

| Example | Bytes |
|---|---|
| U8 0xFF | `01 ff` |
| U32 5 | `04 05 00 00 00` |
| string `"udbd.mtu\0"` | `81 09 00 75 64 62 64 2e 6d 74 75 00` (callers append the `\0`) |
| out buffer 32 B | `c1 20 00` |
| out u32 | `44` |
| function name `_link_up` | `81 08 00 5f 6c 69 6e 6b 5f 75 70` |

### 4.3 FFI reply parsing [C] urpc.py:130-152; ffi.py:61-86

The reply is the **return-value Arg**, followed by **one Arg per EDITABLE input arg, in order**. A void C function
returns `U32 0`.

Quirks of the shipped parser, which a client should not copy (B §2.2):
- The type comes from the reply's own tag.
- **For arrays the u16 length is ignored**: the array swallows the rest of the payload (`(len(raw)-3)/width`, divided
  by the width twice), so U16/U32 arrays get truncated.
- `.len` of an array is computed as `1 + 2*n`.

Net effect: an editable array has to be the **last** editable arg, and only U8 arrays work. A robust client honours the
u16 length (cli `parse_args` does). Example: `04 04 00 00 00 | c1 04 00 34 30 39 36` → ret 4, buf "4096" [C, run].

### 4.4 Heartbeat
ffi `_ping(U8 0xFF)`, input `66 66 69 00 01 81 05 00 5f 70 69 6e 67 01 ff`. NoiseFit sends it with timeout 2 s and
retry 0, **every 24 h while healthy**, or 3 s after any timeout. On failure the daemon is marked offline
(py:`wearable/boot/service.py:231-318`) [C]. (The desktop udb server pings every 5 s when idle, py:`urpc/server/server.py:137-154` [C].)
Full frame (frameId 6, pktId 5): `fc 00 1c 06 00 01 00 01 05 10 66 66 69 00 01 81 05 00 5f 70 69 6e 67 01 ff 4b 13 cf` [C, cli].

---

## 5. Link-up handshake

### 5.1 Order [C] py:`urpc/server/daemon.py:75-104`; `urpc/src/urpc.py:78-83`

Trigger: Java LPC `daemon_connected {"type":"UART","args":"","mtu":999}` → `service_add_daemon` + `daemon_init_for_server`.
**Nothing is sent below uRPC first** (no preamble, no link handshake) [C] A §4.

| # | Call | Timeout × tries | Expected reply |
|---|---|---|---|
| 0 | ffi `_link_up` (no args) | 2 s × 2 | any non-empty Arg list; the value is ignored. Real content [?] (probably `04 00 00 00 00`) |
| 1 | `_link_up2`, input `{"version": 66560}` (`json.dumps`, space after the colon; 66560 = 0x10400 = `UDBD_SERVER_VER_NUM`, py:`wearable/__init__.py:15`) | 3 s × 6 | any **non-empty** bytes. Empty → link-up fails with 502 "WearService Connect Failed". Content [?] |
| 2 | ffi `_dev_info("udbd.zlib.decompress\0", out U8[32])` | 2 s × 2 | ret = strlen, then `c1 LL LL <ascii>`. `"False"` → no zlib; anything else → zlib writes allowed |
| 3 | ffi `_dev_info("udbd.mtu\0", out U8[32])` | 2 s × 2 | ASCII decimal |
| 4 | ffi `_dev_info("udbd.ver\0", out U8[32])` | 2 s × 2 | ASCII dotted version, e.g. "2.4.5" |
| 5 | (local) `block_size = min(int(udbd.mtu), ntu*39)`; ntu 999 → cap **38961**. Then wear-service = up. | | |

### 5.2 Exact frames (cli `selftest`, frameId from 1, pktId from 0) [C]

```
[0] ffi _link_up  (29 bytes)
  0000  fc 00 1d 01 00 01 00 01 00 10 66 66 69 00 01 81  ..........ffi...
  0010  08 00 5f 6c 69 6e 6b 5f 75 70 be 69 cf           .._link_up.i.
[1] _link_up2  (42 bytes)
  0000  fc 00 2a 02 00 01 00 01 01 10 5f 6c 69 6e 6b 5f  ..*......._link_
  0010  75 70 32 00 01 7b 22 76 65 72 73 69 6f 6e 22 3a  up2..{"version":
  0020  20 36 36 35 36 30 7d 42 56 cf                     66560}BV.
[2] ffi _dev_info  (57 bytes)
  0000  fc 00 39 03 00 01 00 01 02 10 66 66 69 00 01 81  ..9.......ffi...
  0010  09 00 5f 64 65 76 5f 69 6e 66 6f 81 15 00 75 64  .._dev_info...ud
  0020  62 64 2e 7a 6c 69 62 2e 64 65 63 6f 6d 70 72 65  bd.zlib.decompre
  0030  73 73 00 c1 20 00 62 b5 cf                       ss.. .b..
[3] ffi _dev_info  (45 bytes)
  0000  fc 00 2d 04 00 01 00 01 03 10 66 66 69 00 01 81  ..-.......ffi...
  0010  09 00 5f 64 65 76 5f 69 6e 66 6f 81 09 00 75 64  .._dev_info...ud
  0020  62 64 2e 6d 74 75 00 c1 20 00 a4 d6 cf           bd.mtu.. ....
[4] ffi _dev_info  (45 bytes)
  0000  fc 00 2d 05 00 01 00 01 04 10 66 66 69 00 01 81  ..-.......ffi...
  0010  09 00 5f 64 65 76 5f 69 6e 66 6f 81 09 00 75 64  .._dev_info...ud
  0020  62 64 2e 76 65 72 00 c1 20 00 8b c2 cf           bd.ver.. ....
```

A well-formed watch RSP to [0] would look like `fc 00 12 01 00 01 01 00 00 40 04 00 00 00 00 45 cc cf`
(src 1, dst 0, pktId 0, info 0x40, ret U32 0) [I: built by cli from the format].

### 5.3 Derived sizes [C]

| Quantity | Formula | Ref |
|---|---|---|
| frame slice | ntu − 5 = 994 | char_dev.py:63-66 |
| block_size | min(udbd.mtu, ntu·39) | daemon.py:89-95 |
| file chunk | block_size − 58 | py:`wearable/files/push.py:29` |
| app-message chunk (UBJSON) | block_size − 196 | py:`wearable/user_app.py:216` |
| app-message chunk (legacy ffi) | block_size − 48 − 108 | user_app.py:166 |

### 5.4 Version gates: `compare_version(v) > 0`, i.e. udbd.ver **strictly greater than** v [C] urpc.py:169-188

| udbd.ver > | Enables | Else | Ref |
|---|---|---|---|
| 2.2.0 | svc `lsdir_svc` | ffi `lsdir_r` | py:`wearable/path.py:350`, `files/pull.py:190` |
| 2.4.0 | svc `time_sync_svc` (JSON) | ffi `time_sync(U32 ts, U32 tz)` | py:`wearable/time.py:54` |
| 2.4.1 | data channel (`msg_recv_ubjson` tag `dataChannel`) | "No Support" (208) | user_app.py:280 |
| 2.4.2 | svc `msg_recv_ubjson` (UBJSON envelope) | ffi `msg_recv` (JSON + `\0`) | user_app.py:268 |
| 2.4.3 | `udbd_select` non-blocking (phone side) | | py:`urpc/services/sal.py:475` |
| 2.4.4 | FAL OTA variant | | py:`wearable/ota/upgrade/FALUpgrade.py:342` |

The only capability negotiation is the phone's 0x10400 plus the three `_dev_info` keys [C]. NoiseFit itself does **no**
device-info fetch or time sync during link-up; those are separate calls afterwards [C] C §1b.

---

## 6. Auth / bind

| Item | Finding | Tag |
|---|---|---|
| Crypto on the link | none: no key, nonce, token, HMAC or AES in Python (`mcf`, `urpc`, `wearable`), Java (`com.realthread.**`, `com.qcteam.bt`, rtt) or the `.so` | [C] B §5, D1, E §4 |
| Link security | classic BT bonding plus a **secure** RFCOMM socket, i.e. BR/EDR link encryption only | [C] D1 |
| "Bind" | after `connect` succeeds: app message to `com.realthread.Settings`, intent **20700 ACCOUNT_SET_ID**, data `{"accountUuid": "<NoiseFit userId string>"}`, reply `values.state` (int); then SystemStorage `{"cameraDisplay":1}` | [C] j:`DFutureConnectHandler.java:229-246`; j:`…/component/account/RttAccountComponent$setAccount$1.java:225-233`; j:`com/qcteam/protocol/api/component/account/Account.java:11-12` |
| Licence | phone-local only: `SHA(pkg + SHA1(cert) + "PersimWear core" + salt)` compared with manifest meta-data `persimwear`. Nothing goes on air. `getLicenseLevel()` returns SPORT_HEALTH unless ILLEGAL. | [C] j:`com/realthread/persimwear/common/PermissionImpl.java:206-313` |
| Unbind | watch → phone intent **20701 ACCOUNT_RESET_NOTIFY** `{"state":int}` → NoiseFit runs `j()`: protocol `unBond`, disconnect, OS `removeBond()` | [C] j:`RttDevice.java:380-382`; D2 §2.3, §3.3 |
| `unBond` wire bytes | not traced | [?] |
| Does the watch refuse service until 20700 is set, or reject a different accountUuid? | not visible in phone code | [?] |
| Can a PC send its own stable UUID string? | probably | [I] |

---

## 7. App message channel

### 7.1 Message text (Java `RttMsgUtil`) [C] j:`com/qcteam/protocol/apiimpl/rtt/util/RttMsgUtil.java`

```json
{"intent": <int>, "data": {...}, "taskId": <int>}
```
- With a reply wanted: taskId = `counter.incrementAndGet() % 65536` (1…65535, then 0). The timeout is 6 s (25 s for the
  video face). Fire-and-forget uses taskId `-1`.
- Java → `WearMessage.sendMsg(appId, text)` → LPC `service_app_msg_recv {"app","msg"}` (j:`…/persimwear/api/WearMessage.java:121-134`).

### 7.2 Phone → watch [C] py:`wearable/user_app.py:166-274`

**udbd.ver > 2.4.2:** svc `msg_recv_ubjson`, input = UBJSON of
```
{"from":"phone","to":<appId>,"body":{"tag":"message","content":{
   "app":<appId>,"total":<len(text bytes)>,"msg":<bytes chunk>,"index":<cumulative bytes incl. this chunk>,
   "timestamp":<ms, the same for every chunk>}}}
```
The chunk is block_size − 196. **The reply's byte `[1]` must be 205** (`APP_SEND_MSG_SUCCESS`; 204 = failed). That
implies a UBJSON uint8 `55 CD` [I]. Timeout 3 s.

**Legacy (≤ 2.4.2):** ffi `msg_recv(U8[] json.dumps(envelope)+"\0", U32 len)`, where `content.msg` is a *str* slice.
Note the slices are taken by character count while `total` counts bytes [C quirk]. ret must be 205.

**Data channel (> 2.4.1):** the same svc with `to:"local.control"`, `tag:"dataChannel"`, `content.app:"Phone"`.
`content.msg` = slices of UBJSON `{"channel":int,"buffer":bytes}`. NoiseFit uses channel 6
(j:`…/rtt/util/RttByteUtil.java:23,77-107`). Success code 209, failure 208.

Exact UBJSON of a 7-byte message `{"a":1}` to `launcher`, ts 1700000000000 (cli selftest) [C]:
`7b 55 04 "from" 53 55 05 "phone" 55 02 "to" 53 55 08 "launcher" 55 04 "body" 7b 55 03 "tag" 53 55 07 "message" 55 07 "content" 7b 55 03 "app" 53 55 08 "launcher" 55 05 "total" 55 07 55 03 "msg" 5b 24 55 23 55 07 <7 bytes> 55 05 "index" 55 07 55 09 "timestamp" 4c 00 00 01 8b cf e5 68 00 7d 7d 7d`
(binary is `[$U#U` + length, i.e. an optimised uint8 array).

### 7.3 Watch → phone [C] py:`wearable/boot/service.py:351-494`

The watch calls the **phone-served** svc `msg_send_ubjson` (or legacy `msg_send`, JSON) with the same envelope.
- **Reassembly** is keyed by `content.timestamp`; `msg` chunks are concatenated until `index == total`. The complete
  buffer is then **UBJSON-decoded** (`ubjson.loadb`) [C]. For NoiseFit traffic that yields the JSON *text*, which Java
  parses (`new JSONObject(values.message)`), so the watch UBJSON-encodes a string [I].
- Dispatch on `body.tag`: `ping`, `appIsInstalled`, `launchMobileApp`, `message`, `noticeLocation`, `dataChannel`.
  `message` with `content.app == "local.control"` goes to NoiseFit (callback `wear.core.message`, `values.message`).
- **Reply = one raw byte** (`gen_result`): `CD` (205) on success, `CC` (204) on failure; `D1` (209) / `D0` (208) for
  the data channel. **Quirk:** intermediate chunks (index < total) fall into the `else` branch and are answered `CC`
  (204) [C, service.py:430-440]. Whether the watch cares is [?]. cli mirrors it (`CC` for intermediate chunks, `CD` when complete).
- Java matching (j:`RttDevice.java:327-364`): `taskId == -1` → unsolicited notify by intent. Otherwise the waiter for
  that taskId resumes with `{"code","msg","values": <data>}`. Reply-parse codes: 200 ok, 600 null or
  `"key was get value failed"`, 601 timeout.

### 7.4 MsgAppIdEnum (complete) [C] j:`…/rtt/util/MsgAppIdEnum.java:5-17`

| Enum | appId | | Enum | appId |
|---|---|---|---|---|
| SETTING | `com.realthread.Settings` | | MUSIC | `com.realthread.Musicplayer` |
| FIND_DEVICE | `com.realthread.FindPhone` | | STRESS | `com.realthread.Pressure` |
| SPORT | `com.realthread.Sport` | | ACTIVE | `com.realthread.ActiveRecord` |
| LAUNCHER | `launcher` | | BLOOD_OXYGEN | `com.realthread.BloodOxygen` |
| HEART | `com.realthread.Heartrate` | | SLEEP | `com.realthread.Sleep` |
| WEATHER | `com.realthread.Weather` | | CAMERA | `com.realthread.RemoteControl` |
| MENSTRUAL | `com.realthread.Femalehealth` | | | |

### 7.5 MsgIntentEnum (complete, 72 values) [C] j:`…/rtt/util/MsgIntentEnum.java:7-79`

Dir: P→W phone sends, W→P watch pushes. "req" = with reply. App and fields come from D1 §4.4, D3, D4 and
j:`RttDevice.java:366-506`.

| Value | Name | Dir / app / fields |
|---|---|---|
| 10100 | SPORT_STATE_CHANGE_SET | P→W req SPORT `{operatorType,workoutType,operationTime,startTime,targetInfo}` → `state` |
| 10101 | SPORT_STATE_CHANGE_NOTIFY | W→P `{operatorType,workoutType,operationTime}` |
| 10102 | SPORT_STATE_CHANGE_QUERY | P→W req SPORT `{}` → `{operatorType,workoutType,monitorState}` |
| 10103 | SPORT_REAL_TIME_ENABLE | P→W SPORT `{enable}` |
| 10104 | SPORT_REAL_TIME_DATA | W→P `{duration,heartRate,step,cadence,pace,distance,calorie,speed,avgSpeed,…}` |
| 10105 | SPORT_FINISH_DATA | W→P `{recordId,startTime,endTime,distance,…}` |
| 10106 | SPORT_SEND_LINKAGE_DATA | P→W SPORT realtime workout data |
| 10107 | SPORT_DATA_SYNC | W→P (no data) |
| 10200 | LOCATION_EPHEMERIS_REQUEST | W→P `{type,timestamp}`; P→W SPORT `{type,timestamp,status}` |
| 10201 | LOCATION_EPHEMERIS_RESPOND | P→W SPORT `{status}` |
| 10202 | LOCATION_ENABLE_REQUEST | W→P `{enable}` (1 = phone GPS assist on) |
| 10203 | LOCATION_REALTIME | P→W SPORT one GPS point `{speed,distance,altitude,totalDistance,startTime,endTime,gpsLatitude,gpsLongitude,bearing,accuracy}` |
| 10204 | LOCATION_FILE_MANAGER_REQUIRED | W→P `{enable}` |
| 10205 | FILE_MANAGER_REQUIRED_FINISH | P→W SPORT `{}` (ephemeris uploaded) |
| 20100 | SETTING_FIND_WEAR | P→W FindPhone `{enable}` |
| 20101 | SETTING_FIND_WEAR_STATE | P→W req FindPhone `{}` → `enable` |
| 20200 | SETTING_FIND_PHONE | P→W FindPhone `{enable}`; W→P `{enable}` |
| 20300 | SETTING_BATTERY | P→W req **launcher** `{}` → `{battery,chargeState}`; W→P same (ignored by NoiseFit) |
| 20400 | SETTING_RESET_FACTORY | P→W req Settings `{}` → `state` (**destructive**) |
| 20500 | NOTIFICATION_DELETE_NOTICE | P→W launcher `{sender}` |
| 20600 | SETTING_SCREEN_AUTO_LIGHT | W→P `{state}` |
| 20700 | ACCOUNT_SET_ID | P→W req Settings `{accountUuid}` → `state` |
| 20701 | ACCOUNT_RESET_NOTIFY | W→P `{state}` → NoiseFit unbinds |
| 20800 | WEATHER_REQUEST | W→P (no data); P→W Weather `{state}` (error info) |
| 20900 | SETTING_INCOMING_CALL_REJECT | W→P `{phone,message(urlencoded)}` (phone sends that SMS) |
| 20901 | SETTING_INCOMING_CALL_OPERATION | W→P `{type}` |
| 20902 | SETTING_SOS | W→P `{phone}` |
| 21000 | SETTING_CAMERA_CONTROL | W→P `{state}`; P→W RemoteControl `{result}` |
| 21001 | SETTING_CAMERA_TAKE | W→P shutter |
| 21002 | SETTING_CAMERA_REQUEST | P→W req RemoteControl `{enable}` → `state` |
| 21100 / 21101 | SETTING_ACTIVATE_ELECTRONIC_CARD / _REQUEST | P→W Settings (deprecated) |
| 21200 | MUSIC_APP_STATUS | P→W Musicplayer `{status}` |
| 21201 | MUSIC_PHONE_CONTROL | P→W Musicplayer `{singerName,songName,playState(3 play/2 pause),maxVolume,currentVolume}` |
| 21202 | MUSIC_DEVICE_CONTROL | W→P `{control: 1 play, 2 pause, 3 prev, 4 next, 5 vol+, 6 vol−; volume}` |
| 21203 | MUSIC_LOCAL_TRANSFER | P→W req Musicplayer `{musicLocalList:[…]}` → `count` |
| 21204 | MUSIC_LOCAL_UPLOAD | W→P `{name,musicType}` |
| 21205 | MUSIC_LOCAL_UPLOAD_FINISH_ONLY | P→W `{}` after a push |
| 21206 / 21207 | MUSIC_LOCAL_UPLOAD_ALL_COMPLETE / MUSIC_LOCAL_CHANGE | W→P |
| 21300 | SETTING_PHONE_CONFIG | (enum only) |
| 21301 | SETTING_PERMISSION | W→P; the phone answers SystemStorage `phonePermission` |
| 21400 | OTA_DOWNLOAD_STATUS | P→W Settings `{downLoadPercent,status,downloadMode}` (enum names) |
| 21401 | OTA_REQUEST_DOWNLOAD_ON_MOBILE | W→P `{confirm}`; P→W `{appUpgradeStatus:int}` |
| 21402 | OTA_REQUEST_NEW_VERSION | W→P |
| 21403 | OTA_REQUEST_DOWNLOAD_ON_WIFI | W→P; P→W `{appUpgradeStatus,networkStatus}` |
| 21404 | OTA_REQUEST_UPGRADE | P→W req launcher `{versionNumber,size,mode}` → `status` |
| 21405 | OTA_REQUEST_VERSION_ERROR | P→W Settings `{status: 0 network / 9 unknown}` |
| 21500 | DEVICE_EVENT_REPORT | W→P [?] |
| 30100 / 30103 | FITNESS_SLEEP_REFRESH / FITNESS_PHONE_STATE | [?] |
| 30200 | FITNESS_REALTIME_STRESS | P→W req Pressure `{enable}` → `state` |
| 30204 | FITNESS_PRESSURE_REPORTING | W→P `{score,grade}` |
| 30300 | FITNESS_DATA_SYNC | P→W req ActiveRecord `{}` (the gate before TSDB reads) |
| 30400 | MENSTRUAL_UPDATE_TIME | P→W Femalehealth `{modifyTime}`; W→P (no data) |
| 30401 | MENSTRUAL_UPDATE_DATA | P→W cycle data; W→P `{historyCycleSize,futureCycleSize}` |
| 30402 | MENSTRUAL_UPDATE_NOTIFY | P→W `{}` |
| 30500 | HEART_RATE_REALTIME_HEART | P→W Heartrate `{enable,speak}` (live HR on/off) |
| 30501 | HEART_RATE_REQUEST_HEART | W→P `{heart,timestamp}` |
| 30503 | HEART_RATE_REALTIME_DATA | W→P `{heartRate}` |
| 30600 | FITNESS_DATA_REFRESH | W→P (no data) |
| 30700 | FITNESS_MEASURE_BLOOD_OXYGEN_ENABLE | P→W req BloodOxygen `{enable}` → `state` |
| 30701 / 30702 | …_BLOOD_OXYGEN_REALTIME / _REPORTING | W→P `{bloodOxygen}` / `{bloodOxygen,timestamp}` |
| 40100 | WATCH_FACE_CHANGE | W→P `{id,version,operate}` |
| 40101 | WATCH_FACE_IMAGE_TRANSFER | P→W req launcher ImageWatchFace → `count` |
| 40102 | WATCH_FACE_IMAGE_UPLOAD | W→P `{name,imageType}` |
| 40103 | WATCH_FACE_IMAGE_UPLOAD_FINISH_ONLY | P→W launcher `{}` |
| 40104 | WATCH_FACE_IMAGE_UPLOAD_ALL_COMPLETE | W→P |
| 40105 | WATCH_FACE_IMAGE_FRAME_UPLOAD_ALL_COMPLETE | P→W req launcher `{state:1/0}` → `result` (video face, 25 s) |
| 50100 / 50101 / 50102 | AI_REQUEST_PARAMS / AI_RESPONSE_CHAT / AI_RESPONSE_ERROR | no handler seen [?] |

---

## 8. Service tables

### 8.1 (a) Phone → watch uRPC services (dst did 1)

JSON bodies are UTF-8 `json.dumps` of the dict. NoiseFit passes `_eventId`/`_module` through unchanged when present [C] C §3.

| Service | Kind | Request | Reply | Ref |
|---|---|---|---|---|
| `device_info` | svc | empty | UTF-8 JSON, keys [?] | py:`wearable/time.py:64-72` |
| `svc_env_get` | svc | `{"keys":["device_product","device_brand","device_color","device_sn","device_addr"]}` | JSON `{key: value}`. NoiseFit: model ← `device_brand`; `"Noise_Pro6"` → device id 52002 | py:`wearable/env.py:13-18`; D3 §2a; D2 §4.1 |
| `svc_systemstorage_get` | svc | `{"keys":[…]}` | JSON `{key: value}` | py:`wearable/system_storage.py:13-17` |
| `svc_systemstorage_set` | svc | `{"values":{key: value}}` | ignored | system_storage.py:20-22 |
| `svc_dcm_get` / `_set` | svc | `{"keys":[…],"pool":p}` / `{"values":{…},"pool":p}` | JSON | py:`wearable/dcm.py:24-44` |
| `svc_settings_get` / `_set` | svc | JSON (keys [?]) | JSON | py:`wearable/settings.py:14-25` |
| `directory_info` | svc | JSON | path → blocks/free/bsize [I] | settings.py:28-33 |
| `svc_ota_get_version` | svc | empty | JSON; known key `version.ota_boot` | py:`wearable/ota/service/service_port.py:23-30` |
| `time_sync_svc` (> 2.4.0) | svc | `{"timestamp":<epoch s>,"timezone":<hours>,"minute_offset":<min>}` | (timeout 2) | time.py:42-45; j:`…/persimwear/api/WearSystem.java:109-118` |
| `time_sync` (≤ 2.4.0) | ffi | `U32 ts, U32 tz` | ret | time.py:26-29 |
| `svc_notification_push` | ffi | 7 × `U8[] str\0`: title, icon_path(""), sender (tag: `duanxin`, `missedcall`, `whatsapp`, … `default`), text_content, image_context_path(""), msg_type(`TextMsg`), presenting_ways(`Shock`/`Voice`/`ShockAndVoice`/`NoPrompt`); then `U32 priority=1`, `U32 timestamp` | ret ignored | py:`wearable/notification.py:15-30`; D3 §3 |
| `svc_dial_info` | svc | empty, 10 s | JSON array `[{id,alias,version,group,isHide,isEditable}]` (UBJSON-wrapped string fallback) | py:`wearable/dial.py:159-169`; D3 §5 |
| `svc_dial_get_current` | svc | empty | **plain string** (dial id) | dial.py:148-155 |
| `svc_dial_apply` / `_uninstall` / `_hide` / `_unhide` | ffi | `U8[] id\0` | 0 ok; apply: 1 bad id, 2 bad info, 3 hidden | dial.py:119-195 |
| `svc_set_dial_order_info` | ffi | `U8[] json.dumps(ids)\0` | 0 ok | dial.py:198-208 |
| `svc_dial_install` | ffi | `U8[] remote_path\0, U8[] alias\0`, 30 s (after a file push to `/download/<id>.dial`; remote deleted afterwards) | 0 ok; 1 id, 2 path, 3 max dials, 4 bad dial JSON, 5 busy, 6 alias | dial.py:32-116 |
| `svc_user_app_installed_info` | svc | empty, 3 s | JSON | py:`wearable/user_app.py:141-149` |
| `user_app_install` | ffi | `U8[] path\0, U32 launch` (60 s in urpc/services, 30 s in wearable) | 0 ok … 12, 101 nomem, 102 perm, 103 unknown | py:`urpc/services/app.py:27-36`; user_app.py:38-55 |
| `user_app_uninstall` | ffi | `U8[] id\0` | same table | user_app.py:127-138 |
| `app_launch` | ffi | `U8[] uri\0` | **1 = success** | user_app.py:152-163 |
| `msg_recv_ubjson` / `msg_recv` | svc / ffi | §7.2 | 205 | user_app.py:166-330 |
| `lsdir_svc` (> 2.2.0) | svc | raw `path\0` (not JSON), 5 s | JSON `{"count":N,"array":[{"<name>":"DIR"\|"FIL"}, …]}` | py:`wearable/path.py:296-327` |
| `lsdir_r` (old) | ffi | `path\0`, out buf, `U32 len` | ret = count; buf `name:DIR&name:FIL&…` [I] | files/pull.py:107-111 |
| `is_dir` | ffi | `path\0` | 0 missing, 1 dir, 2 file | pull.py:243-262 |
| `statdir` | ffi | `path\0`, out `U32 count`, out `U32 total` | | pull.py |
| `open` / `close` | ffi | `path\0, U32 flags` (RDONLY 0, WRONLY 1, RDWR 2, CREAT 0o100, APPEND 0o200, TRUNC 0o1000) / fd Arg echoed back | fd (signed) | py:`urpc/services/file.py:29-107, 223-234` |
| `lseek` | ffi | fd, `U32 off`, `U32 whence` (SET 0, END 2) | new offset (END → size) | file.py:141-142 |
| `read_by_offset` | ffi | fd, `U32 off`, out `U8[n]`, `U32 n` | ret = bytes; out = data | file.py:168-171 |
| `write_by_offset` | ffi | fd, `U32 off`, `U8[n]`, `U32 n` | bytes written | file.py:466-469 |
| `dec_open` / `dec_write_by_offset` / `dec_close` | ffi | zlib variants with a 4-byte ctx (only if `udbd.zlib.decompress`) | | file.py:94-97, 460-464 |
| `mkdir_r`, `access`, `remove`, `rename`, `statfs`, `exception_cleanup` | ffi | `path\0` (+ `U32 0` / new path / out U32 × 3 / fd, `U32 1`) | 0 ok | file.py:109-388 |
| `calc_file_sha1` | ffi | path, `U32 off`, `U32 len` (0,0 = all), out `U8[20]` | 0 ok, −10 not found, −5 nomem | file.py:291-330 |
| `calc_file_crc32` | ffi | path, out `U8[4]` (**BE** CRC, no final xor), 60 s | | py:`wearable/files/utils.py:304-345` |
| `tsdb_query_count` | svc | **UBJSON** `{path,from,to}` | UBJSON `{result,count,…}` | py:`wearable/tsdb.py:24-36` |
| `tsdb_query` | svc | **UBJSON** `{path:"/data/share/system/<table>",from,to,index,count(-1 all)}` | UBJSON `{result,buf_is_full,count,records:[{ts,d}]}`; page while `buf_is_full` | tsdb.py:40-97; D4 §0 |
| `svc_contacts_sync` / `_get` | svc | `{"values":[{"<phone>":"<name>"},…]}` / `{}` | ignored / JSON array (orientation on readback [?]) | py:`wearable/contacts.py:11-22`; D3 §6 |
| `svc_profiling_control` | ffi | `"1\0"`/`"0\0"` | | settings.py:36-44 |
| `udbd_log_export_start` / `_finish` | svc | `{"format":need_clean}` / empty | `{"result","output":<zip path>,"time"}` | py:`wearable/log.py:72-294` |
| `svc_ota_*` (`set_upgrade_info`, `set_sync_progress`, ffi `set_upgrade_state/choke/quit`, `get_upgrade_state`), `fal_partition_*`, `fal_crc32_calculate` | svc/ffi | OTA engine only; **do not call** | | C §3.15; B §4.6 |
| `_echo` / `_null` / `_lost` | svc / ffi | diagnostics (`_echo` = raw echo, a safe first test [I]) | | py:`wearable/speed.py` |
| `urpc_shell_start/end`, `cin`, ffi `msh_exec(cmd\0, U32 len)` (need_ack only) | svc/ffi | watch console. **Shell = full control; avoid.** | | py:`urpc/services/shell.py` |
| ffi `udbd_log_register(U8 did)` / `_unregister` | ffi | watch log stream to the phone's `putlog` | | py:`urpc/services/log.py` |

**Known SystemStorage keys** [C] D3 §2c, D4: `systemVersion`, `screenAutoLight`, `disconnectRemind`, `cameraDisplay`,
`btEnable`, `phoneConfig{phoneType,osVersionCode,appVersionCode}`, `phonePermission{allowSendMessage,allowContacts}`,
`languageCurrent`, `languageList`, `unitLength` (0 metric / 1 imperial), `timeFormat` (12/24), `dateFormat` (0–3),
`timestamp/zone/offset` (written after a time sync), `worldClock[{describe(urlenc),zone,offset,timezoneId}]`,
`rejectMessage[{content(urlenc),index}]`, `notificationEnable`, `incomingEnable`, `receiveAutoLight`,
`newVersion{size,versionNumber,checkTime,checkResult}`, `upgradeAtNight`, `auto_ota`, `watchFaceConvention{maxCount,width,height,isSupportSort}`,
`imageWatchFaceConvention{maxCount,imageTypes,maxSize}`, `imageWatchFace`, `contactConfig{maxCount}`,
`activityGoal{step,calorie,distance}`, `userPhysicalInfo{height,weight,gender(0 male),birthday(yyyymmdd)}`, `paceZone[6]`,
`sedentaryRemindEnable`, `bloodOxygenAutoRate`, `bloodOxygenLowestEnable/Limit`, `heartAutoRate`, `heartContinuousRate`,
`stressAutoRate`, `stressRemind`, `heartHighestEnable/Limit`, `heartLowestEnable/Limit`, `heartRateZone[6]`,
`heartSportWarn{enable,remindHeart,maxHeart}`, `heartrate.hrTodayLimitObject{average,max,min,resting}HeartRate`,
`todayWeather`, `futureHourWeather`, `futureDayWeather`, `tideWeather`, `unitTemperature`, `weatherEnable`,
`alarms[{index,enable,hour,minute,cycle[],name(urlenc),alarmId}]`, `reminder`, `drinkingWater`, `handWashing`,
`medicineReminder` (`{startHour,startMinute,endHour,endMinute,frequency(s),enable}`), `sleepReminder{enable,hour,minute,second}`,
`musicEnable`, `musicConvention`, `gpsParam`, `ephemerisParams{urls}`, `menstrualEnable`, `menstrualData`,
`log/ota_ctx.json` (OTA context). Nested objects come from Java `build2Json(key, toJson(obj))`, so whether the watch
receives them as objects or as JSON strings is [?] D3, D4.

**DCM pools** [C]: `compass` → `qc.mtu.value` (BLE only). `health` → `target.steps`, `target.calorie`,
`target.distance`, which NoiseFit shows as **today's totals** despite the name [C usage / I meaning].

### 8.2 (b) Watch → phone services (the phone serves them; py:`wearable/boot/service.py:718-733`)

| Service | Body | Phone reply | PC client should |
|---|---|---|---|
| `msg_send_ubjson` / `msg_send` | §7.3 | 1 byte 205/204 (209/208) | **implement** (cli does) |
| `heartbeat` | — | `01` | answer `01` [I] |
| `app_ping`, `app_installed`, `service_daemon_is_connect` | JSON | | optional |
| `devices`, `distribute_id`, `login`, `logout` | local-app bookkeeping | | ignore |
| `udbd_socket`, `udbd_connect/bind/listen/accept/sendto/recvfrom/setsockopt/shutdown/closesocket/getsockname/getpeername/gethostbyname/select/select_wakeup` | UBJSON; int32 LE or UBJSON replies (B §4.9) | | **not by default.** It gives the watch arbitrary TCP/UDP with no authorization. If needed, use an allow-list [I]. |
| `udbd_http_request/getresponse/read/send/close` | UBJSON (B §4.8) | | same as above |
| `putlog`, `cout` | raw text | echo | optional (logging) |
| **`exec_py_patch`** | UBJSON `{"app_id","params"}`. The phone pulls `params['plugin']` from the watch and **`exec`s it as Python** (py:`wearable/py_patch/py_patch.py:82-124`) | | **DANGEROUS: never implement.** Remote code execution on the host. |

cli answers every unknown watch REQ with an **empty RSP** (uRPC "not found"). The real phone replies `service not found` [C].

### 8.3 (c) Feature → route

| Feature | Route (what NoiseFit actually uses) | Read-only? |
|---|---|---|
| Battery | app msg **launcher / 20300** `{}` → `{battery:int, chargeState}` (IDLE 0 / CHARGING 1 / FULL 2; whether it is an int or an enum name on the wire is [?]) | yes [I] |
| Device info | `svc_env_get` device_* + `svc_systemstorage_get ["systemVersion"]`; alt. `device_info`, `svc_ota_get_version`, `_dev_info udbd.ver` | yes |
| Steps today | `svc_dcm_get {"keys":["target.steps","target.calorie","target.distance"],"pool":"health"}` | yes |
| Step history | (gate: req ActiveRecord/30300) `tsdb_query activity_motion` → `d = {sT, sL[], cL[], dL[]}` per minute | yes (the gate is a message) |
| HR | latest: `tsdb_query activity_heartRate from=now to=midnight index 0 count 1` → `records[0].d` bpm. Day: SS `heartrate.hrTodayLimitObject`. Live: Heartrate/30500 `{enable:1,speak:0}`, then listen for 30503 | first two yes |
| Sleep | `tsdb_query activity_sleep` (5 per frame) → `{type,awake,eye_move,light_sleep,deep_sleep,score,grade,enter/exit_sleep_stamp,times,states[{timestamp,value 0 awake/1 REM/2 light/3 deep}]}` | yes |
| SpO2 / stress | `activity_spo2` (int) / `activity_stress` `{score,measureType}` | yes |
| Workouts | `sports_record`, `sports_graph`, `sports_pace`, `sports_section_run/swim`, `sports_spo2`; GPS file `/data/share/gps/<recordId>.bin` | yes |
| Notifications | ffi `svc_notification_push` (§8.1); switches SS `notificationEnable`/`incomingEnable`; delete launcher/20500 | writes |
| Dials | list `svc_dial_info` + `svc_dial_get_current`; apply/uninstall/order ffi; install = push `/download/<id>.dial` + ffi `svc_dial_install(path, alias=id)` (NoiseFit version tag `"qxlsdz.2.0.2"` is Java-only); photo face id `60001001` + `/user/widgets/indexDial/<uuid>.png` + 40101/40103 | list yes |
| Apps | `svc_user_app_installed_info`; install push + ffi `user_app_install`; ffi `app_launch` | list yes |
| Files | §8.1 ffi ops. Write: mkdir_r → open `<remote>.cache` RDWR\|CREAT\|TRUNC → write_by_offset chunks → close → remove old → rename → access | read yes |
| Time | `time_sync_svc` then SS `{timestamp,zone,offset}`; display SS `timeFormat/dateFormat` | writes |
| Weather | SS `todayWeather{pm25,city,currentTemperature,aqi,updateTime,describe(code),max/minTemperature,humidity,ultraviolet,unit}`, `futureHourWeather`, `futureDayWeather`; codes per D2 §4.6 (800 → 0, 801-803 → 1, …); the watch asks with 20800 | writes |
| Alarms | SS `alarms` (whole list replaced) | get yes |
| Music | control W→P 21202; state P→W 21201; local upload push `/data/share/music/<md5(name)>.<ext>` + 21203/21205 | |
| Find | 20100 `{enable}` (find watch), 20200 | writes |

---

## 9. Watch filesystem paths [C] C §5, D1 §4.7, D3, D4

| Path | Use |
|---|---|
| `/download/` | staging; `/download/<id>.dial` (dial install, deleted after); video faces `/download/<name>` |
| `/download/logs/`, `log_20*.zip` | device logs |
| `/user/widgets/indexDial/` | photo-face images |
| `/data/share/system/<table>` | FlashDB TSDB tables (`activity_motion`, `activity_heartRate`, `activity_spo2`, `activity_sleep`, `activity_stress`, `"activity_strength "` **with a trailing space**, `activity_duration`, `activity_status`, `heartRate_highest/lowest`, `sports_record/graph/pace/spo2/section_run/section_swim`) |
| `/data/share/gps/<recordId>.bin` | workout GPS track |
| `/data/share/epo/` | AGPS ephemeris (`EPO_GAL_3.DAT`, `EPO_BDS_3.DAT`, `EPO_GR_3_1.DAT`) |
| `/data/share/music/` | local music |
| `/log/ota_ctx.json` | OTA context |
| `/system/ota/rtthread.rbl`, `file_check.json` | OTA targets (example) |
| `<remote>.cache` | temp file for every push |

TSDB file format: FlashDB TSL, 4 KiB sectors, magic `TSL0`, 40-byte sector header, 16-byte log index; values are UBJSON
(py:`wearable/tsdb_to_sqlite3/tsdb_to_sqlite3.py`) [C]. Paths must be absolute with `/` separators [C].

---

## 10. Open questions for the first live session

| # | Question | How to check |
|---|---|---|
| 1 | Does Windows 11 ARM64 expose an SPP COM port for the watch after pairing, and does the watch's SDP record list 0x1101? | pair, check COM Ports; `linkup` |
| 2 | Real `_link_up` / `_link_up2` reply contents; `udbd.ver`, `udbd.mtu`, `udbd.zlib.decompress` values | `linkup -v` |
| 3 | `device_info` / `svc_ota_get_version` / `svc_env_get` field names; does `device_brand` read `Noise_Pro6` or a number? | `info`, `version`, `env` |
| 4 | Is `chargeState` an int (0/1/2) or an enum name? | `battery` |
| 5 | Does the watch serve anything before 20700 ACCOUNT_SET_ID? Does it reject a foreign accountUuid, or emit 20701 and unbind the phone? | run read-only calls first; only then `account` (and expect NoiseFit to need a re-bind) |
| 6 | Role of BLE service 0x0800 (0x0813/0x0814/0x0815): the same MCF stream over LE, or something else? | `--ble linkup` after the SPP baseline |
| 7 | Does the watch care that NoiseFit answers intermediate `msg_send_ubjson` chunks with 204? | multi-chunk reply (long `svc_dial_info`-style messages) |
| 8 | Byte 4 of the MCF frame: is it ever non-zero from the watch? | `-v` hexdumps |
| 9 | Does the watch send unsolicited REQs right after link-up (e.g. `udbd_socket`, `heartbeat`)? | `listen -v` |
| 10 | Contacts key/value orientation on readback; whether SS nested values are objects or strings | read-only gets |
| 11 | Units: `time_sync_svc` timezone sign for negative offsets; calorie (cal vs kcal); sleep durations (min?) | compare with the watch UI |

---

## 11. Client usage (`scripts/dfuture_client.py`)

Stdlib only; `pyserial` for `--serial`, `bleak` for `--ble`/`scan`/`gatt`. Transport: `--serial COMx` (Windows SPP),
`--rfcomm CH MAC` (Linux), or `--ble MAC` (experimental, auto-detect §1.3). `--ntu` / `--chunk` override slicing
(SPP default 999/994). `-v` hexdumps every chunk. Every session runs link-up first.

| Command | Wire | Writes? |
|---|---|---|
| `selftest` | offline: CRC and frame vectors, link-up hexdumps (§5.2), UBJSON envelope, fake-watch loopback | — |
| `scan`, `gatt MAC` | BLE scan / GATT enumeration + auto-detect result | no |
| `linkup` | §5 | no |
| `info` / `version` | `device_info` / `svc_ota_get_version` | no |
| `env [KEY…]` | `svc_env_get` device_* + `svc_systemstorage_get systemVersion` | no |
| `steps` | `svc_dcm_get health target.*` | no |
| `battery` | app msg launcher/20300 | message only [I] |
| `dials` / `apps` | `svc_dial_info` + `svc_dial_get_current` / `svc_user_app_installed_info` | no |
| `ls PATH` | `lsdir_svc` | no |
| `caps` | probes a fixed list of names (uRPC has no enumeration call) | no |
| `listen --seconds N` | prints watch-initiated app messages | no |
| `call NAME [JSON\|hex:..]` | raw uRPC | **needs `--i-understand`** |
| `timesync` | `time_sync_svc` with the PC clock | **needs `--i-understand`** |
| `account UUID` | 20700 ACCOUNT_SET_ID | **needs `--i-understand`** (may displace the phone's bind, §6) |

cli serves only `msg_send_ubjson`/`msg_send` and answers other watch REQs empty. It never implements `exec_py_patch`
or the socket/HTTP proxies. Never call reset (20400), OTA, FAL, shell or `exec_py_patch`-related paths from it.
