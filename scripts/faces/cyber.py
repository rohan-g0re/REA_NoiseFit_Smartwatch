"""Face "cyber" (donor bolt04): flat colour screen, full weekday name, big Audiowide "09:41" (slashed zero),
date "06.12.26".  Three colour variants (VARIANTS): cyber (yellow/black/olive), cyber_black, cyber_red.

    python -I scripts/faces/cyber.py [variant...]   -> samples/faces/<variant>/{images/,main.json,face.json,mock.png}

Live: WEEK (full weekday names), TIME_H_S/G + TIME_M_S/G, DAY_S/G + MONTH (".MM.YY", year = next occurrence of
that month counted from 2026-12-06).  Static (Background.png): fill and colon.
Everything else bolt04 drives is kept as invisible 1x1 widgets (same pattern as make_copper).
"""
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import make_faces as mf  # noqa: E402
from PIL import Image, ImageDraw  # noqa: E402

SS, W, H = mf.SS, mf.W, mf.H
YELLOW = (250, 248, 80)
INK = (12, 12, 10)
OLIVE = (176, 170, 46)
TECH = "Audiowide.ttf"
WEEKDAYS = ["Sunday", "Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday"]
TODAY = (2026, 12, 6)


def render(txt, fnt, fill, stroke=0, tracking=0):
    """Text drawn at a fixed origin on a generous canvas (SS scale) so that baselines line up between strings."""
    asc, desc = fnt.getmetrics()
    pad = 16 * SS
    wid = int(sum(fnt.getlength(c) for c in txt) + tracking * max(0, len(txt) - 1)) + 2 * pad
    im = Image.new("RGBA", (wid, asc + desc + 2 * pad), mf.TRANSPARENT)
    d = ImageDraw.Draw(im)
    x = pad
    for c in txt:
        d.text((x, pad), c, font=fnt, fill=fill, stroke_width=stroke, stroke_fill=fill)
        x += fnt.getlength(c) + tracking
    return im


def vspan(images):
    """Shared (top, bottom) over a list of big images, snapped outwards to SS multiples."""
    top = min(im.getbbox()[1] for im in images)
    bot = max(im.getbbox()[3] for im in images)
    return top // SS * SS, -(-bot // SS) * SS


def shrink(im, box):
    """Crop a big image to box (SS-aligned) and downsample by SS."""
    x0, y0, x1, y1 = box
    x0, x1 = x0 // SS * SS, -(-x1 // SS) * SS
    g = im.crop((x0, y0, x1, y1))
    return g.resize((g.width // SS, g.height // SS), Image.LANCZOS)


def cells(texts, fnt, fill, stroke=0, tracking=0, align="c", pad_x=2, frame=None, squeeze=1.0):
    """{text: small RGBA image}, all of one size, shared baseline; aligned c(entre) or l(eft) in the cell.
    frame = extra strings that only contribute to the vertical span; squeeze < 1 narrows the glyphs."""
    big = {t: render(t, fnt, fill, stroke, tracking) for t in texts}
    extra = [render(t, fnt, fill, stroke, tracking) for t in (frame or [])]
    top, bot = vspan(list(big.values()) + extra)
    small = {}
    for t, im in big.items():
        b = im.getbbox()
        if squeeze != 1.0:
            g = im.crop((b[0], top, b[2], bot))
            small[t] = g.resize((max(1, round(g.width * squeeze / SS)), (bot - top) // SS), Image.LANCZOS)
        else:
            small[t] = shrink(im, (b[0], top, b[2], bot))
    cw = max(im.width for im in small.values()) + 2 * pad_x
    ch = (bot - top) // SS
    out = {}
    for t, im in small.items():
        cell = Image.new("RGBA", (cw, ch), mf.TRANSPARENT)
        x = (cw - im.width) // 2 if align == "c" else pad_x
        cell.alpha_composite(im, (x, 0))
        out[t] = cell
    return out


def make_cyber(name="cyber", bg_col=YELLOW, ink=INK, dim=OLIVE, style=None):
    """One colour variant: bg_col = screen fill, ink = time + colon, dim = weekday + date."""
    YELLOW, INK, OLIVE = bg_col, ink, dim                           # noqa: N806  (shadow the module defaults)
    st = dict(STYLE)
    st.update(style or {})
    weekdays = [w.upper() for w in WEEKDAYS] if st["caps"] else WEEKDAYS
    face_dir = os.path.join(mf.ROOT, "samples", "faces", name)
    os.makedirs(os.path.join(face_dir, "images"), exist_ok=True)
    img = lambda n: os.path.join(face_dir, "images", n + ".png")    # noqa: E731
    made = set()

    def save(im, name):
        im.save(img(name))
        made.add(name)

    # ---- time: Audiowide, thickened with a stroke
    tfont = mf.font(st.get("time_font") or st["font"], st["time"] * SS)   # time_font: optional, digits only
    tdig = cells(list("0123456789"), tfont, INK + (255,), stroke=int(st["time_stroke"] * SS), pad_x=2,
                 squeeze=st["time_squeeze"])
    TIME_CELL = tdig["0"].size
    for d in "0123456789":
        save(tdig[d], "TIME_" + d)
        save(tdig[d], "M_" + d)
    COLON_W = 26
    TX = (W - (4 * TIME_CELL[0] + COLON_W)) // 2

    # ---- weekday: full names, centred in one cell
    wfont = mf.font(st["font"], st["week"] * SS)
    week = cells(weekdays, wfont, OLIVE + (255,), stroke=int(st["small_stroke"] * SS), pad_x=2, frame=["MdyW"])
    WEEK_CELL = week[weekdays[1]].size
    assert WEEK_CELL[0] <= W - 40, WEEK_CELL
    for i, n in enumerate(weekdays):
        save(week[n], "0WEEK%d" % i)

    # ---- date: day digits + ".MM.YY" month image, one shared vertical frame
    dfont = mf.font(st["font"], st["date"] * SS)
    frame = ["0123456789."]
    num = cells(list("0123456789"), dfont, OLIVE + (255,), stroke=int(st["small_stroke"] * SS), pad_x=1, frame=frame,
                squeeze=st["date_squeeze"])
    NUM_CELL = num["0"].size
    for d in "0123456789":
        save(num[d], "NUM_" + d)
    months = {}
    for m in range(1, 13):
        yy = TODAY[0] % 100 if m >= TODAY[1] else (TODAY[0] + 1) % 100
        months[m] = ".%02d.%02d" % (m, yy)
    # month images are composed from the same tabular digit cells, so "11.11.27" spaces like the day digits
    dot = cells(["."], dfont, OLIVE + (255,), stroke=int(st["small_stroke"] * SS), pad_x=2, frame=frame)["."]
    MON_CELL = (4 * NUM_CELL[0] + 2 * dot.width, NUM_CELL[1])
    for m, t in months.items():
        im = Image.new("RGBA", MON_CELL, mf.TRANSPARENT)
        x = 0
        for c in t:
            g = dot if c == "." else num[c]
            im.alpha_composite(g, (x, 0))
            x += g.width
        save(im, "0mon_%d" % m)
    # the three rows as one block, centred a little above the middle
    GAP_W, GAP_D = st["gap_week"], st["gap_date"]
    WEEK_Y = (H - (WEEK_CELL[1] + GAP_W + TIME_CELL[1] + GAP_D + NUM_CELL[1])) // 2 - 5
    TY = WEEK_Y + WEEK_CELL[1] + GAP_W
    DATE_Y = TY + TIME_CELL[1] + GAP_D
    assert 4 * TIME_CELL[0] + COLON_W <= W - 16, TIME_CELL
    xs = [TX, TX + TIME_CELL[0], TX + 2 * TIME_CELL[0] + COLON_W, TX + 3 * TIME_CELL[0] + COLON_W]
    DAY_X = (W - (2 * NUM_CELL[0] + MON_CELL[0])) // 2
    MON_X = DAY_X + 2 * NUM_CELL[0]

    # ---- background
    bg = Image.new("RGBA", (W * SS, H * SS), YELLOW + (255,))
    d = ImageDraw.Draw(bg)
    # colon: two rounded squares, Audiowide-style, centred on the digit height
    cx = (TX + 2 * TIME_CELL[0] + COLON_W / 2) * SS
    dot = st["colon"] * SS
    for fy in (0.30, 0.78):
        cy = (TY + TIME_CELL[1] * fy) * SS
        d.rounded_rectangle((cx - dot, cy - dot, cx + dot, cy + dot), radius=st["colon_r"] * SS, fill=INK + (255,))
    bg = bg.resize((W, H), Image.LANCZOS)
    save(bg, "Background")

    # ---- everything else the bolt04 script can ask for: 1x1 transparent
    names = json.load(open(os.path.join(mf.ROOT, "samples", "faces", "bolt04_image_names.json")))
    mf.blank(face_dir, [n for n in names if n not in made and n != "dial_preview"])

    junk_x = [0]

    def junk(wid, image):
        junk_x[0] += 1
        return mf.imagebox(wid, junk_x[0], 0, "images/%s.png" % image, (1, 1))

    def tiny_panel(wid, kids, hidden):
        props = {"bg": mf.CLEAR, "rect": [0, 1, 8, 1], "p7": 0}
        if hidden:
            props = {"bg": mf.CLEAR, "hidden": True, "rect": [0, 1, 8, 1], "p7": 0}
        return {"type": "panel", "id": wid, "props": props,
                "children": [mf.imagebox(k, i, 0, "images/%s.png" % im, (1, 1)) for i, (k, im) in enumerate(kids)]}

    children = [
        junk("BAT", "BAT_8"),
        mf.imagebox("TIME_H_S", xs[0], TY, "images/TIME_0.png", TIME_CELL),
        mf.imagebox("TIME_H_G", xs[1], TY, "images/TIME_9.png", TIME_CELL),
        mf.imagebox("TIME_M_S", xs[2], TY, "images/M_4.png", TIME_CELL),
        mf.imagebox("TIME_M_G", xs[3], TY, "images/M_1.png", TIME_CELL),
        junk("TIME_S_S", "S_0"), junk("TIME_S_G", "S_0"),
    ]
    children += [junk("STEP_%d" % i, "SMALL_0") for i in range(1, 7)]
    children += [junk("BPM_0", "BPM_6"), junk("BPM_1", "BPM_2"), junk("BPM_2", "BPM_0"),
                 junk("DU", "T_C"), junk("APM", "AM"),
                 mf.imagebox("WEEK", (W - WEEK_CELL[0]) // 2, WEEK_Y, "images/0WEEK1.png", WEEK_CELL),
                 mf.imagebox("MONTH", MON_X, DATE_Y, "images/0mon_12.png", MON_CELL),
                 junk("WEATHER_IMG", "not"),
                 {"type": "panel", "id": "BATPAN", "props": {"bg": mf.CLEAR, "rect": [0, 3, 120, 1], "p7": 0},
                  "children": [mf.imagebox("BAT_%d" % i, 72 + 14 * (i - 1), 0, "images/BATT_0.png", (1, 1))
                               for i in range(1, 5)]},
                 mf.imagebox("DAY_S", DAY_X, DATE_Y, "images/NUM_0.png", NUM_CELL),
                 mf.imagebox("DAY_G", DAY_X + NUM_CELL[0], DATE_Y, "images/NUM_6.png", NUM_CELL)]
    children += [junk("DU_%d" % i, "WTH_T") for i in range(14)]
    children += [junk("SP_%d" % i, "SPO_T") for i in range(1, 5)]
    children += [junk("KCAL_%d" % i, "T3") for i in range(1, 6)]
    children += [
        tiny_panel("DIS_PAN", [("DIS1_G", "DIS_0"), ("DIS1_point", "P"), ("DIS1_point_1", "DIS_0"),
                               ("DIS1_point_2", "DIS_0"), ("DIS1_unit", "KM")], True),
        tiny_panel("DIS_PAN_1", [("DIS2_S", "DIS_0"), ("DIS2_G", "DIS_0"), ("DIS2_point", "P"),
                                 ("DIS2_point_1", "DIS_0"), ("DIS2_point_2", "DIS_0"), ("DIS2_unit", "KM")], False),
        {"type": "clock", "id": "QCCLOCK", "props": {"bg": mf.CLEAR, "rect": [0, 2, 2, 2], "hourImage": "images/hour.png",
                                                     "minuteImage": "images/min.png", "p11": 0, "hourPivot": [0, 0],
                                                     "minutePivot": [0, 0], "secondPivot": [0, 0]}},
        mf.button("BUT_WTH_1", (0, 4, 1, 1)), mf.button("BUT_WTH_2", (1, 4, 1, 1)),
        mf.button("BUT_BPM", (2, 4, 1, 1)), mf.button("BUT_DIS", (3, 4, 1, 1)),
        mf.button("BUT_KCAL", (4, 4, 1, 1)), mf.button("BUT_STEP", (5, 4, 1, 1)),
        mf.button("BUT_SPO", (6, 4, 1, 1)),
    ]
    tree = {"type": "panel", "id": "main", "props": {"bgimage": "images/Background.png", "rect": [0, 0, W, H]},
            "children": children}
    ident = name.replace("_", "")
    mf.finish(face_dir, tree, {"id": "com.example." + ident, "name": ident, "version": "qxlsdz.2.0.1", "donor": "bolt04"})

    # alternates for checking (outside images/)
    alts = {
        "mock_b.png": {"TIME_H_S": "images/TIME_0.png", "TIME_H_G": "images/TIME_8.png", "TIME_M_S": "images/M_0.png",
                       "TIME_M_G": "images/M_8.png", "WEEK": "images/0WEEK3.png", "MONTH": "images/0mon_1.png",
                       "DAY_S": "images/NUM_2.png", "DAY_G": "images/NUM_8.png"},
        "mock_c.png": {"TIME_H_S": "images/TIME_2.png", "TIME_H_G": "images/TIME_3.png", "TIME_M_S": "images/M_5.png",
                       "TIME_M_G": "images/M_8.png", "WEEK": "images/0WEEK5.png", "MONTH": "images/0mon_8.png",
                       "DAY_S": "images/NUM_3.png", "DAY_G": "images/NUM_0.png"},
        "mock_d.png": {"TIME_H_S": "images/TIME_1.png", "TIME_H_G": "images/TIME_1.png", "TIME_M_S": "images/M_1.png",
                       "TIME_M_G": "images/M_1.png", "WEEK": "images/0WEEK2.png", "MONTH": "images/0mon_11.png",
                       "DAY_S": "images/NUM_1.png", "DAY_G": "images/NUM_1.png"},
    }
    for fn, ov in alts.items():
        mf.compose(face_dir, tree, overrides=ov).save(os.path.join(face_dir, fn))
    print("time cell", TIME_CELL, "week cell", WEEK_CELL, "num cell", NUM_CELL, "mon cell", MON_CELL)


# default look (Audiowide) and the per-variant overrides
STYLE = {"font": TECH, "time": 98, "time_stroke": 1.4, "time_squeeze": 0.84, "week": 40, "date": 44,
         "date_squeeze": 0.8, "small_stroke": 0, "caps": False, "gap_week": 20, "gap_date": 22,
         "colon": 5.6, "colon_r": 2}
RED = (79, 0, 0)                       # HSB(360, 100 %, 31 %), the owner's dark red
WHITE = (255, 255, 255)
SOFT = (236, 214, 214)                 # weekday/date on the red: white with a little of the red in it
VEOPARS = {"font": "Veopars.ttf", "time": 132, "time_stroke": 1.2, "time_squeeze": 1.0, "week": 44, "date": 46,
           "date_squeeze": 1.0, "small_stroke": 0.5, "gap_week": 18, "gap_date": 20, "colon": 4.2, "colon_r": 4.2}
BROWN = {"font": "BrownSugar.ttf", "time": 128, "time_stroke": 0.6, "time_squeeze": 1.0, "week": 40, "date": 46,
         "date_squeeze": 1.0, "small_stroke": 0.3, "caps": True, "gap_week": 20, "gap_date": 20, "colon": 4.6,
         "colon_r": 4.6}
# Rosella (heavy display digits) for HH:MM only; weekday/date stay Brown Sugar, a little smaller than in BROWN
ROSELLA = dict(BROWN, time_font="Rosella.ttf", time=112, time_stroke=0, time_squeeze=0.93, week=34, date=40,
               small_stroke=0.5, gap_week=18, gap_date=18, colon=8, colon_r=8)
# name: (background, time colour, weekday/date colour, style overrides)
VARIANTS = {
    "cyber": (YELLOW, INK, OLIVE, None),
    "cyber_black": ((0, 0, 0), (242, 242, 242), (128, 128, 132), None),
    "cyber_red": (RED, WHITE, SOFT, None),
    "red_veopars": (RED, WHITE, SOFT, VEOPARS),
    "red_brownsugar": (RED, WHITE, SOFT, BROWN),
    "red_rosella": (RED, WHITE, SOFT, ROSELLA),
}

if __name__ == "__main__":
    for nm in (sys.argv[1:] or list(VARIANTS)):
        make_cyber(nm, *VARIANTS[nm])
