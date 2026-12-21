#!/usr/bin/env python3
"""Offline screen renderer for the DFUTURE / RT-Thread PersimWear watch (410 x 502, rounded corners r 115).

Draws what a page or watch-face panel looks like, as a PNG, straight from the packaged files: no watch, no
Bluetooth.  Doc: docs/screen-render.md.  Needs Pillow; everything else is stdlib + scripts/pld_tool.py,
scripts/prc_tool.py.

    python -I scripts/screen_render.py render INPUT [--panel NAME] [--data id=text ...] [--data-json FILE|JSON]
                                       [--boxes] [--scale N] [--time HH:MM[:SS]] [--show-hidden] -o OUT.png
    python -I scripts/screen_render.py list   INPUT [--panel NAME] [--layouts-only] [--images] [--data ...]
    python -I scripts/screen_render.py --selftest

INPUT is one of
    app.prc / face.dial         a CR container (watch-dump/system/apps/*/app.prc, assets/dials/*.dial, ...)
    a directory                 a `prc_tool.py unpack` output (named files or %08x.bin), an app source tree
                                (samples/claude_usage: pages/<p>/<p>.layout.json + images/*.png) or a face
                                source dir (samples/faces/<name>: main.json + images/*.png)
    a .pld or layout .json      one layout; images are looked up in the enclosing app/face directory
Extra image/font sources: --res PATH (repeatable; a container or directory).

--panel picks the layout: full name (pages/main/main.pld), short name (main, mainWindow, mainoff), the root
widget id, or the 8-hex name hash.  Default: pages/mainWindow, pages/main, panels/main, the face's panel, else
the first page.  `list --layouts-only` shows what is there.

--data sets what the page's JavaScript would set with setData (applied before drawing and in `list`):
    --data lbl_big=558M              text of a label/button/textbox, or the image path of an imagebox
    --data lbl_big.color=#ffd97757   colour (#aarrggbb / #rrggbb / 0x...); also .bg for the background
    --data bar_3.rect=187,330,36,72  rect x,y,w,h (local to the parent); also .x .y .w .h
    --data dot_live.hide=1           hide (or .visible=0); .visible=1 / .hide=0 shows an initially hidden widget
    --data H_S.image=images/HOUR_2.png
--data-json takes a file or inline JSON shaped like the setData argument:
    {"lbl_big": {"value": "558M", "foreground": 4294967295}, "dot_live": {"hide": true},
     "bar_0": {"rect": {"x": 43, "y": 400, "width": 36, "height": 2}}, "WEEK": "images/0WEEK_3.png"}

`list` prints JSON lines: one {"layout": ...} line per layout, then one line per widget with local and absolute
rect, text, colours, font, image refs (with the decoded size or "missing"), hidden flag and handler attrs.

What is exact and what is approximated: see docs/screen-render.md.  In short: geometry, colours, images (PGF fmt
1/4/6 and PNG), z-order and the hidden flag come from the files; the font is the watch's own Gilroy-Medium
(extracted from the launcher container) but the firmware's text rasteriser/metrics are approximated; anything the
page's JS sets at runtime must be passed with --data; list widgets, pickers, sliders etc. are drawn as labelled
placeholders.
"""
import argparse
import io
import json
import os
import struct
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
sys.path.insert(0, HERE)
import pld_tool  # noqa: E402
import prc_tool  # noqa: E402

try:
    from PIL import Image, ImageDraw, ImageFont
except ImportError:                                    # pragma: no cover
    sys.exit("screen_render.py needs Pillow (pip install pillow)")

W, H, RADIUS = 410, 502, 115
PGF_MAGIC, PNG_MAGIC, PLB_MAGIC, CR1 = b"PGF\0", b"\x89PNG", b"PLB\0", b"CR\x01\0"
TEXT_TYPES = {"label", "textbox", "button"}
PLACEHOLDER_TYPES = {"listctrl", "wheel", "canvas", "anim", "card", "dots", "slider", "switch", "checkbox"}
ALIGN_WORD = {v: k for k, v in pld_tool.ALIGN_NAMES.items()}
BOX_COLOURS = {"label": (0, 220, 255), "textbox": (0, 220, 255), "button": (255, 70, 220), "imagebox": (90, 255, 90),
               "panel": (255, 220, 0), "page": (255, 220, 0), "clock": (255, 150, 0)}
LAUNCHER_PRC = "watch-dump/system/apps/launcher/app.prc"
DEFAULT_PANELS = ("pages/mainWindow/mainWindow.pld", "pages/main/main.pld", "panels/main.pld")


class RenderError(Exception):
    pass


# ============================================================================================= image decoding
def _lz4_block(src, rawlen):
    """LZ4 block (no frame header) -> bytes.  Like pld_tool.lz4_block_decompress, with slice copies."""
    i, n, out = 0, len(src), bytearray()
    while i < n:
        t = src[i]
        i += 1
        ll = t >> 4
        if ll == 15:
            while True:
                x = src[i]
                i += 1
                ll += x
                if x != 255:
                    break
        out += src[i:i + ll]
        i += ll
        if i >= n:
            break
        off = src[i] | (src[i + 1] << 8)
        i += 2
        ml = t & 15
        if ml == 15:
            while True:
                x = src[i]
                i += 1
                ml += x
                if x != 255:
                    break
        ml += 4
        start = len(out) - off
        if off >= ml:
            out += out[start:start + ml]
        else:
            for k in range(ml):
                out.append(out[start + k])
    if len(out) != rawlen:
        raise RenderError("lz4: got %d bytes, expected %d" % (len(out), rawlen))
    return bytes(out)


def pgf_image(blob):
    """PGF (docs/prc-format.md 7.1) -> PIL RGBA, straight alpha.  fmt 1 = premultiplied B,G,R,A;
    fmt 6 = 8-bit index + premultiplied BGRA palette; fmt 4 = same, palette opaque."""
    fo = struct.unpack_from("<I", blob, 24)[0]
    w, h, stride, fmt, comp = struct.unpack_from("<HHHBB", blob, fo)
    p, ncol = fo + 8, 0
    if fmt in (4, 6):
        ncol = struct.unpack_from("<H", blob, p)[0]
        p += 2
    raw_size = struct.unpack_from("<I", blob, p)[0]
    p += 4
    if comp:
        csz = struct.unpack_from("<I", blob, p)[0]
        raw = _lz4_block(blob[p + 4:p + 4 + csz], raw_size)
    else:
        raw = blob[p:p + raw_size]
    if fmt == 1:
        im = Image.frombuffer("RGBa", (w, h), raw[:stride * h], "raw", "RGBa", stride, 1).convert("RGBA")
        b, g, r, a = im.split()                         # bytes were B,G,R,A
        return Image.merge("RGBA", (r, g, b, a))
    if fmt in (4, 6):
        idx = Image.frombuffer("L", (stride, h), raw[:stride * h], "raw", "L", stride, 1).crop((0, 0, w, h))
        pal = raw[stride * h:stride * h + 4 * ncol]
        luts = ([0] * 256, [0] * 256, [0] * 256, [0] * 256)
        for i in range(min(ncol, 256)):
            bb, gg, rr, aa = pal[4 * i:4 * i + 4]
            if fmt == 4:
                aa = 255
            elif 0 < aa < 255:
                bb, gg, rr = (min(255, c * 255 // aa) for c in (bb, gg, rr))
            luts[0][i], luts[1][i], luts[2][i], luts[3][i] = rr, gg, bb, aa
        return Image.merge("RGBA", [idx.point(l) for l in luts])
    raise RenderError("PGF fmt %d not supported" % fmt)


def decode_image(blob):
    if blob[:4] == PGF_MAGIC:
        return pgf_image(blob)
    return Image.open(io.BytesIO(blob)).convert("RGBA")


# ============================================================================================= sources
def _norm(path):
    p = str(path).strip()
    if "#" in p and "://" in p:                         # internal://mount#path
        p = p.split("#", 1)[1]
    return p.lstrip("/")


def _short(name):
    base = name.replace("\\", "/").split("/")[-1]
    for ext in (".layout.json", ".pld", ".json", ".bin"):
        if base.endswith(ext):
            return base[:-len(ext)]
    return base


def _layout_name_from_root(root_id, have):
    for cand in ("pages/%s/%s.pld" % (root_id, root_id), "panels/%s.pld" % root_id):
        if prc_tool.bkdr131(cand) in have:
            return cand
    return None


class Layout(object):
    def __init__(self, name, tree, origin, hsh=None):
        self.name, self.tree, self.origin, self.hash = name, tree, origin, hsh
        self.short = _short(name)

    def matches(self, key):
        k = key.strip().lower()
        return k in (self.name.lower(), self.short.lower(), str(self.tree.get("id", "")).lower(),
                     ("%08x" % self.hash) if self.hash is not None else "-")


def _tree_from_pld(blob):
    return pld_tool.to_json(pld_tool.parse_pld(blob))


class ContainerSource(object):
    """A CR v1 container (.prc / .dial)."""

    def __init__(self, path, data=None, locale="en-US"):
        self.path = path
        data = data if data is not None else open(path, "rb").read()
        info = prc_tool.parse_prc(data)
        tables = {L["name"]: L for L in info["locales"]}
        table = tables.get(locale) or tables.get("default") or info["locales"][0]
        self.blobs = {e["hash"]: data[e["off"]:e["off"] + e["size"]] for e in table["entries"]}
        self._data, self._info = data, info

    def get(self, path):
        return self.blobs.get(prc_tool.bkdr131(_norm(path)))

    def app_json(self):
        b = self.get("app.json")
        try:
            return json.loads(b.decode("utf-8")) if b else None
        except ValueError:
            return None

    def images(self, layouts=()):
        """-> [(name or '%08x', blob)] for every image blob; names from prc_tool's dictionary, strings found in
        the container's code/layouts, and every string property of the given layouts."""
        names = dict(prc_tool._candidate_names(self._data, self._info))
        for L in layouts:
            for v in _strings_in(L.tree):
                names.setdefault(prc_tool.bkdr131(_norm(v)), _norm(v))
        out = []
        for h, b in self.blobs.items():
            if b[:4] in (PGF_MAGIC, PNG_MAGIC):
                out.append((prc_tool.name_for(h) or names.get(h) or "%08x" % h, b))
        return sorted(out)

    def layouts(self):
        extra = None
        out = []
        for h, b in sorted(self.blobs.items(), key=lambda kv: kv[0]):
            if b[:4] != PLB_MAGIC:
                continue
            try:
                tree = _tree_from_pld(b)
            except pld_tool.PldError as e:
                tree = {"type": "page", "id": "?", "props": {"rect": [0, 0, W, H]}, "_error": str(e)}
            name = prc_tool.name_for(h)
            if name is None:
                if extra is None:
                    extra = prc_tool._candidate_names(self._data, self._info)
                name = extra.get(h) or _layout_name_from_root(tree.get("id", ""), self.blobs) or "%08x.pld" % h
            out.append(Layout(name, tree, self.path, h))
        return sorted(out, key=lambda L: L.name)


def _strings_in(tree):
    out = []
    for v in _props(tree).values():
        if isinstance(v, str) and "/" in v:
            out.append(v)
    for c in tree.get("children") or []:
        out.extend(_strings_in(c))
    return out


class DirSource(object):
    """An unpacked container, an app source tree or a face source dir."""

    def __init__(self, path):
        self.path = os.path.abspath(path)

    def get(self, path):
        p = _norm(path)
        for cand in (os.path.join(self.path, *p.split("/")), os.path.join(self.path, "res", *p.split("/")),
                     os.path.join(self.path, "%08x.bin" % prc_tool.bkdr131(p))):
            if os.path.isfile(cand):
                return open(cand, "rb").read()
        return None

    def app_json(self):
        for n in ("app.json", "face.json"):
            b = self.get(n)
            if b:
                try:
                    return json.loads(b.decode("utf-8"))
                except ValueError:
                    pass
        return None

    def images(self, layouts=()):
        out = []
        for dp, dns, fns in os.walk(self.path):
            dns[:] = sorted(d for d in dns if not d.startswith((".", "__")))
            for fn in sorted(fns):
                if fn.lower().endswith((".png", ".bin", ".pgf")):
                    fp = os.path.join(dp, fn)
                    with open(fp, "rb") as f:
                        b = f.read()
                    if b[:4] in (PGF_MAGIC, PNG_MAGIC):
                        out.append((os.path.relpath(fp, self.path).replace("\\", "/"), b))
        return out

    def layouts(self):
        out, hashed = [], []
        for dp, dns, fns in os.walk(self.path):
            dns[:] = sorted(d for d in dns if not d.startswith((".", "out", "__")))
            for fn in sorted(fns):
                fp = os.path.join(dp, fn)
                rel = os.path.relpath(fp, self.path).replace("\\", "/")
                L = _layout_from_file(fp, rel)
                if L is None:
                    continue
                if fn.endswith(".bin"):
                    hashed.append(L)
                else:
                    out.append(L)
        have = {prc_tool.bkdr131(x.name) for x in out}
        for L in hashed:                                 # %08x.bin layouts from a prc_tool unpack
            h = int(_short(L.name), 16) if all(c in "0123456789abcdef" for c in _short(L.name)) else None
            nm = prc_tool.name_for(h) if h is not None else None
            if nm is None and h is not None:
                nm = _layout_name_from_root(L.tree.get("id", ""), {h})
            L.name, L.short, L.hash = nm or L.name, _short(nm or L.name), h
            if prc_tool.bkdr131(L.name) not in have:
                out.append(L)
        return sorted(out, key=lambda L: L.name)


def _layout_from_file(fp, rel=None):
    rel = rel or os.path.basename(fp)
    fn = os.path.basename(fp)
    try:
        if fn.endswith((".pld", ".bin")):
            with open(fp, "rb") as f:
                head = f.read(4)
            if head != PLB_MAGIC:
                return None
            return Layout(rel, _tree_from_pld(open(fp, "rb").read()), fp, prc_tool.bkdr131(rel))
        if fn.endswith(".json") and fn not in ("app.json", "face.json", "_manifest.json"):
            if os.path.getsize(fp) > 2_000_000:
                return None
            doc = json.load(open(fp, encoding="utf-8"))
            if isinstance(doc, dict) and "layout" in doc and "type" not in doc:
                doc = doc["layout"]
            if not (isinstance(doc, dict) and "type" in doc and "id" in doc and ("props" in doc or "children" in doc)):
                return None
            if fn.endswith(".layout.json"):
                name = rel[:-len(".layout.json")] + ".pld"
            elif "/" not in rel:                         # face source dir: main.json -> panels/main.pld
                name = "panels/%s.pld" % fn[:-5]
            else:
                name = rel[:-5] + ".pld"
            return Layout(name, doc, fp, prc_tool.bkdr131(name))
    except (ValueError, OSError, pld_tool.PldError, struct.error):
        return None
    return None


def _app_root_for(fp):
    """Directory that holds a single layout file's images: walk up to the app/face root."""
    d = os.path.dirname(os.path.abspath(fp))
    for _ in range(4):
        if any(os.path.exists(os.path.join(d, m)) for m in ("app.json", "face.json", "images", "_manifest.json")):
            return d
        nd = os.path.dirname(d)
        if nd == d:
            break
        d = nd
    return os.path.dirname(os.path.abspath(fp))


def open_source(path, locale="en-US"):
    """-> (primary source or None, [layouts])."""
    if os.path.isdir(path):
        s = DirSource(path)
        return s, s.layouts()
    if not os.path.isfile(path):
        raise RenderError("no such file or directory: %s" % path)
    with open(path, "rb") as f:
        head = f.read(4)
    if head == CR1:
        s = ContainerSource(path, locale=locale)
        return s, s.layouts()
    L = _layout_from_file(path, os.path.basename(path))
    if L is None:
        raise RenderError("%s: not a CR container, PLB layout or layout JSON" % path)
    root = _app_root_for(path)
    rel = os.path.relpath(os.path.abspath(path), root).replace("\\", "/")
    if rel.endswith(".layout.json"):
        rel = rel[:-len(".layout.json")] + ".pld"
    L.name, L.short = rel, _short(rel)
    return DirSource(root), [L]


def pick_layout(layouts, key, app_json=None):
    if key:
        hits = [L for L in layouts if L.matches(key)]
        if not hits:
            raise RenderError("no layout %r; have: %s" % (key, ", ".join(L.name for L in layouts)))
        exact = [L for L in hits if L.name == key or L.short == key]
        return (exact or hits)[0]
    if not layouts:
        raise RenderError("no layouts found")
    by = {L.name: L for L in layouts}
    want = list(DEFAULT_PANELS)
    if app_json and app_json.get("id") and not app_json.get("jsonVersion"):
        parts = str(app_json["id"]).split(".")
        if len(parts) > 2:
            want.append("panels/%s.pld" % parts[2])
    for n in want:
        if n in by:
            return by[n]
    pages = [L for L in layouts if L.name.startswith("pages/")]
    return (pages or layouts)[0]


# ============================================================================================= fonts
class Fonts(object):
    """Maps layout font paths to TTF bytes.  defaultFont / Gilroy* -> the watch's own fonts/Gilroy-Medium.ttf
    (shipped inside the launcher container).  Bold is faked with a 1 px stroke [I]."""

    def __init__(self, sources, override=None):
        self.sources, self.override = sources, override
        self._bytes, self._cache, self.used = {}, {}, set()
        self.gilroy = None

    def _find_gilroy(self):
        if self.gilroy is not None:
            return self.gilroy
        for s in self.sources:
            b = s.get("fonts/Gilroy-Medium.ttf")
            if b:
                self.gilroy = (b, "Gilroy-Medium (%s)" % os.path.basename(getattr(s, "path", "?")))
                return self.gilroy
        data = None
        lp = os.path.join(REPO, *LAUNCHER_PRC.split("/"))
        if os.path.isfile(lp):
            data = open(lp, "rb").read()
        else:
            try:
                data = subprocess.run(["git", "-C", REPO, "show", "watch-dump:" + LAUNCHER_PRC],
                                      capture_output=True, timeout=60).stdout or None
            except (OSError, subprocess.SubprocessError):
                data = None
        if data and data[:4] == CR1:
            try:
                b = ContainerSource("launcher", data).get("fonts/Gilroy-Medium.ttf")
                if b:
                    self.gilroy = (b, "Gilroy-Medium (launcher app.prc)")
                    return self.gilroy
            except (ValueError, struct.error):
                pass
        self.gilroy = (None, None)
        return self.gilroy

    def _fallback_file(self):
        for p in (os.path.join(REPO, "assets", "fonts", "Inter.ttf"), r"C:\Windows\Fonts\segoeui.ttf",
                  r"C:\Windows\Fonts\arial.ttf", "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
                  "/System/Library/Fonts/Helvetica.ttc"):
            if os.path.isfile(p):
                return p
        return None

    def get(self, path, size):
        """-> (FreeTypeFont, stroke_width)."""
        path = path or pld_tool.DEFAULT_FONT
        size = max(4, int(size or 24))
        key = (path, size)
        if key in self._cache:
            return self._cache[key]
        bold = "bold" in path.lower()
        src, label = None, None
        if self.override:
            src, label = open(self.override, "rb").read(), os.path.basename(self.override)
        else:
            for s in self.sources:                         # a font bundled in the app/face itself
                b = s.get(path)
                if b and b[:4] in (b"\0\1\0\0", b"OTTO", b"true"):
                    src, label = b, path
                    break
            if src is None and "honorsanscondensed" in path.lower():
                p = os.path.join(REPO, "assets", "fonts", "BarlowCondensed-Medium.ttf")
                if os.path.isfile(p):
                    src, label = open(p, "rb").read(), "BarlowCondensed-Medium (stand-in for HONORSansCondensed)"
            if src is None:
                src, label = self._find_gilroy()
            if src is None:
                fb = self._fallback_file()
                if fb:
                    src, label = open(fb, "rb").read(), os.path.basename(fb) + " (fallback)"
        if src is None:
            font, label = ImageFont.load_default(size), "PIL default (fallback)"
        else:
            font = ImageFont.truetype(io.BytesIO(src), size)
        self.used.add("%s -> %s%s" % (path, label, " +fake bold" if bold else ""))
        self._cache[key] = (font, 1 if bold and size >= 14 else 0)
        return self._cache[key]


# ============================================================================================= widget model
def _props(w):
    p = w.get("props") or {}
    if isinstance(p, list):
        p = {k: v for k, v in p}
    return dict(p)


def _type(w):
    t = w.get("type")
    if isinstance(t, int):
        return pld_tool.TYPE_BY_ID.get(t, "%#04x" % t)
    if isinstance(t, str) and t.startswith("0x"):
        return pld_tool.TYPE_BY_ID.get(int(t, 16), t)
    return t


def colour(v):
    """'#aarrggbb' / '#rrggbb' / int ARGB -> (r, g, b, a) or None for fully transparent."""
    if v is None or v is False:
        return None
    if isinstance(v, (list, tuple)):
        return tuple(v) if len(v) == 4 else tuple(v) + (255,)
    if isinstance(v, str):
        t = v.strip().lstrip("#")
        if t.lower().startswith("0x"):
            t = t[2:]
        n = int(t, 16)
        if len(t) <= 6:
            n |= 0xff000000
    else:
        n = int(v)
    a = (n >> 24) & 255
    if a == 0:
        return None
    return ((n >> 16) & 255, (n >> 8) & 255, n & 255, a)


def _parse_bool(s):
    return str(s).strip().lower() in ("1", "true", "yes", "on", "y")


def _parse_rect(v):
    if isinstance(v, dict):
        return [int(v.get("x", 0)), int(v.get("y", 0)), int(v.get("width", v.get("w", 0))),
                int(v.get("height", v.get("h", 0)))]
    if isinstance(v, str):
        v = [x for x in v.replace(" ", "").split(",") if x]
    return [int(float(x)) for x in v][:4]


def parse_data_args(items, json_args):
    """--data / --data-json -> {id: setData-style dict}."""
    data = {}

    def put(wid, key, val):
        data.setdefault(wid, {})[key] = val

    for js in json_args or []:
        txt = open(js, encoding="utf-8").read() if os.path.isfile(js) else js
        doc = json.loads(txt)
        for wid, v in doc.items():
            if isinstance(v, dict):
                for k, x in v.items():
                    put(wid, k, x)
            else:
                put(wid, "value", v)
    for it in items or []:
        if "=" not in it:
            raise RenderError("--data wants id=value or id.prop=value, got %r" % it)
        k, v = it.split("=", 1)
        if "." in k:
            wid, prop = k.rsplit(".", 1)
        else:
            wid, prop = k, "value"
        prop = prop.lower()
        if prop == "rect":
            put(wid, "rect", _parse_rect(v))
        elif prop in ("x", "y", "w", "h", "width", "height"):
            put(wid, "_" + {"width": "w", "height": "h"}.get(prop, prop), int(float(v)))
        elif prop in ("hide", "hidden"):
            put(wid, "hide", _parse_bool(v))
        elif prop == "visible":
            put(wid, "visible", _parse_bool(v))
        elif prop in ("color", "colour", "foreground", "fg"):
            put(wid, "foreground", v)
        elif prop in ("bg", "background"):
            put(wid, "background", v)
        elif prop in ("image", "src"):
            put(wid, "image", v)
        elif prop in ("text", "value"):
            put(wid, "value", v.replace("\\n", "\n"))
        elif prop in ("bgimage",):
            put(wid, "bgimage", v)
        else:
            raise RenderError("--data: unknown property %r (use value/text/image/color/bg/rect/x/y/w/h/hide/"
                              "visible)" % prop)
    return data


def apply_data(w, ov):
    """Apply one setData-style override (dict) to a JSON widget (in place)."""
    t, p = _type(w), _props(w)
    for k, v in ov.items():
        if k == "value":
            if isinstance(v, (int, float)) and t == "clock":
                p["_time_ms"] = v
            elif t == "imagebox":
                p["image"] = v
            elif t in ("panel", "page") and isinstance(v, str) and v.endswith((".png", ".jpg", ".bmp")):
                p["bgimage"] = v
            else:
                p["text"] = "" if v is None else str(v)
        elif k == "text":
            p["text"] = str(v)
        elif k in ("image", "src"):
            p["image"] = v
        elif k == "bgimage":
            p["bgimage"] = v
        elif k in ("foreground", "color"):
            p["color"] = v
        elif k in ("background", "bg"):
            if isinstance(v, str) and v.endswith((".png", ".jpg", ".bmp")):
                p["bgimage"] = v
            else:
                p["bg"] = v
        elif k == "rect":
            p["rect"] = _parse_rect(v)
        elif k == "position":
            r = list(p.get("rect", [0, 0, 0, 0]))
            if "x" in v:
                r[0] = int(v["x"])
            if "y" in v:
                r[1] = int(v["y"])
            p["rect"] = r
        elif k in ("_x", "_y", "_w", "_h"):
            r = list(p.get("rect", [0, 0, 0, 0]))
            r["xywh".index(k[1])] = int(v)
            p["rect"] = r
        elif k == "hide":
            p["hidden"] = bool(v)
        elif k == "visible":
            p["hidden"] = not bool(v)
        elif k in ("hour", "minute", "second") and isinstance(v, dict) and t == "clock":
            p[k + "Pivot"] = [int(v.get("x", 0)), int(v.get("y", 0))]
    w["props"] = p


def prepare(tree, data):
    """Deep-copy the layout tree, apply overrides by id, return (tree, unmatched ids)."""
    tree = json.loads(json.dumps(tree))
    seen = set()

    def walk(w):
        if w.get("id") in data:
            apply_data(w, data[w["id"]])
            seen.add(w["id"])
        else:
            w["props"] = _props(w)
        for c in w.get("children") or []:
            walk(c)
    walk(tree)
    return tree, sorted(set(data) - seen)


# ============================================================================================= drawing
class Renderer(object):
    def __init__(self, sources, fonts, show_hidden=False, placeholders=True, clock_time=(10, 9, 30)):
        self.sources, self.fonts = sources, fonts
        self.show_hidden, self.placeholders, self.clock_time = show_hidden, placeholders, clock_time
        self._img = {}
        self.boxes = []                     # (abs rect, widget id, type, hidden, depth)
        self.missing = set()
        self._strings = None

    def tr(self, text):
        """'@key' -> values/strings.bin text of the chosen locale (djb2-xor key hash), else unchanged."""
        if not isinstance(text, str) or not text.startswith("@") or len(text) < 2:
            return text
        if self._strings is None:
            self._strings = {}
            for s in reversed(self.sources):
                b = s.get("values/strings.bin")
                if b:
                    try:
                        self._strings.update(dict(prc_tool.parse_strings(b)))
                    except (ValueError, struct.error, UnicodeDecodeError):
                        pass
        return self._strings.get(prc_tool.djb2x(text[1:]), text)

    # ---- resources
    def image(self, path):
        if not path:
            return None
        if path in self._img:
            return self._img[path]
        im = None
        for s in self.sources:
            b = s.get(path)
            if b:
                try:
                    im = decode_image(b)
                    break
                except Exception:              # noqa: BLE001 - keep drawing; report as missing
                    im = None
        if im is None:
            self.missing.add(path)
        self._img[path] = im
        return im

    # ---- primitives (all clipped to clip = (x0, y0, x1, y1))
    @staticmethod
    def _paste(canvas, im, x, y, clip):
        x0, y0 = max(x, clip[0], 0), max(y, clip[1], 0)
        x1, y1 = min(x + im.width, clip[2], canvas.width), min(y + im.height, clip[3], canvas.height)
        if x1 <= x0 or y1 <= y0:
            return
        canvas.alpha_composite(im.crop((x0 - x, y0 - y, x1 - x, y1 - y)), (x0, y0))

    def fill(self, canvas, rect, rgba, clip):
        if rgba is None or rect[2] <= 0 or rect[3] <= 0:
            return
        self._paste(canvas, Image.new("RGBA", (rect[2], rect[3]), rgba), rect[0], rect[1], clip)

    def placeholder(self, canvas, rect, text, clip, rgb=(120, 120, 120)):
        x, y, w, h = rect
        if w <= 0 or h <= 0:
            return
        layer = Image.new("RGBA", (w, h), (0, 0, 0, 0))
        d = ImageDraw.Draw(layer)
        dash = 6
        for i in range(0, w, dash * 2):
            d.line([(i, 0), (min(i + dash, w - 1), 0)], fill=rgb + (255,))
            d.line([(i, h - 1), (min(i + dash, w - 1), h - 1)], fill=rgb + (255,))
        for i in range(0, h, dash * 2):
            d.line([(0, i), (0, min(i + dash, h - 1))], fill=rgb + (255,))
            d.line([(w - 1, i), (w - 1, min(i + dash, h - 1))], fill=rgb + (255,))
        f, _ = self.fonts.get(None, 13)
        d.text((4, 3), text, font=f, fill=rgb + (255,))
        self._paste(canvas, layer, x, y, clip)

    def draw_image(self, canvas, rect, path, clip, centre=True):
        im = self.image(path)
        if im is None:
            self.placeholder(canvas, rect, "img? " + os.path.basename(str(path)), clip, (200, 60, 200))
            return
        x, y, w, h = rect
        if centre:
            x, y = x + (w - im.width) // 2, y + (h - im.height) // 2
        cl = (max(clip[0], rect[0]), max(clip[1], rect[1]), min(clip[2], rect[0] + w), min(clip[3], rect[1] + h))
        self._paste(canvas, im, x, y, cl)

    def draw_text(self, canvas, rect, text, p, clip, wrap=False):
        if text is None or text == "":
            return
        rgba = colour(p.get("color", "#ffffffff"))
        if rgba is None:
            return
        font_spec = p.get("font") or {}
        if isinstance(font_spec, int):
            font_spec = {"size": font_spec}
        font, stroke = self.fonts.get(font_spec.get("path"), font_spec.get("size", 24))
        align = p.get("align", 0x44)
        if isinstance(align, str):
            align = pld_tool.ALIGN_NAMES.get(align, 0x44)
        ha, va = align & 0x0f, (align >> 4) & 0x0f
        x, y, w, h = rect
        lines = []
        for para in str(text).split("\n"):
            if wrap and w > 0:
                cur = ""
                for word in para.split(" "):
                    t = word if not cur else cur + " " + word
                    if font.getlength(t) <= w or not cur:
                        cur = t
                    else:
                        lines.append(cur)
                        cur = word
                lines.append(cur)
            else:
                lines.append(para)
        asc, desc = font.getmetrics()
        lh = p.get("p8") if wrap and isinstance(p.get("p8"), int) and 8 <= p.get("p8", 0) <= 300 else asc + desc
        block = lh * (len(lines) - 1) + asc + desc
        if va == 1:
            ty = 0
        elif va == 2:
            ty = h - block
        else:
            ty = (h - block) / 2.0
        pad = 4
        layer = Image.new("RGBA", (max(1, w + 2 * pad), max(1, h + 2 * pad)), (0, 0, 0, 0))
        d = ImageDraw.Draw(layer)
        for i, ln in enumerate(lines):
            tw = font.getlength(ln)
            tx = 0 if ha == 1 else (w - tw if ha == 2 else (w - tw) / 2.0)
            d.text((pad + tx, pad + ty + i * lh), ln, font=font, fill=rgba, anchor="la",
                   stroke_width=stroke, stroke_fill=rgba)
        cl = (max(clip[0], x), max(clip[1], y), min(clip[2], x + w), min(clip[3], y + h))
        self._paste(canvas, layer, x - pad, y - pad, cl)

    def draw_clock(self, canvas, rect, p, clip):
        hh, mm, ss = self.clock_time
        if isinstance(p.get("_time_ms"), (int, float)):
            t = int(p["_time_ms"]) // 1000
            hh, mm, ss = t // 3600 % 24, t // 60 % 60, t % 60
        cx, cy = rect[0] + rect[2] / 2.0, rect[1] + rect[3] / 2.0
        hands = (("hourImage", "hourPivot", (hh % 12 + mm / 60.0) * 30),
                 ("minuteImage", "minutePivot", (mm + ss / 60.0) * 6), ("secondImage", "secondPivot", ss * 6))
        for img_key, piv_key, ang in hands:
            im = self.image(p.get(img_key))
            if im is None:
                continue
            px, py = p.get(piv_key) or [im.width // 2, im.height]
            layer = Image.new("RGBA", canvas.size, (0, 0, 0, 0))
            layer.alpha_composite(im, (int(round(cx - px)), int(round(cy - py))))
            layer = layer.rotate(-ang, resample=Image.BICUBIC, center=(cx, cy))
            self._paste(canvas, layer, 0, 0, clip)

    # ---- widgets
    def draw(self, canvas, w, ox=0, oy=0, clip=(0, 0, W, H), depth=0):
        t, p = _type(w), _props(w)
        r = p.get("rect") or [0, 0, W, H] if depth == 0 else p.get("rect") or [0, 0, 0, 0]
        rect = [int(r[0]) + ox, int(r[1]) + oy, int(r[2]), int(r[3])]
        hidden = bool(p.get("hidden"))
        self.boxes.append((rect, w.get("id", ""), t, hidden, depth))
        if hidden and not self.show_hidden:
            return
        sub = (max(clip[0], rect[0]), max(clip[1], rect[1]), min(clip[2], rect[0] + rect[2]),
               min(clip[3], rect[1] + rect[3]))
        if depth == 0:
            sub = clip
        self.fill(canvas, rect, colour(p.get("bg")), sub)
        drew = False
        if p.get("bgimage"):
            self.draw_image(canvas, rect, p["bgimage"], sub, centre=False)
            drew = True
        if t == "imagebox":
            if p.get("image"):
                self.draw_image(canvas, rect, p["image"], sub)
            drew = True
        elif t == "clock":
            self.draw_clock(canvas, rect, p, sub)
            drew = True
        elif t in TEXT_TYPES:
            if t == "button" and p.get("image"):
                self.draw_image(canvas, rect, p["image"], sub)
            self.draw_text(canvas, rect, self.tr(p.get("text")), p, sub, wrap=(t == "textbox"))
            drew = True
        elif t in ("panel", "page"):
            drew = True
        elif p.get("text") and p.get("font"):
            self.draw_text(canvas, rect, self.tr(p.get("text")), p, sub)
        if not drew and self.placeholders and not w.get("children"):
            self.placeholder(canvas, rect, "%s %s" % (t, w.get("id", "")), sub)
        for c in w.get("children") or []:
            self.draw(canvas, c, rect[0], rect[1], sub, depth + 1)


def rounded_mask(size, radius, ss=4):
    w, h = size
    m = Image.new("L", (w * ss, h * ss), 0)
    ImageDraw.Draw(m).rounded_rectangle((0, 0, w * ss - 1, h * ss - 1), radius * ss, fill=255)
    return m.resize((w, h), Image.LANCZOS)


def render(tree, renderer, radius=RADIUS, boxes=False, scale=1):
    canvas = Image.new("RGBA", (W, H), (0, 0, 0, 255))
    renderer.draw(canvas, tree)
    out = Image.new("RGBA", (W, H), (0, 0, 0, 255))
    if radius > 0:
        out.paste(canvas, (0, 0), rounded_mask((W, H), radius))
    else:
        out = canvas
    if scale != 1:
        out = out.resize((int(W * scale), int(H * scale)), Image.LANCZOS)
    if boxes:
        overlay_boxes(out, renderer, scale, radius)
    return out.convert("RGB")


def overlay_boxes(img, renderer, scale, radius):
    d = ImageDraw.Draw(img, "RGBA")
    if radius > 0:
        d.rounded_rectangle((0, 0, img.width - 1, img.height - 1), radius * scale, outline=(70, 70, 70, 255))
    font, _ = renderer.fonts.get(None, max(9, int(10 * min(scale, 2))))
    for rect, wid, t, hidden, depth in renderer.boxes:
        if depth == 0:
            continue
        x, y, w, h = [v * scale for v in rect]
        if w <= 0 or h <= 0:
            continue
        rgb = BOX_COLOURS.get(t, (255, 120, 40))
        a = 110 if hidden else 255
        if hidden and not renderer.show_hidden:
            for i in range(int(x), int(x + w), 8):                 # dashed: hidden at start
                d.line([(i, y), (min(i + 4, x + w), y)], fill=rgb + (a,))
                d.line([(i, y + h - 1), (min(i + 4, x + w), y + h - 1)], fill=rgb + (a,))
        else:
            d.rectangle((x, y, x + w - 1, y + h - 1), outline=rgb + (a,))
        tag = wid + (" (hidden)" if hidden else "")
        tw = font.getlength(tag)
        d.rectangle((x, y, x + tw + 4, y + font.size + 2), fill=(0, 0, 0, 130 if not hidden else 70))
        d.text((x + 2, y + 1), tag, font=font, fill=rgb + (a,))


# ============================================================================================= list
def _font_str(f):
    if not isinstance(f, dict):
        return None
    path = str(f.get("path", ""))
    return "%s %s" % (path.split("/")[-1] or "?", f.get("size"))


def list_rows(tree, renderer):
    rows = []

    def walk(w, parent, ox, oy, depth, hidden_up):
        t, p = _type(w), _props(w)
        r = p.get("rect") or ([0, 0, W, H] if depth == 0 else [0, 0, 0, 0])
        ab = [int(r[0]) + ox, int(r[1]) + oy, int(r[2]), int(r[3])]
        row = {"id": w.get("id"), "type": t, "depth": depth}
        if parent is not None:
            row["parent"] = parent
        row["rect"] = [int(v) for v in r]
        if ab[:2] != row["rect"][:2]:
            row["abs"] = ab
        for key in ("text", "image", "bgimage", "pressedImage", "hourImage", "minuteImage", "secondImage"):
            v = p.get(key)
            if v not in (None, ""):
                row[key] = v
                if key == "text" and renderer.tr(v) != v:
                    row["text_resolved"] = renderer.tr(v)
                if key != "text":
                    im = renderer.image(v)
                    row[key + "_size"] = [im.width, im.height] if im is not None else "missing"
        c = colour(p.get("bg"))
        if c:
            row["bg"] = "#%02x%02x%02x%02x" % (c[3], c[0], c[1], c[2])
        if t in TEXT_TYPES or p.get("font"):
            c = colour(p.get("color"))
            row["color"] = "#%02x%02x%02x%02x" % (c[3], c[0], c[1], c[2]) if c else "transparent"
            if p.get("font"):
                row["font"] = _font_str(p["font"])
            if "align" in p:
                a = p["align"]
                row["align"] = ALIGN_WORD.get(a, a) if isinstance(a, int) else a
        txt = renderer.tr(p.get("text"))
        if txt and p.get("font") and t != "textbox":
            fs = p["font"] if isinstance(p["font"], dict) else {"size": p["font"]}
            fnt, _ = renderer.fonts.get(fs.get("path"), fs.get("size", 24))
            tw = int(round(max(fnt.getlength(x) for x in str(txt).split(chr(10)))))
            if tw > int(r[2]):
                row["overflow"] = "text %dpx wide > rect %d (clipped)" % (tw, int(r[2]))
        if p.get("hidden"):
            row["hidden"] = True
        elif hidden_up:
            row["hidden_by_parent"] = True
        if w.get("attrs"):
            row["attrs"] = w["attrs"]
        other = {k: v for k, v in p.items() if k not in ("rect", "text", "image", "bgimage", "pressedImage", "bg",
                                                         "color", "font", "align", "hidden", "hourImage",
                                                         "minuteImage", "secondImage") and not k.startswith("_")}
        if other:
            row["other"] = other
        if t in PLACEHOLDER_TYPES or t.startswith("0x"):
            row["note"] = "content set by JS / not rendered (placeholder)"
        rows.append(row)
        for c2 in w.get("children") or []:
            walk(c2, w.get("id"), ab[0], ab[1], depth + 1, hidden_up or bool(p.get("hidden")))
    walk(tree, None, 0, 0, 0, False)
    return rows


# ============================================================================================= CLI
def _parse_time(s):
    parts = [int(x) for x in s.split(":")]
    while len(parts) < 3:
        parts.append(0)
    return tuple(parts[:3])


def _sources(primary, extra, locale):
    out = [primary] if primary is not None else []
    for r in extra or []:
        s, _ = open_source(r, locale)
        if s is not None:
            out.append(s)
    return out


def cmd_list(a):
    primary, layouts = open_source(a.input, a.locale)
    sources = _sources(primary, a.res, a.locale)
    app = primary.app_json() if primary is not None else None
    data = parse_data_args(a.data, a.data_json)
    chosen = [pick_layout(layouts, a.panel, app)] if a.panel else layouts
    fonts = Fonts(sources, a.font)
    rnd = Renderer(sources, fonts)
    for L in chosen:
        tree, unmatched = prepare(L.tree, data)
        rows = list_rows(tree, rnd)
        head = {"layout": L.name, "panel": L.short, "root": L.tree.get("id"), "widgets": len(rows) - 1}
        if L.hash is not None:
            head["hash"] = "%08x" % L.hash
        if L.tree.get("_error"):
            head["error"] = L.tree["_error"]
        if unmatched and a.panel:
            head["data_unmatched"] = unmatched
        print(json.dumps(head, ensure_ascii=False))
        if not a.layouts_only:
            for r in rows[1:] if not a.with_root else rows:
                print(json.dumps(r, ensure_ascii=False, separators=(",", ":")))
    if a.images and primary is not None and hasattr(primary, "images"):
        for name, b in primary.images(layouts):
            try:
                im = decode_image(b)
                print(json.dumps({"image": name, "size": [im.width, im.height]}, separators=(",", ":")))
            except Exception as e:             # noqa: BLE001
                print(json.dumps({"image": name, "error": str(e)}, separators=(",", ":")))
    return 0


def cmd_render(a):
    primary, layouts = open_source(a.input, a.locale)
    sources = _sources(primary, a.res, a.locale)
    app = primary.app_json() if primary is not None else None
    L = pick_layout(layouts, a.panel, app)
    data = parse_data_args(a.data, a.data_json)
    tree, unmatched = prepare(L.tree, data)
    fonts = Fonts(sources, a.font)
    rnd = Renderer(sources, fonts, show_hidden=a.show_hidden, placeholders=not a.no_placeholders,
                   clock_time=_parse_time(a.time))
    img = render(tree, rnd, radius=a.radius, boxes=a.boxes, scale=a.scale)
    out = a.output or (_short(L.name) + ".png")
    img.save(out)
    print("wrote %s (%dx%d) layout=%s root=%s widgets=%d" % (out, img.width, img.height, L.name,
                                                               L.tree.get("id"), len(rnd.boxes) - 1))
    for f in sorted(fonts.used):
        print("  font: " + f)
    if rnd.missing:
        print("  missing images: " + ", ".join(sorted(rnd.missing)))
    if unmatched:
        print("  --data ids not in layout: " + ", ".join(unmatched))
    return 0


def selftest():
    """Offline checks that need no watch files (the dump-based ones run when the files are present)."""
    fails = []

    def check(name, ok, extra=""):
        print("%-60s %s %s" % (name, "ok" if ok else "FAIL", extra))
        if not ok:
            fails.append(name)

    check("lz4 literal + match", _lz4_block(bytes([0x40]) + b"abcd" + bytes([0x04, 0, 0x10]) + b"!", 9) == b"abcdabcd!")
    check("lz4 overlapping match", _lz4_block(bytes([0x12]) + b"a" + bytes([0x01, 0, 0x10]) + b"!", 8) == b"aaaaaaa!")
    png = pld_tool.icon_png("usage")
    a = Image.open(io.BytesIO(png)).convert("RGBA")
    b = pgf_image(pld_tool.icon_pgf("usage"))
    ab, bb = a.tobytes(), b.tobytes()
    diff = max(max(abs(ab[i + k] - bb[i + k]) for k in range(4)) for i in range(0, len(ab), 4) if ab[i + 3] >= 128)
    check("PGF fmt 1 (premultiplied BGRA) decodes to the source PNG", diff <= 2, "max diff %d (alpha>=128)" % diff)
    # fmt 6, uncompressed, 2x1: index 0 = opaque red, index 1 = half-transparent white (premultiplied)
    raw = bytes([0, 1] + [0] * 14) + bytes([0, 0, 255, 255, 128, 128, 128, 128])
    pgf6 = PGF_MAGIC + bytes(16) + struct.pack("<II", 1, 28) + struct.pack("<HHHBBHI", 2, 1, 16, 6, 0, 2, len(raw)) + raw
    q = pgf_image(pgf6).tobytes()
    px = [tuple(q[0:4]), tuple(q[4:8])]
    check("PGF fmt 6 palette (BGRA premultiplied -> straight RGBA)",
          px[0] == (255, 0, 0, 255) and px[1][3] == 128 and px[1][0] >= 254, str(px))
    tree = _tree_from_pld(pld_tool.build_pld_from_json(pld_tool.MINIMAL))
    t2, un = prepare(tree, parse_data_args(["lbl=88M", "lbl.color=#ffd97757", "lbl.rect=0,100,410,60", "nosuch=1"], []))
    lbl = t2["children"][0]["props"]
    check("--data sets text / colour / rect; reports unknown ids",
          lbl["text"] == "88M" and lbl["color"] == "#ffd97757" and lbl["rect"] == [0, 100, 410, 60] and un == ["nosuch"])
    fonts = Fonts([])
    rnd = Renderer([], fonts)
    img = render(t2, rnd)
    band = img.crop((0, 100, W, 160))
    bt = band.tobytes()
    hit = sum(1 for i in range(0, len(bt), 3) if bt[i] > 150 and bt[i + 2] < 140)
    check("render: accent text drawn inside its rect", hit > 50, "%d accent px; font %s" % (hit, sorted(fonts.used)))
    check("render: rounded corner masked to black, rest of page black",
          img.getpixel((0, 0)) == (0, 0, 0) and img.getpixel((205, 300)) == (0, 0, 0))
    t3, _ = prepare(tree, {"lbl": {"hide": True}})
    check("hidden widget not drawn", render(t3, Renderer([], fonts)).getbbox() is None)
    sample = os.path.join(REPO, "samples", "claude_usage", "out", "com.claude.usage.prc")
    if os.path.isfile(sample):
        src, lays = open_source(sample)
        L = pick_layout(lays, None, src.app_json())
        r2 = Renderer([src], fonts)
        render(prepare(L.tree, {})[0], r2)
        check("claude_usage app.prc: default page main, logo image resolves", L.name == "pages/main/main.pld"
              and not r2.missing, L.name)
    print("SELFTEST %s (%d failed)" % ("PASS" if not fails else "FAIL", len(fails)))
    return 1 if fails else 0


def main(argv=None):
    if argv is None:
        argv = sys.argv[1:]
    if argv[:1] == ["--selftest"]:
        return selftest()
    ap = argparse.ArgumentParser(prog="screen_render.py", description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd")

    def common(sp):
        sp.add_argument("input", help="app.prc / .dial / directory / .pld / layout .json")
        sp.add_argument("--panel", help="layout to use (name, short name, root id or hash)")
        sp.add_argument("--data", action="append", default=[], metavar="ID[.PROP]=VALUE")
        sp.add_argument("--data-json", action="append", default=[], metavar="FILE|JSON")
        sp.add_argument("--res", action="append", default=[], metavar="PATH",
                        help="extra container/dir to resolve images and fonts from")
        sp.add_argument("--locale", default="en-US", help="locale table of a container (default en-US)")
        sp.add_argument("--font", help="TTF to use for every text instead of the watch's Gilroy-Medium")

    r = sub.add_parser("render", help="draw a layout to PNG")
    common(r)
    r.add_argument("-o", "--output")
    r.add_argument("--boxes", action="store_true", help="outline every widget with its id (inspect mode)")
    r.add_argument("--scale", type=float, default=1, help="output scale (e.g. 2 makes --boxes labels readable)")
    r.add_argument("--show-hidden", action="store_true", help="draw widgets flagged hidden too")
    r.add_argument("--no-placeholders", action="store_true", help="do not draw boxes for unrendered widget types")
    r.add_argument("--time", default="10:09:30", help="time for analog clock widgets (HH:MM[:SS])")
    r.add_argument("--radius", type=int, default=RADIUS, help="screen corner radius (0 = no mask)")
    li = sub.add_parser("list", help="JSON lines: layouts and widgets")
    common(li)
    li.add_argument("--layouts-only", action="store_true")
    li.add_argument("--with-root", action="store_true", help="also print the root widget row")
    li.add_argument("--images", action="store_true", help="also list every image in the input (name, size)")
    a = ap.parse_args(argv)
    if not a.cmd:
        ap.print_help()
        return 2
    try:
        return cmd_render(a) if a.cmd == "render" else cmd_list(a)
    except (RenderError, ValueError, pld_tool.PldError, OSError) as e:
        sys.stderr.write("error: %s\n" % e)
        return 1


if __name__ == "__main__":
    sys.exit(main())
