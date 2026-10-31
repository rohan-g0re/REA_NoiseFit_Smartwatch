#!/usr/bin/env python3
"""Generate the 'claude_face' dial source packages (466x466 round, 410x502 rect) under samples/dial/claude_face/.

Layout and dial.json keys copy Creek's own sample package `a12345` (androidSDKDemo assets, dial_type 1, ats3085c):
firmware/{dial.json, file.json, background_0565.png, preview_0565.png, time/time_<0..10>_8888.png,
Fade/Time/Fade_Time_<0..10>_8888.png, day/day_<0..9>_8888.png}. Glyph 10 of the time font is ':' (as in Creek samples,
fontnum 11, min_numwidth 5 = "HH:MM"). Digits are drawn as seven-segment glyphs so no font file is needed.

    python scripts/make_claude_dial.py                 # writes both variants
    python scripts/dial_build.py build samples/dial/claude_face/466x466 -o samples/dial/out/claude_face_466x466.bin
"""
from __future__ import annotations

import json
import os
import sys

from PIL import Image, ImageDraw

ORANGE = (217, 119, 87)          # Claude orange #D97757
CREAM = (240, 238, 230)
DIM = (120, 120, 120)

# segments a..g as (x0, y0, x1, y1) in a unit box 0..1 (w) x 0..2 (h)
SEG = {"a": (0.15, 0.0, 0.85, 0.15), "b": (0.85, 0.15, 1.0, 0.95), "c": (0.85, 1.05, 1.0, 1.85),
       "d": (0.15, 1.85, 0.85, 2.0), "e": (0.0, 1.05, 0.15, 1.85), "f": (0.0, 0.15, 0.15, 0.95),
       "g": (0.15, 0.925, 0.85, 1.075)}
DIGITS = ["abcdef", "bc", "abged", "abgcd", "fgbc", "afgcd", "afgedc", "abc", "abcdefg", "abcdfg"]


def glyph(ch: int, w: int, h: int, color) -> Image.Image:
    im = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    pad = max(2, w // 10)
    sx, sy = (w - 2 * pad), (h - 2 * pad) / 2
    if ch == 10:  # colon
        r = max(2, w // 8)
        for cy in (h * 0.33, h * 0.67):
            d.ellipse([w / 2 - r, cy - r, w / 2 + r, cy + r], fill=color + (255,))
        return im
    for s in DIGITS[ch]:
        x0, y0, x1, y1 = SEG[s]
        d.rounded_rectangle([pad + x0 * sx, pad + y0 * sy, pad + x1 * sx, pad + y1 * sy],
                            radius=max(1, int(0.05 * sx)), fill=color + (255,))
    return im


def sparkle(d: ImageDraw.ImageDraw, cx: float, cy: float, r: float, color) -> None:
    """A simple 8-ray asterisk mark (not a logo reproduction)."""
    import math
    for k in range(8):
        a = k * math.pi / 4
        rr = r if k % 2 == 0 else r * 0.7
        d.line([cx, cy, cx + rr * math.cos(a), cy + rr * math.sin(a)], fill=color, width=max(3, int(r / 5)))


def background(w: int, h: int, round_face: bool) -> Image.Image:
    im = Image.new("RGB", (w, h), (0, 0, 0))
    d = ImageDraw.Draw(im)
    t = max(10, w // 30)
    m = t // 2 + 4
    if round_face:
        d.ellipse([m, m, w - 1 - m, h - 1 - m], outline=ORANGE, width=t)
    else:
        d.rounded_rectangle([m, m, w - 1 - m, h - 1 - m], radius=w // 6, outline=ORANGE, width=t)
    sparkle(d, w / 2, h * 0.24, w * 0.06, ORANGE)
    return im


def make(root: str, w: int, h: int) -> None:
    round_face = w == h
    fw = os.path.join(root, f"{w}x{h}", "firmware")
    for sub in ("time", "day", os.path.join("Fade", "Time")):
        os.makedirs(os.path.join(fw, sub), exist_ok=True)
    gw, gh = w // 9, (w // 9) * 2                     # time glyph cell
    dw, dh = gw // 2, gh // 2                          # day glyph cell
    for i in range(11):
        glyph(i, gw, gh, CREAM).save(os.path.join(fw, "time", f"time_{i}_8888.png"), optimize=True)
        glyph(i, gw, gh, DIM).save(os.path.join(fw, "Fade", "Time", f"Fade_Time_{i}_8888.png"), optimize=True)
    for i in range(10):
        glyph(i, dw, dh, ORANGE).save(os.path.join(fw, "day", f"day_{i}_8888.png"), optimize=True)
    bg = background(w, h, round_face)
    bg.save(os.path.join(fw, "background_0565.png"), optimize=True)

    tw, th = gw * 5, gh                                # "HH:MM"
    tx, ty = (w - tw) // 2, (h - th) // 2
    dx, dy = (w - dw * 2) // 2, ty + th + h // 20
    # preview: the face at 10:08 on the 31st, scaled like Creek's 256-px previews
    pv = bg.convert("RGBA")
    for k, ch in enumerate([1, 0, 10, 0, 8]):
        pv.alpha_composite(glyph(ch, gw, gh, CREAM), (tx + k * gw, ty))
    for k, ch in enumerate([3, 1]):
        pv.alpha_composite(glyph(ch, dw, dh, ORANGE), (dx + k * dw, dy))
    s = 256 / max(w, h)
    pv.convert("RGB").resize((round(w * s), round(h * s)), Image.LANCZOS).save(
        os.path.join(fw, "preview_0565.png"), optimize=True)

    text_time = {"widget": "text", "type": "time", "x": tx, "y": ty, "w": tw, "h": th, "fontnum": 11,
                 "unit_count": 10, "font": "time", "enable_font": 0, "min_numwidth": 5, "align": "center"}
    dial = {
        "frame_version": 1, "dial_version": 1, "name": f"claude_face_{w}x{h}", "preview": "preview_0565.png",
        "dial_type": 1, "resolution_ratio": f"{w}x{h}", "platform": "ats3085c", "size": 0,
        "describe_name": "Claude", "enable_pic_compress": 0,
        "item": [
            {"widget": "icon", "type": "background", "x": 0, "y": 0, "w": w, "h": h,
             "picture": "background_0565.png"},
            text_time,
            {"widget": "text", "type": "day", "x": dx, "y": dy, "w": dw * 2, "h": dh, "fontnum": 10,
             "font": "day", "enable_font": 0, "min_numwidth": 2, "align": "center"},
        ],
        "fade_item": [dict(text_time, font="Fade_Time")],
    }
    files = {"item": [{"name": "time", "format": "png"}, {"name": "day", "format": "png"}],
             "fade_item": [{"name": "Fade/Time", "format": "png"}]}
    with open(os.path.join(fw, "dial.json"), "w", newline="\n") as f:
        json.dump(dial, f, indent=2)
        f.write("\n")
    with open(os.path.join(fw, "file.json"), "w", newline="\n") as f:
        json.dump(files, f, indent=2)
        f.write("\n")


def main(argv=None) -> int:
    root = (argv or sys.argv[1:] or [os.path.join(os.path.dirname(__file__), "..", "samples", "dial", "claude_face")])[0]
    for w, h in ((466, 466), (410, 502)):
        make(root, w, h)
        print(f"wrote {os.path.join(root, f'{w}x{h}')}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
