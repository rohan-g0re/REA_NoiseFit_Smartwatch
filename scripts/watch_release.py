"""Release the watch from this laptop completely, so the iPhone can own it again.

Run this at the END of every laptop session with the watch (install, push, rm, pull, linkup ...).

What it does, in order:
  1. turns the laptop's Bluetooth radio on for a few seconds (unpairing needs it),
  2. removes the LE bond   (BluetoothLEDevice  -> the one ble_pair.py pair creates),
  3. removes the CLASSIC bond (BluetoothDevice -> "Pro 6 Max Calling_3300", hands-free, A2DP, HID, COM port;
     Windows adds this one by itself after an LE pairing of this dual-mode watch, and it is the bond that
     makes the watch invisible to the iPhone),
  4. turns the Bluetooth radio OFF again,
  5. checks that Windows has no device left whose instance id contains the watch address.

Exit code 0 only when the radio is off and no watch device is left.

    python scripts/watch_release.py [ADDR]

Run it from a directory without a local inspect.py (it shadows the stdlib and breaks the winrt import).
See .claude/skills/watch-bluetooth/SKILL.md for the whole runbook.
"""
import asyncio
import subprocess
import sys

from winrt.windows.devices.bluetooth import BluetoothDevice, BluetoothLEDevice
from winrt.windows.devices.radios import Radio, RadioKind, RadioState

DEFAULT_ADDR = "AA:BB:CC:DD:EE:FF"


async def set_radio(on):
    for r in await Radio.get_radios_async():
        if r.kind == RadioKind.BLUETOOTH:
            await r.set_state_async(RadioState.ON if on else RadioState.OFF)
            return r.state
    return None


async def unpair(kind, factory, addr_int):
    dev = await factory(addr_int)
    if dev is None:
        print(f"{kind}: not known to Windows")
        return True
    pairing = dev.device_information.pairing
    if not pairing.is_paired:
        print(f"{kind}: not paired")
        return True
    res = await pairing.unpair_async()
    ok = int(res.status) in (0, 1)        # Unpaired, AlreadyUnpaired
    print(f"{kind}: unpair -> {res.status} ({'ok' if ok else 'FAILED'})")
    return ok


def leftover_devices(addr_hex):
    ps = ("Get-PnpDevice -ErrorAction SilentlyContinue | Where-Object { $_.InstanceId -match '%s' } | "
          "ForEach-Object { $_.FriendlyName }" % addr_hex)
    out = subprocess.run(["powershell", "-NoProfile", "-Command", ps], capture_output=True, text=True).stdout
    return [line.strip() for line in out.splitlines() if line.strip()]


async def main(addr):
    addr_hex = addr.replace(":", "").replace("-", "").upper()
    addr_int = int(addr_hex, 16)
    ok = True
    await set_radio(True)
    await asyncio.sleep(1.5)
    try:
        ok &= await unpair("LE bond", BluetoothLEDevice.from_bluetooth_address_async, addr_int)
        ok &= await unpair("classic bond", BluetoothDevice.from_bluetooth_address_async, addr_int)
    finally:
        state = await set_radio(False)
    radio_off = state == RadioState.OFF
    print(f"laptop Bluetooth radio: {'OFF' if radio_off else 'NOT OFF (state %s)' % state}")
    left = leftover_devices(addr_hex)
    if left:
        print("Windows still lists watch devices: " + "; ".join(left))
    else:
        print("Windows lists no watch devices.")
    done = ok and radio_off and not left
    print("RELEASED: the iPhone can pair now." if done else "NOT fully released: see above.")
    return 0 if done else 1


if __name__ == "__main__":
    sys.exit(asyncio.run(main(sys.argv[1] if len(sys.argv) > 1 else DEFAULT_ADDR)))
