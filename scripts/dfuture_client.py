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

Transports: BLE GATT via bleak (service/rx/tx overridable, auto-detected), or Classic SPP/RFCOMM via the
stdlib socket (UUID 00001101 is SPP; see doc for which one this unit really uses).

Commands (read-only unless --i-understand):
    selftest                       offline: CRC vectors, frame/link-up hexdumps, parser round-trip
    scan                           list nearby BLE devices
    gatt   ADDR                    enumerate services and show which vendor chars auto-detect picks
    linkup ADDR                    connect, subscribe, link-up, print udbd.ver/mtu/zlib
    info   ADDR                    device_info (JSON)
    version ADDR                   svc_ota_get_version
    dials  ADDR                    svc_dial_info + svc_dial_get_current
    apps   ADDR                    svc_user_app_installed_info
    ls     ADDR PATH               lsdir_svc
    caps   ADDR                    probe a list of known uRPC service names (read-only probes only)
    call   ADDR NAME [JSON|hex:..] raw uRPC call -- requires --i-understand
    timesync ADDR                  time_sync_svc with this PC's clock -- requires --i-understand

stdlib only, plus bleak for BLE (pip install bleak). Windows-friendly (no uvloop, no signals).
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
    def __init__(self, write, chunk_size: int, verbose: bool = False):
        self._write = write          # async callable(bytes)
        self.chunk_size = chunk_size
        self.verbose = verbose
        self.fid = FrameIdGen()
        self.pkt_id = 0
        self.parser = FrameParser()
        self.waiters: dict[int, asyncio.Future] = {}
        self.unsolicited: list[dict] = []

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
            # REQ / BCAST from the watch (e.g. watch->phone services). We serve nothing: reply empty RSP
            # ("service not found") when a response is demanded, ACK when an ack is demanded.
            self.unsolicited.append(pkt)
            name = pkt["body"].split(b"\0", 1)[0].decode("utf-8", "replace")
            self.log(f"   watch REQ {name!r} need_ack={pkt['need_ack']} need_rsp={pkt['need_rsp']}")
            loop = asyncio.get_event_loop()
            if pkt["need_ack"]:
                loop.create_task(self._send_payload(d2d_pack(PHONE_DID, pkt["src"], pkt["pkt_id"], ACK,
                                                             False, False, b"")))
            if pkt["need_rsp"]:
                loop.create_task(self._send_payload(d2d_pack(PHONE_DID, pkt["src"], pkt["pkt_id"], RSP,
                                                             False, False, b"")))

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

    async def ffi(self, func: str, *args: bytes, timeout: float = 3.0) -> list:
        body = await self.exec_svc("ffi", ffi_input(func, *args), timeout=timeout)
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
        return info

    async def ping(self) -> list:
        return await self.ffi("_ping", arg(U8, 0xFF), timeout=2)


# --------------------------------------------------------------------------------------------------------------------
# Transports
# --------------------------------------------------------------------------------------------------------------------
# Candidate (service, rx=phone->watch write, tx=watch->phone notify) triples, most likely first.
#  1. Live GATT dump of this unit (docs/gatt-dump.txt): service 0x0800, 0x0814 "Data rx Path" (write-no-rsp),
#     0x0813 "Data tx Path" (notify).
#  2. NoiseFit DFutureConnectHandler config: service 00001101, rx ff02, tx ff03.
def u16(x: int) -> str:
    return f"0000{x:04x}-0000-1000-8000-00805f9b34fb"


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

    sess = Session(write, size, a.verbose)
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

    size = a.chunk or 0                                   # stream: no slicing needed unless asked
    sess = Session(write, size, a.verbose)

    async def reader():
        while True:
            d = await loop.sock_recv(link.s, 4096)
            if not d:
                break
            sess.on_bytes(d)

    loop.create_task(reader())
    print(f"# {addr} RFCOMM channel {a.rfcomm}", file=sys.stderr)
    return link, sess


async def open_session(a):
    if a.rfcomm:
        return await rfcomm_session(a.addr, a)
    return await ble_session(a.addr, a)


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

    gated = {"call", "timesync"}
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
    print("\nselftest", "OK" if ok else "FAILED")
    return 0 if ok else 1


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("cmd", choices=["selftest", "scan", "gatt", "linkup", "info", "version", "dials", "apps", "ls",
                                    "caps", "call", "timesync"])
    ap.add_argument("addr", nargs="?", help="BLE address (or BT classic MAC with --rfcomm)")
    ap.add_argument("rest", nargs="*", help="ls: PATH; call: NAME [JSON|hex:..]")
    ap.add_argument("--service", help="vendor service UUID (16-bit like 0800 or full)")
    ap.add_argument("--rx", help="phone->watch write characteristic")
    ap.add_argument("--tx", help="watch->phone notify characteristic")
    ap.add_argument("--ntu", type=int, help="override ntu (default ATT MTU-3)")
    ap.add_argument("--chunk", type=int, help="override raw write slice size (default ntu-5)")
    ap.add_argument("--write-with-response", action="store_true")
    ap.add_argument("--rfcomm", type=int, metavar="CH", help="use Classic SPP RFCOMM channel CH instead of BLE")
    ap.add_argument("--timeout", type=float, default=10.0)
    ap.add_argument("--i-understand", action="store_true", help="allow commands that change watch state")
    ap.add_argument("-v", "--verbose", action="store_true", help="hexdump every chunk")
    a = ap.parse_args(argv)
    if a.cmd == "selftest":
        return selftest()
    if not a.addr and a.cmd != "scan":
        ap.error("address required")
    a.path = a.rest[0] if a.rest else "/"
    a.name = a.rest[0] if a.rest else None
    a.data = a.rest[1] if len(a.rest) > 1 else None
    if a.cmd == "call" and not a.name:
        ap.error("call NAME required")
    asyncio.run(run(a))
    return 0


if __name__ == "__main__":
    sys.exit(main())
