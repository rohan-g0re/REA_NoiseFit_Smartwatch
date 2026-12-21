"""Render the artwork + layout for our custom DFUTURE watch faces (410 x 502, corner radius 115).

    python -I scripts/make_faces.py stripe          # -> samples/faces/stripe/{face.json,main.json,images/,mock.png}
    python -I scripts/make_faces.py copper
    python -I scripts/make_faces.py all

Then: python -I scripts/face_build.py build samples/faces/<name> --donor assets/dials/<donor> -o samples/faces/out/<name>.dial
Each face reuses a donor face's compiled script (see docs/dfuture-dial-format.md), so the widget ids and the image
file names below are fixed by that script; only the pictures and the positions are ours.
Fonts (OFL, from github.com/google/fonts) are read from assets/fonts/.  Needs Pillow.
"""
import json
import math
import os
import sys

from PIL import Image, ImageChops, ImageDraw, ImageFont

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FONTS = os.path.join(ROOT, "assets", "fonts")
W, H, CORNER = 410, 502, 115
SS = 4                                    # supersampling factor for everything drawn
CLEAR = "#00d4d0c8"                       # the "no background" colour every stock face widget uses
TRANSPARENT = (0, 0, 0, 0)


# ----------------------------------------------------------------------------------------------- helpers
def font(name, size, **axes):
    """Font from assets/fonts at a pixel size; axes for variable fonts, e.g. wght=700, opsz=96."""
    f = ImageFont.truetype(os.path.join(FONTS, name), size)
    if axes:
        tags = {"weight": "wght", "optical size": "opsz", "width": "wdth"}
        vals = []
        for a in f.get_variation_axes():
            nm = a["name"].decode() if isinstance(a["name"], bytes) else str(a["name"])
            vals.append(axes.get(tags.get(nm.lower(), nm.lower()), a["default"]))
        f.set_variation_by_axes(vals)
    return f


def text_image(txt, fnt, fill, stroke=0, tracking=0):
    """Tight RGBA image of txt (drawn at the font's own size; caller supersamples by using a big font)."""
    widths = [fnt.getlength(c) for c in txt]
    total = int(sum(widths) + tracking * (len(txt) - 1)) + 4 * stroke + 8
    asc, desc = fnt.getmetrics()
    im = Image.new("RGBA", (total, asc + desc + 4 * stroke + 8), TRANSPARENT)
    d = ImageDraw.Draw(im)
    x = 2 * stroke + 4
    for c, w in zip(txt, widths):
        d.text((x, 2 * stroke + 4), c, font=fnt, fill=fill, stroke_width=stroke, stroke_fill=fill)
        x += w + tracking
    return im.crop(im.getbbox())


def digit_cells(fnt, fill, cell_w, cell_h, stroke=0, squeeze=1.0, chars="0123456789", post=None):
    """{char: RGBA image cell_w x cell_h}: every glyph on a shared baseline, centred horizontally.
    The font is at SS x final size; squeeze < 1 narrows the glyphs (condensed look)."""
    asc, desc = fnt.getmetrics()
    pad = 4 * stroke + 8
    box = None
    raw = {}
    for c in chars:
        im = Image.new("RGBA", (int(fnt.getlength(c)) + 2 * pad, asc + desc + 2 * pad), TRANSPARENT)
        ImageDraw.Draw(im).text((pad, pad), c, font=fnt, fill=fill, stroke_width=stroke, stroke_fill=fill)
        raw[c] = im
        b = im.getbbox()
        box = b if box is None else (0, min(box[1], b[1]), 0, max(box[3], b[3]))
    top, bottom = box[1], box[3]
    out = {}
    for c, im in raw.items():
        b = im.getbbox()
        g = im.crop((b[0], top, b[2], bottom))
        gw = max(1, round(g.width * squeeze / SS))
        gh = max(1, round(g.height / SS))
        g = g.resize((gw, gh), Image.LANCZOS)
        if post:
            g = post(g)
        cell = Image.new("RGBA", (cell_w, cell_h), TRANSPARENT)
        cell.alpha_composite(g, ((cell_w - gw) // 2, (cell_h - gh) // 2))
        out[c] = cell
    return out


def rr_path(x0, y0, x1, y1, r):
    """Rounded-rectangle path, clockwise from the left end of the top-left corner.
    Returns (length, f) with f(t) -> (x, y, nx, ny), n = unit normal pointing inside."""
    arc = math.pi / 2 * r
    top, side = (x1 - x0) - 2 * r, (y1 - y0) - 2 * r
    segs = [("a", (x0 + r, y0 + r), 180), ("l", (x0 + r, y0), (1, 0), top), ("a", (x1 - r, y0 + r), 270),
            ("l", (x1, y0 + r), (0, 1), side), ("a", (x1 - r, y1 - r), 0), ("l", (x1 - r, y1), (-1, 0), top),
            ("a", (x0 + r, y1 - r), 90), ("l", (x0, y1 - r), (0, -1), side)]
    total = 4 * arc + 2 * top + 2 * side

    def f(t):
        t %= total
        for s in segs:
            ln = arc if s[0] == "a" else s[3]
            if t <= ln:
                if s[0] == "a":
                    a = math.radians(s[2] + 90 * t / arc)
                    return (s[1][0] + r * math.cos(a), s[1][1] + r * math.sin(a), -math.cos(a), -math.sin(a))
                dx, dy = s[2]
                return (s[1][0] + dx * t, s[1][1] + dy * t, -dy, dx)
            t -= ln
        raise AssertionError
    return total, f


def save_layout(face_dir, name, tree):
    with open(os.path.join(face_dir, name + ".json"), "w", encoding="utf-8") as fh:
        json.dump(tree, fh, indent=1)


def imagebox(wid, x, y, path, size):
    return {"type": "imagebox", "id": wid, "props": {"bg": CLEAR, "rect": [x, y, size[0], size[1]], "image": path}}


def label(wid, rect, text="", size=24, color="#ffffffff", align=68, fontpath="/system/fonts/defaultFont"):
    return {"type": "label", "id": wid, "props": {"bg": CLEAR, "color": color, "font": {"size": size, "path": fontpath},
                                                  "align": align, "rect": list(rect), "text": text}}


def button(wid, rect):
    return {"type": "button", "id": wid, "props": {"bg": CLEAR, "color": CLEAR,
                                                   "font": {"size": 16, "path": "/system/fonts/defaultFont"},
                                                   "align": 68, "rect": list(rect), "p10": 200}}


def compose(face_dir, tree, overrides=None):
    """Mock of the face as the watch would draw the layout's default images (labels are not drawn)."""
    overrides = overrides or {}
    props = tree["props"]
    canvas = Image.new("RGBA", (W, H), (0, 0, 0, 255))
    if props.get("bgimage"):
        canvas.alpha_composite(Image.open(os.path.join(face_dir, *props["bgimage"].split("/"))).convert("RGBA"))

    def walk(node, ox, oy):
        for c in node.get("children", []):
            p = c["props"]
            x, y = ox + p["rect"][0], oy + p["rect"][1]
            src = overrides.get(c["id"], p.get("image"))
            if c["type"] == "imagebox" and src:
                im = Image.open(os.path.join(face_dir, *src.split("/"))).convert("RGBA")
                if 0 <= x < W and 0 <= y < H:
                    canvas.alpha_composite(im.crop((0, 0, min(im.width, W - x), min(im.height, H - y))), (x, y))
            walk(c, x, y)
    walk(tree, 0, 0)
    mask = Image.new("L", (W * 2, H * 2), 0)
    ImageDraw.Draw(mask).rounded_rectangle((0, 0, W * 2 - 1, H * 2 - 1), CORNER * 2, fill=255)
    canvas.putalpha(mask.resize((W, H), Image.LANCZOS))
    return canvas


def finish(face_dir, tree, face):
    mock = compose(face_dir, tree)
    mock.save(os.path.join(face_dir, "mock.png"))
    prev = Image.new("RGBA", (W, H), (0, 0, 0, 255))
    prev.alpha_composite(mock)
    prev.resize((250, 306), Image.LANCZOS).save(os.path.join(face_dir, "images", "dial_preview.png"))
    save_layout(face_dir, "main", tree)
    with open(os.path.join(face_dir, "face.json"), "w", encoding="utf-8") as fh:
        json.dump(face, fh, indent=1)
    print("wrote", face_dir)


def blank(face_dir, names):
    for n in names:
        Image.new("RGBA", (1, 1), TRANSPARENT).save(os.path.join(face_dir, "images", n + ".png"))


# --------------------------------------------------------------------------------- face "stripe" (donor bolt01)
def make_stripe():
    """Black face: 'Wed 01' over a rule, big striped hour, small minutes, three tick-mark gauges that follow the
    screen edge (steps on top, battery right, calories bottom-left).  Donor script: bolt01."""
    face_dir = os.path.join(ROOT, "samples", "faces", "stripe")
    os.makedirs(os.path.join(face_dir, "images"), exist_ok=True)
    img = lambda n: os.path.join(face_dir, "images", n + ".png")    # noqa: E731
    white, dim = (232, 232, 232), (120, 120, 126)

    # ---- time and date
    HOUR_CELL, MIN_CELL, DAY_CELL = (112, 150), (44, 54), (25, 32)
    HX, HY = 50, 196
    MX, MY = HX + 2 * HOUR_CELL[0] + 8, HY + 4

    def stripes(g):
        m = Image.new("L", g.size, 0)
        px = m.load()
        for y in range(g.height):
            for x in range(g.width):
                px[x, y] = 255 if (x - y) % 13 < 7 else 0
        m = m.resize((g.width * 2, g.height * 2), Image.NEAREST).resize(g.size, Image.LANCZOS)
        g.putalpha(ImageChops.multiply(g.getchannel("A"), m))
        return g

    def stripes_aa(g):                     # anti-aliased diagonal stripes cut out of the glyph
        big = Image.new("L", (g.width * SS, g.height * SS), 0)
        d = ImageDraw.Draw(big)
        period, lit = 13 * SS, 7.4 * SS
        k = -g.height * SS
        while k < g.width * SS + period:
            d.polygon([(k, 0), (k + lit, 0), (k + lit + g.height * SS, g.height * SS), (k + g.height * SS, g.height * SS)],
                      fill=255)
            k += period
        g.putalpha(ImageChops.multiply(g.getchannel("A"), big.resize(g.size, Image.LANCZOS)))
        return g
    del stripes

    hour = digit_cells(font("Michroma.ttf", 196 * SS), white + (255,), *HOUR_CELL, stroke=5 * SS, squeeze=0.61,
                       post=stripes_aa)
    minute = digit_cells(font("Michroma.ttf", 66 * SS), white + (255,), *MIN_CELL, stroke=SS, squeeze=0.74)
    small = digit_cells(font("Michroma.ttf", 34 * SS), white + (255,), *DAY_CELL, stroke=SS // 2, squeeze=0.8)
    for d in "0123456789":
        hour[d].save(img("HOUR_" + d))
        minute[d].save(img("MINUTE_" + d))
        small[d].save(img("SMALL_" + d))
    WEEK_SIZE = (84, 32)
    wf = font("Michroma.ttf", 34 * SS)
    for i, name in enumerate(["Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat"]):
        t = text_image(name, wf, white + (255,), stroke=SS // 2)
        t = t.resize((max(1, round(t.width * 0.8 / SS)), max(1, round(t.height / SS))), Image.LANCZOS)
        cell = Image.new("RGBA", WEEK_SIZE, TRANSPARENT)
        ref = text_image("Wed", wf, white + (255,), stroke=SS // 2)
        cell.alpha_composite(t, (WEEK_SIZE[0] - t.width, (WEEK_SIZE[1] - round(ref.height / SS)) // 2))
        cell.save(img("0WEEK_%d" % i))
    DATE_Y = MY - 52
    DAY_X = MX + 2 * MIN_CELL[0] - 2 * DAY_CELL[0]
    WEEK_X = DAY_X - 10 - WEEK_SIZE[0]

    # ---- gauges: ticks along a rounded rectangle just inside the screen edge
    inset, tick_len, step = 15, 17, 7.6
    total, path = rr_path(inset, inset, W - inset, H - inset, CORNER - inset)
    arc = math.pi / 2 * (CORNER - inset)
    top, side = (W - 2 * inset) - 2 * (CORNER - inset), (H - 2 * inset) - 2 * (CORNER - inset)
    t_right, t_bottom, t_left = arc + top + arc, 2 * arc + top + side + arc, 3 * arc + 2 * top + side + arc
    gauges = {                                        # name: (icon t, first tick t, last tick t)
        "STEP": (arc * 0.50, arc * 0.50 + 32, arc + top + arc * 0.42),
        "BAT": (t_right + side * 0.56, t_right + side * 0.56 + 26, t_bottom + top * 0.30),
        "CALO": (t_bottom + top * 0.62, t_bottom + top * 0.62 + 30, t_left + side * 0.36),
    }

    def tick_ts(a, b):
        n = int((b - a) / step)
        return [a + i * step for i in range(n + 1)]

    def draw_ticks(ts, lit):
        im = Image.new("RGBA", (W * SS, H * SS), TRANSPARENT)
        d = ImageDraw.Draw(im)
        for i, t in enumerate(ts):
            x, y, nx, ny = path(t)
            if i < lit:
                col = white + (255,)
            else:
                f = 1 - i / max(1, len(ts) - 1)
                v = int(34 + 46 * f)
                col = (v, v, v + 4, 255)
            d.line([(x * SS, y * SS), ((x + nx * tick_len) * SS, (y + ny * tick_len) * SS)], fill=col,
                   width=int(3.3 * SS))
        return im.resize((W, H), Image.LANCZOS)

    boxes = {}
    for name, (_, a, b) in gauges.items():
        ts = tick_ts(a, b)
        full = draw_ticks(ts, len(ts))
        bx = full.getbbox()
        bx = (max(0, bx[0] - 1), max(0, bx[1] - 1), min(W, bx[2] + 1), min(H, bx[3] + 1))
        boxes[name] = bx
        for lvl in range(11):
            draw_ticks(ts, round(len(ts) * lvl / 10)).crop(bx).save(img("%s_%d" % (name, lvl)))

    # ---- background: rule under the date, icons, the three dots
    bg = Image.new("RGBA", (W * SS, H * SS), (0, 0, 0, 255))
    d = ImageDraw.Draw(bg)
    rule_y = MY - 12
    d.rounded_rectangle((WEEK_X * SS - 4 * SS, rule_y * SS, (MX + 2 * MIN_CELL[0] + 4) * SS, (rule_y + 3) * SS),
                        radius=SS, fill=white + (255,))

    def at(t, depth=tick_len / 2):
        x, y, nx, ny = path(t)
        return (x + nx * depth) * SS, (y + ny * depth) * SS

    # steps icon: two footprints
    cx, cy = at(gauges["STEP"][0])
    cx, cy = cx + 5 * SS, cy + 5 * SS
    for dx, dy in ((-8, 5), (8, -5)):
        ox, oy = cx + dx * SS, cy + dy * SS
        d.ellipse((ox - 6 * SS, oy - 13 * SS, ox + 6 * SS, oy + 3 * SS), fill=white + (255,))
        d.ellipse((ox - 4.4 * SS, oy + 5.5 * SS, ox + 4.4 * SS, oy + 13 * SS), fill=white + (255,))
    # battery icon: outlined cell with a nub
    cx, cy = at(gauges["BAT"][0])
    d.rounded_rectangle((cx - 8 * SS, cy - 12 * SS, cx + 8 * SS, cy + 13 * SS), radius=3 * SS,
                        outline=white + (255,), width=int(2.6 * SS))
    d.rounded_rectangle((cx - 3.5 * SS, cy - 16 * SS, cx + 3.5 * SS, cy - 12 * SS), radius=SS, fill=white + (255,))
    d.rounded_rectangle((cx - 4 * SS, cy + 1 * SS, cx + 4 * SS, cy + 9 * SS), radius=SS, fill=white + (255,))
    # calories icon: flame (teardrop with a dark inner drop)
    cx, cy = at(gauges["CALO"][0])

    def drop(sx, sy, oy, fill):
        pts = []
        for i in range(73):
            t = 2 * math.pi * i / 72
            pts.append((cx + sx * SS * math.sin(t) * math.sin(t / 2) ** 1.6, cy + oy * SS - sy * SS * math.cos(t)))
        d.polygon(pts, fill=fill)
    cy -= 3 * SS
    drop(16, 17, 0, white + (255,))
    drop(7.5, 8, 7, (0, 0, 0, 255))
    # three dots after the steps gauge
    for k in range(3):
        x, y = at(gauges["STEP"][2] + 20 + 19 * k)
        r = (4.2 - 0.5 * k) * SS
        d.ellipse((x - r, y - r, x + r, y + r), fill=white + (255,))
    bg = bg.resize((W, H), Image.LANCZOS)
    bg.save(img("Background"))
    blank(face_dir, ["SECOND_%d" % i for i in range(10)] + ["AM", "PM"])
    del dim

    def gauge_box(name, lvl):
        bx = boxes[name]
        return imagebox(name, bx[0], bx[1], "images/%s_%d.png" % (name, lvl), (bx[2] - bx[0], bx[3] - bx[1]))

    hidden = "#00000000"
    tree = {"type": "panel", "id": "main", "props": {"bgimage": "images/Background.png", "rect": [0, 0, W, H]},
            "children": [
        imagebox("H_S", HX, HY, "images/HOUR_2.png", HOUR_CELL),
        imagebox("H_G", HX + HOUR_CELL[0], HY, "images/HOUR_2.png", HOUR_CELL),
        imagebox("M_S", MX, MY, "images/MINUTE_5.png", MIN_CELL),
        imagebox("M_G", MX + MIN_CELL[0], MY, "images/MINUTE_8.png", MIN_CELL),
        imagebox("S_S", 0, 0, "images/SECOND_0.png", (1, 1)),
        imagebox("S_G", 1, 0, "images/SECOND_0.png", (1, 1)),
        imagebox("DAY_S", DAY_X, DATE_Y, "images/SMALL_0.png", DAY_CELL),
        imagebox("DAY_G", DAY_X + DAY_CELL[0], DATE_Y, "images/SMALL_1.png", DAY_CELL),
        gauge_box("STEP", 7),
        gauge_box("CALO", 4),
        imagebox("WEEK", WEEK_X, DATE_Y, "images/0WEEK_3.png", WEEK_SIZE),
        gauge_box("BAT", 6),
        label("BATTERY", (0, 2, 2, 2), "", 16, hidden),
        label("STEPS", (2, 2, 2, 2), "", 16, hidden),
        label("CALOR", (4, 2, 2, 2), "", 16, hidden),
        label("DISTAN", (6, 2, 2, 2), "", 16, hidden),
        button("BUT_STRPS", (90, 0, 230, 60)),
        button("BUT_CALO", (0, 330, 130, 172)),
        button("BUT_DISTAN", (8, 2, 2, 2)),
        imagebox("APM", 2, 0, "images/AM.png", (1, 1)),
    ]}
    finish(face_dir, tree, {"id": "com.example.stripe", "name": "stripe", "version": "qxlsdz.2.0.1", "donor": "bolt01"})


# --------------------------------------------------------------------------------- face "copper" (donor bolt04)
def make_copper():
    """Black face: 'WED APR 01' on top, giant tall copper HH:MM, three round readouts (steps, heart rate,
    battery).  Donor script: bolt04 (the only stock face with a month-name image and heart-rate digits).
    Everything else that script drives (weather, SpO2, calories, distance, seconds, small analog clock) is kept
    in the layout as 1x1 transparent widgets along the top edge."""
    face_dir = os.path.join(ROOT, "samples", "faces", "copper")
    os.makedirs(os.path.join(face_dir, "images"), exist_ok=True)
    img = lambda n: os.path.join(face_dir, "images", n + ".png")    # noqa: E731
    copper, tan, disc, track = (198, 150, 112), (222, 180, 142), (46, 31, 21), (92, 64, 44)
    made = set()

    def save(im, name):
        im.save(img(name))
        made.add(name)

    def small_text(txt, fnt, color, cell, align="c", tracking=0):
        t = text_image(txt, fnt, color + (255,), tracking=tracking)
        t = t.resize((max(1, round(t.width / SS)), max(1, round(t.height / SS))), Image.LANCZOS)
        ref = text_image("H", fnt, color + (255,))
        out = Image.new("RGBA", cell, TRANSPARENT)
        x = {"l": 0, "c": (cell[0] - t.width) // 2, "r": cell[0] - t.width}[align]
        out.alpha_composite(t, (max(0, x), max(0, (cell[1] - round(ref.height / SS)) // 2)))
        return out

    # ---- time: four tall digits and a colon
    TIME_CELL, TY, COLON_W = (82, 252), 94, 30
    TX = (W - (4 * TIME_CELL[0] + COLON_W)) // 2
    xs = [TX, TX + TIME_CELL[0], TX + 2 * TIME_CELL[0] + COLON_W, TX + 3 * TIME_CELL[0] + COLON_W]
    digits = digit_cells(font("AbrilFatface.ttf", 348 * SS), copper + (255,), *TIME_CELL, squeeze=0.37)
    for d in "0123456789":
        save(digits[d], "TIME_" + d)
        save(digits[d], "M_" + d)

    # ---- date line
    DATE_Y, DATE_H = 40, 32
    WEEK_CELL, MON_CELL, NUM_CELL = (76, DATE_H), (70, DATE_H), (18, DATE_H)
    df = font("Inter.ttf", 28 * SS, wght=600, opsz=28)
    for i, n in enumerate(["SUN", "MON", "TUE", "WED", "THU", "FRI", "SAT"]):
        save(small_text(n, df, tan, WEEK_CELL, "r", tracking=SS), "0WEEK%d" % i)
    for i, n in enumerate(["JAN", "FEB", "MAR", "APR", "MAY", "JUN", "JUL", "AUG", "SEP", "OCT", "NOV", "DEC"]):
        save(small_text(n, df, tan, MON_CELL, "c", tracking=SS), "0mon_%d" % (i + 1))
    for d in "0123456789":
        save(small_text(d, df, tan, NUM_CELL, "c"), "NUM_" + d)
    gap = 8
    DX = (W - (WEEK_CELL[0] + gap + MON_CELL[0] + gap + 2 * NUM_CELL[0])) // 2
    MON_X = DX + WEEK_CELL[0] + gap
    NUM_X = MON_X + MON_CELL[0] + gap

    # ---- three readouts
    CY, R = 421, 50
    CXS = (83, 205, 327)
    STEP_CELL, BPM_CELL, BATT_CELL, BATT_P = (12, 20), (22, 34), (14, 22), (20, 22)
    sf = font("Inter.ttf", 19 * SS, wght=600, opsz=20)
    for d in "0123456789":
        save(small_text(d, sf, tan, STEP_CELL), "SMALL_" + d)
    save(small_text("-", sf, tan, STEP_CELL), "T")
    bf = font("Inter.ttf", 34 * SS, wght=600, opsz=32)
    for d in "0123456789":
        save(small_text(d, bf, tan, BPM_CELL), "BPM_" + d)
    save(small_text("-", bf, tan, BPM_CELL), "T2")
    tf = font("Inter.ttf", 21 * SS, wght=600, opsz=20)
    for d in "0123456789":
        save(small_text(d, tf, tan, BATT_CELL), "BATT_" + d)
    save(small_text("%", font("Inter.ttf", 17 * SS, wght=600, opsz=18), tan, BATT_P), "BATT_P")
    save(Image.new("RGBA", BATT_CELL, TRANSPARENT), "BATT_BLANK")
    save(Image.new("RGBA", STEP_CELL, TRANSPARENT), "SMALL_BLANK")
    save(Image.new("RGBA", BPM_CELL, TRANSPARENT), "BPM_BLANK")

    GAUGE = 2 * R
    for lvl in range(11):
        g = Image.new("RGBA", (GAUGE * SS, GAUGE * SS), TRANSPARENT)
        d = ImageDraw.Draw(g)
        box = (7 * SS, 7 * SS, (GAUGE - 7) * SS, (GAUGE - 7) * SS)
        d.arc(box, 135, 405, fill=track + (255,), width=6 * SS)
        if lvl:
            d.arc(box, 135, 135 + 270 * lvl / 10, fill=copper + (255,), width=6 * SS)
        save(g.resize((GAUGE, GAUGE), Image.LANCZOS), "BAT_%d" % lvl)

    # ---- background
    bg = Image.new("RGBA", (W * SS, H * SS), (0, 0, 0, 255))
    d = ImageDraw.Draw(bg)
    colon_x = (TX + 2 * TIME_CELL[0] + COLON_W / 2) * SS
    for yy in (TY + 96, TY + 178):
        d.ellipse((colon_x - 8 * SS, yy * SS - 8 * SS, colon_x + 8 * SS, yy * SS + 8 * SS), fill=copper + (255,))
    for cx in CXS:
        d.ellipse(((cx - R) * SS, (CY - R) * SS, (cx + R) * SS, (CY + R) * SS), fill=disc + (255,))
    # steps: two footprints above the count
    cx, cy = CXS[0] * SS, (CY - 17) * SS
    for dx, dy in ((-7, 3), (7, -3)):
        ox, oy = cx + dx * SS, cy + dy * SS
        d.ellipse((ox - 5 * SS, oy - 11 * SS, ox + 5 * SS, oy + 2 * SS), fill=tan + (255,))
        d.ellipse((ox - 3.6 * SS, oy + 4 * SS, ox + 3.6 * SS, oy + 10 * SS), fill=tan + (255,))
    # heart above the rate, "BPM" under it
    cx, cy = CXS[1] * SS, (CY - 31) * SS
    hr = 5.2 * SS
    d.ellipse((cx - 2 * hr, cy - hr, cx, cy + hr), fill=tan + (255,))
    d.ellipse((cx, cy - hr, cx + 2 * hr, cy + hr), fill=tan + (255,))
    d.polygon([(cx - 1.86 * hr, cy + 0.42 * hr), (cx + 1.86 * hr, cy + 0.42 * hr), (cx, cy + 2.5 * hr)], fill=tan + (255,))
    bg = bg.resize((W, H), Image.LANCZOS)
    bpm = small_text("BPM", font("Inter.ttf", 14 * SS, wght=700, opsz=14), tan, (40, 16), tracking=SS)
    bg.alpha_composite(bpm, (CXS[1] - 20, CY + 23))
    # small battery glyph under the percentage
    d = ImageDraw.Draw(bg)
    bx, by = CXS[2], CY + 24
    d.rounded_rectangle((bx - 11, by - 5, bx + 9, by + 5), radius=2, outline=tan + (255,), width=2)
    d.rectangle((bx + 10, by - 2, bx + 12, by + 2), fill=tan + (255,))
    save(bg, "Background")

    # ---- everything else the bolt04 script can ask for: 1x1 transparent
    names = json.load(open(os.path.join(ROOT, "samples", "faces", "bolt04_image_names.json")))
    for n in names:
        if n not in made and n != "dial_preview":
            Image.new("RGBA", (1, 1), TRANSPARENT).save(img(n))

    junk_x = [0]

    def junk(wid, image):
        junk_x[0] += 1
        return imagebox(wid, junk_x[0], 0, "images/%s.png" % image, (1, 1))

    def tiny_panel(wid, kids, hidden):
        props = {"bg": CLEAR, "rect": [0, 1, 8, 1], "p7": 0}
        if hidden:
            props = {"bg": CLEAR, "hidden": True, "rect": [0, 1, 8, 1], "p7": 0}
        return {"type": "panel", "id": wid, "props": props,
                "children": [imagebox(k, i, 0, "images/%s.png" % im, (1, 1)) for i, (k, im) in enumerate(kids)]}

    BAT_PANEL_X = CXS[2] - 103                # the script sets BAT_n x = 72..114 inside this panel
    step_x = CXS[0] - 2 * STEP_CELL[0]
    children = [
        imagebox("BAT", CXS[2] - R, CY - R, "images/BAT_8.png", (GAUGE, GAUGE)),
        imagebox("TIME_H_S", xs[0], TY, "images/TIME_1.png", TIME_CELL),
        imagebox("TIME_H_G", xs[1], TY, "images/TIME_0.png", TIME_CELL),
        imagebox("TIME_M_S", xs[2], TY, "images/M_0.png", TIME_CELL),
        imagebox("TIME_M_G", xs[3], TY, "images/M_9.png", TIME_CELL),
        junk("TIME_S_S", "S_0"), junk("TIME_S_G", "S_0"),
    ]
    for i, dgt in enumerate("7654"):
        children.append(imagebox("STEP_%d" % (i + 1), step_x + i * STEP_CELL[0], CY + 3, "images/SMALL_%s.png" % dgt, STEP_CELL))
    for i in (4, 5):
        children.append(imagebox("STEP_%d" % (i + 1), step_x + i * STEP_CELL[0], CY + 3, "images/SMALL_BLANK.png", STEP_CELL))
    bpm_x = CXS[1] - BPM_CELL[0]
    children += [
        imagebox("BPM_0", bpm_x, CY - 16, "images/BPM_6.png", BPM_CELL),
        imagebox("BPM_1", bpm_x + BPM_CELL[0], CY - 16, "images/BPM_2.png", BPM_CELL),
        imagebox("BPM_2", bpm_x + 2 * BPM_CELL[0], CY - 16, "images/BPM_BLANK.png", BPM_CELL),
        junk("DU", "T_C"), junk("APM", "AM"),
        imagebox("WEEK", DX, DATE_Y, "images/0WEEK3.png", WEEK_CELL),
        imagebox("MONTH", MON_X, DATE_Y, "images/0mon_4.png", MON_CELL),
        junk("WEATHER_IMG", "not"),
        {"type": "panel", "id": "BATPAN", "props": {"bg": CLEAR, "rect": [BAT_PANEL_X, CY - 13, 140, BATT_CELL[1]], "p7": 0},
         "children": [
            imagebox("BAT_1", 78, 0, "images/BATT_8.png", BATT_CELL),
            imagebox("BAT_2", 92, 0, "images/BATT_2.png", BATT_CELL),
            imagebox("BAT_3", 120, 0, "images/BATT_BLANK.png", BATT_CELL),
            imagebox("BAT_4", 106, 0, "images/BATT_P.png", BATT_P)]},
        imagebox("DAY_S", NUM_X, DATE_Y, "images/NUM_0.png", NUM_CELL),
        imagebox("DAY_G", NUM_X + NUM_CELL[0], DATE_Y, "images/NUM_1.png", NUM_CELL),
    ]
    children += [junk("DU_%d" % i, "WTH_T") for i in range(14)]
    children += [junk("SP_%d" % i, "SPO_T") for i in range(1, 5)]
    children += [junk("KCAL_%d" % i, "T3") for i in range(1, 6)]
    children += [
        tiny_panel("DIS_PAN", [("DIS1_G", "DIS_0"), ("DIS1_point", "P"), ("DIS1_point_1", "DIS_0"),
                               ("DIS1_point_2", "DIS_0"), ("DIS1_unit", "KM")], True),
        tiny_panel("DIS_PAN_1", [("DIS2_S", "DIS_0"), ("DIS2_G", "DIS_0"), ("DIS2_point", "P"),
                                 ("DIS2_point_1", "DIS_0"), ("DIS2_point_2", "DIS_0"), ("DIS2_unit", "KM")], False),
        {"type": "clock", "id": "QCCLOCK", "props": {"bg": CLEAR, "rect": [0, 2, 2, 2], "hourImage": "images/hour.png",
                                                     "minuteImage": "images/min.png", "p11": 0, "hourPivot": [0, 0],
                                                     "minutePivot": [0, 0], "secondPivot": [0, 0]}},
        button("BUT_WTH_1", (0, 4, 1, 1)), button("BUT_WTH_2", (1, 4, 1, 1)),
        button("BUT_BPM", (CXS[1] - R, CY - R, 2 * R, 2 * R)),
        button("BUT_DIS", (2, 4, 1, 1)), button("BUT_KCAL", (3, 4, 1, 1)),
        button("BUT_STEP", (CXS[0] - R, CY - R, 2 * R, 2 * R)),
        button("BUT_SPO", (4, 4, 1, 1)),
    ]
    tree = {"type": "panel", "id": "main", "props": {"bgimage": "images/Background.png", "rect": [0, 0, W, H]},
            "children": children}
    finish(face_dir, tree, {"id": "com.example.copper", "name": "copper", "version": "qxlsdz.2.0.1", "donor": "bolt04"})


FACES = {"stripe": make_stripe, "copper": make_copper}

if __name__ == "__main__":
    which = sys.argv[1:] or ["all"]
    for name in (FACES if which == ["all"] else which):
        FACES[name]()
