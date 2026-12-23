"""Показать эффекты на карте без гирлянды: лист кадров .jpg или анимация .gif.

    python simulate.py out.jpg [эффекты...]      python simulate.py out.gif plasma fire snake
Нужны numpy, scipy, pillow.
"""
import colorsys
import os
import random
import sys

import numpy as np
from PIL import Image, ImageDraw, ImageFont
from scipy.ndimage import gaussian_filter

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "custom_components", "tree_fx"))
import effects as E  # noqa: E402

W, H = 150, 250
SEEN = [m for m in E.MAP if m["z"] > -0.06]


def draw(cols, dark):
    im = np.zeros((H, W, 3), np.float32)
    for m in SEEN:
        i = m["id"] - 1
        if i >= 150:
            if dark:
                continue
            i -= 150  # верх повторяет низ
        h, s, v = cols[i]
        x, y = int(W / 2 + m["x"] * 225), int(H - 14 - m["h"] * 225)
        im[y - 1:y + 2, x - 1:x + 2] = np.array(colorsys.hsv_to_rgb(h / 360, s / 100, 1)) * 255 * (v / 100) ** .7 * (1 if m["z"] > 0 else .4)
    im = im + gaussian_filter(im, (2, 2, 0)) * 2 + gaussian_filter(im, (8, 8, 0)) * 5
    return Image.fromarray(np.clip(im, 0, 255).astype(np.uint8))


def label(im, xy, text):
    try:
        font = ImageFont.truetype("arial.ttf", 15)
    except OSError:
        font = ImageFont.load_default(15)
    ImageDraw.Draw(im).text(xy, text, font=font, fill="white")


out, keys = sys.argv[1], sys.argv[2:] or list(E.EFFECTS)
random.seed(4)
gens = [(E.EFFECTS[k][0], E.EFFECTS[k][1](E.Ctx(12)), E.EFFECTS[k][2]) for k in keys]
if out.endswith(".gif"):
    per = min(6, len(gens))
    rows = -(-len(gens) // per)
    seq = []
    for n in range(24 + 48):
        im = Image.new("RGB", (W * per, (H + 22) * rows))
        for i, (name, g, dark) in enumerate(gens):
            cols = next(g)
            if n >= 24:
                im.paste(draw(cols, dark), (i % per * W, i // per * (H + 22) + 22))
                label(im, (i % per * W + 6, i // per * (H + 22) + 2), name)
        if n >= 24:
            seq.append(im.quantize(256, dither=Image.Dither.NONE))
    seq[0].save(out, save_all=True, append_images=seq[1:], duration=83, loop=0, optimize=True)
else:
    sheet = Image.new("RGB", (W * 12 + 12, -(-len(gens) // 2) * (H + 26)))
    for i, (name, g, dark) in enumerate(gens):
        ox, oy = i % 2 * (W * 6 + 12), i // 2 * (H + 26)
        label(sheet, (ox + 6, oy + 2), name + ("  (верх погашен)" if dark else ""))
        for n in range(171):
            cols = next(g)
            if n in (20, 45, 70, 95, 120, 170):
                sheet.paste(draw(cols, dark), (ox + (20, 45, 70, 95, 120, 170).index(n) * W, oy + 22))
    sheet.save(out, quality=88)
print(out)
