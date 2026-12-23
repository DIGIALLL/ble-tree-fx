"""Ёлка как лампа: включение, яркость, цвет, эффекты."""
from homeassistant.components.light import ATTR_BRIGHTNESS, ATTR_EFFECT, ATTR_HS_COLOR, ColorMode, LightEntity, LightEntityFeature
from homeassistant.helpers.restore_state import RestoreEntity

from . import effects as fx
from .const import RANDOM
from .entity import TreeEntity

EFFECT_OFF = "off"


async def async_setup_entry(hass, entry, async_add_entities) -> None:
    async_add_entities([TreeLight(entry.runtime_data)])


class TreeLight(TreeEntity, LightEntity, RestoreEntity):
    _attr_name = None
    _attr_icon = "mdi:pine-tree"
    _attr_supported_color_modes = {ColorMode.HS}
    _attr_color_mode = ColorMode.HS
    _attr_supported_features = LightEntityFeature.EFFECT
    _attr_effect_list = [EFFECT_OFF, RANDOM, *(v[0] for v in (fx.EFFECTS | fx.DRAWINGS).values())]

    def __init__(self, ctl) -> None:
        super().__init__(ctl, "light")

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        if last := await self.async_get_last_state():
            a = last.attributes
            self.ctl.brightness = a.get(ATTR_BRIGHTNESS) or 255
            if a.get(ATTR_EFFECT) in self._attr_effect_list[1:]:
                self.ctl.effect = a[ATTR_EFFECT]
            if last.state == "on":
                self.ctl.on = True
                self.ctl.apply()

    @property
    def is_on(self):
        return self.ctl.on

    @property
    def brightness(self):
        return self.ctl.brightness

    @property
    def hs_color(self):
        return self.ctl.rgb_hs

    @property
    def effect(self):
        return self.ctl.effect or EFFECT_OFF

    @property
    def extra_state_attributes(self):
        k = self.ctl.playing
        return {
            "playing": "Таймер" if k == "timer" else (fx.EFFECTS | fx.DRAWINGS)[k][0] if k else None,
            "self_running": k in fx.DRAWINGS and self.ctl.on,
            "connected": self.ctl.connected,
            "fps": self.ctl.fps,
            "error": self.ctl.error,
        }

    async def async_turn_on(self, **kw) -> None:
        c, was, restart = self.ctl, self.ctl.on, False
        if ATTR_BRIGHTNESS in kw:
            c.brightness = kw[ATTR_BRIGHTNESS]
        if ATTR_HS_COLOR in kw:
            c.rgb_hs, c.effect, c._timer, restart = kw[ATTR_HS_COLOR], None, None, True
        if ATTR_EFFECT in kw:
            c.effect = None if kw[ATTR_EFFECT] == EFFECT_OFF else kw[ATTR_EFFECT]
            c._timer, restart = None, True
        c.on = True
        # яркость при идущем эффекте подхватится со следующего кадра
        if restart or not was or not c.effect:
            c.apply()
        else:
            c.refresh()

    async def async_turn_off(self, **kw) -> None:
        self.ctl.on, self.ctl._timer = False, None
        self.ctl.apply()
