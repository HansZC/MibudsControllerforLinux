"""Render a battery percentage into StatusNotifierItem icon pixmaps.

Plasma does not render the AppIndicator ``XAyatanaLabel`` property, and the
standard StatusNotifierItem interface has no label property at all, so the
only way to show a percentage in the tray on Plasma is to draw it into the
icon itself and provide it via ``IconPixmap``.

This module is pure standard library (the project has no Pillow dependency):
digits come from a built-in 5x7 bitmap font, drawn on a supersampled canvas
and box-downsampled for anti-aliasing.  Pixel data is ARGB32 in network byte
order (A, R, G, B per pixel), as required by the StatusNotifierItem spec.
"""

from __future__ import annotations

ICON_PIXMAP_SIZES = (22, 24, 32, 48)

# 5x7 bitmap font, one string per row, "1" = lit pixel.
_DIGITS = {
    "0": ("01110", "10001", "10011", "10101", "11001", "10001", "01110"),
    "1": ("00100", "01100", "00100", "00100", "00100", "00100", "01110"),
    "2": ("01110", "10001", "00001", "00010", "00100", "01000", "11111"),
    "3": ("11111", "00010", "00100", "00010", "00001", "10001", "01110"),
    "4": ("00010", "00110", "01010", "10010", "11111", "00010", "00010"),
    "5": ("11111", "10000", "11110", "00001", "00001", "10001", "01110"),
    "6": ("00110", "01000", "10000", "11110", "10001", "10001", "01110"),
    "7": ("11111", "00001", "00010", "00100", "01000", "01000", "01000"),
    "8": ("01110", "10001", "10001", "01110", "10001", "10001", "01110"),
    "9": ("01110", "10001", "10001", "01111", "00001", "00010", "01100"),
}
_GLYPH_WIDTH = 5
_GLYPH_HEIGHT = 7
_GLYPH_SPACING = 1

_SUPERSAMPLE = 4
_LOW_BATTERY_THRESHOLD = 20

# (alpha, red, green, blue)
_BACKGROUND = (255, 31, 41, 55)
_BACKGROUND_LOW = (255, 185, 28, 28)
_FOREGROUND = (255, 255, 255, 255)
# A faint light rim keeps the dark badge distinguishable on dark panels.
_BORDER = (110, 255, 255, 255)


def _clamp_level(level: int) -> int:
    return max(0, min(100, int(level)))


def _inside_rounded_rect(x: float, y: float, size: float, radius: float) -> bool:
    """True if point (x, y) lies in a size x size rounded square at origin."""
    cx = min(max(x, radius), size - radius)
    cy = min(max(y, radius), size - radius)
    return (x - cx) ** 2 + (y - cy) ** 2 <= radius**2


def render_battery_icon(level: int, size: int) -> bytes:
    """Return ARGB32 pixel bytes for a square ``size`` px battery icon."""
    level = _clamp_level(level)
    text = str(level)
    ss = _SUPERSAMPLE
    canvas = size * ss
    background = _BACKGROUND_LOW if level <= _LOW_BATTERY_THRESHOLD else _BACKGROUND

    # Text geometry in output pixels, then scaled to the supersampled canvas.
    text_units_w = len(text) * (_GLYPH_WIDTH + _GLYPH_SPACING) - _GLYPH_SPACING
    unit = min((size * 0.86) / text_units_w, (size * 0.62) / _GLYPH_HEIGHT)
    text_w = text_units_w * unit
    text_h = _GLYPH_HEIGHT * unit
    origin_x = (size - text_w) / 2
    origin_y = (size - text_h) / 2

    lit: set[tuple[int, int]] = set()
    for index, char in enumerate(text):
        glyph = _DIGITS[char]
        glyph_x = origin_x + index * (_GLYPH_WIDTH + _GLYPH_SPACING) * unit
        for row, line in enumerate(glyph):
            for col, bit in enumerate(line):
                if bit != "1":
                    continue
                x0 = round((glyph_x + col * unit) * ss)
                x1 = round((glyph_x + (col + 1) * unit) * ss)
                y0 = round((origin_y + row * unit) * ss)
                y1 = round((origin_y + (row + 1) * unit) * ss)
                for y in range(y0, y1):
                    for x in range(x0, x1):
                        lit.add((x, y))

    radius = canvas * 0.22
    border = max(1, ss)  # ~1 output pixel rim
    # Supersampled ARGB canvas, premultiplied for correct downsampling.
    pixels = [(0, 0, 0, 0)] * (canvas * canvas)
    for y in range(canvas):
        for x in range(canvas):
            if not _inside_rounded_rect(x + 0.5, y + 0.5, canvas, radius):
                continue
            if (x, y) in lit:
                color = _FOREGROUND
            elif _inside_rounded_rect(
                x + 0.5 - border, y + 0.5 - border, canvas - 2 * border, max(0.0, radius - border)
            ):
                color = background
            else:
                color = _BORDER
            alpha, red, green, blue = color
            pixels[y * canvas + x] = (
                alpha,
                red * alpha // 255,
                green * alpha // 255,
                blue * alpha // 255,
            )

    out = bytearray(size * size * 4)
    area = ss * ss
    for y in range(size):
        for x in range(size):
            totals = [0, 0, 0, 0]
            for dy in range(ss):
                row = (y * ss + dy) * canvas + x * ss
                for dx in range(ss):
                    pixel = pixels[row + dx]
                    for channel in range(4):
                        totals[channel] += pixel[channel]
            alpha = totals[0] // area
            offset = (y * size + x) * 4
            out[offset] = alpha
            if alpha:
                # Un-premultiply so hosts compositing straight ARGB stay correct.
                for channel in range(1, 4):
                    value = totals[channel] // area
                    out[offset + channel] = min(255, value * 255 // alpha)
    return bytes(out)


def battery_icon_pixmaps(level: int) -> list[tuple[int, int, bytes]]:
    """IconPixmap payload: (width, height, ARGB32 bytes) per supported size."""
    return [(size, size, render_battery_icon(level, size)) for size in ICON_PIXMAP_SIZES]
