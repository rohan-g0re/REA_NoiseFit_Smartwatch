"""Bleak client + frame toolkit for the Noise ColorFit Pro 6 Max (Creek SDK watch).

State after cloud session 3 (see docs/protocol.md, docs/creek.proto):
  * KNOWN (exact): the protobuf payload schema -- 361 messages / 120 enums, field numbers
    and wire types decoded from NoiseFit's protobuf-lite classes (docs/creek.proto).
    This file embeds the handful needed for read-only queries and decoding.
  * KNOWN: GATT roles. Service 0x0800: 0x0813 = notify ("Data tx Path", watch->phone),
    0x0814 = write-without-response ("Data rx Path", phone->watch). The Creek SDK picks
    chars by property; pick_chars() below never returns the notify char as rx.
  * UNKNOWN: the Creek frame header byte layout (fields cmdId, cmdType, dataLen,
    checksum, version are named in creek_head_model.dart), the checksum algorithm and
    the integer cmdId/cmdType values. They live only in Dart AOT code (libapp.so) and
    were not recovered in sessions 3 or 4 (blutter was refused by the cloud permission
    system both times; session 4's capstone pass found no standard CRC constant). So there is NO built-in
    default layout: build_frame() needs an explicit --layout taken from a capture, and
    `infer` / `decode` help derive that layout from captured frames.

Modes:
  python scripts/watch_client.py scan
  python scripts/watch_client.py listen [--addr AA:BB:CC:DD:EE:FF] [--secs 60]
  python scripts/watch_client.py info   [--addr ...]
  python scripts/watch_client.py infer  <hex> [<hex> ...] | --file frames.txt
        # guess header length / dataLen field / checksum from captured frames (offline)
  python scripts/watch_client.py decode --layout SPEC <hex> [...]       # offline
  python scripts/watch_client.py query device-info --layout SPEC --cmd-id N --cmd-type N \
        --i-understand [--addr ...]          # read-only request, layout from a capture
  python scripts/watch_client.py --unsafe send <hex> [--secs 10]

Layout SPEC (from a capture, e.g. via `infer`): comma-separated header fields in wire
order, each name:type with type in u8,u16le,u16be,u32le,u32be; optional checksum algo and
coverage on the checksum field, e.g.
   "cmdId:u8,cmdType:u8,dataLen:u16le,checksum:u16le:crc16_modbus:payload,version:u8"
This example is a FORMAT EXAMPLE ONLY, not the watch's real layout.

Run `listen` with the phone's Bluetooth OFF first (one central at a time).
"""
import argparse, asyncio, struct, sys, time, zlib

NAME_PREFIX = "ColorFit Pro 6 Max"


def u16(x):
    return f"0000{x:04x}-0000-1000-8000-00805f9b34fb"


VENDOR_SERVICES = [u16(0x0800), u16(0x0FF0)]   # live service / SDK's nominal literal
KNOWN_TX_NOTIFY = u16(0x0813)   # watch -> phone  (subscribe)
KNOWN_RX_WRITE = u16(0x0814)    # phone -> watch  (write-without-response)
KNOWN_AUX = u16(0x0815)         # role unknown; never written by default
STD_SERVICES = {u16(0x1800), u16(0x1801)}


def log(tag, data=b"", note=""):
    hx = data.hex(" ") if data else ""
    print(f"{time.strftime('%H:%M:%S')} {tag:<8} {hx}  len={len(data)} {note}".rstrip(), flush=True)


# ---------------------------------------------------------------- protobuf (no deps)
def enc_varint(v):
    v &= (1 << 64) - 1
    out = bytearray()
    while True:
        b = v & 0x7F
        v >>= 7
        if v:
            out.append(b | 0x80)
        else:
            out.append(b)
            return bytes(out)


def pb_encode(fields):
    """fields: list of (tag, value). int/bool -> varint, bytes/str -> length-delimited,
    list of (tag, value) -> nested message."""
    out = bytearray()
    for tag, val in fields:
        if isinstance(val, (bool, int)):
            out += enc_varint(tag << 3 | 0) + enc_varint(int(val))
        else:
            if isinstance(val, str):
                val = val.encode()
            elif isinstance(val, list):
                val = pb_encode(val)
            out += enc_varint(tag << 3 | 2) + enc_varint(len(val)) + val
    return bytes(out)


def pb_decode(buf, max_tag=64):
    """Strict schema-less decode -> list of (tag, wiretype, value) or None if not clean."""
    i, out = 0, []

    def varint():
        nonlocal i
        shift = res = 0
        while True:
            if i >= len(buf) or shift > 63:
                raise ValueError
            b = buf[i]; i += 1
            res |= (b & 0x7F) << shift
            if not b & 0x80:
                return res
            shift += 7
    try:
        while i < len(buf):
            key = varint()
            tag, wt = key >> 3, key & 7
            if not 1 <= tag <= max_tag:
                return None
            if wt == 0:
                out.append((tag, 0, varint()))
            elif wt == 2:
                n = varint()
                if i + n > len(buf):
                    return None
                out.append((tag, 2, bytes(buf[i:i + n]))); i += n
            elif wt == 5:
                if i + 4 > len(buf):
                    return None
                out.append((tag, 5, struct.unpack_from("<I", buf, i)[0])); i += 4
            elif wt == 1:
                if i + 8 > len(buf):
                    return None
                out.append((tag, 1, struct.unpack_from("<Q", buf, i)[0])); i += 8
            else:
                return None
    except ValueError:
        return None
    return out


# Subset of docs/creek.proto (exact tags, from com.example.proto.Deviceinfo / Mtu / Binding /
# CommonErrorOuterClass). name -> {tag: (field, kind)}; kind "msg:<name>" recurses.
SCHEMA = {
    "protocol_device_info": {
        1: ("device_id", "u"), 2: ("major_version", "u"), 3: ("minor_version", "u"),
        4: ("micro_version", "u"), 5: ("pair_flag", "u"), 6: ("platform", "e:Platform"),
        7: ("shape", "e:Shape"), 8: ("dev_type", "e:Dev_type"), 9: ("mac_addr", "b"),
        10: ("bt_addr", "b"), 11: ("batt_info", "msg:protocol_device_batt_info"),
        12: ("bt_name", "msg:protocol_bt_name"), 13: ("font_major_version", "u"),
        14: ("font_minor_version", "u"), 15: ("font_micro_version", "u"),
        16: ("reboot_flag", "u"), 17: ("hw_support", "b"), 18: ("gps_soc_name", "s"),
        19: ("size_info", "msg:device_size_info"), 20: ("is_recovery_mode", "u"),
        21: ("device_color", "u"), 22: ("plate_photo_pic_support_num", "u"),
        23: ("sn_info", "msg:device_sn_info"), 24: ("voice_assistant", "b"),
        25: ("heartrate_push", "u"), 26: ("is_wrench_mode", "u"),
        27: ("bind", "e:bind_method_support"), 28: ("batt_case_info", "msg:protocol_device_batt_info"),
        29: ("pspkey", "u"), 30: ("user_sn_info", "b"), 31: ("phone_book_num_max", "u"),
        32: ("userid", "b"), 33: ("accountid", "b"), 34: ("boot_ota_status", "u"),
        35: ("config", "b"), 36: ("gps_cc1165w_version", "u"),
    },
    "protocol_device_batt_info": {
        1: ("voltage", "u"), 2: ("status", "e:Batt_status"), 3: ("batt_level", "u"),
        4: ("last_charging_year", "u"), 5: ("last_charging_month", "u"),
        6: ("last_charging_day", "u"), 7: ("last_charging_hour", "u"),
        8: ("last_charging_minute", "u"), 9: ("last_charging_second", "u"),
        10: ("mode", "e:Batt_mode"), 11: ("charge_time", "u"), 12: ("estimated_usage_time", "u"),
    },
    "protocol_bt_name": {1: ("is_support", "u"), 2: ("bt_name", "s")},
    "device_size_info": {1: ("width", "u"), 2: ("height", "u"), 3: ("angle", "u"), 4: ("ring_size", "u")},
    "device_sn_info": {1: ("product_id", "u"), 2: ("factory_id", "u"), 3: ("customer_id", "u"),
                       4: ("production_date", "u"), 5: ("batch_num", "u"), 6: ("serial_num", "u"),
                       7: ("color_code", "u"), 8: ("ring_size", "u")},
    "protocol_connect_status_inquire_reply": {
        1: ("operate", "e:operate_type"), 2: ("get_tran_mtu_size", "u"), 3: ("ble_pairing_status", "u"),
        4: ("bt_pairing_status", "u"), 5: ("bt_connect_status", "u"), 6: ("spp_file_tran_prn", "u"),
        7: ("ble_hid_pairing_status", "u"), 8: ("ble_file_tran_prn", "u")},
    "protocol_bind_operate": {1: ("bind_method", "e:bind_method"), 2: ("bind_flag", "e:bind_flag"),
                              3: ("bind_phone", "e:bind_phone_type"), 4: ("userid", "b"), 5: ("accountid", "b")},
    "protocol_bind_reply": {1: ("bind_method", "e:bind_method"), 2: ("bind_flag", "e:bind_flag"),
                            3: ("competent_data", "b"), 4: ("pairing_code", "b")},
    "CommonError": {1: ("code", "e:CommonErrorCode"), 2: ("message", "s"), 3: ("type", "u")},
}
ENUMS = {
    "Platform": {0: "JX_3085C_PLATFORM", 1: "JX_3085L_PLATFORM", 2: "JX_3085E_PLATFORM", 3: "JX_3085S_PLATFORM"},
    "Shape": {0: "SQUARE_SHAPE", 1: "ROUND_SHAPE"},
    "Dev_type": {0: "WATCH_TYPE", 1: "BAND_TYPE", 2: "RING_TYPE"},
    "Batt_status": {0: "NORMAL", 1: "CHARING", 2: "FULL", 3: "LOW"},
    "Batt_mode": {0: "INVALID_MODE", 1: "NORMAL_MODE", 2: "ECO_MODE"},
    "operate_type": {0: "INVALID", 1: "INQUIRE", 2: "SET"},
    "bind_method": {0: "BIND_ENCRYPTED", 1: "BIND_NORMAL", 2: "BIND_REMOVE", 3: "BIND_PAIRING_CODE", 4: "BIND_CONFIRM"},
    "bind_flag": {0: "BIND_FLAG_REQUEST", 1: "BIND_FLAG_FAILED", 2: "BIND_FLAG_SUCCESS", 3: "BIND_FLAG_BOUND",
                  4: "BIND_FLAG_SAVE_DATA", 5: "BIND_ACCOUNT", 6: "BIND_FLAG_NEED_CHARGERING"},
    "bind_phone_type": {0: "ANDROID", 1: "IOS"},
    "bind_method_support": {0: "PAIRING_CODE_NORMAL_SUPPORT", 1: "PAIRING_CODE_SUPPORT", 2: "NORMAL_BIND_SUPPORT"},
    "CommonErrorCode": {0: "COMMON_UNKNOWN", 1: "COMMON_IN_PROGRESS", 2: "COMMON_CANCELED", 3: "COMMON_TIMEOUT",
                        4: "COMMON_NOT_WORN", 5: "COMMON_FAILED", 6: "COMMON_INTERNAL_ERROR",
                        7: "COMMON_BLUETOOTH_NOT_CONNECTED"},
}


def pb_pretty(buf, msg=None, indent=0):
    """Render protobuf bytes; with msg (a SCHEMA key) fields get names, else raw tags."""
    fields = pb_decode(buf)
    if fields is None:
        return " " * indent + f"<not protobuf: {buf.hex(' ')}>"
    lines, schema = [], SCHEMA.get(msg, {})
    for tag, wt, val in fields:
        name, kind = schema.get(tag, (f"#{tag}", "?"))
        pad = " " * indent
        if kind.startswith("msg:") and wt == 2:
            lines.append(f"{pad}{name} {{")
            lines.append(pb_pretty(val, kind[4:], indent + 2))
            lines.append(f"{pad}}}")
        elif kind.startswith("e:") and wt == 0:
            lines.append(f"{pad}{name} = {ENUMS.get(kind[2:], {}).get(val, val)}")
        elif kind == "s" and wt == 2:
            lines.append(f"{pad}{name} = {val.decode('utf-8', 'replace')!r}")
        elif wt == 2:
            sub = pb_decode(val) if kind == "?" else None
            lines.append(f"{pad}{name} = {val.hex(' ')}" + ("  (maybe nested msg)" if sub else ""))
        else:
            lines.append(f"{pad}{name} = {val}")
    return "\n".join(lines)


# ---------------------------------------------------------------- checksum candidates
def sum8(b): return sum(b) & 0xFF
def sum16(b): return sum(b) & 0xFFFF
def xor8(b):
    x = 0
    for c in b:
        x ^= c
    return x


def _crc16(data, poly, init, refin, xorout=0):
    crc = init
    for c in data:
        if refin:
            crc ^= c
            for _ in range(8):
                crc = (crc >> 1) ^ poly if crc & 1 else crc >> 1
        else:
            crc ^= c << 8
            for _ in range(8):
                crc = ((crc << 1) ^ poly) & 0xFFFF if crc & 0x8000 else (crc << 1) & 0xFFFF
    return crc ^ xorout


def crc16_modbus(b): return _crc16(b, 0xA001, 0xFFFF, True)          # reflected 0x8005
def crc16_arc(b): return _crc16(b, 0xA001, 0x0000, True)
def crc16_ccitt_false(b): return _crc16(b, 0x1021, 0xFFFF, False)
def crc16_xmodem(b): return _crc16(b, 0x1021, 0x0000, False)
def crc16_kermit(b): return _crc16(b, 0x8408, 0x0000, True)
def crc32(b): return zlib.crc32(b) & 0xFFFFFFFF


CHECKSUMS = {f.__name__: f for f in (sum8, sum16, xor8, crc16_modbus, crc16_arc, crc16_ccitt_false,
                                     crc16_xmodem, crc16_kermit, crc32)}
# Standard check values over b"123456789" (self-test: python watch_client.py selftest)
CHECK_123456789 = {"crc16_modbus": 0x4B37, "crc16_arc": 0xBB3D, "crc16_ccitt_false": 0x29B1,
                   "crc16_xmodem": 0x31C3, "crc16_kermit": 0x2189, "crc32": 0xCBF43926,
                   "sum8": 0xDD, "xor8": 0x31}

FMT = {"u8": "<B", "u16le": "<H", "u16be": ">H", "u32le": "<I", "u32be": ">I"}


# ---------------------------------------------------------------- frame layout
class Layout:
    """Header layout parsed from a SPEC string (see module docstring)."""

    def __init__(self, spec):
        self.fields = []   # (name, fmt, algo, coverage)
        for part in spec.split(","):
            bits = part.strip().split(":")
            name, typ = bits[0], bits[1]
            if typ not in FMT:
                raise SystemExit(f"bad field type {typ!r} in layout")
            algo = bits[2] if len(bits) > 2 else None
            cov = bits[3] if len(bits) > 3 else "payload"
            if algo and algo not in CHECKSUMS:
                raise SystemExit(f"unknown checksum {algo!r}; choose from {', '.join(CHECKSUMS)}")
            self.fields.append((name, FMT[typ], algo, cov))
        self.size = sum(struct.calcsize(f) for _, f, _, _ in self.fields)

    def _pack(self, values):
        return b"".join(struct.pack(f, values.get(n, 0)) for n, f, _, _ in self.fields)


def checksum_value(layout, values, payload):
    for name, fmt, algo, cov in layout.fields:
        if algo:
            if cov == "payload":
                data = payload
            else:  # header (checksum field zeroed) + payload
                data = layout._pack({**values, name: 0}) + payload
            return name, CHECKSUMS[algo](data) & ((1 << (8 * struct.calcsize(fmt))) - 1)
    return None, None


# Session 4: CmdType identifiers seen in both libapp.so builds. INFERRED to be a
# fragment-position enum (noCrc* = checksum skipped). Integer values UNKNOWN: map them
# with --cmd-type from a capture. This only fixes the ORDER of fragments for fragment().
CMD_TYPE_NAMES = ("start", "middle", "end", "noCrcStart", "noCrcMiddle", "noCrcEnd")


def fragment(payload, mtu, layout):
    """Split a payload into (position, chunk) pieces, assuming each ATT write carries one
    header + chunk (INFERRED from CmdType names, unverified). The ATT payload is mtu-3 bytes.
    position is 'start'/'middle'/'end'; a payload that fits gives just [('start', payload)].
    Map each position to the captured cmdType integer before calling build_frame()."""
    room = mtu - 3 - layout.size
    if room <= 0:
        raise ValueError("mtu too small for header")
    chunks = [payload[i:i + room] for i in range(0, len(payload), room)] or [b""]
    if len(chunks) == 1:
        return [("start", chunks[0])]
    return [("start", chunks[0])] + [("middle", c) for c in chunks[1:-1]] + [("end", chunks[-1])]


def build_frame(layout, cmd_id, cmd_type, payload=b"", version=0):
    """Header (per --layout, from a capture) + protobuf payload."""
    if layout is None:
        raise SystemExit("frame layout unknown: pass --layout from a capture (see `infer`)")
    vals = {"cmdId": cmd_id, "cmdType": cmd_type, "dataLen": len(payload), "version": version}
    name, ck = checksum_value(layout, vals, payload)
    if name:
        vals[name] = ck
    return layout._pack(vals) + payload


def parse_frame(layout, data):
    """Split a frame into header dict + payload and verify dataLen/checksum."""
    if layout is None or len(data) < layout.size:
        return {"raw": data.hex(" "), "payload": data}
    vals, off = {}, 0
    for name, fmt, _, _ in layout.fields:
        vals[name] = struct.unpack_from(fmt, data, off)[0]
        off += struct.calcsize(fmt)
    payload = data[layout.size:]
    vals["payload"] = payload
    if "dataLen" in vals:
        vals["dataLen_ok"] = vals["dataLen"] == len(payload)
    name, ck = checksum_value(layout, vals, payload)
    if name:
        vals["checksum_ok"] = vals[name] == ck
    return vals


def infer(frames):
    """For each frame try header lengths 1..20: payload must be clean protobuf and the
    header must contain len(payload) somewhere; then test checksum candidates against
    every u8/u16/u32 slot. Prints ranked hypotheses -- evidence for --layout, not proof."""
    from collections import Counter
    votes = Counter()
    for fr in frames:
        print(f"\nframe {fr.hex(' ')} (len {len(fr)})")
        for h in range(1, min(21, len(fr))):
            hdr, pl = fr[:h], fr[h:]
            if not pl or pb_decode(pl) is None:
                continue
            lens = [f"{t}@{o}" for t, fmt in FMT.items() for o in range(0, h - struct.calcsize(fmt) + 1)
                    if struct.unpack_from(fmt, hdr, o)[0] == len(pl)]
            if not lens:
                continue
            cks = []
            for algo, fn in CHECKSUMS.items():
                for cov, data in (("payload", pl), ("frame-after-slot", None)):
                    for t, fmt in FMT.items():
                        w = struct.calcsize(fmt)
                        for o in range(0, h - w + 1):
                            d = pl if data is not None else hdr[:o] + bytes(w) + hdr[o + w:] + pl
                            if struct.unpack_from(fmt, hdr, o)[0] == fn(d) & ((1 << 8 * w) - 1) and w > 1 or \
                               (w == 1 and struct.unpack_from(fmt, hdr, o)[0] == fn(d) & 0xFF and algo in ("sum8", "xor8")):
                                cks.append(f"{algo}/{cov}:{t}@{o}")
            print(f"  hdr={h:2d} dataLen in {lens} checksum={cks or '-'}")
            print("    " + pb_pretty(pl).replace("\n", "\n    "))
            for L in lens:
                votes[(h, L)] += 1
            for c in cks:
                votes[(h, c)] += 1
    print("\nmost consistent across frames:")
    for (h, what), n in votes.most_common(10):
        print(f"  {n}/{len(frames)}  header={h}  {what}")


# ---------------------------------------------------------------- BLE plumbing
async def find(addr, timeout=15):
    from bleak import BleakScanner
    if addr:
        return await BleakScanner.find_device_by_address(addr, timeout=timeout)
    return await BleakScanner.find_device_by_filter(
        lambda d, ad: (d.name or ad.local_name or "").startswith(NAME_PREFIX), timeout=timeout)


def pick_vendor_service(client):
    svcs = list(client.services)
    for s in svcs:
        if s.uuid.lower() in VENDOR_SERVICES:
            return s
    for s in svcs:
        if s.uuid.lower() in STD_SERVICES:
            continue
        props = [c.properties for c in s.characteristics]
        if any("notify" in p for p in props) and any("write-without-response" in p for p in props):
            return s
    return None


def pick_chars(service):
    """tx = the notify char; rx = a write-without-response char that is NOT tx.

    0x0813 also advertises write-without-response, so "first writable char" would pick
    0x0813 (the old bug). Prefer the known 0x0814, else a write char without notify."""
    chars = list(service.characteristics)
    tx = next((c for c in chars if c.uuid.lower() == KNOWN_TX_NOTIFY), None) or \
        next((c for c in chars if "notify" in c.properties), None)
    rx = next((c for c in chars if c.uuid.lower() == KNOWN_RX_WRITE), None)
    if rx is None:
        rx = next((c for c in chars if c is not tx and "notify" not in c.properties
                   and c.uuid.lower() != KNOWN_AUX
                   and ("write-without-response" in c.properties or "write" in c.properties)), None)
    if rx is not None and tx is not None and rx.uuid == tx.uuid:
        rx = None
    return tx, rx


async def scan(_):
    from bleak import BleakScanner
    found = await BleakScanner.discover(timeout=10, return_adv=True)
    for d, ad in found.values():
        name = d.name or ad.local_name or ""
        if name.startswith(NAME_PREFIX):
            sd = {k: v.hex() for k, v in (ad.service_data or {}).items()}
            print(d.address, name, ad.rssi, sd)


async def session(args, writes=(), dump=False, layout=None):
    from bleak import BleakClient
    dev = await find(args.addr)
    if not dev:
        sys.exit("watch not found (is the phone disconnected from it? one central only)")
    async with BleakClient(dev, timeout=30) as c:
        print(f"CONNECT {dev.address} mtu={c.mtu_size}", flush=True)
        svc = pick_vendor_service(c)
        if not svc:
            sys.exit("no vendor data service found (expected 0x0800 or 0x0FF0)")
        tx, rx = pick_chars(svc)
        print(f"SERVICE {svc.uuid} tx={tx.uuid if tx else None} rx={rx.uuid if rx else None}", flush=True)
        if dump:
            for s in c.services:
                print(f"SVC {s.uuid}")
                for ch in s.characteristics:
                    print(f"   CHAR {ch.uuid} {','.join(ch.properties)}")
            return
        if tx is None:
            sys.exit("no notify characteristic on the vendor service")

        def on_notify(_, d):
            d = bytes(d)
            log("NOTIFY", d)
            if layout is not None:
                p = parse_frame(layout, d)
                print("   ", {k: v for k, v in p.items() if k != "payload"})
                print(pb_pretty(p["payload"], getattr(args, "reply_msg", None), 4))
        await c.start_notify(tx, on_notify)
        for data in writes:
            if rx is None:
                sys.exit("no write characteristic (0x0814) on the vendor service")
            log("WRITE", data, f"-> {rx.uuid[4:8]}")
            await c.write_gatt_char(rx, data, response=False)
        await asyncio.sleep(args.secs)
        await c.stop_notify(tx)


# Read-only queries. The request bodies are guesses built from docs/creek.proto field
# numbers (operate=INQUIRE where an operate field exists); cmdId/cmdType must come from a
# capture. device-info's reply (protocol_device_info) carries firmware version (fields
# 2-4) and battery (field 11), so battery/firmware use the same request.
QUERIES = {
    "device-info": (b"", "protocol_device_info"),
    "battery": (b"", "protocol_device_info"),
    "firmware": (b"", "protocol_device_info"),
    "connect-status": (pb_encode([(1, 1)]), "protocol_connect_status_inquire_reply"),
}


def read_frames(args):
    hexes = list(args.hex or [])
    if args.file:
        hexes += [ln.split("#")[0] for ln in open(args.file) if ln.split("#")[0].strip()]
    return [bytes.fromhex(h.replace(":", "").replace(" ", "")) for h in hexes]


def selftest():
    for k, v in CHECK_123456789.items():
        got = CHECKSUMS[k](b"123456789")
        assert got == v, (k, hex(got))
    msg = pb_encode([(2, 1), (3, 4), (6, 0), (11, [(3, 87)]), (12, [(2, "ColorFit")])])
    assert pb_decode(msg) is not None
    L = Layout("cmdId:u8,cmdType:u8,dataLen:u16le,checksum:u16le:crc16_modbus,version:u8")
    fr = build_frame(L, 0x12, 0x01, msg)
    p = parse_frame(L, fr)
    assert p["dataLen_ok"] and p["checksum_ok"] and p["payload"] == msg
    pieces = fragment(bytes(1200), 516, L)
    assert [k for k, _ in pieces] == ["start", "middle", "end"] and sum(len(c) for _, c in pieces) == 1200
    print("selftest ok; example (format only, NOT the real layout):", fr.hex(" "))
    print(pb_pretty(msg, "protocol_device_info"))


def main():
    p = argparse.ArgumentParser(description="Noise ColorFit Pro 6 Max (Creek SDK) client")
    p.add_argument("--unsafe", action="store_true", help="allow raw writes of arbitrary bytes")
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("scan")
    sub.add_parser("selftest")
    for name in ("listen", "info", "send", "query"):
        s = sub.add_parser(name)
        s.add_argument("--addr")
        s.add_argument("--secs", type=float, default=30 if name in ("listen", "info") else 10)
        s.add_argument("--layout", help="header SPEC from a capture (enables live decode)")
        if name == "send":
            s.add_argument("hex", help="raw bytes to write to 0x0814 (hex)")
        if name == "query":
            s.add_argument("what", choices=sorted(QUERIES))
            s.add_argument("--cmd-id", type=lambda x: int(x, 0), required=True)
            s.add_argument("--cmd-type", type=lambda x: int(x, 0), required=True)
            s.add_argument("--version", type=lambda x: int(x, 0), default=0)
            s.add_argument("--payload-hex", help="override the request body")
            s.add_argument("--i-understand", action="store_true",
                           help="confirm cmdId/cmdType/layout come from your own capture")
    for name in ("infer", "decode"):
        s = sub.add_parser(name)
        s.add_argument("hex", nargs="*")
        s.add_argument("--file", help="text file, one hex frame per line ('#' comments)")
        s.add_argument("--msg", help="SCHEMA message name for payload field names")
        if name == "decode":
            s.add_argument("--layout", required=True)
    args = p.parse_args()

    if args.cmd == "selftest":
        selftest()
    elif args.cmd == "scan":
        asyncio.run(scan(args))
    elif args.cmd == "infer":
        infer(read_frames(args))
    elif args.cmd == "decode":
        L = Layout(args.layout)
        for fr in read_frames(args):
            r = parse_frame(L, fr)
            print({k: v for k, v in r.items() if k != "payload"})
            print(pb_pretty(r["payload"], args.msg, 2))
    elif args.cmd in ("listen", "info"):
        asyncio.run(session(args, dump=args.cmd == "info",
                            layout=Layout(args.layout) if args.layout else None))
    elif args.cmd == "query":
        if not args.i_understand or not args.layout:
            sys.exit("query needs --layout and --i-understand: cmdId/cmdType/header layout are NOT "
                     "known statically (docs/protocol.md UNKNOWNS); take them from a capture.")
        body, args.reply_msg = QUERIES[args.what]
        if args.payload_hex is not None:
            body = bytes.fromhex(args.payload_hex)
        L = Layout(args.layout)
        frame = build_frame(L, args.cmd_id, args.cmd_type, body, args.version)
        asyncio.run(session(args, writes=[frame], layout=L))
    else:  # send
        if not args.unsafe:
            sys.exit("refusing to send raw bytes without --unsafe (see docs/protocol.md)")
        asyncio.run(session(args, writes=[bytes.fromhex(args.hex)],
                            layout=Layout(args.layout) if args.layout else None))


if __name__ == "__main__":
    main()
