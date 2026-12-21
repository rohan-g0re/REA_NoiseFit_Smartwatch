#!/usr/bin/env python3
"""dfuture_client.py - PC client for the owner's DFUTURE / RT-Thread PersimWear watch
(Noise ColorFit Pro 6 Max, onboarding QR type=dfuture).

Protocol (see docs/dfuture-protocol.md, recovered from NoiseFit 5.4.8 assets/python/{mcf,urpc,wearable}):

    MCF link frame   FC | len16 BE (whole frame) | frameId | 00 | payload | CRC16/MODBUS BE | CF
                     CRC over frame[1:-3] (len..end of payload), written HIGH byte first.
                     The whole frame is sliced into raw (ntu-5)-byte writes; no per-chunk header.
    trans            payload[0] = protocol: 1 = D2D (2 = ARP, 3 = USER unused)
    D2D              [src, dst, pktId, info] + body; info = type<<6 | need_ack<<5 | need_rsp<<4 | prio<<2
                     type REQ=0 RSP=1 ACK=2 BCAST=3; phone did=0, watch daemon did=1.
                     Replies reuse pktId with src/dst swapped.
    uRPC request     name UTF-8 | 00 | ver(=1) | input
    uRPC reply       raw output bytes (empty = service not found, except for "ffi")
    FFI              svc "ffi", input = Arg(U8|ARRAY, func_name) + args...
                     Arg = type | [len16 LE if ARRAY] | value LE  (U8=1 U16=2 U32=4, ARRAY=0x80, EDITABLE=0x40;
                     EDITABLE args send header only). Reply = ret Arg + edited args in order.
    link-up          ffi "_link_up"  ->  svc "_link_up2" {"version": 66560}  ->  ffi _dev_info x3

Transport [C, NoiseFit DFutureConnectHandler + BluetoothProfileSPP]: NoiseFit talks to this watch over **Bluetooth
Classic SPP** (RFCOMM, service UUID 00001101), bonded first; ntu is a hard-coded 999 -> frames sliced into 994 bytes.
The ff02/ff03 chars in the config are ignored on SPP. A BLE GATT path (service 0x0800, 0x0814 rx / 0x0813 tx seen in
docs/gatt-dump.txt) is kept as an experimental --ble option with auto-detect + --service/--rx/--tx overrides.

    Windows: pair the watch in Settings > Bluetooth, open "More Bluetooth settings" > COM Ports, note the
             Outgoing port for the watch, then:  python dfuture_client.py --serial COM5 linkup
    Linux:   sdptool browse <MAC> (find the Serial Port channel), then: dfuture_client.py --rfcomm 1 <MAC> linkup

Commands (read-only unless --i-understand):
    selftest                       offline: CRC/frame/UBJSON vectors, link-up hexdump, fake-watch loopback
    scan / gatt ADDR               BLE scan / GATT enumeration with auto-detect result (BLE only)
    linkup                         link-up, print udbd.ver / udbd.mtu / udbd.zlib.decompress
    info                           device_info (JSON)
    env [KEY...]                   svc_env_get device_* keys + svc_systemstorage_get systemVersion
    version                        svc_ota_get_version
    steps                          svc_dcm_get pool "health" target.steps/calorie/distance (today's totals [I])
    battery                        app message intent 20300 to watch app "launcher" -> {battery, chargeState}
    dials / apps                   svc_dial_info + svc_dial_get_current / svc_user_app_installed_info
    ls PATH                        lsdir_svc
    caps                           probe known uRPC service names (no enumeration call exists in the SDK)
    listen                         print watch-initiated app messages for --seconds
    call NAME [JSON|hex:..]        raw uRPC call                                  -- requires --i-understand
    timesync                       time_sync_svc with this PC's clock             -- requires --i-understand
    account UUID                   intent 20700 ACCOUNT_SET_ID to com.realthread.Settings -- requires --i-understand
    pull REMOTE [LOCAL]            fetch a file off the watch (is_dir/open/lseek/read_by_offset/close); a dir prints lsdir
    activate [UUID]                on-device bind: 20700 ACCOUNT_SET_ID (self-minted UUID) + SystemStorage cameraDisplay=1,
                                   then re-read device_info.activation_time                -- requires --i-understand
    activate --local --field K=V   write the gate field directly via --store (settings|systemstorage|dcm), no account
                                     --store S   setter to use (default settings)
                                   -- requires --i-understand
    stat REMOTE                    is_dir (missing/dir/file) + size via open/lseek(END)/close
    push LOCAL REMOTE              write a file: mkdir_r parents -> open(REMOTE.cache, RDWR|CREAT|TRUNC) ->
                                   write_by_offset chunks (block_size-58) -> close -> remove old -> rename -> verify
                                   size via lseek(END)                                     -- requires --i-understand
    rm REMOTE                      ffi remove(path)                                        -- requires --i-understand
                                   (push/rm refuse anything under /system: client-side safety rail)
    install ARCHIVE [--launch]     push ARCHIVE to /download/<basename>, ffi user_app_install(path\0, U32 launch),
                                   print the return code + meaning, remove the staged archive (as NoiseFit does), then
                                   svc_user_app_installed_info     --keep-staged  leave the archive on the watch
                                                                                           -- requires --i-understand
    uninstall APPID                ffi user_app_uninstall(id\0) (refuses com.realthread.* / launcher)
                                                                                           -- requires --i-understand
    launch URI                     ffi app_launch(uri\0), 1 = success                      -- requires --i-understand
    send APPID INTENT [JSON]       app message {"intent","data","taskId"} to watch app APPID (msg_recv_ubjson), print
                                   the reply carrying the same taskId; JSON may be @file.json; --no-reply = taskId -1,
                                   --timeout S bounds the wait                             -- requires --i-understand
    dial-install FILE.dial         watch face: push FILE to /download/<id>.dial, ffi svc_dial_install(path\0, alias\0)
                                   (30 s), print code + meaning, remove the staged file (as NoiseFit does, success or
                                   failure), then svc_dial_info + svc_dial_get_current
                                     --id ID        default: "id" from app.json inside a CR container, else file stem
                                     --alias A      default: str(time.time()), e.g. "1796501168.3428211"
                                     --apply        then ffi svc_dial_apply(id\0)
                                     --keep-staged  leave /download/<id>.dial on the watch -- requires --i-understand
    dial-uninstall ID              ffi svc_dial_uninstall(id\0) (10 s), then list + current -- requires --i-understand
    dial-apply / dial-hide / dial-unhide ID
                                   ffi svc_dial_apply / svc_dial_hide / svc_dial_unhide(id\0), then list + current
                                                                                           -- requires --i-understand

stdlib only; pyserial for --serial, bleak for --ble. Windows-friendly (no uvloop, no signals).
"""
from __future__ import annotations

import argparse
import asyncio
import json
import sys
import time

# --------------------------------------------------------------------------------------------------------------------
# CRC16 / MODBUS  (mcf/mcf_utils.py __py_calculate_crc16; native wearservice_crc.crc16 identical)
# --------------------------------------------------------------------------------------------------------------------


def crc16_modbus(data: bytes) -> int:
    crc = 0xFFFF
    for b in data:
        crc ^= b
        for _ in range(8):
            crc = (crc >> 1) ^ 0xA001 if crc & 1 else crc >> 1
    return crc


# --------------------------------------------------------------------------------------------------------------------
# MCF link (mcf/link/char_dev.py)
# --------------------------------------------------------------------------------------------------------------------
HEAD, TAIL = 0xFC, 0xCF


class FrameIdGen:
    """Global u8 counter, pre-incremented: first frame carries 0x01 (char_dev/link.py gen_frame_id)."""

    def __init__(self, start: int = 0):
        self.v = start & 0xFF

    def __call__(self) -> int:
        self.v = (self.v + 1) & 0xFF
        return self.v


def mcf_frame(payload: bytes, frame_id: int) -> bytes:
    n = len(payload) + 8
    body = bytes([(n >> 8) & 0xFF, n & 0xFF, frame_id & 0xFF, 0x00]) + payload
    c = crc16_modbus(body)
    return bytes([HEAD]) + body + bytes([(c >> 8) & 0xFF, c & 0xFF, TAIL])


def chunk(frame: bytes, size: int) -> list[bytes]:
    if size <= 0:
        return [frame]
    return [frame[i:i + size] for i in range(0, len(frame), size)]


class FrameParser:
    """Reassembles FC..CF frames from arbitrary notification slices (length + CRC driven, resyncs on junk)."""

    def __init__(self):
        self.buf = bytearray()
        self.bad_crc = 0

    def feed(self, data: bytes) -> list[bytes]:
        """Returns a list of MCF payloads (bytes after the 00 byte, before the CRC)."""
        self.buf += data
        out = []
        while True:
            i = self.buf.find(HEAD)
            if i < 0:
                self.buf.clear()
                break
            if i:
                del self.buf[:i]
            if len(self.buf) < 3:
                break
            n = (self.buf[1] << 8) | self.buf[2]
            if n < 8 or n > 0xFFFF:
                del self.buf[:1]
                continue
            if len(self.buf) < n:
                break
            fr = bytes(self.buf[:n])
            if fr[-1] != TAIL or crc16_modbus(fr[1:-3]) != ((fr[-3] << 8) | fr[-2]):
                self.bad_crc += 1
                del self.buf[:1]
                continue
            del self.buf[:n]
            out.append(fr[5:-3])
        return out


# --------------------------------------------------------------------------------------------------------------------
# trans + D2D (mcf/trans/trans.py, d2d.py)
# --------------------------------------------------------------------------------------------------------------------
PROTO_D2D = 1
REQ, RSP, ACK, BCAST = 0, 1, 2, 3
PHONE_DID, WATCH_DID = 0, 1


def d2d_pack(src: int, dst: int, pkt_id: int, typ: int, need_ack: bool, need_rsp: bool, body: bytes,
             prio: int = 0) -> bytes:
    info = (typ << 6) | (int(need_ack) << 5) | (int(need_rsp) << 4) | ((prio & 3) << 2)
    return bytes([PROTO_D2D, src, dst, pkt_id & 0xFF, info]) + body


def d2d_unpack(payload: bytes):
    if len(payload) < 5 or payload[0] != PROTO_D2D:
        return None
    info = payload[4]
    return dict(src=payload[1], dst=payload[2], pkt_id=payload[3], type=info >> 6,
                need_ack=bool(info & 0x20), need_rsp=bool(info & 0x10), body=bytes(payload[5:]))


# --------------------------------------------------------------------------------------------------------------------
# uRPC + FFI (urpc/src/urpc.py, ffi.py)
# --------------------------------------------------------------------------------------------------------------------
U8, U16, U32, ARRAY, EDITABLE = 0x01, 0x02, 0x04, 0x80, 0x40


def urpc_req(name: str, inp: bytes = b"", ver: int = 1) -> bytes:
    return name.encode() + b"\x00" + bytes([ver]) + bytes(inp)


def arg(typ: int, value=0) -> bytes:
    w = typ & 0x0F
    out = bytes([typ])
    if typ & ARRAY:
        vals = list(value)
        out += (len(vals) * w).to_bytes(2, "little")
        if not typ & EDITABLE:
            out += b"".join(int(v).to_bytes(w, "little") for v in vals)
    elif not typ & EDITABLE:
        out += int(value).to_bytes(w, "little")
    return out


def arg_str(s: str, nul: bool = False) -> bytes:
    return arg(U8 | ARRAY, (s + ("\0" if nul else "")).encode())


def ffi_input(func: str, *args: bytes) -> bytes:
    return arg_str(func) + b"".join(args)


def parse_args(raw: bytes) -> list:
    """Parse a reply's Arg list. Uses the len16 field for arrays (the shipped Python ignores it and swallows the
    rest of the buffer; for a reply whose last Arg is the only array this is equivalent)."""
    out, i = [], 0
    while i < len(raw):
        t = raw[i]
        w = t & 0x0F or 1
        i += 1
        if t & ARRAY:
            n = int.from_bytes(raw[i:i + 2], "little")
            i += 2
            data = raw[i:i + n]
            i += n
            out.append(bytes(data) if w == 1 else [int.from_bytes(data[k:k + w], "little")
                                                    for k in range(0, len(data), w)])
        else:
            out.append(int.from_bytes(raw[i:i + w], "little"))
            i += w
    return out


UDBD_SERVER_VER_NUM = 0x10400  # wearable/__init__.py


def linkup_requests() -> list[tuple[str, bytes]]:
    """(svc name, input) in the order wearable/boot/service.py daemon_init_for_server sends them."""
    dev = lambda key: ffi_input("_dev_info", arg_str(key, nul=True), arg(U8 | ARRAY | EDITABLE, range(32)))
    return [
        ("ffi", ffi_input("_link_up")),
        ("_link_up2", json.dumps({"version": UDBD_SERVER_VER_NUM}).encode()),
        ("ffi", dev("udbd.zlib.decompress")),
        ("ffi", dev("udbd.mtu")),
        ("ffi", dev("udbd.ver")),
    ]


# --------------------------------------------------------------------------------------------------------------------
# Minimal UBJSON (byte-compatible with the py-ubjson 0.16 encoder vendored in assets/python/ubjson, defaults:
# no container counts, float64; bytes -> "[$U#" + len + raw)
# --------------------------------------------------------------------------------------------------------------------
import struct as _st


def _ub_int(v: int) -> bytes:
    if 0 <= v < 256:
        return b"U" + bytes([v])
    if -128 <= v < 0:
        return b"i" + _st.pack(">b", v)
    if -2 ** 15 <= v < 2 ** 15:
        return b"I" + _st.pack(">h", v)
    if -2 ** 31 <= v < 2 ** 31:
        return b"l" + _st.pack(">i", v)
    return b"L" + _st.pack(">q", v)


def _ub_len(n: int) -> bytes:
    return _ub_int(n)


def ubjson_dumpb(o) -> bytes:
    if o is None:
        return b"Z"
    if o is True:
        return b"T"
    if o is False:
        return b"F"
    if isinstance(o, int):
        return _ub_int(o)
    if isinstance(o, float):
        return b"D" + _st.pack(">d", o)
    if isinstance(o, str):
        e = o.encode()
        return (b"C" + e) if len(e) == 1 else (b"S" + _ub_len(len(e)) + e)
    if isinstance(o, (bytes, bytearray)):
        return b"[$U#" + _ub_len(len(o)) + bytes(o)
    if isinstance(o, dict):
        out = b"{"
        for k, v in o.items():
            kb = k.encode()
            out += _ub_len(len(kb)) + kb + ubjson_dumpb(v)
        return out + b"}"
    if isinstance(o, (list, tuple)):
        return b"[" + b"".join(ubjson_dumpb(v) for v in o) + b"]"
    raise TypeError(type(o))


_UB_FIX = {b"i": ">b", b"U": ">B", b"I": ">h", b"l": ">i", b"L": ">q", b"d": ">f", b"D": ">d"}


def ubjson_loadb(b: bytes):
    pos = [0]

    def rd(n):
        s = b[pos[0]:pos[0] + n]
        if len(s) < n:
            raise ValueError("ubjson: truncated")
        pos[0] += n
        return s

    def num(m):
        f = _UB_FIX[m]
        return _st.unpack(f, rd(_st.calcsize(f)))[0]

    def length():
        m = rd(1)
        return num(m)

    def val(m=None):
        m = m or rd(1)
        while m == b"N":
            m = rd(1)
        if m == b"Z":
            return None
        if m == b"T":
            return True
        if m == b"F":
            return False
        if m in _UB_FIX:
            return num(m)
        if m == b"C":
            return rd(1).decode()
        if m in (b"S", b"H"):
            s = rd(length()).decode()
            return s if m == b"S" else float(s)
        if m == b"[":
            typ = cnt = None
            if b[pos[0]:pos[0] + 1] == b"$":
                rd(1)
                typ = rd(1)
            if b[pos[0]:pos[0] + 1] == b"#":
                rd(1)
                cnt = length()
            if typ == b"U" and cnt is not None:
                return bytes(rd(cnt))
            out = []
            if cnt is not None:
                for _ in range(cnt):
                    out.append(val(typ))
                return out
            while True:
                nm = rd(1)
                if nm == b"]":
                    return out
                out.append(val(nm))
        if m == b"{":
            typ = cnt = None
            if b[pos[0]:pos[0] + 1] == b"$":
                rd(1)
                typ = rd(1)
            if b[pos[0]:pos[0] + 1] == b"#":
                rd(1)
                cnt = length()
            out = {}
            while True:
                if cnt is not None and len(out) == cnt:
                    return out
                if cnt is None and b[pos[0]:pos[0] + 1] == b"}":
                    rd(1)
                    return out
                k = rd(length()).decode()
                out[k] = val(typ)
        raise ValueError(f"ubjson: bad marker {m!r} at {pos[0] - 1}")

    return val()


# --------------------------------------------------------------------------------------------------------------------
# App messages (wearable/user_app.py service_app_msg_recv_ubjson; wearable/boot/service.py msg_send_ubjson)
# Phone -> watch app:  uRPC "msg_recv_ubjson" (fw > 2.4.2), input = ubjson({"from":"phone","to":APP,
#   "body":{"tag":"message","content":{"app":APP,"total":N,"msg":<bytes of JSON text>,"index":sent,"timestamp":ms}}})
#   reply ubjson int, 205 (b"U\xcd") = accepted.  Older fw: ffi "msg_recv"(Arg(U8|ARRAY, json+NUL), Arg(U32, len)).
# Watch app -> phone: watch calls phone service "msg_send_ubjson" with the same envelope, content.app=="local.control"
#   for the health app, content.msg = ubjson-encoded message; phone replies 1 byte 0xCD (205).
# NoiseFit message text: {"intent": N, "data": {...}, "taskId": T}  (T 1..65535 when a reply is wanted, -1 otherwise)
# --------------------------------------------------------------------------------------------------------------------
APP_SEND_MSG_SUCCESS = 205
APP_SEND_MSG_FAILED = 204
APP_LAUNCHER = "launcher"
APP_SETTINGS = "com.realthread.Settings"
INTENT_SETTING_BATTERY = 20300
INTENT_ACCOUNT_SET_ID = 20700

# File ops (urpc/services/file.py:29-37): open flags (octal, POSIX-style, as the watch's dfs expects) + lseek whence
O_RDONLY, O_WRONLY, O_RDWR = 0o0, 0o1, 0o2
O_CREAT, O_APPEND, O_TRUNC = 0o100, 0o200, 0o1000
SEEK_SET, SEEK_END = 0, 2
FILE_CHUNK_OVERHEAD = 58          # wearable/files/push.py:29  FileSvc(rpc, block_size - 58)
# Staging dir for the install archive. The real path is chosen Java-side; the dial analog uses /download/<id>.dial,
# so /download/<basename> is the convention (docs/app-package.md section 2) [I].
APP_STAGING_DIR = "/download"
# Paths the client refuses to push to / rm (factory firmware + built-in apps). Not a protocol rule: a client-side
# safety rail so a typo can never overwrite or delete a built-in app. Homebrew apps live in /user/apps, staged in
# /download.
PROTECTED_PREFIXES = ("/system",)
PROTECTED_APP_PREFIXES = ("com.realthread.", "launcher")     # same rail for `uninstall` (built-in app ids)

# user_app_install / user_app_uninstall return codes (wearable/user_app.py:38-55, the watch-reported meanings verbatim)
APP_INSTALL_CODES = {
    0: "success",
    1: "package not found",
    2: "package not valid",
    3: "package info load failed",
    4: "package temporary directory make failed",
    5: "package copy failed",
    6: "package copy not valid",
    7: "package extract json failed",
    8: "old app uninstall failed",
    9: "app resource file deployment failed",
    10: "app info load failed",
    11: "app data store directory creation failed",
    12: "app list update failed",
    101: "no memory",
    102: "permission exception",
    103: "unknown error",
}


# watch-face ("dial") ffi return codes (wearable/dial.py:32-208, the vendor's meanings)
DIAL_INSTALL_CODES = {
    0: "success",
    1: "bad id",
    2: "bad resource path",
    3: "number of installed dial faces reached the upper limit",
    4: "dial JSON information incorrect",
    5: "busy",
    6: "bad alias",
}
DIAL_OP_CODES = {
    "svc_dial_uninstall": {0: "success", 1: "bad id", 2: "installed-dials info wrong"},
    "svc_dial_apply": {0: "success", 1: "bad id", 2: "installed-dials info wrong",
                       3: "dial is hidden, not allowed to apply"},
    "svc_dial_hide": {0: "success"},
    "svc_dial_unhide": {0: "success"},
    "svc_set_dial_order_info": {0: "success"},
}
DIAL_OP_TIMEOUTS = {"svc_dial_uninstall": 10.0}            # others: no timeout given in dial.py -> 10 s here [I]
DIAL_CMDS = {"dial-uninstall": "svc_dial_uninstall", "dial-apply": "svc_dial_apply", "dial-hide": "svc_dial_hide",
             "dial-unhide": "svc_dial_unhide"}


def dial_code_text(func: str, code) -> str:
    table = DIAL_INSTALL_CODES if func == "svc_dial_install" else DIAL_OP_CODES.get(func, {0: "success"})
    if code is None:
        return "no return value (empty ffi reply)"
    return table.get(code, "unrecognised code")


def dial_id_from_container(data: bytes) -> str | None:
    """Best effort: if FILE is a CR v1 container (scripts/prc_tool.py) holding an app.json with an "id", return it.
    prc_tool is loaded by path so this works under `python -I` (no script dir on sys.path). Any failure -> None."""
    if data[:4] != b"CR\x01\x00":
        return None
    try:
        import importlib.util
        import os
        path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "prc_tool.py")
        spec = importlib.util.spec_from_file_location("_prc_tool_for_dials", path)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        want = mod.bkdr131("app.json")
        for loc in mod.parse_prc(data)["locales"]:
            for e in loc["entries"]:
                if e["hash"] == want:
                    j = json.loads(data[e["off"]:e["off"] + e["size"]].decode("utf-8"))
                    v = j.get("id") if isinstance(j, dict) else None
                    if v not in (None, ""):
                        return str(v)
    except Exception:
        return None
    return None


def s32(v: int) -> int:
    """FFI scalar returns parse as unsigned; the watch's C functions return signed ints (fd < 0, -1 = exists, ...)."""
    v &= 0xFFFFFFFF
    return v - (1 << 32) if v >= (1 << 31) else v


def install_code_text(code: int) -> str:
    return APP_INSTALL_CODES.get(code, "unrecognised code (the phone maps anything unknown to 103 unknown error)")


def is_protected(remote: str) -> bool:
    p = "/" + remote.strip("/")
    return p == "/" or any(p == x or p.startswith(x + "/") for x in PROTECTED_PREFIXES)
# A self-minted, cloud-free account id for `activate`. The watch never verifies this against Noise cloud (no crypto
# on the link, accountUuid travels as an opaque string); any stable string works. See docs/activation-flow.md.
DEFAULT_LOCAL_UUID = "0cc1a0de-c0de-4ba1-8000-000000000001"


def app_msg_envelope(app: str, text: bytes, timestamp_ms: int, index: int | None = None, total: int | None = None):
    total = len(text) if total is None else total
    index = len(text) if index is None else index
    return {"from": "phone", "to": app, "body": {"tag": "message", "content": {
        "app": app, "total": total, "msg": bytes(text), "index": index, "timestamp": timestamp_ms}}}


def hexdump(b: bytes, indent: str = "    ") -> str:
    lines = []
    for i in range(0, len(b), 16):
        seg = b[i:i + 16]
        lines.append(f"{indent}{i:04x}  {seg.hex(' '):<47}  {''.join(chr(c) if 32 <= c < 127 else '.' for c in seg)}")
    return "\n".join(lines)


# --------------------------------------------------------------------------------------------------------------------
# Session (transport-agnostic)
# --------------------------------------------------------------------------------------------------------------------
class UrpcError(Exception):
    pass


class Session:
    def __init__(self, write, chunk_size: int, verbose: bool = False, ntu: int = 999):
        self._write = write          # async callable(bytes)
        self.chunk_size = chunk_size
        self.ntu = ntu
        self.verbose = verbose
        self.fid = FrameIdGen()
        self.pkt_id = 0
        self.parser = FrameParser()
        self.waiters: dict[int, asyncio.Future] = {}
        self.unsolicited: list[dict] = []
        self.task_waiters: dict[int, asyncio.Future] = {}
        self.app_msgs: list = []           # decoded watch->phone app messages
        self._rx_msg = {"timestamp": None, "buf": b""}
        self.task_id = 0
        self.block_size = 512              # set after link-up: min(udbd.mtu, ntu*39)
        self.version = "0.0.0"

    def log(self, *a):
        if self.verbose:
            print(*a, file=sys.stderr)

    # inbound ------------------------------------------------------------------------------------------------------
    def on_bytes(self, data: bytes):
        self.log(f"<< {len(data):3d} {bytes(data).hex(' ')}")
        for payload in self.parser.feed(bytes(data)):
            pkt = d2d_unpack(payload)
            if pkt is None:
                self.log(f"   non-D2D payload: {payload.hex(' ')}")
                continue
            if pkt["type"] in (RSP, ACK):
                fut = self.waiters.get(pkt["pkt_id"])
                if pkt["type"] == RSP and fut and not fut.done():
                    fut.set_result(pkt["body"])
                continue
            # REQ / BCAST from the watch (watch->phone services). We serve only msg_send_ubjson / msg_send (app
            # messages); everything else (socket/http proxy, exec_py_patch, ...) gets an empty RSP = "not found".
            self.unsolicited.append(pkt)
            raw = pkt["body"]
            z = raw.find(0)
            name = raw[:z].decode("utf-8", "replace") if z >= 0 else ""
            inp = raw[z + 2:] if z >= 0 else b""
            self.log(f"   watch REQ {name!r} need_ack={pkt['need_ack']} need_rsp={pkt['need_rsp']}")
            out = b""
            if name in ("msg_send_ubjson", "msg_send"):
                out = self._serve_app_msg(name, inp)
            loop = asyncio.get_event_loop()
            if pkt["need_ack"]:
                loop.create_task(self._send_payload(d2d_pack(PHONE_DID, pkt["src"], pkt["pkt_id"], ACK,
                                                             False, False, b"")))
            if pkt["need_rsp"]:
                loop.create_task(self._send_payload(d2d_pack(PHONE_DID, pkt["src"], pkt["pkt_id"], RSP,
                                                             False, False, out)))

    def _serve_app_msg(self, name: str, inp: bytes) -> bytes:
        try:
            if name == "msg_send_ubjson":
                env = ubjson_loadb(inp)
            else:  # legacy: JSON text, msg is a str chunk
                env = json.loads(inp.rstrip(b"\0").decode())
            c = env["body"]["content"]
            st = self._rx_msg
            if st["timestamp"] != c["timestamp"]:
                st.update(timestamp=c["timestamp"], buf=b"")
            chunk_ = c["msg"]
            st["buf"] += chunk_ if isinstance(chunk_, (bytes, bytearray)) else str(chunk_).encode()
            if c["index"] < c["total"]:
                # The shipped phone server (boot/service.py msg_send_ubjson) falls through to gen_result(204) for an
                # intermediate chunk; mirror it byte for byte.
                return bytes([APP_SEND_MSG_FAILED])
            data, st["buf"] = st["buf"], b""
            try:
                msg = ubjson_loadb(data) if name == "msg_send_ubjson" else data.decode()
            except Exception:
                msg = data.decode("utf-8", "replace")
            if isinstance(msg, (bytes, bytearray)):
                msg = msg.decode("utf-8", "replace")
            if isinstance(msg, str):
                try:
                    msg = json.loads(msg)
                except Exception:
                    pass
            self.app_msgs.append({"tag": env["body"].get("tag"), "app": c.get("app"), "msg": msg})
            self.log(f"   app msg from watch ({c.get('app')}): {msg!r}")
            if isinstance(msg, dict) and isinstance(msg.get("taskId"), int):
                fut = self.task_waiters.get(msg["taskId"])
                if fut and not fut.done():
                    fut.set_result(msg)
            return bytes([APP_SEND_MSG_SUCCESS])
        except Exception as e:  # never crash the reader on a malformed message
            self.log(f"   bad app msg: {e}")
            return bytes([0])

    # outbound -----------------------------------------------------------------------------------------------------
    async def _send_payload(self, payload: bytes):
        frame = mcf_frame(payload, self.fid())
        for part in chunk(frame, self.chunk_size):
            self.log(f">> {len(part):3d} {part.hex(' ')}")
            await self._write(part)

    async def exec_svc(self, name: str, inp: bytes = b"", timeout: float = 5.0, retry: int = 1) -> bytes:
        pid = self.pkt_id
        self.pkt_id = (self.pkt_id + 1) & 0xFF
        payload = d2d_pack(PHONE_DID, WATCH_DID, pid, REQ, False, True, urpc_req(name, inp))
        loop = asyncio.get_event_loop()
        try:
            for attempt in range(retry + 1):
                fut = loop.create_future()
                self.waiters[pid] = fut
                await self._send_payload(payload)   # retries resend the same packet (same pktId), as urpc.py does
                try:
                    body = await asyncio.wait_for(fut, timeout)
                    break
                except asyncio.TimeoutError:
                    if attempt == retry:
                        raise UrpcError(f"timeout waiting for {name}")
        finally:
            self.waiters.pop(pid, None)
        if not body and name != "ffi":
            raise UrpcError(f"service {name!r} not found on watch (empty reply)")
        return body

    async def ffi(self, func: str, *args: bytes, timeout: float = 3.0, retry: int = 1) -> list:
        body = await self.exec_svc("ffi", ffi_input(func, *args), timeout=timeout, retry=retry)
        if not body:
            raise UrpcError(f"ffi function {func!r} not found (empty reply)")
        return parse_args(body)

    async def dev_info(self, key: str) -> str:
        r = await self.ffi("_dev_info", arg_str(key, nul=True), arg(U8 | ARRAY | EDITABLE, range(32)))
        n = r[0] if r else 0
        buf = r[1] if len(r) > 1 else b""
        return bytes(buf[:n]).decode("utf-8", "replace") if n else ""

    async def link_up(self) -> dict:
        r1 = await self.exec_svc("ffi", ffi_input("_link_up"), timeout=3, retry=2)
        r2 = await self.exec_svc("_link_up2", json.dumps({"version": UDBD_SERVER_VER_NUM}).encode(),
                                 timeout=3, retry=2)
        info = {"_link_up": r1.hex(), "_link_up2": r2.decode("utf-8", "replace")}
        for k in ("udbd.zlib.decompress", "udbd.mtu", "udbd.ver"):
            try:
                info[k] = await self.dev_info(k)
            except UrpcError as e:
                info[k] = f"<{e}>"
        try:
            self.block_size = min(int(info["udbd.mtu"]), self.ntu * 39)
        except (ValueError, TypeError):
            pass
        if info.get("udbd.ver") and not info["udbd.ver"].startswith("<"):
            self.version = info["udbd.ver"]
        info["block_size"] = self.block_size
        return info

    def ver_gt(self, v: str) -> bool:
        t = lambda s: tuple(int(x) for x in s.split(".")[:3] if x.isdigit())
        try:
            return t(self.version) > t(v)
        except ValueError:
            return True

    async def app_message(self, app: str, intent: int, data: dict, want_reply: bool = True,
                          timeout: float = 6.0):
        """NoiseFit RttMsgUtil.sendMsgWithResult: send {"intent","data","taskId"} to a watch app, then wait for the
        watch app's reply message (delivered via the watch->phone msg_send_ubjson service) with the same taskId."""
        tid = -1
        if want_reply:
            self.task_id = self.task_id % 65535 + 1
            tid = self.task_id
        text = json.dumps({"intent": intent, "data": data, "taskId": tid}).encode()
        loop = asyncio.get_event_loop()
        fut = loop.create_future()
        if want_reply:
            self.task_waiters[tid] = fut
        try:
            ts = int(time.time() * 1000)
            if self.ver_gt("2.4.2"):
                step = max(16, self.block_size - 196)
                for off in range(0, len(text), step):
                    part = text[off:off + step]
                    env = app_msg_envelope(app, part, ts, index=off + len(part), total=len(text))
                    r = await self.exec_svc("msg_recv_ubjson", ubjson_dumpb(env), timeout=3)
                    code = ubjson_loadb(r) if r[:1] in (b"U", b"i", b"I", b"l") else (r[1] if len(r) > 1 else r[0])
                    if code != APP_SEND_MSG_SUCCESS:
                        raise UrpcError(f"watch rejected app message (code {code})")
            else:
                env = app_msg_envelope(app, b"", ts)
                env["body"]["content"]["msg"] = text.decode()
                blob = (json.dumps(env) + "\0").encode()
                r = await self.ffi("msg_recv", arg(U8 | ARRAY, blob), arg(U32, len(blob)))
                if r[0] != APP_SEND_MSG_SUCCESS:
                    raise UrpcError(f"watch rejected app message (code {r[0]})")
            if not want_reply:
                return None
            return await asyncio.wait_for(fut, timeout)
        except asyncio.TimeoutError:
            raise UrpcError(f"no reply from watch app {app!r} for intent {intent} (taskId {tid})")
        finally:
            self.task_waiters.pop(tid, None)

    async def ping(self) -> list:
        return await self.ffi("_ping", arg(U8, 0xFF), timeout=2)

    # file read (pull) -- urpc/services/file.py FileSvc.__data_read: is_dir -> open(RDONLY) -> lseek(END) for size
    # -> lseek(SET) -> read_by_offset loop (n = min(remaining, block_size-58)) -> close.
    async def is_dir(self, remote: str, timeout: float = 5.0) -> int:
        """0 = missing, 1 = directory, 2 = file (file.py is_dir / path.py:178)."""
        r = await self.ffi("is_dir", arg_str(remote, nul=True), timeout=timeout)
        return r[0] if r else 0

    async def read_file(self, remote: str, timeout: float = 20.0) -> tuple[bytes, int]:
        r = await self.ffi("open", arg_str(remote, nul=True), arg(U32, O_RDONLY), timeout=timeout)
        fd = r[0] if r else 0
        sfd = s32(fd)                                         # ffi ret is unsigned; a negative fd is an error
        if sfd < 0:
            raise UrpcError(f"open({remote!r}) failed (fd={sfd})")
        try:
            size = (await self.ffi("lseek", arg(U32, fd), arg(U32, 0), arg(U32, SEEK_END), timeout=timeout))[0]
            await self.ffi("lseek", arg(U32, fd), arg(U32, 0), arg(U32, SEEK_SET), timeout=timeout)
            step = max(16, self.block_size - 58)              # push.py FileSvc(rpc, block_size - 58)
            out, off = bytearray(), 0
            while off < size:
                n = min(step, size - off)
                r = await self.ffi("read_by_offset", arg(U32, fd), arg(U32, off),
                                    arg(U8 | ARRAY | EDITABLE, [0] * n), arg(U32, n), timeout=timeout)
                nread = r[0] if r else 0
                data = r[1] if len(r) > 1 else b""
                if nread <= 0:
                    break
                out += bytes(data)[:nread]
                off += nread
            return bytes(out), size
        finally:
            try:
                await self.ffi("close", arg(U32, fd), timeout=timeout)
            except UrpcError:
                pass

    # file write (push) -- urpc/services/file.py FileSvc.data_write (file.py:405-528), the mirror of the read path:
    # mkdir_r each parent -> open(<remote>.cache, RDWR|CREAT|TRUNC) -> [exception_cleanup(fd, 1)] -> write_by_offset
    # loop (n = min(remaining, block_size-58), advance by the returned count) -> close -> if access(remote):
    # remove(remote) -> rename(<remote>.cache, remote) -> access(remote).  The zlib variant (dec_open /
    # dec_write_by_offset / dec_close) is an optimisation NoiseFit uses only when the data compresses >= 2x; the plain
    # path is always valid, so the client never uses dec_*.  fs_continue_write's SHA-1 resume is skipped too (every
    # push is a fresh write).
    async def mkdir_parents(self, remote: str, timeout: float = 5.0) -> list[str]:
        """file.py fs_mkdir(remote, dir=False): mkdir_r(U8[] "/a/\\0", U32 mode=0) for every parent prefix, root
        first, *with* the trailing slash. ret 0 = created, -1 = already exists (both fine), else failure."""
        made, prefix = [], "/"
        for part in [p for p in remote.split("/")[1:-1] if p]:
            prefix += part + "/"
            r = s32((await self.ffi("mkdir_r", arg_str(prefix, nul=True), arg(U32, 0), timeout=timeout))[0])
            if r == 0:
                made.append(prefix)
            elif r != -1:
                raise UrpcError(f"mkdir_r({prefix!r}) failed (ret {r})")
        return made

    async def access(self, remote: str, timeout: float = 5.0) -> bool:
        """file.py fs_access: access(U8[] path\\0) -> 0 = exists. One arg only on the wire (no mode)."""
        return s32((await self.ffi("access", arg_str(remote, nul=True), timeout=timeout))[0]) == 0

    async def remove(self, remote: str, timeout: float = 10.0) -> int:
        """file.py fs_remove / files/utils.py remove: remove(U8[] path\\0) -> 0 ok, else 'no such file or opened'."""
        return s32((await self.ffi("remove", arg_str(remote, nul=True), timeout=timeout))[0])

    async def rename(self, old: str, new: str, timeout: float = 5.0) -> int:
        """file.py fs_rename: rename(U8[] old\\0, U8[] new\\0) -> 0 ok."""
        return s32((await self.ffi("rename", arg_str(old, nul=True), arg_str(new, nul=True), timeout=timeout))[0])

    async def file_size(self, remote: str, timeout: float = 5.0) -> int:
        """open(RDONLY) -> lseek(fd, 0, END) -> close: the size probe of the read path / file.py fs_file_size."""
        r = await self.ffi("open", arg_str(remote, nul=True), arg(U32, O_RDONLY), timeout=timeout)
        fd = r[0] if r else 0
        if s32(fd) < 0:
            raise UrpcError(f"open({remote!r}) failed (fd={s32(fd)})")
        try:
            return (await self.ffi("lseek", arg(U32, fd), arg(U32, 0), arg(U32, SEEK_END), timeout=timeout))[0]
        finally:
            try:
                await self.ffi("close", arg(U32, fd), timeout=timeout)
            except UrpcError:
                pass

    async def stat(self, remote: str, timeout: float = 5.0) -> dict:
        kind = await self.is_dir(remote, timeout=timeout)
        out = {"path": remote, "kind": {0: "missing", 1: "dir", 2: "file"}.get(kind, f"?{kind}")}
        if kind == 2:
            out["size"] = await self.file_size(remote, timeout=timeout)
        return out

    async def write_file(self, remote: str, data: bytes, mkdir: bool = True, timeout: float = 10.0,
                         rename_tries: int = 10, progress=None) -> dict:
        """Write `data` to `remote` the way FileSvc.data_write does, then verify the size via lseek(END)."""
        res = {"remote": remote, "size": len(data)}
        if mkdir:
            res["mkdir"] = await self.mkdir_parents(remote, timeout=timeout)
        cache = remote + ".cache"
        r = await self.ffi("open", arg_str(cache, nul=True), arg(U32, O_RDWR | O_CREAT | O_TRUNC), timeout=timeout)
        fd = r[0] if r else 0
        if s32(fd) < 0:
            raise UrpcError(f"open({cache!r}, RDWR|CREAT|TRUNC) failed (fd={s32(fd)})")
        # fs_write passes failed_cleanup=True: exception_cleanup(fd, U32 1) asks the watch to delete the .cache if the
        # link drops mid-transfer. Best effort: older firmware lacks it (empty reply) and file.py tolerates that too.
        try:
            res["exception_cleanup"] = s32((await self.ffi("exception_cleanup", arg(U32, fd), arg(U32, 1),
                                                           timeout=timeout))[0])
        except UrpcError:
            res["exception_cleanup"] = None
        step = max(16, self.block_size - FILE_CHUNK_OVERHEAD)
        off, failed = 0, False
        try:
            while off < len(data):
                part = data[off:off + step]
                r = await self.ffi("write_by_offset", arg(U32, fd), arg(U32, off), arg(U8 | ARRAY, part),
                                   arg(U32, len(part)), timeout=timeout)
                n = s32(r[0]) if r else 0
                if n <= 0:                                    # file.py:469  result.signed() <= 0 -> write failed
                    raise UrpcError(f"write_by_offset at offset {off} failed (ret {n})")
                off += n                                      # file.py:481  offset += result.signed()
                if progress:
                    progress(off, len(data))
        except BaseException:
            failed = True
            raise
        finally:
            try:
                await self.ffi("close", arg(U32, fd), timeout=timeout)
            except UrpcError:
                if not failed:
                    raise
        if await self.access(remote, timeout=timeout):
            res["removed_old"] = await self.remove(remote, timeout=timeout)
        # file.py retries the rename 60 x 1 s in case a stale fd still holds the target; 10 tries is plenty here.
        rc = None
        for _ in range(rename_tries):
            rc = await self.rename(cache, remote, timeout=timeout)
            if rc == 0:
                break
            await asyncio.sleep(1.0)
        else:
            raise UrpcError(f"rename({cache!r} -> {remote!r}) failed (ret {rc})")
        if not await self.access(remote, timeout=timeout):
            raise UrpcError(f"{remote!r} missing after rename")
        res["remote_size"] = await self.file_size(remote, timeout=timeout)
        res["verified"] = res["remote_size"] == len(data)
        return res

    # user apps -- wearable/user_app.py (the path NoiseFit itself uses) and urpc/services/app.py (developer tool)
    async def installed_apps(self, timeout: float = 3.0):
        """svc_user_app_installed_info, empty body, 3 s -> JSON (user_app.py:141-149). Key schema is watch-defined
        and not in the APK [?]; printed verbatim."""
        raw = await self.exec_svc("svc_user_app_installed_info", b"", timeout=timeout)
        try:
            return json.loads(raw.decode("utf-8"))
        except Exception:
            return raw.decode("utf-8", "replace")

    async def app_install(self, remote: str, launch: bool = False, timeout: float = 60.0) -> int:
        """ffi user_app_install(U8[] path\\0, U32 launch) -> code (APP_INSTALL_CODES; 0 = success).
        Width of `launch`: wearable/user_app.py:65 (NoiseFit's production path) sends U32; the developer AppSvc
        (urpc/services/app.py:29) sends U8 1. Both are a C int param on the watch; the client follows NoiseFit (U32)
        [?: which width the native ffi stub actually declares is not visible; U32 is the one NoiseFit ships].
        Timeout: 30 s in wearable, 60 s in AppSvc; 60 s here. retry=0 so a slow extract is never re-triggered by a
        resend of the same packet."""
        r = await self.ffi("user_app_install", arg_str(remote, nul=True), arg(U32, int(bool(launch))),
                           timeout=timeout, retry=0)
        return r[0] if r else 103

    async def app_uninstall(self, app_id: str, timeout: float = 10.0) -> int:
        """ffi user_app_uninstall(U8[] id\\0) -> same code table (user_app.py:127-138)."""
        r = await self.ffi("user_app_uninstall", arg_str(app_id, nul=True), timeout=timeout, retry=0)
        return r[0] if r else 103

    async def app_launch(self, uri: str, timeout: float = 10.0) -> int:
        """ffi app_launch(U8[] uri\\0) -> **1 = success**, 0 = failed (user_app.py:152-163; the phone code carries a
        TODO to flip this to 0 = success later). The uri format for a homebrew app comes from its app.json [?]."""
        r = await self.ffi("app_launch", arg_str(uri, nul=True), timeout=timeout)
        return r[0] if r else 0

    async def install_app(self, data: bytes, name: str, launch: bool = False, keep_staged: bool = False,
                          progress=None) -> dict:
        """service_user_app_install (user_app.py:96-124 + __app_install__ 58-93): push the archive to
        /download/<name>, user_app_install(path, launch), then remove the staged archive (the phone removes it on
        success *and* on failure), then read back svc_user_app_installed_info.
        The package is a CR v1 app.prc (docs/app-package.md, docs/prc-format.md) [I]; a ZIP was rejected live with code 2 [C]."""
        remote = f"{APP_STAGING_DIR}/{name}"
        res = {"staged": remote, "push": await self.write_file(remote, data, progress=progress)}
        if not res["push"]["verified"]:
            raise UrpcError(f"staged size mismatch: {res['push']['remote_size']} != {len(data)}")
        code = await self.app_install(remote, launch)
        res.update(code=code, meaning=install_code_text(code), ok=code == 0)
        if not keep_staged:
            try:
                res["staged_removed"] = (await self.remove(remote)) == 0 if await self.access(remote) else "gone"
            except UrpcError as e:
                res["staged_removed"] = f"<{e}>"
        try:
            res["installed"] = await self.installed_apps()
        except UrpcError as e:
            res["installed"] = f"<{e}>"
        return res

    # watch faces ("dials") -- wearable/dial.py
    async def dial_list(self, timeout: float = 10.0):
        """svc_dial_info, empty body, 10 s -> JSON array [{id,alias,version,group,isHide,isEditable}]; dial.py falls
        back to a UBJSON-wrapped JSON string, so try that too; anything else is returned as text."""
        raw = await self.exec_svc("svc_dial_info", b"", timeout=timeout)
        try:
            return json.loads(raw.rstrip(b"\0").decode("utf-8"))
        except Exception:
            pass
        try:
            v = ubjson_loadb(raw)
            return json.loads(v) if isinstance(v, (str, bytes)) else v
        except Exception:
            return raw.decode("utf-8", "replace")

    async def dial_current(self, timeout: float = 10.0) -> str:
        """svc_dial_get_current -> plain string (the current dial id), dial.py:148-155."""
        return (await self.exec_svc("svc_dial_get_current", b"", timeout=timeout)).rstrip(b"\0").decode("utf-8", "replace")

    async def dial_ffi(self, func: str, *strs: str, timeout: float = 10.0):
        """ffi FUNC(U8[] s\\0, ...) -> int code (signed), or None on an empty ret. Every dial call takes only
        NUL-terminated strings, encoded exactly like user_app_install's path (arg_str(nul=True)). retry=0: never
        re-send a state-changing call."""
        r = await self.ffi(func, *(arg_str(x, nul=True) for x in strs), timeout=timeout, retry=0)
        return s32(r[0]) if r and isinstance(r[0], int) else None

    async def dial_op(self, func: str, dial_id: str) -> int | None:
        return await self.dial_ffi(func, dial_id, timeout=DIAL_OP_TIMEOUTS.get(func, 10.0))

    async def install_dial(self, data: bytes, dial_id: str, alias: str, keep_staged: bool = False,
                           progress=None) -> dict:
        """dial.py:32-116: push the .dial to /download/<id>.dial, ffi svc_dial_install(path\\0, alias\\0) (30 s), then
        remove the staged file whether the install succeeded or not, then read back svc_dial_info / current."""
        remote = f"{APP_STAGING_DIR}/{dial_id}.dial"
        res = {"id": dial_id, "alias": alias, "staged": remote,
               "push": await self.write_file(remote, data, progress=progress)}
        if not res["push"]["verified"]:
            raise UrpcError(f"staged size mismatch: {res['push']['remote_size']} != {len(data)}")
        code = await self.dial_ffi("svc_dial_install", remote, alias, timeout=30.0)
        res.update(code=code, meaning=dial_code_text("svc_dial_install", code), ok=code == 0)
        if not keep_staged:
            try:
                res["staged_removed"] = (await self.remove(remote)) == 0 if await self.access(remote) else "gone"
            except UrpcError as e:
                res["staged_removed"] = f"<{e}>"
        res.update(await self.dial_state())
        return res

    async def dial_state(self) -> dict:
        out = {}
        for k, fn in (("dials", self.dial_list), ("current", self.dial_current)):
            try:
                out[k] = await fn()
            except UrpcError as e:
                out[k] = f"<{e}>"
        return out

    async def device_info_json(self, timeout: float = 3.0) -> dict:
        try:
            di = json.loads((await self.exec_svc("device_info", timeout=timeout)).decode("utf-8", "replace"))
        except Exception:
            return {}
        return di.get("values", di) if isinstance(di, dict) else {}

    async def activation_time(self, timeout: float = 3.0):
        return (await self.device_info_json(timeout)).get("activation_time")

    async def set_fields(self, store: str, fields: dict, pool: str = "health", timeout: float = 3.0) -> bytes:
        """Direct uRPC state write, no account/cloud. store in {systemstorage, settings, dcm}
        (wearable/system_storage.py:20 / settings.py:21 / dcm.py:36)."""
        if store == "systemstorage":
            return await self.exec_svc("svc_systemstorage_set", json.dumps({"values": fields}).encode(), timeout=timeout)
        if store == "settings":
            return await self.exec_svc("svc_settings_set", json.dumps(fields).encode(), timeout=timeout)
        if store == "dcm":
            return await self.exec_svc("svc_dcm_set", json.dumps({"values": fields, "pool": pool}).encode(), timeout=timeout)
        raise UrpcError(f"unknown store {store!r}")

    async def activate(self, account_uuid: str, camera_display: bool = True, timeout: float = 6.0) -> dict:
        """The purely-on-device, no-cloud bind NoiseFit performs: app message intent 20700 ACCOUNT_SET_ID to
        com.realthread.Settings with an (arbitrary) accountUuid string, then SystemStorage {"cameraDisplay":1}.
        The 20700 handler and the activation gate live in the watch's compiled Settings/launcher .prc, so whether
        this clears the Add-Device screen is confirmed only on hardware. See docs/activation-flow.md."""
        res = {"account_uuid": account_uuid, "activation_time_before": await self.activation_time()}
        res["account_set_id_reply"] = await self.app_message(APP_SETTINGS, INTENT_ACCOUNT_SET_ID,
                                                             {"accountUuid": account_uuid}, timeout=timeout)
        if camera_display:
            cam = await self.set_fields("systemstorage", {"cameraDisplay": 1})
            res["cameraDisplay_set"] = cam.decode("utf-8", "replace") if cam else ""
        res["activation_time_after"] = await self.activation_time()
        return res


# --------------------------------------------------------------------------------------------------------------------
# Transports
# --------------------------------------------------------------------------------------------------------------------
# Candidate (service, rx=phone->watch write, tx=watch->phone notify) triples, most likely first.
#  1. Live GATT dump of this unit (docs/gatt-dump.txt): service 0x0800, 0x0814 "Data rx Path" (write-no-rsp),
#     0x0813 "Data tx Path" (notify).
#  2. NoiseFit DFutureConnectHandler config: service 00001101, rx ff02, tx ff03.
def u16(x: int) -> str:
    return f"0000{x:04x}-0000-1000-8000-00805f9b34fb"


SPP_NTU = 999   # BluetoothProfileSPP reports a hard-coded mtu of 999 -> daemon_connected {"mtu":999}

CANDIDATES = [
    (u16(0x0800), u16(0x0814), u16(0x0813)),
    (u16(0x1101), u16(0xFF02), u16(0xFF03)),
    (None, u16(0xFF02), u16(0xFF03)),   # ff02/ff03 under any service
]


def norm_uuid(s: str | None) -> str | None:
    if s is None:
        return None
    s = s.lower().strip()
    if s.startswith("0x"):
        s = s[2:]
    if len(s) <= 4:
        return u16(int(s, 16))
    if len(s) == 8:
        return f"{s}-0000-1000-8000-00805f9b34fb"
    return s


def pick_chars(services, svc=None, rx=None, tx=None):
    """Return (service_uuid, rx_char, tx_char, how). Explicit overrides win; else first matching candidate; else
    heuristic: a vendor service with one notify char and one write char."""
    allc = {}
    for s in services:
        for c in s.characteristics:
            allc.setdefault(c.uuid.lower(), (s, c))
    if rx or tx:
        rxc = allc.get(norm_uuid(rx)) if rx else None
        txc = allc.get(norm_uuid(tx)) if tx else None
        if rxc and txc:
            return rxc[0].uuid, rxc[1], txc[1], "override"
        raise SystemExit(f"override chars not found: rx={rx} found={bool(rxc)} tx={tx} found={bool(txc)}")
    for s_u, rx_u, tx_u in CANDIDATES:
        if svc and s_u and norm_uuid(svc) != s_u:
            continue
        if rx_u in allc and tx_u in allc:
            s_obj = allc[rx_u][0]
            if s_u is None or s_obj.uuid.lower() == s_u:
                return s_obj.uuid, allc[rx_u][1], allc[tx_u][1], f"candidate {s_u or '*'}"
    std = ("00001800", "00001801", "0000180a", "0000180f")
    for s in services:
        if svc and s.uuid.lower() != norm_uuid(svc):
            continue
        if s.uuid.lower().startswith(std):
            continue
        n = [c for c in s.characteristics if "notify" in c.properties or "indicate" in c.properties]
        w = [c for c in s.characteristics if "write-without-response" in c.properties or "write" in c.properties]
        w = [c for c in w if not n or c.uuid != n[0].uuid] or w
        if n and w:
            return s.uuid, w[0], n[0], "heuristic"
    raise SystemExit("no vendor service with a write+notify pair found; pass --service/--rx/--tx")


async def ble_session(addr: str, a) -> tuple:
    try:
        from bleak import BleakClient
    except ImportError:
        raise SystemExit("pip install bleak")
    client = BleakClient(addr, timeout=a.timeout)
    await client.connect()
    svc_uuid, rxc, txc, how = pick_chars(client.services, a.service, a.rx, a.tx)
    mtu = getattr(client, "mtu_size", 23) or 23
    ntu = a.ntu or (mtu - 3)                              # [I] see doc: what Java passes as ntu
    size = a.chunk or max(20, ntu - 5)                    # char_dev.update_mtu(m): slice = m - 5
    use_rsp = a.write_with_response or ("write-without-response" not in rxc.properties)
    print(f"# {addr} service={svc_uuid} rx={rxc.uuid} tx={txc.uuid} ({how}) mtu={mtu} ntu={ntu} chunk={size} "
          f"write={'with' if use_rsp else 'without'}-response", file=sys.stderr)

    async def write(b: bytes):
        await client.write_gatt_char(rxc, b, response=use_rsp)

    sess = Session(write, size, a.verbose, ntu)
    await client.start_notify(txc, lambda _c, d: sess.on_bytes(d))
    return client, sess


class RfcommLink:
    """Classic SPP over stdlib socket (Linux/Windows: AF_BLUETOOTH + BTPROTO_RFCOMM)."""

    def __init__(self, addr: str, channel: int):
        import socket
        self.s = socket.socket(socket.AF_BLUETOOTH, socket.SOCK_STREAM, socket.BTPROTO_RFCOMM)
        self.s.connect((addr, channel))
        self.s.setblocking(False)

    async def disconnect(self):
        self.s.close()


async def rfcomm_session(addr: str, a):
    link = RfcommLink(addr, a.rfcomm)
    loop = asyncio.get_event_loop()

    async def write(b: bytes):
        await loop.sock_sendall(link.s, b)

    ntu = a.ntu or SPP_NTU
    size = a.chunk or (ntu - 5)                           # same 994-byte slicing NoiseFit uses on SPP
    sess = Session(write, size, a.verbose, ntu)

    async def reader():
        while True:
            d = await loop.sock_recv(link.s, 4096)
            if not d:
                break
            sess.on_bytes(d)

    loop.create_task(reader())
    print(f"# {addr} RFCOMM channel {a.rfcomm}", file=sys.stderr)
    return link, sess


class SerialLink:
    """Classic SPP via the OS virtual COM port (Windows: pair the watch, then 'More Bluetooth settings' > COM Ports
    shows an Outgoing port for the watch's SPP service). Needs pyserial."""

    def __init__(self, port: str):
        try:
            import serial
        except ImportError:
            raise SystemExit("pip install pyserial  (needed for --serial)")
        self.ser = serial.Serial(port, 115200, timeout=0.05)

    async def disconnect(self):
        self.ser.close()


async def serial_session(port: str, a):
    link = SerialLink(port)
    loop = asyncio.get_event_loop()
    ntu = a.ntu or SPP_NTU
    size = a.chunk or (ntu - 5)

    async def write(b: bytes):
        await loop.run_in_executor(None, link.ser.write, b)

    sess = Session(write, size, a.verbose, ntu)

    async def reader():
        while link.ser.is_open:
            try:
                d = await loop.run_in_executor(None, link.ser.read, 999)
            except Exception:
                break
            if d:
                sess.on_bytes(d)

    loop.create_task(reader())
    print(f"# serial {port} (SPP) ntu={ntu} chunk={size}", file=sys.stderr)
    return link, sess


async def open_session(a):
    if a.serial:
        return await serial_session(a.serial, a)
    if a.rfcomm is not None:
        return await rfcomm_session(a.addr, a)
    if a.ble:
        return await ble_session(a.addr, a)
    raise SystemExit("choose a transport: --serial COMx | --rfcomm CH (with ADDR) | --ble (with ADDR)")


# --------------------------------------------------------------------------------------------------------------------
# Commands
# --------------------------------------------------------------------------------------------------------------------
# Read-only probes used by `caps`: (svc, input). Services that take no input and only report state.
PROBES = [
    ("device_info", b""),
    ("svc_ota_get_version", b""),
    ("svc_dial_info", b""),
    ("svc_dial_get_current", b""),
    ("svc_user_app_installed_info", b""),
    ("lsdir_svc", b"/\0"),
    ("svc_env_get", b"{}"),
]


def pretty(b: bytes) -> str:
    try:
        return json.dumps(json.loads(b.decode("utf-8")), indent=2, ensure_ascii=False)
    except Exception:
        try:
            return repr(b.decode("utf-8"))
        except Exception:
            return b.hex(" ")


def _progress(done: int, total: int):
    print(f"\r# {done}/{total} bytes ({100 * done // max(1, total)}%)", end="", file=sys.stderr, flush=True)


async def run(a):
    if a.cmd == "scan":
        from bleak import BleakScanner
        for d, adv in (await BleakScanner.discover(timeout=a.timeout, return_adv=True)).values():
            print(f"{d.address}  rssi={adv.rssi:4d}  {d.name or ''}  {adv.service_uuids}")
        return
    if a.cmd == "gatt":
        from bleak import BleakClient
        async with BleakClient(a.addr, timeout=a.timeout) as c:
            for s in c.services:
                print(f"SERVICE {s.uuid}  {s.description}")
                for ch in s.characteristics:
                    print(f"  CHAR {ch.uuid} h={ch.handle:3d} {','.join(ch.properties)}")
            try:
                su, rxc, txc, how = pick_chars(c.services, a.service, a.rx, a.tx)
                print(f"\nauto-detect: service={su} rx={rxc.uuid} tx={txc.uuid} ({how}); mtu={c.mtu_size}")
            except SystemExit as e:
                print(f"\nauto-detect failed: {e}")
        return

    gated = {"call", "timesync", "account", "activate", "push", "rm", "install", "uninstall", "launch", "send",
             "dial-install", *DIAL_CMDS}
    if a.cmd in gated and not a.i_understand:
        raise SystemExit(f"'{a.cmd}' writes to the watch; re-run with --i-understand")

    link, sess = await open_session(a)
    try:
        info = await sess.link_up()
        print("# link-up:", json.dumps(info), file=sys.stderr)
        if a.cmd == "linkup":
            print(json.dumps(info, indent=2))
        elif a.cmd == "info":
            print(pretty(await sess.exec_svc("device_info", timeout=3)))
        elif a.cmd == "version":
            print(pretty(await sess.exec_svc("svc_ota_get_version", timeout=3)))
        elif a.cmd == "dials":
            print("all:", pretty(await sess.exec_svc("svc_dial_info", timeout=10)))
            print("current:", pretty(await sess.exec_svc("svc_dial_get_current", timeout=10)))
        elif a.cmd == "apps":
            print(pretty(await sess.exec_svc("svc_user_app_installed_info", timeout=5)))
        elif a.cmd == "env":
            keys = [k for k in a.rest[1:] if k] or ["device_product", "device_brand", "device_color", "device_sn", "device_addr"]
            print(pretty(await sess.exec_svc("svc_env_get", json.dumps({"keys": keys}).encode(), timeout=3)))
            print("systemStorage:", pretty(await sess.exec_svc(
                "svc_systemstorage_get", json.dumps({"keys": ["systemVersion"]}).encode(), timeout=3)))
        elif a.cmd == "steps":
            body = {"keys": ["target.steps", "target.calorie", "target.distance"], "pool": "health"}
            print(pretty(await sess.exec_svc("svc_dcm_get", json.dumps(body).encode(), timeout=3)))
        elif a.cmd == "battery":
            r = await sess.app_message(APP_LAUNCHER, INTENT_SETTING_BATTERY, {})
            print(json.dumps(r, indent=2, ensure_ascii=False))
        elif a.cmd == "listen":
            print(f"# listening {a.seconds}s for watch-initiated messages", file=sys.stderr)
            await asyncio.sleep(a.seconds)
            for m in sess.app_msgs:
                print(json.dumps(m, ensure_ascii=False, default=lambda b: b.hex()))
        elif a.cmd == "account":
            r = await sess.app_message(APP_SETTINGS, INTENT_ACCOUNT_SET_ID, {"accountUuid": a.rest[1]})
            print(json.dumps(r, indent=2, ensure_ascii=False))
        elif a.cmd == "pull":
            remote = a.path
            kind = await sess.is_dir(remote)
            if kind == 0:
                raise SystemExit(f"{remote!r} not found on watch")
            if kind == 1:
                print(f"# {remote} is a directory; listing (pull individual files):")
                print(pretty(await sess.exec_svc("lsdir_svc", (remote.rstrip('/') + "\0").encode(), timeout=5)))
            else:
                import hashlib
                data, size = await sess.read_file(remote)
                out = a.data or remote.rstrip('/').rsplit('/', 1)[-1] or "pulled.bin"
                with open(out, "wb") as f:
                    f.write(data)
                print(f"# pulled {remote} -> {out}  ({len(data)}/{size} bytes, sha1 {hashlib.sha1(data).hexdigest()})")
        elif a.cmd == "stat":
            print(json.dumps(await sess.stat(a.path), indent=2))
        elif a.cmd == "push":
            import hashlib
            with open(a.local_path, "rb") as f:
                data = f.read()
            res = await sess.write_file(a.remote_path, data, progress=_progress)
            print(file=sys.stderr)
            print(json.dumps(res, indent=2))
            print(f"# pushed {a.local_path} -> {a.remote_path}  ({len(data)} bytes, sha1 "
                  f"{hashlib.sha1(data).hexdigest()}); watch size {res['remote_size']} -> "
                  f"{'VERIFIED' if res['verified'] else 'SIZE MISMATCH'}")
            if not res["verified"]:
                raise SystemExit(2)
        elif a.cmd == "rm":
            kind = await sess.is_dir(a.remote_path)
            if kind == 0:
                raise SystemExit(f"{a.remote_path!r} not found on watch")
            rc = await sess.remove(a.remote_path)
            why = "ok" if rc == 0 else "failed: no such file, directory not empty, or file is open"
            print(f"# remove({a.remote_path!r}) -> {rc} ({why})")
            if rc != 0:
                raise SystemExit(2)
        elif a.cmd == "install":
            import os
            with open(a.archive, "rb") as f:
                data = f.read()
            res = await sess.install_app(data, os.path.basename(a.archive), launch=a.launch,
                                         keep_staged=a.keep_staged, progress=_progress)
            print(file=sys.stderr)
            print(json.dumps(res, indent=2, ensure_ascii=False))
            print(f"# user_app_install -> {res['code']} ({res['meaning']})")
            if not res["ok"]:
                raise SystemExit(2)
        elif a.cmd == "uninstall":
            code = await sess.app_uninstall(a.name)
            print(f"# user_app_uninstall({a.name!r}) -> {code} ({install_code_text(code)})")
            print(json.dumps(await sess.installed_apps(), indent=2, ensure_ascii=False))
            if code != 0:
                raise SystemExit(2)
        elif a.cmd == "launch":
            rc = await sess.app_launch(a.name)
            print(f"# app_launch({a.name!r}) -> {rc} ({'success' if rc == 1 else 'failed'}; 1 = success)")
            if rc != 1:
                raise SystemExit(2)
        elif a.cmd == "dial-install":
            with open(a.dial_file, "rb") as f:
                data = f.read()
            print(f"# dial-install id={a.dial_id!r} alias={a.alias!r} ({a.dial_id_source})", file=sys.stderr)
            res = await sess.install_dial(data, a.dial_id, a.alias, keep_staged=a.keep_staged, progress=_progress)
            print(file=sys.stderr)
            print(json.dumps(res, indent=2, ensure_ascii=False))
            print(f"# svc_dial_install({res['staged']!r}, {a.alias!r}) -> {res['code']} ({res['meaning']})")
            if not res["ok"]:
                raise SystemExit(2)
            if a.apply:
                code = await sess.dial_op("svc_dial_apply", a.dial_id)
                print(f"# svc_dial_apply({a.dial_id!r}) -> {code} ({dial_code_text('svc_dial_apply', code)})")
                print("current:", json.dumps((await sess.dial_state())["current"]))
                if code != 0:
                    raise SystemExit(2)
        elif a.cmd in DIAL_CMDS:
            func = DIAL_CMDS[a.cmd]
            code = await sess.dial_op(func, a.name)
            print(f"# {func}({a.name!r}) -> {code} ({dial_code_text(func, code)})")
            st = await sess.dial_state()
            print("all:", json.dumps(st["dials"], indent=2, ensure_ascii=False))
            print("current:", json.dumps(st["current"]))
            if code != 0:
                raise SystemExit(2)
        elif a.cmd == "send":
            # Phone -> watch app message, the same msg_recv_ubjson envelope NoiseFit uses (Session.app_message).
            # [?] Whether a homebrew app replies, and with what, is up to the app: the client waits for a watch->phone
            # message carrying the same taskId (RttMsgUtil convention). --no-reply sends taskId -1 (fire-and-forget).
            r = await sess.app_message(a.name, a.intent, a.send_data, want_reply=not a.no_reply,
                                       timeout=a.timeout)
            print(json.dumps(r, indent=2, ensure_ascii=False) if r is not None else
                  f"# sent intent {a.intent} to {a.name!r} (no reply requested)")
        elif a.cmd == "activate":
            if a.local:
                if not a.field:
                    raise SystemExit("activate --local needs --field KEY=VALUE (the on-device gate field is in the "
                                     "compiled launcher .prc; pull /system/apps/launcher/app.prc to find it). "
                                     "See docs/activation-flow.md.")
                fields = {}
                for kv in a.field:
                    k, _, v = kv.partition("=")
                    fields[k] = int(v) if v.lstrip("-").isdigit() else v
                print(f"# before: activation_time = {await sess.activation_time()!r}")
                r = await sess.set_fields(a.store, fields, pool=a.pool)
                print(f"# wrote {a.store} {fields}; reply = {r!r}")
                print(f"# after:  activation_time = {await sess.activation_time()!r}")
            else:
                uuid = a.name or DEFAULT_LOCAL_UUID
                res = await sess.activate(uuid, camera_display=not a.no_camera_display)
                print(json.dumps(res, indent=2, ensure_ascii=False,
                                 default=lambda b: b.hex() if isinstance(b, (bytes, bytearray)) else str(b)))
        elif a.cmd == "ls":
            print(pretty(await sess.exec_svc("lsdir_svc", (a.path + "\0").encode(), timeout=5)))
        elif a.cmd == "caps":
            for name, inp in PROBES:
                try:
                    r = await sess.exec_svc(name, inp, timeout=3, retry=0)
                    print(f"[present] {name}: {len(r)} bytes  {pretty(r)[:200]}")
                except UrpcError as e:
                    print(f"[absent?] {name}: {e}")
            for k in ("udbd.ver", "udbd.mtu", "udbd.zlib.decompress"):
                print(f"[dev_info] {k} = {info.get(k)!r}")
            print("note: uRPC has no service-enumeration call in the shipped SDK; this is a probe list.")
        elif a.cmd == "call":
            data = a.data or ""
            inp = bytes.fromhex(data[4:]) if data.startswith("hex:") else data.encode()
            print(pretty(await sess.exec_svc(a.name, inp, timeout=a.timeout)))
        elif a.cmd == "timesync":
            tz = -time.altzone if time.daylight and time.localtime().tm_isdst else -time.timezone
            body = {"timestamp": int(time.time()), "timezone": tz // 3600, "minute_offset": (tz % 3600) // 60}
            print(pretty(await sess.exec_svc("time_sync_svc", json.dumps(body).encode(), timeout=3)))
        if sess.unsolicited:
            print(f"# {len(sess.unsolicited)} watch-initiated requests seen (answered 'not found')",
                  file=sys.stderr)
    finally:
        await link.disconnect()


# --------------------------------------------------------------------------------------------------------------------
# Offline self-test
# --------------------------------------------------------------------------------------------------------------------
UBJ_ENV_HEX = ("7b550466726f6d53550570686f6e655502746f5355086c61756e636865725504626f64797b55037461675355076d65737361"
               "67655507636f6e74656e747b55036170705355086c61756e636865725505746f74616c550755036d73675b24552355077b22"
               "61223a317d5505696e6465785507550974696d657374616d704c0000018bcfe568007d7d7d")


async def _loopback() -> dict:
    """Fake watch: parses our frames, answers like the watch daemon would (per the phone-side Python's
    expectations), and for an app message to 'launcher' calls back the phone's msg_send_ubjson service."""
    loop = asyncio.get_event_loop()
    wparser, wfid, wpkt = FrameParser(), FrameIdGen(), [100]
    wstate = {"activation_time": "None", "cameraDisplay": 0}
    wfile = bytes(range(37)) * 3                          # 111-byte fake /system/apps/launcher/app.prc
    # tiny in-memory dfs: path -> bytearray, set of dirs (no trailing slash), fd -> path
    wfs = {"/system/apps/launcher/app.prc": bytearray(wfile)}
    wdirs = {"/", "/system", "/system/apps", "/system/apps/launcher"}
    wfds, wnext_fd = {}, [3]
    wlog = {"ffi": [], "installed": [], "launched": [], "cleanup": [], "dial_install": []}
    wdials = [{"id": "60001001", "alias": "photo", "version": "1", "group": "", "isHide": False, "isEditable": True}]
    wcur = ["60001001"]
    NEG1 = 0xFFFFFFFF                                     # -1 as the watch's U32 ret
    sess: Session

    def req_args(raw: bytes) -> list:
        """Parse an FFI *request* arg list. Unlike a reply, an EDITABLE array carries only its length header (no
        data), so record its requested length instead of swallowing the following args. The real watch's native
        parser behaves the same way; the client's parse_args is only ever used on replies (arrays with data)."""
        out, i = [], 0
        while i < len(raw):
            t = raw[i]
            w = t & 0x0F or 1
            i += 1
            if t & ARRAY:
                n = int.from_bytes(raw[i:i + 2], "little")
                i += 2
                if t & EDITABLE:
                    out.append(n)
                else:
                    out.append(bytes(raw[i:i + n]))
                    i += n
            else:
                out.append(int.from_bytes(raw[i:i + w], "little"))
                i += w
        return out

    def watch_send(payload: bytes):
        fr = mcf_frame(payload, wfid())
        for i in range(0, len(fr), 37):                  # deliver in odd-sized slices
            loop.call_soon(sess.on_bytes, fr[i:i + 37])

    def rsp(pkt, body):
        watch_send(d2d_pack(WATCH_DID, PHONE_DID, pkt["pkt_id"], RSP, False, False, body))

    async def write(b: bytes):
        for payload in wparser.feed(b):
            pkt = d2d_unpack(payload)
            if pkt["type"] == RSP:
                continue
            body = pkt["body"]
            z = body.find(0)
            name, inp = body[:z].decode(), body[z + 2:]
            if name == "ffi":
                a = req_args(inp)
                fn = a[0].decode()
                wlog["ffi"].append(fn)
                p1 = a[1].rstrip(b"\0").decode() if len(a) > 1 and isinstance(a[1], bytes) else None
                if fn == "_link_up":
                    rsp(pkt, arg(U32, 0))
                elif fn == "_dev_info":
                    val = {"udbd.mtu\0": b"4096", "udbd.ver\0": b"2.4.5", "udbd.zlib.decompress\0": b"1"}[a[1].decode()]
                    rsp(pkt, arg(U32, len(val)) + arg(U8 | ARRAY, val))
                elif fn == "is_dir":
                    rsp(pkt, arg(U32, 1 if p1 in wdirs else 2 if p1 in wfs else 0))  # 0 missing, 1 dir, 2 file
                elif fn == "open":
                    flags = a[2]
                    if p1 not in wfs and not flags & O_CREAT or p1.rsplit("/", 1)[0] not in wdirs | {""}:
                        rsp(pkt, arg(U32, NEG1))          # ENOENT -> negative fd
                    else:
                        if p1 not in wfs or flags & O_TRUNC:
                            wfs[p1] = bytearray()
                        fd = wnext_fd[0]
                        wnext_fd[0] += 1
                        wfds[fd] = p1
                        rsp(pkt, arg(U32, fd))
                elif fn == "lseek":
                    fd, off, whence = a[1], a[2], a[3]
                    rsp(pkt, arg(U32, len(wfs[wfds[fd]]) if whence == SEEK_END else off))
                elif fn == "read_by_offset":
                    fd, off, n = a[1], a[2], a[4]
                    chunk_ = bytes(wfs[wfds[fd]][off:off + min(n, 16)])  # partial reads exercise the loop
                    rsp(pkt, arg(U32, len(chunk_)) + arg(U8 | ARRAY, chunk_))
                elif fn == "write_by_offset":
                    fd, off, data, n = a[1], a[2], a[3], a[4]
                    buf = wfs[wfds[fd]]
                    take = min(n, len(data), 1500)        # partial writes exercise "advance by returned count"
                    buf[off:off + take] = data[:take]
                    rsp(pkt, arg(U32, take))
                elif fn == "exception_cleanup":
                    wlog["cleanup"].append((a[1], a[2]))
                    rsp(pkt, arg(U32, 0))
                elif fn == "close":
                    rsp(pkt, arg(U32, 0 if wfds.pop(a[1], None) else NEG1))
                elif fn == "mkdir_r":
                    d = p1.rstrip("/") or "/"
                    if d in wdirs:
                        rsp(pkt, arg(U32, NEG1))          # -1 = already exists (file.py treats it as success)
                    else:
                        wdirs.add(d)
                        rsp(pkt, arg(U32, 0))
                elif fn == "access":
                    rsp(pkt, arg(U32, 0 if p1 in wfs or p1 in wdirs else NEG1))
                elif fn == "remove":
                    busy = p1 in wfds.values()
                    rsp(pkt, arg(U32, 0 if wfs.pop(p1, None) is not None and not busy else NEG1))
                elif fn == "rename":
                    new = a[2].rstrip(b"\0").decode()
                    if p1 in wfs and new not in wfs:
                        wfs[new] = wfs.pop(p1)
                        rsp(pkt, arg(U32, 0))
                    else:
                        rsp(pkt, arg(U32, NEG1))
                elif fn == "user_app_install":
                    # fake container: b"CR\x01\x00" + app id (the real package is a CR v1 app.prc; a ZIP was rejected live, code 2).
                    blob = wfs.get(p1)
                    if blob is None:
                        code = 1                          # package not found
                    elif bytes(blob[:4]) != b"CR\x01\x00":
                        code = 2                          # package not valid
                    else:
                        app_id = bytes(blob[4:]).decode()
                        if app_id not in wlog["installed"]:
                            wlog["installed"].append(app_id)
                        if a[2]:
                            wlog["launched"].append(app_id)
                        code = 0
                    rsp(pkt, arg(U32, code))
                elif fn == "user_app_uninstall":
                    if p1 in wlog["installed"]:
                        wlog["installed"].remove(p1)
                        rsp(pkt, arg(U32, 0))
                    else:
                        rsp(pkt, arg(U32, 1))
                elif fn == "svc_dial_install":
                    alias = a[2].rstrip(b"\0").decode() if len(a) > 2 and isinstance(a[2], bytes) else ""
                    wlog["dial_install"].append((p1, alias))
                    did = p1.rsplit("/", 1)[-1][:-len(".dial")] if p1.endswith(".dial") else ""
                    if p1 not in wfs:
                        code = 2                          # bad resource path
                    elif not did:
                        code = 1                          # bad id
                    elif not alias:
                        code = 6                          # bad alias
                    else:
                        wdials[:] = [d for d in wdials if d["id"] != did]
                        wdials.append({"id": did, "alias": alias, "version": "1", "group": "", "isHide": False,
                                       "isEditable": False})
                        code = 0
                    rsp(pkt, arg(U32, code))
                elif fn in ("svc_dial_uninstall", "svc_dial_apply", "svc_dial_hide", "svc_dial_unhide"):
                    d = next((x for x in wdials if x["id"] == p1), None)
                    if d is None:
                        code = 1                          # bad id
                    elif fn == "svc_dial_uninstall":
                        wdials.remove(d)
                        if wcur[0] == p1:
                            wcur[0] = wdials[0]["id"] if wdials else ""
                        code = 0
                    elif fn == "svc_dial_apply":
                        code = 3 if d["isHide"] else 0    # 3 = hidden, not allowed to apply
                        if not code:
                            wcur[0] = p1
                    else:
                        d["isHide"] = fn == "svc_dial_hide"
                        code = 0
                    rsp(pkt, arg(U32, code))
                elif fn == "app_launch":
                    ok_ = p1 in wlog["installed"]
                    if ok_:
                        wlog["launched"].append(p1)
                    rsp(pkt, arg(U32, 1 if ok_ else 0))   # 1 = success
                else:
                    rsp(pkt, b"")
            elif name == "_link_up2":
                rsp(pkt, b"ok")
            elif name == "device_info":
                rsp(pkt, json.dumps({"model": "fake", "activation_time": wstate["activation_time"]}).encode())
            elif name == "svc_dial_info":
                rsp(pkt, json.dumps(wdials).encode())
            elif name == "svc_dial_get_current":
                rsp(pkt, wcur[0].encode())
            elif name == "svc_user_app_installed_info":
                rsp(pkt, json.dumps([{"id": i} for i in wlog["installed"]]).encode())   # real keys [?]
            elif name == "svc_systemstorage_set":
                wstate.update(json.loads(inp.rstrip(b"\0").decode()).get("values", {}))
                rsp(pkt, b"ok")
            elif name == "msg_recv_ubjson":
                env = ubjson_loadb(inp)
                wlog.setdefault("msg_in", []).append((env["to"], env["body"]["content"]["msg"]))
                msg = json.loads(env["body"]["content"]["msg"])
                rsp(pkt, ubjson_dumpb(APP_SEND_MSG_SUCCESS))
                if msg["taskId"] == -1:
                    continue                               # fire-and-forget: no reply
                if env["to"] not in (APP_LAUNCHER, APP_SETTINGS):
                    data = {"echo": msg["data"]}           # fake homebrew app: echo the data back
                elif msg["intent"] == INTENT_ACCOUNT_SET_ID:
                    wstate["activation_time"] = "2026-01-02T03:04:05"     # watch flips the gate on ACCOUNT_SET_ID
                    data = {"state": 0}
                else:
                    data = {"battery": 87, "chargeState": 1}
                reply = {"intent": msg["intent"], "data": data, "taskId": msg["taskId"]}
                m = ubjson_dumpb(json.dumps(reply))
                back = {"from": env["to"], "to": "phone", "body": {"tag": "message", "content": {
                    "app": "local.control", "total": len(m), "msg": m, "index": len(m), "timestamp": 1}}}
                wpkt[0] += 1
                watch_send(d2d_pack(WATCH_DID, PHONE_DID, wpkt[0], REQ, False, True,
                                    urpc_req("msg_send_ubjson", ubjson_dumpb(back))))
            else:
                rsp(pkt, b"")

    sess = Session(write, SPP_NTU - 5, False, SPP_NTU)
    info = await sess.link_up()
    di = json.loads(await sess.exec_svc("device_info", timeout=1))       # before activate: activation_time "None"
    bat = await sess.app_message(APP_LAUNCHER, INTENT_SETTING_BATTERY, {}, timeout=2)
    act = await sess.activate("TEST-UUID", timeout=2)
    pulled, psize = await sess.read_file("/system/apps/launcher/app.prc", timeout=2)
    # write path: a 9000-byte file spans 3 block chunks (block 4096-58) and partial (1500-byte) watch writes; the
    # parent /download/sub/ does not exist yet, and an older copy of the target is replaced.
    blob = bytes((i * 7) & 0xFF for i in range(9000))
    wfs["/download/sub/old.bin"] = bytearray(b"stale")
    wdirs.update({"/download", "/download/sub"})
    pushed = await sess.write_file("/download/sub/old.bin", blob, timeout=2)
    pushed2 = await sess.write_file("/user/x/y.txt", b"hi", timeout=2)          # creates /user/, /user/x/
    st_file = await sess.stat("/download/sub/old.bin", timeout=2)
    st_dir = await sess.stat("/download", timeout=2)
    rm_rc = await sess.remove("/user/x/y.txt", timeout=2)
    st_gone = await sess.stat("/user/x/y.txt", timeout=2)
    # apps: install (push to /download + ffi + staged removal + list), bad package, launch, uninstall
    inst = await sess.install_app(b"CR\x01\x00com.claude.hello", "hello.prc", launch=True)
    bad = await sess.install_app(b"PK\x03\x04com.claude.hello", "hello.zip")   # a ZIP: rejected live with 2
    launch_ok = await sess.app_launch("com.claude.hello", timeout=2)
    launch_bad = await sess.app_launch("com.nope", timeout=2)
    un_ok = await sess.app_uninstall("com.claude.hello", timeout=2)
    un_again = await sess.app_uninstall("com.claude.hello", timeout=2)
    # send: phone -> homebrew app message (taskId 3 after battery=1, activate=2), then a fire-and-forget one
    sent = await sess.app_message("com.claude.hello", 1, {"text": "hi"}, timeout=2)
    sent_nr = await sess.app_message("com.claude.hello", 2, {}, want_reply=False, timeout=2)
    # dials: install (push /download/<id>.dial + ffi + staged removal + list), apply, hide -> apply refused (3),
    # unhide, apply, uninstall, uninstall again (1), bad id apply (1), keep-staged install
    dl = {}
    dl["inst"] = await sess.install_dial(b"FAKEDIAL" * 200, "face1", "1796501168.3428211")
    dl["staged_after"] = "/download/face1.dial" in wfs
    dl["apply"] = await sess.dial_op("svc_dial_apply", "face1")
    dl["cur1"] = await sess.dial_current()
    dl["hide"] = await sess.dial_op("svc_dial_hide", "60001001")
    dl["apply_hidden"] = await sess.dial_op("svc_dial_apply", "60001001")
    dl["unhide"] = await sess.dial_op("svc_dial_unhide", "60001001")
    dl["apply_back"] = await sess.dial_op("svc_dial_apply", "60001001")
    dl["un"] = await sess.dial_op("svc_dial_uninstall", "face1")
    dl["un_again"] = await sess.dial_op("svc_dial_uninstall", "face1")
    dl["apply_bad"] = await sess.dial_op("svc_dial_apply", "nope")
    dl["keep"] = await sess.install_dial(b"x" * 10, "face2", "a", keep_staged=True)
    dl["kept"] = "/download/face2.dial" in wfs
    dl["state"] = await sess.dial_state()
    dl["calls"] = list(wlog["dial_install"])
    return {"dl": dl, "sent": sent, "sent_nr": sent_nr, "msg_in": wlog["msg_in"][-2:], "inst": inst, "bad": bad, "launch_ok": launch_ok, "launch_bad": launch_bad, "un_ok": un_ok,
            "un_again": un_again, "download_left": sorted(p for p in wfs if p.startswith("/download/") and
                                                          not p.startswith("/download/sub/") and not p.endswith(".dial")),
            "launched": list(wlog["launched"]), "installed_after": list(wlog["installed"]),
            "fds_after_apps": dict(wfds),
            "ver": info["udbd.ver"], "block": info["block_size"], "info": di, "battery": bat,
            "act": act, "pulled": pulled, "psize": psize,"ver": info["udbd.ver"], "block": info["block_size"], "info": di, "battery": bat,
            "act": act, "pulled": pulled, "psize": psize,
            "pushed": pushed, "pushed_bytes": bytes(wfs["/download/sub/old.bin"]), "blob": blob,
            "pushed2": pushed2, "cache_left": sorted(p for p in wfs if p.endswith(".cache")),
            "st_file": st_file, "st_dir": st_dir, "rm_rc": rm_rc, "st_gone": st_gone,
            "fds_open": dict(wfds), "cleanup": wlog["cleanup"], "wlog": wlog}


def selftest() -> int:
    ok = True

    def check(name, got, want):
        nonlocal ok
        good = got == want
        ok &= good
        print(f"[{'PASS' if good else 'FAIL'}] {name}: got {got!r} want {want!r}")

    check("crc16(00..05)", hex(crc16_modbus(bytes(range(6)))), "0xa00e")
    check("crc16('123456789')", hex(crc16_modbus(b"123456789")), "0x4b37")
    check("crc16(b'')", hex(crc16_modbus(b"")), "0xffff")
    # vector produced by running the shipped mcf/link/char_dev.py (frameId 0, D2D REQ 0->1 pkt 0, body 'hello')
    fr = mcf_frame(d2d_pack(0, 1, 0, REQ, False, False, b"hello"), 0)
    check("frame(hello)", fr.hex(" "), "fc 00 12 00 00 01 00 01 00 00 68 65 6c 6c 6f ee d0 cf")
    # link-up payloads produced by running the shipped urpc.py
    lu = urpc_req("ffi", ffi_input("_link_up"))
    check("ffi _link_up body", lu.hex(" "), (b"ffi\x00\x01\x81\x08\x00_link_up").hex(" "))
    lu2 = urpc_req("_link_up2", json.dumps({"version": 66560}).encode())
    check("_link_up2 body", lu2, b'_link_up2\x00\x01{"version": 66560}')
    # parser: split across notifications, two frames glued, junk + bad CRC dropped
    p = FrameParser()
    f2 = mcf_frame(b"\x01\x01\x00\x07\x40abc", 2)
    bad = bytearray(f2)
    bad[-2] ^= 1
    got = []
    stream = b"\x00junk" + bytes(bad) + fr + f2
    for i in range(0, len(stream), 7):
        got += p.feed(stream[i:i + 7])
    check("parser payloads", [g.hex() for g in got], [fr[5:-3].hex(), f2[5:-3].hex()])
    check("parser bad_crc>0", p.bad_crc > 0, True)
    pk = d2d_unpack(got[1])
    check("d2d unpack RSP", (pk["src"], pk["dst"], pk["pkt_id"], pk["type"], pk["body"]), (1, 0, 7, RSP, b"abc"))
    check("parse_args ret+buf", parse_args(arg(U32, 3) + arg(U8 | ARRAY, b"2.6")), [3, b"2.6"])
    check("chunk(ntu=23->18)", [len(c) for c in chunk(bytes(40), 18)], [18, 18, 4])

    print("\nLink-up sequence (phone -> watch), each as a full MCF frame, frameId from 1, pktId from 0:")
    fid = FrameIdGen()
    for pid, (name, inp) in enumerate(linkup_requests()):
        frame = mcf_frame(d2d_pack(PHONE_DID, WATCH_DID, pid, REQ, False, True, urpc_req(name, inp)), fid())
        label = name if name != "ffi" else "ffi " + inp[3:3 + inp[1]].decode()
        print(f"  [{pid}] {label}  ({len(frame)} bytes)")
        print(hexdump(frame))
    # UBJSON vectors (produced with the py-ubjson vendored in NoiseFit assets/python/ubjson)
    env = app_msg_envelope("launcher", b'{"a":1}', 1700000000000)
    check("ubjson envelope", ubjson_dumpb(env).hex(), UBJ_ENV_HEX)
    check("ubjson roundtrip", ubjson_loadb(ubjson_dumpb(env)), env)
    check("ubjson 205", ubjson_dumpb(205), b"U\xcd")

    # FFI request framing for the file-read (pull) path: an EDITABLE array sends its length header only.
    check("editable array header-only", arg(U8 | ARRAY | EDITABLE, [0] * 4).hex(" "), "c1 04 00")
    rbo = ffi_input("read_by_offset", arg(U32, 3), arg(U32, 0), arg(U8 | ARRAY | EDITABLE, [0] * 4), arg(U32, 4))
    check("read_by_offset ffi body", rbo.hex(" "),
          "81 0e 00 " + b"read_by_offset".hex(" ") + " 04 03 00 00 00 04 00 00 00 00 c1 04 00 04 04 00 00 00")
    check("open ffi body", ffi_input("open", arg_str("/a\0"), arg(U32, 0)).hex(" "),
          "81 04 00 " + b"open".hex(" ") + " 81 03 00 " + b"/a\0".hex(" ") + " 04 00 00 00 00")

    # FFI request framing for the file-write (push / rm) path (urpc/services/file.py data_write, fs_mkdir, ...).
    check("open flags RDWR|CREAT|TRUNC", O_RDWR | O_CREAT | O_TRUNC, 0x242)
    check("open(write) ffi body", ffi_input("open", arg_str("/d/a.cache", nul=True),
                                            arg(U32, O_RDWR | O_CREAT | O_TRUNC)).hex(" "),
          "81 04 00 " + b"open".hex(" ") + " 81 0b 00 " + b"/d/a.cache\0".hex(" ") + " 04 42 02 00 00")
    wbo = ffi_input("write_by_offset", arg(U32, 3), arg(U32, 0), arg(U8 | ARRAY, b"hi"), arg(U32, 2))
    check("write_by_offset ffi body", wbo.hex(" "),
          "81 0f 00 " + b"write_by_offset".hex(" ") + " 04 03 00 00 00 04 00 00 00 00 81 02 00 68 69 04 02 00 00 00")
    # full MCF frame of one push chunk: fd 3, offset 0, data "hi"; frameId 9, pktId 7, REQ need_rsp (info 0x10)
    check("push write frame", mcf_frame(d2d_pack(PHONE_DID, WATCH_DID, 7, REQ, False, True, urpc_req("ffi", wbo)),
                                        9).hex(" "),
          "fc 00 38 09 00 01 00 01 07 10 66 66 69 00 01 81 0f 00 77 72 69 74 65 5f 62 79 5f 6f 66 66 73 65 74 04 03 "
          "00 00 00 04 00 00 00 00 81 02 00 68 69 04 02 00 00 00 26 4b cf")
    check("mkdir_r ffi body", ffi_input("mkdir_r", arg_str("/download/", nul=True), arg(U32, 0)).hex(" "),
          "81 07 00 " + b"mkdir_r".hex(" ") + " 81 0b 00 " + b"/download/\0".hex(" ") + " 04 00 00 00 00")
    check("access ffi body", ffi_input("access", arg_str("/a", nul=True)).hex(" "),
          "81 06 00 " + b"access".hex(" ") + " 81 03 00 2f 61 00")
    check("remove ffi body", ffi_input("remove", arg_str("/a", nul=True)).hex(" "),
          "81 06 00 " + b"remove".hex(" ") + " 81 03 00 2f 61 00")
    check("rename ffi body", ffi_input("rename", arg_str("/a.cache", nul=True), arg_str("/a", nul=True)).hex(" "),
          "81 06 00 " + b"rename".hex(" ") + " 81 09 00 " + b"/a.cache\0".hex(" ") + " 81 03 00 2f 61 00")
    check("exception_cleanup ffi body", ffi_input("exception_cleanup", arg(U32, 3), arg(U32, 1)).hex(" "),
          "81 11 00 " + b"exception_cleanup".hex(" ") + " 04 03 00 00 00 04 01 00 00 00")
    # user-app ffi framing (wearable/user_app.py)
    uai = ffi_input("user_app_install", arg_str("/download/hello.zip", nul=True), arg(U32, 1))
    check("user_app_install ffi body", uai.hex(" "),
          "81 10 00 " + b"user_app_install".hex(" ") + " 81 14 00 " + b"/download/hello.zip\0".hex(" ") +
          " 04 01 00 00 00")
    # full MCF frame: path /download/hello.zip, launch 1; frameId 10, pktId 8, REQ need_rsp
    check("user_app_install frame", mcf_frame(d2d_pack(PHONE_DID, WATCH_DID, 8, REQ, False, True,
                                                       urpc_req("ffi", uai)), 10).hex(" "),
          "fc 00 41 0a 00 01 00 01 08 10 66 66 69 00 01 81 10 00 75 73 65 72 5f 61 70 70 5f 69 6e 73 74 61 6c 6c "
          "81 14 00 2f 64 6f 77 6e 6c 6f 61 64 2f 68 65 6c 6c 6f 2e 7a 69 70 00 04 01 00 00 00 ac 1c cf")
    check("user_app_uninstall ffi body", ffi_input("user_app_uninstall", arg_str("com.claude.hello", nul=True)).hex(" "),
          "81 12 00 " + b"user_app_uninstall".hex(" ") + " 81 11 00 " + b"com.claude.hello\0".hex(" "))
    check("app_launch ffi body", ffi_input("app_launch", arg_str("com.claude.hello", nul=True)).hex(" "),
          "81 0a 00 " + b"app_launch".hex(" ") + " 81 11 00 " + b"com.claude.hello\0".hex(" "))
    check("install code text 7", install_code_text(7), "package extract json failed")
    check("s32(0xffffffff)", s32(0xFFFFFFFF), -1)
    check("protected /system/apps/x", (is_protected("/system/apps/x"), is_protected("/"),
                                       is_protected("/systemx/a"), is_protected("/download/a.zip")),
          (True, True, False, False))

    # End-to-end loopback against a fake watch: link-up, device_info, battery, activate (20700 + cameraDisplay),
    # a multi-chunk file read (pull), then the write side (push with mkdir/replace, stat, rm).
    got_e2e = asyncio.run(_loopback())
    check("loopback link-up ver", got_e2e["ver"], "2.4.5")
    check("loopback block_size", got_e2e["block"], 4096)
    check("loopback device_info", got_e2e["info"], {"model": "fake", "activation_time": "None"})
    check("loopback battery", got_e2e["battery"], {"intent": 20300, "data": {"battery": 87, "chargeState": 1},
                                                   "taskId": 1})
    check("loopback activate before", got_e2e["act"]["activation_time_before"], "None")
    check("loopback activate after", got_e2e["act"]["activation_time_after"], "2026-01-02T03:04:05")
    check("loopback activate reply.data", got_e2e["act"]["account_set_id_reply"]["data"], {"state": 0})
    check("loopback activate cameraDisplay", got_e2e["act"]["cameraDisplay_set"], "ok")
    check("loopback pull bytes", got_e2e["pulled"], bytes(range(37)) * 3)
    check("loopback pull size", got_e2e["psize"], 111)
    pu = got_e2e["pushed"]
    check("loopback push bytes", got_e2e["pushed_bytes"] == got_e2e["blob"], True)
    check("loopback push verified", (pu["remote_size"], pu["verified"]), (9000, True))
    check("loopback push replaced old", pu.get("removed_old"), 0)
    check("loopback push mkdir (parents existed)", pu["mkdir"], [])
    check("loopback push2 mkdir", got_e2e["pushed2"]["mkdir"], ["/user/", "/user/x/"])
    check("loopback push exception_cleanup(fd 4, 1)", got_e2e["cleanup"][:1], [(4, 1)])  # fd 3 went to the pull
    check("loopback no .cache left / no fd leak", (got_e2e["cache_left"], got_e2e["fds_open"]), ([], {}))
    check("loopback stat file", got_e2e["st_file"], {"path": "/download/sub/old.bin", "kind": "file", "size": 9000})
    check("loopback stat dir", got_e2e["st_dir"], {"path": "/download", "kind": "dir"})
    check("loopback rm", (got_e2e["rm_rc"], got_e2e["st_gone"]["kind"]), (0, "missing"))
    inst = got_e2e["inst"]
    check("loopback install code", (inst["code"], inst["meaning"], inst["ok"]), (0, "success", True))
    check("loopback install staged+verified", (inst["staged"], inst["push"]["verified"]),
          ("/download/hello.prc", True))
    check("loopback install list", inst["installed"], [{"id": "com.claude.hello"}])
    check("loopback install bad package", (got_e2e["bad"]["code"], got_e2e["bad"]["meaning"]),
          (2, "package not valid"))
    check("loopback staged archives removed", got_e2e["download_left"], [])
    check("loopback launch (1=ok, 0=fail)", (got_e2e["launch_ok"], got_e2e["launch_bad"]), (1, 0))
    check("loopback launched (install --launch, then launch)", got_e2e["launched"],
          ["com.claude.hello", "com.claude.hello"])
    check("loopback uninstall (0, then 1 not found)", (got_e2e["un_ok"], got_e2e["un_again"]), (0, 1))
    check("loopback apps: no fd leak", (got_e2e["installed_after"], got_e2e["fds_after_apps"]), ([], {}))
    check("loopback send text on the wire", got_e2e["msg_in"],
          [("com.claude.hello", b'{"intent": 1, "data": {"text": "hi"}, "taskId": 3}'),
           ("com.claude.hello", b'{"intent": 2, "data": {}, "taskId": -1}')])
    check("loopback send reply", got_e2e["sent"], {"intent": 1, "data": {"echo": {"text": "hi"}}, "taskId": 3})
    check("loopback send --no-reply", got_e2e["sent_nr"], None)
    dl = got_e2e["dl"]
    di_ = dl["inst"]
    check("loopback dial-install code", (di_["code"], di_["meaning"], di_["ok"]), (0, "success", True))
    check("loopback dial-install staged/verified/removed", (di_["staged"], di_["push"]["verified"],
                                                            di_["staged_removed"], dl["staged_after"]),
          ("/download/face1.dial", True, True, False))
    check("loopback dial-install ffi args (path, alias)", dl["calls"][0], ("/download/face1.dial", "1796501168.3428211"))
    check("loopback dial-install list", [d["id"] for d in di_["dials"]], ["60001001", "face1"])
    check("loopback dial apply + current", (dl["apply"], dl["cur1"]), (0, "face1"))
    check("loopback dial hide -> apply refused 3 -> unhide -> apply",
          (dl["hide"], dl["apply_hidden"], dl["unhide"], dl["apply_back"]), (0, 3, 0, 0))
    check("loopback dial uninstall (0, then 1 bad id), apply bad id", (dl["un"], dl["un_again"], dl["apply_bad"]),
          (0, 1, 1))
    check("loopback dial --keep-staged", (dl["keep"]["code"], "staged_removed" in dl["keep"], dl["kept"]),
          (0, False, True))
    check("loopback dial final state", ([d["id"] for d in dl["state"]["dials"]], dl["state"]["current"]),
          (["60001001", "face2"], "60001001"))
    check("svc_dial_install ffi body", ffi_input("svc_dial_install", arg_str("/download/f.dial", nul=True),
                                                 arg_str("1.5", nul=True)).hex(" "),
          "81 10 00 " + b"svc_dial_install".hex(" ") + " 81 11 00 " + b"/download/f.dial\0".hex(" ") +
          " 81 04 00 " + b"1.5\0".hex(" "))
    check("dial code text", (dial_code_text("svc_dial_install", 3), dial_code_text("svc_dial_apply", 3),
                             dial_code_text("svc_dial_uninstall", 2)),
          ("number of installed dial faces reached the upper limit", "dial is hidden, not allowed to apply",
           "installed-dials info wrong"))
    try:
        import importlib.util
        import os
        spec = importlib.util.spec_from_file_location(
            "_prc_tool_selftest", os.path.join(os.path.dirname(os.path.abspath(__file__)), "prc_tool.py"))
        prc = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(prc)
        cont = prc.build_prc({"app.json": b'{"id": "com.claude.face", "name": "x"}', "app.js": b"JRRY"})
        check("dial id from CR app.json", (dial_id_from_container(cont), dial_id_from_container(b"PK\x03\x04")),
              ("com.claude.face", None))
    except Exception as e:                                   # prc_tool missing/changed: report, do not crash
        check("dial id from CR app.json", f"<{e}>", "com.claude.face")

    # send envelope to a homebrew app, byte-exact (same encoder the launcher vector above was checked against)
    check("send envelope ubjson", ubjson_dumpb(app_msg_envelope("com.claude.hello", b'{"a":1}', 1700000000000)).hex(),
          "7b550466726f6d53550570686f6e655502746f535510" + b"com.claude.hello".hex() + "5504626f64797b5503746167535507"
          "6d6573736167655507636f6e74656e747b5503617070535510" + b"com.claude.hello".hex() +
          "5505746f74616c550755036d73675b24552355077b2261223a317d5505696e6465785507550974696d657374616d704c0000018b"
          "cfe568007d7d7d")

    print("\nselftest", "OK" if ok else "FAILED")
    return 0 if ok else 1


def _check_remote(ap, remote, what: str):
    if not remote or not remote.startswith("/"):
        ap.error(f"{what} must be an absolute watch path starting with '/' (got {remote!r})")
    if "\0" in remote or remote.endswith("/"):
        ap.error(f"{what} must name a file, not a directory (got {remote!r})")
    if is_protected(remote):
        ap.error(f"{what} {remote!r} is under a protected prefix {PROTECTED_PREFIXES}: the client never writes or "
                 f"deletes factory firmware/apps")


def validate_write_args(ap, a):
    """Check every write-side command's arguments before any transport is opened."""
    import os
    if a.cmd != "install" and a.launch:
        ap.error("--launch only applies to install")
    if a.cmd not in ("install", "dial-install") and a.keep_staged:
        ap.error("--keep-staged only applies to install / dial-install")
    if a.cmd != "dial-install" and (a.alias is not None or a.dial_id is not None or a.apply):
        ap.error("--alias / --id / --apply only apply to dial-install")
    if a.cmd == "stat":
        if len(a.rest) < 2 or not a.rest[1].startswith("/"):
            ap.error("stat REMOTE required (absolute watch path)")
    elif a.cmd == "push":
        if len(a.rest) < 3:
            ap.error("push LOCAL REMOTE required (e.g. push app.zip /download/app.zip)")
        a.local_path, a.remote_path = a.rest[1], a.rest[2]
        if not os.path.isfile(a.local_path):
            ap.error(f"push: local file {a.local_path!r} not found")
        _check_remote(ap, a.remote_path, "push REMOTE")
    elif a.cmd == "rm":
        if len(a.rest) < 2:
            ap.error("rm REMOTE required")
        a.remote_path = a.rest[1]
        _check_remote(ap, a.remote_path, "rm REMOTE")
    elif a.cmd == "install":
        if len(a.rest) < 2:
            ap.error("install ARCHIVE [--launch] required (e.g. install samples/hello_js/out/com.claude.hellojs.prc --launch)")
        a.archive = a.rest[1]
        if not os.path.isfile(a.archive):
            ap.error(f"install: archive {a.archive!r} not found")
        base = os.path.basename(a.archive)
        if not base or any(not (c.isalnum() or c in "._-") for c in base):
            ap.error(f"install: archive name {base!r} must be [A-Za-z0-9._-] only (it becomes /download/<name>)")
        with open(a.archive, "rb") as f:
            head = f.read(4)
        if head != b"CR\x01\x00":
            print(f"# warning: {base} does not start with 'CR' 01 00 (not a CR .prc package). The watch rejected a ZIP "
                  f"live with code 2; build with scripts/app_build.py (docs/app-package.md). Continuing.", file=sys.stderr)
    elif a.cmd == "dial-install":
        if len(a.rest) < 2:
            ap.error("dial-install FILE.dial [--id ID] [--alias ALIAS] [--apply] [--keep-staged] required")
        a.dial_file = a.rest[1]
        if not os.path.isfile(a.dial_file):
            ap.error(f"dial-install: file {a.dial_file!r} not found")
        if a.dial_id is not None:
            a.dial_id_source = "--id"
        else:
            with open(a.dial_file, "rb") as f:
                a.dial_id = dial_id_from_container(f.read())
            a.dial_id_source = "app.json id in the container"
            if not a.dial_id:
                a.dial_id = os.path.splitext(os.path.basename(a.dial_file))[0]
                a.dial_id_source = "file stem"
        if not a.dial_id or any(not (c.isalnum() or c in "._-") for c in a.dial_id):
            ap.error(f"dial-install: id {a.dial_id!r} must be [A-Za-z0-9._-] only (it becomes /download/<id>.dial)")
        if a.alias is None:
            a.alias = str(time.time())
        if not a.alias or "\0" in a.alias:
            ap.error("dial-install: --alias must be a non-empty string without NUL")
    elif a.cmd in DIAL_CMDS:
        if not a.name or "\0" in a.name:
            ap.error(f"{a.cmd} ID required (see `dials` for the ids)")
    elif a.cmd in ("uninstall", "launch"):
        if not a.name or "\0" in a.name:
            ap.error(f"{a.cmd} {'APPID' if a.cmd == 'uninstall' else 'URI'} required")
        if a.cmd == "uninstall" and a.name.startswith(PROTECTED_APP_PREFIXES):
            ap.error(f"uninstall: {a.name!r} is a built-in app ({PROTECTED_APP_PREFIXES}); the client refuses it")
    elif a.cmd == "send":
        if len(a.rest) < 3:
            ap.error("send APPID INTENT [JSON|@file.json] required (e.g. send com.claude.hello 1 '{\"text\":\"hi\"}')")
        try:
            a.intent = int(a.rest[2], 0)
        except ValueError:
            ap.error(f"send: INTENT must be an integer (got {a.rest[2]!r})")
        raw = a.rest[3] if len(a.rest) > 3 else "{}"
        try:
            if raw.startswith("@"):
                with open(raw[1:], encoding="utf-8") as f:
                    raw = f.read()
            a.send_data = json.loads(raw)
        except (OSError, ValueError) as e:
            ap.error(f"send: JSON data invalid ({e})")
        if not isinstance(a.send_data, dict):
            ap.error("send: JSON data must be an object ({...}); NoiseFit's message 'data' is always a dict")
    if a.cmd != "send" and a.no_reply:
        ap.error("--no-reply only applies to send")


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("cmd", choices=["selftest", "scan", "gatt", "linkup", "info", "version", "dials", "apps", "ls",
                                    "caps", "call", "timesync", "env", "battery", "listen", "steps",
                                    "account", "pull", "activate", "stat", "push", "rm", "install", "uninstall",
                                    "launch", "send", "dial-install", *DIAL_CMDS])
    ap.add_argument("addr", nargs="?", help="BT MAC (with --rfcomm or --ble); omit with --serial")
    ap.add_argument("rest", nargs="*", help="ls: PATH; call: NAME [JSON|hex:..]")
    ap.add_argument("--service", help="vendor service UUID (16-bit like 0800 or full)")
    ap.add_argument("--rx", help="phone->watch write characteristic")
    ap.add_argument("--tx", help="watch->phone notify characteristic")
    ap.add_argument("--ntu", type=int, help="override ntu (default ATT MTU-3)")
    ap.add_argument("--chunk", type=int, help="override raw write slice size (default ntu-5)")
    ap.add_argument("--write-with-response", action="store_true")
    ap.add_argument("--serial", metavar="PORT", help="Classic SPP via OS COM port (Windows default path), e.g. COM5")
    ap.add_argument("--rfcomm", type=int, metavar="CH", help="Classic SPP via stdlib RFCOMM socket, channel CH "
                                                             "(Linux: sdptool browse ADDR | grep -A3 'Serial Port')")
    ap.add_argument("--ble", action="store_true", help="BLE GATT transport (not what NoiseFit uses for this watch)")
    ap.add_argument("--seconds", type=float, default=30.0, help="listen duration")
    ap.add_argument("--timeout", type=float, default=10.0)
    ap.add_argument("--i-understand", action="store_true", help="allow commands that change watch state")
    ap.add_argument("--local", action="store_true", help="activate: write the on-device gate field directly "
                                                         "(--field), no account/cloud app message")
    ap.add_argument("--field", action="append", metavar="KEY=VALUE", help="activate --local: field(s) to write")
    ap.add_argument("--store", choices=["systemstorage", "settings", "dcm"], default="settings",
                    help="activate --local: which setter (default settings)")
    ap.add_argument("--pool", default="health", help="activate --local --store dcm: DCM pool (default health)")
    ap.add_argument("--no-camera-display", action="store_true",
                    help="activate: skip the trailing SystemStorage {cameraDisplay:1} write")
    ap.add_argument("--launch", action="store_true", help="install: launch the app after installing (U32 launch=1)")
    ap.add_argument("--keep-staged", action="store_true",
                    help="install / dial-install: leave the staged file in /download on the watch "
                         "(NoiseFit always removes it)")
    ap.add_argument("--alias", help="dial-install: alias string (default str(time.time()), as the vendor app does)")
    ap.add_argument("--id", dest="dial_id", help="dial-install: dial id (default app.json id in the container, else "
                                                 "the file stem); staged as /download/<id>.dial")
    ap.add_argument("--apply", action="store_true", help="dial-install: svc_dial_apply(id) after a successful install")
    ap.add_argument("--no-reply", action="store_true", help="send: fire-and-forget (taskId -1), do not wait")
    ap.add_argument("-v", "--verbose", action="store_true", help="hexdump every chunk")
    a = ap.parse_args(argv)
    if a.cmd == "selftest":
        return selftest()
    if a.serial and a.addr:          # with --serial there is no address: shift positionals
        a.rest = [a.addr] + a.rest
        a.addr = None
    if not a.addr and not a.serial and a.cmd != "scan":
        ap.error("address required (or --serial PORT)")
    a.rest = [None] + a.rest         # rest[0] reserved; args start at rest[1]
    a.path = a.rest[1] if len(a.rest) > 1 else "/"
    a.name = a.rest[1] if len(a.rest) > 1 else None
    a.data = a.rest[2] if len(a.rest) > 2 else None
    if a.cmd == "account" and not a.name:
        ap.error("account UUID required")
    if a.cmd == "call" and not a.name:
        ap.error("call NAME required")
    if a.cmd == "pull" and len(a.rest) < 2:
        ap.error("pull REMOTE [LOCAL] required (e.g. pull /system/apps/com.realthread.Calculator/app.prc)")
    if a.cmd == "activate" and a.local and not a.field:
        ap.error("activate --local needs --field KEY=VALUE (see docs/activation-flow.md)")
    validate_write_args(ap, a)
    asyncio.run(run(a))
    return 0


if __name__ == "__main__":
    sys.exit(main())
