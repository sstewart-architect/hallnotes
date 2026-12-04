#!/usr/bin/env python3
# Hallnotes - mastering live acoustic recordings
# Copyright (C) 2026 Scott Allen Stewart
# SPDX-License-Identifier: GPL-3.0-or-later
"""Draw the app icon: the bronze "H" of the page's tab icon (Georgia Bold, #9c8056) on the app's dark background.

    python tools/make_icon.py [--preview out.png]

Writes packaging/hallnotes.icns (all the sizes macOS uses), which packaging/hallnotes.spec puts in the app. The
shape follows Apple's macOS icon grid: an 824 px rounded square on a 1024 px canvas, with room for the shadow.
Needs Pillow (installed with matplotlib), macOS's Georgia and iconutil. The .icns is committed, so building the
app doesn't run this.
"""
import argparse
import subprocess
import tempfile
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter, ImageFont

ROOT = Path(__file__).resolve().parents[1]
FONT = Path("/System/Library/Fonts/Supplemental/Georgia Bold.ttf")   # the tab icon's font-family: Georgia, bold
BG, SURFACE, LINE = (0x1c, 0x1a, 0x18), (0x25, 0x22, 0x20), (0x3a, 0x35, 0x30)   # style.css --bg, --surface, --line
BRONZE = (0x9c, 0x80, 0x56)                                                       # --accent, the tab icon's fill


def draw(size=1024):
    k = 4                                    # drawn 4x larger, then reduced: smooth edges
    S = size * k
    body, radius = 824 * S // 1024, 185 * S // 1024
    x0 = (S - body) // 2
    y0 = x0 - 6 * k                          # a little above centre, so the shadow below balances it
    img = Image.new("RGBA", (S, S), (0, 0, 0, 0))

    shadow = Image.new("RGBA", (S, S), (0, 0, 0, 0))   # Apple's grid leaves room for a soft drop shadow
    ImageDraw.Draw(shadow).rounded_rectangle((x0, y0 + 12 * k, x0 + body, y0 + body + 12 * k), radius, fill=(0, 0, 0, 110))
    img.alpha_composite(shadow.filter(ImageFilter.GaussianBlur(14 * k)))

    tile = Image.new("RGBA", (S, S), (0, 0, 0, 0))   # the dark tile, a touch lighter at the top like the panels
    grad = Image.new("RGBA", (1, body), (0, 0, 0, 0))
    for y in range(body):
        t = y / (body - 1)
        grad.putpixel((0, y), tuple(round(SURFACE[i] * (1 - t) + BG[i] * t) for i in range(3)) + (255,))
    mask = Image.new("L", (S, S), 0)
    ImageDraw.Draw(mask).rounded_rectangle((x0, y0, x0 + body, y0 + body), radius, fill=255)
    tile.paste(grad.resize((body, body)), (x0, y0))
    img.paste(tile, (0, 0), mask)
    ImageDraw.Draw(img).rounded_rectangle((x0, y0, x0 + body, y0 + body), radius, outline=LINE + (255,), width=3 * k)

    font = ImageFont.truetype(str(FONT), 560 * S // 1024)   # as in the tab icon: the H about 2/3 of the tile
    d = ImageDraw.Draw(img)
    text = "H"
    l, t, r, b = d.textbbox((0, 0), text, font=font)
    cx, cy = x0 + body / 2, y0 + body / 2
    d.text((cx - (l + r) / 2, cy - (t + b) / 2), text, font=font, fill=BRONZE + (255,))
    return img.resize((size, size), Image.LANCZOS)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--preview", help="also write a PNG preview here")
    args = ap.parse_args()
    big = draw()
    if args.preview:
        big.save(args.preview)
    with tempfile.TemporaryDirectory() as d:
        iconset = Path(d) / "hallnotes.iconset"
        iconset.mkdir()
        for px in (16, 32, 128, 256, 512):
            big.resize((px, px), Image.LANCZOS).save(iconset / f"icon_{px}x{px}.png")
            big.resize((px * 2, px * 2), Image.LANCZOS).save(iconset / f"icon_{px}x{px}@2x.png")
        out = ROOT / "packaging" / "hallnotes.icns"
        subprocess.run(["iconutil", "-c", "icns", str(iconset), "-o", str(out)], check=True)
    print(f"wrote {out.relative_to(ROOT)} ({out.stat().st_size // 1024} KB)")


if __name__ == "__main__":
    main()
