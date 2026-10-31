#!/usr/bin/env python3
"""Render a short, loop-perfect "Claude" video watch face (orange on near-black).

Designed for NoiseFit video watch faces (Noise ColorFit Pro 6 Max): the app
crops/encodes the clip and the watch draws its own clock on top, so the centre
~40% of the frame is kept dark and all motion lives in an outer ring.

Loop-perfect by construction: frame i is rendered at phase p = i / N (N = fps *
seconds), every animated quantity is periodic in p with period 1, so frame N
(never rendered) would equal frame 0 and the last frame flows into the first.

Usage:
  python scripts/make_live_face.py --size 600 --fps 25 --seconds 3 \
      --out assets/faces/claude_orbit [--style orbit|breathe]

Outputs <out>.mp4 (H.264 yuv420p crf 20, no audio), <out>.gif (preview),
<out>_frame01.png. Style defaults from the out name ("breathe" -> breathe).
Needs Pillow + numpy; mp4 needs imageio + imageio-ffmpeg (falls back to PNG+GIF).
"""
from __future__ import annotations

import argparse
import math
import os
import sys

import numpy as np
from PIL import Image

TAU = 2.0 * math.pi
BG = np.array([7, 5, 4], dtype=np.float32) / 255.0          # near-black, warm
ORANGE = np.array([217, 119, 87], dtype=np.float32) / 255.0  # #D97757
AMBER = np.array([235, 150, 80], dtype=np.float32) / 255.0
CORE = np.array([255, 214, 180], dtype=np.float32) / 255.0   # hot particle core


class Canvas:
    """Float RGB light accumulator with additive gaussian splats."""

    def __init__(self, size: int):
        self.s = size
        self.acc = np.zeros((size, size, 3), dtype=np.float32)
        c = (size - 1) / 2.0
        yy, xx = np.mgrid[0:size, 0:size].astype(np.float32)
        self.dx, self.dy = xx - c, yy - c
        self.r = np.hypot(self.dx, self.dy)
        self.theta = np.arctan2(self.dy, self.dx)
        self.c = c

    def clear(self):
        self.acc.fill(0.0)

    def splat(self, x: float, y: float, sigma: float, color: np.ndarray, amp: float):
        rad = int(math.ceil(sigma * 3.0))
        x0, x1 = max(0, int(x) - rad), min(self.s, int(x) + rad + 2)
        y0, y1 = max(0, int(y) - rad), min(self.s, int(y) + rad + 2)
        if x0 >= x1 or y0 >= y1:
            return
        gx = np.exp(-((np.arange(x0, x1, dtype=np.float32) - x) ** 2) / (2 * sigma * sigma))
        gy = np.exp(-((np.arange(y0, y1, dtype=np.float32) - y) ** 2) / (2 * sigma * sigma))
        g = np.outer(gy, gx) * amp
        self.acc[y0:y1, x0:x1] += g[:, :, None] * color

    def add_field(self, field: np.ndarray, color: np.ndarray):
        self.acc += field[:, :, None] * color

    def to_image(self, center_mask_r: float) -> Image.Image:
        # Keep the clock zone quiet: smooth fade to zero inside center_mask_r.
        m = np.clip((self.r - center_mask_r * 0.80) / (center_mask_r * 0.25), 0.0, 1.0)
        m = m * m * (3 - 2 * m)
        light = self.acc * m[:, :, None]
        mapped = 1.0 - np.exp(-light)             # soft tone map, no hard clipping
        out = BG + (1.0 - BG) * mapped
        return Image.fromarray((np.clip(out, 0, 1) * 255.0 + 0.5).astype(np.uint8), "RGB")


def ring_field(cv: Canvas, radius: float, width: float) -> np.ndarray:
    return np.exp(-((cv.r - radius) ** 2) / (2 * width * width))


def render_orbit(cv: Canvas, p: float):
    """Orbiting particle rings with trails + breathing halo + slow starburst."""
    s = cv.s
    breathe = 0.5 - 0.5 * math.cos(TAU * p)       # 0 -> 1 -> 0 over the loop
    cv.clear()
    # Breathing halo between the clock zone and the edge.
    cv.add_field(ring_field(cv, 0.36 * s, 0.085 * s), ORANGE * (0.10 + 0.10 * breathe))
    # Starburst: 12 soft rays (Claude-style spark) turning one ray-spacing per loop.
    rays = 12
    ang = cv.theta * rays - TAU * p
    ray = np.clip(np.cos(ang), 0, 1) ** 24
    band = np.exp(-((cv.r - 0.265 * s) ** 2) / (2 * (0.03 * s) ** 2))
    cv.add_field(ray * band, AMBER * (0.22 + 0.10 * breathe))
    # Thin static guide rings.
    cv.add_field(ring_field(cv, 0.475 * s, 0.0025 * s), ORANGE * 0.12)
    cv.add_field(ring_field(cv, 0.215 * s, 0.002 * s), ORANGE * 0.06)
    # Particle rings: (radius, count, spacings travelled per loop, direction, size, amp)
    rings = [
        (0.335, 6, 1, +1, 0.0075, 1.6),
        (0.395, 9, 1, -1, 0.0060, 1.3),
        (0.445, 4, 1, +1, 0.0090, 1.9),
    ]
    trail_n, trail_span = 30, 0.55               # trail length as fraction of spacing
    for k, (rf, n, laps, d, sz, amp) in enumerate(rings):
        R, sigma = rf * s, sz * s
        spacing = TAU / n
        base = d * laps * spacing * p + k * 0.37
        wob = 0.006 * s * math.sin(TAU * p + k)     # gentle radial wobble, periodic
        for j in range(n):
            a0 = base + j * spacing
            for t in range(trail_n, -1, -1):
                f = t / trail_n
                a = a0 - d * f * trail_span * spacing
                rr = R + wob
                x, y = cv.c + rr * math.cos(a), cv.c + rr * math.sin(a)
                fade = (1.0 - f) ** 2
                if t == 0:
                    cv.splat(x, y, sigma * 2.6, ORANGE, amp * 0.35)   # glow
                    cv.splat(x, y, sigma, CORE, amp)                  # core
                else:
                    cv.splat(x, y, sigma * (1.0 - 0.5 * f), ORANGE, amp * 0.45 * fade)


def render_breathe(cv: Canvas, p: float):
    """Calm concentric rings; a soft brightness wave travels outward."""
    s = cv.s
    breathe = 0.5 - 0.5 * math.cos(TAU * p)
    cv.clear()
    cv.add_field(ring_field(cv, 0.37 * s, (0.08 + 0.015 * breathe) * s), ORANGE * (0.07 + 0.11 * breathe))
    radii = [0.25, 0.30, 0.35, 0.40, 0.45]
    for i, rf in enumerate(radii):
        w = 0.5 - 0.5 * math.cos(TAU * (p - i / len(radii)))
        width = (0.0035 + 0.0025 * w) * s
        color = ORANGE if i % 2 else AMBER
        cv.add_field(ring_field(cv, (rf + 0.004 * w) * s, width), color * (0.10 + 0.55 * w))
    cv.add_field(ring_field(cv, 0.475 * s, 0.0025 * s), ORANGE * 0.10)


STYLES = {"orbit": render_orbit, "breathe": render_breathe}


def write_mp4(frames, path: str, fps: int) -> bool:
    try:
        import imageio.v2 as imageio
    except ImportError:
        print("imageio not installed; skipping mp4", file=sys.stderr)
        return False
    try:
        w = imageio.get_writer(
            path, fps=fps, codec="libx264", quality=None, pixelformat="yuv420p",
            macro_block_size=8,
            ffmpeg_params=["-crf", "20", "-preset", "slow", "-an",
                           "-movflags", "+faststart", "-g", str(fps)],
        )
        for fr in frames:
            w.append_data(np.asarray(fr))
        w.close()
        return True
    except Exception as e:  # noqa: BLE001
        print(f"mp4 encode failed: {e}", file=sys.stderr)
        return False


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--size", type=int, default=600)
    ap.add_argument("--fps", type=int, default=25)
    ap.add_argument("--seconds", type=float, default=3.0)
    ap.add_argument("--out", default="assets/faces/claude_orbit")
    ap.add_argument("--style", choices=sorted(STYLES), default=None)
    ap.add_argument("--gif-size", type=int, default=300, help="preview GIF edge (px)")
    ap.add_argument("--png-frames", action="store_true", help="also dump every frame as PNG")
    a = ap.parse_args()

    style = a.style or ("breathe" if "breathe" in os.path.basename(a.out) else "orbit")
    n = int(round(a.fps * a.seconds))
    os.makedirs(os.path.dirname(os.path.abspath(a.out)), exist_ok=True)
    cv = Canvas(a.size)
    frames = []
    for i in range(n):
        STYLES[style](cv, i / n)
        frames.append(cv.to_image(center_mask_r=0.20 * a.size))

    arr = [np.asarray(f, dtype=np.int16) for f in frames]
    adj = [np.abs(arr[i + 1] - arr[i]).mean() for i in range(n - 1)]
    wrap = np.abs(arr[0] - arr[-1]).mean()
    lum = np.mean([x.mean() for x in arr])
    print(f"style={style} frames={n} size={a.size} mean_px={lum:.1f}/255 "
          f"adjacent_diff mean={np.mean(adj):.3f} max={np.max(adj):.3f} wrap_diff={wrap:.3f}")

    frames[0].save(a.out + "_frame01.png")
    # GIF preview: one shared 128-colour palette, no dithering -> small file.
    gs = min(a.gif_size, a.size)
    small = [f.resize((gs, gs), Image.Resampling.LANCZOS) for f in frames]
    strip = Image.new("RGB", (gs, gs * 4))
    for k in range(4):
        strip.paste(small[k * n // 4], (0, k * gs))
    pal = strip.quantize(colors=128, method=Image.Quantize.MEDIANCUT)
    gif = [f.quantize(palette=pal, dither=Image.Dither.NONE) for f in small]
    gif[0].save(a.out + ".gif", save_all=True, append_images=gif[1:],
                duration=int(round(1000 / a.fps)), loop=0, optimize=False, disposal=1)
    if a.png_frames:
        for i, f in enumerate(frames):
            f.save(f"{a.out}_f{i + 1:03d}.png")
    ok = write_mp4(frames, a.out + ".mp4", a.fps)
    if not ok:
        print("FALLBACK: wrote GIF/PNG only; encode mp4 elsewhere", file=sys.stderr)
    for ext in (".mp4", ".gif", "_frame01.png"):
        pth = a.out + ext
        if os.path.exists(pth):
            print(f"{pth}  {os.path.getsize(pth) / 1024:.1f} KiB")


if __name__ == "__main__":
    main()
