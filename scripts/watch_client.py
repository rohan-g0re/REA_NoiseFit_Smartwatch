"""Bleak client for the Noise ColorFit Pro 6 Max (Creek SDK watch).

What cloud session 2 established (see docs/protocol.md):
  * The watch is driven by the Flutter/Dart "Creek" SDK (cloud open.creekcould.com,
    app module com.example.mylibrary / proto com.example.proto). GATT is a GENERIC
    flutter_blue_plus pass-through: the SDK picks the notify char as "tx" and the
    write-without-response char as "rx" by PROPERTY, not by fixed UUID.
  * On the live watch today the vendor service is 0x0800 with:
        0x0813  notify + write-no-resp + read   "Data tx Path"  (watch -> phone)
        0x0814  write-no-resp + read            "Data rx Path"  (phone -> watch)
        0x0815  write-no-resp + read
    The Creek SDK's own nominal service literal is 0x0FF0; it may appear only after
    bonding (the watch exposes Service Changed). This client therefore selects the
    vendor service and tx/rx chars BY PROPERTY and falls back to the known UUIDs.
  * Frame = Creek header {cmdId, cmdType, dataLen, checksum, version} + a protobuf
    payload (com.example.proto). The integer cmdIds / protobuf tags are NOT known yet
    (compiled into the Dart AOT); they need a bonded HCI btsnoop capture. So this
    client cannot build real command frames yet -- build_frame() is a documented
    scaffold, and any raw write requires --unsafe.

Modes:
  python scripts/watch_client.py scan
  python scripts/watch_client.py listen [--addr AA:BB:CC:DD:EE:FF] [--secs 60]
  python scripts/watch_client.py info   [--addr ...]        # dump discovered services/chars
  python scripts/watch_client.py --unsafe send <hex> [--char 0814] [--secs 10]

Run `listen` with the phone's Bluetooth OFF first: the watch should stay silent
until spoken to (confirms no unsolicited traffic / one-central-only).
"""
import argparse, asyncio, sys, time
from bleak import BleakClient, BleakScanner

NAME_PREFIX = "ColorFit Pro 6 Max"

def u16(x):
    return f"0000{x:04x}-0000-1000-8000-00805f9b34fb"

# Known vendor UUIDs (live dump). 0x0FF0 is the SDK's nominal service; kept as a fallback.
VENDOR_SERVICES = [u16(0x0800), u16(0x0FF0)]
KNOWN_TX_NOTIFY = u16(0x0813)   # watch -> phone  (subscribe)
KNOWN_RX_WRITE  = u16(0x0814)   # phone -> watch  (write-without-response)
KNOWN_AUX       = u16(0x0815)
STD_SERVICES = {u16(0x1800), u16(0x1801)}   # GAP/GATT: never treat as the data service

# Command SURFACE recovered from com.example.mylibrary.CreekManager (names only; the
# on-wire opcodes/protobuf encodings are still unknown -- see docs/protocol.md section D).
CREEK_COMMANDS = (
    "initSDK", "scan", "connect", "disconnect", "bindDevice", "androidPair",
    "authorization", "authorizationVerificationDevice", "getAuthorizationCode",
    "getBindDevice", "getDeviceStatus", "getFirmware", "queryFirmwareUpdate",
    "getBloodPressure", "startMeasure", "startAFMeasure", "getHealthSnapshotList",
    "getAlarm", "calendarConfig", "getFindPhoneWatch", "setSportControl",
    "ephemerisGPS", "updateEphemeris", "getMusicList", "encodeContacts",
    "encodeDial", "encodePhotoDial", "encodeVideoDial", "parseVideoDial",
    "setVideoDial", "aiDialSendImages", "aiDialSendText", "delWatchDial",
    "aiChat", "aiAnalysisSleep", "aiAnalysisSport",
)


def log(tag, data=b""):
    hx = data.hex(" ") if data else ""
    print(f"{time.strftime('%H:%M:%S')} {tag:<10} {hx}  len={len(data)}", flush=True)


# --- frame scaffold (NOT yet usable: opcodes/protobuf tags unknown) -------------------
def build_frame(cmd_id: int, cmd_type: int, payload: bytes = b"") -> bytes:
    """Creek frame = header{cmdId,cmdType,dataLen,checksum,version} + protobuf payload.

    The exact byte order, header width, checksum algorithm and protobuf schema are NOT
    confirmed. Do not use this to talk to a real watch until a bonded HCI capture pins
    them down. Kept as an explicit scaffold so the structure is documented in code.
    """
    raise NotImplementedError(
        "Creek frame layout unknown (cmdId/cmdType ints, header width, CRC, protobuf "
        "tags). Capture a bonded btsnoop_hci.log and fill this in. Use --unsafe send "
        "<hex> only for deliberate experiments."
    )


def parse_frame(data: bytes) -> dict:
    """Best-effort view of a notification. Real field split needs a capture."""
    return {"len": len(data), "raw": data.hex(" ")}


# --- BLE plumbing ---------------------------------------------------------------------
async def find(addr, timeout=15):
    if addr:
        return await BleakScanner.find_device_by_address(addr, timeout=timeout)
    return await BleakScanner.find_device_by_filter(
        lambda d, ad: (d.name or ad.local_name or "").startswith(NAME_PREFIX),
        timeout=timeout,
    )


def pick_vendor_service(client):
    """Return the vendor data service: prefer a known UUID, else the first non-standard
    service that has both a notify char and a write-without-response char."""
    svcs = list(client.services)
    for s in svcs:
        if s.uuid.lower() in (u.lower() for u in VENDOR_SERVICES):
            return s
    for s in svcs:
        if s.uuid.lower() in (u.lower() for u in STD_SERVICES):
            continue
        has_notify = any("notify" in c.properties for c in s.characteristics)
        has_write = any(("write-without-response" in c.properties or "write" in c.properties)
                        for c in s.characteristics)
        if has_notify and has_write:
            return s
    return None


def pick_chars(service):
    """Pick tx(notify) and rx(write-without-response) by property, like the Creek SDK."""
    tx = next((c for c in service.characteristics if "notify" in c.properties), None)
    rx = next((c for c in service.characteristics if "write-without-response" in c.properties), None)
    if rx is None:
        rx = next((c for c in service.characteristics if "write" in c.properties), None)
    return tx, rx


async def scan(_):
    found = await BleakScanner.discover(timeout=10, return_adv=True)
    for d, ad in found.values():
        name = d.name or ad.local_name or ""
        if name.startswith(NAME_PREFIX):
            print(d.address, name, ad.rssi)


async def session(args, writes=(), dump=False, write_char_u16=None):
    dev = await find(args.addr)
    if not dev:
        sys.exit("watch not found (is the phone disconnected from it? one central only)")
    async with BleakClient(dev, timeout=30) as c:
        log("CONNECT", f"{dev.address} mtu={c.mtu_size}".encode())
        svc = pick_vendor_service(c)
        if not svc:
            sys.exit("no vendor data service found (expected 0x0800 or 0x0FF0)")
        tx, rx = pick_chars(svc)
        if write_char_u16:  # explicit --char override for `send`
            want = u16(int(write_char_u16, 16)).lower()
            rx = next((c2 for c2 in svc.characteristics if c2.uuid.lower() == want), rx)
        log("SERVICE", f"{svc.uuid} tx={tx.uuid if tx else None} rx={rx.uuid if rx else None}".encode())
        if dump:
            for s in c.services:
                print(f"SVC {s.uuid}")
                for ch in s.characteristics:
                    print(f"   CHAR {ch.uuid} {','.join(ch.properties)}")
            return
        if tx is None:
            sys.exit("no notify characteristic on the vendor service")
        await c.start_notify(tx, lambda _, d: log("NOTIFY", bytes(d)))
        for data in writes:
            if rx is None:
                sys.exit("no write characteristic on the vendor service")
            log("WRITE", data)
            await c.write_gatt_char(rx, data, response=False)
        await asyncio.sleep(args.secs)
        await c.stop_notify(tx)


def main():
    p = argparse.ArgumentParser(description="Noise ColorFit Pro 6 Max (Creek SDK) bleak client")
    p.add_argument("--unsafe", action="store_true", help="allow raw writes of unconfirmed bytes")
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("scan")
    for name in ("listen", "info", "send"):
        s = sub.add_parser(name)
        s.add_argument("--addr")
        s.add_argument("--secs", type=float, default=30 if name != "send" else 10)
        if name == "send":
            s.add_argument("hex", help="raw bytes to write (hex)")
            s.add_argument("--char", default="0814", choices=("0814", "0815"),
                           help="which write char to target (never 0813/tx)")
    args = p.parse_args()
    if args.cmd == "scan":
        asyncio.run(scan(args))
    elif args.cmd == "listen":
        asyncio.run(session(args))
    elif args.cmd == "info":
        asyncio.run(session(args, dump=True))
    else:  # send
        if not args.unsafe:
            sys.exit("refusing to send unconfirmed bytes without --unsafe (see docs/protocol.md)")
        asyncio.run(session(args, writes=[bytes.fromhex(args.hex)], write_char_u16=args.char))


if __name__ == "__main__":
    main()
