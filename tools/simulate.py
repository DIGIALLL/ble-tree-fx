"""Показать эффекты на карте без гирлянды: лист кадров .jpg или анимация .gif.

    python simulate.py out.jpg [эффекты...]      python simulate.py out.gif plasma fire snake
--crown=auto|gold|echo|full|off: оформление верхушки. --hide: до макушки, лампочки 1-50 убраны.
--palette=xmas|ice|gold|berry|neon|forest: другие цвета.
Нужны numpy, scipy, pillow.
"""
import colorsys
import os
import random
import sys
import time

import numpy as np
from PIL import Image, ImageDraw, ImageFont
from scipy.ndimage import gaussian_filter

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "custom_components", "tree_fx"))
import effects as E  # noqa: E402
from palette import PALETTES  # noqa: E402

W, H = 150, 250
SEEN = [m for m in E.MAP if m["z"] > -0.06]


def draw(cols, dark):
    im = np.zeros((H, W, 3), np.float32)
    lamps = E.physical(cols, dark)
    for m in SEEN:
        if HIDE and m["id"] <= 50:
            continue
        h, s, v = lamps[m["id"] - 1]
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


HIDE = "--hide" in sys.argv  # как будет, если лампочки 1-50 убрать с ёлки
PAL = next((PALETTES[q[10:]][1] for q in sys.argv if q.startswith("--palette=")), None)
CROWN = "full" if HIDE else next((q[8:] for q in sys.argv if q.startswith("--crown=")), "auto")
sys.argv = [q for q in sys.argv if not q.startswith("--")]
out, keys = sys.argv[1], sys.argv[2:] or [*E.EFFECTS, *E.DRAWINGS]
random.seed(4)
ctx = E.Ctx(12)
ctx.pal = PAL


def make(k):
    if k in E.DRAWINGS:
        return E.DRAWINGS[k][0] + " *", E.preview_drawing(k)(ctx), False
    style = E.crown_for(k, CROWN)
    return E.EFFECTS[k][0], E.dress(k, E.EFFECTS[k][1](ctx), style, ctx), style == "off"


def fake_sound(n):
    """Ритм 120 ударов в минуту для музыкальных эффектов."""
    t = n / 12 % 0.5
    ctx.beat += t < 1 / 24
    ctx.heard = time.monotonic()
    ctx.bands = [max(0.1, (1 - k / 11) * np.exp(-t * (3 + k)) + 0.12 * np.sin(n / 5 + k)) for k in range(8)]


gens = [make(k) for k in keys]
if out.endswith(".gif"):
    per = min(6, len(gens))
    rows = -(-len(gens) // per)
    seq = []
    for n in range(24 + 48):
        fake_sound(n)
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
            fake_sound(n)
            cols = next(g)
            if n in (20, 45, 70, 95, 120, 170):
                sheet.paste(draw(cols, dark), (ox + (20, 45, 70, 95, 120, 170).index(n) * W, oy + 22))
    sheet.save(out, quality=88)
print(out)
