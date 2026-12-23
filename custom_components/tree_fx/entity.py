"""Общее для сущностей."""
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity import Entity

from .const import DOMAIN


class TreeEntity(Entity):
    _attr_has_entity_name = True
    _attr_should_poll = False

    def __init__(self, ctl, key: str) -> None:
        self.ctl = ctl
        self._attr_unique_id = f"{ctl.address}_{key}"
        self._attr_device_info = DeviceInfo(identifiers={(DOMAIN, ctl.address)}, name="Ёлка", manufacturer="Zengge / Surplife", model="IOTBT 170, 200 LED")

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        self.async_on_remove(self.ctl.add_listener(self.async_write_ha_state))
