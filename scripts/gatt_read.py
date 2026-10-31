import asyncio, sys
from bleak import BleakClient, BleakScanner
ADDR = sys.argv[1]
async def main():
    dev = await BleakScanner.find_device_by_address(ADDR, timeout=15)
    if not dev: print("not found"); return
    async with BleakClient(dev, timeout=30) as c:
        print("connected mtu", c.mtu_size)
        for h in (2, 4, 6):
            try:
                v = await c.read_gatt_char(h); print(f"h={h} {v.hex()} {v!r}")
            except Exception as e: print(f"h={h} ERR {e}")
        for h in (26, 29, 32):
            try:
                v = await c.read_gatt_descriptor(h); print(f"desc h={h} {v!r}")
            except Exception as e: print(f"desc h={h} ERR {e}")
        for h in (23, 27, 30):
            try:
                v = await c.read_gatt_char(h); print(f"char h={h} {v.hex()} len={len(v)}")
            except Exception as e: print(f"char h={h} ERR {e}")
        # listen on 0813 notify for 8s with no writes
        got = []
        def cb(s, d): got.append(d.hex()); print("NOTIFY", d.hex())
        try:
            await c.start_notify(23, cb); await asyncio.sleep(8); await c.stop_notify(23)
        except Exception as e: print("notify ERR", e)
        print("notifications:", len(got))
asyncio.run(main())
