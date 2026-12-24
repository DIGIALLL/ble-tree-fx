"""Выбор «Верхушка» и «Цвета эффектов»."""
from homeassistant.components.select import SelectEntity
from homeassistant.helpers.restore_state import RestoreEntity

from .effects import CROWNS
from .entity import TreeEntity
from .palette import PALETTES


async def async_setup_entry(hass, entry, async_add_entities) -> None:
    c = entry.runtime_data
    async_add_entities([
        TreeSelect(c, "crown", "Верхушка", "mdi:star", CROWNS, c.set_crown),
        TreeSelect(c, "palette", "Цвета эффектов", "mdi:palette", {k: v[0] for k, v in PALETTES.items()}, c.set_palette),
    ])


class TreeSelect(TreeEntity, SelectEntity, RestoreEntity):
    def __init__(self, ctl, key, name, icon, names, setter) -> None:
        super().__init__(ctl, key)
        self.key, self.names, self.setter = key, names, setter
        self._attr_name, self._attr_icon, self._attr_options = name, icon, list(names.values())

    def _set(self, option: str) -> None:
        self.setter(next(k for k, v in self.names.items() if v == option))

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        last = await self.async_get_last_state()
        if last and last.state in self._attr_options:
            self._set(last.state)

    @property
    def current_option(self) -> str:
        return self.names[getattr(self.ctl, self.key)]

    async def async_select_option(self, option: str) -> None:
        self._set(option)
