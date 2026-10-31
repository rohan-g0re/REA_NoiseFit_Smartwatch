import asyncio, sys
from bleak import BleakClient, BleakScanner
ADDR = sys.argv[1]
DIS = {"2a29":"manufacturer","2a24":"model","2a25":"serial","2a26":"firmware","2a27":"hardware","2a28":"software","2a23":"system_id","2a50":"pnp_id","2a19":"battery"}
async def main():
    dev = await BleakScanner.find_device_by_address(ADDR, timeout=15)
    if not dev: print("not found"); return
    async with BleakClient(dev, timeout=30) as c:
        print("connected", c.is_connected, "mtu", c.mtu_size)
        for s in c.services:
            print(f"\nSERVICE {s.uuid}  ({s.description})")
            for ch in s.characteristics:
                print(f"  CHAR {ch.uuid} h={ch.handle:>3} props={','.join(ch.properties)}  {ch.description}")
                for d in ch.descriptors:
                    print(f"      DESC {d.uuid} h={d.handle}")
                short = ch.uuid[4:8] if ch.uuid.endswith("-0000-1000-8000-00805f9b34fb") else None
                if short in DIS and "read" in ch.properties:
                    try:
                        v = await c.read_gatt_char(ch)
                        try: txt = v.decode()
                        except: txt = None
                        print(f"      READ {DIS[short]} = {v.hex()}  {txt!r}")
                    except Exception as e: print(f"      READ {DIS[short]} failed: {e}")
asyncio.run(main())
