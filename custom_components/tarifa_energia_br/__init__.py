"""Integração Tarifa de Energia BR."""

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.event import async_track_time_change

from .coordinator import TarifaCoordinator

PLATFORMS = [Platform.SENSOR]

type TarifaConfigEntry = ConfigEntry[TarifaCoordinator]


async def async_setup_entry(hass: HomeAssistant, entry: TarifaConfigEntry) -> bool:
    """Configura a integração."""
    coordinator = TarifaCoordinator(hass, entry)
    await coordinator.async_config_entry_first_refresh()
    entry.runtime_data = coordinator

    @callback
    def _virada_do_dia(_agora) -> None:
        # Troca de mês ou de regime de impostos vale já à meia-noite.
        coordinator.async_update_listeners()

    entry.async_on_unload(
        async_track_time_change(hass, _virada_do_dia, hour=0, minute=0, second=1)
    )
    entry.async_on_unload(entry.add_update_listener(_recarregar))
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    return True


async def _recarregar(hass: HomeAssistant, entry: TarifaConfigEntry) -> None:
    await hass.config_entries.async_reload(entry.entry_id)


async def async_unload_entry(hass: HomeAssistant, entry: TarifaConfigEntry) -> bool:
    """Descarrega a integração."""
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
