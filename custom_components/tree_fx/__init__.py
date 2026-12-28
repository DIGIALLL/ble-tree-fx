"""Анимации для ёлочной гирлянды Surplife (IOTBT, продукт 170)."""
import voluptuous as vol
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant, ServiceCall
from homeassistant.helpers import config_validation as cv, entity_registry as er

from .const import CONF_ADDRESS, CONF_OUTLET, CONF_POWER, DOMAIN
from .controller import TreeController
from .live import async_setup_live

PLATFORMS = [Platform.LIGHT, Platform.NUMBER, Platform.BUTTON, Platform.SELECT]


CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)


async def async_setup(hass: HomeAssistant, config) -> bool:
    await async_setup_live(hass)
    return True


async def _options_changed(hass: HomeAssistant, entry: ConfigEntry) -> None:
    entry.runtime_data.outlet = entry.options.get(CONF_OUTLET)


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    ctl = TreeController(hass, entry.data[CONF_ADDRESS].upper(), entry.data.get(CONF_POWER), entry.options.get(CONF_OUTLET))
    entry.runtime_data = ctl
    entry.async_on_unload(entry.add_update_listener(_options_changed))
    reg = er.async_get(hass)  # до 1.3.0 был переключатель «Эффекты до макушки», теперь выбор «Верхушка»
    if old := reg.async_get_entity_id("switch", DOMAIN, f"{ctl.address}_full"):
        reg.async_remove(old)

    async def timer(call: ServiceCall) -> None:
        ctl.timer(call.data["minutes"] * 60)

    async def comet(call: ServiceCall) -> None:
        ctl.comet(call.data["hue"])

    hass.services.async_register(DOMAIN, "timer", timer, vol.Schema({vol.Required("minutes"): vol.All(vol.Coerce(float), vol.Range(0, 600))}))
    hass.services.async_register(DOMAIN, "comet", comet, vol.Schema({vol.Optional("hue", default=45): vol.All(vol.Coerce(int), vol.Range(0, 359))}))
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    return True


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    ok = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    if ok:
        await entry.runtime_data.stop()
        hass.services.async_remove(DOMAIN, "timer")
        hass.services.async_remove(DOMAIN, "comet")
    return ok
