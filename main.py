#!/usr/bin/env python3
"""Draw the Cutest Puppy.

A pure-standard-library program (no third-party packages, no network)
that draws one cute puppy with code -- circles, ellipses, polygons and
a soft gradient -- and writes it as a 1024x1024 PNG to /output/entry.png.

The drawing is rendered at 2x resolution and box-downsampled so every
edge is smoothly anti-aliased. The PNG is encoded by hand with zlib.
"""

import binascii
import math
import os
import struct
import zlib

SIZE = 1024          # final image is 1024 x 1024 (gate: at most 1024 x 1024)
SS = 2               # supersample factor for anti-aliasing
W = SIZE * SS
H = SIZE * SS

# ---- palette (warm, soft, puppy-like) -------------------------------------
CREAM = (255, 241, 220)     # head / body fur
CREAM_LIGHT = (255, 247, 236)  # halo behind the puppy
CARAMEL = (201, 138, 75)    # floppy ears and forehead patch
CARAMEL_DARK = (169, 107, 50)   # inner ear
MUZZLE = (255, 227, 194)    # muzzle
DARK = (51, 36, 28)         # eyes / nose / mouth
PINK = (255, 179, 193)      # blush cheeks
TONGUE = (255, 158, 187)    # tongue
TONGUE_LINE = (230, 110, 140)
WHITE = (255, 255, 255)
BG_TOP = (255, 237, 220)
BG_BOTTOM = (255, 214, 184)
DOT = (255, 205, 190)       # soft background dots


def _scale(v):
    """Scale a 1024-space coordinate to buffer pixels (integer)."""
    return int(round(v * SS))


class Canvas:
    """An RGB buffer with fast scanline shape fills."""

    def __init__(self):
        self.buf = bytearray(W * H * 3)

    def _row_fill(self, y, x0, x1, color):
        """Fill one row segment [x0, x1) with a solid color (clipped)."""
        if y < 0 or y >= H:
            return
        x0 = max(0, x0)
        x1 = min(W, x1)
        if x1 <= x0:
            return
        n = x1 - x0
        self.buf[y * W * 3 + x0 * 3: y * W * 3 + x1 * 3] = bytes(color) * n

    def vgradient(self, top, bottom):
        """Vertical gradient, one solid row at a time."""
        for y in range(H):
            t = y / (H - 1)
            c = tuple(round(top[i] + (bottom[i] - top[i]) * t) for i in range(3))
            self._row_fill(y, 0, W, c)

    def ellipse(self, cx, cy, rx, ry, color, shear=0.0):
        """Filled ellipse, optionally sheared (for the floppy ears)."""
        cx, cy, rx, ry = _scale(cx), _scale(cy), _scale(rx), _scale(ry)
        for y in range(max(0, cy - ry), min(H, cy + ry + 1)):
            dy = (y - cy) / ry
            dx = rx * math.sqrt(max(0.0, 1.0 - dy * dy))
            shift = int(round(shear * (y - cy)))
            self._row_fill(y, int(cx + shift - dx), int(cx + shift + dx) + 1, color)

    def circle(self, cx, cy, r, color):
        self.ellipse(cx, cy, r, r, color)

    def rect(self, x0, y0, x1, y1, color):
        x0, y0, x1, y1 = _scale(x0), _scale(y0), _scale(x1), _scale(y1)
        for y in range(max(0, y0), min(H, y1)):
            self._row_fill(y, x0, x1, color)

    def polygon(self, points, color):
        """Filled polygon (scanline fill). Points in 1024-space."""
        pts = [(_scale(x), _scale(y)) for x, y in points]
        ys = [p[1] for p in pts]
        y0, y1 = max(0, min(ys)), min(H - 1, max(ys))
        n = len(pts)
        for y in range(y0, y1 + 1):
            xs = []
            for i in range(n):
                x_a, y_a = pts[i]
                x_b, y_b = pts[(i + 1) % n]
                if (y_a <= y < y_b) or (y_b <= y < y_a):
                    t = (y - y_a) / (y_b - y_a)
                    xs.append(x_a + t * (x_b - x_a))
            if len(xs) >= 2:
                xs.sort()
                self._row_fill(y, int(xs[0]), int(xs[-1]) + 1, color)

    def arc_band(self, cx, cy, rx, ry, thick, color):
        """Lower half of an ellipse ring -- the puppy's smile."""
        cx, cy, rx, ry = _scale(cx), _scale(cy), _scale(rx), _scale(ry)
        thick = _scale(thick)
        for y in range(max(0, cy), min(H, cy + ry + 1)):
            dy = (y - cy) / ry
            outer = rx * math.sqrt(max(0.0, 1.0 - dy * dy))
            inner_dy = (y - cy) / max(1, ry - thick)
            inner = rx * math.sqrt(max(0.0, 1.0 - inner_dy * inner_dy)) \
                if y - cy < ry - thick else 0.0
            self._row_fill(y, int(cx - outer), int(cx - inner) + 1, color)
            self._row_fill(y, int(cx + inner), int(cx + outer) + 1, color)

    def heart(self, cx, cy, s, color):
        """A little heart from two circles and a triangle."""
        self.circle(cx - s * 0.35, cy - s * 0.2, s * 0.42, color)
        self.circle(cx + s * 0.35, cy - s * 0.2, s * 0.42, color)
        self.polygon([(cx - s * 0.72, cy - s * 0.05),
                      (cx + s * 0.72, cy - s * 0.05),
                      (cx, cy + s * 0.95)], color)

    def paw_print(self, cx, cy, s, color):
        """A tiny paw print: one pad and three toes."""
        self.ellipse(cx, cy + s * 0.28, s * 0.52, s * 0.4, color)
        for dx in (-s * 0.55, 0, s * 0.55):
            self.circle(cx + dx, cy - s * 0.35, s * 0.22, color)

    def downsample(self):
        """Box-average the 2x buffer down to SIZE x SIZE bytes."""
        out = bytearray(SIZE * SIZE * 3)
        buf = self.buf
        for oy in range(SIZE):
            y0 = oy * SS
            orow = oy * SIZE * 3
            for ox in range(SIZE):
                x0 = ox * SS
                r = g = b = 0
                for dy in range(SS):
                    base = (y0 + dy) * W * 3 + x0 * 3
                    for dx in range(SS):
                        i = base + dx * 3
                        r += buf[i]
                        g += buf[i + 1]
                        b += buf[i + 2]
                o = orow + ox * 3
                out[o] = r // (SS * SS)
                out[o + 1] = g // (SS * SS)
                out[o + 2] = b // (SS * SS)
        return bytes(out)


def draw_puppy(cv):
    # ---- background: warm gradient, halo, soft dots ----------------------
    cv.vgradient(BG_TOP, BG_BOTTOM)
    cv.circle(512, 540, 430, CREAM_LIGHT)
    for cx, cy, r in [(120, 130, 26), (905, 110, 20), (140, 880, 18),
                      (900, 880, 24), (60, 500, 14), (965, 480, 14)]:
        cv.circle(cx, cy, r, DOT)

    # ---- floating hearts and paw prints ----------------------------------
    cv.heart(185, 215, 34, PINK)
    cv.heart(845, 195, 26, PINK)
    cv.heart(885, 745, 22, PINK)
    cv.paw_print(150, 790, 26, DOT)
    cv.paw_print(880, 330, 22, DOT)

    # ---- body and paws peeking in at the bottom ---------------------------
    cv.ellipse(512, 905, 285, 130, CREAM)
    cv.ellipse(350, 955, 115, 72, CREAM)
    cv.ellipse(674, 955, 115, 72, CREAM)
    for px in (350, 674):
        cv.rect(px - 38, 935, px - 32, 985, CARAMEL_DARK)
        cv.rect(px + 32, 935, px + 38, 985, CARAMEL_DARK)

    # ---- floppy ears (sheared ellipses, leaning outwards) -----------------
    cv.ellipse(245, 430, 145, 255, CARAMEL, shear=-0.28)
    cv.ellipse(779, 430, 145, 255, CARAMEL, shear=0.28)
    cv.ellipse(265, 445, 82, 165, CARAMEL_DARK, shear=-0.28)
    cv.ellipse(759, 445, 82, 165, CARAMEL_DARK, shear=0.28)

    # ---- head --------------------------------------------------------------
    cv.ellipse(512, 520, 310, 292, CREAM)

    # ---- forehead patch over the left eye ----------------------------------
    cv.ellipse(398, 362, 128, 96, CARAMEL)

    # ---- fluffy tuft peeking just above the head -----------------------------
    cv.polygon([(476, 258), (494, 208), (514, 254)], CARAMEL)
    cv.polygon([(508, 254), (530, 200), (552, 252)], CARAMEL)
    cv.polygon([(542, 258), (568, 212), (588, 260)], CREAM)

    # ---- big round eyes with sparkle highlights -----------------------------
    for ex in (395, 629):
        cv.circle(ex, 500, 65, DARK)
        cv.circle(ex - 20, 478, 20, WHITE)
        cv.circle(ex + 18, 522, 8, WHITE)
    # lashes: three tiny flicks above each outer eye corner
    for ex, d in ((395, -1), (629, 1)):
        for k, (dx, dy) in enumerate(((-52, -42), (-58, -24), (-56, -4))):
            cv.ellipse(ex + d * dx, 500 + dy, 16, 5, DARK)

    # ---- muzzle, nose, smile, tongue -----------------------------------------
    cv.ellipse(512, 645, 150, 96, MUZZLE)
    cv.ellipse(512, 600, 56, 38, DARK)
    cv.ellipse(492, 588, 14, 8, WHITE)  # shine on the nose
    cv.rect(509, 636, 515, 658, DARK)   # little line under the nose
    cv.arc_band(512, 632, 74, 56, 7, DARK)  # the smile
    cv.ellipse(512, 708, 56, 52, TONGUE)
    cv.rect(509, 668, 515, 748, TONGUE_LINE)

    # ---- blush cheeks ---------------------------------------------------------
    cv.ellipse(330, 622, 48, 28, PINK)
    cv.ellipse(694, 622, 48, 28, PINK)


def _png_chunk(kind, data):
    chunk = struct.pack(">I", len(data)) + kind + data
    chunk += struct.pack(">I", binascii.crc32(kind + data) & 0xFFFFFFFF)
    return chunk


def write_png(path, rgb, size):
    raw = bytearray()
    stride = size * 3
    for y in range(size):
        raw.append(0)  # filter: None
        raw += rgb[y * stride:(y + 1) * stride]
    png = b"\x89PNG\r\n\x1a\n"
    png += _png_chunk(b"IHDR", struct.pack(">IIBBBBB", size, size, 8, 2, 0, 0, 0))
    png += _png_chunk(b"IDAT", zlib.compress(bytes(raw), 9))
    png += _png_chunk(b"IEND", b"")
    with open(path, "wb") as f:
        f.write(png)
    return len(png)


def main():
    cv = Canvas()
    draw_puppy(cv)
    rgb = cv.downsample()
    os.makedirs("/output", exist_ok=True)
    n = write_png("/output/entry.png", rgb, SIZE)
    print(f"wrote /output/entry.png ({SIZE}x{SIZE}, {n} bytes)")


if __name__ == "__main__":
    main()
