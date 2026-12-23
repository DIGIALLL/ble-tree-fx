"""Музыка для ёлки: слушает звук, который играет на этом ПК, и шлёт в Home Assistant только громкость по частотам.

    set HA_URL=http://homeassistant.local:8123
    set HA_TOKEN=<долгоживущий токен из профиля HA>
    python music.py            # слушать ПК
    python music.py --test     # без звука: искусственный ритм

Нужны soundcard, numpy, websockets. Сам звук никуда не передаётся и не записывается.
"""
import argparse
import asyncio
import json
import os
import time

import numpy as np

RATE, BLOCK, RATEOUT = 48000, 2400, 20  # блок 50 мс
EDGES = [35, 90, 160, 320, 640, 1300, 2600, 5500, 14000]


class Analyzer:
    """Спектр -> 8 полос 0..1 с автоподстройкой громкости и признаком удара."""

    def __init__(self) -> None:
        self.win = np.hanning(BLOCK * 2)
        self.buf = np.zeros(BLOCK * 2)
        f = np.fft.rfftfreq(BLOCK * 2, 1 / RATE)
        self.sel = [(f >= a) & (f < b) for a, b in zip(EDGES, EDGES[1:])]
        self.top = np.full(8, 1e-3)
        self.avg, self.last = 0.0, 0.0

    def feed(self, mono, now: float):
        self.buf = np.concatenate([self.buf[len(mono):], mono])
        if np.abs(mono).max() < 1e-4:
            return [0.0] * 8, False
        sp = np.abs(np.fft.rfft(self.buf * self.win)) / BLOCK
        e = np.array([np.sqrt((sp[s] ** 2).sum()) for s in self.sel])
        self.top = np.maximum(np.maximum(e, self.top * 0.995), 1e-3)
        lv = np.clip(e / self.top, 0, 1) ** 1.3
        bass = float(e[0] + e[1])
        beat = bass > 1.35 * self.avg and lv[:2].max() > 0.45 and now - self.last > 0.22
        self.avg = 0.88 * self.avg + 0.12 * bass
        if beat:
            self.last = now
        return [round(float(v), 3) for v in lv], bool(beat)


def fake(t: float):
    """120 ударов в минуту и тихий верх."""
    x = np.arange(BLOCK) / RATE + t
    kick = np.sin(2 * np.pi * 60 * x) * np.exp(-(x % 0.5) * 14)
    return 0.6 * kick + 0.05 * np.sin(2 * np.pi * 900 * x) * (1 + np.sin(x * 3))


async def main(a) -> None:
    import websockets

    url = os.environ["HA_URL"].rstrip("/").replace("http", "ws", 1) + "/api/websocket"
    q: asyncio.Queue = asyncio.Queue(maxsize=2)
    loop, an, stop = asyncio.get_running_loop(), Analyzer(), False

    def push(item) -> None:
        if q.full():
            q.get_nowait()
        q.put_nowait(item)

    def listen() -> None:
        import soundcard as sc

        mic = sc.get_microphone(sc.default_speaker().id, include_loopback=True)
        print("слушаю:", mic.name)
        with mic.recorder(RATE, channels=2, blocksize=BLOCK) as rec:
            while not stop:
                loop.call_soon_threadsafe(push, an.feed(rec.record(BLOCK).mean(1), time.monotonic()))

    async def generate() -> None:
        t0 = time.monotonic()
        n = 0
        while True:
            n += 1
            push(an.feed(fake(n * BLOCK / RATE), n * BLOCK / RATE))
            await asyncio.sleep(max(0, t0 + n * BLOCK / RATE - time.monotonic()))

    src = asyncio.create_task(generate() if a.test else asyncio.to_thread(listen))
    beats = n = 0
    end = time.monotonic() + a.seconds if a.seconds else None
    try:
        async with websockets.connect(url) as ws:
            await ws.recv()
            await ws.send(json.dumps({"type": "auth", "access_token": os.environ["HA_TOKEN"]}))
            if json.loads(await ws.recv())["type"] != "auth_ok":
                raise SystemExit("HA не принял токен")
            print("связь с HA есть, Ctrl+C чтобы остановить")
            while not (end and time.monotonic() > end):
                get = asyncio.create_task(q.get())
                await asyncio.wait({get, src}, return_when=asyncio.FIRST_COMPLETED)
                if not get.done():
                    get.cancel()
                    src.result()  # покажет ошибку звука
                    break
                bands, beat = get.result()
                n += 1
                beats += beat
                await ws.send(json.dumps({"id": n, "type": "tree_fx/audio", "bands": bands, "beat": beat}))
                r = json.loads(await ws.recv())
                if not r.get("success", True):
                    raise SystemExit(f"HA отказал: {r['error']['message']}")
    finally:
        stop = True
        src.cancel()
        print(f"отправлено {n}, ударов {beats}")


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--test", action="store_true")
    ap.add_argument("--seconds", type=float, default=0)
    try:
        asyncio.run(main(ap.parse_args()))
    except KeyboardInterrupt:
        pass
