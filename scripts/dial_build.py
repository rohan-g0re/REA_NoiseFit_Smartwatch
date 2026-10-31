#!/usr/bin/env python3
"""Creek watch-face (dial) package compiler, a pure-Python port of creek_dial_sdk's DialTool.

Input: a package folder holding dial.json + file.json + images (either directly or under
<pkg>/firmware/, which is where the app keeps them). Output: the .bin the app would push.
Format reference: docs/dial-format.md (recovered from the Fitbeing 2.8.10 Dart AOT with blutter).

    python scripts/dial_build.py build samples/dial/claude_face/466x466 -o samples/dial/out/claude_466.bin
    python scripts/dial_build.py inspect samples/dial/out/claude_466.bin [--extract DIR]
    python scripts/dial_build.py selftest

Dependencies: Pillow, lz4 (pip install pillow lz4). lz4 is only needed for --compress lz4 (the default).
"""
from __future__ import annotations

import argparse
import io
import json
import os
import struct
import sys
import zlib
from dataclasses import dataclass, field

MAGIC = bytes([0x21, 0x43, 0xA5, 0x5A])          # DialTool [pp+0xdc2f8]
NAME_LEN = 30                                     # ByteArray.char: utf8, cut/zero-padded to 30
HEADER_LEN = 40                                   # name30 + magic4 + type1 + version2 + count2 + comp1
ENTRY_LEN = 38                                    # name30 + u32 offset + u32 length
COMP_NONE, COMP_LZ4 = 0, 4                        # ImageCompressionType.value

# ImageFormatAppType.code -> (label, bytes per pixel or None)
FMT_RGB565, FMT_JPEG, FMT_INDEX8, FMT_RGB888, FMT_ARGB8888 = 4, 7, 10, 12, 24
FORMATS = {FMT_RGB565: ("RGB565", 2), FMT_JPEG: ("JPEG", None), FMT_INDEX8: ("INDEX8", None),
           FMT_RGB888: ("RGB888", 3), FMT_ARGB8888: ("ARGB8888", 4)}

SKIP_SUBSTRINGS = (".DS_Store", ".lz4", "app_preview.png")   # FileTool.dialFileList


class DialError(Exception):
    pass


# ---------------------------------------------------------------- primitives

def char30(s: str) -> bytes:
    raw = s.encode("utf-8")[:NAME_LEN]
    return raw + b"\0" * (NAME_LEN - len(raw))


def crc32(data: bytes) -> int:
    """CrcCheck.calculateUint8List: nibble-table CRC-32 (poly 0xEDB88320, init/xorout 0xFFFFFFFF) == zlib."""
    return zlib.crc32(data) & 0xFFFFFFFF


def align4(b: bytes) -> bytes:
    return b + b"\0" * ((4 - len(b) % 4) % 4)


def image_header(code: int, w: int, h: int) -> bytes:
    """ImageTool._encodeImageHeader: b0 = code; v = h<<13 | w<<2 -> b1..b3 LE (== LVGL v8 lv_img_header_t)."""
    if not (0 < w < 2048 and 0 < h < 2048):
        raise DialError(f"image {w}x{h} does not fit the 11-bit header fields")
    v = (h << 13) | (w << 2)
    return bytes([code & 0xFF, v & 0xFF, (v >> 8) & 0xFF, (v >> 16) & 0xFF])


def parse_image_header(b: bytes) -> tuple[int, int, int]:
    u = struct.unpack_from("<I", b)[0]
    return u & 0x1F, (u >> 10) & 0x7FF, (u >> 21) & 0x7FF


def _lz4():
    try:
        import lz4.block as lb  # type: ignore
    except ImportError as e:  # pragma: no cover
        raise DialError("LZ4 compression needs `pip install lz4`") from e
    return lb


def lz4_compress(raw: bytes) -> bytes:
    # package:lz4 defaultCompress = LZ4_compress_default(src, dst, len, compressBound(len)) from libXClz4.so:
    # a raw LZ4 *block*, no frame header, no size prefix.
    return _lz4().compress(raw, mode="default", store_size=False)


def lz4_decompress(comp: bytes, size: int) -> bytes:
    return _lz4().decompress(comp, uncompressed_size=size)


# ---------------------------------------------------------------- image encoders (ImageTool)

def _load_rgba(path: str):
    from PIL import Image
    im = Image.open(path)
    has_alpha = im.mode in ("LA", "RGBA", "PA") or (im.mode == "P" and "transparency" in im.info)
    return im.convert("RGBA"), has_alpha


def flatten_on_black(im, radius: int = 0):
    """copyCrop (background*/preview* non-JPEG files): optional rounded clip, then composite over black. [I: radius]"""
    from PIL import Image, ImageDraw
    if radius > 0:
        mask = Image.new("L", im.size, 0)
        ImageDraw.Draw(mask).rounded_rectangle([0, 0, im.size[0] - 1, im.size[1] - 1], radius=radius, fill=255)
        a = Image.composite(im.getchannel("A"), mask, mask)
        im = im.copy()
        im.putalpha(a)
    bg = Image.new("RGBA", im.size, (0, 0, 0, 255))
    return Image.alpha_composite(bg, im)


def encode_rgb565(im) -> bytes:
    px = im.tobytes()  # RGBA
    out = bytearray(len(px) // 2)
    j = 0
    for i in range(0, len(px), 4):
        r, g, b = px[i], px[i + 1], px[i + 2]
        p = ((r & 0xF8) << 8) | ((g & 0xFC) << 3) | (b >> 3)
        out[j] = p & 0xFF
        out[j + 1] = p >> 8
        j += 2
    return bytes(out)


def encode_rgb888(im) -> bytes:
    from PIL import Image
    r, g, b, _ = im.split()
    return Image.merge("RGB", (b, g, r)).tobytes()            # B,G,R per pixel


def encode_argb8888(im, has_alpha: bool) -> bytes:
    from PIL import Image
    r, g, b, a = im.split()
    if not has_alpha:
        a = Image.new("L", im.size, 255)
    return Image.merge("RGBA", (b, g, r, a)).tobytes()         # B,G,R,A per pixel, straight alpha


def pick_format(name: str) -> int | None:
    """DialTool.encode suffix dispatch (String.contains, in this order)."""
    if "_8888." in name:
        return FMT_ARGB8888
    if "_0888." in name:
        return FMT_RGB888
    if "_0008." in name:
        return FMT_INDEX8
    if "_0565." in name:
        return FMT_JPEG if name.endswith((".jpg", ".jpeg")) else FMT_RGB565
    return None


def encode_image_file(path: str, comp: int, radius: int = 0) -> bytes:
    name = os.path.basename(path)
    fmt = pick_format(name)
    if fmt is None:
        return b""                                             # unknown suffix (e.g. .mp4): empty payload [C]
    if fmt == FMT_JPEG:
        from PIL import Image
        with Image.open(path) as im:
            w, h = im.size
        with open(path, "rb") as f:
            return image_header(FMT_JPEG, w, h) + f.read()      # JPEG passes through verbatim
    if fmt == FMT_INDEX8:
        raise DialError(f"{name}: INDEX8 ('_0008.') needs the native Actions converter; not ported")
    im, has_alpha = _load_rgba(path)
    if ("background" in name or name.startswith("preview")) and not name.endswith(".mp4"):
        im, has_alpha = flatten_on_black(im, radius), False
    w, h = im.size
    raw = {FMT_RGB565: lambda: encode_rgb565(im), FMT_RGB888: lambda: encode_rgb888(im),
           FMT_ARGB8888: lambda: encode_argb8888(im, has_alpha)}[fmt]()
    return image_header(fmt, w, h) + (lz4_compress(raw) if comp == COMP_LZ4 else raw)


# ---------------------------------------------------------------- container (DialTool.encode)

def firmware_dir(pkg: str) -> str:
    fw = os.path.join(pkg, "firmware")
    if os.path.isfile(os.path.join(fw, "dial.json")):
        return fw
    if os.path.isfile(os.path.join(pkg, "dial.json")):
        return pkg
    raise DialError(f"no dial.json in {pkg} or {fw}")


def list_files(fw: str) -> list[str]:
    files = []
    for root, dirs, names in os.walk(fw):
        dirs.sort()
        for n in sorted(names):
            p = os.path.join(root, n)
            if any(s in p for s in SKIP_SUBSTRINGS):
                continue
            files.append(p)
    js = [p for p in files if p.endswith(".json")]
    other = [p for p in files if not p.endswith(".json")]
    def rank(p):
        b = os.path.basename(p)
        return (0 if b == "dial.json" else 1 if b == "file.json" else 2, p)
    # app order: dial.json, file.json, other json, then images in Directory.list order (we sort: deterministic)
    return sorted(js, key=rank) + other


def build(pkg: str, compress: str = "lz4", actres_align: bool = False, radius: int = 0) -> bytes:
    """compress='lz4' -> DialTool.encode (3085C/L/S); compress='none' + actres_align -> encodeActRes layout (3085E).

    Note: real encodeActRes payloads come from Actions' native `acts_res.encodeImage`; we emit our own raw pixels
    there, so only the container layout of that path is reproduced, not its pixel payloads.
    """
    fw = firmware_dir(pkg)
    comp = COMP_LZ4 if compress == "lz4" else COMP_NONE
    files = list_files(fw)
    names = [os.path.basename(p) for p in files]
    if len({char30(n) for n in names}) != len(names):
        # the app does not check this either; the watch looks entries up by name, so one copy is unreachable
        print("warning: two files share the same (30-byte truncated) basename", file=sys.stderr)
    with open(os.path.join(fw, "dial.json"), "rb") as f:
        head = json.loads(f.read().decode("utf-8-sig"))   # one Creek sample has a BOM
    n = len(files)
    if n > 0xFFFF:
        raise DialError("too many files")
    header = (char30(str(head.get("name", ""))) + MAGIC + bytes([int(head.get("dial_type", 0)) & 0xFF])
              + struct.pack("<HH", int(head.get("dial_version", 0)) & 0xFFFF, n) + bytes([comp]))
    assert len(header) == HEADER_LEN
    payloads = []
    for p, nm in zip(files, names):
        if nm.endswith(".json"):
            with open(p, "rb") as f:
                data = f.read()                                  # embedded verbatim
        else:
            data = encode_image_file(p, comp, radius)
        payloads.append(align4(data) if actres_align else data)
    table_len = ENTRY_LEN * n
    offset = HEADER_LEN + 4 + (len(align4(b"\0" * table_len)) if actres_align else table_len)
    table = bytearray()
    for nm, data in zip(names, payloads):
        table += char30(nm) + struct.pack("<II", offset, len(data))
        offset += len(data)
    if actres_align:
        table = align4(bytes(table))
    body = bytes(table) + b"".join(payloads)
    return header + struct.pack("<I", crc32(body)) + body


# ---------------------------------------------------------------- parser

@dataclass
class Entry:
    name: str
    offset: int
    length: int
    data: bytes = b""


@dataclass
class Dial:
    name: str
    dial_type: int
    dial_version: int
    compression: int
    crc_stored: int
    crc_calc: int
    entries: list = field(default_factory=list)


def parse(blob: bytes) -> Dial:
    if len(blob) < HEADER_LEN + 4 or blob[30:34] != MAGIC:
        raise DialError("not a Creek dial: magic 21 43 a5 5a missing at offset 30")
    name = blob[:30].split(b"\0", 1)[0].decode("utf-8", "replace")
    dial_type = blob[34]
    version, n = struct.unpack_from("<HH", blob, 35)
    comp = blob[39]
    crc_stored = struct.unpack_from("<I", blob, 40)[0]
    d = Dial(name, dial_type, version, comp, crc_stored, crc32(blob[44:]))
    for i in range(n):
        o = 44 + i * ENTRY_LEN
        nm = blob[o:o + 30].split(b"\0", 1)[0].decode("utf-8", "replace")
        off, ln = struct.unpack_from("<II", blob, o + 30)
        if off + ln > len(blob):
            raise DialError(f"entry {nm} runs past EOF")
        d.entries.append(Entry(nm, off, ln, blob[off:off + ln]))
    return d


def decode_image(e: Entry, comp: int):
    """Returns (fmt, w, h, PIL.Image or None, note)."""
    from PIL import Image
    if len(e.data) < 4:
        return None, 0, 0, None, "empty"
    fmt, w, h = parse_image_header(e.data)
    body = e.data[4:]
    if fmt == FMT_JPEG:
        return fmt, w, h, Image.open(io.BytesIO(body)), "jpeg passthrough"
    bpp = FORMATS.get(fmt, (None, None))[1]
    if not bpp:
        return fmt, w, h, None, "not decodable here"
    need = w * h * bpp
    if comp == COMP_LZ4:
        raw = lz4_decompress(body, need)
    else:
        raw = body[:need]
    if len(raw) < need:
        return fmt, w, h, None, f"short payload {len(raw)}/{need}"
    if fmt == FMT_RGB565:
        out = bytearray(w * h * 3)
        for i in range(w * h):
            p = raw[2 * i] | raw[2 * i + 1] << 8
            r, g, b = (p >> 11) & 0x1F, (p >> 5) & 0x3F, p & 0x1F
            out[3 * i:3 * i + 3] = bytes(((r << 3) | (r >> 2), (g << 2) | (g >> 4), (b << 3) | (b >> 2)))
        im = Image.frombytes("RGB", (w, h), bytes(out))
    elif fmt == FMT_RGB888:
        im = Image.frombytes("RGB", (w, h), raw, "raw", "BGR")
    else:
        im = Image.frombytes("RGBA", (w, h), raw, "raw", "BGRA")
    return fmt, w, h, im, "ok"


def inspect(blob: bytes, extract: str | None = None, out=sys.stdout) -> Dial:
    d = parse(blob)
    ok = "OK" if d.crc_calc == d.crc_stored else f"MISMATCH (calc {d.crc_calc:08x})"
    print(f"name={d.name!r} dial_type={d.dial_type} dial_version={d.dial_version} files={len(d.entries)} "
          f"compression={d.compression} ({'lz4' if d.compression == COMP_LZ4 else 'none'}) "
          f"crc32={d.crc_stored:08x} {ok} size={len(blob)}", file=out)
    for e in d.entries:
        if e.name.endswith(".json"):
            print(f"  {e.offset:8d} {e.length:8d}  {e.name}  json", file=out)
            if extract:
                os.makedirs(extract, exist_ok=True)
                with open(os.path.join(extract, e.name), "wb") as f:
                    f.write(e.data)
            continue
        try:
            fmt, w, h, im, note = decode_image(e, d.compression)
        except Exception as ex:  # keep listing on damaged entries
            fmt, w, h, im, note = None, 0, 0, None, f"decode error: {ex}"
        label = FORMATS.get(fmt, (f"fmt{fmt}",))[0] if fmt is not None else "-"
        print(f"  {e.offset:8d} {e.length:8d}  {e.name}  {label} {w}x{h} {note}", file=out)
        if extract and im is not None:
            os.makedirs(extract, exist_ok=True)
            im.save(os.path.join(extract, os.path.splitext(e.name)[0] + ".png"))
    return d


# ---------------------------------------------------------------- selftest

def selftest() -> None:
    import tempfile
    from PIL import Image
    assert crc32(b"123456789") == 0xCBF43926
    assert crc32(bytes(range(256))) == 0x29058C73
    assert image_header(FMT_RGB565, 466, 466) == bytes.fromhex("0448473a")
    assert parse_image_header(bytes.fromhex("0448473a")) == (4, 466, 466)
    assert char30("Test") == b"Test" + b"\0" * 26 and len(char30("x" * 40)) == 30
    assert pick_format("Time_10_8888.png") == FMT_ARGB8888 and pick_format("Ani_0_0565.jpg") == FMT_JPEG
    assert pick_format("bg_0565.png") == FMT_RGB565 and pick_format("v.mp4") is None
    with tempfile.TemporaryDirectory() as t:
        fw = os.path.join(t, "pkg", "firmware")
        os.makedirs(os.path.join(fw, "Time"))
        dial = {"frame_version": 1, "dial_version": 2, "name": "selftest", "dial_type": 1,
                "item": [{"widget": "text", "type": "time", "font": "Time", "fontnum": 2}]}
        with open(os.path.join(fw, "dial.json"), "w") as f:
            json.dump(dial, f)
        with open(os.path.join(fw, "file.json"), "w") as f:
            json.dump({"item": [{"name": "Time", "format": "png"}]}, f)
        Image.new("RGBA", (6, 4), (217, 119, 87, 255)).save(os.path.join(fw, "background_0565.png"))
        a = Image.new("RGBA", (5, 3), (10, 20, 30, 128))
        a.putpixel((0, 0), (255, 255, 255, 0))
        a.save(os.path.join(fw, "Time", "Time_0_8888.png"))
        Image.new("RGB", (5, 3), (1, 2, 3)).save(os.path.join(fw, "Time", "Time_1_0888.png"))
        Image.new("RGB", (8, 8), (200, 100, 50)).save(os.path.join(fw, "Ani_0_0565.jpg"), quality=95)
        open(os.path.join(fw, ".DS_Store"), "wb").close()
        for comp, align in (("lz4", False), ("none", False), ("none", True)):
            blob = build(os.path.join(t, "pkg"), comp, align)
            d = parse(blob)
            assert d.crc_calc == d.crc_stored and d.name == "selftest" and d.dial_type == 1 and d.dial_version == 2
            names = [e.name for e in d.entries]
            assert names[:2] == ["dial.json", "file.json"] and ".DS_Store" not in names and len(names) == 6, names
            assert d.entries[0].offset == (44 + (len(align4(b"\0" * 228)) if align else 228))
            assert json.loads(d.entries[0].data.rstrip(b"\0")) == dial
            if align:
                assert all(e.offset % 4 == 0 and e.length % 4 == 0 for e in d.entries)
            byname = {e.name: e for e in d.entries}
            c = d.compression
            fmt, w, h, im, _ = decode_image(byname["background_0565.png"], c)
            assert (fmt, w, h) == (FMT_RGB565, 6, 4) and im.getpixel((0, 0)) == (222, 117, 82)
            fmt, w, h, im, _ = decode_image(byname["Time_0_8888.png"], c)
            assert (fmt, w, h) == (FMT_ARGB8888, 5, 3) and im.getpixel((1, 1)) == (10, 20, 30, 128)
            assert im.getpixel((0, 0)) == (255, 255, 255, 0)
            fmt, w, h, im, _ = decode_image(byname["Time_1_0888.png"], c)
            assert (fmt, w, h) == (FMT_RGB888, 5, 3) and im.getpixel((2, 2)) == (1, 2, 3)
            fmt, w, h, im, note = decode_image(byname["Ani_0_0565.jpg"], c)
            assert (fmt, w, h, note) == (FMT_JPEG, 8, 8, "jpeg passthrough")
            # damage one byte -> CRC must catch it
            bad = bytearray(blob)
            bad[-1] ^= 0xFF
            assert parse(bytes(bad)).crc_calc != parse(bytes(bad)).crc_stored
            # rebuild is deterministic
            assert build(os.path.join(t, "pkg"), comp, align) == blob
    print("selftest OK")


# ---------------------------------------------------------------- CLI

def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    b = sub.add_parser("build", help="compile a dial package folder into a .bin")
    b.add_argument("package")
    b.add_argument("-o", "--out", required=True)
    b.add_argument("--compress", choices=("lz4", "none"), default="lz4",
                   help="lz4 = DialTool.encode (JX_3085C/L/S, default); none = uncompressed pixels")
    b.add_argument("--actres-align", action="store_true",
                   help="JX_3085E container layout (encodeActRes: 4-byte aligned table/payloads; use with --compress none)")
    b.add_argument("--radius", type=int, default=0,
                   help="corner radius applied to background*/preview* images (app passes 233 for 466x466)")
    i = sub.add_parser("inspect", help="parse a .bin, verify CRC, list entries")
    i.add_argument("bin")
    i.add_argument("--extract", help="write JSON entries and decoded images (PNG) here")
    sub.add_parser("selftest")
    a = ap.parse_args(argv)
    try:
        if a.cmd == "build":
            blob = build(a.package, a.compress, a.actres_align, a.radius)
            os.makedirs(os.path.dirname(os.path.abspath(a.out)), exist_ok=True)
            with open(a.out, "wb") as f:
                f.write(blob)
            print(f"wrote {a.out} ({len(blob)} bytes, crc32 {struct.unpack_from('<I', blob, 40)[0]:08x})")
        elif a.cmd == "inspect":
            with open(a.bin, "rb") as f:
                d = inspect(f.read(), a.extract)
            return 0 if d.crc_calc == d.crc_stored else 1
        else:
            selftest()
    except DialError as e:
        print(f"error: {e}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
