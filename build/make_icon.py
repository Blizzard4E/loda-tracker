"""Draws the Loda Tracker icon: an orange box with short blue tape on a soft dark tile.
python build/make_icon.py  ->  build/icon-1024.png, build/icon.icns (Mac), build/icon.ico (Windows)"""
import os, subprocess, sys
from PIL import Image, ImageDraw

HERE = os.path.dirname(os.path.abspath(__file__))
S = 1024
BOX = (240, 136, 62)      # the app's orange accent, #f0883e
TAPE = (62, 159, 240)     # blue from the tag palette, #3e9ff0
TILE_TOP, TILE_BOTTOM = (58, 58, 56), (34, 34, 33)   # soft top-to-bottom shading, like Blender's tile


def shade(c, f):
    return tuple(max(0, min(255, round(v * f))) for v in c[:3]) + (255,)


def draw(size=S):
    im = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    # tile: vertical gradient clipped to a rounded square
    grad = Image.new("RGBA", (S, S))
    gd = ImageDraw.Draw(grad)
    for y in range(S):
        f = y / (S - 1)
        gd.line([(0, y), (S, y)], fill=tuple(round(a + (b - a) * f) for a, b in zip(TILE_TOP, TILE_BOTTOM)) + (255,))
    mask = Image.new("L", (S, S), 0)
    ImageDraw.Draw(mask).rounded_rectangle([100, 100, 924, 924], radius=185, fill=255)
    im.paste(grad, (0, 0), mask)
    d = ImageDraw.Draw(im)
    d.rounded_rectangle([100, 100, 924, 924], radius=185, outline=(70, 70, 67, 255), width=4)

    cx, cy, w, h = 512, 560, 270, 300
    top = [(cx, cy - h), (cx + w, cy - h + w * 0.5), (cx, cy - h + w), (cx - w, cy - h + w * 0.5)]
    left = [(cx - w, cy - h + w * 0.5), (cx, cy - h + w), (cx, cy + w), (cx - w, cy + w * 0.5)]
    right = [(cx, cy - h + w), (cx + w, cy - h + w * 0.5), (cx + w, cy + w * 0.5), (cx, cy + w)]
    d.polygon(top, fill=shade(BOX, 1.10))
    d.polygon(left, fill=BOX + (255,))
    d.polygon(right, fill=shade(BOX, 0.80))

    def lerp(p, q, f):
        return (p[0] + (q[0] - p[0]) * f, p[1] + (q[1] - p[1]) * f)
    t = 0.075
    a1, a2 = lerp(top[3], top[0], 0.5 - t), lerp(top[3], top[0], 0.5 + t)
    b1, b2 = lerp(top[2], top[1], 0.5 - t), lerp(top[2], top[1], 0.5 + t)
    d.polygon([a1, a2, b2, b1], fill=TAPE + (255,))
    tab = 95  # tape folds a short way down the side
    d.polygon([b1, b2, (b2[0], b2[1] + tab), (b1[0], b1[1] + tab)], fill=shade(TAPE, 0.78))
    return im


if __name__ == "__main__":
    im = draw()
    im.save(os.path.join(HERE, "icon-1024.png"))
    if "--preview" in sys.argv:
        sys.exit()
    iconset = os.path.join(HERE, "icon.iconset")
    os.makedirs(iconset, exist_ok=True)
    for s in (16, 32, 64, 128, 256, 512):
        im.resize((s, s), Image.LANCZOS).save(f"{iconset}/icon_{s}x{s}.png")
        im.resize((s * 2, s * 2), Image.LANCZOS).save(f"{iconset}/icon_{s}x{s}@2x.png")
    if sys.platform == "darwin":
        subprocess.run(["iconutil", "-c", "icns", iconset, "-o", os.path.join(HERE, "icon.icns")], check=True)
    im.save(os.path.join(HERE, "icon.ico"), sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)])
    print("icon written")
