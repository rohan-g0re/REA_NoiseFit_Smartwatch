import asyncio, sys
from bleak import BleakScanner
async def main():
    seen = {}
    def cb(d, adv):
        seen[d.address] = (d.name or adv.local_name, adv.rssi, [str(u) for u in adv.service_uuids], {k: v.hex() for k, v in adv.manufacturer_data.items()})
    s = BleakScanner(cb)
    await s.start(); await asyncio.sleep(float(sys.argv[1]) if len(sys.argv) > 1 else 10); await s.stop()
    for a, (n, r, u, m) in sorted(seen.items(), key=lambda x: -x[1][1]):
        print(f"{a}  rssi={r:4}  name={n!r}  svc={u}  mfg={m}")
    print(f"-- {len(seen)} devices")
asyncio.run(main())
