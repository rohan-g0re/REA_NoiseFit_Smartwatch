"""Face "onyx": black dress-watch dial, brushed-silver radial Roman numerals, railroad minute track on a raised
inner frame, wordmark, AUTOMATIC plate and a white date window.  Donor script: bolt05 (analog + date).

    python -I scripts/faces/onyx.py
    python -I scripts/face_build.py build samples/faces/onyx --donor assets/dials/bolt05 -o samples/faces/out/onyx.dial

Live: the three hands (QCCLOCK_1) and the day of month (DAY_S / DAY_G).  WEEK is kept as a 1x1 transparent widget.
"""
import json
import math
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import make_faces as mf  # noqa: E402

import numpy as np  # noqa: E402
from PIL import Image, ImageChops, ImageDraw, ImageFilter  # noqa: E402

SS, W, H = mf.SS, mf.W, mf.H
CX, CY = 205, 251                       # clock centre on screen
FACE_DIR = os.path.join(mf.ROOT, "samples", "faces", "onyx")
IMG = os.path.join(FACE_DIR, "images")
TINT = 0                                # neutral greys: the build quantiser (FASTOCTREE) buckets each channel in 16s


def grey(v, a=255):
    v = int(max(0, min(255, v)))
    return (v, v, min(255, v + TINT), a)


def lum_rgba(lum, alpha):
    """float arrays (h, w) -> RGBA image, neutral grey with the tint."""
    lum = np.clip(lum, 0, 255)
    rgb = np.stack([lum, lum, np.clip(lum + TINT, 0, 255), np.clip(alpha, 0, 255)], axis=-1)
    return Image.fromarray(rgb.astype(np.uint8), "RGBA")


# ------------------------------------------------------------------------------------------------ background
def dial_texture():
    """Near-black dial: fine sunray lines + faint sector shading + faint concentric guilloche (SS scale)."""
    w, h = W * SS, H * SS
    ys, xs = np.mgrid[0:h, 0:w].astype(np.float32)
    dx, dy = xs / SS - CX, ys / SS - CY
    ang = np.arctan2(dy, dx)
    r = np.hypot(dx, dy)
    lum = 13.0
    lum = lum + 3.5 * np.cos(ang * 12)                       # broad sectors, as in the reference
    lum = lum + 3.0 * np.sin(ang * 200)                      # fine sunray lines
    lum = lum + 2.6 * np.sin(r * 1.1 + 9 * np.sin(ang * 4))   # faint wavy guilloche rings
    lum = lum * np.clip(1.15 - r / 420, 0.6, 1.1)
    return lum


def ray_rect(theta, hx, hy):
    """Distance from the centre along direction theta (0 = 12 o'clock, clockwise) to a centred hx x hy box."""
    dx, dy = math.sin(theta), -math.cos(theta)
    t = min(hx / abs(dx) if abs(dx) > 1e-9 else 1e9, hy / abs(dy) if abs(dy) > 1e-9 else 1e9)
    return t, dx, dy


FRAME = (91, 104, 319, 398)              # inner frame outer edge (centred on the clock centre)
BAND = 14                                # railroad band width


def draw_frame(canvas):
    """Raised black frame with the railroad minute track, drawn onto the SS canvas."""
    x0, y0, x1, y1 = FRAME
    d = ImageDraw.Draw(canvas)
    s = SS
    # drop shadow around the frame
    sh = Image.new("L", canvas.size, 0)
    ImageDraw.Draw(sh).rectangle(((x0 - 3) * s, (y0 - 1) * s, (x1 + 3) * s, (y1 + 5) * s), fill=200)
    sh = sh.filter(ImageFilter.GaussianBlur(4 * s))
    ImageDraw.Draw(sh).rectangle(((x0 + BAND) * s, (y0 + BAND) * s, (x1 - BAND) * s, (y1 - BAND) * s), fill=0)
    inner = Image.new("L", canvas.size, 0)
    ImageDraw.Draw(inner).rectangle(((x0 + BAND) * s, (y0 + BAND) * s, (x1 - BAND) * s, (y1 - BAND) * s), fill=110)
    inner = inner.filter(ImageFilter.GaussianBlur(3 * s))      # soft inner shadow under the raised frame
    ImageDraw.Draw(inner).rectangle(((x0 + BAND + 7) * s, (y0 + BAND + 7) * s, (x1 - BAND - 7) * s, (y1 - BAND - 7) * s),
                                    fill=0)
    black = Image.new("RGBA", canvas.size, (0, 0, 0, 255))
    canvas.paste(black, (0, 0), sh)
    canvas.paste(black, (0, 0), ImageChops.subtract(Image.new("L", canvas.size, 110), inner).point(
        lambda v: 0 if v > 108 else 110 - v))
    # band body, outer bevel, inner edge
    band = Image.new("L", canvas.size, 0)
    bd = ImageDraw.Draw(band)
    bd.rectangle((x0 * s, y0 * s, x1 * s, y1 * s), fill=255)
    bd.rectangle(((x0 + BAND) * s, (y0 + BAND) * s, (x1 - BAND) * s, (y1 - BAND) * s), fill=0)
    canvas.paste(Image.new("RGBA", canvas.size, grey(14)), (0, 0), band)
    d.line([(x0 * s, y1 * s), (x0 * s, y0 * s), (x1 * s, y0 * s)], fill=grey(70), width=int(1.2 * s))
    d.line([(x1 * s, y0 * s), (x1 * s, y1 * s), (x0 * s, y1 * s)], fill=grey(38), width=int(1.2 * s))
    ix0, iy0, ix1, iy1 = x0 + BAND, y0 + BAND, x1 - BAND, y1 - BAND
    d.line([(ix0 * s, iy1 * s), (ix0 * s, iy0 * s), (ix1 * s, iy0 * s)], fill=grey(4), width=int(1.6 * s))
    d.line([(ix1 * s, iy0 * s), (ix1 * s, iy1 * s), (ix0 * s, iy1 * s)], fill=grey(46), width=int(1.0 * s))
    # ticks: radial, placed by angle (so the hands read true)
    ohx, ohy = (x1 - x0) / 2, (y1 - y0) / 2
    ihx, ihy = ohx - BAND, ohy - BAND
    for k in range(60):
        th = math.radians(k * 6)
        t_out, dx, dy = ray_rect(th, ohx - 2.2, ohy - 2.2)
        t_in, _, _ = ray_rect(th, ihx + 2.2, ihy + 2.2)
        nx, ny = -dy, dx
        if k % 15 == 0:
            half = 3.4
        elif k % 5 == 0:
            half = 2.5
        else:
            half = 0.8
        pts = []
        for t, sgn in ((t_in, 1), (t_out, 1), (t_out, -1), (t_in, -1)):
            pts.append(((CX + dx * t + sgn * nx * half) * s, (CY + dy * t + sgn * ny * half) * s))
        pts = [pts[0], pts[1], pts[2], pts[3]]
        d.polygon(pts, fill=grey(222 if k % 5 == 0 else 196))
        if k % 5 == 0:                                       # polished highlight on the bold markers
            hl = [((CX + dx * t_in + nx * half * 0.2) * s, (CY + dy * t_in + ny * half * 0.2) * s),
                  ((CX + dx * t_out + nx * half * 0.2) * s, (CY + dy * t_out + ny * half * 0.2) * s)]
            d.line(hl, fill=grey(250), width=int(0.8 * s))


def brushed(gw, gh, seed, top=236, bottom=176):
    """Brushed-silver luminance (gh, gw) in glyph space: vertical shade + streaks."""
    rng = np.random.default_rng(seed)
    v = np.linspace(top, bottom, gh, dtype=np.float32)[:, None] * np.ones((1, gw), np.float32)
    streak = rng.normal(0, 1, (gh, max(4, gw // 40))).astype(np.float32)
    streak = np.array(Image.fromarray(streak).resize((gw, gh), Image.BILINEAR))
    v += 9 * streak
    v += 4 * rng.normal(0, 1, (gh, gw)).astype(np.float32)
    return v


SIDES = {"T": ((1, 0), (0, -1)), "R": ((0, 1), (1, 0)), "B": ((-1, 0), (0, 1)), "L": ((0, -1), (-1, 0))}

NUMERALS = [  # text, centre, tangential width, radial height, side, shear gain
    ("XII", (205, 60), 86, 70, "T", 1.0),
    ("I", (306, 64), 30, 66, "T", 1.0),
    ("XI", (104, 64), 58, 66, "T", 1.0),
    ("II", (356, 160), 80, 62, "R", 1.2),
    ("III", (356, 251), 60, 62, "R", 1.0),
    ("IIII", (356, 342), 88, 62, "R", 1.2),
    ("VI", (205, 442), 56, 70, "B", 1.0),
    ("V", (306, 438), 44, 66, "B", 1.0),
    ("VII", (104, 438), 62, 66, "B", 1.0),
    ("VIII", (54, 342), 90, 62, "L", 1.2),
    ("IX", (54, 251), 64, 62, "L", 1.0),
    ("X", (54, 160), 52, 62, "L", 1.2),
]


def numeral_layer():
    fnt = mf.font("BodoniModa.ttf", 300, wght=900, opsz=11)
    layer = Image.new("RGBA", (W * SS, H * SS), mf.TRANSPARENT)
    for i, (txt, (px, py), w, h, side, gain) in enumerate(NUMERALS):
        g = mf.text_image(txt, fnt, (255, 255, 255, 255), stroke=3, tracking=22)
        gw, gh = w * SS, h * SS
        alpha = np.array(g.getchannel("A").resize((gw, gh), Image.LANCZOS), np.float32)
        lum = brushed(gw, gh, i)
        # brighter rim + slightly darker inner bevel
        a_img = Image.fromarray(alpha.astype(np.uint8))
        er = np.array(a_img.filter(ImageFilter.MinFilter(2 * (SS // 2) + 1)), np.float32)
        er2 = np.array(a_img.filter(ImageFilter.MinFilter(4 * (SS // 2) + 1)), np.float32)
        rim = np.clip(alpha - er, 0, 255) / 255
        bevel = np.clip(er - er2, 0, 255) / 255
        lum = lum * (1 - rim) + 252 * rim
        lum = lum - 26 * bevel
        glyph = lum_rgba(lum, alpha)
        # map glyph space -> screen: S = P + u t + v a, a = radial axis through the centre (sheared)
        t, r = SIDES[side]
        pcx, pcy = px - CX, py - CY
        along = pcx * r[0] + pcy * r[1]
        ax, ay = pcx / along, pcy / along
        ax, ay = r[0] + (ax - r[0]) * gain, r[1] + (ay - r[1]) * gain
        det = t[0] * ay - ax * t[1]
        A, B = ay / det, -ax / det
        D, E = t[1] / det, -t[0] / det
        Px, Py = px * SS, py * SS
        coeffs = (A, B, gw / 2 - A * Px - B * Py, D, E, gh / 2 - D * Px - E * Py)
        out = glyph.transform(layer.size, Image.AFFINE, coeffs, resample=Image.BICUBIC)
        layer.alpha_composite(out)
    return layer


def text_plain(txt, fnt, lum_top, lum_bot, tracking, xscale=1.0):
    g = mf.text_image(txt, fnt, (255, 255, 255, 255), tracking=tracking)
    gw, gh = round(g.width * xscale), g.height
    a = np.array(g.getchannel("A").resize((gw, gh), Image.LANCZOS), np.float32)
    lum = np.linspace(lum_top, lum_bot, gh, dtype=np.float32)[:, None] * np.ones((1, gw), np.float32)
    return lum_rgba(lum, a)


def background(show_mask_check=True):
    lum = dial_texture()
    canvas = lum_rgba(lum, np.full(lum.shape, 255, np.float32))
    draw_frame(canvas)
    s = SS
    d = ImageDraw.Draw(canvas)
    # wordmark
    wm = text_plain("CLASSIC", mf.font("Playfair.ttf", 21 * SS, wght=560), 238, 196, 2.2 * SS, xscale=1.32)
    canvas.alpha_composite(wm, (CX * s - wm.width // 2, 160 * s))
    # AUTOMATIC plate + date window
    am = text_plain("AUTOMATIC", mf.font("Michroma.ttf", 10 * SS), 236, 200, 1.6 * SS)
    pw, ph = am.width / s + 12, 15
    d.rectangle(((CX - pw / 2) * s, 331 * s, (CX + pw / 2) * s, (331 + ph) * s), fill=grey(4))
    d.line([((CX - pw / 2) * s, (331 + ph) * s), ((CX + pw / 2) * s, (331 + ph) * s)], fill=grey(48), width=s)
    canvas.alpha_composite(am, (CX * s - am.width // 2, round((331 + ph / 2) * s - am.height / 2)))
    wx0, wy0, wx1, wy1 = DATE_WIN
    d.rectangle(((wx0 - 4) * s, (wy0 - 4) * s, (wx1 + 4) * s, (wy1 + 4) * s), fill=grey(2))
    d.line([((wx0 - 4) * s, (wy1 + 4) * s), ((wx1 + 4) * s, (wy1 + 4) * s)], fill=grey(44), width=s)
    d.rectangle((wx0 * s, wy0 * s, wx1 * s, wy1 * s), fill=grey(246))
    d.line([(wx0 * s, wy0 * s), (wx1 * s, wy0 * s)], fill=grey(200), width=int(1.4 * s))
    # numerals with a soft shadow
    num = numeral_layer()
    shadow = Image.new("RGBA", canvas.size, (0, 0, 0, 0))
    sa = num.getchannel("A").filter(ImageFilter.GaussianBlur(2 * s))
    shadow.putalpha(sa.point(lambda v: v * 0.85))
    canvas.alpha_composite(shadow, (2 * s, 3 * s))
    canvas.alpha_composite(num)
    # centre hole
    r = 7
    d.ellipse(((CX - r) * s, (CY - r) * s, (CX + r) * s, (CY + r) * s), fill=grey(0))
    bg = canvas.resize((W, H), Image.LANCZOS).convert("RGBA")
    if show_mask_check:
        safe = Image.new("L", (W, H), 0)
        ImageDraw.Draw(safe).rounded_rectangle((12, 12, W - 13, H - 13), mf.CORNER - 12, fill=255)
        na = np.array(num.resize((W, H), Image.LANCZOS).getchannel("A"))
        bad = (na > 60) & (np.array(safe) == 0)
        if bad.any():
            ys, xs = np.nonzero(bad)
            print("WARN numerals within 12 px of the screen edge:", bad.sum(), "px, e.g.", list(zip(xs[:5], ys[:5])))
    return bg


DATE_WIN = (187, 354, 223, 380)          # white window (inclusive coords)
DAY_CELL = (16, 24)
DAY_X = 189
DAY_Y = 355


# ------------------------------------------------------------------------------------------------ hands
def sword(size, pivot, length, tail, width, seed=0):
    """Polished sword hand pointing up, pivot at `pivot` (image px)."""
    w, h = size
    S4 = SS
    im = Image.new("RGBA", (w * S4, h * S4), mf.TRANSPARENT)
    px, py = pivot[0] * S4, pivot[1] * S4
    L, T, Wd = length * S4, tail * S4, width * S4
    tip = (px, py - L)
    shoulder = py - L * 0.30
    base_w = Wd * 0.55
    left = [(px, py + T), (px - base_w * 0.55, py + T - 2 * S4), (px - base_w / 2, py),
            (px - Wd / 2, shoulder), tip]
    right = [tip, (px + Wd / 2, shoulder), (px + base_w / 2, py), (px + base_w * 0.55, py + T - 2 * S4), (px, py + T)]
    outline = left + right[1:-1]
    d = ImageDraw.Draw(im)
    # dark outline (drawn larger), then faceted body
    big = Image.new("L", im.size, 0)
    ImageDraw.Draw(big).polygon(outline, fill=255)
    big = big.filter(ImageFilter.MaxFilter(int(1.4 * S4) * 2 + 1))
    im.paste(Image.new("RGBA", im.size, grey(28)), (0, 0), big)
    d.polygon(left + [(px, py + T)], fill=grey(214))
    d.polygon([(px, py + T)] + right, fill=grey(150))
    d.line([(px, py + T - S4), tip], fill=grey(252), width=max(1, int(0.9 * S4)))
    # boss around the pivot
    rr = base_w / 2 + 1.5 * S4
    d.ellipse((px - rr - 1.2 * S4, py - rr - 1.2 * S4, px + rr + 1.2 * S4, py + rr + 1.2 * S4), fill=grey(28))
    d.ellipse((px - rr, py - rr, px + rr, py + rr), fill=grey(196))
    return im.resize(size, Image.LANCZOS)


def second_hand(size=(26, 253), pivot=(13, 204)):
    S4 = SS
    im = Image.new("RGBA", (size[0] * S4, size[1] * S4), mf.TRANSPARENT)
    d = ImageDraw.Draw(im)
    px, py = pivot[0] * S4, pivot[1] * S4
    tip, tail = py - 184 * S4, py + 42 * S4
    d.line([(px, tail), (px, tip)], fill=grey(30), width=int(3.0 * S4))
    d.line([(px, tail), (px, tip)], fill=grey(228), width=int(1.4 * S4))
    # counterweight: small lozenge on the tail
    cw = py + 30 * S4
    lz = [(px, cw - 9 * S4), (px + 4.2 * S4, cw), (px, cw + 9 * S4), (px - 4.2 * S4, cw)]
    d.polygon([(x + (1.2 * S4 if x > px else -1.2 * S4 if x < px else 0), y + (1.2 * S4 if y > cw else -1.2 * S4 if y < cw else 0))
               for x, y in lz], fill=grey(30))
    d.polygon(lz, fill=grey(210))
    d.line([(px, cw - 9 * S4), (px, cw + 9 * S4)], fill=grey(250), width=int(0.8 * S4))
    # centre cap
    for rr, col in ((7.2, 30), (6.0, 205), (3.0, 250), (1.6, 120)):
        d.ellipse((px - rr * S4, py - rr * S4, px + rr * S4, py + rr * S4), fill=grey(col))
    return im.resize(size, Image.LANCZOS)


HANDS = {"Hour": ((36, 178), (18, 135)), "Min": ((36, 218), (18, 173)), "sec": ((26, 253), (13, 204))}


def paste_hand(canvas, hand, pivot, deg):
    R = int(math.hypot(max(pivot[0], hand.width - pivot[0]), max(pivot[1], hand.height - pivot[1]))) + 2
    big = Image.new("RGBA", (2 * R, 2 * R), mf.TRANSPARENT)
    big.alpha_composite(hand, (R - pivot[0], R - pivot[1]))
    big = big.rotate(-deg, resample=Image.BICUBIC, center=(R, R))
    canvas.alpha_composite(big, (CX - R, CY - R))


def mock(tree, hh, mm, ss, overrides=None):
    m = mf.compose(FACE_DIR, tree, overrides)
    hands = {n: Image.open(os.path.join(IMG, n + ".png")).convert("RGBA") for n in HANDS}
    paste_hand(m, hands["Hour"], HANDS["Hour"][1], (hh % 12 + mm / 60 + ss / 3600) * 30)
    paste_hand(m, hands["Min"], HANDS["Min"][1], (mm + ss / 60) * 6)
    paste_hand(m, hands["sec"], HANDS["sec"][1], ss * 6)
    mask = Image.new("L", (W * 2, H * 2), 0)
    ImageDraw.Draw(mask).rounded_rectangle((0, 0, W * 2 - 1, H * 2 - 1), mf.CORNER * 2, fill=255)
    m.putalpha(ImageChops.multiply(m.getchannel("A"), mask.resize((W, H), Image.LANCZOS)))
    return m


def snap_to_buckets(im):
    """The build's FASTOCTREE quantiser keeps only ~16 grey levels (one per 16-wide channel bucket), which turns the
    faint dial texture and the brushed shading into flat blotches.  Error-diffuse the grey background onto exactly
    those levels first, so the build keeps every pixel and the texture survives as fine grain."""
    levels = [4] + [16 * k + 8 for k in range(1, 15)] + [250]
    pal = Image.new("P", (1, 1))
    flat = []
    for v in levels:
        flat += [v, v, v]
    pal.putpalette(flat + [0, 0, 0] * (256 - len(levels)))
    q = im.convert("RGB").quantize(palette=pal, dither=Image.Dither.FLOYDSTEINBERG)
    return q.convert("RGBA")


# ------------------------------------------------------------------------------------------------ main
def main():
    os.makedirs(IMG, exist_ok=True)
    snap_to_buckets(background()).save(os.path.join(IMG, "Background.png"))

    # date digits: black serif on the white window
    cells = mf.digit_cells(mf.font("BodoniModa.ttf", 25 * SS, wght=800, opsz=11), (16, 16, 18, 255), *DAY_CELL,
                           squeeze=0.9)
    for dgt, im in cells.items():
        im.save(os.path.join(IMG, "NUM_%s.png" % dgt))
    mf.blank(FACE_DIR, ["0WEEK%d" % i for i in range(7)] + ["1WEEK%d" % i for i in range(7)] + ["dian"])

    sword(*HANDS["Hour"], length=100, tail=24, width=13).save(os.path.join(IMG, "Hour.png"))
    sword(*HANDS["Min"], length=150, tail=28, width=9.5).save(os.path.join(IMG, "Min.png"))
    second_hand().save(os.path.join(IMG, "sec.png"))

    tree = {"type": "panel", "id": "main", "props": {"bgimage": "images/Background.png", "rect": [0, 0, W, H]},
            "children": [
        mf.imagebox("WEEK", 0, 0, "images/0WEEK0.png", (1, 1)),
        mf.imagebox("DAY_S", DAY_X, DAY_Y, "images/NUM_0.png", DAY_CELL),
        mf.imagebox("DAY_G", DAY_X + DAY_CELL[0], DAY_Y, "images/NUM_6.png", DAY_CELL),
        {"type": "clock", "id": "QCCLOCK_1", "props": {
            "bg": mf.CLEAR, "rect": [0, 0, W, H], "hourImage": "images/Hour.png", "minuteImage": "images/Min.png",
            "secondImage": "images/sec.png", "p11": 0, "hourPivot": [18, 135], "minutePivot": [18, 173],
            "secondPivot": [13, 204]}},
    ]}
    m = mock(tree, 10, 9, 36)
    m.save(os.path.join(FACE_DIR, "mock.png"))
    prev = Image.new("RGBA", (W, H), (0, 0, 0, 255))
    prev.alpha_composite(m)
    prev.resize((250, 306), Image.LANCZOS).save(os.path.join(IMG, "dial_preview.png"))
    mock(tree, 4, 52, 10, {"DAY_S": "images/NUM_2.png", "DAY_G": "images/NUM_8.png"}).save(
        os.path.join(FACE_DIR, "mock_b.png"))
    mf.save_layout(FACE_DIR, "main", tree)
    with open(os.path.join(FACE_DIR, "face.json"), "w", encoding="utf-8") as fh:
        json.dump({"id": "com.example.onyx", "name": "onyx", "version": "qxlsdz.2.0.1", "donor": "bolt05"}, fh, indent=1)
    print("wrote", FACE_DIR)


if __name__ == "__main__":
    main()
