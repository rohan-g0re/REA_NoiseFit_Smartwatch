"""Face "grotesk" (donor bolt04): sports-app type specimen after the "17 | 42 / 44 / 45" running screen.
Huge hour on the left; on the right a column of three huge minutes - previous (top row cut off under the header),
current, next.  Header row of three small items: month, weekday, day of month.  No stats, no dots.

    python -I scripts/faces/grotesk.py [variant...]     -> samples/faces/grotesk_<variant>/ (default: all)
    python -I scripts/face_build.py build samples/faces/grotesk_midnight --donor assets/dials/bolt04 \
        -o samples/faces/out/grotesk_midnight.dial

Variants (VARIANTS): "midnight" (Midnight Motion numerals) and "cange" (Cange numerals).

How three minutes come out of a script that only shows two digits (we cannot compile scripts; bolt04's script
puts images/M_<t>.png on TIME_M_S and images/M_<u>.png on TIME_M_G):
  every M_<d>.png is WIDE: [tens column | transparent gap G | units column], three rows each.
    tens column  : d, d, d
    units column : (d-1)%10, d, (d+1)%10
  TIME_M_S sits at XT: its tens column is the on-screen tens; its units column lands at XT+CW+G >= W (off-screen).
  TIME_M_G sits at XU-(CW+G): its units column is the on-screen units at XU; its tens column (unwanted) lands under
  the hour and is covered by an opaque black MASK drawn after it; the hour widgets are drawn after the mask.
  (Child order = draw order on this watch.)
Row blanking: the tens digit is the same in all three rows (each widget knows one digit), so the previous row would
be wrong at hh:x0 (49 above 40) and the next row at hh:x9 (40 under 49).  Instead that row is BLANK: in M_0 (row 1)
and M_9 (row 3) the units part of that row is empty and the gap region carries an opaque black block that, for the
units widget TIME_M_G, lands exactly on the on-screen tens cell (drawn after TIME_M_S, so it hides the tens digit).
When M_0 is the TENS image (minutes 00-09) its block lands at XT+(XT-MG_X).. off to the right of the units column's
left edge and is drawn BEFORE TIME_M_G, so the units glyph paints over it (black on black otherwise).  M_9 is never
a tens image.
Hour (always two digits, "09", "00"): TIME_<d> is tall - tens part on top, units part GH px below, so the tens can be
set flush right and the units flush left like the minutes.  TIME_H_S shows its top part; TIME_H_G is raised by GH
so it shows its bottom part; the two stray parts (above / below the hour) are covered by black MASK_HT / MASK_HU
drawn after both hour widgets.  HOUR_LEADING_ZERO = False would leave TIME_0's tens part empty ("9" not "09").
So the minute column shows 28/29/-- at :29, --/30/31 at :30, --/00/01 at :00, 58/59/-- at :59.
"""
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from PIL import Image, ImageDraw  # noqa: E402

import make_faces as mf  # noqa: E402

SS, W, H, CORNER = mf.SS, mf.W, mf.H, mf.CORNER
WEEKDAYS = ["Sunday", "Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday"]
MONTHS = ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October",
          "November", "December"]

# ------------------------------------------------------------------------------------------------- variants
# big: (font file, axes) for the numerals; gh = glyph height px; label: (font file, axes, px, uppercase, tracking)
VARIANTS = {
    "midnight": dict(id="com.example.groteskmidnight", big=("MidnightMotion-Bold.ttf", {}), gh=134,
                     label=("MidnightMotion-Medium.ttf", {}, 16, False, 0), color=(208, 208, 208)),
    "cange": dict(id="com.example.groteskcange", big=("Cange.ttf", {}), gh=132,
                  label=("SchibstedGrotesk.ttf", {"wght": 500}, 17, True, 1.6), color=(214, 212, 206)),
}

# ------------------------------------------------------------------------------------------------- geometry
CELL_PAD = 3            # px each side of the widest glyph inside a digit cell
PAIR_GAP = 8            # px between the tens and units glyphs of the minutes
MARGIN_R = 14           # right screen edge -> right edge of the minutes column cells
GUTTER = 12             # hour cells -> minutes column cells
ROW_GAP = 14            # vertical gap between the minute rows
LABEL_Y = 38            # header row top
LABEL_H = 22            # header cell height
CUT_Y = LABEL_Y + LABEL_H + 8   # the top minute row is cut off here (baked into the image)
FOOT = 446              # bottom of the bottom minute row (clears the bottom-right corner arc)
LABEL_SIDE = 40         # left inset of the month (clears the top-left corner arc)
DATE_RIGHT = 372        # right edge of the date cells (clears the top-right corner arc)
HOUR_DROP = 0.27        # hour sits this fraction of a glyph height below the current-minute row (reference)
HOUR_LEADING_ZERO = True # owner: always 4 digits, 24 h style (09:05, 00:00)


def inset(y):
    """Horizontal inset of the rounded screen edge at row y (0 in the straight part)."""
    dy = CORNER - y if y < CORNER else y - (H - CORNER) if y > H - CORNER else 0
    return CORNER - (CORNER ** 2 - min(dy, CORNER) ** 2) ** 0.5


def big_glyphs(fontfile, axes, gh, gw_max, color):
    """{digit: tight RGBA glyph} all gh px tall on a shared baseline; x is scaled separately so that the widest
    digit is gw_max px (condenses a wide font).  Returns (glyphs, x_scale/y_scale)."""
    fnt = mf.font(fontfile, 200 * SS, **axes)
    asc, desc = fnt.getmetrics()
    pad = 20 * SS
    raw = {}
    for c in "0123456789":
        im = Image.new("RGBA", (int(fnt.getlength(c)) + 2 * pad, asc + desc + 2 * pad), mf.TRANSPARENT)
        ImageDraw.Draw(im).text((pad, pad), c, font=fnt, fill=color + (255,))
        raw[c] = im
    top = min(im.getbbox()[1] for im in raw.values())
    bottom = max(im.getbbox()[3] for im in raw.values())
    maxw = max(im.getbbox()[2] - im.getbbox()[0] for im in raw.values())
    sy = gh / (bottom - top)
    sx = gw_max / maxw
    out = {}
    for c, im in raw.items():
        b = im.getbbox()
        g = im.crop((b[0], top, b[2], bottom))
        out[c] = g.resize((max(1, round(g.width * sx)), gh), Image.LANCZOS)
    return out, sx / sy


def cell(g, cw, x):
    """Glyph g pasted at x in a transparent cw x g.height cell."""
    im = Image.new("RGBA", (cw, g.height), mf.TRANSPARENT)
    im.alpha_composite(g, (x, 0))
    return im


def label_cell(txt, spec, cell, align, color):
    """Small text in a fixed cell; vertical position from the font's 'H' cap box so all header items share a
    baseline (cap top at the cell top)."""
    fontfile, axes, size, upper, track = spec
    if upper:
        txt = txt.upper()
    fnt = mf.font(fontfile, size * SS, **axes)
    asc, desc = fnt.getmetrics()
    pad = 8 * SS
    wid = int(sum(fnt.getlength(c) for c in txt) + track * SS * max(0, len(txt) - 1)) + 2 * pad
    im = Image.new("RGBA", (wid, asc + desc + 2 * pad), mf.TRANSPARENT)
    d = ImageDraw.Draw(im)
    x = pad
    for c in txt:
        d.text((x, pad), c, font=fnt, fill=color + (255,))
        x += fnt.getlength(c) + track * SS
    ref = Image.new("L", im.size, 0)
    ImageDraw.Draw(ref).text((pad, pad), "H", font=fnt, fill=255)
    cap_top = ref.getbbox()[1]
    b = im.getbbox()
    g = im.crop((b[0], cap_top, b[2], max(b[3], cap_top + 1)))
    g = g.resize((max(1, round(g.width / SS)), max(1, round(g.height / SS))), Image.LANCZOS)
    assert g.width <= cell[0] and g.height <= cell[1], (txt, g.size, cell)
    out = Image.new("RGBA", cell, mf.TRANSPARENT)
    x = {"l": 0, "c": (cell[0] - g.width) // 2, "r": cell[0] - g.width}[align]
    out.alpha_composite(g, (x, 0))
    return out


def label_width(txt, spec):
    fontfile, axes, size, upper, track = spec
    fnt = mf.font(fontfile, size, **axes)
    t = txt.upper() if upper else txt
    return sum(fnt.getlength(c) for c in t) + track * max(0, len(t) - 1)


def make(variant):
    v = VARIANTS[variant]
    name = "grotesk_" + variant
    face_dir = os.path.join(mf.ROOT, "samples", "faces", name)
    os.makedirs(os.path.join(face_dir, "images"), exist_ok=True)
    for f in os.listdir(os.path.join(face_dir, "images")):
        os.remove(os.path.join(face_dir, "images", f))
    made = set()
    color = v["color"]

    def save(im, n):
        im.save(os.path.join(face_dir, "images", n + ".png"))
        made.add(n)

    # ---- horizontal layout: [hour tens][hour units] GUTTER [min tens][min units] MARGIN_R
    gw = (W - MARGIN_R - GUTTER - 10 - 8 * CELL_PAD) // 4          # widest glyph, 10 px left margin for the hour
    glyphs, squeeze = big_glyphs(*v["big"], v["gh"], gw, color)
    CW, GH = gw + 2 * CELL_PAD, v["gh"]
    XT = W - MARGIN_R - 2 * CW                     # on-screen minute tens column
    XU = XT + CW                                   # on-screen minute units column
    HX = XT - GUTTER - 2 * CW                      # hour
    G = W - (XT + CW)                              # gap: TIME_M_S's units column starts exactly at the screen edge
    WIDE = CW + G + CW
    MG_X = XU - (CW + G)                           # TIME_M_G x; its unwanted tens column is at [MG_X, MG_X+CW)

    # ---- vertical layout: [cut top row] gap [current] gap [next] ending at FOOT
    NEXT_Y = FOOT - GH
    CUR_Y = NEXT_Y - ROW_GAP - GH
    vis = CUR_Y - ROW_GAP - CUT_Y                  # visible px of the previous-minute row (bottom part)
    assert 0.45 * GH <= vis < GH, (vis, GH)
    M_Y = CUT_Y                                    # widget top for both minute widgets
    IMG_H = vis + ROW_GAP + GH + ROW_GAP + GH
    rows = [(0, GH - vis, vis), (vis + ROW_GAP, 0, GH), (vis + ROW_GAP + GH + ROW_GAP, 0, GH)]  # (y, crop_top, h)
    H_Y = CUR_Y + round(HOUR_DROP * GH)
    MASK = (MG_X, M_Y, CW, IMG_H)

    # ---- geometric guarantees of the trick
    assert MG_X >= 0 and XT >= 0 and HX >= 0, (MG_X, XT, HX)
    assert XT + CW + G >= W, "TIME_M_S units column must be fully off-screen"
    assert MG_X + CW + G == XU, "TIME_M_G units column must land on XU"
    assert MASK[0] <= MG_X and MASK[0] + MASK[2] >= MG_X + CW and MASK[1] <= M_Y and MASK[1] + MASK[3] >= M_Y + IMG_H
    assert MASK[0] + MASK[2] <= XT, "mask must not cover the on-screen minutes"
    assert MASK[1] >= LABEL_Y + LABEL_H, "mask must not cover the header"
    assert M_Y + IMG_H <= H
    # nothing big pokes out of the rounded screen (check glyph corners of the cells against the arc)
    for (x0, x1, y0, y1) in [(XT, XU + CW, CUT_Y, FOOT), (HX, HX + 2 * CW, H_Y, H_Y + GH)]:
        for y in (y0, y1 - 1):
            assert x0 + CELL_PAD >= inset(y) - 1 and x1 - CELL_PAD <= W - inset(y) + 1, (x0, x1, y, inset(y))

    # ---- images: hour cells, wide minute images, masks
    # digit pairs are set like type: tens flush right, units flush left, PAIR_GAP px apart around the cell boundary
    tens = {d: cell(glyphs[d], CW, CW - PAIR_GAP // 2 - glyphs[d].width) for d in glyphs}
    units = {d: cell(glyphs[d], CW, PAIR_GAP - PAIR_GAP // 2) for d in glyphs}
    assert all(glyphs[d].width + PAIR_GAP - PAIR_GAP // 2 <= CW for d in glyphs)

    # hour: TIME_<d> is TALL - tens part at the top, units part HD px below.
    # TIME_H_S at (HX, H_Y): real tens; its stray units part lands at (HX, H_Y+HD) below the hour -> MASK_HU.
    # TIME_H_G at (HX+CW, H_Y-HD): real units at (HX+CW, H_Y); its stray tens part lands above the hour -> MASK_HT.
    HD = GH
    TIME_H = HD + GH
    for d in "0123456789":
        im = Image.new("RGBA", (CW, TIME_H), mf.TRANSPARENT)
        if d != "0" or HOUR_LEADING_ZERO:
            im.alpha_composite(tens[d], (0, 0))
        im.alpha_composite(units[d], (0, HD))
        save(im, "TIME_" + d)
    HS_RECT = (HX, H_Y, CW, TIME_H)
    HG_RECT = (HX + CW, H_Y - HD, CW, TIME_H)
    real_ht = (HX, H_Y, CW, GH)
    real_hu = (HX + CW, H_Y, CW, GH)
    stray_hu = (HX, H_Y + HD, CW, GH)              # from TIME_H_S
    stray_ht = (HX + CW, H_Y - HD, CW, GH)         # from TIME_H_G
    MASK_HU, MASK_HT = stray_hu, stray_ht

    def overlap(a, b):
        return a[0] < b[0] + b[2] and b[0] < a[0] + a[2] and a[1] < b[1] + b[3] and b[1] < a[1] + a[3]

    def inside(a, b):
        return b[0] <= a[0] and b[1] <= a[1] and a[0] + a[2] <= b[0] + b[2] and a[1] + a[3] <= b[1] + b[3]

    header = (0, 0, W, LABEL_Y + LABEL_H)          # whole header band
    minutes = (XT, CUT_Y, 2 * CW, FOOT - CUT_Y)     # on-screen minute columns
    assert min(HS_RECT[:2] + HG_RECT[:2] + MASK_HU[:2] + MASK_HT[:2]) >= 0
    assert MASK_HU[1] + MASK_HU[3] <= H and MASK_HT[1] + MASK_HT[3] <= H
    for s, m in ((stray_hu, MASK_HU), (stray_ht, MASK_HT)):
        assert inside(s, m), "hour mask must cover its stray"
        for real in (real_ht, real_hu, minutes, header):
            assert not overlap(s, real) and not overlap(m, real), (s, m, real)
    # blanking block (see docstring): image x where the units widget's image covers the on-screen tens cell
    BX = XT - MG_X
    assert MG_X + BX == XT, "block must land exactly on the on-screen tens cell"
    assert CW <= BX and BX + CW <= CW + G, "block must stay inside the gap region (clear of both glyph parts)"
    assert XT + BX >= XU, "as a TENS image, M_0's block must sit right of the tens column (under TIME_M_G's units)"
    blank_row = {"0": 0, "9": 2}                   # units digit -> row whose tens would be wrong
    for d in "0123456789":
        i = int(d)
        wide = Image.new("RGBA", (WIDE, IMG_H), mf.TRANSPARENT)
        for r, ((ry, ct, rh), u) in enumerate(zip(rows, [(i - 1) % 10, i, (i + 1) % 10])):
            wide.alpha_composite(tens[d].crop((0, ct, CW, ct + rh)), (0, ry))
            if blank_row.get(d) == r:
                wide.paste((0, 0, 0, 255), (BX, ry, BX + CW, ry + rh))
            else:
                wide.alpha_composite(units[str(u)].crop((0, ct, CW, ct + rh)), (CW + G, ry))
        save(wide, "M_" + d)
    save(Image.new("RGBA", MASK[2:], (0, 0, 0, 255)), "MASK_M")
    save(Image.new("RGBA", (CW, GH), (0, 0, 0, 255)), "MASK_H")
    save(Image.new("RGBA", (W, H), (0, 0, 0, 255)), "Background")

    # ---- header: month (left), weekday (at the minutes column), day of month (right)
    lab = v["label"]
    LH = LABEL_H
    WEEK_X = XT + CELL_PAD
    month_w = max(label_width(m, lab) for m in MONTHS)
    week_w = max(label_width(w, lab) for w in WEEKDAYS)
    NUM_CELL = (max(label_cell(c, lab, (60, LH), "l", color).getbbox()[2] for c in "0123456789") + 1, LH)
    DAY_X = DATE_RIGHT - 2 * NUM_CELL[0]
    MON_CELL = (WEEK_X - 12 - LABEL_SIDE, LH)
    WEEK_CELL = (DAY_X - 10 - WEEK_X, LH)
    assert month_w + 2 <= MON_CELL[0] and week_w + 2 <= WEEK_CELL[0], (month_w, MON_CELL, week_w, WEEK_CELL)
    assert LABEL_SIDE >= inset(LABEL_Y) + 2 and DATE_RIGHT <= W - inset(LABEL_Y) - 2, inset(LABEL_Y)
    for i, n in enumerate(WEEKDAYS):
        save(label_cell(n, lab, WEEK_CELL, "l", color), "0WEEK%d" % i)
    for i, n in enumerate(MONTHS):
        save(label_cell(n, lab, MON_CELL, "l", color), "0mon_%d" % (i + 1))
    for d in "0123456789":
        save(label_cell(d, lab, NUM_CELL, "c", color), "NUM_" + d)

    # ---- everything else bolt04 can request (seconds, steps, BPM, battery, weather...): 1x1 transparent
    names = json.load(open(os.path.join(mf.ROOT, "samples", "faces", "bolt04_image_names.json")))
    for n in names:
        if n not in made and n != "dial_preview":
            mf.blank(face_dir, [n])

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

    ib = mf.imagebox
    # draw order matters: minutes, then the mask over TIME_M_G's stray tens column, then the hour on top
    children = [
        junk("BAT", "BAT_8"),
        ib("TIME_M_S", XT, M_Y, "images/M_4.png", (WIDE, IMG_H)),
        ib("TIME_M_G", MG_X, M_Y, "images/M_4.png", (WIDE, IMG_H)),
        ib("MASK_M", MASK[0], MASK[1], "images/MASK_M.png", MASK[2:]),
        ib("TIME_H_S", HS_RECT[0], HS_RECT[1], "images/TIME_1.png", HS_RECT[2:]),
        ib("TIME_H_G", HG_RECT[0], HG_RECT[1], "images/TIME_7.png", HG_RECT[2:]),
        ib("MASK_HT", MASK_HT[0], MASK_HT[1], "images/MASK_H.png", MASK_HT[2:]),   # after both hour widgets
        ib("MASK_HU", MASK_HU[0], MASK_HU[1], "images/MASK_H.png", MASK_HU[2:]),
        junk("TIME_S_S", "S_4"),
        junk("TIME_S_G", "S_5"),
    ]
    children += [junk("STEP_%d" % i, "SMALL_0") for i in range(1, 7)]
    children += [
        junk("BPM_0", "BPM_0"), junk("BPM_1", "BPM_0"), junk("BPM_2", "BPM_0"),
        junk("DU", "T_C"), junk("APM", "AM"),
        ib("MONTH", LABEL_SIDE, LABEL_Y, "images/0mon_12.png", MON_CELL),
        ib("WEEK", WEEK_X, LABEL_Y, "images/0WEEK0.png", WEEK_CELL),
        ib("DAY_S", DAY_X, LABEL_Y, "images/NUM_0.png", NUM_CELL),
        ib("DAY_G", DAY_X + NUM_CELL[0], LABEL_Y, "images/NUM_6.png", NUM_CELL),
        junk("WEATHER_IMG", "not"),
        {"type": "panel", "id": "BATPAN", "props": {"bg": mf.CLEAR, "rect": [0, 3, 120, 1], "p7": 0},
         "children": [ib("BAT_%d" % i, 72 + 14 * (i - 1), 0, "images/BATT_0.png", (1, 1)) for i in range(1, 5)]},
    ]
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
        mf.button("BUT_BPM", (5, 4, 1, 1)),
        mf.button("BUT_DIS", (2, 4, 1, 1)), mf.button("BUT_KCAL", (3, 4, 1, 1)),
        mf.button("BUT_STEP", (6, 4, 1, 1)),
        mf.button("BUT_SPO", (4, 4, 1, 1)),
    ]
    tree = {"type": "panel", "id": "main", "props": {"bgimage": "images/Background.png", "rect": [0, 0, W, H]},
            "children": children}
    # mock.png = layout defaults: 17:44, Sunday, December 06 (compose pastes widgets in child order, clipped)
    mf.finish(face_dir, tree, {"id": v["id"], "name": name, "version": "qxlsdz.2.0.1", "donor": "bolt04"})
    # proof strip: real images at their rects, child order, clipped (expected column under each time)
    old = os.path.join(face_dir, "mock_40.png")
    if os.path.exists(old):
        os.remove(old)
    def proof(fname, times):
        shots = []
        for hh, mm in times:
            ov = {"TIME_H_S": "images/TIME_%d.png" % (hh // 10), "TIME_H_G": "images/TIME_%d.png" % (hh % 10),
                  "TIME_M_S": "images/M_%d.png" % (mm // 10), "TIME_M_G": "images/M_%d.png" % (mm % 10)}
            shots.append(mf.compose(face_dir, tree, ov))
        strip = Image.new("RGBA", (len(shots) * (W + 16) - 16, H), (60, 60, 60, 255))
        for k, s in enumerate(shots):
            strip.alpha_composite(s, (k * (W + 16), 0))
        strip.save(os.path.join(face_dir, fname))

    proof("proof_rows.png", [(17, 44), (12, 29), (12, 30), (0, 0), (5, 9), (17, 59)])
    proof("proof_hours.png", [(9, 5), (12, 29), (10, 0), (1, 59), (0, 0), (23, 44)])
    print("%s: glyph %dx%d (x/y scale %.2f), cell CW=%d, XT=%d XU=%d G=%d HX=%d, M_G x=%d, minute image %dx%d at "
          "y=%d (rows: prev %d visible, cur y=%d, next y=%d), hour y=%d, mask %s"
          % (name, gw, GH, squeeze, CW, XT, XU, G, HX, MG_X, WIDE, IMG_H, M_Y, vis, CUR_Y, NEXT_Y, H_Y, MASK))


if __name__ == "__main__":
    for nm in (sys.argv[1:] or list(VARIANTS)):
        make(nm)
