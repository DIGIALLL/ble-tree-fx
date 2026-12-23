"""Мигание для съёмки карты: каждая лампочка передаёт свой номер двоичным кодом.

    python blink_map.py <адрес> [--value 35] [--out maplog.json]

Включи запись видео ДО запуска и останови ПОСЛЕ. Телефон неподвижно, экспозиция заблокирована.
ВНИМАНИЕ: меняет настройку сегментов (150x1, потом 150x2) и оставляет 150x2.
"""
import argparse
import asyncio
import json
import time

from garland import Garland, frame, segments

HOLD = 0.5


def steps():
    yield "sync_on", 1.0, lambda i: True
    yield "sync_off", 0.5, lambda i: False
    yield "sync_on2", 0.5, lambda i: True
    yield "sync_off2", 0.5, lambda i: False
    yield "ref_on", 0.6, lambda i: True
    for b in range(8):
        yield f"bit{b}", HOLD, lambda i, b=b: (i >> b) & 1
        yield f"inv{b}", HOLD, lambda i, b=b: not (i >> b) & 1
    yield "end_off", 0.5, lambda i: False


async def main(a) -> None:
    log = []
    async with Garland(a.address) as g:
        t0 = time.time()
        for rep in range(2):
            for seg in (1, 2):
                await g.send(segments(150, seg))
                await asyncio.sleep(1)
                t = time.time()
                for name, hold, lit in steps():
                    fr = frame([(0, 0, a.value) if lit(i) else (0, 0, 0) for i in range(1, 151)])
                    await g.send(fr)
                    log.append((round(time.time() - t0, 3), rep, seg, name))
                    t += hold
                    await asyncio.sleep(hold * 0.4)
                    await g.send(fr)  # повтор на случай потери кадра
                    await asyncio.sleep(max(0, t - time.time()))
        await g.send(frame([(25, 85, 40)] * 150))
        await asyncio.sleep(0.5)
    with open(a.out, "w", encoding="utf-8") as f:
        json.dump(log, f)
    print(f"готово за {time.time() - t0:.0f} с, журнал: {a.out}")


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("address")
    ap.add_argument("--value", type=int, default=35, help="яркость 1-100: пересвет портит карту")
    ap.add_argument("--out", default="maplog.json")
    asyncio.run(main(ap.parse_args()))
