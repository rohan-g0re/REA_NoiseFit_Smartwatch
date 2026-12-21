"""Face "slate" (donor bolt05): matte dark-grey square dial, two baton hands, low-contrast black text.

    python -I scripts/faces/slate.py          # -> samples/faces/slate/{face.json,main.json,images/,mock*.png}

Static: background (dial, bevel line, text).  Live: hour and minute hands (QCCLOCK_1).  The bolt05 script also drives
a second hand, the weekday and the day of month; those are kept but drawn as transparent images.
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import make_faces as mf  # noqa: E402

import random  # noqa: E402

from PIL import Image, ImageDraw, ImageFilter  # noqa: E402

SS, W, H = mf.SS, mf.W, mf.H
FACE_DIR = os.path.join(mf.ROOT, "samples", "faces", "slate")
CX, CY = W // 2, H // 2 + 0              # clock rect centre = (205, 251)

GRAPHITE = (44, 44, 47)
GRAPHITE_EDGE = (26, 26, 28)
LUME = (246, 246, 242)
INK = (20, 20, 22)

HOUR_SIZE, HOUR_PIVOT = (36, 178), (18, 135)
MIN_SIZE, MIN_PIVOT = (36, 218), (18, 173)
SEC_SIZE, SEC_PIVOT = (26, 253), (13, 204)


def img(name):
    return os.path.join(FACE_DIR, "images", name + ".png")


# ------------------------------------------------------------------------------------------------ background
def background():
    rnd = random.Random(7)
    bg = Image.new("RGB", (W, H))
    px = bg.load()
    inset = 14
    for y in range(H):
        for x in range(W):
            t = ((x - CX) / 205.0) ** 2 + ((y - CY) / 251.0) ** 2
            v = 75.0 - 17.0 * min(1.0, t) ** 1.15
            v += rnd.uniform(-1.1, 1.1)
            v = int(round(v))
            px[x, y] = (v, v, v + 2)
    # the stepped bezel: a darker ring outside the inner rounded rectangle, a light line on its edge
    big = Image.new("RGBA", (W * SS, H * SS), mf.TRANSPARENT)
    d = ImageDraw.Draw(big)
    r = mf.CORNER - inset
    box = (inset * SS, inset * SS, (W - inset) * SS, (H - inset) * SS)
    ring = Image.new("L", (W * SS, H * SS), 255)
    ImageDraw.Draw(ring).rounded_rectangle(box, r * SS, fill=0)
    d.bitmap((0, 0), ring, fill=(0, 0, 0, 70))
    # a soft shadow just inside the step (top-left a touch stronger: light from the top)
    shade = Image.new("RGBA", (W * SS, H * SS), mf.TRANSPARENT)
    ImageDraw.Draw(shade).rounded_rectangle(box, r * SS, outline=(0, 0, 0, 60), width=5 * SS)
    shade = shade.filter(ImageFilter.GaussianBlur(3 * SS))
    shade.putalpha(Image.composite(shade.getchannel("A"), Image.new("L", shade.size, 0), ring.point(lambda a: 255 - a)))
    big.alpha_composite(shade)
    d = ImageDraw.Draw(big)
    d.rounded_rectangle(box, r * SS, outline=(118, 118, 121, 255), width=int(1.6 * SS))
    o = 3                                                   # a second, fainter step line further out
    d.rounded_rectangle(((inset - o) * SS, (inset - o) * SS, (W - inset + o) * SS, (H - inset + o) * SS),
                        (r + o) * SS, outline=(90, 90, 93, 160), width=SS)
    bg = bg.convert("RGBA")
    bg.alpha_composite(big.resize((W, H), Image.LANCZOS))

    # ---- text
    def text(txt, fname, cap_h, width=None, tracking=0, stroke=0, **axes):
        f = mf.font(fname, 200 * SS // 4, **axes)
        t = mf.text_image(txt, f, INK + (255,), stroke=stroke, tracking=tracking)
        ref = mf.text_image("H", f, INK + (255,), stroke=stroke)
        scale = cap_h / ref.height
        w = round(width if width else t.width * scale)
        return t.resize((w, round(t.height * scale)), Image.LANCZOS)

    rado = text("MODERN", "AlfaSlabOne-Regular.ttf", 23, width=106, tracking=6)
    bg.alpha_composite(rado, (CX - rado.width // 2, 346))
    auto = text("AUTOMATIC", "Michroma.ttf", 9, width=106, tracking=2, stroke=5)
    bg.alpha_composite(auto, (CX - auto.width // 2, 375))
    swiss = text("SWISS", "Inter.ttf", 6.2, tracking=8, wght=700, opsz=14)
    made = text("MADE", "Inter.ttf", 6.2, tracking=8, wght=700, opsz=14)
    gap = 14
    sx = CX - (swiss.width + gap + made.width) // 2
    bg.alpha_composite(swiss, (sx, 466))
    bg.alpha_composite(made, (sx + swiss.width + gap, 466))
    return bg


# ------------------------------------------------------------------------------------------------ hands
def hand(size, pivot, length, half_w, tip_len, lume, cap=None, tail=10):
    """Hand image pointing up.  lume = [(d0, d1, tip?)]: white sections between distances d0..d1 from the pivot;
    their ends are chevron cuts (point toward the tip); tip=True means the section runs to the pointed tip."""
    w, h = size
    ax, py = pivot[0] * SS, pivot[1] * SS
    hw, tl = half_w * SS, tip_len * SS
    top = py - length * SS

    def y(d):
        return py - d * SS

    sil = [(ax - hw, py + tail * SS), (ax - hw, top + tl), (ax, top), (ax + hw, top + tl), (ax + hw, py + tail * SS)]
    im = Image.new("RGBA", (w * SS, h * SS), mf.TRANSPARENT)
    # faint dark halo so the hand lifts off the dial (symmetric: the image rotates)
    halo = Image.new("RGBA", im.size, mf.TRANSPARENT)
    ImageDraw.Draw(halo).polygon(sil, fill=(0, 0, 0, 90))
    if cap:
        ImageDraw.Draw(halo).ellipse((ax - cap * SS, py - cap * SS, ax + cap * SS, py + cap * SS), fill=(0, 0, 0, 90))
    halo = halo.filter(ImageFilter.GaussianBlur(2.2 * SS))
    im.alpha_composite(halo)
    d = ImageDraw.Draw(im)
    d.polygon(sil, fill=GRAPHITE_EDGE + (255,))
    e = 0.9 * SS                                             # graphite body inset from the dark edge
    body = [(ax - hw + e, py + tail * SS - e), (ax - hw + e, top + tl + e * 0.4), (ax, top + e * 2.2),
            (ax + hw - e, top + tl + e * 0.4), (ax + hw - e, py + tail * SS - e)]
    d.polygon(body, fill=GRAPHITE + (255,))
    # a very faint centre ridge on the graphite (faceted look)
    d.line([(ax, py + tail * SS - 2 * e), (ax, top + 3 * e)], fill=(56, 56, 59, 255), width=max(1, SS // 2))

    ch = hw * 0.55                                          # chevron depth
    for d0, d1, tip in lume:
        e2 = 1.0 * SS                                       # lume inset: leaves a hair-thin dark outline
        x0, x1 = ax - hw + e2, ax + hw - e2
        lo = y(d0)
        if tip:
            poly = [(x0, lo), (x0, top + tl + e2 * 0.5), (ax, top + e2 * 2.4), (x1, top + tl + e2 * 0.5), (x1, lo),
                    (ax, lo - ch)]
        else:
            hi = y(d1)
            poly = [(x0, lo), (x0, hi), (ax, hi - ch), (x1, hi), (x1, lo), (ax, lo - ch)]
        d.polygon(poly, fill=LUME + (255,))
    if cap:
        r = cap * SS
        d.ellipse((ax - r, py - r, ax + r, py + r), fill=GRAPHITE_EDGE + (255,))
        r2 = r - 1.0 * SS
        d.ellipse((ax - r2, py - r2, ax + r2, py + r2), fill=(52, 52, 55, 255))
        r3 = r2 * 0.42
        d.ellipse((ax - r3, py - r3, ax + r3, py + r3), fill=(40, 40, 43, 255))
    return im.resize(size, Image.LANCZOS)


def make_hands():
    # hour: graphite pointed outer half, white lume in the inner half (as on the reference)
    hour = hand(HOUR_SIZE, HOUR_PIVOT, length=126, half_w=8.2, tip_len=14, lume=[(18, 68, False)])
    # minute: short graphite base, then two white lume pieces split by a thin chevron gap, white pointed tip
    minute = hand(MIN_SIZE, MIN_PIVOT, length=166, half_w=8.2, tip_len=14,
                  lume=[(20, 95, False), (100, 166, True)], cap=11.5)
    hour.save(img("Hour"))
    minute.save(img("Min"))
    Image.new("RGBA", SEC_SIZE, mf.TRANSPARENT).save(img("sec"))
    return hour, minute


def place(hand_im, pivot, angle):
    layer = Image.new("RGBA", (W, H), mf.TRANSPARENT)
    layer.alpha_composite(hand_im, (CX - pivot[0], CY - pivot[1]))
    return layer.rotate(-angle, resample=Image.BICUBIC, center=(CX, CY))


def mock(tree, hour, minute, hh, mm):
    base = mf.compose(FACE_DIR, tree)
    mask = base.getchannel("A")
    a_m = mm * 6.0
    a_h = (hh % 12 + mm / 60.0) * 30.0
    base.alpha_composite(place(hour, HOUR_PIVOT, a_h))
    base.alpha_composite(place(minute, MIN_PIVOT, a_m))
    base.putalpha(mask)
    return base


def main():
    os.makedirs(os.path.join(FACE_DIR, "images"), exist_ok=True)
    background().convert("RGB").save(img("Background"))
    hour, minute = make_hands()
    mf.blank(FACE_DIR, ["0WEEK%d" % i for i in range(7)] + ["NUM_%d" % i for i in range(10)])

    tree = {"type": "panel", "id": "main", "props": {"bgimage": "images/Background.png", "rect": [0, 0, W, H]},
            "children": [
        mf.imagebox("WEEK", 0, 0, "images/0WEEK0.png", (1, 1)),
        mf.imagebox("DAY_S", 1, 0, "images/NUM_0.png", (1, 1)),
        mf.imagebox("DAY_G", 2, 0, "images/NUM_0.png", (1, 1)),
        {"type": "clock", "id": "QCCLOCK_1", "props": {
            "bg": mf.CLEAR, "rect": [0, 0, W, H], "hourImage": "images/Hour.png", "minuteImage": "images/Min.png",
            "secondImage": "images/sec.png", "p11": 0, "hourPivot": list(HOUR_PIVOT), "minutePivot": list(MIN_PIVOT),
            "secondPivot": list(SEC_PIVOT)}},
    ]}

    m = mock(tree, hour, minute, 10, 9)
    m.save(os.path.join(FACE_DIR, "mock.png"))
    mock(tree, hour, minute, 6, 30).save(os.path.join(FACE_DIR, "mock_b.png"))
    mock(tree, hour, minute, 2, 45).save(os.path.join(FACE_DIR, "mock_c.png"))
    mock(tree, hour, minute, 7, 32).save(os.path.join(FACE_DIR, "mock_d.png"))
    prev = Image.new("RGBA", (W, H), (0, 0, 0, 255))
    prev.alpha_composite(m)
    prev.convert("RGB").resize((250, 306), Image.LANCZOS).save(img("dial_preview"))
    mf.save_layout(FACE_DIR, "main", tree)
    with open(os.path.join(FACE_DIR, "face.json"), "w", encoding="utf-8") as fh:
        import json
        json.dump({"id": "com.example.slate", "name": "slate", "version": "qxlsdz.2.0.1", "donor": "bolt05"}, fh,
                  indent=1)
    print("wrote", FACE_DIR)


if __name__ == "__main__":
    main()
