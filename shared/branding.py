"""DigiPrint brand icon: Host PC + USB link + printer, drawn with Pillow.

Matches the SVG logo used in the Host/Client web UIs (green plate, white line-art glyph).
Used for the system tray icon and the Windows shortcut .ico file.
"""

from __future__ import annotations

BRAND_GREEN = (23, 138, 71)
BRAND_CHARCOAL = (30, 34, 38)
_SUPERSAMPLE = 4


def hex_to_rgb(color: str, fallback: tuple[int, int, int] = BRAND_GREEN) -> tuple[int, int, int]:
    """Convert '#rrggbb' to an RGB tuple, falling back to the brand green on bad input."""
    value = (color or "").lstrip("#")
    if len(value) != 6:
        return fallback
    try:
        return int(value[0:2], 16), int(value[2:4], 16), int(value[4:6], 16)
    except ValueError:
        return fallback


def render_brand_icon(
    size: int = 256,
    plate: tuple[int, int, int] = BRAND_GREEN,
    glyph: tuple[int, int, int] = (255, 255, 255),
    stroke: float = 1.4,
) -> object:
    """Render the DigiPrint logo as an RGBA Pillow image of ``size`` x ``size`` pixels."""
    from PIL import Image, ImageDraw

    s = size * _SUPERSAMPLE
    img = Image.new("RGBA", (s, s), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)
    draw.rounded_rectangle((0, 0, s - 1, s - 1), radius=int(s * 0.22), fill=plate + (255,))

    # Glyph is authored on a 24-unit grid (x 1.5..21.5, y 4..19); centre it on the plate.
    k = 0.70 * s / 20.0
    ox = s / 2 - 11.5 * k
    oy = s / 2 - 11.5 * k
    w = max(1, int(round(stroke * k)))

    def p(x: float, y: float) -> tuple[float, float]:
        return ox + x * k, oy + y * k

    def box(x0: float, y0: float, x1: float, y1: float) -> tuple[float, float, float, float]:
        ax, ay = p(x0, y0)
        bx, by = p(x1, y1)
        return ax, ay, bx, by

    col = glyph + (255,)
    r = int(1.2 * k)
    draw.rounded_rectangle(box(1.5, 4, 11.5, 11.5), radius=r, outline=col, width=w)  # Host PC monitor
    draw.line([p(6.5, 11.5), p(6.5, 14)], fill=col, width=w)  # stand
    draw.line([p(4, 14), p(9, 14)], fill=col, width=w)  # base
    draw.line([p(14.5, 11.5), p(14.5, 8), p(19.5, 8), p(19.5, 11.5)], fill=col, width=w, joint="curve")  # paper in
    draw.rounded_rectangle(box(12.5, 11.5, 21.5, 17), radius=r, outline=col, width=w)  # printer body
    draw.rectangle(box(14.5, 15.2, 19.5, 19), outline=col, width=w)  # paper out
    draw.rounded_rectangle(box(9.3, 12.9, 11.5, 15.1), radius=int(0.45 * k), fill=col)  # USB plug
    draw.line([p(11.4, 14), p(12.5, 14)], fill=col, width=w)  # USB cable

    return img.resize((size, size), Image.LANCZOS)
