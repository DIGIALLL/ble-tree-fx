"""Bluetooth-связь с гирляндой и цикл кадров."""
from __future__ import annotations

import asyncio
import logging
import random
import time
from datetime import timedelta

from bleak_retry_connector import BleakClientWithServiceCache, establish_connection
from homeassistant.components import bluetooth
from homeassistant.core import HomeAssistant, callback
from homeassistant.util import dt as dt_util

from . import effects as fx
from .const import CHAR_NOTIFY, CHAR_WRITE, POWER_MAX, RANDOM

_LOGGER = logging.getLogger(__name__)
NAMES = {v[0]: k for k, v in fx.EFFECTS.items()}
NO_RANDOM = {"level", "countdown"}
FPS_MAX, FPS_MIN = 12.0, 4.0


class TreeController:
    def __init__(self, hass: HomeAssistant, address: str, power: str | None) -> None:
        self.hass, self.address, self.power = hass, address, power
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
        self._ack = asyncio.Event()
        self._segments: int | None = None
        self._asked: float | None = None  # когда спросили состояние
        self._lag: float | None = None
        self._overlay = None
        self._timer: tuple[float, float] | None = None
        self._listeners: set = set()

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
    def comet(self, hue: float) -> None:
        self._overlay = fx.comet(self.ctx, hue)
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
        if self._client.services.get_characteristic(CHAR_WRITE) is None:
            # после обрыва в кэше остаётся пустой список служб
            await self._client.clear_cache()
            raise ConnectionError("список служб устарел, подключаюсь заново")
        await self._client.start_notify(CHAR_NOTIFY, self._on_notify)
        self._segments = self._asked = self._lag = None
        self.connected, self.error = True, None
        self.notify()

    def _on_notify(self, _c, _d) -> None:
        self._ack.set()
        if self._asked is not None:
            self._lag, self._asked = time.monotonic() - self._asked, None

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
        self._seq = (self._seq + 1) & 0xFF
        cap = min(196, max(20, (self._client.mtu_size or 23) - 4)) if (self._client.mtu_size or 0) > 60 else 182
        n, first = len(payload), cap - 8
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
        for p in pk:
            await self._client.write_gatt_char(CHAR_WRITE, p, response=False)

    async def _sync(self, timeout: float = 4.0) -> float:
        """Спросить состояние: ответ приходит, когда очередь кадров разобрана."""
        self._ack.clear()
        t = time.monotonic()
        await self._send(bytes([0xEA, 0x81, 0x8A, 0x8B]))
        try:
            await asyncio.wait_for(self._ack.wait(), timeout)
        except TimeoutError:
            _LOGGER.debug("Ёлка: нет ответа на запрос состояния")
        return time.monotonic() - t

    async def _power(self, on: bool) -> None:
        p = bytes([0x3B, 0x23 if on else 0x24, 0, 0, 0, 0, 0, 0, 0, 0x32, 0, 0])
        await self._send(p + bytes([sum(p) & 255]), 0x0B)

    async def _segs(self, n: int) -> None:
        if self._segments != n:
            await self._send(bytes([0xE0, 0x14, 1, 0, 0, 150, n, 0]))
            self._segments = n
            await asyncio.sleep(0.4)

    async def _frame(self, cols) -> None:
        b = self.brightness / 255
        o = bytearray([0xE1, 0x04, 1, 0, 1, 0x50, 0x64, 0, len(cols)])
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
            t0, dur = self._timer
            self.playing = "timer"
            return fx.progress(self.ctx, lambda: (time.monotonic() - t0) / dur), True
        if not self.effect:
            self.playing = None
            return None, False
        if self.effect == RANDOM:
            pool = [k for k in fx.EFFECTS if k not in NO_RANDOM and k != self.playing]
            key = random.choice(pool)
        else:
            key = NAMES[self.effect]
        self.playing = key
        _, fn, dark = fx.EFFECTS[key]
        if key == "level":
            return fn(self.ctx, self._power_level), dark
        if key == "countdown":
            return fn(self.ctx, self._to_midnight), dark
        return fn(self.ctx), dark

    async def _run(self) -> None:
        fails = 0
        while True:
            if fails and not self.on:
                return  # выключили, пока связи нет: не долбить гирлянду
            try:
                await self._connect()
                if await self._play():
                    return
                fails = 0
            except asyncio.CancelledError:
                raise
            except Exception as e:  # noqa: BLE001
                fails += 1
                self.error = str(e) or type(e).__name__
                _LOGGER.log(logging.WARNING if fails == 1 else logging.DEBUG, "Ёлка: %s", self.error)
                await self._disconnect()
                await asyncio.sleep(min(60, 4 * fails))

    async def _play(self) -> bool:
        """Крутит кадры. True = всё сделано, соединение отпущено."""
        await self._power(self.on or self._overlay is not None)
        fps, missed = 8.0, 0
        while True:
            gid = self._gen_id
            self._wake.clear()
            gen, dark = self._make() if self.on else (None, False)
            self.notify()
            if self.on:
                await self._power(True)
            await self._segs(1 if dark else 2)
            start = tick = mark = time.monotonic()
            sent = 0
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
                elif gen is not None:
                    cols = next(gen)
                else:
                    await self._frame([(self.rgb_hs[0], self.rgb_hs[1], 100)] * 150)
                    await self._sync()
                    self.fps = 0.0
                    # ровный цвет: через 5 секунд отпускаем гирлянду для приложения
                    try:
                        await asyncio.wait_for(self._wake.wait(), 5)
                        self._wake.clear()
                        continue
                    except TimeoutError:
                        await self._disconnect()
                        return gid == self._gen_id and self._overlay is None
                await self._frame(cols)
                sent += 1
                now = time.monotonic()
                if now - mark > 5:
                    self.fps = round(sent / (now - mark), 1)
                    # проверка связи не останавливает кадры
                    if self._asked is not None:
                        missed += 1
                        fps = max(FPS_MIN, fps * 0.8)
                        if missed >= 4:
                            raise ConnectionError("гирлянда перестала отвечать")
                    else:
                        missed = 0
                        if self._lag is not None and self._lag > 0.6:
                            fps = max(FPS_MIN, fps * 0.85)
                        elif self._lag is not None and self._lag < 0.3:
                            fps = min(FPS_MAX, fps + 0.5)
                    self._lag, self._asked = None, time.monotonic()
                    await self._send(bytes([0xEA, 0x81, 0x8A, 0x8B]))
                    self.notify()
                    mark, sent = time.monotonic(), 0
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
