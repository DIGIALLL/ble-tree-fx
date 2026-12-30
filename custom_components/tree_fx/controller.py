"""Bluetooth-связь с гирляндой и цикл кадров."""
from __future__ import annotations

import asyncio
import json
import logging
import os
import random
import time
from collections import deque
from datetime import timedelta

from bleak_retry_connector import BleakClientWithServiceCache, establish_connection
from homeassistant.components import bluetooth
from homeassistant.core import HomeAssistant, callback
from homeassistant.util import dt as dt_util

from . import effects as fx
from .const import CHAR_NOTIFY, CHAR_WRITE, POWER_MAX, RANDOM
from .palette import AUTO, OWN, PALETTES

_LOGGER = logging.getLogger(__name__)
NAMES = {v[0]: k for k, v in (fx.EFFECTS | fx.DRAWINGS).items()}
NO_RANDOM = {"level", "countdown", "music_level", "music_bands", "music_pulse"}
WINDOW = 1  # кадров между проверками: в пути до 10 пакетов, в очереди прокси на C3 их 12
ASK = bytes([0xEA, 0x81, 0x8A, 0x8B])  # запрос состояния
# с ждать ответа, потом спросить снова. Wi-Fi прокси замирает на срок до 4 с; запросов не больше 5:
# после заминки они приходят на прокси пачкой вместе с кадром, а очередь там 10-12 пакетов
ASK_WAITS = (0.7, 1.0, 1.5, 2.0, 2.0)
MODES_HOLD = 5  # с: сколько держать связь после рисунка
HUNG_LINKS = 3  # обрыв и два переподключения подряд без ответов: гирлянда зависла
HEALTHY = 10  # столько ответов за одно соединение = гирлянда жива
OUTLET_OFF, OUTLET_BOOT = 5, 8  # с: сколько держать розетку выключенной и ждать запуска гирлянды
OUTLET_EVERY = 600  # с: не чаще
OUTLET_TRIES = 3  # столько перезапусков без результата, дальше розетку не трогать
WEAK_BREAKS, WEAK_SPAN = 3, 300  # столько обрывов за столько секунд: связь плохая, поток не удержать
WEAK_HOLD = 600  # с: столько гирлянда крутит рисунок сама, потом снова пробуем поток
WEAK_DRAWING, WEAK_ANSWER = "d_candy", 15  # что крутить и сколько ждать ответа (бывает 13 с)
LOG_FILE, LOG_MAX = "tree_fx_log.jsonl", 2_000_000  # журнал обрывов в папке настроек HA
FPS_MAX, FPS_MIN = 6.0, 4.0  # C3 передаёт один пакет за сеанс связи, это около 30 в секунду
GAP = 0.034  # с, пауза между кусками кадра через прокси
LOCAL_GAP, LOCAL_FPS = 0.010, 8.0  # Bluetooth в самом сервере: 10 минут без потерь (AR9565, 2026-12-30)


class TreeController:
    def __init__(self, hass: HomeAssistant, address: str, power: str | None, outlet: str | None = None) -> None:
        self.hass, self.address, self.power = hass, address, power
        self.outlet = outlet
        self.restarts = 0  # перезапусков розеткой с запуска HA
        self.last_restart: str | None = None
        self._hung = 0  # обрывов подряд без нормальной работы между ними
        self._fails = 0
        self._vain = 0  # перезапусков розеткой, после которых гирлянда не ожила
        self._breaks: deque = deque(maxlen=WEAK_BREAKS)  # когда рвалась связь
        self._weak_till = 0.0  # до этого времени поток не слать
        self._trial_till = 0.0  # проба потока после плохой связи: хватит одного обрыва
        self._cut: float | None = None  # когда розетку выключали в последний раз
        self._answers = 0  # ответов за это соединение
        self._since = 0.0
        self._trace: deque = deque(maxlen=400)  # последние ~25 с обмена
        self._sent: deque = deque(maxlen=3)  # последние команды целиком
        self.on = False
        self.effect: str | None = None  # название или RANDOM
        self.playing: str | None = None  # ключ того, что идёт сейчас
        self.rgb_hs = (28.0, 85.0)
        self.brightness = 255
        self.speed = 100.0
        self.cycle = 60.0
        self.connected = False
        self.fps = 0.0
        self.error: str | None = None
        self.ctx = fx.Ctx(FPS_MAX)
        self._task: asyncio.Task | None = None
        self._wake = asyncio.Event()
        self._gen_id = 0
        self._client = None
        self._seq = 0
        self._next = 0.0  # раньше этого времени следующий пакет не слать
        self._ack = asyncio.Event()
        self._segments: int | None = None
        self._asked: float | None = None  # когда спросили состояние
        self._lag: float | None = None
        self._overlay = None
        self._timer: tuple[float, float] | None = None
        self._listeners: set = set()
        self._repeat = False
        self.interval = 15  # мс между сеансами связи (C3 берёт 17,5), 0 = как решит гирлянда: 30 мс, поток срывается
        self.ack = 0  # подтверждать: 0 ничего, 1 последний кусок кадра, 2 каждый
        self.tuned = False  # темп задан вручную (tree_fx/tune), сам не меняется
        self.gap = GAP  # с, пауза между кусками кадра: очередь прокси короткая, лишнее он молча теряет
        self.window = WINDOW
        self.lost = 0  # запросы без ответа вовремя, с запуска HA
        self.fps_max = FPS_MAX
        self.palette = AUTO  # ключ из palette.PALETTES
        self.own = [(0.0, 100.0), (120.0, 100.0)]  # «Свои цвета»
        self.crown = "auto"  # оформление верхушки, ключ из effects.CROWNS
        self.live: tuple[float, list, bool] | None = None  # последний кадр для 3D-вида

    # --- связь с сущностями
    @callback
    def add_listener(self, cb):
        self._listeners.add(cb)
        return lambda: self._listeners.discard(cb)

    @callback
    def notify(self) -> None:
        for cb in list(self._listeners):
            cb()

    # --- команды
    @callback
    def apply(self) -> None:
        """Настройки изменились: перезапустить эффект."""
        self._gen_id += 1
        self._wake.set()
        if self._task is None or self._task.done():
            self._task = self.hass.async_create_background_task(self._run(), "tree_fx")
        self.notify()

    @callback
    def set_crown(self, crown: str) -> None:
        self.crown, self._repeat = crown, True
        if self.on:
            self.apply()
        else:
            self.notify()

    @callback
    def set_palette(self, palette: str) -> None:
        self.palette = palette
        own = [(int(h) % 360, int(s)) for h, s in self.own]
        self.ctx.pal = own if palette == OWN else PALETTES[palette][1]
        self.refresh()

    @callback
    def refresh(self) -> None:
        """Яркость или скорость изменились: рисунок в гирлянде надо отправить заново."""
        if self.playing in fx.DRAWINGS and not self._timer:
            self._repeat = True
            self.apply()
        else:
            self.notify()

    @callback
    def hear(self, bands: list[float], beat: bool) -> None:
        self.ctx.bands = (bands + [0.0] * 8)[:8]
        self.ctx.beat += bool(beat)
        self.ctx.heard = time.monotonic()

    @callback
    def comet(self, hue: float) -> None:
        self._overlay = fx.dress("comet", fx.comet(self.ctx, hue), "repeat", self.ctx)
        self._wake.set()
        if self._task is None or self._task.done():
            self._task = self.hass.async_create_background_task(self._run(), "tree_fx")

    @callback
    def timer(self, seconds: float) -> None:
        self._timer = (time.monotonic(), max(1.0, seconds)) if seconds > 0 else None
        if seconds > 0:
            self.on = True
        self.apply()

    async def stop(self) -> None:
        if self._task:
            self._task.cancel()
            await asyncio.gather(self._task, return_exceptions=True)
        await self._disconnect()

    # --- транспорт
    async def _connect(self) -> None:
        if self._client and self._client.is_connected:
            return
        dev = bluetooth.async_ble_device_from_address(self.hass, self.address, connectable=True)
        if dev is None:
            raise ConnectionError("гирлянда не видна: выключена или занята приложением")
        self._client = await establish_connection(
            BleakClientWithServiceCache, dev, self.address, max_attempts=2
        )
        self._pace()
        if self._client.services.get_characteristic(CHAR_WRITE) is None:
            # после обрыва в кэше остаётся пустой список служб
            await self._client.clear_cache()
            raise ConnectionError("список служб устарел, подключаюсь заново")
        await self._client.start_notify(CHAR_NOTIFY, self._on_notify)
        self._segments = self._asked = self._lag = None
        self._answers, self._since = 0, time.monotonic()
        self._note("link")
        await self._calm()
        self.connected, self.error = True, None
        self.notify()

    def _pace(self) -> None:
        """Темп по приёмнику: свой Bluetooth сервера держит быстрый поток, прокси на C3 нет."""
        if self.tuned:
            return
        local = "BlueZ" in type(getattr(self._client, "_backend", None)).__name__
        self.gap, self.fps_max = (LOCAL_GAP, LOCAL_FPS) if local else (GAP, FPS_MAX)

    async def _calm(self) -> None:
        """Чаще сеансы связи: гирлянда просит 30 мс, а C3 шлёт один пакет за сеанс, запаса не остаётся."""
        if not self.interval:
            return
        try:
            await asyncio.sleep(0.5)  # прокси ещё меняет параметры после поиска служб
            lo, hi = round(self.interval * 0.8 / 1.25), round(self.interval * 1.2 / 1.25)
            await self._client.set_connection_params(lo, hi, 0, 600)
        except Exception as e:  # noqa: BLE001
            _LOGGER.debug("Ёлка: интервал связи не изменён: %s", e)

    def _on_notify(self, _c, d) -> None:
        self._ack.set()
        asked = self._asked is not None
        if asked:
            self._lag, self._asked = time.monotonic() - self._asked, None
            self._answers += 1
            if self._answers == HEALTHY:
                self._hung = self._fails = self._vain = 0
        self._note("rx", round(self._lag * 1000) if asked else None, bytes(d[:24]).hex())

    # --- журнал обрывов и перезапуск розеткой
    def _note(self, *what) -> None:
        self._trace.append((time.monotonic(), *what))

    async def _report(self, what: str) -> None:
        """Дописать в журнал, что было перед обрывом."""
        now = time.monotonic()
        try:
            info = bluetooth.async_last_service_info(self.hass, self.address, connectable=True)
            rec = {
                "time": dt_util.now().isoformat(timespec="seconds"),
                "what": what,
                "playing": self.playing,
                "brightness": self.brightness,
                "fps": self.fps,
                "link_s": round(now - self._since) if self.connected else None,
                "answers": self._answers,
                "lost": self.lost,
                "hung": self._hung,
                "rssi": info.rssi if info else None,
                "sent": list(self._sent),
                "trace": [(round(t - now, 3), *rest) for t, *rest in self._trace],
            }
            self._trace.clear()
            await self.hass.async_add_executor_job(self._write, json.dumps(rec, ensure_ascii=False, default=str))
        except Exception as e:  # noqa: BLE001  журнал не должен мешать ёлке
            _LOGGER.debug("Ёлка: журнал не записан: %s", e)

    def _write(self, line: str) -> None:
        path = self.hass.config.path(LOG_FILE)
        if os.path.exists(path) and os.path.getsize(path) > LOG_MAX:
            os.replace(path, path + ".1")
        with open(path, "a", encoding="utf-8") as f:
            f.write(line + "\n")

    @property
    def weak(self) -> bool:
        return time.monotonic() < self._weak_till

    def _broke(self) -> None:
        now = time.monotonic()
        self._breaks.append(now)
        often = len(self._breaks) == WEAK_BREAKS and now - self._breaks[0] < WEAK_SPAN
        if not self.weak and (often or now < self._trial_till):
            _LOGGER.warning("Ёлка: связь плохая, гирлянда %d мин крутит рисунок сама", WEAK_HOLD // 60)
            self._weak_till = now + WEAK_HOLD
            self._trial_till = self._weak_till + WEAK_SPAN
            self._breaks.clear()

    def _may_restart(self) -> bool:
        if not self.outlet or self._hung < HUNG_LINKS or self._vain >= OUTLET_TRIES:
            return False
        if self._cut is not None and time.monotonic() - self._cut < OUTLET_EVERY:
            return False
        st = self.hass.states.get(self.outlet)  # выключенную человеком розетку не включаем
        return st is not None and st.state == "on"

    async def _switch(self, on: bool) -> None:
        await self.hass.services.async_call("switch", "turn_on" if on else "turn_off", {"entity_id": self.outlet}, blocking=True)

    async def _restart_outlet(self) -> None:
        """Зависшая гирлянда оживает только после отключения питания."""
        self._cut = time.monotonic()
        self._vain += 1
        self.restarts += 1
        self.last_restart = dt_util.now().isoformat(timespec="seconds")
        _LOGGER.warning("Ёлка: гирлянда зависла, перезапускаю розеткой %s", self.outlet)
        await self._report("outlet restart")
        try:
            await self._switch(False)
            await asyncio.sleep(OUTLET_OFF)
        finally:  # что бы ни случилось, выключенной не оставлять
            for k in range(3):
                try:
                    await self._switch(True)
                    break
                except Exception as e:  # noqa: BLE001
                    _LOGGER.error("Ёлка: розетка не включилась, попытка %d: %s", k + 1, e)
                    await asyncio.sleep(3)
        await asyncio.sleep(OUTLET_BOOT)
        self._hung = self._fails = 0

    async def _disconnect(self) -> None:
        cl, self._client = self._client, None
        self.connected, self.fps = False, 0.0
        if cl:
            try:
                await cl.disconnect()
            except Exception:  # noqa: BLE001
                pass
        self.notify()

    async def _send(self, payload: bytes, family: int = 0x0A) -> None:
        """Пакеты Zengge: первый до 196 байт, продолжения с номером."""
        if not self._client or not self._client.is_connected:
            raise ConnectionError("связь с гирляндой оборвалась")
        self._seq = (self._seq + 1) & 0xFF
        cap = min(196, max(20, (self._client.mtu_size or 23) - 4)) if (self._client.mtu_size or 0) > 60 else 182
        n, first = len(payload), cap - 8
        began = time.monotonic()
        if payload != ASK:
            self._sent.append(payload.hex())
        if n <= first:
            pk = [bytes([0, self._seq, 0x80, 0, n >> 8, n & 255, (n + 1) & 255, family]) + payload]
        else:
            pk = [bytes([0x40, self._seq, 0, 0, n >> 8, n & 255, first + 1, family]) + payload[:first]]
            step = cap - 5
            offs = list(range(first, n, step))
            for k, o in enumerate(offs, 1):
                chunk = payload[o : o + step]
                idx = k | (0x8000 if k == len(offs) else 0)
                pk.append(bytes([0x40, self._seq, idx >> 8, idx & 255, len(chunk)]) + chunk)
        for k, p in enumerate(pk, 1):
            wait = self._next - time.monotonic()
            if wait > 0:
                await asyncio.sleep(wait)
            sure = self.ack == 2 or (self.ack == 1 and k == len(pk))
            await self._client.write_gatt_char(CHAR_WRITE, p, response=sure)
            self._next = time.monotonic() + self.gap
        self._note("tx", payload[:2].hex(), len(pk), round((time.monotonic() - began) * 1000))

    async def _sync(self, timeout: float = 4.0) -> float:
        """Спросить состояние: ответ приходит, когда очередь кадров разобрана."""
        self._ack.clear()
        t = time.monotonic()
        self._asked = self._lag = None
        await self._send(ASK)
        try:
            await asyncio.wait_for(self._ack.wait(), timeout)
        except TimeoutError:
            _LOGGER.debug("Ёлка: нет ответа на запрос состояния")
        return time.monotonic() - t

    async def _wait_answer(self) -> None:
        """Прокси выбрасывает ответ, если в этот миг Wi-Fi занят (esphome #22955): переспросить, а не рвать связь."""
        for k, wait in enumerate(ASK_WAITS, 1):
            try:
                await asyncio.wait_for(self._ack.wait(), wait)
                return
            except TimeoutError:
                self.lost += 1
                self._note("silence", k)
                _LOGGER.debug("Ёлка: нет ответа на запрос, попытка %d из %d", k, len(ASK_WAITS))
                if k < len(ASK_WAITS):
                    await self._send(ASK)
        raise ConnectionError("гирлянда перестала отвечать")

    async def _power(self, on: bool) -> None:
        p = bytes([0x3B, 0x23 if on else 0x24, 0, 0, 0, 0, 0, 0, 0, 0x32, 0, 0])
        await self._send(p + bytes([sum(p) & 255]), 0x0B)

    async def _segs(self, n: int) -> None:
        if self._segments != n:
            await self._send(bytes([0xE0, 0x14, 1, 0, 0, 150, n, 0]))
            self._segments = n
            await asyncio.sleep(0.4)

    async def _frame(self, cols, mode: int = 0, density: int = 0x50, speed: int = 0x64) -> None:
        """E1 04. mode > 0: гирлянда дальше анимирует рисунок сама."""
        b = self.brightness / 255
        o = bytearray([0xE1, 0x04, 1, mode, 1, density, speed, 0, len(cols)])
        for h, s, v in cols:
            q = (int(h) % 360) << 7 | int(s)
            o += bytes([0, q >> 8, q & 255, (max(1, round(v * b)) if v else 0), 0x64])
        await self._send(bytes(o))

    # --- источники данных для эффектов
    def _power_level(self) -> float:
        st = self.hass.states.get(self.power) if self.power else None
        try:
            return float(st.state) / POWER_MAX
        except (AttributeError, ValueError):
            return 0.0

    def _to_midnight(self) -> float:
        now = dt_util.now()
        mid = dt_util.start_of_local_day(now)
        if (now - mid).total_seconds() < 1800:
            return -(now - mid).total_seconds()
        return (dt_util.start_of_local_day(now + timedelta(days=1)) - now).total_seconds()

    def _make(self):
        """-> (генератор, погасить верх) для текущих настроек."""
        if self._timer:
            self.playing = "timer"
            return self._build("timer", self.ctx)
        if not self.effect:
            self.playing = None
            return None, False
        if self.effect == RANDOM:
            pool = [k for k in (*fx.EFFECTS, *fx.DRAWINGS) if k not in NO_RANDOM and k != self.playing]
            key = self.playing if self._repeat and self.playing else random.choice(pool)
        else:
            key = NAMES[self.effect]
        self.playing, self._repeat = key, False
        if key in fx.DRAWINGS:
            return None, False
        return self._build(key, self.ctx)

    def _build(self, key: str, ctx):
        """-> (генератор кадров с оформленной верхушкой, погасить верх)."""
        if key == "timer":
            t0, dur = self._timer
            gen = fx.progress(ctx, lambda: (time.monotonic() - t0) / dur)
        elif key == "level":
            gen = fx.level(ctx, self._power_level)
        elif key == "countdown":
            gen = fx.countdown(ctx, self._to_midnight)
        else:
            gen = fx.EFFECTS[key][1](ctx)
        style = fx.crown_for(key, self.crown)
        return fx.dress(key, gen, style, ctx), style == "off"

    async def _woken(self, seconds: float) -> bool:
        """Ждать; True = за это время что-то поменяли."""
        try:
            await asyncio.wait_for(self._wake.wait(), seconds)
        except TimeoutError:
            return False
        self._wake.clear()
        return True

    def preview(self):
        """Что показывать в 3D-виде, пока кадры не идут: (ключ, генератор, погасить верх)."""
        ctx = fx.Ctx(8)
        ctx.speed, ctx.pal = self.speed / 100, self.ctx.pal
        k = self.playing or NAMES.get(self.effect or "")
        if not self.on:
            return "off", None, False
        if self._timer:
            return "timer", *self._build("timer", ctx)
        if k in fx.DRAWINGS:
            return k, fx.preview_drawing(k)(ctx), False
        if k not in fx.EFFECTS:
            return "solid", None, False
        return k, *self._build(k, self.ctx if k.startswith("music") else ctx)

    async def _run(self) -> None:
        self._fails = 0
        while True:
            if self._fails and not self.on:
                return  # выключили, пока связи нет: не долбить гирлянду
            try:
                await self._connect()
                if await self._play():
                    return
                self._fails = self._hung = 0
            except asyncio.CancelledError:
                raise
            except Exception as e:  # noqa: BLE001
                self._fails += 1
                # считаем с обрыва живой связи; пока нет самого прокси, гирлянда ни при чём
                if self.connected or (self._hung and bluetooth.async_scanner_count(self.hass, connectable=True)):
                    self._hung += 1
                self.error = str(e) or type(e).__name__
                _LOGGER.log(logging.WARNING if self._fails == 1 else logging.DEBUG, "Ёлка: %s", self.error)
                restart, was = self._may_restart(), self.connected
                if was:
                    await self._report(self.error)
                await self._disconnect()
                if was and not restart:  # розетка могла вылечить: после неё сначала пробуем поток
                    self._broke()
                if restart:
                    self._breaks.clear()
                    await self._restart_outlet()
                else:
                    await self._woken(min(20, 3 * self._fails))

    async def _play(self) -> bool:
        """Крутит кадры. True = всё сделано, соединение отпущено."""
        await self._power(self.on or self._overlay is not None)
        fps = min(8.0, self.fps_max)
        while True:
            gid = self._gen_id
            self._wake.clear()
            gen, dark = self._make() if self.on else (None, False)
            resting = self.on and self.weak and gen is not None and not self._timer
            if resting:
                self.playing, gen, dark = WEAK_DRAWING, None, False
            self.notify()
            if self.on:
                await self._power(True)
            if self.on or self._overlay is not None:  # при выключении память контроллера не трогаем
                await self._segs(1 if dark else 2)
            start = tick = mark = time.monotonic()
            sent = shown = 0
            while gid == self._gen_id:
                self.ctx.fps, self.ctx.speed = fps, self.speed / 100
                if self._overlay is not None:
                    try:
                        cols = next(self._overlay)
                    except StopIteration:
                        self._overlay = None
                        continue
                elif not self.on:
                    await self._power(False)
                    await self._sync()
                    await self._disconnect()
                    return gid == self._gen_id and self._overlay is None
                elif self.playing in fx.DRAWINGS:
                    _, _, mode, dens = fx.DRAWINGS[self.playing]
                    await self._frame(fx.picture(self.playing, self.crown, self.ctx.pal), mode, dens, max(5, min(100, round(self.speed / 3))))
                    await self._sync(WEAK_ANSWER if resting else 4.0)
                    self.fps = 0.0
                    if resting:
                        if not self._ack.is_set():
                            raise ConnectionError("гирлянда не подтвердила рисунок")
                        await self._disconnect()
                        await self._woken(max(1, self._weak_till - time.monotonic()))
                        return False
                    if await self._woken(MODES_HOLD):
                        continue
                    # дальше гирлянда справляется сама, связь не нужна
                    await self._disconnect()
                    if self.effect == RANDOM:
                        await self._woken(max(1, self.cycle - MODES_HOLD))
                        return False
                    return gid == self._gen_id and self._overlay is None
                elif gen is not None:
                    cols = next(gen)
                else:
                    await self._frame([(self.rgb_hs[0], self.rgb_hs[1], 100)] * 150)
                    await self._sync()
                    self.fps = 0.0
                    # ровный цвет: через 5 секунд отпускаем гирлянду для приложения
                    if await self._woken(5):
                        continue
                    await self._disconnect()
                    return gid == self._gen_id and self._overlay is None
                begun = time.monotonic()
                await self._frame(cols)
                sent += 1
                # Окно: гирлянда отвечает на запрос, когда разобрала кадры перед ним. Без этого
                # очередь прокси переполняется, куски кадров теряются и контроллер зависает.
                if self.ack:
                    took = time.monotonic() - begun  # сам кадр ждал подтверждения, очереди нет
                    fps = max(FPS_MIN, fps * 0.9) if took > 1 / fps else min(self.fps_max, fps + 0.1)
                elif sent % self.window == 0:
                    if self._asked is not None:
                        await self._wait_answer()
                    if self._lag is not None:
                        fps = max(FPS_MIN, fps * 0.9) if self._lag > 0.35 else min(self.fps_max, fps + 0.1)
                    self._ack.clear()
                    self._lag, self._asked = None, time.monotonic()
                    await self._send(ASK)
                now = time.monotonic()
                self.live = (now, cols, dark)
                if now - mark > 5:
                    self.fps = round((sent - shown) / (now - mark), 1)
                    self.notify()
                    mark, shown = now, sent
                if self._timer and time.monotonic() - self._timer[0] > self._timer[1] + 25:
                    self._timer = None
                    break
                if self.effect == RANDOM and not self._timer and now - start > self.cycle:
                    break
                tick += 1 / fps
                delay = tick - time.monotonic()
                if delay < -0.5:
                    tick = time.monotonic()
                await asyncio.sleep(max(0.005, delay))
