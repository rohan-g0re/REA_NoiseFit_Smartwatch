"""Bleak client for the Noise ColorFit Pro 6 Max vendor service 0x0800.

The frame format is still UNKNOWN (see docs/protocol.md), so the default mode only listens:
scan -> connect -> subscribe 0x0813 -> hex-log notifications. Raw writes to 0x0814/0x0815
need --unsafe, because no command bytes have been confirmed yet.

  python scripts/watch_client.py scan
  python scripts/watch_client.py listen [--addr AA:BB:CC:DD:EE:FF] [--secs 30]
  python scripts/watch_client.py --unsafe send <hex> [--char 0814] [--secs 10]
"""
import argparse, asyncio, sys, time
from bleak import BleakClient, BleakScanner

NAME_PREFIX = "ColorFit Pro 6 Max"
def u16(x): return f"0000{x:04x}-0000-1000-8000-00805f9b34fb"
SERVICE, TX_NOTIFY, RX_WRITE, AUX = u16(0x0800), u16(0x0813), u16(0x0814), u16(0x0815)
CHARS = {"0813": TX_NOTIFY, "0814": RX_WRITE, "0815": AUX}


def log(tag, data=b""):
    print(f"{time.strftime('%H:%M:%S')} {tag:<8} {data.hex(' ') if data else ''}  len={len(data)}", flush=True)


# Frame builder/parser placeholders: fill these in once docs/protocol.md section C is known.
def build_frame(opcode: int, payload: bytes = b"") -> bytes:
    raise NotImplementedError("frame format unknown; use --unsafe send <hex> with raw bytes")


def parse_frame(data: bytes) -> dict:
    return {"raw": data.hex()}


async def find(addr, timeout=15):
    if addr:
        return await BleakScanner.find_device_by_address(addr, timeout=timeout)
    return await BleakScanner.find_device_by_filter(
        lambda d, ad: (d.name or ad.local_name or "").startswith(NAME_PREFIX), timeout=timeout)


async def scan(_):
    for d, ad in (await BleakScanner.discover(timeout=10, return_adv=True)).values():
        name = d.name or ad.local_name or ""
        if name.startswith(NAME_PREFIX):
            print(d.address, name, ad.rssi)


async def session(args, writes=()):
    dev = await find(args.addr)
    if not dev:
        sys.exit("watch not found (is the phone disconnected from it?)")
    async with BleakClient(dev, timeout=30) as c:
        log("CONNECT", f"{dev.address} mtu={c.mtu_size}".encode())
        if not any(s.uuid == SERVICE for s in c.services):
            sys.exit("vendor service 0x0800 missing")
        await c.start_notify(TX_NOTIFY, lambda _, d: log("NOTIFY", bytes(d)))
        for char, data in writes:
            log(f"W {char}", data)
            await c.write_gatt_char(CHARS[char], data, response=False)
        await asyncio.sleep(args.secs)
        await c.stop_notify(TX_NOTIFY)


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--unsafe", action="store_true", help="allow raw writes of unconfirmed bytes")
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("scan")
    for name in ("listen", "send"):
        s = sub.add_parser(name)
        s.add_argument("--addr")
        s.add_argument("--secs", type=float, default=30 if name == "listen" else 10)
        if name == "send":
            s.add_argument("hex")
            s.add_argument("--char", default="0814", choices=CHARS.keys() - {"0813"})
    args = p.parse_args()
    if args.cmd == "scan":
        asyncio.run(scan(args))
    elif args.cmd == "listen":
        asyncio.run(session(args))
    else:
        if not args.unsafe:
            sys.exit("refusing to send unconfirmed bytes without --unsafe")
        asyncio.run(session(args, [(args.char, bytes.fromhex(args.hex))]))


if __name__ == "__main__":
    main()
