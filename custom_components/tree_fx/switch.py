"""Переключатель «Эффекты до макушки»."""
from homeassistant.components.switch import SwitchEntity
from homeassistant.helpers.restore_state import RestoreEntity

from .entity import TreeEntity


async def async_setup_entry(hass, entry, async_add_entities) -> None:
    async_add_entities([FullSwitch(entry.runtime_data, "full")])


class FullSwitch(TreeEntity, SwitchEntity, RestoreEntity):
    _attr_name = "Эффекты до макушки"
    _attr_icon = "mdi:arrow-up-bold"

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        last = await self.async_get_last_state()
        self.ctl.set_full(bool(last and last.state == "on"))

    @property
    def is_on(self) -> bool:
        return self.ctl.full

    async def async_turn_on(self, **kw) -> None:
        self.ctl.set_full(True)

    async def async_turn_off(self, **kw) -> None:
        self.ctl.set_full(False)
