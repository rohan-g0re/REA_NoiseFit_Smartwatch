#!/usr/bin/env python3
"""Draw the Claude mark for com.claude.usage (stdlib + Pillow).  Not packaged (scripts/app_build.py skips tools/).

    python -I samples/claude_usage/tools/make_icon.py

Writes, next to this file's parent:
  images/claude_l.png  100x100 RGBA launcher icon (= the Calculator launcher icon size, PGF header 0x64 x 0x64):
                       orange #D97757 rounded square + white 8-ray starburst
  images/claude_s.png  36x36 RGBA header mark for pages/main (orange starburst on transparent)
Starburst: 8 tapered rays (wide at the centre, pointed at the tips), 4 long ones at 0/90/180/270 deg and 4 shorter
ones on the diagonals, meeting in a small centre disc.  Drawn at 4x and downsampled (LANCZOS) for antialiasing.
"""
import math
import os

from PIL import Image, ImageDraw

HERE = os.path.dirname(os.path.abspath(__file__))
IMAGES = os.path.join(os.path.dirname(HERE), "images")
ORANGE = (0xD9, 0x77, 0x57, 255)
WHITE = (255, 255, 255, 255)
SS = 4                                    # supersampling factor


def starburst(draw, cx, cy, long_r, colour, short_frac=0.78, half_w_frac=0.13, centre_frac=0.17):
    """8 rays as kites: tip at r along the angle, base corners +-w perpendicular, a short tail behind the centre."""
    for k in range(8):
        a = math.radians(-90 + 45 * k)                     # start at 12 o'clock
        r = long_r if k % 2 == 0 else long_r * short_frac
        w = long_r * half_w_frac
        ux, uy = math.cos(a), math.sin(a)
        px, py = -uy, ux
        base = long_r * 0.06                                # base corners slightly out from the centre
        pts = [(cx + ux * r, cy + uy * r),
               (cx + ux * base + px * w, cy + uy * base + py * w),
               (cx - ux * w * 0.6, cy - uy * w * 0.6),
               (cx + ux * base - px * w, cy + uy * base - py * w)]
        draw.polygon(pts, fill=colour)
    c = long_r * centre_frac
    draw.ellipse([cx - c, cy - c, cx + c, cy + c], fill=colour)


def icon(size=100, radius_frac=0.22):
    S = size * SS
    im = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    d.rounded_rectangle([0, 0, S - 1, S - 1], radius=int(S * radius_frac), fill=ORANGE)
    starburst(d, S / 2, S / 2, S * 0.36, WHITE)
    return im.resize((size, size), Image.LANCZOS)


def mark(size=36):
    S = size * SS
    im = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    starburst(ImageDraw.Draw(im), S / 2, S / 2, S * 0.48, ORANGE, half_w_frac=0.16)
    return im.resize((size, size), Image.LANCZOS)


def main():
    os.makedirs(IMAGES, exist_ok=True)
    for name, im in (("claude_l.png", icon()), ("claude_s.png", mark())):
        path = os.path.join(IMAGES, name)
        im.save(path, "PNG", optimize=True)
        print("wrote %s %dx%d %s" % (path, im.size[0], im.size[1], im.mode))


if __name__ == "__main__":
    main()
