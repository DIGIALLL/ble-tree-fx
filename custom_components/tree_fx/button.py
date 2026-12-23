"""Кнопки: следующий эффект и комета."""
from homeassistant.components.button import ButtonEntity

from . import effects as fx
from .const import RANDOM
from .controller import NO_RANDOM
from .entity import TreeEntity


async def async_setup_entry(hass, entry, async_add_entities) -> None:
    c = entry.runtime_data
    async_add_entities([NextButton(c, "next"), CometButton(c, "comet")])


class NextButton(TreeEntity, ButtonEntity):
    _attr_name = "Следующий эффект"
    _attr_icon = "mdi:skip-next"

    async def async_press(self) -> None:
        c = self.ctl
        if c.effect != RANDOM:
            names = [v[0] for k, v in (fx.EFFECTS | fx.DRAWINGS).items() if k not in NO_RANDOM]
            c.effect = names[(names.index(c.effect) + 1) % len(names)] if c.effect in names else names[0]
        c.on, c._timer = True, None
        c.apply()


class CometButton(TreeEntity, ButtonEntity):
    _attr_name = "Комета"
    _attr_icon = "mdi:creation"

    async def async_press(self) -> None:
        self.ctl.comet(45)
