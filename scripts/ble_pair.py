"""Windows LE bond helper for the watch (WinRT, no bleak).

The watch keeps ONE encrypted LE bond. Every time this laptop pairs over BLE (needed for dfuture_client.py
subscribe/install), the iPhone's bond is evicted and NoiseFit shows "not paired / trying to reconnect" until the
phone forgets and re-pairs. Keep the laptop UNPAIRED between build sessions.

    python scripts/ble_pair.py status [ADDR]     bond + connection state as Windows sees it
    python scripts/ble_pair.py unpair [ADDR]     remove the laptop's LE bond (then the phone can own the watch)
    python scripts/ble_pair.py pair   [ADDR]     ConfirmOnly ceremony with encryption (fresh bond before a session)

Run from a directory without a local inspect.py (it shadows the stdlib and breaks the winrt import).
"""
import asyncio
import sys

from winrt.windows.devices.bluetooth import BluetoothLEDevice
from winrt.windows.devices.enumeration import (
    DevicePairingKinds, DevicePairingProtectionLevel, DevicePairingResultStatus,
    DeviceUnpairingResultStatus,
)

DEFAULT_ADDR = "AA:BB:CC:DD:EE:FF"


def addr_int(s):
    return int(s.replace(":", "").replace("-", ""), 16)


def names(enum_cls, value):
    for k in dir(enum_cls):
        if k.isupper() and getattr(enum_cls, k) == value:
            return k
    return str(value)


async def get_device(addr):
    dev = await BluetoothLEDevice.from_bluetooth_address_async(addr_int(addr))
    if dev is None:
        sys.exit("device %s not known to Windows (never paired/seen); it must be advertising" % addr)
    return dev


async def status(addr):
    dev = await get_device(addr)
    info = dev.device_information
    p = info.pairing
    print("name:", dev.name)
    print("connection:", names(type(dev.connection_status), dev.connection_status))
    print("is_paired:", p.is_paired, " can_pair:", p.can_pair)
    print("protection:", names(DevicePairingProtectionLevel, p.protection_level))
    dev.close()


async def unpair(addr):
    dev = await get_device(addr)
    p = dev.device_information.pairing
    if not p.is_paired:
        print("already unpaired")
    else:
        r = await p.unpair_async()
        print("unpair:", names(DeviceUnpairingResultStatus, r.status))
    dev.close()


async def pair(addr):
    dev = await get_device(addr)
    custom = dev.device_information.pairing.custom

    def on_req(sender, args):
        print("pairing kind:", names(DevicePairingKinds, args.pairing_kind))
        args.accept()

    tok = custom.add_pairing_requested(on_req)
    try:
        r = await custom.pair_async(
            DevicePairingKinds.CONFIRM_ONLY | DevicePairingKinds.CONFIRM_PIN_MATCH | DevicePairingKinds.DISPLAY_PIN,
            DevicePairingProtectionLevel.ENCRYPTION)
        print("pair:", names(DevicePairingResultStatus, r.status),
              "protection:", names(DevicePairingProtectionLevel, r.protection_level_used))
    finally:
        custom.remove_pairing_requested(tok)
        dev.close()


def main():
    if len(sys.argv) < 2 or sys.argv[1] not in ("status", "unpair", "pair"):
        sys.exit(__doc__)
    addr = sys.argv[2] if len(sys.argv) > 2 else DEFAULT_ADDR
    asyncio.run({"status": status, "unpair": unpair, "pair": pair}[sys.argv[1]](addr))


if __name__ == "__main__":
    main()
