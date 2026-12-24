"""Перекраска эффектов: оттенки эффекта -> цвета набора. Яркость не трогаем, белые блики остаются белыми."""
from __future__ import annotations

import colorsys

AUTO, OWN = "auto", "own"
# ключ: (название, цвета (hue, sat)). Последний цвет достаётся фону и украшению «Золото»
PALETTES = {
    AUTO: ("Как задумано", None),
    "xmas": ("Новогодние", [(0, 100), (120, 100), (42, 85)]),
    "ice": ("Лёд", [(190, 100), (215, 25), (228, 100)]),
    "gold": ("Золото", [(42, 85), (22, 100), (45, 35)]),
    "berry": ("Ягоды", [(345, 100), (285, 100), (320, 60)]),
    "neon": ("Неон", [(315, 100), (180, 100), (265, 100)]),
    "forest": ("Лес", [(120, 100), (75, 100), (160, 100)]),
    OWN: ("Свои цвета", None),
}
FIXED = {"level", "day"}  # здесь цвет несёт смысл: расход и время суток

# Как читать оттенки эффекта.
# список опорных оттенков: ближайший по кругу -> цвет с тем же номером, для отдельных предметов;
# (начало, размах): плавный переход по всем цветам; иначе весь круг: плавно или ("step") без смешивания
STEP = "step"
HUES = {
    "ball": [0, 45, 120, 310], "balls": [0, 120, 225], "train": [0, 45, 120], "swing": [150, 5], "meeting": [42, 330, 190, 120, 280],
    "santa": [0, 45], "fireflies": [56, 130], "spheres": [0, 120, 240], "countdown": [190, 0], "candy": [0], "storm": [218],
    "matrix": [125], "heartbeat": [352], "lighthouse": [45], "snowfall": [215], "hourglass": [42],
    "fire": (0, 48), "water": (190, 52), "aurora": (115, 200), "lava": (8, 32), "timer": (40, 150),
    "salute": STEP, "rocket": STEP, "ripple": STEP, "music_pulse": STEP, "contagion": STEP,
    "d_candy": [0], "d_sky": [220], "d_embers": (0, 42), "d_sweets": [0, 45, 120, 195, 285], "d_forest": [125, 0],
}  # fmt: skip
WHITE_TOO = {"candy", "d_candy"}  # белые полосы тоже красим, во второй цвет
BACK = {222, 225, 230, 265, 285}  # оттенки тёмного фона


def _mix(pal: list, x: float) -> tuple[int, int]:
    """x в долях списка цветов; между соседними смешиваем."""
    n = len(pal)
    i, f = int(x) % n, x % 1
    if f < 0.02:
        return pal[i]
    a, b = (colorsys.hsv_to_rgb(h / 360, s / 100, 1) for h, s in (pal[i], pal[(i + 1) % n]))
    h, s, _ = colorsys.rgb_to_hsv(*(p + (q - p) * f for p, q in zip(a, b)))
    return int(h * 360) % 360, int(s * 100)


def _place(rule, h: int, pal: list) -> tuple[int, int]:
    n = len(pal)
    if isinstance(rule, list):
        return pal[min(range(len(rule)), key=lambda k: abs((h - rule[k] + 180) % 360 - 180)) % n]
    if isinstance(rule, tuple):
        d = (h - rule[0]) % 360
        if d > rule[1]:  # вне диапазона: к ближнему краю
            d = rule[1] if d - rule[1] < 360 - d else 0
        return _mix(pal, d / rule[1] * (n - 1))
    if rule == STEP:
        return pal[int(h / 360 * n) % n]
    return _mix(pal, h / 360 * n)


def paint(key: str, cols: list, pal: list | None) -> list:
    if not pal or key in FIXED:
        return cols
    rule, memo, out = HUES.get(key), {}, []
    # мяч не должен быть цвета фона и украшения, иначе за ним не уследить
    main = pal[:-1] if key == "ball" or (key == "balls" and len(pal) > 2) else pal
    for h, s, v in cols:
        if key == "snake" and (h, s, v) == (0, 100, 100):
            out.append((0, 0, 100))  # еда белая, чтобы не слилась со змейкой
            continue
        if not v or (s < 30 and key not in WHITE_TOO):
            out.append((h, s, v))
            continue
        if s < 30:
            out.append((*pal[1 % len(pal)], v))
            continue
        k = (h, v <= 9 and h in BACK)
        if k not in memo:
            memo[k] = pal[-1] if k[1] else _place(rule, h, main)
        a, b = memo[k]
        out.append((a, b * s // 100, v))
    return out
