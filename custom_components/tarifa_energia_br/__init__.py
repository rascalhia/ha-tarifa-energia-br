"""The Tarifa de Energia BR integration."""

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.event import async_track_time_change

from .const import PROVISIONAL_INTERVAL, UPDATE_INTERVAL
from .coordinator import TariffCoordinator

PLATFORMS = [Platform.SENSOR]

type TariffConfigEntry = ConfigEntry[TariffCoordinator]


async def async_setup_entry(hass: HomeAssistant, entry: TariffConfigEntry) -> bool:
    """Set up the integration."""
    coordinator = TariffCoordinator(hass, entry)
    await coordinator.async_load_cycle()
    await coordinator.async_config_entry_first_refresh()
    entry.runtime_data = coordinator

    @callback
    def _new_day(_now) -> None:
        # A new month or tax regime applies right at midnight.
        coordinator.async_update_listeners()
        if (
            coordinator.update_interval == UPDATE_INTERVAL
            and coordinator.needs_fresh_data()
        ):
            # A new month or rate period started without its data: look now
            # and keep looking every few hours until ANEEL publishes it.
            coordinator.update_interval = PROVISIONAL_INTERVAL
            entry.async_create_background_task(
                hass,
                coordinator.async_request_refresh(),
                "tarifa_energia_br_new_period",
            )

    entry.async_on_unload(
        async_track_time_change(hass, _new_day, hour=0, minute=0, second=1)
    )
    if unsubscribe := coordinator.async_track_consumption():
        entry.async_on_unload(unsubscribe)
    entry.async_on_unload(entry.add_update_listener(_reload))
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    return True


async def _reload(hass: HomeAssistant, entry: TariffConfigEntry) -> None:
    await hass.config_entries.async_reload(entry.entry_id)


async def async_unload_entry(hass: HomeAssistant, entry: TariffConfigEntry) -> bool:
    """Unload the integration."""
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
