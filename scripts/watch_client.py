"""Bleak client + frame toolkit for the Noise ColorFit Pro 6 Max (Creek SDK watch).

State after cloud session 5 (see docs/protocol.md section 3, docs/creek.proto):
  * KNOWN (exact): the protobuf payload schema, from NoiseFit's protobuf-lite classes
    (docs/creek.proto). This file embeds the few messages needed for decoding.
  * KNOWN: GATT roles. Service 0x0800: 0x0813 = notify (watch->phone),
    0x0814 = write-without-response (phone->watch).
  * KNOWN (session 5, blutter on Fitbeing 2.8.10, cross-checked on NoiseFit 5.4.8): the
    11-byte Creek header (HeadModel.modelToUint8List), the CmdType bytes, the full
    CmdIdMapper table, the fragmentation rule (CreekTransport.seedData) and the CRC
    routine (BlueTool.getCRC = CRC-16/XMODEM). Ordinary commands carry no CRC; a
    header-only request ends in two 0x00 bytes; watch->phone frames may end in 2 bytes
    that the SDK strips without checking (INFERRED to be a CRC, byte order unknown).
  * NOT verified against the real watch yet. The first live command is the read-only
    device-info request (CmdId.device, header-only, exactly what the app's
    FoundationCommand.getDeviceInfo sends). Everything that changes watch state stays
    behind --unsafe.

Modes:
  python scripts/watch_client.py scan
  python scripts/watch_client.py listen [--addr AA:BB:CC:DD:EE:FF] [--secs 60]
  python scripts/watch_client.py info   [--addr ...]           # GATT dump only
  python scripts/watch_client.py query device-info [--addr ...] # read-only request
  python scripts/watch_client.py decode <hex> [...] [--msg NAME] # offline
  python scripts/watch_client.py build <cmd> [--payload-hex H]   # offline, prints frames
  python scripts/watch_client.py selftest
  python scripts/watch_client.py --unsafe send <hex> [--secs 10]

Run `listen`/`query` with the phone's Bluetooth OFF first (one central at a time).
"""
import argparse, asyncio, struct, sys, time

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


# ---------------------------------------------------------------- checksum
def crc16_xmodem(data, init=0):
    """BlueTool.getCRC (Fitbeing @0x21bd108); getNewCRC is the same loop with a caller
    supplied init. Byte-swap / xor form of CRC-16/XMODEM (poly 0x1021, init 0, no
    reflection, no xorout). Check value over b"123456789" is 0x31C3."""
    crc = init
    for b in data:
        crc = ((crc & 0xFF00) >> 8) | ((crc & 0xFF) << 8)
        crc ^= b & 0xFF
        crc ^= (crc & 0xFF) >> 4
        crc ^= (crc << 12) & 0xFFFF
        crc ^= ((crc & 0xFF) << 5) & 0xFFFF
    return crc & 0xFFFF


checksum = crc16_xmodem


# ---------------------------------------------------------------- frame
# Header, 11 bytes (HeadModel.modelToUint8List; uint8ListToModel reads the same offsets):
#   0     cmdType   CMD_TYPE byte (0xC1 = start / single packet)
#   1     seq       rolling counter, pre-incremented, 1..0x7f then 0; +0x80 = resend
#   2     prioflag  8-bit flag field, app default 0x01 (bit names not recovered)
#   3     version   HeadModel field, app default 1 (name INFERRED)
#   4     cmdSub    CmdIdMapper.cmdIdToCoding()[0]
#   5     cmdGroup  CmdIdMapper.cmdIdToCoding()[1]
#   6..9  frameLen  u32 little-endian (BlueTool.int4ToList) = 11 + len(payload)
#   10    code      CodeType index 0..6; 0 = success, the app always sends 0
#   11..  payload   protobuf (docs/creek.proto)
HEADER_LEN = 11
CMD_TYPE = {"start": 0xC1, "middle": 0xC2, "end": 0xC3, "stopRequest": 0xCC, "stopReceive": 0xCD}
CMD_TYPE_NAMES = {v: k for k, v in CMD_TYPE.items()}

# CmdIdMapper._map: CmdId name -> (header byte 4, header byte 5). 141 entries, identical
# in Fitbeing 2.8.10 and NoiseFit 5.4.8. Request/reply message per id: docs/protocol.md.
CMD_IDS = {
    "device": (0, 1), "time": (0, 2), "user": (0, 3), "language": (0, 4), "binding": (0, 5),
    "health": (0, 14), "healthSync": (1, 14), "sensor": (0, 33), "log": (0, 32), "alarm": (0, 7),
    "disturb": (0, 8), "disturbNew": (1, 8), "screen": (0, 9), "monitor": (0, 10),
    "sleepMonitor": (0, 11), "waterMonitor": (0, 12), "standing": (0, 13), "menstrual": (0, 15),
    "update": (0, 16), "music": (0, 17), "weather": (0, 18), "messageType": (0, 19),
    "messageApp": (1, 19), "messageOnOff": (2, 19), "messageStatus": (3, 19),
    "messageName": (4, 19), "messageReply": (5, 19), "messageSeedReply": (6, 19), "call": (0, 20),
    "callReminder": (1, 20), "callState": (2, 20), "sportType": (0, 21), "sportSort": (1, 21),
    "sportSub": (2, 21), "sportIdentification": (3, 21), "sportHeartRate": (4, 21),
    "sportVo2": (6, 21), "sportLive": (7, 21), "sportControl": (8, 21), "sportGps": (5, 21),
    "watchDial": (0, 22), "schedule": (0, 23), "findPhone": (0, 24), "gesture": (0, 59),
    "card": (0, 26), "worldTime": (0, 27), "contacts": (0, 28), "contactsSOS": (0, 31),
    "mtu": (0, 34), "system": (0, 6), "event": (0, 29), "table": (0, 30), "appTable": (1, 30),
    "hotKey": (0, 35), "wtm": (0, 36), "focus": (0, 37), "alexa1": (0, 25), "alexa2": (1, 25),
    "alexa3": (2, 25), "alexa_alarm": (3, 25), "alexa_reminder": (4, 25), "alexa_timer": (5, 25),
    "alexa_weather": (6, 25), "alexa_notify": (7, 25), "voice_assistant": (0, 42),
    "voice_assistant_status": (1, 42), "voice_assistant_result": (2, 42),
    "voice_assistant_table": (3, 42), "voice_assistant_prompt": (5, 42), "alexa_config": (8, 25),
    "app": (0, 38), "track": (0, 39), "skill": (0, 43), "skillTime": (1, 43),
    "skillStopwatch": (2, 43), "skillNapTimer": (3, 43), "skillWeather": (4, 43),
    "skillMusic": (5, 43), "skillAppList": (7, 43), "skillCall": (6, 43),
    "prescriptionConfig": (0, 44), "prescriptionRecord": (1, 44), "applets": (0, 40),
    "http": (0, 41), "alipay": (0, 45), "morning": (0, 46), "appSleep": (0, 47),
    "sleepScore": (1, 47), "waterAssistant": (0, 48), "pspKey": (0, 49), "watchSensor": (0, 50),
    "localMusic": (0, 51), "font": (0, 52), "watchDirection": (0, 53), "calendar": (0, 55),
    "healthSnap": (0, 56), "healthMeasure": (0, 54), "sportCourse": (9, 21), "geo": (0, 58),
    "ringReminder": (1, 54), "motionRecognition": (2, 54), "watchReminderSwitch": (3, 54),
    "activeOta": (0, 60), "voice_assistant_dial": (4, 42), "medicineRemind": (0, 62),
    "bloodPressure": (0, 61), "cardioFitness": (0, 57), "trainingLoad": (0, 63),
    "volumeAdjust": (0, 64), "exerciseAction": (11, 21), "totalMileage": (10, 21),
    "ringAlarm": (4, 54), "qrCodeList": (0, 65), "hydrateAssistant": (0, 67),
    "hydrateAssistantSet": (1, 67), "healthRealtime": (0, 68), "healthRealtimeData": (1, 68),
    "healthRealtimeQuery": (2, 68), "deviceStatus": (0, 69), "vitalityScore": (0, 70),
    "prayer": (0, 71), "irCalibrationButton": (5, 54), "motorPreview": (6, 54),
    "onekeyMeasure": (7, 54), "hydrateAssistantSupportType": (2, 67),
    "hydrateAssistantUpdateNotify": (3, 67), "voiceAssistantConfig": (9, 42),
    "voiceAssistantNotify": (10, 42), "voiceAssistantTranslationConfigNotify": (6, 42),
    "voiceAssistantTranslationResult": (7, 42), "voiceAssistantTranslationPlay": (8, 42),
    "offlineMap": (0, 72), "nfcCard": (0, 80), "fileTran": (0, 66), "exerciseAllSport": (12, 21),
    "exerciseTarget": (13, 21), "hrBroadcastSwitch": (0, 73), "routeMapSwitch": (0, 74),
    "passcode": (0, 76), "fifa": (0, 77), "sportAdjust": (14, 21),
}
CMD_ID_NAMES = {v: k for k, v in CMD_IDS.items()}

# Reply message per CmdId, for decoding (parsingData branches). Only ids embedded in SCHEMA.
REPLY_MSG = {"device": "protocol_device_info", "mtu": "protocol_connect_status_inquire_reply"}

_seq = 0


def next_seq():
    """Static counter in modelToUint8List: 0x7f wraps to 0, else +1 (first frame is 1)."""
    global _seq
    _seq = 0 if _seq == 0x7F else _seq + 1
    return _seq


def build_header(cmd, payload_len, seq, cmd_type="start", prioflag=0x01, version=1, code=0):
    sub, group = CMD_IDS[cmd]
    return bytes([CMD_TYPE[cmd_type], seq & 0xFF, prioflag, version, sub, group]) + \
        struct.pack("<I", HEADER_LEN + payload_len) + bytes([code])


def build_frame(cmd, payload=None, seq=None, **kw):
    """Logical frame as CreekTransport.seedData assembles it before fragmenting.

    payload=None is a header-only request (e.g. getDeviceInfo): frameLen = 11 and two
    bytes are appended, the CRC of an empty list, i.e. 00 00. With a protobuf payload
    (classes on _isSkipCrc's list, which covers the *_operate requests) the payload
    follows the header and nothing is appended."""
    seq = next_seq() if seq is None else seq
    if payload is None:
        return build_header(cmd, 0, seq, **kw) + b"\x00\x00"
    return build_header(cmd, len(payload), seq, **kw) + bytes(payload)


def tran_mtu_from_device(v):
    """tranMtu from protocol_connect_status_inquire_reply field 2 (getTranMtuSize)."""
    return 440 if v > 450 else (v - 10 if v > 180 else v - 2)


def fragment(frame, tran_mtu):
    """seedData's split. First write = header + payload[:tran_mtu-11] (tran_mtu bytes);
    each later write = [0xC2|0xC3, seq] + up to tran_mtu payload bytes; 0xC3 marks the
    last piece. SDK quirk kept: if the rest is an exact multiple of tran_mtu no 0xC3 is
    sent. Frames with len+2 <= tran_mtu go in one write."""
    if len(frame) + 2 <= tran_mtu:
        return [frame]
    seq = frame[1]
    out = [frame[:tran_mtu]]
    rest = frame[tran_mtu:]
    while rest:
        if len(rest) < tran_mtu:
            out.append(bytes([CMD_TYPE["end"], seq]) + rest)
            break
        out.append(bytes([CMD_TYPE["middle"], seq]) + rest[:tran_mtu])
        rest = rest[tran_mtu:]
    return out


def parse_header(data):
    if len(data) < HEADER_LEN:
        raise ValueError("short frame")
    sub, group = data[4], data[5]
    return {
        "cmdType": CMD_TYPE_NAMES.get(data[0], hex(data[0])),
        "seq": data[1] & 0x7F, "resend": bool(data[1] & 0x80),
        "prioflag": data[2], "version": data[3],
        "cmdId": CMD_ID_NAMES.get((sub, group), f"unknown({sub},{group})"),
        "cmdBytes": (sub, group),
        "frameLen": struct.unpack_from("<I", data, 6)[0],
        "code": data[10],
    }


def parse_frame(data):
    """Header dict + payload for one reassembled frame. Bytes beyond frameLen are kept as
    'trailer'; the SDK drops exactly 2 of them unchecked. Their CRC match is reported in
    both byte orders, as information only."""
    h = parse_header(data)
    n = h["frameLen"]
    h["payload"] = data[HEADER_LEN:n]
    trailer = data[n:]
    h["trailer"] = trailer.hex(" ")
    if len(trailer) == 2:
        c = crc16_xmodem(data[:n])
        h["trailer_crc"] = {"le": trailer == struct.pack("<H", c), "be": trailer == struct.pack(">H", c),
                            "le_payload": trailer == struct.pack("<H", crc16_xmodem(h["payload"])),
                            "be_payload": trailer == struct.pack(">H", crc16_xmodem(h["payload"]))}
    return h


class Reassembler:
    """CreekGlobalNotice: notifications whose byte 0 is a CMD_TYPE value are collected per
    seq & 0x7f; the first piece is kept whole, later pieces lose their 2-byte prefix; the
    frame is complete when the collected length equals frameLen (or frameLen + 2)."""

    def __init__(self):
        self.parts = {}

    def feed(self, data):
        if not data or data[0] not in CMD_TYPE_NAMES or len(data) < 2:
            return None
        key = data[1] & 0x7F
        if key not in self.parts or data[0] == CMD_TYPE["start"]:
            if len(data) < HEADER_LEN:
                return None
            self.parts[key] = bytearray(data)
        else:
            self.parts[key] += data[2:]
        buf = self.parts[key]
        want = struct.unpack_from("<I", buf, 6)[0]
        if len(buf) in (want, want + 2):
            del self.parts[key]
            return parse_frame(bytes(buf))
        return None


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


async def session(args, writes=(), dump=False, raw=False):
    """writes: logical Creek frames (fragmented to the link MTU) or, with raw=True,
    bytes written as-is."""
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

        reasm = Reassembler()

        def on_notify(_, d):
            d = bytes(d)
            log("NOTIFY", d)
            try:
                fr = reasm.feed(d)
            except (ValueError, struct.error) as e:
                print("    unparsed:", e)
                return
            if fr is not None:
                print("   ", {k: v for k, v in fr.items() if k != "payload"})
                msg = REPLY_MSG.get(fr["cmdId"])
                print(pb_pretty(fr["payload"], msg, 4))
        await c.start_notify(tx, on_notify)
        # ATT payload is mtu-3 and a continuation write is tran_mtu+2 bytes long.
        tran_mtu = max(20, c.mtu_size - 5)
        for frame in writes:
            if rx is None:
                sys.exit("no write characteristic (0x0814) on the vendor service")
            for piece in ([frame] if raw else fragment(frame, tran_mtu)):
                log("WRITE", piece, f"-> {rx.uuid[4:8]}")
                await c.write_gatt_char(rx, piece, response=False)
        await asyncio.sleep(args.secs)
        await c.stop_notify(tx)


# Read-only queries. device-info is byte-for-byte what FoundationCommand.getDeviceInfo
# sends (CmdId.device, start, code0, no body). Its reply, protocol_device_info, carries
# firmware (fields 2-4) and battery (field 11), so battery/firmware are the same request.
QUERIES = {"device-info": "device", "battery": "device", "firmware": "device"}


def read_frames(args):
    hexes = list(args.hex or [])
    if args.file:
        hexes += [ln.split("#")[0] for ln in open(args.file) if ln.split("#")[0].strip()]
    return [bytes.fromhex(h.replace(":", "").replace(" ", "")) for h in hexes]


def selftest():
    assert crc16_xmodem(b"123456789") == 0x31C3 and crc16_xmodem(b"") == 0
    assert crc16_xmodem(b"56789", crc16_xmodem(b"1234")) == 0x31C3   # getNewCRC chaining
    req = build_frame("device", None, seq=1)
    assert req.hex(" ") == "c1 01 01 01 00 01 0b 00 00 00 00 00 00", req.hex(" ")
    h = parse_header(req)
    assert h["cmdId"] == "device" and h["frameLen"] == 11 and h["cmdType"] == "start"
    mtu_req = build_frame("mtu", pb_encode([(1, 1)]), seq=1)
    assert mtu_req.hex(" ") == "c1 01 01 01 00 22 0d 00 00 00 00 08 01", mtu_req.hex(" ")
    assert crc16_xmodem(mtu_req) == 0x9926
    big = build_frame("watchDial", bytes(range(256)) * 2, seq=3)
    pieces = fragment(big, 170)
    assert [p[0] for p in pieces] == [0xC1, 0xC2, 0xC2, 0xC3] and len(pieces[0]) == 170
    r = Reassembler()
    done = [r.feed(p) for p in pieces]
    assert done[:-1] == [None] * 3 and done[-1]["payload"] == bytes(range(256)) * 2
    reply = build_header("device", 4, seq=5) + pb_encode([(2, 1), (3, 4)])
    reply += struct.pack("<H", crc16_xmodem(reply))
    fr = Reassembler().feed(reply)
    assert fr["cmdId"] == "device" and fr["trailer_crc"]["le"]
    assert len(CMD_IDS) == len(CMD_ID_NAMES) == 141
    assert tran_mtu_from_device(512) == 440 and tran_mtu_from_device(247) == 237
    print("selftest ok")
    print("device-info request:", req.hex(" "))
    print(pb_pretty(pb_encode([(2, 1), (3, 4), (11, [(3, 87)])]), "protocol_device_info"))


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
        if name == "send":
            s.add_argument("hex", help="raw bytes to write to 0x0814 (hex)")
        if name == "query":
            s.add_argument("what", choices=sorted(QUERIES))
    s = sub.add_parser("decode")
    s.add_argument("hex", nargs="*")
    s.add_argument("--file", help="text file, one hex notification per line ('#' comments)")
    s.add_argument("--msg", help="SCHEMA message name for the payload (default: by cmdId)")
    s = sub.add_parser("build")
    s.add_argument("name", choices=sorted(CMD_IDS))
    s.add_argument("--payload-hex", help="protobuf body; omit for a header-only request")
    s.add_argument("--seq", type=lambda x: int(x, 0), default=1)
    s.add_argument("--tran-mtu", type=int, default=237)
    args = p.parse_args()

    if args.cmd == "selftest":
        selftest()
    elif args.cmd == "scan":
        asyncio.run(scan(args))
    elif args.cmd == "decode":
        r = Reassembler()
        for d in read_frames(args):
            fr = r.feed(d)
            if fr is None:
                print("(partial or not a Creek command frame)", d.hex(" "))
                continue
            print({k: v for k, v in fr.items() if k != "payload"})
            print(pb_pretty(fr["payload"], args.msg or REPLY_MSG.get(fr["cmdId"]), 2))
    elif args.cmd == "build":
        body = None if args.payload_hex is None else bytes.fromhex(args.payload_hex)
        for piece in fragment(build_frame(args.name, body, seq=args.seq), args.tran_mtu):
            print(piece.hex(" "))
    elif args.cmd in ("listen", "info"):
        asyncio.run(session(args, dump=args.cmd == "info"))
    elif args.cmd == "query":
        asyncio.run(session(args, writes=[build_frame(QUERIES[args.what])]))
    else:  # send
        if not args.unsafe:
            sys.exit("refusing to send raw bytes without --unsafe (see docs/protocol.md)")
        asyncio.run(session(args, writes=[bytes.fromhex(args.hex)], raw=True))


if __name__ == "__main__":
    main()
