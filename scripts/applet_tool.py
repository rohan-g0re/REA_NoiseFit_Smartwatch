#!/usr/bin/env python3
"""Bind, capability, program and dial tool for the Noise ColorFit Pro 6 Max (Creek SDK watch).

Builds on scripts/watch_client.py (frame header, fragmentation, reassembly, CRC). Evidence: the
session-6 reader notes (bind/caps E, upload C, dial package D, applets A) and docs/protocol.md
section 3. Tags in comments: [C] = read from the app's code, [I] = our inference/choice.
Nothing here has been checked against the real watch yet.

Only one BLE central can talk to the watch: turn the phone's Bluetooth OFF before any BLE command.

Subcommands
  bind     [--i-will-bind] [--auth | --pairing] [--pairing-confirm] [--bind-file F]
  caps
  programs [delete NAME --delete]
  dial-set NAME --set
  launch   APP --launch
  dial-pack <dir|zip> -o out.bin [--name N] [--pixel-order bgra|rgba]
  unpack   <file> [--out DIR] [--pixel-order bgra|rgba]
  dial-upload <file.bin> [--name NAME] [--send] [--set] [--prn N] [--tran-mtu N] [--no-inquire] [--app-quirks]
  selftest

Global flags (accepted before or after the subcommand)
  --addr MAC       watch address; default: first device whose name starts with "ColorFit Pro 6 Max".
  --timeout S      per-request reply timeout for ordinary commands (default 5; the app: 5 s).
  --retries N      sends per ordinary request (default 3, like the app's CreekRetry). Resends set the
                   resend bit (seq | 0x80) [I: recoverModelToUint8List; unverified].
  --step-timeout S bind reply and every file-transfer step (default 20; the app: 20 s, bind no retry).
  --secs S         extra seconds to keep listening after the last step (default 0).
  --seq-start N    seq byte of the first frame (default 1); then +1, 0x7f wraps to 0 (the app's rule).

Frames (shown with seq = 01; header = c1 seq 01 01 b4 b5 <frameLen u32 LE> 00, see protocol.md 3)
  device info      c1 01 01 01 00 01 0b 00 00 00 00 00 00                  header-only
  bind NORMAL      c1 01 01 01 00 05 11 00 00 00 00 08 01 10 00 18 00      {method NORMAL, flag REQUEST, phone ANDROID}
  bind --auth      c1 01 01 01 00 05 11 00 00 00 00 08 00 10 00 18 00      {method ENCRYPTED} (reconnect check)
  bind --pairing   c1 01 01 01 00 05 11 00 00 00 00 08 03 10 00 18 00      {method PAIRING_CODE} [I: app UI path]
  --pairing-confirm  payload 08 03 10 02 18 00 (method PAIRING_CODE, flag SUCCESS), sent in the same
                   session right after the watch shows the code (the app does this once the user accepts).
  function table   c1 01 01 01 00 1e 0b 00 00 00 00 00 00                  header-only
  app list         c1 01 01 01 00 26 0d 00 00 00 00 08 01                   NoiseFit only
  quick card       c1 01 01 01 00 1a 0d 00 00 00 00 08 01
  watch dial       c1 01 01 01 00 16 0d 00 00 00 00 08 00                   DIAL_OPERATE_TYPE_INQUIRE=0
  connect status   c1 01 01 01 00 22 0d 00 00 00 00 08 01                   tranMtu + PRN
  skill app list   c1 01 01 01 07 2b 0d 00 00 00 00 08 01
  min program      c1 01 01 01 00 28 0b 00 00 00 00 00 00   then, if no reply,
                   c1 01 01 01 00 28 0d 00 00 00 00 08 00   [I: the app never sends applets (0,40)]
  programs delete NAME --delete
                   payload 08 01 12 <len> NAME   e.g. "test": c1 01 01 01 00 28 13 00 00 00 00 08 01 12 04 74 65 73 74 [I]
  dial-set NAME --set
                   watchDial (0,22) payload 08 01 12 <len> NAME (DIAL_OPERATE_TYPE_SET=1; NAME incl. ".bin")
  launch APP --launch
                   skillAppList (7,43) payload 08 02 10 <app_list>, e.g. weather (24):
                   c1 01 01 01 07 2b 0f 00 00 00 00 08 02 10 18
  dial-upload --send   raw file-transfer frames on 0x0814, write-without-response, no C1 header:
                   D1 00 <u32 LE size> <u32 LE size> <u8 PRN> <UTF-8 name> 00     (name dropped if >= 64 chars)
                   D2 <seq> <chunk of tranMtu bytes>   x PRN, then wait for  D2 seq status <u32 off> <u32 crc>
                   D4 00 00 <u32 LE crc16_xmodem(file)>                          e.g. D4 00 00 CD AB 00 00
                   seq of D2 packet i in group g = (10*g + i) & 0xff, as the app does [C]; the watch ignores it [I].
  --set (dial-upload)  after success sends the dial-set frame above with the uploaded name.
  --prn N / --tran-mtu N  override PRN / chunk size (otherwise from the connect-status reply; dry-run
                   defaults 15 and 440). --no-inquire skips the device-info + connect-status inquiry.
  --app-quirks     replicate the app's D1 quirk: a 63-byte name gets a second 00 [C].
  --pixel-order    byte order of _8888/_0888 pixels: bgra (default, [I] LVGL little-endian) or rgba.

Write gating: bind needs --i-will-bind; dial-upload only transmits with --send (dry run otherwise);
programs delete needs --delete; dial-set needs --set; launch needs --launch. caps / programs list
only read. Bind tokens are saved to ~/.rea_watch_bind.json (override --bind-file).
"""
import argparse, asyncio, json, os, re, signal, struct, sys, tempfile, time, zipfile, zlib

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import watch_client as wc  # noqa: E402
from watch_client import (build_frame, fragment, Reassembler, parse_frame, pb_encode, pb_decode,  # noqa: E402,F401
                          pb_pretty, crc16_xmodem, CMD_IDS, find, pick_vendor_service, pick_chars,
                          tran_mtu_from_device, log)

HERE = os.path.dirname(os.path.abspath(__file__))
PROTO_PATH = os.path.join(HERE, "..", "docs", "creek.proto")
BIND_FILE = os.path.expanduser("~/.rea_watch_bind.json")
PHONE_BT_REMINDER = "reminder: phone Bluetooth must be OFF (the watch accepts one central at a time)"

# ================================================================ .proto parser + decoder
SCALARS_VARINT = {"int32", "int64", "uint32", "uint64", "bool", "sint32", "sint64"}


def parse_proto(text):
    """Tiny proto3 parser: top-level messages (fields, 'repeated') and enums. creek.proto is
    flat (no nesting, no oneof, no options), which is all this handles."""
    text = re.sub(r"/\*.*?\*/", "", re.sub(r"//[^\n]*", "", text), flags=re.S)
    msgs, enums = {}, {}
    for kind, name, body in re.findall(r"\b(message|enum)\s+(\w+)\s*\{([^{}]*)\}", text):
        if kind == "enum":
            vals = {}
            for k, v in re.findall(r"(\w+)\s*=\s*(-?\d+)\s*[;\[]", body):
                vals.setdefault(int(v), k)
            enums[name] = vals
        else:
            fields = {}
            for rep, typ, fname, num in re.findall(r"(repeated\s+|optional\s+)?([\w.]+)\s+(\w+)\s*=\s*(\d+)\s*;", body):
                fields[int(num)] = (fname, typ, rep.strip() == "repeated")
            msgs[name] = fields
    return msgs, enums


# Fallback when docs/creek.proto is missing: watch_client's embedded subset + the messages used here.
_KIND = {"u": "uint32", "b": "bytes", "s": "string"}
EMBEDDED_PROTO = """
message protocol_min_program_inquire_reply { min_program_operate_type operate = 1; uint32 formula_mode = 2;
  uint32 framework_version = 3; uint32 total_num = 4; uint32 used_num = 5; uint32 used_dial_num = 6;
  uint32 user_general_num = 7; uint32 total_size = 8; uint32 used_dial_size = 9; uint32 used_general_size = 10;
  uint32 enable_compress = 11; uint32 all_support_max_num = 12; repeated protocol_min_program_list_item list_item = 13; }
message protocol_min_program_list_item { min_program_type type = 1; uint32 version = 2; uint32 size = 3; bytes name = 4; }
message protocol_watch_dial_plate_inquire_reply { dial_operate_type operate = 1; uint32 formula_mode = 2;
  uint32 plate_version = 3; uint32 cloud_plate_num = 4; uint32 user_cloud_plate_num = 5; uint32 photo_plate_num = 6;
  uint32 user_photo_plate_num = 7; uint32 wallpaper_plate_num = 8; uint32 user_wallpaper_plate_num = 9;
  repeated protocol_watch_dial_plate_list_item list_item = 10; uint32 total_size = 11; uint32 user_cloud_size = 12;
  uint32 user_photo_size = 13; bytes now_show_plate_name = 14; uint32 enable_compress = 15; uint32 func_table = 16;
  uint32 plate_photo_pic_support_num = 17; uint32 all_plate_support_max = 18; uint32 video_play_length_max = 19; }
message protocol_watch_dial_plate_list_item { dial_type dial_type = 1; uint32 version = 2; uint32 dial_size = 3; bytes dial_name = 4; }
message protocol_skill_app_list_inquire_reply { operate_type operate = 1; uint32 func_table = 2; repeated app_list list = 3; }
message function_table { bool is_support = 1; uint32 cmd_id = 2; }
message protocol_function_table { function_table quick_card = 11; function_table app_list = 23; function_table app_func = 31;
  function_table ble_hid_pair = 62; }
enum min_program_operate_type { MINPROGRAM_OPERATE_TYPE_INQUIRE = 0; MINPROGRAM_OPERATE_TYPE_DELETE = 1; }
enum min_program_type { MINPROGRAM_TYPE_NULL = 0; MINPROGRAM_TYPE_GENERAL = 1; MINPROGRAM_TYPE_DIAL = 2; }
enum dial_operate_type { DIAL_OPERATE_TYPE_INQUIRE = 0; DIAL_OPERATE_TYPE_SET = 1; DIAL_OPERATE_TYPE_DELETE = 2; }
enum dial_type { DIAL_TYPE_NULL = 0; DIAL_TYPE_GENERAL = 1; DIAL_TYPE_PHOTO = 2; DIAL_TYPE_WALLPAPER = 3;
  DIAL_TYPE_CUSTOM = 4; DIAL_TYPE_GENERAL_AOD = 5; DIAL_TYPE_AOD = 6; }
enum app_list { APP_LIST_ACTIVITY = 0; APP_LIST_WORKOUT = 1; APP_LIST_HEARTRATE = 3; APP_LIST_SLEEP = 4;
  APP_LIST_TIMERS = 18; APP_LIST_STOPWATCH = 19; APP_LIST_WEATHER = 24; APP_LIST_MUSIC = 26; APP_LIST_SETTINGS = 29; }
"""


def load_schema(path=PROTO_PATH):
    if os.path.exists(path):
        with open(path, encoding="utf-8") as f:
            msgs, enums = parse_proto(f.read())
        src = os.path.normpath(path)
    else:
        msgs, enums = parse_proto(EMBEDDED_PROTO)
        for m, fields in wc.SCHEMA.items():
            msgs.setdefault(m, {t: (n, k[2:] if k[:2] == "e:" else k[4:] if k[:4] == "msg:" else _KIND[k], False)
                                for t, (n, k) in fields.items()})
        for e, vals in wc.ENUMS.items():
            enums.setdefault(e, dict(vals))
        src = "embedded fallback"
    # Fitbeing's systemAppMap has one value creek.proto (built from NoiseFit) lacks [C, A_applets.md].
    enums.setdefault("app_list", {}).setdefault(39, "APP_LIST_TRAINING_PLAN")
    return msgs, enums, src


MSGS, ENUMS, SCHEMA_SRC = load_schema()


def _varints(buf):
    out, i = [], 0
    while i < len(buf):
        v = s = 0
        while True:
            b = buf[i]; i += 1
            v |= (b & 0x7F) << s; s += 7
            if not b & 0x80:
                break
        out.append(v)
    return out


def _scalar(typ, wt, val):
    if typ == "bool":
        return bool(val)
    if typ in ("sint32", "sint64"):
        return (val >> 1) ^ -(val & 1)
    if typ in ("int32", "int64") and val >= 1 << 63:
        return val - (1 << 64)
    if typ == "float" and wt == 5:
        return struct.unpack("<f", struct.pack("<I", val))[0]
    if typ == "double" and wt == 1:
        return struct.unpack("<d", struct.pack("<Q", val))[0]
    if typ == "string" and wt == 2:
        return val.decode("utf-8", "replace")
    return val


def decode(buf, msg):
    """protobuf bytes -> dict keyed by creek.proto field names (repeated -> list; enums stay ints;
    unknown tags as '#N'). Returns None when the bytes are not clean protobuf."""
    fields = pb_decode(buf, max_tag=1 << 29)
    if fields is None:
        return None
    schema, out = MSGS.get(msg, {}), {}
    for tag, wt, val in fields:
        name, typ, rep = schema.get(tag, (f"#{tag}", "?", False))
        vals = [val]
        if typ in MSGS and wt == 2:
            sub = decode(val, typ)
            vals = [sub if sub is not None else val]
        elif wt == 2 and (typ in ENUMS or typ in SCALARS_VARINT):   # packed repeated
            vals = [_scalar(typ, 0, v) for v in _varints(val)]
        else:
            vals = [_scalar(typ, wt, val)]
        if rep:
            out.setdefault(name, []).extend(vals)
        else:
            out[name] = vals[0] if len(vals) == 1 else vals
    return out


def _show_bytes(b):
    try:
        s = b.decode("utf-8")
        if s and all(c.isprintable() for c in s):
            return repr(s)
    except UnicodeDecodeError:
        pass
    return b.hex(" ") if b else "''"


def render(d, msg, indent=2):
    """Pretty-print a decode() dict with enum names."""
    schema = {n: (t, r) for n, t, r in MSGS.get(msg, {}).values()}
    pad, lines = " " * indent, []
    for name, val in d.items():
        typ = schema.get(name, ("?", False))[0]
        for v in (val if isinstance(val, list) else [val]):
            if isinstance(v, dict) and typ == "function_table":     # one line per table entry
                lines.append(f"{pad}{name}: support={v.get('is_support', False)} cmd_id={v.get('cmd_id', 0)}")
            elif isinstance(v, dict):
                lines.append(f"{pad}{name} {{\n{render(v, typ, indent + 2)}\n{pad}}}")
            elif typ in ENUMS and isinstance(v, int):
                lines.append(f"{pad}{name} = {ENUMS[typ].get(v, v)}")
            elif isinstance(v, (bytes, bytearray)):
                lines.append(f"{pad}{name} = {_show_bytes(bytes(v))}")
            else:
                lines.append(f"{pad}{name} = {v!r}" if isinstance(v, str) else f"{pad}{name} = {v}")
    return "\n".join(lines) if lines else pad + "(empty message)"


REPLY_MSG = {  # docs/protocol.md 3d: cmdId -> reply class parsed by parsingData [C]
    "table": "protocol_function_table", "app": "protocol_app_list_inquire_reply",
    "card": "protocol_quick_card_inquire_reply", "applets": "protocol_min_program_inquire_reply",
    "watchDial": "protocol_watch_dial_plate_inquire_reply", "mtu": "protocol_connect_status_inquire_reply",
    "binding": "protocol_bind_reply", "device": "protocol_device_info",
    "skillAppList": "protocol_skill_app_list_inquire_reply",
}

# ================================================================ request payloads
BIND_ENCRYPTED, BIND_NORMAL, BIND_PAIRING_CODE = 0, 1, 3
FLAG_REQUEST, FLAG_FAILED, FLAG_SUCCESS, FLAG_BOUND, FLAG_SAVE, FLAG_ACCOUNT, FLAG_CHARGE = range(7)


def p_bind(method, flag=FLAG_REQUEST):
    return pb_encode([(1, method), (2, flag), (3, 0)])        # bind_phone ANDROID hard-coded by the app [C]


P_INQ1 = pb_encode([(1, 1)])          # operate_type INQUIRE = 1
P_INQ0 = pb_encode([(1, 0)])          # dial / min-program INQUIRE = 0, sent explicitly


def p_min_delete(*names):
    return pb_encode([(1, 1)] + [(2, n.encode()) for n in names])


def p_dial_set(name):
    return pb_encode([(1, 1), (2, name.encode())])           # DIAL_OPERATE_TYPE_SET = 1


def p_app_jump(app):
    return pb_encode([(1, 2), (2, app)])                      # operate SET = 2, app_type


class Seq:
    """The app's header seq rule: first frame = start, then +1, 0x7f wraps to 0."""

    def __init__(self, start=1):
        self.cur = None
        self.start = start & 0x7F

    def next(self):
        self.cur = self.start if self.cur is None else (0 if self.cur == 0x7F else self.cur + 1)
        return self.cur


# ================================================================ BLE link
UPLOAD_TYPES = set(range(0xD1, 0xD9))


class Link:
    def __init__(self, args):
        self.args, self.seq = args, Seq(args.seq_start)
        self.frames, self.uploads = asyncio.Queue(), asyncio.Queue()
        self.reasm = Reassembler()

    async def __aenter__(self):
        from bleak import BleakClient
        print(PHONE_BT_REMINDER, flush=True)
        dev = await find(self.args.addr)
        if not dev:
            sys.exit("watch not found (phone still connected? one central only)")
        self.address = dev.address
        self.client = BleakClient(dev, timeout=30)
        await self.client.connect()
        c = self.client
        svc = pick_vendor_service(c)
        if not svc:
            await c.disconnect(); sys.exit("no vendor data service (0x0800)")
        self.tx, self.rx = pick_chars(svc)
        if not self.tx or not self.rx:
            await c.disconnect(); sys.exit("notify 0x0813 / write 0x0814 not found")
        self.link_mtu = c.mtu_size
        self.tran_mtu = max(20, self.link_mtu - 5)      # until connect_status tells us [protocol.md 3c]
        print(f"CONNECT {dev.address} att_mtu={self.link_mtu} svc={svc.uuid[4:8]} "
              f"tx={self.tx.uuid[4:8]} rx={self.rx.uuid[4:8]}", flush=True)
        loop = asyncio.get_running_loop()
        await c.start_notify(self.tx, lambda _, d: loop.call_soon_threadsafe(self._on_notify, bytes(d)))
        return self

    async def __aexit__(self, *exc):
        if self.args.secs:
            await asyncio.sleep(self.args.secs)
        try:
            await self.client.stop_notify(self.tx)
        finally:
            await self.client.disconnect()

    def _on_notify(self, d):
        log("NOTIFY", d if len(d) <= 64 else d[:64], "" if len(d) <= 64 else f"... ({len(d)} bytes)")
        if d and d[0] in UPLOAD_TYPES:
            self.uploads.put_nowait(d)
            return
        try:
            fr = self.reasm.feed(d)
        except (ValueError, struct.error) as e:
            print("    unparsed:", e)
            return
        if fr is not None:
            self.frames.put_nowait(fr)

    async def write(self, data, note=""):
        log("WRITE", data if len(data) <= 48 else data[:48], note or ("" if len(data) <= 48 else f"... ({len(data)} bytes)"))
        await self.client.write_gatt_char(self.rx, data, response=False)

    async def request(self, cmd, payload=None, timeout=None, retries=None, label=""):
        """Send one command frame; return the first reassembled reply frame with the same cmdId."""
        timeout = timeout or self.args.timeout
        retries = retries or self.args.retries
        seq = self.seq.next()
        for attempt in range(retries):
            frame = build_frame(cmd, payload, seq=seq | (0x80 if attempt else 0))
            print(f"--> {label or cmd}" + (f" (resend {attempt})" if attempt else ""), flush=True)
            for piece in fragment(frame, self.tran_mtu):
                await self.write(piece)
            end = time.monotonic() + timeout
            while (left := end - time.monotonic()) > 0:
                try:
                    fr = await asyncio.wait_for(self.frames.get(), left)
                except asyncio.TimeoutError:
                    break
                if fr["cmdId"] == cmd:
                    show_frame(fr)
                    return fr
                print(f"    (unrelated frame {fr['cmdId']} code={fr['code']} ignored)")
                show_frame(fr)
        print(f"    no {cmd} reply after {retries} x {timeout:g} s")
        return None

    async def wait_upload(self, typ, timeout):
        end = time.monotonic() + timeout
        while (left := end - time.monotonic()) > 0:
            try:
                d = await asyncio.wait_for(self.uploads.get(), left)
            except asyncio.TimeoutError:
                return None
            if d[0] == typ:
                return d
            print(f"    (upload reply {d[0]:02X} while waiting for {typ:02X}, ignored)")
        return None

    def drain_uploads(self):
        while not self.uploads.empty():
            self.uploads.get_nowait()


def show_frame(fr):
    msg = REPLY_MSG.get(fr["cmdId"])
    print(f"    <-- {fr['cmdId']} seq={fr['seq']} code={fr['code']} len={len(fr['payload'])}"
          + ("" if fr["code"] == 0 else "  (code != 0: the app treats this as failure)"))
    d = decode(fr["payload"], msg) if fr["payload"] else {}
    print(render(d, msg, 6) if d is not None else f"      <not protobuf: {fr['payload'].hex(' ')}>")
    fr["decoded"] = d or {}


def reply_dict(fr):
    return (fr or {}).get("decoded") or {}


# ================================================================ bind
BIND_FLAG_HELP = {
    FLAG_FAILED: "FAILED: the watch refused the bind. Retry; check the watch is on its pairing screen.",
    FLAG_BOUND: "BOUND: watch is bound to another phone: unbind/reset on watch or remove in that phone's app first.",
    FLAG_SAVE: "SAVE_DATA: not a success for a NORMAL request; the app treats it as failure.",
    FLAG_ACCOUNT: "ACCOUNT: account-bound flag; the app treats it as failure.",
    FLAG_CHARGE: "NEED_CHARGERING: put the watch on its charger and run bind again (app: BindError.NOTCHARGED).",
}


def load_bind_file(path):
    try:
        with open(path) as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


async def cmd_bind(a):
    if not a.i_will_bind:
        sys.exit("bind changes watch state (pairs it to this computer). Re-run with --i-will-bind.")
    method = BIND_ENCRYPTED if a.auth else BIND_PAIRING_CODE if a.pairing else BIND_NORMAL
    async with Link(a) as L:
        await L.request("device", None, label="device info (header-only)")
        fr = await L.request("binding", p_bind(method), timeout=a.step_timeout, retries=1,
                             label=f"bind_operate method={ENUMS['bind_method'].get(method)}")
        for rnd in range(2):            # at most one pairing-code round
            if fr is None:
                print("bind: no reply in time (the app disconnects here)."); return
            r = reply_dict(fr)
            if fr["code"] != 0:
                print(f"bind: header code {fr['code']} != 0 -> failure"); return
            if r.get("bind_method", 0) != method:
                print("note: reply bind_method differs from the request; the app ignores such replies.")
            flag, comp, code = r.get("bind_flag", 0), r.get("competent_data", b""), r.get("pairing_code", b"")
            if code and flag != FLAG_SUCCESS and rnd == 0:
                print(f"PAIRING CODE from watch: {_show_bytes(code)}"
                      + (f"  (competent_data {comp.hex()})" if comp else ""))
                if not a.pairing_confirm:
                    print("Compare it with the watch screen, then run again with --pairing --pairing-confirm "
                          "(sends method=PAIRING_CODE flag=SUCCESS: 08 03 10 02 18 00).")
                    return
                method = BIND_PAIRING_CODE
                fr = await L.request("binding", p_bind(BIND_PAIRING_CODE, FLAG_SUCCESS), timeout=a.step_timeout,
                                     retries=1, label="bind_operate pairing confirm (flag SUCCESS)")
                continue
            break
        if flag != FLAG_SUCCESS:
            print("bind result:", BIND_FLAG_HELP.get(flag, f"flag {flag}: treated as failure by the app")); return
        store = load_bind_file(a.bind_file)
        if method == BIND_ENCRYPTED:
            saved = store.get(L.address, {}).get("competent_data")
            if saved is None:
                print(f"auth: watch returned competent_data {comp.hex() or '(empty)'}; nothing saved to compare.")
            elif saved == comp.hex():
                print("auth: competent_data matches the saved token (authorization OK).")
            else:
                print(f"auth: MISMATCH saved={saved} watch={comp.hex()} (app: delete local bind + remove bond).")
            return
        print(f"BIND SUCCESS competent_data={comp.hex() or '(empty)'}")
        if comp:
            store[L.address] = {"competent_data": comp.hex(), "saved": time.strftime("%Y-%m-%dT%H:%M:%S"),
                                "bind_method": ENUMS["bind_method"].get(method, method)}
            with open(a.bind_file, "w") as f:
                json.dump(store, f, indent=2)
            print(f"saved to {a.bind_file} (replay with: bind --auth --i-will-bind)")
        # Mirror the app after SUCCESS: function table, then (after connect) connect_status.
        t = reply_dict(await L.request("table", None, label="function table (header-only)"))
        if (t.get("ble_hid_pair") or {}).get("is_support"):
            print("note: ble_hid_pair is supported; the app now also creates an OS-level BLE bond "
                  "(BluetoothDevice.pair). This tool does not.")
        await L.request("mtu", P_INQ1, label="connect_status inquire")


# ================================================================ caps / programs / set / launch
async def inquire_min_program(L):
    fr = await L.request("applets", None, retries=1, label="min_program inquire (header-only)")
    if fr is None:
        fr = await L.request("applets", P_INQ0, label="min_program inquire (explicit 08 00)")
    return fr


def prn_rule(dev, mtu):
    """CreekDeviceManger @0x224712c: ble_file_tran_prn only on JX_3085S (platform 3), else 15 [C]."""
    if dev.get("platform", 0) == 3 and mtu.get("ble_file_tran_prn"):
        return mtu["ble_file_tran_prn"]
    return 15


def print_program_list(mp, dial):
    if mp:
        print(f"min programs: framework_version={mp.get('framework_version', 0)} total={mp.get('total_num', 0)} "
              f"used={mp.get('used_num', 0)} dial={mp.get('used_dial_num', 0)} general={mp.get('user_general_num', 0)} "
              f"total_size={mp.get('total_size', 0)} compress={mp.get('enable_compress', 0)}")
        for it in mp.get("list_item", []):
            print(f"  {ENUMS['min_program_type'].get(it.get('type', 0))} v{it.get('version', 0)} "
                  f"{it.get('size', 0)} B  {_show_bytes(it.get('name', b''))}")
    if dial:
        print(f"dials: plate_version={dial.get('plate_version', 0)} showing={_show_bytes(dial.get('now_show_plate_name', b''))}"
              f" total_size={dial.get('total_size', 0)} max={dial.get('all_plate_support_max', 0)}")
        for it in dial.get("list_item", []):
            print(f"  {ENUMS['dial_type'].get(it.get('dial_type', 0), it.get('dial_type'))} v{it.get('version', 0)} "
                  f"{it.get('dial_size', 0)} B  {_show_bytes(it.get('dial_name', b''))}")


async def cmd_caps(a):
    async with Link(a) as L:
        dev = reply_dict(await L.request("device", None, label="device info"))
        await L.request("table", None, label="function table")
        await L.request("app", P_INQ1, label="app list inquire")
        await L.request("card", P_INQ1, label="quick card inquire")
        mp = reply_dict(await inquire_min_program(L))
        dial = reply_dict(await L.request("watchDial", P_INQ0, label="watch dial inquire"))
        mfr = await L.request("mtu", P_INQ1, label="connect_status inquire")
        await L.request("skillAppList", P_INQ1, label="skill app list inquire")
        mtu = reply_dict(mfr)
    print("\n== summary ==  (schema:", SCHEMA_SRC + ")")
    if dev:
        print(f"firmware {dev.get('major_version')}.{dev.get('minor_version')}.{dev.get('micro_version')} "
              f"platform={ENUMS.get('Platform', {}).get(dev.get('platform', 0))} bind_support="
              f"{ENUMS.get('bind_method_support', {}).get(dev.get('bind', 0))}")
    print_program_list(mp, dial)
    if mtu:
        v = mtu.get("get_tran_mtu_size", 0)
        print(f"get_tran_mtu_size={v} -> tranMtu={tran_mtu_from_device(v) if v else '?'}  "
              f"ble_file_tran_prn={mtu.get('ble_file_tran_prn')} -> upload PRN={prn_rule(dev, mtu)}")


async def cmd_programs(a):
    if a.action == "delete":
        if not a.name:
            sys.exit("programs delete NAME")
        if not a.delete:
            sys.exit(f"would send applets payload {p_min_delete(a.name).hex(' ')}; add --delete to really delete")
    async with Link(a) as L:
        if a.action == "delete":
            await L.request("applets", p_min_delete(a.name), label=f"min_program DELETE {a.name!r}")
        mp = reply_dict(await inquire_min_program(L))
        dial = reply_dict(await L.request("watchDial", P_INQ0, label="watch dial inquire"))
    print_program_list(mp, dial)


async def cmd_dial_set(a):
    if not a.set:
        sys.exit(f"would send watchDial payload {p_dial_set(a.name).hex(' ')}; add --set")
    async with Link(a) as L:
        await L.request("watchDial", p_dial_set(a.name), label=f"watch dial SET {a.name!r}")
        print_program_list(None, reply_dict(await L.request("watchDial", P_INQ0, label="watch dial inquire")))


def app_value(s):
    names = ENUMS.get("app_list", {})
    if s.isdigit():
        return int(s)
    key = s.upper().replace(" ", "_").replace("-", "_")
    for v, n in names.items():
        if n in (key, "APP_LIST_" + key):
            return v
    sys.exit(f"unknown app {s!r}; choose from: " + ", ".join(n[9:].lower() for n in names.values()))


async def cmd_launch(a):
    v = app_value(a.app)
    if not a.launch:
        sys.exit(f"would send skillAppList payload {p_app_jump(v).hex(' ')}; add --launch")
    async with Link(a) as L:
        await L.request("skillAppList", p_app_jump(v), label=f"skill app jump {ENUMS['app_list'].get(v, v)}")


# ================================================================ LZ4 block (pure Python)
def _lz4_len(out, v):
    out += b"\xff" * (v // 255)
    out.append(v % 255)


def lz4_compress(src):
    """Raw LZ4 block (what LZ4_compress_default emits; no frame, no size). Greedy hash matcher with
    the reference's skip acceleration. End-of-block rules: the last 5 bytes are literals, the last
    match starts >= 12 bytes before the end, inputs < 13 bytes are literal-only."""
    src = bytes(src)
    n, out, anchor = len(src), bytearray(), 0
    if n >= 13:
        limit, mlimit, table, i = n - 12, n - 5, {}, 0
        while i <= limit:
            key = src[i:i + 4]
            cand = table.get(key)
            table[key] = i
            if cand is None or i - cand > 0xFFFF:
                i += 1 + ((i - anchor) >> 6)
                continue
            # forward extension in growing chunks (slices compare in C)
            m, maxm, step = 4, mlimit - i, 8
            while m < maxm:
                s = min(step, maxm - m)
                if src[i + m:i + m + s] == src[cand + m:cand + m + s]:
                    m += s; step = min(step * 2, 4096)
                elif s == 1:
                    break
                else:
                    step = max(1, s // 2)
            while i > anchor and cand > 0 and src[i - 1] == src[cand - 1]:   # backward extension
                i -= 1; cand -= 1; m += 1
            lit, mlc = i - anchor, m - 4
            out.append((min(lit, 15) << 4) | min(mlc, 15))
            if lit >= 15:
                _lz4_len(out, lit - 15)
            out += src[anchor:i]
            out += struct.pack("<H", i - cand)
            if mlc >= 15:
                _lz4_len(out, mlc - 15)
            i += m; anchor = i
            if i - 2 <= limit:
                table[src[i - 2:i + 2]] = i - 2
    lit = n - anchor
    out.append(min(lit, 15) << 4)
    if lit >= 15:
        _lz4_len(out, lit - 15)
    out += src[anchor:]
    return bytes(out)


def lz4_decompress(src, size=None):
    out, i, n = bytearray(), 0, len(src)
    while i < n:
        t = src[i]; i += 1
        ll = t >> 4
        if ll == 15:
            while True:
                b = src[i]; i += 1; ll += b
                if b != 255:
                    break
        out += src[i:i + ll]; i += ll
        if i >= n:
            break
        off = src[i] | src[i + 1] << 8; i += 2
        ml = t & 15
        if ml == 15:
            while True:
                b = src[i]; i += 1; ml += b
                if b != 255:
                    break
        ml += 4
        if not 0 < off <= len(out):
            raise ValueError(f"lz4: bad offset {off} at {i}")
        start = len(out) - off
        if off >= ml:
            out += out[start:start + ml]
        else:
            pat = bytes(out[start:])
            out += (pat * (ml // off + 1))[:ml]
    if size is not None and len(out) != size:
        raise ValueError(f"lz4: got {len(out)} bytes, expected {size}")
    return bytes(out)


# ================================================================ images (stdlib PNG/BMP, RGBA internal)
def _paeth(a, b, c):
    p = a + b - c
    pa, pb, pc = abs(p - a), abs(p - b), abs(p - c)
    return a if pa <= pb and pa <= pc else (b if pb <= pc else c)


def png_decode(data):
    """-> (w, h, RGBA bytearray). Color types 0,2,3,4,6; depth 1/2/4/8 (gray/palette), 8/16 otherwise."""
    if data[:8] != b"\x89PNG\r\n\x1a\n":
        raise ValueError("not a PNG")
    i, idat, plte, trns = 8, bytearray(), None, None
    while i < len(data):
        ln, typ = struct.unpack_from(">I4s", data, i)
        body = data[i + 8:i + 8 + ln]; i += 12 + ln
        if typ == b"IHDR":
            w, h, depth, ct, _, _, inter = struct.unpack(">IIBBBBB", body)
        elif typ == b"PLTE":
            plte = body
        elif typ == b"tRNS":
            trns = body
        elif typ == b"IDAT":
            idat += body
        elif typ == b"IEND":
            break
    if inter:
        raise ValueError("interlaced PNG not supported; re-save without interlace")
    ch = {0: 1, 2: 3, 3: 1, 4: 2, 6: 4}[ct]
    bpp = max(1, ch * depth // 8)
    stride = (w * ch * depth + 7) // 8
    raw = zlib.decompress(bytes(idat))
    prev, rows, p = bytearray(stride), [], 0
    for _ in range(h):
        f = raw[p]; line = bytearray(raw[p + 1:p + 1 + stride]); p += 1 + stride
        if f == 1:
            for x in range(bpp, stride):
                line[x] = (line[x] + line[x - bpp]) & 255
        elif f == 2:
            line = bytearray((a + b) & 255 for a, b in zip(line, prev))
        elif f == 3:
            for x in range(stride):
                line[x] = (line[x] + ((line[x - bpp] if x >= bpp else 0) + prev[x]) // 2) & 255
        elif f == 4:
            for x in range(stride):
                a = line[x - bpp] if x >= bpp else 0
                c = prev[x - bpp] if x >= bpp else 0
                line[x] = (line[x] + _paeth(a, prev[x], c)) & 255
        elif f != 0:
            raise ValueError(f"bad PNG filter {f}")
        rows.append(line); prev = line
    out = bytearray(w * h * 4)
    for y, line in enumerate(rows):
        o = y * w * 4
        if depth == 16:                               # keep the high byte of each sample
            line = line[0::2]
        if depth < 8:                                 # unpack sub-byte samples
            per, mask = 8 // depth, (1 << depth) - 1
            line = bytearray((line[k // per] >> (8 - depth * (k % per + 1))) & mask for k in range(w))
            if ct == 0:
                line = bytearray(v * 255 // mask for v in line)
        if ct == 6:
            out[o:o + w * 4] = line[:w * 4]
            continue
        dst = out[o:o + w * 4]
        if ct == 2:
            dst[0::4], dst[1::4], dst[2::4] = line[0:w * 3:3], line[1:w * 3:3], line[2:w * 3:3]
            dst[3::4] = b"\xff" * w
            if trns and len(trns) == 6:
                key = bytes(trns[1::2]) if depth == 8 else bytes(trns[0::2])   # u16 samples
                for x in range(w):
                    if dst[4 * x:4 * x + 3] == key:
                        dst[4 * x + 3] = 0
        elif ct in (0, 4):
            g = line[:w] if ct == 0 else line[0:2 * w:2]
            dst[0::4] = dst[1::4] = dst[2::4] = bytes(g)
            dst[3::4] = bytes(line[1:2 * w:2]) if ct == 4 else b"\xff" * w
            if ct == 0 and trns:
                kv = trns[0] if depth == 16 else trns[1] if depth == 8 else trns[1] * 255 // ((1 << depth) - 1)
                for x in range(w):
                    if g[x] == kv:
                        dst[4 * x + 3] = 0
        elif ct == 3:
            for x in range(w):
                k = line[x]
                dst[4 * x:4 * x + 3] = plte[3 * k:3 * k + 3]
                dst[4 * x + 3] = trns[k] if trns and k < len(trns) else 255
        out[o:o + w * 4] = dst
    return w, h, out


def png_encode(w, h, rgba):
    raw = b"".join(b"\x00" + bytes(rgba[y * w * 4:(y + 1) * w * 4]) for y in range(h))

    def chunk(t, b):
        return struct.pack(">I", len(b)) + t + b + struct.pack(">I", zlib.crc32(t + b) & 0xFFFFFFFF)
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 6, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(raw, 6)) + chunk(b"IEND", b""))


def _mask_shift(m):
    if not m:
        return 0, 0, 0
    s = (m & -m).bit_length() - 1
    return m, s, (m >> s).bit_length()


def bmp_decode(data):
    """BI_RGB 24/32 (and 16 = 555) and BI_BITFIELDS 16/32; bottom-up or top-down -> (w, h, RGBA)."""
    if data[:2] != b"BM":
        raise ValueError("not a BMP")
    off, hsz = struct.unpack_from("<I", data, 10)[0], struct.unpack_from("<I", data, 14)[0]
    w, h, _, bpp, comp = struct.unpack_from("<iiHHI", data, 18)
    top_down, h = h < 0, abs(h)
    stride = ((w * bpp + 31) // 32) * 4
    out = bytearray(w * h * 4)
    masks = None
    if comp == 3:                                     # BI_BITFIELDS
        mo = 54 if hsz >= 52 else 14 + hsz
        masks = list(struct.unpack_from("<III", data, mo))
        masks.append(struct.unpack_from("<I", data, 54 + 12)[0] if hsz >= 56 else 0)
    elif comp != 0:
        raise ValueError(f"BMP compression {comp} not supported")
    elif bpp == 16:
        masks = [0x7C00, 0x03E0, 0x001F, 0]
    elif bpp == 32:
        masks = None                                  # BI_RGB 32: B,G,R,X (alpha ignored) [I]
    for y in range(h):
        a0 = off + (y if top_down else h - 1 - y) * stride
        src = data[a0:a0 + stride]
        dst = out[y * w * 4:(y + 1) * w * 4]
        if bpp == 24 or (bpp == 32 and masks is None):
            n = bpp // 8
            dst[0::4], dst[1::4], dst[2::4] = src[2:w * n:n], src[1:w * n:n], src[0:w * n:n]
            dst[3::4] = b"\xff" * w
        elif bpp in (16, 32):
            fmt, n = ("<%dH" % w, 2) if bpp == 16 else ("<%dI" % w, 4)
            px = struct.unpack_from(fmt, src, 0)
            ms = [_mask_shift(m) for m in masks]
            for x, v in enumerate(px):
                for k, (m, s, bits) in enumerate(ms):
                    dst[4 * x + k] = (((v & m) >> s) * 255 // ((1 << bits) - 1)) if bits else 255
        else:
            raise ValueError(f"BMP {bpp}-bit not supported")
        out[y * w * 4:(y + 1) * w * 4] = dst
    return w, h, out


def bmp_encode24(w, h, rgba):
    """For selftest only: bottom-up BI_RGB 24-bit."""
    stride = (w * 3 + 3) & ~3
    rows = []
    for y in range(h - 1, -1, -1):
        r = bytearray(stride)
        src = rgba[y * w * 4:(y + 1) * w * 4]
        r[0:w * 3:3], r[1:w * 3:3], r[2:w * 3:3] = src[2::4], src[1::4], src[0::4]
        rows.append(bytes(r))
    body = b"".join(rows)
    return (b"BM" + struct.pack("<IHHI", 54 + len(body), 0, 0, 54)
            + struct.pack("<IiiHHIIiiII", 40, w, h, 1, 24, 0, len(body), 2834, 2834, 0, 0) + body)


def jpeg_size(data):
    i = 2
    while i < len(data) - 9:
        if data[i] != 0xFF:
            i += 1; continue
        mk, ln = data[i + 1], struct.unpack_from(">H", data, i + 2)[0]
        if mk in (0xC0, 0xC1, 0xC2, 0xC3, 0xC5, 0xC6, 0xC7, 0xC9, 0xCA, 0xCB, 0xCD, 0xCE, 0xCF):
            h, w = struct.unpack_from(">HH", data, i + 5)
            return w, h
        i += 2 + ln
    raise ValueError("JPEG without SOF")


def crop(w, h, rgba, W, H):
    """ImageTool.copyCrop(width, height) to the dial size, top-left origin [I]; only when larger."""
    nw, nh = min(w, W), min(h, H)
    if (nw, nh) == (w, h):
        return w, h, rgba
    return nw, nh, b"".join(bytes(rgba[y * w * 4:y * w * 4 + nw * 4]) for y in range(nh))


# ================================================================ dial package (DialTool.encode, lz4)
DIAL_MAGIC = b"\x21\x43\xA5\x5A"
CF_RGB565, CF_JPEG, CF_INDEX8, CF_RGB888, CF_ARGB8888 = 0x04, 0x07, 0x0A, 0x0C, 0x18
BPP = {CF_RGB565: 2, CF_RGB888: 3, CF_ARGB8888: 4}
CF_NAMES = {4: "RGB565", 7: "JPEG", 0x0A: "INDEX8", 0x0C: "RGB888", 0x18: "ARGB8888"}


def img_header(cf, w, h):
    return struct.pack("<I", cf | w << 10 | h << 21)        # LVGL-v8 lv_img_header_t layout [C]


def to_rgb565(rgba):
    n = len(rgba) // 4
    out = bytearray(2 * n)
    r, g, b = rgba[0::4], rgba[1::4], rgba[2::4]
    for k in range(n):                                    # truncation, little-endian [C LE; rounding I]
        v = (r[k] & 0xF8) << 8 | (g[k] & 0xFC) << 3 | b[k] >> 3
        out[2 * k] = v & 0xFF; out[2 * k + 1] = v >> 8
    return bytes(out)


def from_rgb565(px):
    n = len(px) // 2
    out = bytearray(4 * n)
    for k in range(n):
        v = px[2 * k] | px[2 * k + 1] << 8
        r, g, b = v >> 11, (v >> 5) & 63, v & 31
        out[4 * k:4 * k + 4] = bytes(((r << 3) | (r >> 2), (g << 2) | (g >> 4), (b << 3) | (b >> 2), 255))
    return out


def to_color(rgba, alpha, order):
    """_8888 (alpha) / _0888: byte order B,G,R(,A) by default [I], R,G,B(,A) with order='rgba'."""
    n, k = len(rgba) // 4, 4 if alpha else 3
    out = bytearray(n * k)
    first, last = (2, 0) if order == "bgra" else (0, 2)
    out[0::k], out[1::k], out[2::k] = rgba[first::4], rgba[1::4], rgba[last::4]
    if alpha:
        out[3::4] = rgba[3::4]
    return bytes(out)


def from_color(px, alpha, order):
    k = 4 if alpha else 3
    n = len(px) // k
    out = bytearray(n * 4)
    first, last = (2, 0) if order == "bgra" else (0, 2)
    out[first::4], out[1::4], out[last::4] = px[0::k], px[1::k], px[2::k]
    out[3::4] = px[3::4] if alpha else b"\xff" * n
    return out


def load_image(name, data):
    low = name.lower()
    if low.endswith(".png"):
        return png_decode(data)
    if low.endswith(".bmp"):
        return bmp_decode(data)
    raise ValueError(f"{name}: only .png/.bmp (or .jpg under _0565) are supported")


def encode_image(name, data, dial_wh, order, stats):
    base = os.path.basename(name)
    low = base.lower()
    if "_0008." in low:
        raise ValueError(f"{name}: _0008 (index8, native creek_index_convert) is not supported")
    if "_0565." in low and low.endswith((".jpg", ".jpeg")):
        w, h = jpeg_size(data)
        return img_header(CF_JPEG, w, h) + data            # raw JPEG, no lz4 [C]
    if not any(t in low for t in ("_8888.", "_0888.", "_0565.")):
        print(f"  warning: {name} has no _8888/_0888/_0565 tag -> zero-length entry [I]")
        return b""
    w, h, rgba = load_image(base, data)
    if dial_wh and (low.endswith(".bmp") or "preview" in low):
        w, h, rgba = crop(w, h, rgba, *dial_wh)
    if "_8888." in low:
        cf, px = CF_ARGB8888, to_color(rgba, True, order)
    elif "_0888." in low:
        cf, px = CF_RGB888, to_color(rgba, False, order)
    else:
        cf, px = CF_RGB565, to_rgb565(rgba)
    if w >= 2048 or h >= 2048:
        raise ValueError(f"{name}: {w}x{h} does not fit the 11-bit header fields")
    t0 = time.perf_counter()
    comp = lz4_compress(px)
    stats.append((base, w, h, CF_NAMES[cf], len(px), len(comp), time.perf_counter() - t0))
    return img_header(cf, w, h) + comp


def read_source(src):
    """dir or zip -> {relpath under firmware/: bytes}. Finds firmware/dial.json at any depth."""
    files = {}
    if zipfile.is_zipfile(src):
        z = zipfile.ZipFile(src)
        names = [n for n in z.namelist() if "__MACOSX" not in n]
        hits = sorted((n for n in names if n.endswith("firmware/dial.json")), key=len)
        if not hits:
            raise ValueError("zip has no firmware/dial.json")
        pre = hits[0][:-len("dial.json")]
        for n in names:
            if n.startswith(pre) and not n.endswith("/"):
                files[n[len(pre):]] = z.read(n)
    else:
        root = None
        for d, dirs, fs in os.walk(src):
            dirs[:] = sorted(x for x in dirs if x != "__MACOSX")
            if os.path.basename(d) == "firmware" and "dial.json" in fs:
                root = d; break
        if root is None:
            raise ValueError("no firmware/dial.json under " + src)
        for d, dirs, fs in os.walk(root):
            for f in fs:
                p = os.path.join(d, f)
                with open(p, "rb") as fh:
                    files[os.path.relpath(p, root).replace(os.sep, "/")] = fh.read()
    # FileTool.dialFileList filter [C] + AppleDouble files [I]
    return {k: v for k, v in files.items()
            if not any(s in k for s in (".DS_Store", ".lz4", "app_preview.png"))
            and not os.path.basename(k).startswith("._")}


def _fixed(s, n=30):
    return s.encode("utf-8")[:n].ljust(n, b"\0")


def dial_pack(src, name=None, order="bgra", verbose=True):
    files = read_source(src)
    dial = json.loads(files["dial.json"].decode("utf-8-sig"))
    m = re.match(r"(\d+)\s*[x*X]\s*(\d+)", str(dial.get("resolution_ratio", "")))
    dial_wh = (int(m.group(1)), int(m.group(2))) if m else None
    jsons = sorted(k for k in files if k.lower().endswith(".json") and k not in ("dial.json", "file.json"))
    jsons = ["dial.json"] + (["file.json"] if "file.json" in files else []) + jsons
    others = sorted(k for k in files if not k.lower().endswith(".json"))   # app: Directory.list order [I]
    order_list = jsons + others
    stats, blobs = [], []
    for k in order_list:
        blobs.append(files[k] if k in jsons else encode_image(k, files[k], dial_wh, order, stats))
    n = len(order_list)
    seen = {}
    for k in order_list:
        b = os.path.basename(k)
        if b in seen:
            print(f"  warning: duplicate basename {b} ({seen[b]} and {k})")
        seen[b] = k
        if len(b.encode()) > 30:
            print(f"  warning: name {b} longer than 30 bytes, truncated in the table")
    off, table = 44 + 38 * n, bytearray()
    for k, b in zip(order_list, blobs):
        table += _fixed(os.path.basename(k)) + struct.pack("<II", off, len(b))
        off += len(b)
    body = bytes(table) + b"".join(blobs)
    hname = name if name is not None else str(dial.get("name", ""))
    head = _fixed(hname) + DIAL_MAGIC + struct.pack("<BHHB", int(dial.get("dial_type", 1)) & 0xFF,
                                                    int(dial.get("dial_version", 1)) & 0xFFFF, n, 4)
    out = head + struct.pack("<I", zlib.crc32(body) & 0xFFFFFFFF) + body
    if verbose:
        tot = sum(s[6] for s in stats)
        print(f"dial {hname!r} type={dial.get('dial_type')} version={dial.get('dial_version')} "
              f"res={dial_wh} files={n} images={len(stats)} -> {len(out)} bytes; lz4 {tot:.2f} s")
        for s in sorted(stats, key=lambda s: -s[6])[:3]:
            print(f"  slowest: {s[0]} {s[1]}x{s[2]} {s[3]} {s[4]} -> {s[5]} B in {s[6]:.2f} s")
    return out


def dial_parse(blob):
    if blob[30:34] != DIAL_MAGIC:
        raise ValueError("bad dial magic")
    dtype, dver, n, comp = struct.unpack_from("<BHHB", blob, 34)
    crc = struct.unpack_from("<I", blob, 40)[0]
    ents = []
    for i in range(n):
        e = 44 + 38 * i
        o, s = struct.unpack_from("<II", blob, e + 30)
        ents.append((blob[e:e + 30].split(b"\0", 1)[0].decode("utf-8", "replace"), o, s))
    return dict(name=blob[:30].split(b"\0", 1)[0].decode("utf-8", "replace"), dial_type=dtype,
                dial_version=dver, count=n, compression=comp, crc=crc,
                crc_ok=crc == zlib.crc32(blob[44:]) & 0xFFFFFFFF, entries=ents)


def dial_image(data, comp, order="bgra"):
    """entry bytes -> (cf, w, h, RGBA or raw)."""
    hdr = struct.unpack_from("<I", data)[0]
    cf, w, h = hdr & 0x1F, (hdr >> 10) & 0x7FF, (hdr >> 21) & 0x7FF
    body = data[4:]
    if cf not in BPP:
        return cf, w, h, body
    px = lz4_decompress(body, w * h * BPP[cf]) if comp == 4 else body
    rgba = from_rgb565(px) if cf == CF_RGB565 else from_color(px, cf == CF_ARGB8888, order)
    return cf, w, h, rgba


# ================================================================ unpack
def hexdump(b, base=0):
    for i in range(0, len(b), 16):
        print(f"  {base + i:06x}  {b[i:i + 16].hex(' '):<47}  {''.join(chr(c) if 32 <= c < 127 else '.' for c in b[i:i + 16])}")


def cmd_unpack(a):
    with open(a.file, "rb") as f:
        blob = f.read()
    if len(blob) >= 44 and blob[30:34] == DIAL_MAGIC:
        d = dial_parse(blob)
        print(f"Creek dial: name={d['name']!r} dial_type={d['dial_type']} dial_version={d['dial_version']} "
              f"files={d['count']} compression={d['compression']} crc32={d['crc']:08x} "
              f"({'OK' if d['crc_ok'] else 'MISMATCH'}) size={len(blob)}")
        if a.out:
            os.makedirs(a.out, exist_ok=True)
        for name, o, s in d["entries"]:
            data = blob[o:o + s]
            line = f"  {o:8d} {s:8d}  {name}"
            if name.lower().endswith(".json") or s < 4:
                print(line)
                if a.out and s:
                    open(os.path.join(a.out, name), "wb").write(data)
                continue
            try:
                cf, w, h, px = dial_image(data, d["compression"], a.pixel_order)
            except ValueError as e:
                print(line, " ERROR", e); continue
            print(f"{line}  {CF_NAMES.get(cf, hex(cf))} {w}x{h}")
            if a.out:
                stem = os.path.splitext(name)[0]
                if cf in BPP:
                    open(os.path.join(a.out, stem + ".png"), "wb").write(png_encode(w, h, px))
                else:
                    open(os.path.join(a.out, stem + (".jpg" if cf == CF_JPEG else ".raw")), "wb").write(px)
        if a.out:
            print("wrote", a.out)
    elif blob[:4] == b"RES\x19":
        cnt = struct.unpack_from("<H", blob, 4)[0]
        print(f"Actions .res: {cnt} entries, header {blob[:16].hex(' ')}")
        for i in range(cnt):
            e = 16 + 16 * i
            o, lo, typ = struct.unpack_from("<IHB", blob, e)
            ln = lo | blob[e + 15] << 16
            nm = blob[e + 7:e + 15].split(b"\0", 1)[0].decode("latin-1")
            wh = struct.unpack_from("<HH", blob, o) if o + 4 <= len(blob) else (0, 0)
            print(f"  {i:3d} {nm:<8} type=0x{typ:02x} off={o} len={ln} w,h={wh[0]}x{wh[1]}")
    elif blob[:4] == b"PK\x03\x04":
        z = zipfile.ZipFile(a.file)
        names = z.namelist()
        for i in z.infolist():
            print(f"  {i.file_size:9d}  {i.filename}")
        dj = [n for n in names if n.endswith("firmware/dial.json") and "__MACOSX" not in n]
        print("dial source zip: build with  dial-pack", a.file, "-o X.bin  (" + dj[0] + ")" if dj
              else "no firmware/dial.json: not a dial source zip")
    elif blob[:4] == b"\xfa\xee\xeb\xde":
        print(f"Creek OTA package ({len(blob)} bytes), header:")
        hexdump(blob[:64])
        k = blob.find(b"\x5a\x87\x78\xa5")
        print(f"inner zephyr.bin magic 5a 87 78 a5 at offset {k:#x}" if k >= 0 else "no zephyr.bin magic found")
    else:
        print(f"unknown format ({len(blob)} bytes); first 64 bytes:")
        hexdump(blob[:64])


def cmd_dial_pack(a):
    t0 = time.perf_counter()
    out = dial_pack(a.src, a.name, a.pixel_order)
    with open(a.output, "wb") as f:
        f.write(out)
    print(f"wrote {a.output} ({len(out)} bytes, crc16_xmodem {crc16_xmodem(out):04x}) in {time.perf_counter() - t0:.1f} s")


# ================================================================ file upload (D1/D2/D4)
UP_STATUS = {0: "success", 1: "SVC handler is missing", 2: "SoftDevice has not been enabled", 3: "Internal Error",
             4: "No Memory for operation", 5: "Not found", 6: "Not supported", 7: "Invalid Parameter",
             8: "Invalid state", 9: "Invalid Length", 10: "Invalid Flags", 11: "Invalid Data",
             12: "Invalid Data size", 13: "Operation timed out", 14: "Null Pointer", 15: "Forbidden Operation"}


def d1_frame(size, prn, name, app_quirks=False):
    b = bytearray(b"\xD1\x00") + struct.pack("<IIB", size, size, prn & 0xFF)
    if len(name.encode("utf-16-le")) // 2 < 64:              # UTF-16 code units, like Dart String.length
        nb = name.encode("utf-8") + b"\0"
        if app_quirks and len(nb) == 64:
            nb += b"\0"                                     # @0x21be79c quirk [C]
        b += nb
    return bytes(b)


def d4_frame(data):
    return b"\xD4\x00\x00" + struct.pack("<I", crc16_xmodem(data))


def parse_up_reply(d):
    r = {"type": d[0], "seq": d[1] if len(d) > 1 else None, "status": d[2] if len(d) > 2 else 0}
    if len(d) > 6:
        r["offset"] = struct.unpack_from("<I", d, 3)[0]
    if len(d) > 10:
        r["crc"] = struct.unpack_from("<I", d, 7)[0] & 0xFFFF
    return r


def d2_groups(data, mtu, prn, start=0, g0=0):
    """Yield (group index, [(seq, packet bytes), ...], end offset) like middleUpFile [C]."""
    pos, g = start, g0
    while pos < len(data):
        pk = []
        for i in range(prn):
            chunk = data[pos:pos + mtu]
            if not chunk:
                break
            pk.append(((10 * g + i) & 0xFF, b"\xD2" + bytes([(10 * g + i) & 0xFF]) + chunk))
            pos += len(chunk)
        yield g, pk, pos
        g += 1


class Crc:
    """Running crc16 over data[:pos] (getNewCRC chaining) so each ack check is incremental."""

    def __init__(self, data):
        self.data, self.pos, self.val = data, 0, 0

    def upto(self, off):
        if off < self.pos:
            self.pos, self.val = 0, 0
        self.val = crc16_xmodem(self.data[self.pos:off], self.val)
        self.pos = off
        return self.val


def dry_run(data, name, mtu, prn, quirks):
    d1 = d1_frame(len(data), prn, name, quirks)
    print(f"[dry-run] tranMtu={mtu} PRN={prn} name={name!r}\n  TX {d1.hex(' ')}   ({len(d1)} B)\n  RX expect D1 xx 00")
    total, npk, crc = len(d1), 0, Crc(data)
    groups = list(d2_groups(data, mtu, prn))
    for g, pk, end in groups:
        if g < 2 or g >= len(groups) - 1:
            for s, p in pk[:2] + (pk[-1:] if len(pk) > 2 else []):
                print(f"  TX {p[:12].hex(' ')} ... ({len(p)} B, seq {s})")
            print(f"     ({len(pk)} packets in group {g})\n  RX expect D2 xx 00 {struct.pack('<I', end).hex(' ')} "
                  f"{struct.pack('<I', crc.upto(end)).hex(' ')}")
        elif g == 2:
            print("  ...")
        npk += len(pk); total += sum(len(p) for _, p in pk)
    d4 = d4_frame(data)
    total += len(d4)
    print(f"  TX {d4.hex(' ')}\n  RX expect D4 xx 00")
    print(f"summary: file {len(data)} B, crc16_xmodem {crc16_xmodem(data):04x}, {npk} D2 packets in {len(groups)} "
          f"groups, {npk + 2} writes, {total} bytes on air. Add --send to transmit.")


async def upload(L, data, name, mtu, prn, quirks, step):
    for attempt in range(1, 4):                                   # whole upload restarted up to 3x [C]
        print(f"== upload attempt {attempt}: {len(data)} B as {name!r}, tranMtu {mtu}, PRN {prn}; waiting 2 s")
        await asyncio.sleep(2)                                    # startUpFile CountdownTime(2) [C]
        L.drain_uploads()
        await L.write(d1_frame(len(data), prn, name, quirks), "D1 start")
        r = await L.wait_upload(0xD1, step)
        if r is None:
            print("   D1: no reply"); continue
        r = parse_up_reply(r)
        if r["status"]:
            print(f"   D1 refused: status {r['status']} {UP_STATUS.get(r['status'], '?')}"); return False
        crc, pos, g, ok, t0 = Crc(data), 0, 0, True, time.monotonic()
        while pos < len(data):
            gi, pk, end = next(d2_groups(data, mtu, prn, pos, g))
            for _, p in pk:
                await L.client.write_gatt_char(L.rx, p, response=False)
            raw = await L.wait_upload(0xD2, step)
            if raw is None:
                print(f"   D2 group {gi}: no ack"); ok = False; break
            r = parse_up_reply(raw)
            off = r.get("offset", -1)
            if r["status"]:
                print(f"   D2 status {r['status']} {UP_STATUS.get(r['status'], '?')}"); ok = False; break
            if not 0 <= off <= len(data) or crc.upto(off) != r.get("crc"):
                print(f"   D2 ack crc/offset mismatch: off={off} crc={r.get('crc')}"); ok = False; break
            if off != end:
                print(f"   D2 ack offset {off} != sent {end}; resuming from {off}")
            pos, g = off, g + 1
            print(f"   {pos}/{len(data)} ({100 * pos // len(data)}%) {pos / max(1e-3, time.monotonic() - t0):.0f} B/s",
                  flush=True)
        if not ok:
            continue
        await L.write(d4_frame(data), "D4 end")
        r = await L.wait_upload(0xD4, step)
        if r is None:
            print("   D4: no reply"); continue
        r = parse_up_reply(r)
        print(f"   D4 status {r['status']} {UP_STATUS.get(r['status'], '?')}")
        return r["status"] == 0
    print("upload failed after 3 attempts")
    return False


async def cmd_dial_upload(a):
    with open(a.file, "rb") as f:
        data = f.read()
    name = a.name or os.path.basename(a.file)
    if not name.endswith(".bin"):
        print("warning: the app names dials '<fileName>.bin'; the watch picks the kind from the extension [I]")
    if len(data) < 34 or data[30:34] != DIAL_MAGIC:
        print("warning: file has no Creek dial magic at 0x1E")
    if not a.send:
        dry_run(data, name, a.tran_mtu or 440, a.prn or 15, a.app_quirks)
        if a.set:
            print(f"(with --send, --set would then send watchDial payload {p_dial_set(name).hex(' ')})")
        return
    async with Link(a) as L:
        mtu, prn = 0, 50                                          # CreekUpload default PRN 50 [C]
        if not a.no_inquire:
            dev = reply_dict(await L.request("device", None, label="device info"))
            cs = reply_dict(await L.request("mtu", P_INQ1, label="connect_status inquire"))
            if cs.get("get_tran_mtu_size"):
                mtu = tran_mtu_from_device(cs["get_tran_mtu_size"])
                L.tran_mtu = mtu
            prn = prn_rule(dev, cs)
        mtu = a.tran_mtu or mtu or max(20, L.link_mtu - 5)
        prn = a.prn or prn
        if mtu + 2 > L.link_mtu - 3:
            print(f"warning: D2 write of {mtu + 2} B exceeds ATT MTU {L.link_mtu}; capping chunk to {L.link_mtu - 5}")
            mtu = L.link_mtu - 5
        ok = await upload(L, data, name, mtu, prn, a.app_quirks, a.step_timeout)
        print("UPLOAD", "OK" if ok else "FAILED")
        if ok and a.set:
            await L.request("watchDial", p_dial_set(name), label=f"watch dial SET {name!r}")
        print_program_list(None, reply_dict(await L.request("watchDial", P_INQ0, label="watch dial inquire")))


# ================================================================ selftest
def selftest():
    def fr(cmd, payload=None):
        return build_frame(cmd, payload, seq=1).hex(" ")
    exp = {
        "device": (fr("device"), "c1 01 01 01 00 01 0b 00 00 00 00 00 00"),
        "bind normal": (fr("binding", p_bind(BIND_NORMAL)), "c1 01 01 01 00 05 11 00 00 00 00 08 01 10 00 18 00"),
        "bind enc": (fr("binding", p_bind(BIND_ENCRYPTED)), "c1 01 01 01 00 05 11 00 00 00 00 08 00 10 00 18 00"),
        "table": (fr("table"), "c1 01 01 01 00 1e 0b 00 00 00 00 00 00"),
        "card": (fr("card", P_INQ1), "c1 01 01 01 00 1a 0d 00 00 00 00 08 01"),
        "watchDial": (fr("watchDial", P_INQ0), "c1 01 01 01 00 16 0d 00 00 00 00 08 00"),
        "mtu": (fr("mtu", P_INQ1), "c1 01 01 01 00 22 0d 00 00 00 00 08 01"),
        "app": (fr("app", P_INQ1), "c1 01 01 01 00 26 0d 00 00 00 00 08 01"),
        "minprog hdr": (fr("applets"), "c1 01 01 01 00 28 0b 00 00 00 00 00 00"),
        "minprog 08 00": (fr("applets", P_INQ0), "c1 01 01 01 00 28 0d 00 00 00 00 08 00"),
        "delete test": (fr("applets", p_min_delete("test")),
                        "c1 01 01 01 00 28 13 00 00 00 00 08 01 12 04 74 65 73 74"),
        "launch weather": (fr("skillAppList", p_app_jump(app_value("weather"))),
                           "c1 01 01 01 07 2b 0f 00 00 00 00 08 02 10 18"),
        "skill list": (fr("skillAppList", P_INQ1), "c1 01 01 01 07 2b 0d 00 00 00 00 08 01"),
        "D1": (d1_frame(0x1234, 15, "test.bin").hex(" "),
               "d1 00 34 12 00 00 34 12 00 00 0f 74 65 73 74 2e 62 69 6e 00"),
        "pair confirm": (p_bind(BIND_PAIRING_CODE, FLAG_SUCCESS).hex(" "), "08 03 10 02 18 00"),
        "dial set": (p_dial_set("a.bin").hex(" "), "08 01 12 05 61 2e 62 69 6e"),
    }
    for k, (got, want) in exp.items():
        assert got == want, f"{k}: {got} != {want}"
    # D4 per C_upload.md section 6: crc16 0xABCD -> D4 00 00 CD AB 00 00
    assert (b"\xD4\x00\x00" + struct.pack("<I", 0xABCD)).hex(" ") == "d4 00 00 cd ab 00 00"
    assert d4_frame(b"123456789") == bytes.fromhex("d4 00 00 c3 31 00 00")
    assert len(d1_frame(1, 15, "x" * 64)) == 11 and len(d1_frame(1, 15, "y" * 63, True)) == 11 + 65
    seqs = [s for _, pk, _ in d2_groups(bytes(5000), 440, 15) for s, _ in pk]
    assert seqs == list(range(12)) and len(list(d2_groups(bytes(20000), 440, 15))) == 4
    assert parse_up_reply(bytes.fromhex("d2 00 00 34 12 00 00 cd ab 00 00")) == \
        {"type": 0xD2, "seq": 0, "status": 0, "offset": 0x1234, "crc": 0xABCD}
    s = Seq(0x7E); assert [s.next() for _ in range(3)] == [0x7E, 0x7F, 0]
    # schema
    mp = MSGS["protocol_min_program_inquire_reply"]
    assert mp[3] == ("framework_version", "uint32", False) and mp[13][0] == "list_item" and mp[13][2]
    assert ENUMS["dial_operate_type"][1] == "DIAL_OPERATE_TYPE_SET" and ENUMS["app_list"][24] == "APP_LIST_WEATHER"
    rep = pb_encode([(3, 7), (4, 10), (13, [(1, 1), (2, 3), (3, 999), (4, b"calc")]), (13, [(1, 2), (4, b"d.bin")])])
    d = decode(rep, "protocol_min_program_inquire_reply")
    assert d["framework_version"] == 7 and [x["name"] for x in d["list_item"]] == [b"calc", b"d.bin"]
    assert decode(pb_encode([(3, b"\x18\x03")]), "protocol_skill_app_list_inquire_reply")["list"] == [24, 3]
    assert decode(pb_encode([(62, [(1, 1)])]), "protocol_function_table")["ble_hid_pair"]["is_support"] is True
    # lz4
    import random
    rnd = random.Random(1)
    samples = [b"", b"a", b"abcdefghijkl", b"a" * 13, bytes(rnd.getrandbits(8) for _ in range(5000)),
               b"0123456789abcdef" * 4000, bytes(rnd.choice(b"ab") for _ in range(20000)),
               bytes(100000), b"xy" * 30 + bytes(rnd.getrandbits(8) for _ in range(300)) + b"xy" * 30]
    for smp in samples:
        c = lz4_compress(smp)
        assert lz4_decompress(c, len(smp)) == smp, len(smp)
        if len(smp) >= 13:
            # end-of-block rules: final sequence is literal-only and >= 5 literals
            assert c[-min(len(c), 5):] == smp[-min(len(c), 5):]
    assert len(lz4_compress(bytes(100000))) < 500
    # images + dial round trip
    w, h = 10, 9
    rgba = bytearray()
    for y in range(h):
        for x in range(w):
            rgba += bytes((x * 25, y * 28, (x * y) & 255, 255 if x % 3 else 128))
    assert png_decode(png_encode(w, h, rgba)) == (w, h, rgba)
    bw, bh, brgba = bmp_decode(bmp_encode24(w, h, rgba))
    assert (bw, bh) == (w, h) and brgba[0::4] == rgba[0::4] and brgba[2::4] == rgba[2::4]
    with tempfile.TemporaryDirectory() as td:
        fw = os.path.join(td, "mydial", "firmware")
        os.makedirs(os.path.join(fw, "time"))
        dj = {"name": "selftest_dial", "dial_type": 1, "dial_version": 3, "resolution_ratio": "8x8"}
        open(os.path.join(fw, "dial.json"), "w").write(json.dumps(dj))
        open(os.path.join(fw, "file.json"), "w").write("{}")
        open(os.path.join(fw, "extra.json"), "w").write("[]")
        open(os.path.join(fw, "bg_0565.png"), "wb").write(png_encode(w, h, rgba))
        open(os.path.join(fw, "time", "t_8888.png"), "wb").write(png_encode(w, h, rgba))
        open(os.path.join(fw, "c_0888.png"), "wb").write(png_encode(w, h, rgba))
        open(os.path.join(fw, "preview_0565.bmp"), "wb").write(bmp_encode24(w, h, rgba))
        open(os.path.join(fw, "app_preview.png"), "wb").write(b"skip")
        open(os.path.join(fw, ".DS_Store"), "wb").write(b"skip")
        blob = dial_pack(os.path.join(td, "mydial"), verbose=False)
        zp = os.path.join(td, "z.zip")
        with zipfile.ZipFile(zp, "w") as z:
            z.writestr("__MACOSX/top/firmware/._dial.json", b"junk")
            for root, _, fs in os.walk(os.path.join(td, "mydial")):
                for f in fs:
                    z.write(os.path.join(root, f), os.path.relpath(os.path.join(root, f), td))
        assert dial_pack(zp, verbose=False) == blob
    p = dial_parse(blob)
    assert blob[:13] == b"selftest_dial" and blob[30:34] == DIAL_MAGIC and p["crc_ok"]
    assert struct.unpack_from("<I", blob, 40)[0] == zlib.crc32(blob[44:]) & 0xFFFFFFFF
    assert (p["dial_type"], p["dial_version"], p["count"], p["compression"]) == (1, 3, 7, 4)
    names = [e[0] for e in p["entries"]]
    assert names == ["dial.json", "file.json", "extra.json", "bg_0565.png", "c_0888.png", "preview_0565.bmp",
                     "t_8888.png"], names
    assert p["entries"][0][1] == 44 + 38 * 7 and blob[p["entries"][0][1]:][:len(json.dumps(dj))] == json.dumps(dj).encode()
    ents = {n: blob[o:o + s] for n, o, s in p["entries"]}
    cf, iw, ih, px = dial_image(ents["t_8888.png"], 4)
    assert (cf, iw, ih) == (CF_ARGB8888, w, h) and px == rgba
    assert struct.unpack_from("<I", ents["t_8888.png"])[0] == 0x18 | 10 << 10 | 9 << 21
    cf, iw, ih, px = dial_image(ents["c_0888.png"], 4)
    assert cf == CF_RGB888 and px[0::4] == rgba[0::4]
    cf, iw, ih, px = dial_image(ents["bg_0565.png"], 4)                # png: not cropped
    assert (cf, iw, ih) == (CF_RGB565, 10, 9) and from_rgb565(to_rgb565(rgba)) == px
    cf, iw, ih, _ = dial_image(ents["preview_0565.bmp"], 4)           # bmp/preview: cropped to 8x8
    assert (iw, ih) == (8, 8)
    raw = lz4_decompress(ents["t_8888.png"][4:], w * h * 4)
    assert raw[0:4] == bytes((rgba[2], rgba[1], rgba[0], rgba[3]))   # B,G,R,A default [I]
    print("selftest ok")


# ================================================================ CLI
def main():
    g = argparse.ArgumentParser(add_help=False)
    g.add_argument("--addr")
    g.add_argument("--timeout", type=float, default=5.0)
    g.add_argument("--retries", type=int, default=3)
    g.add_argument("--step-timeout", type=float, default=20.0)
    g.add_argument("--secs", type=float, default=0.0)
    g.add_argument("--seq-start", type=lambda x: int(x, 0), default=1)
    gs = argparse.ArgumentParser(add_help=False)          # same flags after the subcommand
    for act in g._actions:
        gs.add_argument(*act.option_strings, type=act.type, default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p = argparse.ArgumentParser(description=__doc__.split("\n")[0], parents=[g],
                                epilog="See the module docstring for exact bytes of every frame.")
    sub = p.add_subparsers(dest="cmd", required=True)

    def sp(name, **kw):
        return sub.add_parser(name, parents=[gs], **kw)
    s = sp("bind")
    s.add_argument("--i-will-bind", action="store_true")
    m = s.add_mutually_exclusive_group()
    m.add_argument("--auth", action="store_true", help="BIND_ENCRYPTED, compare competent_data with saved")
    m.add_argument("--pairing", action="store_true", help="BIND_PAIRING_CODE request")
    s.add_argument("--pairing-confirm", action="store_true")
    s.add_argument("--bind-file", default=BIND_FILE)
    sp("caps")
    s = sp("programs")
    s.add_argument("action", nargs="?", choices=["list", "delete"], default="list")
    s.add_argument("name", nargs="?")
    s.add_argument("--delete", action="store_true")
    s = sp("dial-set"); s.add_argument("name"); s.add_argument("--set", action="store_true")
    s = sp("launch"); s.add_argument("app"); s.add_argument("--launch", action="store_true")
    s = sp("dial-pack")
    s.add_argument("src"); s.add_argument("-o", "--output", required=True); s.add_argument("--name")
    s.add_argument("--pixel-order", choices=["bgra", "rgba"], default="bgra")
    s = sp("unpack")
    s.add_argument("file"); s.add_argument("--out")
    s.add_argument("--pixel-order", choices=["bgra", "rgba"], default="bgra")
    s = sp("dial-upload")
    s.add_argument("file"); s.add_argument("--name")
    for f in ("--send", "--set", "--no-inquire", "--app-quirks"):
        s.add_argument(f, action="store_true")
    s.add_argument("--prn", type=int); s.add_argument("--tran-mtu", type=int)
    sp("selftest")
    a = p.parse_args()
    if hasattr(signal, "SIGPIPE"):
        signal.signal(signal.SIGPIPE, signal.SIG_DFL)           # quiet when piped into head
    run = {"bind": cmd_bind, "caps": cmd_caps, "programs": cmd_programs, "dial-set": cmd_dial_set,
           "launch": cmd_launch, "dial-upload": cmd_dial_upload}
    if a.cmd == "selftest":
        selftest()
    elif a.cmd == "dial-pack":
        cmd_dial_pack(a)
    elif a.cmd == "unpack":
        cmd_unpack(a)
    elif a.cmd == "dial-upload" and not a.send:
        asyncio.run(cmd_dial_upload(a))
    else:
        asyncio.run(run[a.cmd](a))


if __name__ == "__main__":
    main()
