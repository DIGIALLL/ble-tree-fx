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
    drop = 0  # терять каждый n-й ответ, как прокси при заминке Wi-Fi
    asks = 0

    def __init__(self):
        Fake.links += 1
        self.is_connected, self.mtu_size, self.services = True, 200, MagicMock()

    async def start_notify(self, _c, cb):
        self.cb = cb

    async def write_gatt_char(self, _c, p, response=False):
        if p[0] == 0 or p[2:4] == b"\0\0":
            body = p[8:]
            Fake.log.append(bytes(body))
            if body[:2] == b"\xea\x81":
                Fake.asks += 1
            if body[:2] == b"\xea\x81" and not Fake.mute and not (Fake.drop and Fake.asks % Fake.drop == 0):
                asyncio.get_running_loop().call_later(0.01, self.cb, None, b"{}")

    async def set_connection_params(self, *p):
        Fake.params = p

    async def disconnect(self):
        self.is_connected = False


async def connect(*_a, **_k):
    return Fake()


def make():
    Fake.log, Fake.links, Fake.mute, Fake.drop, Fake.asks = [], 0, False, 0, 0
    hass = MagicMock()
    hass.async_create_background_task = lambda c, _n: asyncio.get_running_loop().create_task(c)
    ct.establish_connection = connect
    ct.MODES_HOLD = 0.3
    return ct.TreeController(hass, "AA", None)


frames = lambda: [p for p in Fake.log if p[:2] == b"\xe1\x04"]


async def test_pace_by_adapter():
    class BleakClientBlueZDBus: pass
    class ESPHomeClient: pass
    c = make()
    c._client = Fake()
    for backend, want in ((BleakClientBlueZDBus(), (0.010, 8.0)), (ESPHomeClient(), (0.034, 6.0)), (None, (0.034, 6.0))):
        c._client._backend = backend
        c._pace()
        assert (c.gap, c.fps_max) == want, (backend, c.gap, c.fps_max)
    c.tuned, c.gap = True, 0.02
    c._client._backend = BleakClientBlueZDBus()
    c._pace()
    assert c.gap == 0.02, "ручной темп не трогать"


async def test_drawing_releases_link():
    c = make()
    c.on, c.effect = True, "Радуга"
    c.apply()
    await asyncio.sleep(2.2)
    assert len(frames()) == 1 and frames()[0][3] == 1, "один кадр, режим «течёт»"
    assert not c.connected and c._task.done(), "связь отпущена"
    c.brightness = 77
    c.refresh()
    await asyncio.sleep(2.2)
    assert len(frames()) == 2 and Fake.links == 2, "новая яркость отправлена"


async def test_stream_then_off():
    c = make()
    c.on, c.effect = True, "Огонь"
    c.apply()
    await asyncio.sleep(2.8)
    n = len(frames())
    assert n >= 8 and frames()[0][3] == 0, n
    c.on = False
    c.apply()
    await asyncio.sleep(1)
    assert Fake.log[-2][:2] == b"\x3b\x24", "последняя команда: выключить"
    assert not c.connected and c._task.done()


async def test_random_with_drawings():
    c = make()
    pick, ct.random.choice = ct.random.choice, lambda pool: "d_sky" if c.playing != "d_sky" else "d_candy"
    try:
        c.on, c.effect, c.cycle = True, ct.RANDOM, 1.3
        c.apply()
        await asyncio.sleep(6)
        modes = [f[3] for f in frames()]
        assert modes[:2] == [3, 1], modes
    finally:
        ct.random.choice = pick
        await c.stop()


async def test_comet_over_drawing():
    c = make()
    c.on, c.effect = True, "Угольки"
    c.apply()
    await asyncio.sleep(2.2)
    c.comet(45)
    await asyncio.sleep(6)
    modes = [f[3] for f in frames()]
    # комета летит 2,5 с, при 5-6 кадрах в секунду это около 14 кадров
    assert modes[0] == 4 and modes[-1] == 4 and modes.count(0) >= 10, ("после кометы рисунок вернулся", modes)


async def test_silent_garland_reconnects():
    c = make()
    c.ack = 0
    ct_err = []
    c.add_listener(lambda: c.error and ct_err.append(c.error))
    c.on, c.effect = True, "Плазма"
    Fake.mute = True
    c.apply()
    await asyncio.sleep(11)
    await c.stop()
    assert any("перестала отвечать" in e for e in ct_err), ct_err


async def test_lost_answer_keeps_link():
    c = make()
    Fake.drop = 3
    c.on, c.effect = True, "Плазма"
    c.apply()
    await asyncio.sleep(8)
    try:
        assert Fake.links == 1 and not c.error, (Fake.links, c.error)
        assert c.lost >= 2 and len(frames()) >= 10, (c.lost, len(frames()))
    finally:
        await c.stop()


async def test_window_limits_queue():
    """Гирлянда замолчала: в очередь уходит не больше пары окон, потом разрыв."""
    c = make()
    c.ack, c.interval, c.on, c.effect = 0, 40, True, "Плазма"
    c.apply()
    await asyncio.sleep(2.2)
    assert Fake.params == (26, 38, 0, 600)
    Fake.mute = True
    n = len(frames())
    await asyncio.sleep(2.5)
    assert len(frames()) - n <= 2 * ct.WINDOW, len(frames()) - n
    await asyncio.sleep(6.5)
    assert c.error, "разрыв замечен"
    await c.stop()


async def test_crowns():
    fx = ct.fx
    ident = lambda: iter([[(i, 100, 100) for i in range(150)]])
    s = next(fx.dress("fire", ident(), "full", fx.Ctx()))
    assert s[50][0] == 0 and s[149][0] == 99 and s[0][0] == 100, "лампочка 51 первая, 151 = ячейка 0"
    s = next(fx.dress("fire", ident(), "gold", fx.Ctx()))
    assert [q[0] for q in s[50:]] == list(range(50, 150)) and {q[0] for q in s[:50]} == {42}, "сюжет в середине"
    for key, (_, fn) in fx.EFFECTS.items():
        for choice in fx.CROWNS:
            c = fx.Ctx(6)
            g = fx.dress(key, fn(c), fx.crown_for(key, choice), c)
            for _ in range(60):
                o = next(g)
                assert len(o) == 150 and all(0 <= a < 360 and 0 <= b <= 100 and 0 <= v <= 100 for a, b, v in o), (key, choice)
    c = make()
    for choice, segs in (("off", 1), ("gold", 2)):
        c.on, c.effect = True, "Огонь"
        c.set_crown(choice)
        await asyncio.sleep(1.8)
        assert [p for p in Fake.log if p[:2] == b"\xe0\x14"][-1][6] == segs, choice
    await c.stop()


async def test_palettes():
    fx, pl = ct.fx, sys.modules["tree_fx.palette"]
    known = {*fx.EFFECTS, *fx.DRAWINGS, "timer"}
    assert set(pl.HUES) | pl.FIXED | pl.WHITE_TOO <= known, "опечатка в ключах"
    pals = [v[1] for v in pl.PALETTES.values() if v[1]] + [[(0, 100), (240, 100)]]
    for key, (_, fn) in fx.EFFECTS.items():
        for pal in pals:
            c = fx.Ctx(6)
            c.pal = pal
            g = fx.dress(key, fn(c), fx.crown_for(key, "auto"), c)
            for _ in range(40):
                assert all(0 <= a < 360 and 0 <= b <= 100 and 0 <= v <= 100 for a, b, v in next(g)), (key, pal)
    red_blue = pals[-1]
    assert {q[0] for q in fx.picture("d_candy", "auto", red_blue)} == {0, 240}, "обе полосы леденца перекрашены"
    assert pl.paint("level", [(125, 100, 50)], red_blue) == [(125, 100, 50)], "у расхода цвет со смыслом"
    c = make()
    c.on, c.effect = True, "Леденец"
    c.apply()
    await asyncio.sleep(1.8)
    n = len(frames())
    c.own[1] = (240.0, 100.0)
    c.set_palette("own")
    await asyncio.sleep(1.8)
    assert len(frames()) == n + 1 and frames()[-1] != frames()[-2], "рисунок отправлен заново в новых цветах"
    await c.stop()


async def test_slow_link_lowers_rate():
    """Подтверждение идёт 200 мс: темп падает сам, кадры не копятся."""
    c = make()
    real = Fake.write_gatt_char

    async def slow(self, ch, p, response=False):
        await real(self, ch, p, response)
        if response:
            await asyncio.sleep(0.2)

    Fake.write_gatt_char = slow
    try:
        c.on, c.effect = True, "Огонь"
        c.apply()
        await asyncio.sleep(5)
        assert 12 <= len(frames()) <= 26 and not c.error, (len(frames()), c.error)
    finally:
        Fake.write_gatt_char = real
        await c.stop()


def hang(outlet_state="on"):
    """Гирлянда зависла: подключается, но молчит, пока розетку не выключат и не включат."""
    c = make()
    calls = []
    c.outlet = "switch.x"
    state = types.SimpleNamespace(state=outlet_state)
    c.hass.states.get = lambda _e: state

    async def call(_d, service, _data, blocking=False):
        calls.append(service)
        state.state = "on" if service == "turn_on" else "off"
        if service == "turn_on" and c.cures:
            Fake.mute = False

    async def job(f, *a):
        return f(*a)

    c.cures, c.lines = True, []
    c.hass.services.async_call = call
    c.hass.async_add_executor_job = job
    c._write = c.lines.append
    ct.bluetooth.async_scanner_count = lambda *_a, **_k: 1
    ct.dt_util.now = lambda: __import__("datetime").datetime(2026, 12, 28)
    ct.bluetooth.async_last_service_info = lambda *_a, **_k: types.SimpleNamespace(rssi=-70)
    ct.ASK_WAITS, ct.OUTLET_OFF, ct.OUTLET_BOOT, ct.WEAK_ANSWER = (0.1, 0.1), 0.2, 0.1, 0.3
    c._woken = lambda _s: asyncio.sleep(0.05)
    c.on, c.effect = True, "Маяк"
    return c, calls


async def test_hang_restarts_outlet():
    c, calls = hang()
    c.apply()
    await asyncio.sleep(4)
    assert not calls and c._answers >= ct.HEALTHY, "пока работает, розетку не трогаем"
    Fake.mute = True
    await asyncio.sleep(6)
    n = len(frames())
    await asyncio.sleep(3)
    try:
        assert calls == ["turn_off", "turn_on"] and c.restarts == 1, calls
        assert len(frames()) > n + 5 and c.connected and c._vain == 0, "эффект продолжился"
        recs = [__import__("json").loads(x) for x in c.lines]
        assert len(recs) == 4 and recs[-1]["what"] == "outlet restart", [r["what"] for r in recs]
        assert recs[0]["trace"] and recs[0]["sent"] and recs[0]["answers"] >= 10
    finally:
        await c.stop()


async def test_outlet_limits():
    c, calls = hang()
    c.cures, Fake.mute = False, True
    c.apply()
    await asyncio.sleep(9)
    assert calls == ["turn_off", "turn_on"], ("не чаще раза в 10 минут", calls)
    every, ct.OUTLET_EVERY = ct.OUTLET_EVERY, 0
    await asyncio.sleep(14)
    ct.OUTLET_EVERY = every
    await c.stop()
    assert calls.count("turn_off") == ct.OUTLET_TRIES == calls.count("turn_on"), ("не бесконечно", calls)


async def test_outlet_left_alone():
    c, calls = hang("off")
    Fake.mute = True
    c.apply()
    await asyncio.sleep(6)
    await c.stop()
    assert c._hung >= ct.HUNG_LINKS and not calls, "выключенную человеком розетку не включаем"
    c, calls = hang()

    async def refuse(*_a, **_k):
        raise ConnectionError("нет")

    ct.establish_connection = refuse
    c.apply()
    await asyncio.sleep(2)
    await c.stop()
    assert c._fails > 5 and not calls, "связи не было с начала: гирлянда просто выключена или занята"


async def test_cancel_turns_outlet_on():
    c, calls = hang()
    Fake.mute, ct.OUTLET_OFF = True, 30
    c.apply()
    while "turn_off" not in calls:
        await asyncio.sleep(0.05)
    await c.stop()
    assert calls == ["turn_off", "turn_on"], "остановка интеграции не оставляет розетку выключенной"


async def test_weak_link_falls_back():
    """Связь рвётся раз за разом: рисунок без связи, потом снова поток."""
    c = make()
    ct.ASK_WAITS = (0.1, 0.1)
    waits = []

    async def woken(s):
        waits.append(s)
        await asyncio.sleep(0.05)
        return False

    c._woken = woken
    c.on, c.effect = True, "Маяк"
    c.apply()
    await asyncio.sleep(1.5)
    try:
        for _ in range(ct.WEAK_BREAKS):
            c._client.is_connected = False
            await asyncio.sleep(2)
        assert c.weak and frames()[-1][3] == 1, "гирлянда крутит рисунок сама"
        assert max(waits) > 500, waits
        c._weak_till = 0
        n = len(frames())
        await asyncio.sleep(3)
        assert not c.weak and len(frames()) > n + 3 and frames()[-1][3] == 0, "поток вернулся"
        c._client.is_connected = False
        await asyncio.sleep(1.5)
        assert c.weak, "на пробе хватает одного обрыва"
        c.on = False
        c.apply()
        await asyncio.sleep(2)
        assert c._task.done() and Fake.log[-2][:2] == b"\x3b\x24", "выключается и при плохой связи"
    finally:
        await c.stop()


async def test_weak_drawing_not_confirmed():
    c = make()
    ct.WEAK_ANSWER = 0.3
    c._woken = lambda _s: asyncio.sleep(0.05)
    c._weak_till = ct.time.monotonic() + 600
    errs = []
    c.add_listener(lambda: c.error and errs.append(c.error))
    Fake.mute = True
    c.on, c.effect = True, "Маяк"
    c.apply()
    await asyncio.sleep(4)
    await c.stop()
    assert len(frames()) >= 2 and any("не подтвердила" in e for e in errs), "нет ответа: рисунок отправляется заново"


async def main():
    tests = [(k, f) for k, f in globals().items() if k.startswith("test_") and (len(sys.argv) < 2 or k in sys.argv)]
    for k, f in tests:
        await f()
        print("ok", k, flush=True)


asyncio.run(main())
