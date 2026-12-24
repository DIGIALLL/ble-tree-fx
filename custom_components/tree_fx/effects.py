"""Эффекты для ёлки: 150 независимых лампочек, 151-200 повторяют 1-50.

Эффект = генератор, каждый next() отдаёт 150 цветов (hue 0-359, sat 0-100, val 0-100).
c.dt - шаг времени с учётом скорости. Верхушкой занимается dress().
"""
from __future__ import annotations

import json
import math
import os
import random
import time

try:
    from .palette import FIXED, paint
except ImportError:  # tools/simulate.py берёт файл без пакета
    from palette import FIXED, paint

pi, tau, sin, cos = math.pi, math.tau, math.sin, math.cos
with open(os.path.join(os.path.dirname(__file__), "treemap.json"), encoding="utf-8") as _f:
    MAP = json.load(_f)
OFF = (0, 0, 0)
N = range(150)
VIS = N  # ячейки, где виден сюжет: в раскладке mid первые 50 заняты украшением
FULL = False
X: list[float] = []
Y: list[float] = []
Z: list[float] = []
A: list[float] = []
TOP = 0.67


def set_geometry(kind: str) -> None:
    """На какие лампочки ложится эффект.

    low: 1-150, верх повторяет низ или погашен.
    full: 51-200 до самой макушки, а лампочки 1-50 (у вилки) повторяют верх.
    mid: сюжет сжат в лампочки 51-150, ячейки 0-49 достаются паре «верх + низ».
    """
    global FULL, VIS, X, Y, Z, A, TOP
    FULL = kind == "full"
    VIS = range(50, 150) if kind == "mid" else N
    TOP = 1.0 if FULL else 0.67
    X, Y, Z, A = GEOM[kind]


def _geometry(kind: str) -> tuple:
    pts = MAP[50:200] if kind == "full" else MAP[:150]
    if kind == "mid":
        lo, hi = min(m["h"] for m in pts[50:]), max(m["h"] for m in pts[50:])
        ys = [(m["h"] - lo) / (hi - lo) * 0.67 for m in pts]
        ks = [rad(max(0.0, y)) / rad(m["h"]) for y, m in zip(ys, pts)]
    else:
        lo = min(m["h"] for m in pts) if kind == "full" else 0.0
        ks = [1 / (1 - lo)] * 150  # конус подобен сам себе: растягиваем его на 0..1
        ys = [(m["h"] - lo) * ks[0] for m in pts]
    return [m["x"] * k for m, k in zip(pts, ks)], ys, [m["z"] * k for m, k in zip(pts, ks)], [m["ang"] for m in pts]


def physical(cols: list, dark: bool) -> list:
    """Что увидит глаз: 200 лампочек по проводу из 150 ячеек кадра."""
    return cols + ([OFF] * 50 if dark else cols[:50])


class Ctx:
    """Настройки, которые эффект читает на каждом шаге."""

    def __init__(self, fps: float = 12.0) -> None:
        self.fps = fps
        self.speed = 1.0
        self.pal: list | None = None  # цвета вместо задуманных, см. palette.py
        self.bands: list[float] = [0.0] * 8  # громкость по частотам, 0..1
        self.beat = 0  # счётчик ударов
        self.heard = -99.0  # когда пришёл последний звук

    def sound(self) -> list[float]:
        """Полосы; если звука нет больше 2 с, тихая волна, чтобы ёлка не гасла."""
        now = time.monotonic()
        if now - self.heard < 2:
            return self.bands
        return [0.16 + 0.1 * sin(now * 1.3 + k * 0.8) for k in range(8)]

    @property
    def dt(self) -> float:
        return self.speed / self.fps


def clip(v: float) -> float:
    return 0.0 if v < 0 else 1.0 if v > 1 else v


def rad(h: float) -> float:
    return max(0.03, 0.262 * (1 - h))


def col(h: float, s: float, v: float) -> tuple[int, int, int]:
    return int(h) % 360, int(100 * clip(s)), int(100 * clip(v))


GEOM = {k: _geometry(k) for k in ("low", "full", "mid")}
set_geometry("low")


def adiff(a: float, b: float) -> float:
    return (a - b + pi) % tau - pi


def dist(i: int, x: float, y: float, z: float) -> float:
    return math.sqrt((X[i] - x) ** 2 + (Y[i] - y) ** 2 + (Z[i] - z) ** 2)


def ball(c):
    x, h, vx, vh, n, tr = -0.05, 0.6, 0.17, 0.0, 0, []
    while True:
        for _ in range(4):
            d = c.dt / 4
            vh -= 0.75 * d
            x += vx * d
            h += vh * d
            if h < 0.09:
                h, vh, n = 0.09, 0.86, n + 1
            w = max(0.02, rad(h) - 0.045)
            if abs(x) > w:
                x = math.copysign(w, x)
                vx = -math.copysign(0.17, x)
            if h > min(TOP, 0.8) - 0.04:
                h, vh = min(TOP, 0.8) - 0.04, -abs(vh) * 0.5
        hue = (0, 45, 120, 310)[n % 4]  # без синего: это цвет фона
        tr = (tr + [(x, h)])[-5:]
        o = []
        for i in N:
            b = 0.0
            if Z[i] > -0.03:
                for a, (u, v) in enumerate(reversed(tr)):
                    b = max(b, clip(1.5 - math.hypot(X[i] - u, Y[i] - v) / 0.062) * (1 if a == 0 else 0.3 * 0.7**a))
            o.append(col(hue, 1, b) if b > 0.06 else (225, 100, 3))
        yield o


def water(c):
    t = 0.0
    while True:
        t += c.dt
        q = t % 26
        lv = (min(0.56, 0.03 + q * 0.062) if q < 22 else 0.56 - (q - 22) * 0.14) * (1.5 if FULL else 1)
        am = 0.09 * sin(t * 0.9) ** 2 + 0.03
        o = []
        for i in N:
            d = lv + am * sin(t * 3.1) * X[i] / 0.15 + 0.02 * sin(t * 5 + A[i] * 2) - Y[i]
            o.append(OFF if d < 0 else (190, 25, 100) if d < 0.05 else col(195 + min(45, d * 110), 1, max(0.16, 0.7 - d * 1.1)))
        yield o


def salute(c):
    while True:
        a, hc, hue = random.uniform(0.9, 2.2), random.uniform(0.42, 0.56), random.randrange(360)
        cx, cz, t = rad(hc) * cos(a), rad(hc) * sin(a), 0.0
        while t < 0.85:
            t += c.dt
            y = hc * min(1, t / 0.8) ** 0.8
            yield [col(40, 0.4, 1.5 - dist(i, cx, y, cz) / 0.08) for i in N]
        t = 0.0
        while t < 2.3:
            t += c.dt
            r, f, o = 0.42 * (1 - math.exp(-t * 2.0)), clip(1 - t * 3), []
            for i in N:
                d = dist(i, cx, hc - 0.05 * t * t, cz)
                k = clip(1.3 - abs(d - r) / 0.1) * math.exp(-t * 0.7)
                if d < r:
                    k = max(k, 0.6 * math.exp(-t * 0.9) * random.random())
                o.append(col(hue, 1 - f, max(k, f if d < 0.2 else 0)))
            yield o


def lava(c):
    b = [[random.random() * tau, random.uniform(-0.1, 0.9), random.uniform(0.05, 0.12), random.uniform(0.10, 0.15)] for _ in range(6)]
    t = 0.0
    while True:
        t += c.dt
        for q in b:
            q[1] += q[2] * c.dt
            q[0] += 0.12 * c.dt
            if q[1] > 1.1:
                q[0], q[1], q[2] = random.random() * tau, -0.15, random.uniform(0.05, 0.12)
        o = []
        for i in N:
            f = 0.0
            for a, y, _, r in b:
                rr = rad(clip(y)) * 0.9
                d2 = (X[i] - rr * cos(a)) ** 2 + (Z[i] - rr * sin(a)) ** 2 + (Y[i] - y) ** 2
                f += r * r / (d2 + 0.002)
            k = clip((f - 0.75) * 1.6)
            o.append(col(8 + 30 * clip(f / 3), 1, 0.25 + 0.75 * k) if k > 0 else col(285, 1, 0.07))
        yield o


def storm(c):
    v, drops, t, nxt, bolt, fl = [0.0] * 150, [], 0.0, 2.0, [], 0.0
    while True:
        t += c.dt
        k = math.exp(-5 * c.dt)
        v = [q * k for q in v]
        if random.random() < 9 * c.dt:
            drops.append([random.random() * tau, 1.0])
        for d in drops:
            y1 = d[1]
            d[1] -= 0.6 * c.dt
            for i in N:
                if d[1] - 0.03 < Y[i] < y1 + 0.03 and abs(adiff(A[i], d[0])) < 0.45:
                    v[i] = 1.0
        drops = [d for d in drops if d[1] > 0]
        if t > nxt:
            nxt, fl, a, bolt = t + random.uniform(5, 11), 1.0, random.uniform(0.9, 2.2), []
            y = 1.0
            while y > 0:
                bolt.append((a, y))
                a += random.uniform(-0.5, 0.5)
                y -= 0.05
        o = []
        for i in N:
            b = fl > 0.25 and any(abs(Y[i] - y) < 0.05 and abs(adiff(A[i], a)) < 0.4 for a, y in bolt)
            if b:
                o.append((210, 5, 100))
            else:
                o.append(col(218, 0.9 - 0.6 * fl, max(0.05 + 0.3 * fl, 0.75 * v[i])))
        fl *= math.exp(-4.5 * c.dt)
        yield o


def day(c):
    t = 0.0
    star = [random.random() * tau for _ in N]
    while True:
        t = (t + c.dt / 40) % 1
        a, up = pi - (t * 2) * pi, sin(t * tau)
        sx, sy = 0.2 * cos(a), 0.08 + 0.5 * max(0, up)
        o = []
        for i in N:
            if t < 0.5:
                d = math.hypot(X[i] - sx * rad(sy) / 0.2, Y[i] - sy) if Z[i] > -0.05 else 9
                k, dawn = clip(1.5 - d / 0.085), clip(1 - up * 1.7)
                if k > 0.1:
                    o.append(col(48 - 30 * dawn, 0.85, k))
                else:
                    # рассвет и небо разного цвета: переход через темноту, а не через зелёный
                    if dawn > 0.45:
                        o.append(col(8 + 32 * Y[i], 0.95, 0.12 + 0.5 * (dawn - 0.45) * clip(1.3 - Y[i])))
                    else:
                        o.append(col(205, 0.85, 0.12 + 0.18 * (1 - dawn / 0.45)))
            else:
                n = clip(-up * 2.5)
                tw = max(0, sin(star[i] + t * 160)) ** 6
                s = n * tw * (i % 3 == 0)
                o.append(col(232, 1 - 0.9 * s, max(0.07, s) + 0.12 * (1 - n) * clip(1 - Y[i])))
        yield o


def candy(c):
    t = 0.0
    while True:
        t += c.dt
        yield [(0, 100, 100) if (A[i] / tau + Y[i] * 2.2 - t * 0.3) % 1 < 0.5 else (0, 0, 65) for i in N]


def plasma(c):
    t = random.random() * 50
    while True:
        t += c.dt * 0.8
        o = []
        for i in N:
            x, y, z = X[i] * 9, Y[i] * 6, Z[i] * 9
            f = sin(x + t) + sin(y - t * 1.3) + sin((x + y + z) * 0.7 + t * 0.7) + sin(math.sqrt((x - sin(t)) ** 2 + (y - 3) ** 2 + z * z) * 1.4 - t * 1.6)
            o.append(col(f * 62 + t * 14, 1, 0.55 + 0.45 * sin(f * 2.2)))
        yield o


def plane(c):
    t, hue = 0.0, 0.0
    while True:
        t += c.dt
        hue += 9 * c.dt
        n = (cos(t * 0.9) * sin(t * 0.53), cos(t * 0.53), sin(t * 0.9) * sin(t * 0.53))
        o = []
        for i in N:
            d = X[i] * n[0] * 1.8 + (Y[i] - 0.38) * n[1] + Z[i] * n[2] * 1.8
            o.append((0, 0, 100) if abs(d) < 0.03 else col(hue if d > 0 else hue + 180, 1, 0.6))
        yield o


def contagion(c):
    near = [sorted((j for j in N if j != i), key=lambda j: dist(i, X[j], Y[j], Z[j]))[:6] for i in N]
    cur, hue = [240] * 150, 240
    while True:
        hue = (hue + (180 if c.pal and len(c.pal) == 2 else random.randrange(120, 200))) % 360
        s = random.randrange(150)
        inf, new = {s}, {s: 1.0}
        while len(inf) < 150:
            for i in list(inf):
                for j in near[i]:
                    if j not in inf and random.random() < 0.9 * c.dt:
                        inf.add(j)
                        new[j] = 1.0
            if random.random() < 0.25 * c.dt:
                inf.add(random.choice([i for i in N if i not in inf] or [0]))
            new = {i: v * math.exp(-4 * c.dt) for i, v in new.items() if v > 0.03}
            yield [col(hue if i in inf else cur[i], 1 - new.get(i, 0), 0.5 + 0.5 * new.get(i, 0)) for i in N]
        cur = [hue] * 150
        t = 0.0
        while t < 1:
            t += c.dt
            yield [col(hue, 1, 0.5) for _ in N]


def santa(c):
    t = 0.0
    while True:
        t += c.dt
        o = []
        for i in N:
            y = Y[i] + 0.015 * sin(A[i] * 3 + t)
            tw = 0.75 + 0.25 * sin(t * 4 + i * 2.4)
            if y < 0.11:
                o.append(col(0, 0, tw))
            elif 0.27 < y < 0.36:
                buckle = abs(adiff(A[i], t * 0.8)) < 0.5
                o.append((45, 100, 100) if buckle else (0, 0, 0))
            else:
                o.append(col(0, 1, 0.55 + 0.25 * tw))
        yield o


def collider(c):
    v, hh = [0.0] * 150, [0] * 150
    while True:
        a, b, sp = float(VIS[0]), 149.0, 12.0
        while a < b:
            sp += 16 * c.dt
            a += sp * c.dt
            b -= sp * c.dt
            k = math.exp(-3.5 * c.dt)
            v = [q * k for q in v]
            for i in N:
                if 0 <= a - i < sp * c.dt + 1.5:
                    v[i], hh[i] = 1.0, 190
                if 0 <= i - b < sp * c.dt + 1.5:
                    v[i], hh[i] = 1.0, 325
            yield [col(hh[i], 1 - 0.7 * v[i] ** 4, v[i]) for i in N]
        m, t = min(149, int(a)), 0.0
        while t < 2:
            t += c.dt
            o = []
            for i in N:
                d = dist(i, X[m], Y[m], Z[m])
                k = clip(1 - abs(d - t * 0.5) / 0.08) * clip(1.6 - t * 0.8)
                o.append(col(d * 300 + 40, clip(t * 3), max(k, clip(1 - t * 2) * clip(1.4 - d * 3))))
            yield o
        v = [0.0] * 150


def fireflies(c):
    f = [[random.random() * tau, random.uniform(0.05, 0.95), random.uniform(-0.5, 0.5), random.random() * tau, random.uniform(0.7, 1.6)] for _ in range(16)]
    t = 0.0
    while True:
        t += c.dt
        for q in f:
            q[2] = max(-0.7, min(0.7, q[2] + random.uniform(-1.2, 1.2) * c.dt))
            q[0] += q[2] * c.dt
            q[1] = 0.03 + 0.92 * clip((q[1] - 0.03) / 0.92 + 0.06 * sin(t * 0.7 + q[3]) * c.dt * 2)
        o = []
        for i in N:
            b = 0.0
            for a, y, _, ph, w in f:
                r = rad(y)
                b = max(b, clip(1.5 - dist(i, r * cos(a), y, r * sin(a)) / 0.075) * (0.5 + 0.5 * sin(t * w * 2 + ph)) ** 1.5)
            o.append(col(62 - 12 * b, 0.95, b) if b > 0.08 else col(130, 1, 0.04))
        yield o


def lighthouse(c):
    t = 0.0
    while True:
        t += c.dt
        o = []
        for i in N:
            q = ((t * 1.5 - A[i]) % tau) / tau
            b = clip(1 - q * 1.7) ** 3
            o.append(col(45, 0.15 + 0.85 * clip(q * 6), b) if b > 0.06 else col(225, 1, 0.06))
        yield o


def snake(c):
    near = [sorted((j for j in VIS if j != i), key=lambda j: dist(i, X[j], Y[j], Z[j]))[:7] if i in VIS else [] for i in N]
    while True:
        body, L, food, acc, hue = [random.choice(VIS)], 5, random.choice(VIS), 0.0, 100
        while L < 32:
            acc += c.dt * 9
            while acc >= 1:
                acc -= 1
                opt = [j for j in near[body[-1]] if j not in body[-L:]] or near[body[-1]]
                h = min(opt, key=lambda j: dist(j, X[food], Y[food], Z[food]) + random.random() * 0.03)
                body = (body + [h])[-40:]
                if h == food:
                    L += 3
                    hue += 25
                    food = random.choice([j for j in VIS if j not in body])
            o = [col(230, 1, 0.04) for _ in N]
            o[food] = (0, 100, 100)
            for k, i in enumerate(reversed(body[-L:])):
                o[i] = (60, 20, 100) if k == 0 else col(hue + k * 3, 1, 1 - 0.75 * k / L)
            yield o
        t = 0.0
        while t < 2:  # победа: радужная волна снизу вверх
            t += c.dt
            yield [col(hue + 240 * Y[i], 1, max(0.05, 1 - abs(Y[i] - t * 0.6 + 0.15) / 0.3)) for i in N]


def heartbeat(c):
    t = 0.0
    while True:
        t = (t + c.dt) % 2.0
        o = []
        for i in N:
            d = dist(i, 0, 0.38, 0)
            v = 0.10
            for t0, amp in ((0.0, 1.0), (0.5, 0.75)):
                q = t - t0 - d * 0.55
                if q > 0:
                    v = max(v, amp * min(1, q / 0.25) * math.exp(-q * 2.6))
            o.append(col(352, 1 - 0.35 * clip(v * 3 - 2.2), v))
        yield o


def fire(c):
    t, sp = 0.0, []
    while True:
        t += c.dt
        if random.random() < 3.5 * c.dt:
            sp.append([random.random() * tau, 0.35])
        for s in sp:
            s[1] += 0.45 * c.dt
            s[0] += random.uniform(-1, 1) * c.dt
        sp = [s for s in sp if s[1] < 0.95]
        o = []
        for i in N:
            a, y = A[i], Y[i]
            n = 0.5 + 0.2 * sin(a * 2 + t * 2.1) + 0.17 * sin(a * 3 - t * 3.3 + y * 9) + 0.13 * sin(a * 5 + t * 6 - y * 16)
            k = clip(0.35 + n * 0.95 - y * 1.55 + random.uniform(-0.07, 0.07))
            v = k
            if any(abs(y - s) < 0.045 and abs(adiff(a, b)) < 0.35 for b, s in sp):
                o.append((38, 70, 100))
            else:
                o.append(col(48 * k * k, 1 - 0.25 * clip(k * 4 - 3), v ** 1.3))
        yield o


def snowfall(c):
    fl, pile, t = [], 0.0, 0.0
    while True:
        t += c.dt
        if random.random() < 8 * c.dt:
            fl.append([random.random() * tau, 1.02, random.uniform(0.13, 0.24), random.random() * tau])
        for f in fl:
            f[1] -= f[2] * c.dt
            f[0] += 0.5 * sin(t * 1.5 + f[3]) * c.dt
        n = len(fl)
        fl = [f for f in fl if f[1] > pile * 0.9]
        pile = min(0.3, pile + 0.0011 * (n - len(fl)))
        if pile >= 0.3 and t > 70:
            pile, t = 0.0, 0.0
        o = []
        for i in N:
            if Y[i] < pile:
                o.append(col(205, 0.12, 0.6 + 0.12 * sin(i * 3.1 + t * 2)))
                continue
            b = 0.0
            for a, y, _, _ in fl:
                dy = Y[i] - y
                if -0.035 < dy < 0.06:
                    b = max(b, clip(1.4 - abs(adiff(A[i], a)) / 0.35) * (1 if dy < 0.03 else 0.35))
            o.append(col(210, 0.1, b) if b > 0.1 else col(222, 1, 0.09))
        yield o


def aurora(c):
    t = random.random() * 90
    while True:
        t += c.dt * 0.7
        o = []
        for i in N:
            a, y = A[i], Y[i]
            w = 0.36 + 0.14 * sin(a + t * 0.7) + 0.09 * sin(a * 2 - t * 1.1)
            d = y - w
            v = math.exp(-(d / (0.24 if d > 0 else 0.08)) ** 2) * (0.7 + 0.3 * sin(a * 6 + t * 3))
            o.append(col(135 + 160 * clip(d * 3.2) + 20 * sin(t * 0.4), 0.95, max(0.05, v)))
        yield o


def spheres(c):
    t = 0.0
    while True:
        t += c.dt
        q = [(0.16 * cos(t * w + p), 0.38 + 0.27 * sin(t * u + p), 0.16 * sin(t * w + p)) for w, u, p in ((1.0, 0.7, 0), (-0.8, 0.9, 2.1), (1.25, 0.55, 4.2))]
        o = []
        for i in N:
            r, g, b = (clip(1.45 - dist(i, *s) / 0.13) for s in q)
            mx, mn = max(r, g, b), min(r, g, b)
            if mx < 0.05:
                o.append((0, 0, 2))
                continue
            d = (mx - mn) or 1
            h = (g - b) / d % 6 if mx == r else (b - r) / d + 2 if mx == g else (r - g) / d + 4
            o.append(col(h * 60, (mx - mn) / mx, mx))
        yield o


def matrix(c):
    d = [[random.random() * tau, random.random() * 1.6, random.uniform(0.25, 0.55)] for _ in range(11)]
    while True:
        for q in d:
            q[1] -= q[2] * c.dt
            if q[1] < -0.35:
                q[0], q[1], q[2] = random.random() * tau, random.uniform(1, 1.4), random.uniform(0.25, 0.55)
        o = []
        for i in N:
            b, w = 0.03, 0.0
            for a, y, _ in d:
                dy = Y[i] - y
                if abs(adiff(A[i], a)) < 0.33 and -0.03 < dy < 0.32:
                    b = max(b, 1 - dy * 3)
                    w = max(w, 1.0 if dy < 0.035 else 0)
            o.append(col(125, 1 - 0.75 * w, b))
        yield o


def ripple(c):
    w, t, nxt = [], 0.0, 0.0
    while True:
        t += c.dt
        if t > nxt:
            i = random.randrange(150)
            w.append((X[i], Y[i], Z[i], t, random.randrange(360)))
            nxt = t + random.uniform(1.1, 2.0)
        w = [q for q in w if t - q[3] < 3.4]
        o = []
        for i in N:
            v, h = 0.05, 230
            for x, y, z, s, hue in w:
                e = t - s
                k = clip(1 - abs(dist(i, x, y, z) - e * 0.27) / 0.095) * (1 - e / 3.4)
                if k > v:
                    v, h = k, hue
            o.append(col(h, 1, v))
        yield o


def hourglass(c):
    mid, order = TOP / 2, sorted(VIS, key=lambda i: Y[i])
    low = [i for i in order if Y[i] < mid - 0.02]
    high = [i for i in order if Y[i] > mid + 0.02]
    while True:
        t, T = 0.0, 22.0
        while t < T:
            t += c.dt
            q = t / T
            up, dn = set(high[: int(len(high) * (1 - q))]), set(low[: int(len(low) * q)])
            s = [((t * 0.9 + k / 4) % 1) for k in range(4)]
            o = []
            for i in N:
                if i in up or i in dn:
                    o.append(col(40, 0.85, 0.6 + 0.15 * sin(i * 5.0 + t * 3)))
                elif Z[i] > -0.02 and abs(X[i]) < 0.055 and Y[i] < mid + 0.04 and any(abs(Y[i] - mid * (1 - e)) < 0.04 for e in s):
                    o.append((45, 60, 100))
                else:
                    o.append((225, 100, 4))
            yield o
        t = 0.0
        while t < 1.2:
            t += c.dt
            yield [col(40, 0.85, 0.2 + 0.7 * max(0, 1 - abs(Y[i] / TOP - t) / 0.35)) for i in N]  # переворот: волна вверх


def countdown(c, left=None):
    """Полоса растёт последнюю минуту. left() - секунды до полуночи."""
    t0, burst = 60.0, None
    while True:
        s = left() if left else t0
        t0 -= c.dt
        if s > 0:
            lv, beat = TOP * clip(1 - s / 60), (s % 1)
            o = []
            for i in N:
                if Y[i] <= lv:
                    o.append(col(190, 1, 0.55 + 0.15 * beat) if s > 10 else col(0, 1, 0.45 + 0.55 * beat))
                else:
                    o.append(col(225, 1, 0.05 + (0.35 * beat**4 if s <= 10 else 0)))
            yield o
        else:
            burst = burst or salute(c)
            yield next(burst)
            if not left and t0 < -20:
                t0 = 60.0


def balls(c):
    b = [[0.0, 0.15, 0.10, 0.2, 0], [0.05, 0.35, -0.13, 0.1, 120], [-0.05, 0.55, 0.12, -0.2, 225]]
    while True:
        for _ in range(3):
            d = c.dt / 3
            for q in b:
                q[0] += q[2] * d
                q[1] += q[3] * d
                w = max(0.02, rad(q[1]) - 0.045)
                if abs(q[0]) > w:
                    q[0] = math.copysign(w, q[0])
                    q[2] = -math.copysign(max(0.08, abs(q[2])), q[0])
                if not 0.06 < q[1] < min(TOP, 0.8) - 0.05:
                    q[1] = min(max(q[1], 0.06), min(TOP, 0.8) - 0.05)
                    q[3] = math.copysign(max(0.12, abs(q[3])), 0.3 - q[1])
            for m in range(3):
                for n in range(m):
                    p, q = b[m], b[n]
                    dx, dy = p[0] - q[0], p[1] - q[1]
                    r = math.hypot(dx, dy) or 1e-6
                    if r < 0.115:
                        ux, uy = dx / r, dy / r
                        k = (p[2] - q[2]) * ux + (p[3] - q[3]) * uy
                        if k < 0:
                            p[2] -= k * ux
                            p[3] -= k * uy
                            q[2] += k * ux
                            q[3] += k * uy
        o = []
        for i in N:
            v, h = 0.0, 0
            if Z[i] > -0.03:
                for q in b:
                    k = clip(1.5 - math.hypot(X[i] - q[0], Y[i] - q[1]) / 0.06)
                    if k > v:
                        v, h = k, q[4]
            o.append(col(h, 1, v) if v > 0.08 else (265, 80, 3))
        yield o


def rocket(c):
    while True:
        for n in (3, 2, 1):
            t = 0.0
            while t < 1:
                t += c.dt
                yield [col(0 if n > 1 else 40, 1, (1 - t) * 0.9) if abs(Y[i] - 0.17 * n + 0.03) < 0.05 else col(230, 1, 0.04) for i in N]
        y, v, t = 0.08, 0.0, 0.0
        while y < 0.62:
            t += c.dt
            if t > 0.9:
                v += 0.28 * c.dt
                y += v * c.dt
            o = []
            for i in N:
                d, f = Y[i] - y, Z[i] > -0.03
                w = abs(X[i])
                if f and 0 <= d < 0.11 and w < 0.05 * (1.3 - d / 0.11):
                    o.append((0, 0, 100))
                elif f and -0.3 < d < 0 and w < 0.035 - d * 0.18:
                    o.append(col(45 + d * 150, 1, (1 + d * 3) * random.uniform(0.6, 1)))
                elif t < 1.4 and Y[i] < 0.1:
                    o.append(col(30, 0.5, random.uniform(0.2, 0.6)))
                else:
                    o.append((230, 100, 4))
            yield o
        g, t = salute(c), 0.0
        while t < 6.2:
            t += c.dt
            yield next(g)


def level(c, value=None):
    """Столб 0..1: зелёный -> красный. value() читает датчик."""
    t, ph, cur = 0.0, 0.0, 0.1
    while True:
        t += c.dt
        goal = clip(value()) if value else 0.5 + 0.45 * sin(t * 0.5)
        cur += (goal - cur) * min(1, 1.6 * c.dt)
        ph += (0.5 + 2 * cur) * c.dt
        lv = 0.05 + cur * (TOP - 0.05)
        o = []
        for i in N:
            d = lv + 0.012 * sin(A[i] * 3 + t * 3) - Y[i]
            if d < 0:
                o.append(col(225, 1, 0.04))
            else:
                w = clip(1 - abs((Y[i] * 3 - ph) % 1 - 0.5) * 4)
                o.append(col(125 * (1 - clip(Y[i] / TOP * 1.05)), 1, 0.45 + 0.55 * w))
        yield o


def progress(c, frac=None):
    """Таймер: ёлка наполняется, в конце салют. frac() 0..1."""
    t, g = 0.0, None
    while True:
        t += c.dt
        q = frac() if frac else t / 20
        if q >= 1:
            g = g or salute(c)
            yield next(g)
            continue
        lv = max(0.02, TOP * q)
        yield [col(190 - 150 * q, 1, 0.5 + 0.12 * sin(i + t * 2)) if Y[i] < lv - 0.025 else (0, 0, int(55 + 45 * sin(t * 4))) if Y[i] < lv + 0.02 else (230, 100, 4) for i in N]


def comet(c, hue=45):
    """Один пролёт по спирали снизу вверх, потом генератор заканчивается."""
    p = 0.0
    while p < 185:
        p += 75 * c.dt
        yield [col(hue, clip((p - i) / 9), clip(1 - (p - i) / 34) ** 1.5) if p >= i else OFF for i in N]


def music_level(c):
    """Столб по басам, цвет меняется с каждым ударом."""
    lv, peak, hue = 0.0, 0.0, 200.0
    beat = c.beat
    while True:
        b = c.sound()
        v = clip(max(b[0], b[1]) * 0.8 + sum(b) / 40)
        lv = max(v, lv - 1.0 * c.dt)
        peak = max(lv, peak - 0.35 * c.dt)
        if beat != c.beat:
            beat, hue = c.beat, (hue + 14) % 360
        o = []
        for i in N:
            y = Y[i] / TOP
            if abs(y - peak) < 0.045:
                o.append((0, 0, 100))
            elif y < lv:
                o.append(col(hue + 70 * y, 1, 0.45 + 0.55 * y / max(lv, 0.05)))
            else:
                o.append((230, 100, 3))
        yield o


def music_bands(c):
    """Эквалайзер вокруг ёлки: 8 секторов, басы спереди."""
    cur = [0.0] * 8
    while True:
        b = c.sound()
        cur = [max(v, q - 1.1 * c.dt) for v, q in zip(b, cur)]
        o = []
        for i in N:
            k = int(abs(adiff(A[i], pi / 2)) / pi * 7.99)  # симметрично влево и вправо
            y, v = Y[i] / TOP, cur[k]
            o.append(col(k * 38, 1, 0.5 + 0.5 * y / max(v, 0.05)) if y < v else col(k * 38, 1, 0.03))
        yield o


def music_pulse(c):
    """От каждого удара из середины расходится кольцо."""
    rings, beat, hue = [], c.beat, 0
    while True:
        b = c.sound()
        if beat != c.beat:
            beat, hue = c.beat, (hue + 67) % 360
            rings.append([0.0, hue])
        for q in rings:
            q[0] += 0.5 * c.dt
        rings = [q for q in rings if q[0] < 0.75][-2:]
        base = 0.05 + 0.1 * sum(b[2:]) / 6
        o = []
        for i in N:
            d = dist(i, 0, 0.33, 0)
            v, h = base, 230  # фон одного цвета, иначе колец не видно
            for r, hh in rings:
                k = clip(1.1 - abs(d - r) / 0.09) * (1 - r)
                if k > v:
                    v, h = k, hh
            o.append(col(h, 1, v))
        yield o


# --- рисунки: отправляются один раз, дальше их анимирует сама гирлянда (режимы E1 04)
FLOW, TWINKLE, BREATHE, WINK, PILE = 1, 3, 4, 6, 8


def draw_candy():
    return [(0, 100, 100) if i // 5 % 2 else (0, 0, 80) for i in N]


def draw_sky():
    return [(0, 0, 100) if i % 4 == 0 else (215, 70, 90) if i % 4 == 2 else (228, 100, 45) for i in N]


def draw_embers():
    return [col(42 - 40 * clip(Y[i] / TOP), 1, 1 - 0.55 * Y[i]) for i in N]


def draw_sweets():
    return [((0, 45, 120, 195, 285)[i % 5], 100, 100) for i in N]


def draw_rainbow():
    return [(int(i * 360 / 150), 100, 100) for i in N]


def draw_forest():
    return [(0, 0, 90) if i % 6 == 0 else (0, 100, 100) if i % 11 == 3 else (125, 100, 45) for i in N]


# ключ: (название, рисунок, режим, плотность)
DRAWINGS = {
    "d_candy": ("Леденец", draw_candy, FLOW, 80),
    "d_rainbow": ("Радуга", draw_rainbow, FLOW, 80),
    "d_sky": ("Звёздное небо", draw_sky, TWINKLE, 60),
    "d_embers": ("Угольки", draw_embers, BREATHE, 70),
    "d_sweets": ("Конфеты", draw_sweets, WINK, 70),
    "d_pile": ("Накопление", draw_rainbow, PILE, 80),
    "d_forest": ("Зимний лес", draw_forest, 0, 80),
}


def preview_drawing(key):
    """Приблизительная имитация режимов гирлянды: генератор для просмотра без железа."""

    def gen(c):
        _, fn, mode, dens = DRAWINGS[key]
        base, t = paint(key, fn(), c.pal), 0.0
        ph = [random.random() * tau for _ in N]
        while True:
            t += c.dt
            if mode == FLOW:
                k = int(t * 12) % 150
                yield base[-k:] + base[:-k] if k else list(base)
            elif mode == PILE:
                n = int(t * 40) % 300
                yield [q if i < n else OFF for i, q in enumerate(base)]
            elif mode in (TWINKLE, BREATHE, WINK):
                w = 2.0 if mode == BREATHE else 5.0
                yield [(h, s, int(v * (0.25 + 0.75 * (0.5 + 0.5 * sin(t * w + ph[i]))))) for i, (h, s, v) in enumerate(base)]
            else:
                yield list(base)

    return gen


def train(c):
    """Поезда едут по проводу. 200 = 150 + те же 50, поэтому кольцо в 150 замыкается без шва."""
    t = 0.0
    while True:
        t += c.dt
        o = [(230, 100, 7)] * 150
        for k, hue in enumerate((0, 45, 120)):
            for j in range(14):
                o[int(t * 22 + k * 50 - j) % 150] = col(hue, 0.25 if j == 0 else 1, 1 - 0.065 * j)
        yield o


def meeting(c):
    """Верх и низ вспыхивают, огни сходятся к середине и взрываются."""
    t, n = 0.0, 0
    u = [Y[i] / 0.67 for i in N]
    while True:
        t += c.dt
        if t > 4.4:
            t, n = 0.0, n + 1
        hue, o = (330, 190, 120, 280)[n % 4], []
        for i in N:
            if i < 50:
                o.append(col(42, 0.7, 0.12 + 0.88 * math.exp(-abs(t - 0.5) * 2.2)))
                continue
            d, v = abs(u[i] - 0.5) * 2, 0.0
            if 0.6 < t < 2.4:
                v = 1 - abs(d - 1 + (t - 0.6) / 1.8) / 0.25
            elif t >= 2.4:
                v = (1 - abs(d - (t - 2.4) * 1.1) / 0.4) * math.exp((2.4 - t) * 0.5)
            o.append(col(42 if t < 2.4 else hue, 0.7 if t < 2.4 else 0.95, max(0.05, v)))
        yield o


def swing(c):
    """Свет перетекает из середины в верх с низом и обратно."""
    t = 0.0
    while True:
        t += c.dt
        a = 0.5 + 0.5 * sin(t * 1.3)
        yield [col(5 if i < 50 else 150, 1, 0.08 + 0.9 * (1 - a if i < 50 else a) * (0.8 + 0.2 * sin(t * 4 + i))) for i in N]


# --- верхушка: лампочки 151-200 всегда повторяют 1-50, поэтому верх и низ оформляются парой
CROWNS = {"auto": "Авто", "gold": "Золото", "echo": "Эхо", "full": "До макушки", "off": "Погашена"}
# «Авто»: чего здесь нет, идёт на всю ёлку с повтором низа
AUTO = {
    "fire": "gold", "ball": "gold", "balls": "gold", "storm": "gold", "rocket": "gold", "hourglass": "gold", "countdown": "gold",
    "snake": "echo", "water": "echo", "salute": "echo", "collider": "echo", "level": "echo", "music_level": "echo", "music_bands": "echo",
    "timer": "off",
}  # fmt: skip
PAIRED = {"train", "meeting", "swing"}  # сами построены на повторе
# украшение не вспыхивает: следим за мячом, песком, столбом
STEADY = {"ball", "balls", "hourglass", "level", "music_level", "music_bands"}
CALM = {"salute", "rocket"}  # эхо только на вспышках, чтобы не забивать сюжет


def crown_for(key: str, choice: str) -> str:
    """-> gold | echo | full | off | repeat."""
    if key in PAIRED:
        return "off" if choice == "off" else "repeat"
    return AUTO.get(key, "repeat") if choice == "auto" else choice


def dress(key: str, gen, style: str, c):
    """Кадры эффекта с оформленной верхушкой, сразу в порядке ячеек гирлянды."""
    kind = "full" if style == "full" else "mid" if style in ("gold", "echo") or key == "meeting" else "low"
    ph = [random.random() * tau for _ in range(50)]
    t = e = 0.0
    avg, hue = None, 42
    while True:
        set_geometry(kind)
        try:
            o = list(next(gen))
        except StopIteration:
            return
        finally:
            set_geometry("low")
        if kind == "full":
            o = o[100:] + o[:100]
        o = paint(key, o, c.pal)
        if style in ("gold", "echo"):
            gh, gs = c.pal[-1] if c.pal and key not in FIXED else (42, 85)
            t += c.dt
            mid = o[50:]
            s = sum(q[2] for q in mid) / 100
            avg = s if avg is None else avg * 0.85 + s * 0.15
            e = max(e * 0.6, clip((s - avg - 4) / 18))  # скачок яркости = событие
            if key in STEADY:
                e = 0.0
            if style == "gold" and key in STEADY:
                pair = [col(gh, gs / 100, 0.2 + 0.04 * sin(t + p)) for p in ph]
            elif style == "gold":
                pair = [col(gh, gs / 100 * (1 - 0.7 * e), 0.3 + 0.22 * sin(t * 3 + p) + 0.6 * e) for p in ph]
            else:
                w = [0.0] * 12  # каких цветов в сюжете больше; менять, только когда новый заметно сильнее
                for a, b, v in mid:
                    if v > 8:
                        w[int(a / 30 + 0.5) % 12] += b * v
                k = max(range(12), key=lambda n: w[n])
                if w[k] > 1.6 * w[int(hue / 30 + 0.5) % 12] and w[k] > 3000:
                    hue = k * 30
                w = 0.06 if key in CALM else 0.5
                pair = [col(hue, 1, 0.05 + w * max(0.0, sin(t * 3 - i / 8)) + 0.6 * e) for i in range(50)]
            o = pair + mid
        yield o


def picture(key: str, style: str, pal: list | None = None) -> list:
    """Рисунок, который дальше крутит сама гирлянда."""
    c = Ctx()
    c.pal = pal
    return next(dress(key, iter([DRAWINGS[key][1]()]), "full" if style == "full" else "repeat", c))


# ключ: (название, функция)
EFFECTS = {
    "ball": ("Мячик", ball),
    "balls": ("Три мячика", balls),
    "rocket": ("Ракета", rocket),
    "water": ("Вода", water),
    "salute": ("Салют", salute),
    "lava": ("Лавовая лампа", lava),
    "storm": ("Гроза", storm),
    "day": ("Сутки", day),
    "candy": ("Карамель", candy),
    "plasma": ("Плазма", plasma),
    "plane": ("Два мира", plane),
    "contagion": ("Заражение", contagion),
    "santa": ("Костюм Санты", santa),
    "collider": ("Коллайдер", collider),
    "fireflies": ("Светлячки", fireflies),
    "lighthouse": ("Маяк", lighthouse),
    "snake": ("Змейка", snake),
    "heartbeat": ("Сердцебиение", heartbeat),
    "fire": ("Огонь", fire),
    "snowfall": ("Снегопад", snowfall),
    "aurora": ("Северное сияние", aurora),
    "spheres": ("Три планеты", spheres),
    "matrix": ("Матрица", matrix),
    "ripple": ("Круги на воде", ripple),
    "hourglass": ("Песочные часы", hourglass),
    "level": ("Расход электричества", level),
    "music_level": ("Музыка: столб", music_level),
    "music_bands": ("Музыка: эквалайзер", music_bands),
    "music_pulse": ("Музыка: волны", music_pulse),
    "countdown": ("Новогодний отсчёт", countdown),
    "train": ("Поезд", train),
    "meeting": ("Встреча", meeting),
    "swing": ("Качели", swing),
}
