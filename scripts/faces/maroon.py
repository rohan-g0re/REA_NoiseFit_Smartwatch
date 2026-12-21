"""Face "maroon" (donor bolt01): flat burgundy, pale-pink technical linework.

Hour in a thin ring sitting on a curved ruler scale, minutes in a white pill with a crescent swoosh, day of month at
the end of a leader line, full weekday name rotated along the right edge, a slanted-segment BATTERY gauge along the
top edge / top-right corner and a STEPS gauge around the bottom-left corner.  Calories, distance, seconds and AM/PM
are kept (the bolt01 script writes them) but invisible.

    python -I scripts/faces/maroon.py      # -> samples/faces/maroon/{face.json,main.json,images/,mock*.png}
"""
import math
import os
import shutil
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import make_faces as mf  # noqa: E402
from PIL import Image, ImageDraw, ImageFont  # noqa: E402

SS, W, H, CORNER = mf.SS, mf.W, mf.H, mf.CORNER
T = mf.TRANSPARENT
FACE_DIR = os.path.join(mf.ROOT, "samples", "faces", "maroon")
IMG = os.path.join(FACE_DIR, "images")

MAROON = (142, 45, 71)
PINK = (227, 181, 176)
WHITE = (250, 244, 243)
EMPTY = (178, 92, 114)            # outline of an empty gauge segment
FAINT = (170, 82, 105)            # faint static linework
BC_LIGHT, BC_REG = "BarlowCondensed-Light.ttf", "BarlowCondensed-Regular.ttf"


def img(n):
    return os.path.join(IMG, n + ".png")


def rgba(c, a=255):
    return tuple(c) + (a,)


class Track:
    """mf.rr_path at a given inset, plus landmark t values."""

    def __init__(self, inset):
        r = CORNER - inset
        self.inset, self.r = inset, r
        self.total, self.f = mf.rr_path(inset, inset, W - inset, H - inset, r)
        self.arc = math.pi / 2 * r
        self.top = (W - 2 * inset) - 2 * r
        self.side = (H - 2 * inset) - 2 * r
        a, tp, sd = self.arc, self.top, self.side
        self.lm = {"a_tl": 0, "top": a, "a_tr": a + tp, "right": 2 * a + tp, "a_br": 2 * a + tp + sd,
                   "bottom": 3 * a + tp + sd, "a_bl": 3 * a + 2 * tp + sd, "left": 4 * a + 2 * tp + sd}
        self.len = {"a_tl": a, "top": tp, "a_tr": a, "right": sd, "a_br": a, "bottom": tp, "a_bl": a, "left": sd}

    def t(self, name, frac=0.0):
        return self.lm[name] + self.len[name] * frac

    def pt(self, t, depth=0.0):
        x, y, nx, ny = self.f(t)
        return x + nx * depth, y + ny * depth


# ------------------------------------------------------------------------------------------------ geometry
G_INSET, G_DEPTH = 15, 21                     # gauges: outer edge inset, radial depth
gt = Track(G_INSET)
BAT_A, BAT_B = gt.t("top", 0.30), gt.t("right", 0.06)          # clockwise
STEP_A, STEP_B = gt.t("left", 0.62), gt.t("bottom", 0.58)      # counter-clockwise (A > B)

RING_C, RING_R = (222, 250), 66                                # hour ring
HOUR_CELL = (38, 82)
HX, HY = RING_C[0] - HOUR_CELL[0], RING_C[1] - HOUR_CELL[1] // 2

SCALE_C, SCALE_R = (450, 640), None                            # ruler arc centre (off-screen, lower right)
SCALE_R = math.hypot(RING_C[0] - SCALE_C[0], RING_C[1] - SCALE_C[1])
SCALE_TH0 = math.degrees(math.atan2(RING_C[1] - SCALE_C[1], RING_C[0] - SCALE_C[0]))

PILL = (266, 318, 86, 50)                                      # minutes pill x, y, w, h
MIN_CELL = (21, 38)
MX = PILL[0] + PILL[2] // 2 - MIN_CELL[0]
MY = PILL[1] + (PILL[3] - MIN_CELL[1]) // 2

DAY_CELL = (21, 40)
DAY_X, DAY_Y = 62, 140

WEEK_CELL = (26, 150)
WEEK_X, WEEK_Y = W - 16 - WEEK_CELL[0], 236

BAT_LABEL = (300, 140, 94, 30)                                 # x, y, w, h (right aligned)
STEP_LABEL = (gt.pt(STEP_B)[0] + 10, H - 17 - 29, 104, 30)    # left aligned, after the bar's end
HIDDEN = "#00000000"
LABEL_COL = "#ff%02x%02x%02x" % PINK
LABEL_FONT = "/system/fonts/Gilroy-Medium.ttf"


# ------------------------------------------------------------------------------------------------ drawing
def text_along(d, track, t0, txt, fnt, fill, direction=1, up=-1, tracking=0.0):
    """Draw txt (font at SS x size) along track starting at t0 (track inset is the text centre line).
    direction +1 = clockwise, -1 = counter-clockwise; up -1 = letter tops point outward, +1 inward."""
    t = t0
    for ch in txt:
        w = fnt.getlength(ch) / SS
        tm = t + direction * w / 2
        x, y, nx, ny = track.f(tm)
        tx, ty = ny * direction, -nx * direction          # tangent in travel direction (clockwise = (ny, -nx))
        ang = math.degrees(math.atan2(ty, tx))
        asc, desc = fnt.getmetrics()
        im = Image.new("RGBA", (int(fnt.getlength(ch)) + 8 * SS, asc + desc + 8 * SS), T)
        ImageDraw.Draw(im).text((im.width // 2, im.height // 2), ch, font=fnt, fill=fill, anchor="mm")
        # rotating by -ang maps the glyph's +x to the tangent and its "up" to the left of the travel direction
        assert (ty * nx - tx * ny) * up > 0, "direction/up combination would draw upside-down glyphs"
        g = im.rotate(-ang, resample=Image.BICUBIC, expand=True)
        d._image.alpha_composite(g, (int(x * SS - g.width / 2), int(y * SS - g.height / 2)))
        t += direction * (w + tracking)


def seg_polys(track, ta, tb, n, depth, slant, gap):
    """n slanted segments between track t values ta -> tb (either direction)."""
    pitch = (tb - ta) / n
    out = []
    for i in range(n):
        s0 = ta + i * pitch
        s1 = s0 + pitch - math.copysign(gap, pitch)
        outer = [track.pt(s0 + (s1 - s0) * k / 6) for k in range(7)]
        sl = math.copysign(slant, pitch)
        inner = [track.pt(s0 + sl + (s1 - s0) * k / 6, depth) for k in range(7)]
        out.append(outer + inner[::-1])
    return out


def draw_gauge(polys, lit):
    im = Image.new("RGBA", (W * SS, H * SS), T)
    d = ImageDraw.Draw(im)
    for i, p in enumerate(polys):
        pts = [(x * SS, y * SS) for x, y in p]
        if i < lit:
            d.polygon(pts, fill=rgba(PINK))
        else:
            d.polygon(pts, outline=rgba(EMPTY), width=int(1.6 * SS))
    return im.resize((W, H), Image.LANCZOS)


def line(d, p, q, col, w):
    d.line([(p[0] * SS, p[1] * SS), (q[0] * SS, q[1] * SS)], fill=rgba(col), width=int(w * SS))


def circle(d, c, r, **kw):
    d.ellipse(((c[0] - r) * SS, (c[1] - r) * SS, (c[0] + r) * SS, (c[1] + r) * SS), **kw)


def small_text(txt, fnt, col, tracking=0):
    t = mf.text_image(txt, fnt, rgba(col), tracking=tracking * SS)
    return t.resize((max(1, round(t.width / SS)), max(1, round(t.height / SS))), Image.LANCZOS)


# ------------------------------------------------------------------------------------------------ build
def make():
    if os.path.isdir(IMG):
        shutil.rmtree(IMG)
    os.makedirs(IMG)

    # ---- digits
    hour = mf.digit_cells(mf.font(BC_LIGHT, 118 * SS), rgba(PINK), *HOUR_CELL)
    minute = mf.digit_cells(mf.font("BarlowCondensed-SemiBold.ttf", 45 * SS), rgba(MAROON), *MIN_CELL)
    small = mf.digit_cells(mf.font(BC_LIGHT, 52 * SS), rgba(PINK), *DAY_CELL)
    for dgt in "0123456789":
        hour[dgt].save(img("HOUR_" + dgt))
        cell = Image.new("RGBA", MIN_CELL, rgba(WHITE))          # pill colour baked in: exact anti-aliasing
        cell.alpha_composite(minute[dgt])
        cell.save(img("MINUTE_" + dgt))
        small[dgt].save(img("SMALL_" + dgt))

    # ---- weekday: full name, caps, rotated to read bottom -> top along the right edge
    wf = mf.font(BC_REG, 25 * SS)
    for i, name in enumerate(["SUNDAY", "MONDAY", "TUESDAY", "WEDNESDAY", "THURSDAY", "FRIDAY", "SATURDAY"]):
        t = small_text(name, wf, PINK, tracking=2.2).rotate(90, expand=True)
        cap = small_text("H", wf, PINK).height
        cell = Image.new("RGBA", WEEK_CELL, T)
        assert t.height <= WEEK_CELL[1], (name, t.size)
        cell.alpha_composite(t, ((WEEK_CELL[0] - cap) // 2, WEEK_CELL[1] - t.height))
        cell.save(img("0WEEK_%d" % i))

    # ---- gauges
    boxes = {}
    specs = {"BAT": seg_polys(gt, BAT_A, BAT_B, 10, G_DEPTH, 5, 7.5),
             "STEP": seg_polys(gt, STEP_A, STEP_B, 10, G_DEPTH, 5, 7.5)}
    for name, polys in specs.items():
        full = draw_gauge(polys, 10)
        bx = full.getbbox()
        bx = (max(0, bx[0] - 1), max(0, bx[1] - 1), min(W, bx[2] + 1), min(H, bx[3] + 1))
        boxes[name] = bx
        for lvl in range(11):
            draw_gauge(polys, lvl).crop(bx).save(img("%s_%d" % (name, lvl)))

    # ---- background
    bg = Image.new("RGBA", (W * SS, H * SS), rgba(MAROON))
    d = ImageDraw.Draw(bg)

    # ruler scale: ticks along a big arc centred off-screen lower right, passing through the hour ring
    sc, sr = SCALE_C, SCALE_R
    step = 2.0
    for k in range(-30, 30):
        th = math.radians(SCALE_TH0 + k * step)
        major = k % 3 == 0
        ln = 34 if major else 17
        c = (sc[0] + sr * math.cos(th), sc[1] + sr * math.sin(th))
        if math.hypot(c[0] - RING_C[0], c[1] - RING_C[1]) < RING_R + 12:
            continue
        if not (70 < c[0] < W - 64 and 120 < c[1] < 440):
            continue
        bl = BAT_LABEL
        if bl[0] - 10 < c[0] < bl[0] + bl[2] + 10 and bl[1] - 14 < c[1] < bl[1] + bl[3] + 14:
            continue
        u = (math.cos(th), math.sin(th))
        off = 0 if major else -8
        p = (c[0] + u[0] * (off - ln / 2), c[1] + u[1] * (off - ln / 2))
        q = (c[0] + u[0] * (off + ln / 2), c[1] + u[1] * (off + ln / 2))
        line(d, p, q, WHITE if major else PINK, 3.2 if major else 2.4)
    # thin guide arc of the scale
    pts = []
    for k in range(0, 241):
        th = math.radians(SCALE_TH0 - 36 + k * 0.3)
        c = (sc[0] + (sr + 26) * math.cos(th), sc[1] + (sr + 26) * math.sin(th))
        if math.hypot(c[0] - RING_C[0], c[1] - RING_C[1]) > RING_R + 6 and 74 < c[0] < W - 70 and 150 < c[1] < 420:
            pts.append(c)
        else:
            if len(pts) > 1:
                d.line([(x * SS, y * SS) for x, y in pts], fill=rgba(FAINT), width=int(1.4 * SS))
            pts = []
    if len(pts) > 1:
        d.line([(x * SS, y * SS) for x, y in pts], fill=rgba(FAINT), width=int(1.4 * SS))

    # hour ring
    circle(d, RING_C, RING_R, outline=rgba(PINK), width=int(2.2 * SS))
    # leader line from the ring up-left to the day number
    ang = math.atan2((DAY_Y + DAY_CELL[1] / 2) - RING_C[1], (DAY_X + 2 * DAY_CELL[0] + 14) - RING_C[0])
    p0 = (RING_C[0] + (RING_R + 2) * math.cos(ang), RING_C[1] + (RING_R + 2) * math.sin(ang))
    p1 = (DAY_X + 2 * DAY_CELL[0] + 12, DAY_Y + DAY_CELL[1] * 0.62)
    line(d, p0, p1, PINK, 1.6)
    circle(d, p0, 3.2, fill=rgba(PINK))

    # inner guide line following the screen edge: top-left corner down the left side, short tick at its start
    it = Track(52)
    ta, tb = it.t("top", 0.08), it.t("left", 0.70)
    pts = []
    t = ta
    while t > tb - it.total:
        pts.append(it.pt(t % it.total))
        t -= 2
    d.line([(x * SS, y * SS) for x, y in pts], fill=rgba(PINK), width=int(1.5 * SS))
    x, y = it.pt(ta)
    line(d, (x, y - 9), (x, y + 9), PINK, 1.8)
    x, y = it.pt(tb)
    line(d, (x - 8, y), (x + 8, y), PINK, 1.8)

    # minutes pill + crescent swoosh
    px, py, pw, ph = PILL
    pc = (px + pw / 2, py + ph / 2)
    cr = ph / 2 + 12
    moon = Image.new("L", (W * SS, H * SS), 0)
    md = ImageDraw.Draw(moon)
    circle(md, (pc[0] - pw / 2 + ph / 2, pc[1] + 3), cr, fill=255)
    circle(md, (pc[0] - pw / 2 + ph / 2 + 5, pc[1] - 3), cr - 1, fill=0)
    bg.paste(rgba(PINK), (0, 0), moon)
    d = ImageDraw.Draw(bg)
    d.rounded_rectangle((px * SS - 3 * SS, py * SS - 3 * SS, (px + pw + 3) * SS, (py + ph + 3) * SS),
                        radius=(ph / 2 + 3) * SS, fill=rgba(MAROON))
    d.rounded_rectangle((px * SS, py * SS, (px + pw) * SS, (py + ph) * SS), radius=ph / 2 * SS, fill=rgba(WHITE))

    # three dots (right of the scale's top)
    for i, (dx, dy, r) in enumerate(((0, 0, 3.6), (9, -6, 3.0), (9, 6, 3.0))):
        circle(d, (352 + dx, 214 + dy), r, fill=rgba(PINK))

    # captions along the gauges
    cap_f = mf.font(BC_REG, 19 * SS)
    ct = Track(G_INSET + G_DEPTH + 13)
    text_along(d, ct, ct.t("a_tr", 0.30), "BATTERY", cap_f, rgba(PINK), direction=1, up=-1, tracking=2.4)
    text_along(d, ct, ct.t("a_bl", 0.06), "STEPS", cap_f, rgba(PINK), direction=-1, up=1, tracking=2.4)

    bg = bg.resize((W, H), Image.LANCZOS)
    bg.save(img("Background"))
    mf.blank(FACE_DIR, ["SECOND_%d" % i for i in range(10)] + ["CALO_%d" % i for i in range(11)] + ["AM", "PM"])

    # ---- layout
    def gauge_box(name, lvl):
        bx = boxes[name]
        return mf.imagebox(name, bx[0], bx[1], "images/%s_%d.png" % (name, lvl), (bx[2] - bx[0], bx[3] - bx[1]))

    sbx = boxes["STEP"]
    tree = {"type": "panel", "id": "main", "props": {"bgimage": "images/Background.png", "rect": [0, 0, W, H]},
            "children": [
        mf.imagebox("H_S", HX, HY, "images/HOUR_1.png", HOUR_CELL),
        mf.imagebox("H_G", HX + HOUR_CELL[0], HY, "images/HOUR_2.png", HOUR_CELL),
        mf.imagebox("M_S", MX, MY, "images/MINUTE_0.png", MIN_CELL),
        mf.imagebox("M_G", MX + MIN_CELL[0], MY, "images/MINUTE_0.png", MIN_CELL),
        mf.imagebox("S_S", 0, 0, "images/SECOND_0.png", (1, 1)),
        mf.imagebox("S_G", 1, 0, "images/SECOND_0.png", (1, 1)),
        mf.imagebox("DAY_S", DAY_X, DAY_Y, "images/SMALL_3.png", DAY_CELL),
        mf.imagebox("DAY_G", DAY_X + DAY_CELL[0], DAY_Y, "images/SMALL_0.png", DAY_CELL),
        gauge_box("STEP", 7),
        mf.imagebox("CALO", 2, 0, "images/CALO_0.png", (1, 1)),
        mf.imagebox("WEEK", WEEK_X, WEEK_Y, "images/0WEEK_0.png", WEEK_CELL),
        gauge_box("BAT", 8),
        mf.label("BATTERY", BAT_LABEL, "76%", 22, LABEL_COL, 66, LABEL_FONT),
        mf.label("STEPS", tuple(int(v) for v in STEP_LABEL), "5520", 22, LABEL_COL, 65, LABEL_FONT),
        mf.label("CALOR", (4, 2, 2, 2), "", 16, HIDDEN),
        mf.label("DISTAN", (6, 2, 2, 2), "", 16, HIDDEN),
        mf.button("BUT_STRPS", (sbx[0], sbx[1], sbx[2] - sbx[0], min(sbx[3], H - 2) - sbx[1])),
        mf.button("BUT_CALO", (8, 2, 2, 2)),
        mf.button("BUT_DISTAN", (10, 2, 2, 2)),
        mf.imagebox("APM", 3, 0, "images/AM.png", (1, 1)),
    ]}
    mf.finish(FACE_DIR, tree, {"id": "com.example.maroon", "name": "maroon", "version": "qxlsdz.2.0.1",
                               "donor": "bolt01"})
    return tree


# ------------------------------------------------------------------------------------------------ mocks
def mock(tree, out, overrides=None, bat="76%", steps="5520"):
    m = mf.compose(FACE_DIR, tree, overrides)
    d = ImageDraw.Draw(m)
    f = mf.font("Inter.ttf", 21, wght=500)
    for c in tree["children"]:
        if c["type"] != "label" or c["props"]["color"] == HIDDEN:
            continue
        x, y, w, h = c["props"]["rect"]
        txt = {"BATTERY": bat, "STEPS": steps}.get(c["id"], "")
        tw = f.getlength(txt)
        tx = {65: x, 66: x + w - tw, 68: x + (w - tw) / 2}[c["props"]["align"]]
        d.text((tx, y + h / 2), txt, font=f, fill=rgba(PINK), anchor="lm")
    m.save(os.path.join(FACE_DIR, out))


if __name__ == "__main__":
    tr = make()
    mock(tr, "mock.png")
    mock(tr, "mock_b.png", {"BAT": "images/BAT_0.png", "STEP": "images/STEP_10.png", "H_S": "images/HOUR_0.png",
                            "H_G": "images/HOUR_8.png", "M_S": "images/MINUTE_0.png", "M_G": "images/MINUTE_8.png",
                            "WEEK": "images/0WEEK_3.png", "DAY_S": "images/SMALL_0.png", "DAY_G": "images/SMALL_8.png"},
         bat="0%", steps="999999")
    mock(tr, "mock_c.png", {"BAT": "images/BAT_10.png", "STEP": "images/STEP_0.png", "H_S": "images/HOUR_1.png",
                            "H_G": "images/HOUR_1.png", "M_S": "images/MINUTE_1.png", "M_G": "images/MINUTE_1.png",
                            "WEEK": "images/0WEEK_6.png", "DAY_S": "images/SMALL_1.png", "DAY_G": "images/SMALL_1.png"},
         bat="100%", steps="--")
    mock(tr, "mock_d.png", {"BAT": "images/BAT_5.png", "STEP": "images/STEP_5.png", "H_S": "images/HOUR_0.png",
                            "H_G": "images/HOUR_0.png", "M_S": "images/MINUTE_5.png", "M_G": "images/MINUTE_9.png",
                            "WEEK": "images/0WEEK_4.png", "DAY_S": "images/SMALL_2.png", "DAY_G": "images/SMALL_7.png"},
         bat="50%", steps="12345")
