"""Face "ivory": silver-white dress dial, twelve radiating navy Roman numerals, railroad minute track, guilloche
centre, framed date window at 3 o'clock, blued-steel sword hands.  Donor script: bolt05 (analog + date).

    python -I scripts/faces/ivory.py
    python -I scripts/face_build.py build samples/faces/ivory --donor assets/dials/bolt05 -o samples/faces/out/ivory.dial

Live: the three hands (QCCLOCK_1) and the day of month (DAY_S/DAY_G <- NUM_<d>).  WEEK is kept as a 1x1 blank.
"""
import json
import math
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import make_faces as mf  # noqa: E402

import numpy as np  # noqa: E402
from PIL import Image, ImageDraw, ImageFilter  # noqa: E402

W, H, SS = mf.W, mf.H, mf.SS
CX, CY = 205, 251
FACE_DIR = os.path.join(mf.ROOT, "samples", "faces", "ivory")
NAVY = (27, 36, 64)
FONT_NUM = ("BodoniModa.ttf", dict(wght=900, opsz=6))
HAIR = 10                                   # horizontal stroke fattening of the numeral glyphs (glyph px)

# railroad track: outer frame rect half-size (centred on CX, CY)
TW, TH = 116, 152
# date window (outer frame) and digit cells
WIN = (343, 229, 393, 273)
DAY_CELL = (15, 26)

HOUR = dict(size=(36, 178), pivot=(18, 135))
MINUTE = dict(size=(36, 218), pivot=(18, 173))
SECOND = dict(size=(26, 253), pivot=(13, 204))


def img(name):
    return os.path.join(FACE_DIR, "images", name + ".png")


# ------------------------------------------------------------------------------------------------ numerals
BANDS = {"top": (0, -1), "right": (1, 0), "bottom": (0, 1), "left": (-1, 0)}

# text, band, outer depth, inner depth (px from centre along the band normal), lateral centre at mid depth
# (screen x for top/bottom, screen y for sides), lateral width at mid depth
NUMERALS = [
    ("XII", "top", 233, 160, 205, 74),
    ("XI", "top", 222, 160, 116, 62),
    ("I", "top", 222, 160, 297, 30),
    ("II", "right", 189, 129, 160, 58),
    ("IIII", "right", 189, 129, 352, 96),
    ("V", "bottom", 222, 160, 297, 48),
    ("VI", "bottom", 233, 160, 205, 54),
    ("VII", "bottom", 222, 160, 113, 70),
    ("VIII", "left", 189, 129, 347, 98),
    ("IX", "left", 189, 129, 251, 64),
    ("X", "left", 189, 129, 152, 52),
]


def glyph(txt):
    """Tight alpha mask of a numeral, big (about 400 px tall)."""
    f = mf.font(FONT_NUM[0], 420, **FONT_NUM[1])
    t = mf.text_image(txt, f, (255, 255, 255, 255), tracking=-14)
    g = np.asarray(t.getchannel("A"), dtype=np.float32) / 255.0
    # the numerals get squeezed sideways a lot: fatten every stroke horizontally so hairlines and serifs survive
    k = HAIR
    g = np.pad(g, ((0, 0), (k, k)))
    out = g.copy()
    for i in range(1, k + 1):
        out = np.maximum(out, np.maximum(np.roll(g, i, 1), np.roll(g, -i, 1)))
    return out


def numeral_mask():
    """Alpha mask (W*SS x H*SS) of all numerals, each mapped so its strokes radiate from the centre and its
    top/bottom edges stay parallel to the case edge (the Tank look)."""
    ys, xs = np.mgrid[0:H * SS, 0:W * SS].astype(np.float32)
    px = (xs + 0.5) / SS - CX
    py = (ys + 0.5) / SS - CY
    out = np.zeros((H * SS, W * SS), np.float32)
    for txt, band, a_out, a_in, lat, width in NUMERALS:
        g = glyph(txt)
        gh, gw = g.shape
        nx, ny = BANDS[band]
        tx, ty = -ny, nx                      # glyph "right" direction on screen
        a = px * nx + py * ny                 # outward depth
        b = px * tx + py * ty                 # lateral offset
        a_mid = (a_out + a_in) / 2
        lat_off = (lat - CX) * tx if band in ("top", "bottom") else (lat - CY) * ty
        s_c = lat_off / a_mid
        ks = width / (gw * a_mid)             # slope per glyph px
        with np.errstate(divide="ignore", invalid="ignore"):
            s = b / a
            gx = gw / 2 + (s - s_c) / ks
            gy = (a_out - a) / (a_out - a_in) * gh
        ok = (a > 1) & (gx >= 0) & (gx < gw - 1) & (gy >= 0) & (gy < gh - 1)
        ix, iy = gx[ok], gy[ok]
        x0, y0 = ix.astype(np.int32), iy.astype(np.int32)
        fx, fy = ix - x0, iy - y0
        v = (g[y0, x0] * (1 - fx) * (1 - fy) + g[y0, x0 + 1] * fx * (1 - fy)
             + g[y0 + 1, x0] * (1 - fx) * fy + g[y0 + 1, x0 + 1] * fx * fy)
        out[ok] = np.maximum(out[ok], v)
    return Image.fromarray((out * 255).astype(np.uint8), "L")


# ---------------------------------------------------------------------------------------------- background
def ray_rect(theta, hw, hh):
    """Point where the ray from the centre at clock angle theta (0 = 12 o'clock, clockwise) meets the rect."""
    dx, dy = math.sin(theta), -math.cos(theta)
    t = min(hw / abs(dx) if abs(dx) > 1e-9 else 1e9, hh / abs(dy) if abs(dy) > 1e-9 else 1e9)
    return dx * t, dy * t


def textures():
    """Silver sunray dial + guilloche centre panel, as an RGB float array at 2x."""
    k = 2
    ys, xs = np.mgrid[0:H * k, 0:W * k].astype(np.float64)
    px, py = (xs + 0.5) / k - CX, (ys + 0.5) / k - CY
    r = np.hypot(px, py)
    th = np.arctan2(px, -py)                                  # clock angle
    rng = np.random.default_rng(7)
    bins = 5400
    noise = rng.normal(0, 1, bins)
    noise = np.convolve(np.concatenate([noise[-6:], noise, noise[:6]]), np.ones(5) / 5, "same")[6:-6]
    idx = ((th + math.pi) / (2 * math.pi) * bins).astype(int) % bins
    sun = 224 + 3.4 * noise[idx] + 5.5 * np.cos(2 * (th - 0.7)) - 0.035 * np.maximum(r - 150, 0)
    # guilloche: scalloped rings with 16 radiating cusps
    cusp = np.abs(np.sin(8 * th))
    reff = r * (1 + 0.12 * cusp ** 0.8)
    rings = np.cos(2 * math.pi * reff / 4.2)
    rays = np.cos(16 * th) * 0.5
    gu = 231 + 8.0 * rings + 3.0 * rays + 3.0 * np.cos(2 * (th - 0.7)) - 0.02 * r
    inner_hw, inner_hh = TW - 21, TH - 21
    inside = (np.abs(px) <= inner_hw) & (np.abs(py) <= inner_hh)
    v = np.where(inside, gu, sun)
    rgb = np.stack([v - 1.5, v - 0.5, v + 2.0], -1)           # a touch cool, like steel
    im = Image.fromarray(np.clip(rgb, 0, 255).astype(np.uint8), "RGB").resize((W, H), Image.LANCZOS)
    return im.convert("RGBA")


def draw_track(d):
    """Railroad minute track at SS: double outer frame, radiating ticks, double inner frame."""
    s = SS
    line = (40, 46, 70, 255)

    def rect(off, width):
        x0, y0 = (CX - TW + off) * s, (CY - TH + off) * s
        x1, y1 = (CX + TW - off) * s, (CY + TH - off) * s
        d.rectangle((x0, y0, x1, y1), outline=line, width=max(1, round(width * s)))

    rect(0, 1.3)
    rect(3.2, 0.7)
    rect(18.2, 0.9)
    rect(20.6, 0.6)
    t_out, t_in = 5.4, 16.4
    for m in range(60):
        th = math.radians(m * 6)
        ox, oy = ray_rect(th, TW - t_out, TH - t_out)
        ix, iy = ray_rect(th, TW - t_in, TH - t_in)
        dx, dy = ox - ix, oy - iy
        ln = math.hypot(dx, dy)
        nx, ny = -dy / ln, dx / ln
        if m % 5 == 0:
            hw, ins = 2.3, 0.0
            col = NAVY + (255,)
        else:
            hw, ins = 0.55, 0.0
            col = (38, 44, 72, 255)
        a = (ix + dx * ins, iy + dy * ins)
        pts = [(a[0] + nx * hw, a[1] + ny * hw), (ox + nx * hw, oy + ny * hw),
               (ox - nx * hw, oy - ny * hw), (a[0] - nx * hw, a[1] - ny * hw)]
        d.polygon([((CX + x) * s, (CY + y) * s) for x, y in pts], fill=col)


def draw_border(d):
    """Fine engraved hatch just inside the screen edge, then a thin dark line."""
    s = SS
    total, path = mf.rr_path(0, 0, W, H, mf.CORNER)
    n = int(total / 2.6)
    for i in range(n):
        x, y, nx, ny = path(i * total / n)
        tx, ty = ny, -nx
        a = (x + nx * 1.5, y + ny * 1.5)
        b = (x + nx * 8 + tx * 3.2, y + ny * 8 + ty * 3.2)
        d.line([(a[0] * s, a[1] * s), (b[0] * s, b[1] * s)], fill=(150, 154, 164, 255), width=int(0.8 * s))
    d.rounded_rectangle((9.5 * s, 9.5 * s, (W - 9.5) * s, (H - 9.5) * s), (mf.CORNER - 9.5) * s,
                        outline=(120, 126, 140, 255), width=int(0.8 * s))


def draw_date(d):
    s = SS
    # pointer triangle
    x0 = CX + TW + 9
    d.polygon([(x0 * s, (CY - 6) * s), ((x0 + 9) * s, CY * s), (x0 * s, (CY + 6) * s)], fill=NAVY + (255,))
    x0, y0, x1, y1 = WIN
    d.rectangle((x0 * s, y0 * s, x1 * s, y1 * s), fill=NAVY + (255,))
    d.rectangle(((x0 + 2.2) * s, (y0 + 2.2) * s, (x1 - 2.2) * s, (y1 - 2.2) * s), fill=(206, 208, 214, 255))
    d.rectangle(((x0 + 3.4) * s, (y0 + 3.4) * s, (x1 - 3.4) * s, (y1 - 3.4) * s), fill=(236, 237, 240, 255))
    # recess: shadow along the top and left inner edges
    for k, a in enumerate((70, 40, 20)):
        o = 3.4 + k
        d.line([((x0 + o) * s, (y0 + o) * s), ((x1 - 3.4) * s, (y0 + o) * s)], fill=(150, 154, 166, a), width=s)
        d.line([((x0 + o) * s, (y0 + o) * s), ((x0 + o) * s, (y1 - 3.4) * s)], fill=(150, 154, 166, a), width=s)


def wordmarks(bg):
    def place(txt, fnt, height, stretch, tracking, cy):
        t = mf.text_image(txt, fnt, NAVY + (255,), tracking=tracking)
        sc = height / t.height
        t = t.resize((round(t.width * sc * stretch), round(height)), Image.LANCZOS)
        bg.alpha_composite(t, (CX - t.width // 2, round(cy - t.height / 2)))
    place("CLASSIC", mf.font("BodoniModa.ttf", 200, wght=560, opsz=11), 15, 1.42, 18, 170)
    place("AUTOMATIC", mf.font("Inter.ttf", 160, wght=500, opsz=14), 8, 1.45, 34, 330)


def background():
    bg = textures()
    over = Image.new("RGBA", (W * SS, H * SS), mf.TRANSPARENT)
    d = ImageDraw.Draw(over)
    draw_border(d)
    draw_track(d)
    draw_date(d)
    over = over.resize((W, H), Image.LANCZOS)
    bg.alpha_composite(over)
    mask = numeral_mask().resize((W, H), Image.LANCZOS)
    layer = Image.new("RGBA", (W, H), NAVY + (255,))
    layer.putalpha(mask)
    bg.alpha_composite(layer)
    wordmarks(bg)
    return bg


# ---------------------------------------------------------------------------------------------------- hands
DARK, LIGHT, RIDGE, EDGE = (26, 37, 98, 255), (36, 52, 130, 255), (84, 108, 196, 255), (12, 17, 48, 255)


def hand_canvas(spec):
    w, h = spec["size"]
    return Image.new("RGBA", (w * SS, h * SS), mf.TRANSPARENT)


def finish_hand(im, spec, shadow=0.28):
    w, h = spec["size"]
    im = im.resize((w, h), Image.LANCZOS)
    a = im.getchannel("A").filter(ImageFilter.GaussianBlur(1.6))
    sh = Image.new("RGBA", (w, h), (10, 14, 30, 255))
    sh.putalpha(a.point(lambda v: int(v * shadow)))
    sh.alpha_composite(im)
    return sh


def sword(spec, tip, widest, half, neck, tail, tail_w, hub):
    """Sword hand pointing up; lengths in px above (+) / below (-) the pivot."""
    im = hand_canvas(spec)
    d = ImageDraw.Draw(im)
    ax, py = spec["pivot"]
    P = lambda dx, up: ((ax + dx) * SS, (py - up) * SS)      # noqa: E731
    # tail with rounded end
    d.polygon([P(-tail_w, 0), P(tail_w, 0), P(tail_w, tail + tail_w), P(-tail_w, tail + tail_w)], fill=EDGE)
    cx, cy = P(0, tail + tail_w)
    d.ellipse((cx - tail_w * SS, cy - tail_w * SS, cx + tail_w * SS, cy + tail_w * SS), fill=EDGE)
    d.polygon([P(-tail_w + 0.8, 0), P(tail_w - 0.8, 0), P(tail_w - 0.8, tail + tail_w), P(-tail_w + 0.8, tail + tail_w)],
              fill=DARK)
    # blade: outline, then two facets and a ridge
    e = 0.8
    d.polygon([P(-neck - e, 4), P(-half - e, widest), P(0, tip + 1.6), P(half + e, widest), P(neck + e, 4)], fill=EDGE)
    d.polygon([P(-neck, 4), P(-half, widest), P(0, tip), P(0, 4)], fill=DARK)
    d.polygon([P(0, 4), P(0, tip), P(half, widest), P(neck, 4)], fill=LIGHT)
    d.line([P(0, 8), P(0, tip - 3)], fill=RIDGE, width=max(1, int(0.9 * SS)))
    # hub
    cx, cy = P(0, 0)
    for r, col in ((hub + 0.8, EDGE), (hub, DARK)):
        d.ellipse((cx - r * SS, cy - r * SS, cx + r * SS, cy + r * SS), fill=col)
    return finish_hand(im, spec)


def second_hand():
    spec = SECOND
    im = hand_canvas(spec)
    d = ImageDraw.Draw(im)
    ax, py = spec["pivot"]
    P = lambda dx, up: ((ax + dx) * SS, (py - up) * SS)      # noqa: E731
    blue = (36, 54, 150, 255)
    d.polygon([P(-0.85, 0), P(-0.45, 180), P(0.45, 180), P(0.85, 0)], fill=blue)
    d.polygon([P(-1.1, 0), P(-1.1, -40), P(1.1, -40), P(1.1, 0)], fill=blue)
    # counterweight: elongated lozenge
    d.polygon([P(0, -22), P(-3.6, -31), P(0, -42), P(3.6, -31)], fill=EDGE)
    d.polygon([P(0, -23.5), P(-2.6, -31), P(0, -40.5), P(2.6, -31)], fill=blue)
    # centre cap
    cx, cy = P(0, 0)
    for r, col in ((6.4, EDGE), (5.6, DARK), (3.6, LIGHT), (1.3, EDGE)):
        d.ellipse((cx - r * SS, cy - r * SS, cx + r * SS, cy + r * SS), fill=col)
    return finish_hand(im, spec, shadow=0.22)


def hands():
    sword(HOUR, tip=100, widest=34, half=6.6, neck=2.2, tail=-20, tail_w=2.4, hub=7.5).save(img("Hour"))
    sword(MINUTE, tip=150, widest=46, half=5.0, neck=1.8, tail=-26, tail_w=2.0, hub=6.5).save(img("Min"))
    second_hand().save(img("sec"))


# -------------------------------------------------------------------------------------------------- digits
def day_digits():
    f = mf.font("BodoniModa.ttf", 27 * SS, wght=640, opsz=28)
    cells = mf.digit_cells(f, NAVY + (255,), *DAY_CELL, squeeze=0.95)
    for d, im in cells.items():
        im.save(img("NUM_" + d))


# ---------------------------------------------------------------------------------------------- assemble
def layout():
    x0, y0, x1, y1 = WIN
    dx = (x0 + x1) // 2 - DAY_CELL[0]
    dy = (y0 + y1) // 2 - DAY_CELL[1] // 2
    return {"type": "panel", "id": "main", "props": {"bgimage": "images/Background.png", "rect": [0, 0, W, H]},
            "children": [
        mf.imagebox("WEEK", 0, 0, "images/0WEEK3.png", (1, 1)),
        mf.imagebox("DAY_S", dx, dy, "images/NUM_0.png", DAY_CELL),
        mf.imagebox("DAY_G", dx + DAY_CELL[0], dy, "images/NUM_6.png", DAY_CELL),
        {"type": "clock", "id": "QCCLOCK_1",
         "props": {"bg": mf.CLEAR, "rect": [0, 0, W, H], "hourImage": "images/Hour.png",
                   "minuteImage": "images/Min.png", "secondImage": "images/sec.png", "p11": 0,
                   "hourPivot": list(HOUR["pivot"]), "minutePivot": list(MINUTE["pivot"]),
                   "secondPivot": list(SECOND["pivot"])}},
    ]}


def with_hands(base, h, m, s):
    out = base.copy()
    angles = {"Hour": (h % 12 + m / 60 + s / 3600) * 30, "Min": (m + s / 60) * 6, "sec": s * 6}
    for name, spec in (("Hour", HOUR), ("Min", MINUTE), ("sec", SECOND)):
        hand = Image.open(img(name)).convert("RGBA")
        layer = Image.new("RGBA", (W, H), mf.TRANSPARENT)
        layer.paste(hand, (CX - spec["pivot"][0], CY - spec["pivot"][1]))
        out.alpha_composite(layer.rotate(-angles[name], resample=Image.BICUBIC, center=(CX, CY)))
    return out


def as_built(path):
    """The image as the watch will show it: the build quantises to 256 colours (FASTOCTREE, no dither)."""
    im = Image.open(path).convert("RGBA")
    return im.quantize(colors=256, method=Image.Quantize.FASTOCTREE, dither=Image.Dither.NONE).convert("RGBA")


def mock(tree, h, m, s, overrides=None):
    alpha = mf.compose(FACE_DIR, tree, overrides).getchannel("A")
    base = as_built(img("Background"))
    for c in tree["children"]:
        src = (overrides or {}).get(c["id"], c["props"].get("image"))
        if c["type"] == "imagebox" and src:
            base.alpha_composite(as_built(os.path.join(FACE_DIR, *src.split("/"))), tuple(c["props"]["rect"][:2]))
    out = with_hands(base, h, m, s)
    out.putalpha(alpha)
    return out


def main():
    os.makedirs(os.path.join(FACE_DIR, "images"), exist_ok=True)
    os.makedirs(os.path.join(mf.ROOT, "samples", "faces", "out"), exist_ok=True)
    background().save(img("Background"))
    hands()
    day_digits()
    for i in range(7):
        Image.new("RGBA", (1, 1), mf.TRANSPARENT).save(img("0WEEK%d" % i))
    tree = layout()
    mk = mock(tree, 10, 9, 36)
    mk.save(os.path.join(FACE_DIR, "mock.png"))
    prev = Image.new("RGBA", (W, H), (0, 0, 0, 255))
    prev.alpha_composite(mk)
    prev.resize((250, 306), Image.LANCZOS).save(img("dial_preview"))
    mock(tree, 4, 52, 10, {"DAY_S": "images/NUM_2.png", "DAY_G": "images/NUM_8.png"}).save(
        os.path.join(FACE_DIR, "mock_b.png"))
    mf.save_layout(FACE_DIR, "main", tree)
    with open(os.path.join(FACE_DIR, "face.json"), "w", encoding="utf-8") as fh:
        json.dump({"id": "com.example.ivory", "name": "ivory", "version": "qxlsdz.2.0.1", "donor": "bolt05"}, fh,
                  indent=1)
    print("wrote", FACE_DIR)


if __name__ == "__main__":
    main()
