"""Выбор «Верхушка»: как оформить верх, который повторяет низ."""
from homeassistant.components.select import SelectEntity
from homeassistant.helpers.restore_state import RestoreEntity

from .effects import CROWNS
from .entity import TreeEntity

KEYS = {v: k for k, v in CROWNS.items()}


async def async_setup_entry(hass, entry, async_add_entities) -> None:
    async_add_entities([CrownSelect(entry.runtime_data, "crown")])


class CrownSelect(TreeEntity, SelectEntity, RestoreEntity):
    _attr_name = "Верхушка"
    _attr_icon = "mdi:star"
    _attr_options = list(KEYS)

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        last = await self.async_get_last_state()
        if last and last.state in KEYS:
            self.ctl.set_crown(KEYS[last.state])

    @property
    def current_option(self) -> str:
        return CROWNS[self.ctl.crown]

    async def async_select_option(self, option: str) -> None:
        self.ctl.set_crown(KEYS[option])
