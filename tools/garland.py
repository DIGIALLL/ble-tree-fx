"""Минимальный клиент гирлянды Surplife / Zengge (семейство IOTBT segment). Нужен только bleak.

    python garland.py scan
    python garland.py probe  <адрес>     # подходит ли гирлянда (ничего не сохраняет в ней)
    python garland.py demo   <адрес> --effect Плазма --brightness 40
    python garland.py draw   <адрес> --mode stars-twinkle   # анимирует сама гирлянда
    python garland.py segments <адрес> 150 2   # ЗАПИСЬ в память контроллера
"""
import argparse
import asyncio
import json
import os
import sys
import time

WRITE = "0000ff01-0000-1000-8000-00805f9b34fb"
NOTIFY = "0000ff02-0000-1000-8000-00805f9b34fb"
STATE_QUERY = bytes([0xEA, 0x81, 0x8A, 0x8B])


def packets(payload: bytes, seq: int, family: int = 0x0A, size: int = 196) -> list[bytes]:
    """Транспортный слой Zengge v0: один пакет или разбивка на части."""
    n, first = len(payload), size - 8
    if n <= first:
        return [bytes([0, seq, 0x80, 0, n >> 8, n & 255, (n + 1) & 255, family]) + payload]
    out = [bytes([0x40, seq, 0, 0, n >> 8, n & 255, first + 1, family]) + payload[:first]]
    offs = list(range(first, n, size - 5))
    for k, o in enumerate(offs, 1):
        chunk = payload[o:o + size - 5]
        idx = k | (0x8000 if k == len(offs) else 0)
        out.append(bytes([0x40, seq, idx >> 8, idx & 255, len(chunk)]) + chunk)
    return out


MODES = {"still": 0, "flow": 1, "stars-strobe": 2, "stars-twinkle": 3, "stars-breathe": 4,
         "wink-strobe": 5, "wink-twinkle": 6, "wink-breathe": 7, "accumulate": 8}


def frame(colours, mode: int = 0, direction: int = 1, density: int = 80, speed: int = 100, preview: int = 1) -> bytes:
    """Кадр E1 04: свой цвет каждой лампочке. colours: (hue 0-359, sat 0-100, val 0-100).

    mode > 0: гирлянда сама анимирует рисунок. Смысл полей заголовка: NathanBland/ha-surplife-ble.
    """
    n = len(colours)
    o = bytearray([0xE1, 0x04, preview, mode, direction, density, speed, n >> 8, n & 255])
    for h, s, v in colours:
        q = (int(h) % 360) << 7 | int(s)
        o += bytes([0x00, q >> 8, q & 255, int(v), 0x64])
    return bytes(o)


def segments(per_segment: int, count: int) -> bytes:
    """E0 14: лампочек в сегменте и число сегментов. Сохраняется в контроллере."""
    return bytes([0xE0, 0x14, 1, 0, per_segment >> 8, per_segment & 255, count, 0])


class Garland:
    def __init__(self, address: str) -> None:
        self.address, self.seq, self.last, self.got = address, 0, b"", asyncio.Event()

    async def __aenter__(self):
        from bleak import BleakClient, BleakScanner

        dev = await BleakScanner.find_device_by_address(self.address, timeout=15)
        if dev is None:
            sys.exit("Гирлянда не видна. Закрой приложение на телефоне: соединение бывает только одно.")
        self.client = BleakClient(dev, timeout=15)
        await self.client.connect()
        await self.client.start_notify(NOTIFY, self._on)
        return self

    async def __aexit__(self, *_):
        await self.client.disconnect()

    def _on(self, _c, data) -> None:
        self.last = bytes(data)
        self.got.set()

    async def send(self, payload: bytes, family: int = 0x0A) -> None:
        self.seq = (self.seq + 1) & 255
        size = min(196, max(20, self.client.mtu_size - 4))
        for p in packets(payload, self.seq, family, size):
            await self.client.write_gatt_char(WRITE, p, response=False)

    async def state(self) -> bytes | None:
        """Ответ EA 81 одной строкой байтов, None если молчит."""
        self.got.clear()
        await self.send(STATE_QUERY)
        try:
            await asyncio.wait_for(self.got.wait(), 4)
        except asyncio.TimeoutError:
            return None
        i = self.last.find(b"{")
        try:
            return bytes.fromhex(json.loads(self.last[i:])["payload"])
        except (ValueError, KeyError):
            return self.last


async def scan() -> None:
    from bleak import BleakScanner

    found = await BleakScanner.discover(timeout=10, return_adv=True)
    for dev, adv in sorted(found.values(), key=lambda q: -q[1].rssi):
        name = adv.local_name or dev.name or ""
        if name.startswith(("IOTB", "LEDnetWF", "IOTWF")):
            print(dev.address, name, f"{adv.rssi} dBm", {k[4:8]: v.hex() for k, v in adv.service_data.items()})


async def probe(address: str) -> None:
    async with Garland(address) as g:
        before = await g.state()
        print("состояние до:   ", before.hex() if before else "нет ответа")
        cols = [(0, 100, 30), (120, 100, 30), (240, 100, 30)]
        await g.send(frame([cols[i % 3] for i in range(100)]))
        await asyncio.sleep(1)
        after = await g.state()
        print("состояние после:", after.hex() if after else "нет ответа")
        print("В ответе после кадра есть байт 0x66:", bool(after and 0x66 in after))
        print("Главная проверка глазами: лампочки идут по одной красная, зелёная, синяя?")
        print("Да = команда E1 04 поддерживается, анимация возможна.")


async def demo(address: str, effect: str, brightness: int, fps: float, seconds: float) -> None:
    sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "custom_components", "tree_fx"))
    import effects

    fn = next((f for name, f, _ in effects.EFFECTS.values() if name == effect), None)
    if fn is None:
        sys.exit("Эффекты: " + ", ".join(v[0] for v in effects.EFFECTS.values()))
    gen = fn(effects.Ctx(fps))
    async with Garland(address) as g:
        start = time.monotonic()
        n = 0
        while time.monotonic() - start < seconds:
            await g.send(frame([(h, s, max(1, v * brightness // 100) if v else 0) for h, s, v in next(gen)]))
            n += 1
            await asyncio.sleep(max(0, start + n / fps - time.monotonic()))
        print(f"{n} кадров, {n / (time.monotonic() - start):.1f} кадр/с")


async def draw(address: str, mode: str, speed: int, brightness: int) -> None:
    """Один рисунок (красно-белая карамель), дальше его крутит сама гирлянда."""
    cols = [(0, 100, brightness) if i // 5 % 2 else (0, 0, brightness) for i in range(150)]
    async with Garland(address) as g:
        await g.send(frame(cols, MODES[mode], speed=speed))
        await asyncio.sleep(1)


async def set_segments(address: str, per: int, count: int) -> None:
    async with Garland(address) as g:
        await g.send(segments(per, count))
        await asyncio.sleep(1)
        st = await g.state()
        print("состояние:", st.hex() if st else "нет ответа")


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("scan")
    sub.add_parser("probe").add_argument("address")
    d = sub.add_parser("demo")
    d.add_argument("address")
    d.add_argument("--effect", default="Плазма")
    d.add_argument("--brightness", type=int, default=40)
    d.add_argument("--fps", type=float, default=10)
    d.add_argument("--seconds", type=float, default=30)
    w = sub.add_parser("draw", help="рисунок, который гирлянда анимирует сама")
    w.add_argument("address")
    w.add_argument("--mode", choices=MODES, default="flow")
    w.add_argument("--speed", type=int, default=60)
    w.add_argument("--brightness", type=int, default=40)
    s = sub.add_parser("segments")
    s.add_argument("address")
    s.add_argument("per", type=int)
    s.add_argument("count", type=int)
    a = ap.parse_args()
    asyncio.run({
        "scan": lambda: scan(),
        "probe": lambda: probe(a.address),
        "demo": lambda: demo(a.address, a.effect, a.brightness, a.fps, a.seconds),
        "draw": lambda: draw(a.address, a.mode, a.speed, a.brightness),
        "segments": lambda: set_segments(a.address, a.per, a.count),
    }[a.cmd]())
