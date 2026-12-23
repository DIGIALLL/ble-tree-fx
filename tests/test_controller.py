"""Логика связи на поддельной гирлянде, без HA и Bluetooth:  python tests/test_controller.py"""
import asyncio
import os
import sys
import types
from unittest.mock import MagicMock

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "custom_components", "tree_fx")
for name in ("bleak_retry_connector", "homeassistant", "homeassistant.components", "homeassistant.core", "homeassistant.util"):
    sys.modules[name] = MagicMock()
sys.modules["homeassistant.core"].callback = lambda f: f
pkg = types.ModuleType("tree_fx")
pkg.__path__ = [ROOT]
sys.modules["tree_fx"] = pkg
from tree_fx import controller as ct  # noqa: E402


class Fake:
    """Отвечает на запрос состояния, запоминает всё принятое."""

    log: list = []
    links = 0
    mute = False

    def __init__(self):
        Fake.links += 1
        self.is_connected, self.mtu_size, self.services = True, 200, MagicMock()

    async def start_notify(self, _c, cb):
        self.cb = cb

    async def write_gatt_char(self, _c, p, response=False):
        if p[0] == 0 or p[2:4] == b"\0\0":
            body = p[8:]
            Fake.log.append(bytes(body))
            if body[:2] == b"\xea\x81" and not Fake.mute:
                asyncio.get_running_loop().call_later(0.01, self.cb, None, b"{}")

    async def disconnect(self):
        self.is_connected = False


async def connect(*_a, **_k):
    return Fake()


def make():
    Fake.log, Fake.links, Fake.mute = [], 0, False
    hass = MagicMock()
    hass.async_create_background_task = lambda c, _n: asyncio.get_running_loop().create_task(c)
    ct.establish_connection = connect
    ct.MODES_HOLD = 0.3
    return ct.TreeController(hass, "AA", None)


frames = lambda: [p for p in Fake.log if p[:2] == b"\xe1\x04"]


async def test_drawing_releases_link():
    c = make()
    c.on, c.effect = True, "Радуга"
    c.apply()
    await asyncio.sleep(1.5)
    assert len(frames()) == 1 and frames()[0][3] == 1, "один кадр, режим «течёт»"
    assert not c.connected and c._task.done(), "связь отпущена"
    c.brightness = 77
    c.refresh()
    await asyncio.sleep(1.5)
    assert len(frames()) == 2 and Fake.links == 2, "новая яркость отправлена"


async def test_stream_then_off():
    c = make()
    c.on, c.effect = True, "Огонь"
    c.apply()
    await asyncio.sleep(2)
    n = len(frames())
    assert n >= 8 and frames()[0][3] == 0, n
    c.on = False
    c.apply()
    await asyncio.sleep(0.6)
    assert Fake.log[-2][:2] == b"\x3b\x24", "последняя команда: выключить"
    assert not c.connected and c._task.done()


async def test_random_with_drawings():
    c = make()
    pick, ct.random.choice = ct.random.choice, lambda pool: "d_sky" if c.playing != "d_sky" else "d_candy"
    try:
        c.on, c.effect, c.cycle = True, ct.RANDOM, 1.3
        c.apply()
        await asyncio.sleep(4.2)
        modes = [f[3] for f in frames()]
        assert modes[:2] == [3, 1], modes
    finally:
        ct.random.choice = pick
        await c.stop()


async def test_comet_over_drawing():
    c = make()
    c.on, c.effect = True, "Угольки"
    c.apply()
    await asyncio.sleep(1.2)
    c.comet(45)
    await asyncio.sleep(5)
    modes = [f[3] for f in frames()]
    assert modes[0] == 4 and modes[-1] == 4 and modes.count(0) > 15, "после кометы рисунок вернулся"


async def test_silent_garland_reconnects():
    c = make()
    ct_err = []
    c.add_listener(lambda: c.error and ct_err.append(c.error))
    c.on, c.effect = True, "Плазма"
    Fake.mute = True
    c.apply()
    await asyncio.sleep(26)
    await c.stop()
    assert any("перестала отвечать" in e for e in ct_err), ct_err


async def main():
    tests = [(k, f) for k, f in globals().items() if k.startswith("test_") and (len(sys.argv) < 2 or k in sys.argv)]
    for k, f in tests:
        await f()
        print("ok", k, flush=True)


asyncio.run(main())
