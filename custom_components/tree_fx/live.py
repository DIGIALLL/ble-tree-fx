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


def _controller(hass: HomeAssistant):
    entries = hass.config_entries.async_loaded_entries(DOMAIN)
    return entries[0].runtime_data if entries else None


def _hex(cols, dark: bool, level: float) -> str:
    """200 цветов rrggbb: лампочки 151-200 повторяют 1-50 или погашены."""
    out = bytearray()
    for h, s, v in cols:
        out += bytes(int(255 * q) for q in colorsys.hsv_to_rgb(h / 360, s / 100, v / 100 * level))
    return (out + (bytes(150) if dark else out[:150])).hex()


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
                now = (ctl.playing, ctl.effect, ctl.on, ctl.speed, ctl._timer)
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
