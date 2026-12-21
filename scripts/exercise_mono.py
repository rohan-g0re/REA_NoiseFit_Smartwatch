#!/usr/bin/env python3
"""exercise_mono.py - make a MONOCHROME variant of a compiled PersimWear app (meant for the Sport / exercise app).

Offline only: reads an app.prc (or a `prc_tool.py unpack` dir), recolours it, writes a new .prc. It never talks to
the watch. Plan, findings and install steps: docs/exercise-theme.md.

What it changes (no JerryScript compiler needed, every edit keeps sizes and offsets of code intact):
  images   every PGF blob (named images/*.png or unnamed <hash>.bin). fmt 4/6 (8-bit index + palette): only the
           palette entries are recoloured, pixel indices stay; fmt 1 (B,G,R,A): every pixel. Colours stay
           premultiplied (the maps below are linear in r,g,b, so mapping the premultiplied value is exact).
           Re-encoded with the original lz4 flag (pure-Python LZ4 block encoder, verified by decoding it back).
  layouts  every .pld colour property (kind "c": bg, text colour, button/wheel colours ...) with alpha > 0. The
           alpha-0 "none" sentinel #00d4d0c8 is left alone. Re-encoded with a fresh CRC by pld_tool.
  scripts  JerryScript v17 snapshots: string literals that are colours ("#rrggbb", "#aarrggbb") are rewritten in
           place, same length (literal strings carry no hash in a v17 snapshot; it is computed at load).
           Number literals >= 0xFF000000 (opaque 0xAARRGGBB, e.g. Timer's `titleNameColor = 0xffff7800`) are
           patched in place too (float64/32, same width); other colour-like numbers (0x01000000..0xFEFFFFFF) are
           only listed. --js-numbers all|opaque|none changes that (default opaque).
  app.json --new-id ID: new app id for a side-by-side install. JS string literals that contain the old id are
           patched only when len(ID) == len(old id); "/system/apps/<old>" becomes "/user/./apps/<new>" (same
           length; relies on the firmware normalising "/./", which is [I] untested). "internal://system.apps#<id>"
           URIs cannot be fixed at equal length and are flagged id-string-REVIEW. --keep-service-id leaves
           literals that hold "#service/" on the OLD id, so the mono pages drive the stock app's background service
           (one service, phone messages still land there) - a "skin" instead of a full clone.

Colour maps (gray g from r,g,b, then out = g * tint / 255):
  luma   0.299 r + 0.587 g + 0.114 b         (true brightness; saturated blue/red get dark on black)
  value  max(r, g, b)                        (every accent turns bright; colours become indistinguishable)
  blend  (1-w) luma + w value, w = --weight  (default 0.5: accents stay visible, zones stay distinguishable)

Usage:
  python -I scripts/exercise_mono.py convert SRC OUTDIR [--mode dark|blend|luma|value] [--weight 0.5]
                                     [--tint #ffffff] [--new-id ID] [--keep-service-id]
                                     [--js-numbers all|opaque|none] [--no-sheets]
      SRC = app.prc or an unpack dir with _manifest.json.  Writes OUTDIR/{orig,mono}/ (unpacked),
      OUTDIR/<id>.prc (the mono package), OUTDIR/report.json and contact sheets OUTDIR/sheet_{before,after,compare}.png
  python -I scripts/exercise_mono.py sheet DIR OUT.png      contact sheet of every PGF under DIR (on black)
  python -I scripts/exercise_mono.py --selftest             offline checks (uses the watch-dump apps if present)

Stdlib + Pillow (Pillow only for the contact sheets).
"""
import json
import os
import re
import shutil
import struct
import sys
import tempfile
import zlib

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import pld_tool  # noqa: E402
import prc_tool  # noqa: E402
import snap_disasm  # noqa: E402

PGF_MAGIC = b"PGF\0"
PLB_MAGIC = b"PLB\0"
JRRY_MAGIC = b"JRRY"
HEX_COLOR = re.compile(r"^#([0-9a-fA-F]{6}|[0-9a-fA-F]{8})$")


# ---------------------------------------------------------------------------------------------- colour maps
# "dark" mode (default).  Target look, from the owner's photos of the stock Weightlifting flow (2026-12-21): the
# stock app is black with a big yellow-green radial glow (set from JS, see JS_STRING_SWAPS), yellow-green titles and
# data labels, white values, yellow-green sport icons and countdown ring, a green gradient pill button with a white
# check, and a 5-colour heart-rate-zone bar/arc (blue, green, yellow, orange, red) with a red heart marker.
# Dark spec: glow -> pure black; titles/labels -> #BDBDBD; icons and ring -> white; pill -> #E6E6E6 with a BLACK
# check; zones -> 5 grey steps, hottest = lightest: red #FFFFFF, orange #D0D0D0, yellow #A0A0A0, green #707070,
# blue #4A4A4A (the panel lifts dark greys: #2a2a2a shows like #696969, so the darkest step stays at #4A);
# heart marker white.  Greys, white and black keep their level; pure black stays black.
#
# Images: grey = V * T(hue) / 255 for saturated colours (V = max(r,g,b) of the straight colour, so shading and
#   anti-aliasing survive), blended back to V as saturation drops (s <= 0.1 unchanged, s >= 0.5 full).  T = the
#   plateaus below: every zone palette the app uses (zone bar hues 205/150/35/15/345, arc hues 180/120/40/25/355,
#   JS #45A5FF/#41BA41/#FFBF00/#FF7500/#E02D2F) falls on its step; yellow-green 58..100 (accent, icons, countdown
#   ring) is white.  Two image roles change that (image_role): a saturated shape carrying a white glyph is a
#   "fill" -> pill/button (pick_role: >= 1.6:1, also without a glyph): light #E6E6E6 with the glyph turned black,
#   and the label of a layout button drawn on it turns black; disc: dark grey (~#3c, shows ~#80 on the glass)
#   with the glyph left white.  A single-hue image up to ICON_MAX px is an "icon": grey = V (-> white).
# Layout / JS colours (flat, no shading): TEXT_COLORS exact table first, else the T plateau itself (not times V);
#   text never darker than #707070 (legibility), bars/backgrounds use the exact steps.
DARK_HUE_T = ((0, 255), (10, 255), (15, 208), (30, 208), (34, 160), (50, 160), (58, 255), (100, 255), (112, 112),
              (158, 112), (172, 74), (232, 74), (250, 110), (290, 190), (320, 255), (360, 255))
ZONE_STEPS = (0xFFFFFF, 0xD0D0D0, 0xA0A0A0, 0x707070, 0x4A4A4A)          # zone 5 (red) .. zone 1 (blue)
PILL_LIGHT = 0xE6
# exact colours seen in the Sport app's layouts and JS -> dark value (RGB; alpha is kept)
TEXT_COLORS = {
    0xB5FF00: 0xBDBDBD,   # accent: titles ("Workouts", "Weightlifting"), data labels, units
    0xE02D2F: 0xFFFFFF, 0xFF7500: 0xD0D0D0, 0xFFBF00: 0xA0A0A0, 0x41BA41: 0x707070, 0x45A5FF: 0x4A4A4A,  # zones
    0xFFBC3C: 0xA0A0A0,   # zone-3 title
    0x0491F9: 0xFFFFFF,   # volume bar fill (track is #262626)
    0x868BFF: 0xBDBDBD, 0xFF1E7C: 0xFFFFFF, 0xF84C4B: 0xFFFFFF, 0xF94467: 0xFFFFFF, 0xE02D50: 0xFFFFFF,
}
GLOW_IMAGES = ("images/BOBackground.png",)        # in-app radial glow backgrounds -> pure black
# The big radial glow behind every Sport screen is NOT an app image: 22 pages call
#   setData({<page or bg widget>: {background: 'card_bg_images/dark_olive_green.png'}},
#           'internal://widgets#panels/customPanels.prc')
# (newMovingSetVolume uses 'card_bg_images/red.png').  customPanels.prc is a /system file shared by other apps, so
# the copy names an image that does not exist there (same length; the BKDR-131 hashes are checked against the
# container in the report).  The widget then has no background image and shows its black layout bg.  [I] untested
# on the watch: how the firmware treats a missing background image.
JS_STRING_SWAPS = {
    "card_bg_images/dark_olive_green.png": "card_bg_images/no_glow_for_mono.png",
    "card_bg_images/red.png": "card_bg_images/nil.png",
}


def _hue_t(h):
    for (h0, t0), (h1, t1) in zip(DARK_HUE_T, DARK_HUE_T[1:]):
        if h0 <= h <= h1:
            return t0 + (t1 - t0) * (h - h0) / float(h1 - h0)
    return DARK_HUE_T[-1][1]


def _hsv(r, g, b):
    mx, mn = max(r, g, b), min(r, g, b)
    if mx == 0 or mx == mn:
        return 0.0, 0.0, mx
    d = float(mx - mn)
    if mx == r:
        h = ((g - b) / d) % 6.0
    elif mx == g:
        h = (b - r) / d + 2.0
    else:
        h = (r - g) / d + 4.0
    return h * 60.0, d / mx, mx


class ColorMap(object):
    """role: "fg" (image marks), "fill" (disc behind a white glyph), "pill" (button behind a glyph),
    "flat" (layout/JS background or bar colour), "text" (layout/JS text colour), "glow" (-> black)."""

    def __init__(self, mode="dark", weight=0.5, tint=(255, 255, 255)):
        if mode not in ("dark", "blend", "luma", "value"):
            raise ValueError("mode must be dark, blend, luma or value")
        self.mode, self.weight, self.tint = mode, float(weight), tuple(tint)
        self._cache = {}

    def gray(self, r, g, b, role="fg"):
        """gray level of a STRAIGHT (not premultiplied) colour."""
        if self.mode == "dark":
            if role == "glow":
                return 0
            h, s, v = _hsv(r, g, b)
            t = min(1.0, max(0.0, (s - 0.1) / 0.4))
            if role in ("text", "flat"):
                exact = TEXT_COLORS.get((r << 16) | (g << 8) | b)
                y = (exact & 0xFF) if exact is not None else v + (_hue_t(h) - v) * t
                return int(round(max(y, 0x70 * t) if role == "text" else y))
            if role == "pill":                    # saturated -> light grey, white glyph -> black
                # unsaturated: dark (the pill's faded/dark end) grades up to the pill grey, light (glyph) down to 0
                u = PILL_LIGHT * v / 160.0 if v < 160 else PILL_LIGHT * (255 - v) / 95.0
                return int(round(PILL_LIGHT * min(1.0, v / 60.0) * t + u * (1.0 - t)))
            if role == "fill":
                return int(round(v * (1.0 + (0.24 - 1.0) * t)))
            if role == "icon":                    # one-colour icon: brightness only -> white, shading kept
                return v
            return min(255, int(round(v * (1.0 + (_hue_t(h) / 255.0 - 1.0) * t))))
        luma = (299 * r + 587 * g + 114 * b + 500) // 1000
        val = max(r, g, b)
        if self.mode == "luma":
            return luma
        if self.mode == "value":
            return val
        return int(round((1.0 - self.weight) * luma + self.weight * val))

    def rgb(self, r, g, b, role="fg"):
        """straight r,g,b -> mapped r,g,b (grey times tint)."""
        k = (r, g, b, role)
        out = self._cache.get(k)
        if out is None:
            y = self.gray(r, g, b, role)
            out = tuple((y * t + 127) // 255 for t in self.tint)
            self._cache[k] = out
        return out

    def premul(self, r, g, b, a, role="fg"):
        """premultiplied r,g,b with alpha a -> mapped premultiplied r,g,b (never above a)."""
        if self.mode != "dark":                     # the linear maps commute with premultiplication
            return self.rgb(r, g, b)
        if a == 0:
            return (0, 0, 0) if not (r or g or b) else self.rgb(r, g, b, role)
        sr, sg, sb = (min(255, (c * 255 + a // 2) // a) for c in (r, g, b))
        return tuple(min(a, (c * a + 127) // 255) for c in self.rgb(sr, sg, sb, role))

    def argb(self, v, role="text"):
        a = (v >> 24) & 0xFF
        r, g, b = self.rgb((v >> 16) & 0xFF, (v >> 8) & 0xFF, v & 0xFF, role)
        return (a << 24) | (r << 16) | (g << 8) | b


def parse_tint(s):
    t = s.lstrip("#")
    if len(t) != 6:
        raise ValueError("--tint wants #rrggbb")
    return tuple(int(t[i:i + 2], 16) for i in (0, 2, 4))


# ---------------------------------------------------------------------------------------------- LZ4 block encoder
def lz4_block_compress(src):
    """Greedy LZ4 *block* encoder (no frame), stdlib only. Honours the end-of-block rules (last 5 bytes are
    literals, no match starts in the last 12 bytes), so any conforming decoder accepts it."""
    src = bytes(src)
    n = len(src)
    out = bytearray()
    table = {}
    anchor = i = 0
    mflimit = n - 12
    last_lit = n - 5

    def emit(lit, off=0, ml=0):
        ll = len(lit)
        tok_l = 15 if ll >= 15 else ll
        tok_m = 0
        if off:
            tok_m = 15 if ml - 4 >= 15 else ml - 4
        out.append((tok_l << 4) | tok_m)
        if ll >= 15:
            r = ll - 15
            while r >= 255:
                out.append(255)
                r -= 255
            out.append(r)
        out.extend(lit)
        if off:
            out.extend(struct.pack("<H", off))
            if ml - 4 >= 15:
                r = ml - 4 - 15
                while r >= 255:
                    out.append(255)
                    r -= 255
                out.append(r)

    while i < mflimit:
        key = src[i:i + 4]
        cand = table.get(key)
        table[key] = i
        if cand is not None and i - cand <= 0xFFFF:
            ml = 4
            maxml = last_lit - i
            while ml < maxml and src[cand + ml] == src[i + ml]:
                ml += 1
            emit(src[anchor:i], i - cand, ml)
            # seed the table inside the match a little (better ratio, still fast)
            j = i + ml - 2
            if j < mflimit:
                table[src[j:j + 4]] = j
            i += ml
            anchor = i
        else:
            i += 1
    emit(src[anchor:])
    return bytes(out)


# ---------------------------------------------------------------------------------------------- PGF
def pgf_layout(b):
    """-> dict with header fields + byte positions; mirrors pld_tool.pgf_decode."""
    if b[:4] != PGF_MAGIC:
        raise ValueError("not a PGF")
    nfr, fo = struct.unpack_from("<II", b, 20)
    if nfr != 1:
        raise ValueError("PGF with %d frames not supported" % nfr)
    w, h, stride, fmt, comp = struct.unpack_from("<HHHBB", b, fo)
    p, ncol = fo + 8, 0
    if fmt in (4, 6):
        ncol = struct.unpack_from("<H", b, p)[0]
        p += 2
    raw_size_at = p
    raw_size = struct.unpack_from("<I", b, p)[0]
    p += 4
    csz_at = None
    if comp:
        csz_at = p
        csz = struct.unpack_from("<I", b, p)[0]
        p += 4
        data_end = p + csz
    else:
        data_end = p + raw_size
    return {"w": w, "h": h, "stride": stride, "fmt": fmt, "lz4": comp, "ncolors": ncol, "raw_size": raw_size,
            "raw_size_at": raw_size_at, "csz_at": csz_at, "data_at": p, "data_end": data_end}


def pgf_raw(b):
    L = pgf_layout(b)
    blob = b[L["data_at"]:L["data_end"]]
    raw = pld_tool.lz4_block_decompress(blob, L["raw_size"]) if L["lz4"] else bytes(blob)
    if len(raw) != L["raw_size"]:
        raise ValueError("PGF raw size mismatch")
    return L, raw


def _px_class(r, g, b, a):
    """straight-ish class of one premultiplied pixel: W (white/neutral light), S (saturated), D (dark/clear)."""
    if a < 96:
        return "D"
    h, s, v = _hsv(*((min(255, c * 255 // a)) for c in (r, g, b)))
    if v < 50:
        return "D"
    if s < 0.18 and v > 190:
        return "W"
    if s > 0.4 and v > 70:
        return "S"
    return "-"


def _sat_fraction(L, raw):
    """share of the visible (alpha >= 96) pixels that are saturated colour."""
    from PIL import Image
    w, h, stride = L["w"], L["h"], L["stride"]
    pal = raw[stride * h:]
    cls = [_px_class(pal[4 * i + 2], pal[4 * i + 1], pal[4 * i], pal[4 * i + 3]) for i in range(L["ncolors"])]
    hist = Image.frombytes("L", (stride, h), bytes(raw[:stride * h])).crop((0, 0, w, h)).histogram()
    vis = sum(n for i, n in enumerate(hist) if i < len(cls) and cls[i] != "D")
    sat = sum(n for i, n in enumerate(hist) if i < len(cls) and cls[i] == "S")
    return sat / float(vis) if vis else 0.0


def pick_role(L, raw):
    """image role for the dark map: 'pill' = button-shaped (>= 1.6:1, >= 30 px high) saturated shape, with or
    without a white glyph (-> #E6E6E6, glyph black); 'fill' = other saturated shape with a white glyph (disc ->
    dark grey, glyph stays white); else 'fg'."""
    if L["fmt"] not in (4, 6) or not L["w"] or not L["h"]:
        return "fg"
    role = image_role(L, raw)
    if L["w"] >= 1.6 * L["h"] and L["h"] >= 30 and (role == "fill" or _sat_fraction(L, raw) >= 0.5):
        return "pill"
    if role == "fg" and max(L["w"], L["h"]) <= ICON_MAX and _single_hue(L, raw):
        return "icon"
    return role


ICON_MAX = 160      # px; single-hue images up to this size are icons (-> white).  Bigger ones (the 326 px zone
                    # rings, 322 px zone arcs) and multi-hue ones (zone bar, gauge) keep the zone grey steps.


def _single_hue(L, raw):
    """True when >= 85 % of the saturated pixels sit in one hue family (an icon drawn in one colour)."""
    from PIL import Image
    w, h, stride = L["w"], L["h"], L["stride"]
    pal = raw[stride * h:]
    fam = []
    for i in range(L["ncolors"]):
        b, g, r, a = pal[4 * i], pal[4 * i + 1], pal[4 * i + 2], pal[4 * i + 3]
        if _px_class(r, g, b, a) != "S":
            fam.append(None)
            continue
        hh = _hsv(*((min(255, c * 255 // a)) for c in (r, g, b)))[0]
        fam.append(next(k for k, lim in enumerate((12, 32, 52, 100, 160, 250, 320, 361)) if hh < lim) % 7)
    hist = Image.frombytes("L", (stride, h), bytes(raw[:stride * h])).crop((0, 0, w, h)).histogram()
    cnt = {}
    for i, n in enumerate(hist):
        if n and i < len(fam) and fam[i] is not None:
            cnt[fam[i]] = cnt.get(fam[i], 0) + n
    tot = sum(cnt.values())
    return bool(tot) and max(cnt.values()) >= 0.85 * tot


def image_role(L, raw):
    """'fill' when the image is a saturated shape carrying a white glyph/text (the white pixels' outline touches
    saturated colour more than black/transparent: an orange disc with a white runner, a green button with a
    white tick); else 'fg' (icons, marks, rings, bars drawn on black)."""
    from PIL import Image, ImageChops, ImageFilter
    w, h, stride = L["w"], L["h"], L["stride"]
    if L["fmt"] not in (4, 6) or not w or not h:
        return "fg"
    pal = raw[stride * h:]
    cls = [_px_class(pal[4 * i + 2], pal[4 * i + 1], pal[4 * i], pal[4 * i + 3]) for i in range(L["ncolors"])]
    if "W" not in cls or "S" not in cls:
        return "fg"
    idx = Image.frombytes("L", (stride, h), bytes(raw[:stride * h])).crop((0, 0, w, h))

    def mask(c):
        lut = [255 if i < len(cls) and cls[i] == c else 0 for i in range(256)]
        return idx.point(lut)
    W, S, D = mask("W"), mask("S"), mask("D")
    nW = W.histogram()[255]
    nS = S.histogram()[255]
    if nW < 12 or nS < nW * 0.4:
        return "fg"
    ring = ImageChops.subtract(W.filter(ImageFilter.MaxFilter(5)), W)
    s_ring = ImageChops.multiply(ring, S).histogram()[255]
    d_ring = ImageChops.multiply(ring, D).histogram()[255]
    return "fill" if s_ring > d_ring else "fg"


def recolor_pgf(b, cmap, info=None, role=None):
    """PGF bytes -> recoloured PGF bytes (same w/h/stride/fmt/lz4 flag; header copied verbatim)."""
    L, raw = pgf_raw(b)
    raw = bytearray(raw)
    fmt = L["fmt"]
    if role is None:
        role = pick_role(L, raw) if cmap.mode == "dark" else "fg"
    if info is not None:
        info["role"] = role
    if fmt in (4, 6):
        pal_at = L["stride"] * L["h"]
        for i in range(L["ncolors"]):
            p = pal_at + 4 * i
            bb, gg, rr, aa = raw[p], raw[p + 1], raw[p + 2], raw[p + 3]
            r2, g2, b2 = cmap.premul(rr, gg, bb, aa, role)
            raw[p], raw[p + 1], raw[p + 2] = b2, g2, r2
    elif fmt == 1:
        for p in range(0, len(raw) - 3, 4):
            bb, gg, rr, aa = raw[p], raw[p + 1], raw[p + 2], raw[p + 3]
            if bb or gg or rr:
                r2, g2, b2 = cmap.premul(rr, gg, bb, aa, role)
                raw[p], raw[p + 1], raw[p + 2] = b2, g2, r2
    else:
        raise ValueError("unsupported PGF fmt %d" % fmt)
    raw = bytes(raw)
    head = bytearray(b[:L["data_at"]])
    tail = b[L["data_end"]:]
    if L["lz4"]:
        comp = lz4_block_compress(raw)
        if pld_tool.lz4_block_decompress(comp, len(raw)) != raw:
            raise AssertionError("lz4 encoder round trip failed")
        struct.pack_into("<I", head, L["csz_at"], len(comp))
        return bytes(head) + comp + tail
    return bytes(head) + raw + tail


def pgf_to_pil(b):
    """PGF -> Pillow RGB image as drawn on BLACK (premultiplied colour = colour composited on black)."""
    from PIL import Image
    L, raw = pgf_raw(b)
    w, h, stride = L["w"], L["h"], L["stride"]
    if L["fmt"] in (4, 6):
        pal = raw[stride * h:]
        rgb = bytearray()
        for i in range(L["ncolors"]):
            rgb += bytes((pal[4 * i + 2], pal[4 * i + 1], pal[4 * i]))
        rgb += bytes(768 - len(rgb))
        im = Image.frombytes("P", (stride, h), raw[:stride * h])
        im.putpalette(bytes(rgb))
        return im.convert("RGB").crop((0, 0, w, h))
    if L["fmt"] == 1:
        im = Image.frombytes("RGBA", (stride // 4, h), raw[:stride * h], "raw", "BGRA")
        return im.convert("RGB").crop((0, 0, w, h))
    raise ValueError("fmt %d" % L["fmt"])


# ---------------------------------------------------------------------------------------------- PLD
# pld_tool's kind table is exact for the widget types of the apps it was fitted on [C], but the Sport app uses
# widget types it has never seen (0x02 arc/scrollbar, 0x03 barcode, 0x1a keypad button, 0x22 curve chart, 0x26 path
# view) and types whose kinds were only *fitted* on the launcher [I] and differ here (card 0x06 p7 = u16 not flag,
# dots 0x09 p9/p10 = u32, QR 0x10 p7/p8 = u32, scrollbar 0x17 p10 = u32).  So this module walks a PLB with
# backtracking: the confirmed kinds are fixed, every other (type, prop) tries the pld_tool guess first and then the
# other payload kinds until the whole file parses exactly (strict sanity checks prune garbage parses).  Colours are
# then patched IN PLACE (u32, same size) and the CRC refreshed, so no re-encoding of kinds we do not know is needed.
CONFIRMED_TYPES = (0x0e, 0x0f, 0x0b, 0x0a, 0x04, 0x05, 0x08, 0x0c, 0x0d, 0x14)   # pld_tool [C] tables
_PRI = {0: "c", 1: "c", 2: "s", 3: "f", 4: "h", 5: "e", 6: "r"}
_CANDS = ("w", "h", "s", "e", "r", "f", "l", "p", "x6", "x12", "x2", "x8")


class _PldFail(Exception):
    pass


def pld_walk(b):
    """PLB bytes -> [(widget_id, wtype, pid, kind, payload_offset, value)] for every property (file order).
    Raises ValueError when no consistent parse exists."""
    if b[:4] != PLB_MAGIC:
        raise ValueError("not a PLB")
    size, crc = struct.unpack_from("<II", b, 8)
    if size != len(b) - 32:
        raise ValueError("PLB body length mismatch")
    n = len(b)
    out = []
    chosen = {}

    def need(p, k):
        if p + k > n:
            raise _PldFail("truncated")

    def u16(p):
        need(p, 2)
        return struct.unpack_from("<H", b, p)[0]

    def rs(p):
        ln = u16(p)
        need(p + 2, ln)
        try:
            s = b[p + 2:p + 2 + ln].decode("utf-8")
        except UnicodeDecodeError:
            raise _PldFail("utf8")
        if any(ord(c) < 32 and c not in "\n\t\r" for c in s):
            raise _PldFail("ctrl char")
        return s, p + 2 + ln

    def payload(p, k):
        if k == "e":
            return True, p
        if k in ("c", "w"):
            need(p, 4)
            return struct.unpack_from("<I", b, p)[0], p + 4
        if k == "h":
            return u16(p), p + 2
        if k in ("r", "p"):
            need(p, 8)
            return list(struct.unpack_from("<4h" if k == "r" else "<2i", b, p)), p + 8
        if k == "s":
            return rs(p)
        if k == "f":
            sz = u16(p)
            s, q = rs(p + 2)
            if not s.startswith("/"):
                raise _PldFail("font path")
            return {"size": sz, "path": s}, q
        if k == "l":
            cnt = u16(p)
            if cnt > 256:
                raise _PldFail("list count")
            q, items = p + 2, []
            for _ in range(cnt):
                s, q = rs(q)
                items.append(s)
            return items, q
        m = int(k[1:])
        need(p, m)
        return b[p:p + m].hex(), p + m

    def options(t, pid):
        k = pld_tool.kind_of(t, pid)
        if t in CONFIRMED_TYPES and k:
            return (k,)
        if pid in _PRI:                     # bg, fg, bgimage, font, align, hidden, rect: same kind in every type
            return tuple(x for x in (k, _PRI[pid]) if x) if k != _PRI[pid] else (k,)
        if pid > 0x40 and not k:
            return ()
        # unknown 4-byte props default to "w"; pld_color_props still treats an opaque one as a colour
        rest = [c for c in _CANDS if c != k and not (k in ("c", "w") and c in ("c", "w"))]
        return ((k,) if k else ()) + tuple(rest)

    def widget(p, cont):
        t = u16(p)
        if t > 0x40:
            raise _PldFail("type")
        wid, p = rs(p + 2)
        na = u16(p)
        if na > 64:
            raise _PldFail("attrs")
        p += 2
        for _ in range(na):
            _, p = rs(p)
            _, p = rs(p)
        npr = u16(p)
        if npr > 96:
            raise _PldFail("props")
        return props(t, wid, p + 2, npr, cont)

    def props(t, wid, p, left, cont):
        if not left:
            nc = u16(p)
            if nc > 256:
                raise _PldFail("children")
            return children(p + 2, nc, cont)
        pid = u16(p)
        err = _PldFail("no kind for type %#x prop %d" % (t, pid))
        mark = len(out)
        key = (t, pid)
        fixed = chosen.get(key)                     # one kind per (type, prop) within a file
        for k in ((fixed,) if fixed else options(t, pid)):
            if not fixed:
                chosen[key] = k
            try:
                v, q = payload(p + 2, k)
                out.append((wid, t, pid, "c" if k == "w" and pid in (0, 1) else k, p + 2, v))
                return props(t, wid, q, left - 1, cont)
            except _PldFail as e:
                del out[mark:]
                err = e
            if not fixed:
                del chosen[key]
        raise err

    def children(p, left, cont):
        if not left:
            return cont(p)
        return widget(p, lambda q: children(q, left - 1, cont))

    def done(p):
        if p != n:
            raise _PldFail("trailing bytes")
        return True

    res = [None]

    def run():
        try:
            widget(32, done)
            res[0] = True
        except (_PldFail, RecursionError) as e:
            res[0] = e
    import threading
    old_limit, old_stack = sys.getrecursionlimit(), threading.stack_size()
    sys.setrecursionlimit(max(old_limit, 60000))
    threading.stack_size(128 * 1024 * 1024)
    try:
        th = threading.Thread(target=run)
        th.start()
        th.join()
    finally:
        threading.stack_size(old_stack)
        sys.setrecursionlimit(old_limit)
    if res[0] is not True:
        raise ValueError("PLB walk failed: %s" % res[0])
    return out


def pld_color_props(b):
    """-> [(widget, wtype, pid, offset, argb)] of the 4-byte properties that hold a colour: kind "c" (pld_tool
    tables, or prop 0/1 = bg/foreground of any type), or an opaque (alpha 0xff) u32 of an unconfirmed widget type
    (ints/floats never start with 0xff there; seen: scrollbar 0x17 p15 #ff212121, chart 0x22 p16-19)."""
    res = []
    for wid, t, pid, k, off, v in pld_walk(b):
        if k == "c" or (k == "w" and t not in CONFIRMED_TYPES and (v >> 24) == 0xFF):
            res.append((wid, t, pid, off, v))
    return res


FILL_BG_TYPES = (0x04, 0x06, 0x0e, 0x0f, 0x1a)     # button, card, page, panel, keypad button: bg carries text
WHEEL_TEXT, WHEEL_SELECTED = 11, 12                # wheel (0x14): item colour / selected-item colour


def _saturated(v):
    return _hsv((v >> 16) & 0xFF, (v >> 8) & 0xFF, v & 0xFF)[1] > 0.3


def recolor_pld(b, cmap, log, pills=()):
    d = bytearray(b)
    props = pld_color_props(b)
    # a button drawn on a pill image keeps its label readable: the pill turns light grey, so its text turns black
    on_pill = set()
    if cmap.mode == "dark" and pills:
        on_pill = {wid for wid, t, pid, k, off, v in pld_walk(b) if k == "s" and pid in (2, 12, 13) and v in pills}
    # dark mode, wheels/pickers: the stock look marks the selected row with colour (orange) over white rows; as
    # grey that would make the selected row DARKER than the others.  Selected -> white, other rows -> mid grey.
    wheel_sel = set()
    if cmap.mode == "dark":
        wheel_sel = {wid for wid, t, pid, off, v in props if t == 0x14 and pid == WHEEL_SELECTED and _saturated(v)}
    for wid, t, pid, off, v in props:
        if not (v >> 24) & 0xFF:                    # alpha 0: the "none" sentinel / unused
            continue
        if wid in on_pill and pid == 1 and not _saturated(v) and (v & 0xFF) > 0x80:
            nv = (v & 0xFF000000) | 0x000000
        elif wid in wheel_sel and t == 0x14 and pid == WHEEL_SELECTED:
            nv = 0xFFFFFFFF
        elif wid in wheel_sel and t == 0x14 and pid == WHEEL_TEXT and not _saturated(v):
            nv = (v & 0xFF000000) | 0x8C8C8C
        else:
            nv = cmap.argb(v, ("fill" if t in FILL_BG_TYPES else "flat") if pid == 0 else "text")
        if nv != v:
            struct.pack_into("<I", d, off, nv)
            log.append({"widget": wid, "type": "%#04x" % t, "prop": pid, "from": "#%08x" % v, "to": "#%08x" % nv})
    if bytes(d) == b:
        return b
    struct.pack_into("<I", d, 12, zlib.crc32(bytes(d[32:])) & 0xFFFFFFFF)
    out = bytes(d)
    if [e[:5] for e in pld_walk(out)] != [e[:5] for e in pld_walk(b)]:
        raise AssertionError("PLB structure changed after colour patch")
    try:                                            # strict parser, when it knows every kind of this file
        pld_tool.parse_pld(b)
    except pld_tool.PldError:
        pass
    else:
        pld_tool.parse_pld(out)
    return out


# ---------------------------------------------------------------------------------------------- JS snapshots
def _fmt_like(orig, argb):
    t = orig[1:]
    if len(t) == 6:
        s = "%06x" % (argb & 0xFFFFFF)
    else:
        s = "%08x" % argb
    return "#" + (s.upper() if t.upper() == t and any(c.isalpha() for c in t) else s)


def patch_snapshot(b, cmap, log, js_numbers="opaque", old_id=None, new_id=None, keep_service_id=False):
    """Same-size, in-place literal edits of a JerryScript v17 snapshot. Returns new bytes."""
    s = snap_disasm.Snap(b)
    d = bytearray(b)
    # whole-id matches only: "com.realthread.SportsRecord" is another app and must not become "...monosRecord"
    id_re = re.compile(r"(?<![A-Za-z0-9_])%s(?![A-Za-z0-9_])" % re.escape(old_id)) if old_id else None
    for off, kind, val in s.literal_table():
        p = s.lit_off + off
        if kind == "str":
            n = struct.unpack_from("<H", d, p)[0]
            raw = bytes(d[p + 2:p + 2 + n])
            try:
                txt = raw.decode("utf-8")
            except UnicodeDecodeError:
                continue
            new = txt
            if HEX_COLOR.match(txt):
                t = txt[1:]
                v = int(t, 16) if len(t) == 8 else 0xFF000000 | int(t, 16)
                new = _fmt_like(txt, cmap.argb(v, "flat"))
                log.append({"kind": "color-string", "at": p, "from": txt, "to": new})
            elif cmap.mode == "dark" and txt in JS_STRING_SWAPS:
                new = JS_STRING_SWAPS[txt]
                log.append({"kind": "glow-background-removed", "at": p, "from": txt, "to": new})
            elif old_id and old_id in txt and not id_re.search(txt):
                log.append({"kind": "other-id-string (info)", "at": p, "value": txt})
            elif old_id and old_id in txt and not new_id:
                log.append({"kind": "self-id-string (info)", "at": p, "value": txt})
            elif old_id and old_id in txt and keep_service_id and "#service/" in txt:
                log.append({"kind": "service-id-kept", "at": p, "value": txt})
            elif old_id and old_id in txt:
                if len(new_id) == len(old_id):
                    # equal-length path forms; both rely on the firmware normalising "/./" [I, untested]:
                    #   /system/apps/<old>/...                 -> /user/./apps/<new>/...
                    #   internal://system.apps#<old>/app.prc  -> internal://user.apps#<new>/./app.prc
                    #   (the res: of every popup page; "user.apps#" is the scheme of Timer's own timeruri literal)
                    new = txt.replace("/system/apps/" + old_id + "/", "/user/./apps/" + new_id + "/")
                    new = new.replace("internal://system.apps#" + old_id + "/", "internal://user.apps#" + new_id + "/./")
                    new = id_re.sub(new_id, new)
                    kind = "id-string-REVIEW" if "system.apps#" + new_id in new else "id-string"
                    log.append({"kind": kind, "at": p, "from": txt, "to": new})
                else:
                    log.append({"kind": "id-string-UNPATCHED", "at": p, "value": txt})
            elif "/system/apps/" in txt or "prc://" in txt or "app://" in txt:
                log.append({"kind": "uri-string (info)", "at": p, "value": txt})
            nb = new.encode("utf-8")
            if nb != raw:
                if len(nb) != len(raw):
                    raise AssertionError("length change in literal at %d" % p)
                d[p + 2:p + 2 + n] = nb
        else:
            if val == int(val) and 0x01000000 <= val <= 0xFFFFFFFF:
                v = int(val)
                nv = cmap.argb(v, "text")
                patch = js_numbers == "all" or (js_numbers == "opaque" and v >= 0xFF000000)
                log.append({"kind": "number-color?", "at": p, "from": "0x%08x" % v, "to": "0x%08x" % nv,
                            "patched": patch})
                if patch and nv != v:
                    struct.pack_into("<d" if s.numsize == 8 else "<f", d, p, float(nv))
    out = bytes(d)
    snap_disasm.Snap(out)          # must still parse
    return out


# ---------------------------------------------------------------------------------------------- tree convert
def _files(root):
    for dp, dn, fn in os.walk(root):
        dn.sort()
        for f in sorted(fn):
            full = os.path.join(dp, f)
            yield os.path.relpath(full, root).replace(os.sep, "/"), full


def convert_tree(src_dir, dst_dir, cmap, js_numbers="opaque", new_id=None, keep_service_id=False):
    if os.path.exists(dst_dir):
        shutil.rmtree(dst_dir)
    shutil.copytree(src_dir, dst_dir)
    rep = {"images": [], "layouts": {}, "scripts": {}, "skipped": [], "app_json": None}
    pills = set()
    old_id = None
    aj = os.path.join(dst_dir, "app.json")
    if os.path.exists(aj):
        meta = json.loads(open(aj, "rb").read().decode("utf-8"))
        old_id = meta.get("id")
        if new_id:
            if old_id and len(new_id) != len(old_id):
                rep["warning_id_length"] = ("new id %r (%d) != old id %r (%d): JS literals that name the old id "
                                            "are left unpatched" % (new_id, len(new_id), old_id, len(old_id)))
            raw = open(aj, "rb").read().decode("utf-8")
            raw = raw.replace('"%s"' % old_id, '"%s"' % new_id)
            rep["app_json"] = {"id": [old_id, new_id]}
            if keep_service_id and "service" in meta:
                # skin: the launcher keeps starting the STOCK service at boot and the pages share its dcm/emq
                # channels; nothing in the app starts a service under its own id, so the copy declares none
                # (no chance of a second recorder).
                meta2 = json.loads(raw)
                rep["app_json"]["service_dropped"] = meta2.pop("service")
                # cut the block out of the text (keeps the vendor's formatting); fall back to re-serialising
                cut = re.sub(r',\s*"service"\s*:\s*\[.*?\]\s*(?=\}\s*$)', "\n", raw, flags=re.S)
                if cut != raw and json.loads(cut) == meta2:
                    raw = cut
                else:
                    raw = json.dumps(meta2, indent=2, ensure_ascii=False) + "\n"
            open(aj, "wb").write(raw.encode("utf-8"))
    for rel, full in _files(dst_dir):
        if rel == "_manifest.json":
            continue
        if keep_service_id and rel.startswith("service/"):
            rep.setdefault("untouched", []).append(rel)    # skin: the copy's service never runs; keep it stock
            continue
        b = open(full, "rb").read()
        try:
            if b[:4] == PGF_MAGIC:
                info = {}
                nb = recolor_pgf(b, cmap, info, "glow" if cmap.mode == "dark" and rel in GLOW_IMAGES else None)
                L = pgf_layout(b)
                if info.get("role") == "pill":
                    pills.add(rel)
                rep["images"].append({"path": rel, "w": L["w"], "h": L["h"], "fmt": L["fmt"], "lz4": L["lz4"],
                                      "role": info.get("role"), "bytes": [len(b), len(nb)]})
            elif b[:4] == PLB_MAGIC:
                log = []
                nb = recolor_pld(b, cmap, log, pills)
                if log:
                    rep["layouts"][rel] = log
            elif b[:4] == JRRY_MAGIC:
                log = []
                nb = patch_snapshot(b, cmap, log, js_numbers, old_id, new_id, keep_service_id)
                if log:
                    rep["scripts"][rel] = log
            else:
                continue
        except Exception as e:                       # keep the original bytes, but say so
            rep["skipped"].append({"path": rel, "error": "%s: %s" % (type(e).__name__, e)})
            continue
        if nb != b:
            open(full, "wb").write(nb)
    return rep


def verify_package(prc_bytes):
    """Parse the new container and every blob type we touched."""
    info = prc_tool.parse_prc(prc_bytes)
    n = {"pgf": 0, "pld": 0, "js": 0}
    seen = set()
    for L in info["locales"]:
        for e in L["entries"]:
            if (e["off"], e["size"]) in seen:
                continue
            seen.add((e["off"], e["size"]))
            blob = prc_bytes[e["off"]:e["off"] + e["size"]]
            if blob[:4] == PGF_MAGIC:
                pgf_raw(blob)
                n["pgf"] += 1
            elif blob[:4] == PLB_MAGIC:
                pld_walk(blob)
                if struct.unpack_from("<I", blob, 12)[0] != zlib.crc32(blob[32:]) & 0xFFFFFFFF:
                    raise ValueError("PLB CRC mismatch at %#x" % e["off"])
                n["pld"] += 1
            elif blob[:4] == JRRY_MAGIC:
                snap_disasm.Snap(blob)
                n["js"] += 1
    return n


# ---------------------------------------------------------------------------------------------- contact sheets
def collect_images(root):
    out = []
    for rel, full in _files(root):
        b = open(full, "rb").read(4)
        if b == PGF_MAGIC:
            out.append((rel, full))
    return out


def contact_sheet(items, out_png, title, cell=150, cols=8):
    """items = [(label, [PIL images...])] ; each item = one cell holding its images side by side."""
    from PIL import Image, ImageDraw
    if not items:
        return None
    per = max(len(ims) for _, ims in items)
    cw = cell * per + 8 * (per - 1)
    cols = max(1, min(cols, 1600 // (cw + 10)))
    rows = (len(items) + cols - 1) // cols
    lab = 14
    W = cols * (cw + 10) + 10
    H = 30 + rows * (cell + lab + 12) + 10
    sheet = Image.new("RGB", (W, H), (24, 24, 24))
    dr = ImageDraw.Draw(sheet)
    dr.text((10, 8), title, fill=(230, 230, 230))
    for k, (label, ims) in enumerate(items):
        r, c = divmod(k, cols)
        x0 = 10 + c * (cw + 10)
        y0 = 30 + r * (cell + lab + 12)
        for j, im in enumerate(ims):
            bx = x0 + j * (cell + 8)
            sheet.paste((0, 0, 0), (bx, y0, bx + cell, y0 + cell))
            t = im.copy()
            t.thumbnail((cell, cell))
            sheet.paste(t, (bx + (cell - t.width) // 2, y0 + (cell - t.height) // 2))
        name = label if len(label) <= cw // 6 else "..." + label[-(cw // 6 - 3):]
        dr.text((x0, y0 + cell + 2), name, fill=(170, 170, 170))
    sheet.save(out_png)
    return out_png


def _colourfulness(im):
    cols = im.getcolors(1 << 20) or []
    tot = sum(c for c, _ in cols) or 1
    return sum(c for c, (r, g, b) in cols if max(r, g, b) > 40 and _hsv(r, g, b)[1] > 0.35) / float(tot)


def sheets(orig_dir, mono_dir, outdir, cmap_desc, per_page=96):
    """Paged sheets (identical images listed once, most colourful first):
    sheet_before_N.png, sheet_after_N.png (same order) and sheet_compare_N.png (before | after pairs)."""
    import hashlib
    pairs, seen = [], set()
    for rel, full in collect_images(orig_dir):
        data = open(full, "rb").read()
        h = hashlib.md5(data).digest()
        if h in seen:
            continue
        seen.add(h)
        try:
            a = pgf_to_pil(data)
            b = pgf_to_pil(open(os.path.join(mono_dir, *rel.split("/")), "rb").read())
        except Exception:
            continue
        pairs.append((-_colourfulness(a), rel, a, b))
    pairs.sort(key=lambda x: (x[0], x[1]))
    made = []
    npages = (len(pairs) + per_page - 1) // per_page
    for pg in range(npages):
        chunk = pairs[pg * per_page:(pg + 1) * per_page]
        tag = "page %d/%d, %d unique images" % (pg + 1, npages, len(pairs))
        made.append(contact_sheet([(r, [a]) for _, r, a, _ in chunk],
                                  os.path.join(outdir, "sheet_before_%d.png" % (pg + 1)),
                                  "BEFORE (drawn on black) %s" % tag, cell=96, cols=12))
        made.append(contact_sheet([(r, [b]) for _, r, _, b in chunk],
                                  os.path.join(outdir, "sheet_after_%d.png" % (pg + 1)),
                                  "AFTER %s  %s" % (cmap_desc, tag), cell=96, cols=12))
        made.append(contact_sheet([(r, [a, b]) for _, r, a, b in chunk],
                                  os.path.join(outdir, "sheet_compare_%d.png" % (pg + 1)),
                                  "BEFORE | AFTER  %s  %s" % (cmap_desc, tag), cell=96, cols=8))
    return [m for m in made if m]


# ---------------------------------------------------------------------------------------------- commands
def cmd_convert(src, outdir, mode="dark", weight=0.5, tint="#ffffff", new_id=None, js_numbers="opaque",
                make_sheets=True, keep_service_id=False):
    cmap = ColorMap(mode, weight, parse_tint(tint))
    os.makedirs(outdir, exist_ok=True)
    orig = os.path.join(outdir, "orig")
    mono = os.path.join(outdir, "mono")
    if os.path.isdir(src):
        if not os.path.exists(os.path.join(src, "_manifest.json")):
            raise SystemExit("%s: not a prc_tool unpack dir (no _manifest.json)" % src)
        if os.path.abspath(src) != os.path.abspath(orig):
            if os.path.exists(orig):
                shutil.rmtree(orig)
            shutil.copytree(src, orig)
        src_bytes = prc_tool.pack(orig)
    else:
        src_bytes = open(src, "rb").read()
        if os.path.exists(orig):
            shutil.rmtree(orig)
        prc_tool.unpack(src, orig)
    # the untouched unpack must repack byte-exact, otherwise do not trust the pipeline
    if prc_tool.pack(orig) != src_bytes:
        raise SystemExit("unpack/pack of the source is not byte-exact; refusing to build")
    rep = convert_tree(orig, mono, cmap, js_numbers, new_id, keep_service_id)
    meta = json.loads(open(os.path.join(mono, "app.json"), "rb").read().decode("utf-8")) \
        if os.path.exists(os.path.join(mono, "app.json")) else {"id": "app"}
    out_prc = os.path.join(outdir, "%s.prc" % meta.get("id", "app"))
    data = prc_tool.pack(mono, out_prc)
    rep["verify"] = verify_package(data)
    rep["source"] = {"bytes": len(src_bytes)}
    rep["output"] = {"path": out_prc, "bytes": len(data)}
    rep["colormap"] = {"mode": mode, "weight": weight, "tint": tint}
    if make_sheets:
        rep["sheets"] = sheets(orig, mono, outdir, "mode=%s tint=%s" % (mode, tint) if mode == "dark"
                               else "mode=%s weight=%s tint=%s" % (mode, weight, tint))
    with open(os.path.join(outdir, "report.json"), "w", encoding="utf-8") as f:
        json.dump(rep, f, indent=1)
    js_colors = sum(1 for v in rep["scripts"].values() for e in v if e["kind"] == "color-string")
    js_nums = sum(1 for v in rep["scripts"].values() for e in v if e["kind"] == "number-color?")
    js_nums_p = sum(1 for v in rep["scripts"].values() for e in v if e["kind"] == "number-color?" and e["patched"])
    unp = sum(1 for v in rep["scripts"].values() for e in v if e["kind"] in ("id-string-UNPATCHED", "id-string-REVIEW"))
    print("wrote %s  %d bytes (source %d)" % (out_prc, len(data), len(src_bytes)))
    print("  images recoloured %d, layouts changed %d (%d colour props), JS colour strings %d, "
          "JS colour-like numbers %d (patched %d), id literals to review %d, skipped %d"
          % (len(rep["images"]), len(rep["layouts"]), sum(len(v) for v in rep["layouts"].values()), js_colors,
             js_nums, js_nums_p, unp, len(rep["skipped"])))
    print("  verify: %s   report: %s" % (rep["verify"], os.path.join(outdir, "report.json")))
    for s in rep.get("sheets", []):
        print("  sheet: %s" % s)
    return rep


def selftest():
    ok = [0, 0]

    def check(name, cond):
        ok[0 if cond else 1] += 1
        print("%s  %s" % ("ok  " if cond else "FAIL", name))

    import random
    rnd = random.Random(7)
    for n in (0, 1, 5, 13, 64, 1000, 70000):
        data = bytes(rnd.choice(b"aab\0\0\0xyz") for _ in range(n))
        c = lz4_block_compress(data)
        check("lz4 round trip %d bytes" % n, pld_tool.lz4_block_decompress(c, n) == data)
    try:
        import lz4.block as L4
        data = bytes(rnd.randrange(4) for _ in range(50000)) + bytes(30000)
        check("lz4 encoder accepted by python-lz4", L4.decompress(lz4_block_compress(data), uncompressed_size=len(data)) == data)
    except ImportError:
        pass
    cm = ColorMap("blend", 0.5)
    check("map keeps black/white/gray", cm.argb(0xFF000000) == 0xFF000000 and cm.argb(0xFFFFFFFF) == 0xFFFFFFFF
          and cm.argb(0xFF808080) == 0xFF808080)
    check("map keeps alpha", cm.argb(0x40FF0000) >> 24 == 0x40)
    r, g, b = cm.rgb(255, 0, 0)
    check("blend red is gray", r == g == b and 0 < r < 255)
    for mode in ("luma", "value", "blend"):
        m = ColorMap(mode)
        bad = 0
        for _ in range(2000):
            a = rnd.randrange(256)
            pr, pg, pb = (rnd.randrange(a + 1) for _ in range(3))
            bad += max(m.rgb(pr, pg, pb)) > a
        check("premultiplied stays premultiplied (%s)" % mode, bad == 0)
    # real apps from the watch dump, if this checkout has them unpacked somewhere
    here = os.path.dirname(os.path.abspath(__file__))
    cands = [os.path.join(here, "..", "watch-dump", "system", "apps", a, "app.prc")
             for a in ("com.realthread.Timer", "com.realthread.Calculator")]
    for prc in cands:
        if not os.path.exists(prc):
            continue
        tmp = tempfile.mkdtemp(prefix="exmono_")
        try:
            rep = cmd_convert(prc, tmp, new_id=None, make_sheets=False)
            data = open(rep["output"]["path"], "rb").read()
            check("%s: converts, repacks, verifies" % os.path.basename(os.path.dirname(prc)),
                  not rep["skipped"] and rep["verify"]["pgf"] == len(rep["images"]))
            # every recoloured image is gray
            mono = os.path.join(tmp, "mono")
            nongray = 0
            for rel, full in collect_images(mono):
                im = pgf_to_pil(open(full, "rb").read())
                nongray += sum(1 for c in im.getcolors(1 << 20) or [] if not (c[1][0] == c[1][1] == c[1][2]))
            check("%s: all output pixels gray" % os.path.basename(os.path.dirname(prc)), nongray == 0)
            check("%s: same blob count" % os.path.basename(os.path.dirname(prc)),
                  len(prc_tool.parse_prc(data)["locales"][0]["entries"]) ==
                  len(prc_tool.parse_prc(open(prc, "rb").read())["locales"][0]["entries"]))
        finally:
            shutil.rmtree(tmp, ignore_errors=True)
    print("%d ok, %d failed" % tuple(ok))
    return 1 if ok[1] else 0


def main(argv):
    if not argv or argv[0] in ("-h", "--help"):
        print(__doc__)
        return 0
    if argv[0] == "--selftest":
        return selftest()
    if argv[0] == "sheet" and len(argv) == 3:
        items = [(rel, [pgf_to_pil(open(full, "rb").read())]) for rel, full in collect_images(argv[1])]
        print(contact_sheet(items, argv[2], "%s (%d images)" % (argv[1], len(items))))
        return 0
    if argv[0] == "convert" and len(argv) >= 3:
        opts = {"mode": "dark", "weight": 0.5, "tint": "#ffffff", "new_id": None, "js_numbers": "opaque",
                "make_sheets": True}
        rest = argv[3:]
        i = 0
        while i < len(rest):
            a = rest[i]
            if a in ("--mode", "--weight", "--tint", "--new-id", "--js-numbers"):
                v = rest[i + 1]
                i += 2
                key = a[2:].replace("-", "_")
                opts[key] = float(v) if key == "weight" else v
            elif a == "--keep-service-id":
                opts["keep_service_id"] = True
                i += 1
            elif a == "--no-sheets":
                opts["make_sheets"] = False
                i += 1
            else:
                print("unknown option %s" % a)
                return 2
        cmd_convert(argv[1], argv[2], **opts)
        return 0
    print(__doc__)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
