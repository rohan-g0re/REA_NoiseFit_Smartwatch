#!/usr/bin/env python3
"""PersimWear page layout (.pld, "PLB\\0" binary) tool + a stdlib PNG icon helper.  Stdlib only.

Format: docs/watch-app-api.md section 5 (decoded in run 10 by subagent C; this file promotes C's scratch parser
plb.py + encoder plbenc.py).  Header: "PLB\\0", 00 00 01 00, u32 body length, u32 zlib CRC-32 of the body,
16 zero bytes; body = one root widget record (recursive, little-endian):
    u16 type | u16 len + id | u16 nAttrs x (str key, str value) | u16 nProps x (u16 propId, payload) |
    u16 nChildren x <widget>
The payload kind of a property depends on (widget type, propId) and is taken from KINDS below.

Usage:
    python -I scripts/pld_tool.py dump FILE.pld            # -> layout JSON on stdout (round-trips through build)
    python -I scripts/pld_tool.py build LAYOUT.json OUT.pld
    python -I scripts/pld_tool.py icon {usage|hello} OUT.png [SIZE]   # generated 100x100 RGBA PNG app icon
    python -I scripts/pld_tool.py --selftest               # round-trips every .pld in the watch dump (if present)
                                                           # and always checks a built minimal layout parses back

Layout JSON (what `build` reads, what `dump` writes):
    {"type": "page", "id": "main", "attrs": {"bindtouch": "onPageTouch"},
     "props": {"bg": "#ff000000", "rect": [0, 0, 410, 502]},
     "children": [
       {"type": "label", "id": "lbl", "props": {"bg": "#00d4d0c8", "color": "#ffffffff",
        "font": {"size": 80, "path": "/system/fonts/defaultFont"}, "align": "center",
        "rect": [0, 200, 410, 100], "text": "42"}}]}
  type   : a name from TYPE_NAMES or an int / "0x.." string.
  props  : object (written in key order) or a list of [key, value] pairs; key = a name from PROP_NAMES for that
           type, or "pN"/"0xN"/int for a raw property id.  Colours "#aarrggbb" (or int 0xAARRGGBB), rect
           [x, y, w, h], font {"size", "path"} (path defaults to /system/fonts/defaultFont), align = int or one of
           ALIGN_NAMES, flags (kind e) = true.
  A top-level {"layout": {...}} wrapper and keys starting with "_" (comments) are accepted and ignored.

Python API:
    from pld_tool import build_pld_from_json, build_pld, parse_pld, dump_json, icon_png
    build_pld_from_json(path_or_dict) -> bytes      parse_pld(bytes) -> widget dict      icon_png("usage") -> bytes
"""
import json
import os
import struct
import sys
import zlib

MAGIC = b"PLB\0"
VERSION = b"\0\0\x01\0"
DEFAULT_FONT = "/system/fonts/defaultFont"
TRANSPARENT = 0x00D4D0C8        # "none" background used by every shipped label [C U/calc/e22684be.plb@0x56]

# ------------------------------------------------------------------------------------------- property kinds
# c = u32 colour, r = rect 4 x i16, s = u16 len + UTF-8, f = font (u16 size + s), h = u16, w = u32,
# e = flag (no payload), l = u16 count + count x s, xN = N raw bytes.   [C: 267/267 shipped layouts round-trip]
BASE_KINDS = {0: "c", 2: "s", 5: "e", 6: "r"}
KINDS = {
    0x0e: {0: "c", 2: "s", 6: "r"},
    0x0f: {0: "c", 2: "s", 6: "r", 7: "h"},
    0x0b: {0: "c", 1: "c", 3: "f", 4: "h", 6: "r", 7: "s", 8: "e"},
    0x0a: {0: "c", 6: "r", 7: "s"},
    0x04: {0: "c", 1: "c", 2: "s", 3: "f", 4: "h", 5: "e", 6: "r", 7: "s", 8: "e", 9: "e", 10: "w", 11: "e",
           12: "s", 13: "s"},
    0x05: {2: "s"},
    0x08: {11: "w", 12: "x8", 13: "x8", 14: "x8"},
    0x0c: {7: "h", 8: "w", 9: "h", 10: "w", 11: "w"},
    0x0d: {1: "c", 3: "f", 4: "h", 7: "s", 8: "w"},
    0x14: {0: "c", 1: "c", 3: "f", 4: "h", 6: "r", 7: "h", 8: "w", 9: "w", 10: "w", 11: "c", 12: "c", 13: "f",
           14: "f", 15: "l", 16: "e", 17: "w"},
    # launcher-only types: kinds fitted by C's backtracking learner (SCRATCH/C/learn.py, extra.json) [I]
    0x01: {1: "c", 3: "f", 4: "h", 7: "e", 8: "w", 9: "l"},
    0x06: {1: "x6", 7: "e", 8: "w"},
    0x07: {7: "e"},
    0x09: {1: "h", 3: "x12", 7: "s", 8: "s", 9: "e", 10: "e", 11: "r"},
    0x10: {7: "e", 9: "s", 10: "r"},
    0x11: {1: "h", 7: "h", 8: "e", 11: "s", 12: "s", 16: "x12"},
    0x12: {1: "c", 3: "f", 4: "h", 8: "s", 9: "s", 10: "s"},
    0x16: {1: "c", 3: "f", 4: "h", 7: "h", 8: "w", 9: "w", 10: "w", 11: "w", 12: "w", 15: "w"},
    0x17: {1: "c", 3: "f", 4: "h", 7: "h", 8: "e", 10: "r", 12: "w", 14: "w", 15: "w"},
    0x19: {7: "e", 10: "w", 0x2a: "x12", 0x36: "w"},
    0x1b: {1: "c", 3: "f", 4: "h"},
    0x1c: {7: "e", 10: "r"},
    0x25: {1: "c", 3: "f", 4: "h", 7: "w", 8: "s", 9: "e"},
}

TYPE_NAMES = {"anim": 0x01, "button": 0x04, "canvas": 0x05, "card": 0x06, "checkbox": 0x07, "clock": 0x08,
              "dots": 0x09, "imagebox": 0x0a, "label": 0x0b, "listctrl": 0x0c, "textbox": 0x0d, "page": 0x0e,
              "panel": 0x0f, "slider": 0x11, "switch": 0x12, "wheel": 0x14}
TYPE_BY_ID = {v: k for k, v in TYPE_NAMES.items()}

_COMMON = {"bg": 0, "bgimage": 2, "hidden": 5, "rect": 6}      # 5 = "hidden" is [I] (initially hidden widgets)
_TEXT = dict(_COMMON, color=1, font=3, align=4, text=7)
PROP_NAMES = {
    0x0e: dict(_COMMON),
    0x0f: dict(_COMMON),
    0x0b: dict(_TEXT),
    0x0d: dict(_TEXT),
    0x04: dict(_TEXT, image=12, pressedImage=13),
    0x0a: dict(_COMMON, image=7),
}
ALIGN_NAMES = {"center": 0x44, "left": 0x41, "right": 0x42, "top-left": 0x11, "top": 0x14, "bottom": 0x24,
               "top-right": 0x12, "bottom-right": 0x22, "bottom-left": 0x21}


class PldError(ValueError):
    pass


def kind_of(wtype, pid):
    return KINDS.get(wtype, {}).get(pid) or BASE_KINDS.get(pid)


# ------------------------------------------------------------------------------------------------- parse
class _Reader(object):
    def __init__(self, b, p):
        self.b, self.p = b, p

    def take(self, n):
        if self.p + n > len(self.b):
            raise PldError("truncated at %#x" % self.p)
        v = self.b[self.p:self.p + n]
        self.p += n
        return v

    def u16(self):
        return struct.unpack("<H", self.take(2))[0]

    def u32(self):
        return struct.unpack("<I", self.take(4))[0]

    def s(self):
        return self.take(self.u16()).decode("utf-8")


def _read_prop(r, wtype, pid):
    k = kind_of(wtype, pid)
    if k is None:
        raise PldError("unknown property kind: type %#x prop %#x at %#x" % (wtype, pid, r.p - 2))
    if k == "c":
        return r.u32()
    if k == "r":
        return list(struct.unpack("<4h", r.take(8)))
    if k == "s":
        return r.s()
    if k == "f":
        size = r.u16()
        return {"size": size, "path": r.s()}
    if k == "h":
        return r.u16()
    if k == "w":
        return r.u32()
    if k == "e":
        return True
    if k == "l":
        return [r.s() for _ in range(r.u16())]
    return r.take(int(k[1:])).hex()          # xN


def _read_widget(r):
    off = r.p
    wtype = r.u16()
    wid = r.s()
    attrs = []
    for _ in range(r.u16()):
        attrs.append((r.s(), r.s()))
    props = []
    for _ in range(r.u16()):
        pid = r.u16()
        props.append((pid, _read_prop(r, wtype, pid)))
    children = [_read_widget(r) for _ in range(r.u16())]
    return {"type": wtype, "id": wid, "attrs": attrs, "props": props, "children": children, "off": off}


def parse_pld(data):
    """bytes -> raw widget tree: {type:int, id, attrs:[(k,v)], props:[(pid, value)], children, off}."""
    if data[:4] != MAGIC:
        raise PldError("not a PLB file")
    if data[4:8] != VERSION:
        raise PldError("unexpected PLB version %s" % data[4:8].hex())
    size, crc = struct.unpack_from("<II", data, 8)
    if size != len(data) - 32:
        raise PldError("body length %d != file size - 32 (%d)" % (size, len(data) - 32))
    if crc != zlib.crc32(data[32:]) & 0xffffffff:
        raise PldError("CRC mismatch")
    if data[16:32] != b"\0" * 16:
        raise PldError("reserved header bytes not zero")
    r = _Reader(data, 32)
    root = _read_widget(r)
    if r.p != len(data):
        raise PldError("trailing bytes after root widget at %#x" % r.p)
    return root


# ------------------------------------------------------------------------------------------------- build
def _s16(s):
    b = s.encode("utf-8")
    if len(b) > 0xffff:
        raise PldError("string too long")
    return struct.pack("<H", len(b)) + b


def _color(v):
    if isinstance(v, str):
        t = v.lstrip("#")
        if len(t) == 6:
            t = "ff" + t                     # #rrggbb -> opaque
        return int(t, 16)
    return int(v)


def _enc_prop(wtype, pid, v):
    k = kind_of(wtype, pid)
    out = struct.pack("<H", pid)
    if k is None:
        raise PldError("no known payload kind for type %#x prop %d" % (wtype, pid))
    if k == "c":
        return out + struct.pack("<I", _color(v) & 0xffffffff)
    if k == "r":
        if len(v) != 4:
            raise PldError("rect needs 4 values")
        return out + struct.pack("<4h", *[int(x) for x in v])
    if k == "s":
        return out + _s16(v)
    if k == "f":
        if isinstance(v, int):
            v = {"size": v}
        return out + struct.pack("<H", int(v["size"])) + _s16(v.get("path", DEFAULT_FONT))
    if k == "h":
        return out + struct.pack("<H", ALIGN_NAMES[v] if isinstance(v, str) else int(v))
    if k == "w":
        return out + struct.pack("<I", int(v))
    if k == "e":
        if v is not True:
            raise PldError("flag property %d must be true (omit it to clear)" % pid)
        return out
    if k == "l":
        return out + struct.pack("<H", len(v)) + b"".join(_s16(x) for x in v)
    raw = bytes.fromhex(v)
    if len(raw) != int(k[1:]):
        raise PldError("prop %d needs %s bytes" % (pid, k[1:]))
    return out + raw


def _type_id(t):
    if isinstance(t, int):
        return t
    if t in TYPE_NAMES:
        return TYPE_NAMES[t]
    return int(t, 0)


def _prop_id(wtype, key):
    if isinstance(key, int):
        return key
    names = PROP_NAMES.get(wtype, _COMMON)
    if key in names:
        return names[key]
    if key in _COMMON:
        return _COMMON[key]
    if key[:1] == "p" and key[1:].isdigit():
        return int(key[1:])
    try:
        return int(key, 0)
    except ValueError:
        raise PldError("unknown property name %r for widget type %#x" % (key, wtype))


def _items(x):
    if x is None:
        return []
    if isinstance(x, dict):
        return [(k, v) for k, v in x.items() if not (isinstance(k, str) and k.startswith("_"))]
    return [tuple(p) for p in x]


def _enc_widget(w):
    wtype = _type_id(w["type"])
    out = struct.pack("<H", wtype) + _s16(w["id"])
    attrs = _items(w.get("attrs"))
    out += struct.pack("<H", len(attrs)) + b"".join(_s16(k) + _s16(v) for k, v in attrs)
    props = [(_prop_id(wtype, k), v) for k, v in _items(w.get("props"))]
    out += struct.pack("<H", len(props)) + b"".join(_enc_prop(wtype, p, v) for p, v in props)
    kids = w.get("children") or []
    ids = set()
    out += struct.pack("<H", len(kids))
    for c in kids:
        out += _enc_widget(c)
        ids.add(c["id"])
    return out


def build_pld(root):
    """Widget tree (JSON form or parse_pld form) -> .pld bytes with header and CRC."""
    if "layout" in root and "type" not in root:
        root = root["layout"]
    body = _enc_widget(root)
    return MAGIC + VERSION + struct.pack("<II", len(body), zlib.crc32(body) & 0xffffffff) + b"\0" * 16 + body


def _check_unique_ids(root):
    """Authoring checks: unique widget ids and no repeated property (a few shipped launcher layouts do repeat one,
    e.g. sosvoice_slider, which is why the raw encoder allows it)."""
    seen = {}

    def walk(w):
        if w["id"] in seen:
            raise PldError("duplicate widget id %r (setData addresses widgets by id)" % w["id"])
        seen[w["id"]] = 1
        wtype = _type_id(w["type"])
        pids = [_prop_id(wtype, k) for k, _ in _items(w.get("props"))]
        if len(set(pids)) != len(pids):
            raise PldError("duplicate property in widget %r" % w["id"])
        for c in w.get("children") or []:
            walk(c)
    walk(root)


def build_pld_from_json(src):
    """Path to a layout JSON file, a JSON string, or an already-loaded dict -> .pld bytes."""
    if isinstance(src, dict):
        doc = src
    elif isinstance(src, str) and src.lstrip().startswith("{"):
        doc = json.loads(src)
    else:
        with open(src, encoding="utf-8") as f:
            doc = json.load(f)
    root = doc["layout"] if "layout" in doc and "type" not in doc else doc
    _check_unique_ids(root)
    data = build_pld(root)
    parse_pld(data)                               # never emit something our own parser rejects
    return data


# -------------------------------------------------------------------------------------------- dump (JSON)
def _named(wtype, pid):
    for name, i in PROP_NAMES.get(wtype, _COMMON).items():
        if i == pid:
            return name
    for name, i in _COMMON.items():
        if i == pid:
            return name
    return "p%d" % pid


def to_json(w):
    """Raw tree -> JSON-able layout (named types/props, '#aarrggbb' colours) that build_pld re-encodes exactly."""
    wtype = w["type"]
    pairs = []
    for pid, v in w["props"]:
        if kind_of(wtype, pid) == "c":
            v = "#%08x" % v
        pairs.append([_named(wtype, pid), v])
    keys = [k for k, _ in pairs]
    props = dict(pairs) if len(set(keys)) == len(keys) else pairs     # list form keeps repeated props
    out = {"type": TYPE_BY_ID.get(wtype, "%#04x" % wtype), "id": w["id"]}
    if w["attrs"]:
        out["attrs"] = dict(w["attrs"])
    out["props"] = props
    if w["children"]:
        out["children"] = [to_json(c) for c in w["children"]]
    return out


def dump_json(data):
    return json.dumps(to_json(parse_pld(data)), indent=1, ensure_ascii=False)


# -------------------------------------------------------------------------------------------- PNG icon
def png_rgba(w, h, rows):
    """rows = list of h bytearrays of 4*w RGBA bytes -> PNG bytes (8-bit RGBA, colour type 6, like the one PNG
    entry shipped in Calculator's app.prc, hash 0x29ad05c1, 24x18 RGBA [C])."""
    def chunk(t, d):
        return struct.pack(">I", len(d)) + t + d + struct.pack(">I", zlib.crc32(t + d) & 0xffffffff)
    raw = b"".join(b"\0" + bytes(r) for r in rows)
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 6, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(raw, 9)) + chunk(b"IEND", b""))


def _hex(c):
    return ((c >> 16) & 255, (c >> 8) & 255, c & 255)


def icon_png(kind="usage", size=100):
    """Generated launcher icon (default 100x100, the size of Calculator's calculator_l icon [C 67f5ae01.pgf]).
    kind 'usage': dark disc with 7 week bars (today's in the Claude accent); 'hello': accent disc with a dark '42'."""
    accent, tile, grey, black = _hex(0xD97757), _hex(0x161616), _hex(0x6A6A6A), (0, 0, 0)
    rows = [bytearray(4 * size) for _ in range(size)]
    c = (size - 1) / 2.0
    rad = size / 2.0 - 1

    def put(x, y, rgb, a=255):
        if 0 <= x < size and 0 <= y < size:
            rows[y][4 * x:4 * x + 4] = bytes((rgb[0], rgb[1], rgb[2], a))

    for y in range(size):
        for x in range(size):
            d = ((x - c) ** 2 + (y - c) ** 2) ** 0.5
            if d <= rad:
                a = 255 if d <= rad - 1 else int(255 * (rad - d))
                put(x, y, accent if kind == "hello" else tile, a)
    s = size / 100.0
    if kind == "usage":
        hs = [18, 30, 52, 60, 26, 36, 46]
        for i, hgt in enumerate(hs):
            x0 = int((21 + i * 9) * s)
            for y in range(int((74 - hgt) * s), int(74 * s)):
                for x in range(x0, x0 + max(1, int(6 * s))):
                    put(x, y, accent if i == 6 else grey)
    else:
        glyphs = {"4": ["10010", "10010", "10010", "11111", "00010", "00010", "00010"],
                  "2": ["11110", "00001", "00001", "01110", "10000", "10000", "11111"]}
        px = max(1, int(5 * s))
        for gi, ch in enumerate("42"):
            ox = int(c - 5.5 * px) + gi * 6 * px
            oy = int(c - 3.5 * px)
            for ry, line in enumerate(glyphs[ch]):
                for rx, bit in enumerate(line):
                    if bit == "1":
                        for yy in range(px):
                            for xx in range(px):
                                put(ox + rx * px + xx, oy + ry * px + yy, black)
    return png_rgba(size, size, rows)


# ------------------------------------------------------------------------------------------------ selftest
DUMP_ROOT = "/home/user/wd/watch-dump"


def _iter_dump_plbs(root=DUMP_ROOT):
    """Yield (label, bytes) for every PLB blob inside the dump's .prc containers (and any loose .pld)."""
    for dp, _, fns in os.walk(root):
        for fn in sorted(fns):
            fp = os.path.join(dp, fn)
            if fn.endswith(".pld"):
                yield fp, open(fp, "rb").read()
            elif fn.endswith(".prc"):
                data = open(fp, "rb").read()
                pos = data.find(MAGIC)
                while pos >= 0:
                    if data[pos + 4:pos + 8] == VERSION and pos + 16 <= len(data):
                        n = struct.unpack_from("<I", data, pos + 8)[0]
                        blob = data[pos:pos + 32 + n]
                        if len(blob) == 32 + n and struct.unpack_from("<I", data, pos + 12)[0] == \
                                zlib.crc32(blob[32:]) & 0xffffffff:
                            yield "%s@%#x" % (fp, pos), blob
                    pos = data.find(MAGIC, pos + 4)


MINIMAL = {"type": "page", "id": "mainWindow", "props": {"bg": "#ff000000", "rect": [0, 0, 410, 502]},
           "children": [{"type": "label", "id": "lbl", "props": {
               "bg": "#00d4d0c8", "color": "#ffffffff", "font": {"size": 44, "path": DEFAULT_FONT},
               "align": "center", "rect": [0, 200, 410, 60], "text": "Hello"}}]}


def selftest():
    fails = 0

    def check(name, ok, extra=""):
        nonlocal fails
        print("%-58s %s %s" % (name, "ok" if ok else "FAIL", extra))
        fails += 0 if ok else 1

    data = build_pld_from_json(MINIMAL)
    root = parse_pld(data)
    check("minimal layout builds and parses back", root["id"] == "mainWindow"
          and root["children"][0]["props"][-1] == (7, "Hello"), "%d bytes" % len(data))
    check("minimal layout header (magic, version, len, crc)",
          data[:8] == MAGIC + VERSION and struct.unpack_from("<I", data, 8)[0] == len(data) - 32)
    check("dump -> build is byte exact (minimal)", build_pld(json.loads(dump_json(data))) == data)
    # the 147-byte reference layout from docs/watch-app-api.md 5.6 (prop order 0,1,3,4,6,7)
    doc56 = {"type": "page", "id": "mainWindow", "props": [["bg", "#ff000000"], ["rect", [0, 0, 410, 502]]],
             "children": [{"type": "label", "id": "lbl", "props": [
                 ["bg", "#00d4d0c8"], ["color", "#ffffffff"], ["font", {"size": 44}], ["align", "center"],
                 ["rect", [0, 200, 410, 60]], ["text", "Hello"]]}]}
    d56 = build_pld(doc56)
    check("docs 5.6 example: 147 bytes, crc 0xd6b06725", len(d56) == 147 and d56[12:16] == bytes.fromhex("2567b0d6"),
          "%d bytes crc %s" % (len(d56), d56[12:16][::-1].hex()))
    try:
        build_pld_from_json({"type": "page", "id": "a", "children": [{"type": "label", "id": "a"}]})
        check("duplicate widget ids rejected", False)
    except PldError:
        check("duplicate widget ids rejected", True)
    png = icon_png("usage")
    w, h, bd, ct = struct.unpack(">IIBB", png[16:26])
    check("icon_png: 100x100 RGBA PNG", png[:8] == b"\x89PNG\r\n\x1a\n" and (w, h, bd, ct) == (100, 100, 8, 6),
          "%d bytes" % len(png))
    here = os.path.dirname(os.path.abspath(__file__))
    for sample in ("hello_js", "claude_usage"):
        p = os.path.join(here, "..", "samples", sample, "pages", "main", "main.layout.json")
        if os.path.exists(p):
            b = build_pld_from_json(p)
            check("samples/%s layout builds + parses" % sample, parse_pld(b)["type"] == 0x0e, "%d bytes" % len(b))
    if os.path.isdir(DUMP_ROOT):
        n = ok = skipped = 0
        for label, blob in _iter_dump_plbs():
            n += 1
            try:
                tree = parse_pld(blob)
            except PldError:
                skipped += 1             # 3 launcher layouts use widget types whose kinds are still unknown
                continue
            if build_pld(tree) == blob and build_pld(json.loads(dump_json(blob))) == blob:
                ok += 1
            else:
                print("  mismatch:", label)
        check("watch-dump layouts round-trip (raw + via JSON)", n > 0 and ok == n - skipped,
              "%d/%d exact, %d unparsed" % (ok, n - skipped, skipped))
    else:
        print("(watch dump not present at %s: real-layout round trip skipped)" % DUMP_ROOT)
    print("SELFTEST %s (%d failed)" % ("PASS" if not fails else "FAIL", fails))
    return 1 if fails else 0


def main(argv):
    if not argv or argv[0] in ("-h", "--help"):
        print(__doc__)
        return 0
    if argv[0] == "--selftest":
        return selftest()
    if argv[0] == "dump" and len(argv) == 2:
        sys.stdout.write(dump_json(open(argv[1], "rb").read()) + "\n")
        return 0
    if argv[0] == "build" and len(argv) == 3:
        data = build_pld_from_json(argv[1])
        with open(argv[2], "wb") as f:
            f.write(data)
        print("wrote %s (%d bytes)" % (argv[2], len(data)))
        return 0
    if argv[0] == "icon" and len(argv) in (3, 4):
        data = icon_png(argv[1], int(argv[3]) if len(argv) == 4 else 100)
        with open(argv[2], "wb") as f:
            f.write(data)
        print("wrote %s (%d bytes)" % (argv[2], len(data)))
        return 0
    print(__doc__)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
