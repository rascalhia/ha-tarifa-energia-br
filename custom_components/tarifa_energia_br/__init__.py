"""The Tarifa de Energia BR integration."""

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.event import async_track_time_change

from .coordinator import TariffCoordinator

PLATFORMS = [Platform.SENSOR]

type TariffConfigEntry = ConfigEntry[TariffCoordinator]


async def async_setup_entry(hass: HomeAssistant, entry: TariffConfigEntry) -> bool:
    """Set up the integration."""
    coordinator = TariffCoordinator(hass, entry)
    await coordinator.async_config_entry_first_refresh()
    entry.runtime_data = coordinator

    @callback
    def _new_day(_now) -> None:
        # A new month or tax regime applies right at midnight.
        coordinator.async_update_listeners()

    entry.async_on_unload(
        async_track_time_change(hass, _new_day, hour=0, minute=0, second=1)
    )
    entry.async_on_unload(entry.add_update_listener(_reload))
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    return True


async def _reload(hass: HomeAssistant, entry: TariffConfigEntry) -> None:
    await hass.config_entries.async_reload(entry.entry_id)


async def async_unload_entry(hass: HomeAssistant, entry: TariffConfigEntry) -> bool:
    """Unload the integration."""
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
