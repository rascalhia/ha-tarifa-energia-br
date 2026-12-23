"""Coordinator: fetches ANEEL data and calculates the rate."""

from dataclasses import dataclass
from datetime import date
import logging

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.storage import Store
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed
from homeassistant.util import dt as dt_util

from . import aneel
from .calculation import Taxes, regime_on, tax_factor
from .const import (
    AUTOMATIC,
    CONF_AGENT,
    CONF_BILL_REGIME,
    CONF_CBS_IBS,
    CONF_CBS_IN_ICMS_BASE,
    CONF_CBS_START,
    CONF_FLAG,
    CONF_ICMS,
    CONF_PIS_COFINS,
    CONF_RATE,
    CONF_RATE_TYPE,
    DEFAULT_CBS_START,
    DOMAIN,
    FALLBACK_SURCHARGES,
    GREEN,
    PROVISIONAL_INTERVAL,
    RETRY_INTERVAL,
    UPDATE_INTERVAL,
    WITH_TAXES,
)

_LOGGER = logging.getLogger(__name__)


@dataclass(frozen=True)
class RateResult:
    """Rate for a given day. Prices in R$/kWh."""

    flag: str
    period: str
    provisional: bool
    forced: bool
    regime: str
    surcharge: float
    surcharge_with_taxes: float
    rate_without_taxes: float
    final_rate: float
    tax_burden: float
    rate_source: str
    cbs_start: str = ""
    resolution: str | None = None
    rate_valid_from: str | None = None
    rate_valid_until: str | None = None
    rate_provisional: bool = False


class TariffCoordinator(DataUpdateCoordinator[dict]):
    """Keeps ANEEL data, with an on-disk copy for outages."""

    config_entry: ConfigEntry

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry) -> None:
        """Initialize the coordinator."""
        super().__init__(
            hass,
            _LOGGER,
            config_entry=entry,
            name=DOMAIN,
            update_interval=UPDATE_INTERVAL,
        )
        self._store: Store[dict] = Store(hass, 1, f"{DOMAIN}.{entry.entry_id}")
        self.agent: str | None = entry.data.get(CONF_AGENT)

    async def _async_update_data(self) -> dict:
        try:
            data = await aneel.fetch(async_get_clientsession(self.hass), self.agent)
        except aneel.AneelError as err:
            self.update_interval = RETRY_INTERVAL
            saved = self.data or await self._store.async_load()
            if saved:
                _LOGGER.warning("Using the last saved ANEEL data: %s", err)
                return {**saved, "from_cache": True}
            if self.config_entry.options[CONF_FLAG] != AUTOMATIC:
                return {
                    "activations": {},
                    "surcharges": [],
                    "tariffs": None,
                    "fetched_at": None,
                    "from_cache": True,
                }
            raise UpdateFailed(str(err)) from err
        data["fetched_at"] = dt_util.utcnow().isoformat()
        await self._store.async_save(data)
        self.update_interval = (
            PROVISIONAL_INTERVAL if self.needs_fresh_data(data) else UPDATE_INTERVAL
        )
        return {**data, "from_cache": False}

    @property
    def cbs_start(self) -> date:
        """Day the CBS/IBS regime starts, as configured."""
        value = self.config_entry.options.get(CONF_CBS_START)
        return date.fromisoformat(value) if value else DEFAULT_CBS_START

    def needs_fresh_data(self, data: dict | None = None) -> bool:
        """Whether today's flag or rate is missing or carried over."""
        result = self.calculate(data)
        return result is None or result.provisional or result.rate_provisional

    def _flag(self, day: date, data: dict) -> tuple[str, str, bool, bool, float] | None:
        """Return flag, period, provisional, forced and R$/MWh."""
        month = f"{day:%Y-%m}"
        chosen = self.config_entry.options[CONF_FLAG]
        if chosen != AUTOMATIC:
            value = FALLBACK_SURCHARGES[chosen]
            if chosen != GREEN:
                for effective, flag, surcharge in data["surcharges"]:
                    if flag == chosen and effective <= day.isoformat():
                        value = surcharge
            return chosen, month, False, True, value
        months = [m for m in data["activations"] if m <= month]
        if not months:
            return None
        latest = max(months)
        flag, value = data["activations"][latest]
        return flag, latest, latest != month, False, value

    def calculate(self, data: dict | None = None) -> RateResult | None:
        """Calculate today's rate from the given or the current data."""
        data = self.data if data is None else data
        day = dt_util.now().date()
        if (found := self._flag(day, data)) is None:
            return None
        flag, period, provisional, forced, rs_mwh = found
        options = self.config_entry.options
        source = "manual"
        tariff: list | None = None
        rate_provisional = False
        if self.agent:
            source = "aneel"
            selected = aneel.select_tariff(data.get("tariffs") or [], day)
            if selected is None:
                return None
            tariff, rate_provisional = selected
        taxes = Taxes(
            icms=options[CONF_ICMS] / 100,
            pis_cofins=options[CONF_PIS_COFINS] / 100,
            cbs_ibs=options[CONF_CBS_IBS] / 100,
            cbs_in_icms_base=options[CONF_CBS_IN_ICMS_BASE],
        )
        base = tariff[2] + tariff[3] if tariff else options[CONF_RATE]
        if not tariff and options[CONF_RATE_TYPE] == WITH_TAXES:
            # Strip taxes using the regime of the bill the rate came from.
            base /= tax_factor(taxes, options[CONF_BILL_REGIME])
        regime = regime_on(day, self.cbs_start)
        factor = tax_factor(taxes, regime)
        surcharge = rs_mwh / 1000
        return RateResult(
            flag=flag,
            period=period,
            provisional=provisional,
            forced=forced,
            regime=regime,
            surcharge=surcharge,
            surcharge_with_taxes=surcharge * factor,
            rate_without_taxes=base,
            final_rate=(base + surcharge) * factor,
            tax_burden=(1 - 1 / factor) * 100,
            rate_source=source,
            cbs_start=self.cbs_start.isoformat(),
            resolution=tariff[4] if tariff else None,
            rate_valid_from=tariff[0] if tariff else None,
            rate_valid_until=tariff[1] if tariff else None,
            rate_provisional=rate_provisional,
        )
