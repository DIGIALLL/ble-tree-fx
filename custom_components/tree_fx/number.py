"""Скорость и длительность эффекта в режиме «Случайно»."""
from homeassistant.components.number import NumberMode, RestoreNumber

from .entity import TreeEntity


async def async_setup_entry(hass, entry, async_add_entities) -> None:
    c = entry.runtime_data
    async_add_entities([
        TreeNumber(c, "speed", "Скорость", 25, 300, 5, "%", "mdi:speedometer"),
        TreeNumber(c, "cycle", "Смена эффекта", 15, 600, 15, "s", "mdi:timer-sync-outline"),
    ])


class TreeNumber(TreeEntity, RestoreNumber):
    _attr_mode = NumberMode.SLIDER

    def __init__(self, ctl, key, name, lo, hi, step, unit, icon) -> None:
        super().__init__(ctl, key)
        self.key = key
        self._attr_name, self._attr_icon = name, icon
        self._attr_native_min_value, self._attr_native_max_value, self._attr_native_step = lo, hi, step
        self._attr_native_unit_of_measurement = unit

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        d = await self.async_get_last_number_data()
        if d and d.native_value is not None:
            setattr(self.ctl, self.key, d.native_value)

    @property
    def native_value(self):
        return getattr(self.ctl, self.key)

    async def async_set_native_value(self, value: float) -> None:
        setattr(self.ctl, self.key, value)
        if self.key == "speed":
            self.ctl.refresh()
        else:
            self.ctl.notify()
