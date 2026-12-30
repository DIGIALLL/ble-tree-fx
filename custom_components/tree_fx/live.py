"""Живой 3D-вид (карточка + поток кадров) и приём звука. Всё через WebSocket самого HA."""
from __future__ import annotations

import asyncio
import colorsys
import os
import time

import voluptuous as vol
from homeassistant.components import websocket_api
from homeassistant.components.frontend import add_extra_js_url
from homeassistant.components.http import StaticPathConfig
from homeassistant.core import HomeAssistant, callback

from . import effects as fx
from .const import DOMAIN

CARD_URL = "/tree_fx/tree-fx-card.js"
VERSION = "1.1.0"
VIEW_FPS = 8


async def async_setup_live(hass: HomeAssistant) -> None:
    path = os.path.join(os.path.dirname(__file__), "tree-fx-card.js")
    await hass.http.async_register_static_paths([StaticPathConfig(CARD_URL, path, False)])
    add_extra_js_url(hass, f"{CARD_URL}?v={VERSION}")
    websocket_api.async_register_command(hass, ws_view)
    websocket_api.async_register_command(hass, ws_audio)
    websocket_api.async_register_command(hass, ws_tune)


def _controller(hass: HomeAssistant):
    entries = hass.config_entries.async_loaded_entries(DOMAIN)
    return entries[0].runtime_data if entries else None


def _hex(cols, dark: bool, level: float) -> str:
    """200 цветов rrggbb: лампочки 151-200 повторяют 1-50 или погашены."""
    out = bytearray()
    for h, s, v in fx.physical(cols, dark):
        out += bytes(int(255 * q) for q in colorsys.hsv_to_rgb(h / 360, s / 100, v / 100 * level))
    return out.hex()


@websocket_api.websocket_command({vol.Required("type"): "tree_fx/view"})
@callback
def ws_view(hass, connection, msg) -> None:
    """Подписка на кадры для карточки."""
    ctl = _controller(hass)
    if ctl is None:
        connection.send_error(msg["id"], "not_loaded", "Интеграция не настроена")
        return

    async def pump() -> None:
        key = gen = None
        dark, stamp, last = False, None, None
        while True:
            level = 0.25 + 0.75 * ctl.brightness / 255
            if ctl.live and time.monotonic() - ctl.live[0] < 1:
                real, (cols, dark) = True, ctl.live[1:]
                key = None
            else:
                real = False
                now = (ctl.playing, ctl.effect, ctl.on, ctl.speed, ctl._timer, ctl.crown, str(ctl.ctx.pal))
                if key is None or stamp != now:
                    stamp = now
                    key, gen, dark = ctl.preview()
                if gen is not None:
                    cols = next(gen)
                elif key == "solid":
                    cols = [(ctl.rgb_hs[0], ctl.rgb_hs[1], 100)] * 150
                else:
                    cols = [fx.OFF] * 150
            data = {"c": _hex(cols, dark, level), "live": real}
            if data != last:
                connection.send_message(websocket_api.event_message(msg["id"], data))
                last = data
            await asyncio.sleep(1 / VIEW_FPS)

    task = hass.async_create_background_task(pump(), "tree_fx view")
    connection.subscriptions[msg["id"]] = task.cancel
    connection.send_result(msg["id"])
    connection.send_message(
        websocket_api.event_message(msg["id"], {"map": [[m["x"], m["h"], m["z"]] for m in fx.MAP]})
    )


@websocket_api.websocket_command(
    {
        vol.Required("type"): "tree_fx/audio",
        vol.Required("bands"): vol.All([vol.All(vol.Coerce(float), vol.Range(0, 1))], vol.Length(1, 8)),
        vol.Optional("beat", default=False): bool,
    }
)
@callback
def ws_audio(hass, connection, msg) -> None:
    """Громкость по полосам от программы на ПК. Не служба, чтобы не засорять журнал HA."""
    if ctl := _controller(hass):
        ctl.hear(msg["bands"], msg["beat"])
    connection.send_result(msg["id"])


@websocket_api.websocket_command(
    {
        vol.Required("type"): "tree_fx/tune",
        vol.Optional("gap_ms"): vol.All(vol.Coerce(float), vol.Range(0, 200)),
        vol.Optional("interval_ms"): vol.All(vol.Coerce(float), vol.Range(0, 200)),
        vol.Optional("ack"): vol.In([0, 1, 2]),
        vol.Optional("window"): vol.All(int, vol.Range(1, 20)),
        vol.Optional("fps_max"): vol.All(vol.Coerce(float), vol.Range(4, 20)),
    }
)
@websocket_api.require_admin
@callback
def ws_tune(hass, connection, msg) -> None:
    """Подбор темпа отправки под свой прокси, до перезапуска HA."""
    ctl = _controller(hass)
    if ctl is None:
        connection.send_error(msg["id"], "not_loaded", "Интеграция не настроена")
        return
    ctl.tuned = ctl.tuned or "gap_ms" in msg or "fps_max" in msg
    if "gap_ms" in msg:
        ctl.gap = msg["gap_ms"] / 1000
    ctl.interval = msg.get("interval_ms", ctl.interval)  # со следующего подключения
    ctl.ack = msg.get("ack", ctl.ack)
    ctl.window = msg.get("window", ctl.window)
    ctl.fps_max = msg.get("fps_max", ctl.fps_max)
    connection.send_result(msg["id"], {"ack": ctl.ack, "interval_ms": ctl.interval, "gap_ms": ctl.gap * 1000, "window": ctl.window, "fps_max": ctl.fps_max, "lost": ctl.lost})
