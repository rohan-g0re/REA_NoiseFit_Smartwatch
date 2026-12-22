#!/usr/bin/env python3
"""Static artwork for the com.claude.usage restyle (Pillow).  Not packaged (scripts/app_build.py skips tools/).

    python -I samples/claude_usage/tools/make_art.py

Only glyphs and labels that NEVER change are pre-rendered here; every number, date and message stays a text label in
the watch's own Gilroy font.  Everything is drawn at SS x (8) and box-filtered down to the exact on-screen size
(area coverage = proper antialiasing, no LANCZOS ringing).  One-colour glyphs come out as that ONE colour with alpha =
coverage (no colour fringes, <= 65 alpha levels), so scripts/app_build.py stores them losslessly as stock-style PGF
fmt 6 (8-bit index + premultiplied B,G,R,A palette, LZ4).  Opaque art (dial_base, mic rings) is flattened onto black
and capped at 256 colours.  Why (2026-12-21): the old LANCZOS output had a halo of alpha 1..10 pixels plus colour
noise on every edge, and the PNGs went to the watch as straight-alpha PNG; drawn without straight-alpha blending those
fringe pixels become solid (the 'pixelated' chat bubble).

Writes images/ (next to tools/):
  ui_bubble.png        home: speech-bubble outline (where the C5 mockup had the word 'Chat'; shape from V5 home)
  ui_chev.png          thin '>' chevron (home 'Week 7 days >', chat: truncated message)
  ui_dot_o.png         week: today's orange dot left of 'Sun 01'
  ui_dot_g.png         day: grey separator dot between 'Wed 28' and '39% of week'
  ui_wkmask.png        week: 166x20 tick mask.  Opaque black except 42 transparent 2 px slots (pitch 4 px); laid over
                       a grey track panel and a white/orange fill panel whose width is snapped to whole ticks, so the
                       bar reads as V4's comb of lit/unlit ticks with only panel rects changing at runtime
  ui_week_title.png    week: 'Week' in a serif (Georgia, closest local face to the V4 serif; the watch has no serif)
  spark_o26.png        orange Claude spark (week title), spark_o20.png (chat 'Claude' tag), spark_w30.png white
                       spark (message header)
  dial_base.png        day: 48 dim ticks (G4 starburst dial), 290x290, centre at (145, 145)
  dial_w_NN.png, dial_o_NN.png  NN = 00..23: one lit tick (white / orange) at angle NN * 7.5 deg, cropped to its
                       bbox.  Tick i and i + 24 are the same image (a radial segment is point-symmetric).
  mic_ring.png         chat: G4's smaller starburst ring (24 ticks) with the orange mic outline, 116x116
  mic_ring_on.png      same, ticks orange (shown while the ASK cycle / listening window runs)
and pages/dayDetail/dayDetail.layout.json (the 96 tick imageboxes are generated from the same geometry).
"""
import json
import math
import os

from PIL import Image, ImageDraw, ImageFont

HERE = os.path.dirname(os.path.abspath(__file__))
APP = os.path.dirname(HERE)
IMAGES = os.path.join(APP, "images")
SS = 8

ORANGE = (0xDA, 0x73, 0x53, 255)          # sampled from the mockups (median of the accent pixels)
WHITE = (0xF0, 0xED, 0xE8, 255)           # warm off-white of the mockups' primary text
TICK_W = (0xEC, 0xEC, 0xEA, 255)
TICK_DIM = (0x2c, 0x2c, 0x2c, 255)
GREY_CHEV = (0xA8, 0xA8, 0xA8, 255)
GREY_DOT = (0x60, 0x60, 0x60, 255)
BUBBLE = (0xE6, 0xE6, 0xE6, 255)

# day dial (G4 03_day: 48 ticks, 7.5 deg apart, r 70..143, centre 205,250 on screen)
DIAL_N = 48
DIAL_R1, DIAL_R2 = 70.0, 143.0
DIAL_TW = 3.2
DIAL_SIZE = 290
DIAL_X, DIAL_Y = 205 - DIAL_SIZE // 2, 251 - DIAL_SIZE // 2     # top-left of dial_base on screen

FONT_SERIF = r"C:\Windows\Fonts\georgia.ttf"


def save(im, name, opaque=False):
    """opaque=True: flatten onto black and store RGB (only for art that sits on the black page with nothing under
    it; 3-5x smaller than RGBA for the big dial / ring)."""
    path = os.path.join(IMAGES, name)
    if opaque and im.mode != "RGB":
        bg = Image.new("RGB", im.size, (0, 0, 0))
        bg.paste(im, (0, 0), im)
        im = bg
    im.save(path, "PNG", optimize=True)
    return path


def canvas(w, h):
    return Image.new("RGBA", (w * SS, h * SS), (0, 0, 0, 0))


def down(im, w, h, colour=None):
    """SS-x RGBA drawn in ONE colour -> w x h RGBA: that colour everywhere, alpha = box-filtered coverage."""
    if colour is None:
        colour = next((c for c in im.getdata() if c[3] == 255), (0, 0, 0, 255))
    out = Image.new("RGBA", (w, h), tuple(colour[:3]) + (0,))
    out.putalpha(im.getchannel("A").resize((w, h), Image.BOX).point(alpha16))
    return out


def alpha16(a):
    """docs/watch-display-runtime.md 2.4: stock icons use ~16 alpha steps and no 1..15 fringe (the panel lifts dark
    greys, faint fringe pixels show): quantise to 0, 17, 34 .. 255 and drop everything below 16.
    Coverage >= 80 % snaps to opaque: a solid spine like stock icons (opaque >= 1.5 x semi-transparent)."""
    if a < 16:
        return 0
    if a >= 204:
        return 255
    return min(238, max(17, int(round(a / 17.0)) * 17))


def down_opaque(im, w, h):
    """SS-x RGBA (any colours) -> w x h opaque RGB on black, box-filtered, at most 256 colours."""
    bg = Image.new("RGB", im.size, (0, 0, 0))
    bg.paste(im, (0, 0), im)
    small = bg.resize((w, h), Image.BOX)
    small = Image.eval(small, lambda v: 0 if v < 16 else v)        # no faint dark-grey fringe (panel lifts greys)
    if small.getcolors(256) is None:
        small = small.quantize(colors=256, method=Image.Quantize.MEDIANCUT, dither=Image.Dither.NONE).convert("RGB")
    return small


def seg(d, x1, y1, x2, y2, width, fill, round_caps=True):
    """Thick line with round caps, coordinates already in SS space."""
    d.line([(x1, y1), (x2, y2)], fill=fill, width=int(round(width)))
    if round_caps:
        r = width / 2.0
        d.ellipse([x1 - r, y1 - r, x1 + r, y1 + r], fill=fill)
        d.ellipse([x2 - r, y2 - r, x2 + r, y2 + r], fill=fill)


# ------------------------------------------------------------------ Claude spark (the mockups' logo)
# 12 rounded rays of slightly uneven length around a solid centre, like the Claude mark in the V4/V5 mockups.
RAY_LEN = [1.00, 0.80, 0.92, 0.78, 0.97, 0.84, 1.00, 0.79, 0.90, 0.82, 0.95, 0.80]
RAY_JIT = [0, 3, -2, 2, 0, -3, 1, 2, -1, 3, 0, -2]


def spark(size, colour, ray_w=0.15, centre=0.30):
    S = size * SS
    im = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    c = S / 2.0
    R = S / 2.0 - S * ray_w / 2.0 - SS * 0.3
    for k in range(12):
        a = math.radians(-90 + 30 * k + RAY_JIT[k])
        r = R * RAY_LEN[k]
        seg(d, c, c, c + math.cos(a) * r, c + math.sin(a) * r, S * ray_w, colour)
    rc = S * centre / 2.0
    d.ellipse([c - rc, c - rc, c + rc, c + rc], fill=colour)
    return down(im, size, size, colour)


# ------------------------------------------------------------------ small UI glyphs
def bubble():
    W, H = 34, 30
    im = canvas(W, H)
    d = ImageDraw.Draw(im)
    sw = 3.4 * SS
    # oval body
    x0, y0, x1, y1 = 1.6 * SS, 1.6 * SS, (W - 1.6) * SS, (H - 7.5) * SS
    d.ellipse([x0, y0, x1, y1], outline=BUBBLE, width=int(sw))
    # tail at the lower left: a small wedge whose outline joins the oval
    tail = [(8.0 * SS, (H - 10.5) * SS), (5.2 * SS, (H - 1.8) * SS), (14.5 * SS, (H - 8.2) * SS)]
    # erase the oval stroke where the tail opens, then draw the tail's two outer edges
    d.polygon([(8.8 * SS, (H - 11.5) * SS), (14.0 * SS, (H - 8.6) * SS), (11.0 * SS, (H - 7.0) * SS),
               (7.4 * SS, (H - 8.6) * SS)], fill=(0, 0, 0, 0))
    seg(d, tail[0][0], tail[0][1], tail[1][0], tail[1][1], sw, BUBBLE)
    seg(d, tail[1][0], tail[1][1], tail[2][0], tail[2][1], sw, BUBBLE)
    return down(im, W, H, BUBBLE)


def chevron(w=10, h=17, colour=GREY_CHEV, sw=3.0):
    im = canvas(w, h)
    d = ImageDraw.Draw(im)
    m = sw * SS / 2 + SS * 0.6
    seg(d, m, m, w * SS - m, h * SS / 2.0, sw * SS, colour)
    seg(d, w * SS - m, h * SS / 2.0, m, h * SS - m, sw * SS, colour)
    return down(im, w, h, colour)


def dot(n, colour):
    im = canvas(n, n)
    ImageDraw.Draw(im).ellipse([0, 0, n * SS - 1, n * SS - 1], fill=colour)
    return down(im, n, n, colour)


def week_mask(n=42, pitch=4, slot=2, h=20):
    w = pitch * (n - 1) + slot
    im = Image.new("RGBA", (w, h), (0, 0, 0, 255))
    px = im.load()
    for j in range(n):
        for x in range(pitch * j, pitch * j + slot):
            for y in range(h):
                px[x, y] = (0, 0, 0, 0)
    return im


def week_title():
    f = ImageFont.truetype(FONT_SERIF, 35 * SS)
    text = "Week"
    l, t, r, b = f.getbbox(text)
    W, H = (r - l) // SS + 4, (b - t) // SS + 4
    im = Image.new("RGBA", (W * SS, H * SS), (0, 0, 0, 0))
    ImageDraw.Draw(im).text((2 * SS - l, 2 * SS - t), text, font=f, fill=WHITE)
    return down(im, W, H, WHITE)


# ------------------------------------------------------------------ day dial
def tick_xy(i, r):
    a = math.radians(i * 360.0 / DIAL_N)
    return math.sin(a) * r, -math.cos(a) * r


def dial_base():
    S = DIAL_SIZE * SS
    im = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    c = S / 2.0
    for i in range(DIAL_N):
        x1, y1 = tick_xy(i, DIAL_R1)
        x2, y2 = tick_xy(i, DIAL_R2)
        seg(d, c + x1 * SS, c + y1 * SS, c + x2 * SS, c + y2 * SS, DIAL_TW * SS, TICK_DIM, round_caps=False)
    return down_opaque(im, DIAL_SIZE, DIAL_SIZE)


def dial_tick(i, colour):
    """-> (image cropped to the tick, x, y of its top-left on screen)."""
    S = DIAL_SIZE * SS
    im = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    c = S / 2.0
    x1, y1 = tick_xy(i, DIAL_R1)
    x2, y2 = tick_xy(i, DIAL_R2)
    seg(d, c + x1 * SS, c + y1 * SS, c + x2 * SS, c + y2 * SS, DIAL_TW * SS, colour, round_caps=False)
    small = down(im, DIAL_SIZE, DIAL_SIZE, colour)
    bx = small.getbbox()
    return small.crop(bx), DIAL_X + bx[0], DIAL_Y + bx[1]


# ------------------------------------------------------------------ chat mic ring (G4 04_chat, the smaller one)
def mic_ring(tick_colour, size=116):
    S = size * SS
    im = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    c = S / 2.0
    for k in range(24):
        a = math.radians(k * 15)
        r1, r2 = 27.0, 56.0
        seg(d, c + math.sin(a) * r1 * SS, c - math.cos(a) * r1 * SS, c + math.sin(a) * r2 * SS,
            c - math.cos(a) * r2 * SS, 3.0 * SS, tick_colour)
    # mic outline: capsule 9x15, U holder, stem, base (centre of the ring)
    sw = 3.0 * SS
    cw, ch = 11.0 * SS, 16.0 * SS
    top = c - 13.0 * SS
    d.rounded_rectangle([c - cw / 2, top, c + cw / 2, top + ch], radius=cw / 2, outline=ORANGE, width=int(sw))
    hw = 8.5 * SS
    d.arc([c - hw, top + ch * 0.35, c + hw, top + ch + 4.5 * SS], start=0, end=180, fill=ORANGE, width=int(sw))
    stem_top = top + ch + 4.5 * SS
    seg(d, c, stem_top - SS * 0.5, c, stem_top + 4.0 * SS, sw, ORANGE, round_caps=False)
    seg(d, c - 5.0 * SS, stem_top + 4.0 * SS, c + 5.0 * SS, stem_top + 4.0 * SS, sw, ORANGE)
    return down_opaque(im, size, size)


# ------------------------------------------------------------------ dayDetail layout (generated: 96 tick widgets)
C_BG_NONE = "#00d4d0c8"
FONT = "/system/fonts/defaultFont"
FONT_BOLD = "/system/fonts/Gilroy-Bold.ttf"


def label(i, rect, text, size, color, align="center", font=FONT):
    return {"type": "label", "id": i, "props": {"bg": C_BG_NONE, "color": color, "font": {"size": size, "path": font},
                                                "align": align, "rect": rect, "text": text}}


def button(i, rect, handler):
    return {"type": "button", "id": i, "attrs": {"bindtap": handler},
            "props": {"bg": C_BG_NONE, "color": C_BG_NONE, "font": {"size": 18, "path": FONT}, "align": "center",
                      "rect": rect, "text": "", "p10": 100}}


def image(i, rect, path):
    # no layout 'hidden' flag (prop 5 is [I]): the page's view() sets visible/hide on every widget it owns
    return {"type": "imagebox", "id": i, "props": {"bg": C_BG_NONE, "rect": rect, "image": path}}


def day_layout(ticks):
    kids = [image("dial_base", [DIAL_X, DIAL_Y, DIAL_SIZE, DIAL_SIZE], "images/dial_base.png")]
    for kind in ("w", "o"):
        for i in range(DIAL_N):
            (w, h), x, y = ticks[(kind, i)]
            kids.append(image("tk%s_%d" % (kind, i), [x, y, w, h], "images/dial_%s_%02d.png" % (kind, i % 24)))
    kids += [
        label("lbl_big", [40, 228, 320, 56], "", 54, "#fff0ede8", "center", FONT_BOLD),
        label("lbl_unit", [249, 231, 40, 22], "", 16, "#ffda7353", "left", FONT_BOLD),
        label("lbl_date", [40, 448, 330, 22], "", 16, "#ff606060", "center"),
        label("lbl_empty", [24, 236, 362, 32], "no daily data", 24, "#ff9a9a9a"),
        button("btn_back", [20, 16, 110, 56], "onBackTap"),
        button("btn_back2", [60, 436, 290, 50], "onBackTap"),
    ]
    return {
        "_doc": "Source of pages/dayDetail/dayDetail.pld (com.claude.usage), GENERATED by tools/make_art.py (do not edit "
                "by hand). G4 starburst day: dial_base = 48 dim ticks around (205,251); tkw_i / tko_i = the same tick "
                "lit white / orange (dayDetail.js view() shows/hides each one: ticks 0..k-2 white, k-1 orange, "
                "k = round(48 * share / 100)); lbl_big = the token number (Gilroy-Bold, centred at x 200), lbl_unit = 'M'/'B'/'k' superscript in orange (x set at runtime from the number "
                "width); footer lbl_date 'Wed 28' (centred; the old '% of week' share was dropped). Back: swipe right or the "
                "transparent buttons btn_back (top-left) / btn_back2 (footer), bindtap onBackTap.",
        "type": "page",
        "id": "dayDetail",
        "attrs": {"bindtouch": "onPageTouch"},
        "props": {"bg": "#ff000000", "rect": [0, 0, 410, 502]},
        "children": kids,
    }


def main():
    os.makedirs(IMAGES, exist_ok=True)
    out = []
    out.append(save(bubble(), "ui_bubble.png"))
    out.append(save(chevron(), "ui_chev.png"))
    out.append(save(dot(7, ORANGE), "ui_dot_o.png"))
    out.append(save(dot(4, GREY_DOT), "ui_dot_g.png"))
    out.append(save(week_mask(), "ui_wkmask.png"))
    out.append(save(week_title(), "ui_week_title.png"))
    out.append(save(spark(26, ORANGE, ray_w=0.125, centre=0.30), "spark_o26.png"))
    out.append(save(spark(20, ORANGE, ray_w=0.125, centre=0.22), "spark_o20.png"))
    out.append(save(spark(30, WHITE, ray_w=0.11, centre=0.22), "spark_w30.png"))
    out.append(save(dial_base(), "dial_base.png", opaque=True))
    ticks = {}
    for kind, col in (("w", TICK_W), ("o", ORANGE)):
        for i in range(DIAL_N):
            im, x, y = dial_tick(i, col)
            if i < 24:
                out.append(save(im, "dial_%s_%02d.png" % (kind, i)))
            ticks[(kind, i)] = (im.size, x, y)
    out.append(save(mic_ring(TICK_W), "mic_ring.png", opaque=True))
    out.append(save(mic_ring(ORANGE), "mic_ring_on.png", opaque=True))
    lp = os.path.join(APP, "pages", "dayDetail", "dayDetail.layout.json")
    with open(lp, "w", newline="\n") as f:
        f.write(json.dumps(day_layout(ticks), indent=1) + "\n")
    total = sum(os.path.getsize(p) for p in out)
    print("wrote %d images (%d bytes) + %s" % (len(out), total, lp))


if __name__ == "__main__":
    main()
