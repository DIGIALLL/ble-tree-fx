"""Видео мигания + журнал -> treemap.json (координаты каждой лампочки).

    python decode_map.py video.mp4 maplog.json --box 200,240,860,1330 --top 380,240,700,625

--box  прямоугольник ёлки в кадре x0,y0,x1,y1 (пиксели, после поворота видео)
--top  где на ёлке лампочки 151-200 (они повторяют 1-50)
Нужны ffmpeg в PATH, numpy, scipy. Пороги подобраны на одной ёлке, см. docs/mapping.md.
"""
import argparse
import json
import math
import subprocess

import numpy as np
from scipy import ndimage as nd

FPS = 30


def size(video: str) -> tuple[int, int]:
    j = json.loads(subprocess.check_output(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=width,height:stream_side_data=rotation", "-of", "json", video]))["streams"][0]
    rot = next((abs(int(d["rotation"])) for d in j.get("side_data_list", []) if "rotation" in d), 0)
    return (j["height"], j["width"]) if rot % 180 == 90 else (j["width"], j["height"])


def frames(video: str, w: int, h: int, scaled: bool):
    vf = f"fps={FPS}," + (f"scale={w}:{h}," if scaled else "") + "format=rgb24,extractplanes=b"
    pr = subprocess.Popen(["ffmpeg", "-v", "error", "-i", video, "-an", "-vf", vf, "-f", "rawvideo", "-pix_fmt", "gray", "-"], stdout=subprocess.PIPE)
    while len(b := pr.stdout.read(w * h)) == w * h:
        yield np.frombuffer(b, np.uint8).reshape(h, w)


def lit(name: str, seg: int) -> int:
    """Сколько лампочек горит на этом шаге: по этой кривой ищется сдвиг видео."""
    ids = [*range(1, 151), *(range(1, 51) if seg == 2 else ())]
    if name.startswith("bit"):
        return sum((i >> int(name[3])) & 1 for i in ids)
    if name.startswith("inv"):
        return sum(not (i >> int(name[3])) & 1 for i in ids)
    return 0 if "off" in name else len(ids)


def find_offset(video, log, w, h, box) -> float:
    k = 10
    x0, y0, x1, y1 = (v // k for v in box)
    br = np.array([f[y0:y1, x0:x1].mean() for f in frames(video, w // k, h // k, True)])
    ts = np.array([q[0] for q in log])
    val = np.array([lit(q[3], q[2]) for q in log], float)
    t = np.arange(ts[0], ts[-1], 1 / FPS)
    want = val[np.searchsorted(ts, t, "right") - 1]
    best = max((np.corrcoef(br[n:n + len(t)], want)[0, 1], n) for n in range(max(1, len(br) - len(t))))
    off = best[1] / FPS - ts[0]
    print(f"сдвиг видео {off:.2f} с, корреляция {best[0]:.3f}")
    if best[0] < 0.7:
        print("ВНИМАНИЕ: совпадение слабое, проверь --box и что в кадре нет другого мигающего света")
    return off


def decode(video, log, off, w, h):
    want: dict[int, list] = {}
    for t, rep, seg, name in log:
        if name[:3] in ("bit", "inv"):
            for d in (0.13, 0.2, 0.27):
                want.setdefault(round((t + off + d) * FPS), []).append((rep, seg, name))
    acc: dict = {}
    for i, f in enumerate(frames(video, w, h, False)):
        for k in want.get(i, []):
            acc[k] = acc.get(k, 0) + f.astype(np.float32) / 3
    out = {}
    for seg in (1, 2):
        dif = np.array([[nd.gaussian_filter(acc[r, seg, f"bit{b}"] - acc[r, seg, f"inv{b}"], 1.5) for b in range(8)] for r in (0, 1)])
        s = np.sort(np.abs(dif).reshape(16, h, w), 0)[2]
        peaks = []
        for y, x in zip(*np.where((s == nd.maximum_filter(s, 11)) & (s > 20))):
            a, b = (sum(1 << n for n in range(8) if dif[r, n, y, x] > 0) for r in (0, 1))
            if a == b and 1 <= a <= 150:  # оба прохода прочли один номер
                peaks.append((int(x), int(y), a, float(s[y, x])))
        out[seg] = peaks
    return out


def build(peaks, box, top):
    inside = lambda x, y, b: b[0] < x < b[2] and b[1] < y < b[3]
    cand: dict[int, list] = {i: [] for i in range(1, 201)}
    low: dict[int, list] = {}
    for x, y, a, q in peaks[1]:
        if inside(x, y, box):
            cand[a].append((x, y, q))
            low.setdefault(a, []).append((x, y))
    for x, y, a, q in peaks[2]:
        if a <= 50 and inside(x, y, top) and all(math.hypot(x - u, y - v) > 25 for u, v in low.get(a, [])):
            cand[a + 150].append((x, y, q))
    print("номеров прочитано:", sum(bool(c) for c in cand.values()))
    # лучшая цепочка по проводу: соседние номера не могут быть далеко друг от друга
    k0 = (box[3] - box[1]) / 1090
    nodes = [(i, c) for i in range(1, 201) for c in sorted(cand[i], key=lambda c: -c[2])[:8]]
    score, prev = [], []
    for k, (i, (x, y, q)) in enumerate(nodes):
        own = 1 + min(q, 150) / 100
        best, bp = own, -1
        for m in range(k - 1, -1, -1):
            j, (u, v, _) = nodes[m]
            g = i - j
            if g == 0:
                continue
            if g > 22:
                break
            dx, dy = abs(x - u) / k0, (y - v) / k0
            if dx > 75 * g + 15 or dy > 22 * g + 35 or dy < -(28 * g + 45):
                continue
            s = score[m] + own - 0.012 * (max(0, dx - 50 * g) + max(0, abs(dy + 4.6 * g) - 25))
            if s > best:
                best, bp = s, m
        score.append(best)
        prev.append(bp)
    pos, k = {}, int(np.argmax(score))
    while k >= 0:
        pos[nodes[k][0]] = nodes[k][1][:2]
        k = prev[k]
    ids = sorted(pos)
    print("в цепочке:", len(ids), "остальные достроены по соседям")
    x, y = (np.array([pos[i][n] for i in ids], float) for n in (0, 1))
    # ось и радиус конуса по высоте
    edges = np.linspace(y.min(), y.max() + 1, 9)
    rows = [(y[m].mean(), np.quantile(x[m], .06), np.quantile(x[m], .94)) for a, b in zip(edges, edges[1:]) if (m := (y >= a) & (y < b)).sum() > 3]
    yy, lo, hi = np.array(rows).T
    axis, rad = np.polyfit(yy, (lo + hi) / 2, 1), np.polyfit(yy, (hi - lo) / 2, 1)
    xc, r = lambda v: np.polyval(axis, v), lambda v: np.maximum(12 * k0, np.polyval(rad, v))
    # по одной камере глубина не видна: угол разворачивается по ходу провода
    a = np.arccos(np.clip((x - xc(y)) / r(y), -1, 1))
    th = [a[0]]
    for t in a[1:]:
        while t < th[-1] - 0.75:
            t += 2 * np.pi
        th.append(t)
    every = np.arange(1, 201)
    ang, py = np.interp(every, ids, th), np.interp(every, ids, y)
    px = xc(py) + r(py) * np.cos(ang)
    for i in ids:
        px[i - 1], py[i - 1] = pos[i]
    base, hgt = py.max(), py.max() - py.min()
    return [dict(id=int(i), h=round(float((base - py[i - 1]) / hgt), 4), x=round(float((px[i - 1] - xc(py[i - 1])) / hgt), 4),
                 z=round(float(r(py[i - 1]) * np.sin(ang[i - 1]) / hgt), 4), ang=round(float(ang[i - 1] % (2 * np.pi)), 3), seen=bool(i in pos)) for i in every]


if __name__ == "__main__":
    box4 = lambda s: tuple(int(v) for v in s.split(","))
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("video")
    ap.add_argument("log")
    ap.add_argument("--box", type=box4, required=True)
    ap.add_argument("--top", type=box4, required=True)
    ap.add_argument("--offset", type=float, help="сдвиг видео вручную, с")
    ap.add_argument("--out", default="treemap.json")
    a = ap.parse_args()
    W, H = size(a.video)
    print("кадр", W, "x", H)
    LOG = json.load(open(a.log, encoding="utf-8"))
    off = a.offset if a.offset is not None else find_offset(a.video, LOG, W, H, a.box)
    m = build(decode(a.video, LOG, off, W, H), a.box, a.top)
    json.dump(m, open(a.out, "w", encoding="utf-8"), indent=0)
    print("записано", a.out)
