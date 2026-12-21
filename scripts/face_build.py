"""Build a watch face (.dial) for the DFUTURE / PersimWear watch from a face source directory.

A .dial is the same CR v1 container as app.prc (docs/prc-format.md). We cannot compile new JerryScript on this
host, so a face REUSES the compiled scripts of a donor face pulled off the watch (docs/dfuture-dial-format.md)
and supplies its own images and layout:

    FACE_DIR/face.json        {"id": "com.example.x", "name": "x", "version": "qxlsdz.2.0.1"}
    FACE_DIR/main.json        layout JSON for panels/main.pld (pld_tool format; root panel id "main")
    FACE_DIR/mainoff.json     optional always-on layout (then the donor's modules/mainoff.js is shipped too)
    FACE_DIR/images/*.png     real PNGs; converted to PGF (8-bit palette + alpha, LZ4) and stored under the same name

    python -I scripts/face_build.py build FACE_DIR --donor UNPACKED_DONOR_DIR -o OUT.dial
    python -I scripts/face_build.py decode IN.pgf OUT.png        # PGF (any fmt) -> PNG, to look at watch images
    python -I scripts/face_build.py encode IN.png OUT.pgf

Needs Pillow and lz4 (pip).  The donor dir is a `prc_tool.py unpack` of e.g. com.QC.bolt01.dial.
"""
import json
import os
import struct
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import pld_tool  # noqa: E402
import prc_tool  # noqa: E402

PGF_MAGIC = b"PGF\0"


def pgf_to_image(blob):
    """PGF bytes -> PIL RGBA image (straight alpha)."""
    from PIL import Image
    info, raw = pld_tool.pgf_decode(blob)
    w, h, stride, fmt = info["w"], info["h"], info["stride"], info["fmt"]
    out = bytearray(w * h * 4)

    def unpremul(b, g, r, a):
        if a in (0, 255):
            return r, g, b, a
        return min(255, r * 255 // a), min(255, g * 255 // a), min(255, b * 255 // a), a

    if fmt == 1:
        for y in range(h):
            row = raw[y * stride:y * stride + w * 4]
            for x in range(w):
                out[(y * w + x) * 4:(y * w + x) * 4 + 4] = bytes(unpremul(*row[x * 4:x * 4 + 4]))
    elif fmt in (4, 6):
        pal = raw[stride * h:]
        table = [bytes(unpremul(*pal[i * 4:i * 4 + 4])) for i in range(len(pal) // 4)]
        if fmt == 4:
            table = [t[:3] + b"\xff" for t in table]
        for y in range(h):
            row = raw[y * stride:y * stride + w]
            for x in range(w):
                out[(y * w + x) * 4:(y * w + x) * 4 + 4] = table[row[x]]
    else:
        raise ValueError("unsupported PGF fmt %d" % fmt)
    return Image.frombytes("RGBA", (w, h), bytes(out))


def image_to_pgf(im, lz4=True):
    """PIL image -> fmt-6 PGF (8-bit index, premultiplied B,G,R,A palette), optionally LZ4-block compressed."""
    from PIL import Image
    im = im.convert("RGBA")
    w, h = im.size
    colors = im.getcolors(256)
    if colors is not None:
        # <= 256 distinct RGBA values (one-colour antialiased glyphs, flat art): keep them exactly
        table = [c for _, c in colors]
        index = {c: i for i, c in enumerate(table)}
        q = Image.new("P", im.size)
        q.putdata([index[c] for c in im.getdata()])
        pal = [v for c in table for v in c]
    elif im.getextrema()[3][0] == 255:
        # opaque picture (backgrounds): median cut on RGB keeps far more tones than the RGBA octree
        q = im.convert("RGB").quantize(colors=256, method=Image.Quantize.MEDIANCUT, dither=Image.Dither.NONE)
        rgb = q.getpalette()[:768]
        pal = [v for i in range(0, len(rgb), 3) for v in (rgb[i], rgb[i + 1], rgb[i + 2], 255)]
    else:
        q = im.quantize(colors=256, method=Image.Quantize.FASTOCTREE, dither=Image.Dither.NONE)
        pal = q.getpalette("RGBA")
    used = max(q.getdata()) + 1
    pal = list(pal) + [0] * (used * 4 - len(pal))
    palette = bytearray()
    for i in range(used):
        r, g, b, a = pal[i * 4:i * 4 + 4]
        palette += bytes(((b * a + 127) // 255, (g * a + 127) // 255, (r * a + 127) // 255, a))
    stride = (w + 15) // 16 * 16
    idx = q.tobytes()
    rows = bytearray()
    for y in range(h):
        rows += idx[y * w:(y + 1) * w] + bytes(stride - w)
    raw = bytes(rows) + bytes(palette)
    head = PGF_MAGIC + bytes(16) + struct.pack("<II", 1, 28) + struct.pack("<HHHBB", w, h, stride, 6, 1 if lz4 else 0)
    head += struct.pack("<H", used) + struct.pack("<I", len(raw))
    if not lz4:
        return head + raw
    import lz4.block
    comp = lz4.block.compress(raw, mode="high_compression", store_size=False)
    return head + struct.pack("<I", len(comp)) + comp


def _layout_images(node, acc):
    props = node.get("props", {})
    for k in ("image", "bgimage", "hourImage", "minuteImage", "secondImage"):
        if isinstance(props.get(k), str) and props[k]:
            acc.append((node.get("id"), k, props[k], props.get("rect")))
    for c in node.get("children", []):
        _layout_images(c, acc)
    return acc


def build(face_dir, donor_dir):
    from PIL import Image
    face = json.load(open(os.path.join(face_dir, "face.json"), encoding="utf-8"))
    has_off = os.path.exists(os.path.join(face_dir, "mainoff.json"))
    app = {"id": face["id"], "name": face["name"], "author": face.get("author", "rohan"),
           "vendor": face.get("vendor", "rohan"), "version": face.get("version", "qxlsdz.2.0.1"),
           "tag": ["dial"], "jsonVersion": "1", "apiLevel": {"min": "2", "target": "2"},
           "icon": "dial_preview.png"}
    if has_off:
        app["offScreenDial"] = [{"id": "com.QC.mainoff", "name": "@mainoff",
                                 "previewImage": "images/dial_preview.png", "jsPath": "modules/mainoff.js",
                                 "xmlPath": "panels/mainoff"}]
    files = {"app.json": json.dumps(app, indent=2).encode()}

    def donor(name):
        return open(os.path.join(donor_dir, *name.split("/")), "rb").read()

    for name in ["app.js", "modules/main.js", "values/strings.bin"] + (["modules/mainoff.js"] if has_off else []):
        files[name] = donor(name)
    per_locale = {}
    for loc in ("en-US", "th-TH"):
        p = os.path.join(donor_dir, "@" + loc, "values", "strings.bin")
        if os.path.exists(p):
            per_locale[loc] = {"values/strings.bin": open(p, "rb").read()}

    sizes = {}
    img_dir = os.path.join(face_dir, "images")
    for fn in sorted(os.listdir(img_dir)):
        if fn.lower().endswith(".png"):
            im = Image.open(os.path.join(img_dir, fn))
            sizes["images/" + fn] = im.size
            files["images/" + fn] = image_to_pgf(im)
    if "images/dial_preview.png" not in files:
        raise SystemExit("images/dial_preview.png missing (the face picker icon, 250x306)")

    problems = []
    for lay in ["main"] + (["mainoff"] if has_off else []):
        tree = json.load(open(os.path.join(face_dir, lay + ".json"), encoding="utf-8"))
        if tree.get("id") != lay:
            problems.append("%s.json: root id must be %r" % (lay, lay))
        for wid, key, path, rect in _layout_images(tree, []):
            if path not in files:
                problems.append("%s: widget %s %s -> %s not in images/" % (lay, wid, key, path))
            elif key == "image" and rect and tuple(rect[2:]) != sizes[path]:
                problems.append("%s: widget %s rect %s != image %s size %s" % (lay, wid, rect, path, sizes[path]))
        files["panels/%s.pld" % lay] = pld_tool.build_pld_from_json(tree)
    if problems:
        raise SystemExit("layout problems:\n  " + "\n  ".join(problems))
    return prc_tool.build_prc(files, per_locale=per_locale), files


def main(argv):
    if len(argv) >= 3 and argv[0] == "decode":
        pgf_to_image(open(argv[1], "rb").read()).save(argv[2])
        return 0
    if len(argv) >= 3 and argv[0] == "encode":
        from PIL import Image
        open(argv[2], "wb").write(image_to_pgf(Image.open(argv[1])))
        return 0
    if len(argv) >= 6 and argv[0] == "build" and "--donor" in argv and "-o" in argv:
        out = argv[argv.index("-o") + 1]
        blob, files = build(argv[1], argv[argv.index("--donor") + 1])
        os.makedirs(os.path.dirname(os.path.abspath(out)), exist_ok=True)
        open(out, "wb").write(blob)
        print("wrote %s  %d bytes, %d files (%d images)" % (
            out, len(blob), len(files), sum(1 for n in files if n.startswith("images/"))))
        return 0
    print(__doc__)
    return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
