"""Coordinator: fetches ANEEL data and calculates the rate."""

from dataclasses import dataclass, field
from datetime import date
import logging
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import STATE_UNAVAILABLE, STATE_UNKNOWN, UnitOfEnergy
from homeassistant.core import (
    CALLBACK_TYPE,
    Event,
    EventStateChangedData,
    HomeAssistant,
    callback,
)
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.event import async_track_state_change_event
from homeassistant.helpers.storage import Store
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed
from homeassistant.util import dt as dt_util

from . import aneel, wattcerto
from .calculation import (
    Taxes,
    cycle_from_day,
    icms_for,
    project_consumption,
    regime_on,
    tax_factor,
)
from .const import (
    AUTOMATIC,
    CONF_AGENT,
    CONF_BILL_REGIME,
    CONF_CBS_IBS,
    CONF_CBS_IN_ICMS_BASE,
    CONF_CBS_START,
    CONF_CONSUMPTION_SENSOR,
    CONF_CYCLE_START_DAY,
    CONF_FLAG,
    CONF_ICMS,
    CONF_ICMS_MODE,
    CONF_PIS_COFINS,
    CONF_RATE,
    CONF_RATE_TYPE,
    CONF_STATE,
    DEFAULT_CBS_START,
    DOMAIN,
    EARLY_CYCLE_DAYS,
    FALLBACK_SURCHARGES,
    GREEN,
    ICMS_BY_CONSUMPTION,
    PROVISIONAL_INTERVAL,
    RETRY_INTERVAL,
    UPDATE_INTERVAL,
    WATT_CERTO_ATTRIBUTION,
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
    icms_rate: float = 0.0
    icms_details: dict[str, Any] = field(default_factory=dict)
    projected_kwh: float | None = None


_ENERGY_TO_KWH = {
    UnitOfEnergy.WATT_HOUR: 0.001,
    UnitOfEnergy.KILO_WATT_HOUR: 1.0,
    UnitOfEnergy.MEGA_WATT_HOUR: 1000.0,
}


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
        self._cycle_store: Store[dict] = Store(
            hass, 1, f"{DOMAIN}.{entry.entry_id}.cycle"
        )
        self.cycle: dict[str, float | None] = {"last_value": None, "last_total": None}
        self._last_icms_rate: float | None = None

    @property
    def icms_by_consumption(self) -> bool:
        """Whether ICMS follows the consumption bracket."""
        options = self.config_entry.options
        return bool(
            self.agent
            and options.get(CONF_ICMS_MODE) == ICMS_BY_CONSUMPTION
            and options.get(CONF_CONSUMPTION_SENSOR)
        )

    async def async_load_cycle(self) -> None:
        """Load the consumption seen in previous cycles."""
        if saved := await self._cycle_store.async_load():
            self.cycle.update(saved)

    @callback
    def async_track_consumption(self) -> CALLBACK_TYPE | None:
        """Follow the consumption sensor to switch brackets as it grows."""
        if not self.icms_by_consumption:
            return None
        sensor = self.config_entry.options[CONF_CONSUMPTION_SENSOR]
        if (value := self.consumption_kwh()) is not None:
            self.cycle["last_value"] = value

        @callback
        def _changed(event: Event[EventStateChangedData]) -> None:
            value = self.consumption_kwh()
            if value is None:
                return
            previous = self.cycle["last_value"]
            if previous is not None and previous > 1 and value < previous / 2:
                # The sensor started a new cycle: keep the total of the last one.
                self.cycle["last_total"] = previous
            self.cycle["last_value"] = value
            self._cycle_store.async_delay_save(lambda: self.cycle, 60)
            before = self._last_icms_rate
            result = self.calculate()
            if result and result.icms_rate != before:
                self.async_update_listeners()

        return async_track_state_change_event(self.hass, sensor, _changed)

    def consumption_kwh(self) -> float | None:
        """Current reading of the consumption sensor, in kWh."""
        sensor = self.config_entry.options.get(CONF_CONSUMPTION_SENSOR)
        state = self.hass.states.get(sensor) if sensor else None
        if state is None or state.state in (STATE_UNAVAILABLE, STATE_UNKNOWN):
            return None
        try:
            value = float(state.state)
        except ValueError:
            return None
        unit = state.attributes.get("unit_of_measurement", UnitOfEnergy.KILO_WATT_HOUR)
        factor = _ENERGY_TO_KWH.get(unit)
        return value * factor if factor is not None and value >= 0 else None

    def _meter_states(self) -> list:
        """The consumption sensor, or the meters it adds up (min_max/group)."""
        sensor = self.config_entry.options.get(CONF_CONSUMPTION_SENSOR)
        if not sensor or (state := self.hass.states.get(sensor)) is None:
            return []
        members = state.attributes.get("entity_id")
        if isinstance(members, (list, tuple)):
            states = [self.hass.states.get(member) for member in members]
            return [state, *(s for s in states if s is not None)]
        return [state]

    def cycle_window(self) -> tuple[Any, Any, str]:
        """Cycle start and end, read from utility_meter attributes when present."""
        for state in self._meter_states():
            start = dt_util.parse_datetime(
                str(state.attributes.get("last_reset") or "")
            )
            end = dt_util.parse_datetime(str(state.attributes.get("next_reset") or ""))
            if start and end and start < end:
                return start, end, "meter"
        start, end = cycle_from_day(
            dt_util.now(), self.config_entry.options.get(CONF_CYCLE_START_DAY, 1)
        )
        return start, end, "start_day"

    def previous_cycle_kwh(self) -> float | None:
        """Total of the last cycle, from utility_meter "last_period" when present."""
        states = self._meter_states()
        if not states:
            return self.cycle.get("last_total")
        own = states[0].attributes.get("last_period")
        values = (
            [own]
            if own is not None
            else [s.attributes.get("last_period") for s in states[1:]]
        )
        try:
            total = sum(float(value) for value in values) if values else None
        except (TypeError, ValueError):
            total = None
        return total if total else self.cycle.get("last_total")

    async def _with_icms(self, data: dict) -> dict:
        """Add this distributor's ICMS brackets, keeping the saved ones on failure."""
        if not self.icms_by_consumption:
            return data
        try:
            brackets = await wattcerto.fetch(async_get_clientsession(self.hass))
        except wattcerto.WattCertoError as err:
            _LOGGER.warning("Using the last saved ICMS brackets: %s", err)
            return data
        return {
            **data,
            "icms": brackets.get(self.agent),
            "icms_fetched_at": dt_util.utcnow().isoformat(),
        }

    def _icms(self, data: dict) -> tuple[float, dict[str, Any], float | None]:
        """ICMS rate (%), details for the sensors and projected consumption."""
        fixed = self.config_entry.options[CONF_ICMS]
        if not self.icms_by_consumption:
            return fixed, {"icms_mode": "fixed", "icms_rate": fixed}, None
        states = data.get("icms") or {}
        state = self.config_entry.options.get(CONF_STATE)
        if state not in states and len(states) == 1:
            state = next(iter(states))
        entry = states.get(state)
        consumed = self.consumption_kwh()
        if consumed is None:
            consumed = self.cycle.get("last_value")
        if entry is None or consumed is None:
            reason = "no_brackets" if entry is None else "no_consumption"
            return (
                fixed,
                {
                    "icms_mode": "fixed_fallback",
                    "icms_rate": fixed,
                    "icms_fallback_reason": reason,
                },
                None,
            )
        start, end, cycle_source = self.cycle_window()
        projected, elapsed = project_consumption(consumed, dt_util.now(), start, end)
        basis, basis_kwh = "projection", projected
        if elapsed < EARLY_CYCLE_DAYS and (previous := self.previous_cycle_kwh()):
            basis, basis_kwh = "previous_cycle", previous
        rate, (above, up_to, _rate) = icms_for(entry["brackets"], basis_kwh)
        bracket = f"{above:g}+ kWh" if up_to is None else f"{above:g}-{up_to:g} kWh"
        details = {
            "icms_mode": "by_consumption",
            "icms_rate": rate,
            "icms_bracket": bracket,
            "icms_basis": basis,
            "icms_state": state,
            "cycle_start": start.date().isoformat(),
            "cycle_source": cycle_source,
            "icms_law": entry.get("source"),
            "icms_source": WATT_CERTO_ATTRIBUTION,
            "icms_read_on": entry.get("read_on"),
        }
        return rate, details, projected

    async def _async_update_data(self) -> dict:
        try:
            data = await aneel.fetch(async_get_clientsession(self.hass), self.agent)
        except aneel.AneelError as err:
            self.update_interval = RETRY_INTERVAL
            saved = self.data or await self._store.async_load()
            if saved:
                _LOGGER.warning("Using the last saved ANEEL data: %s", err)
                return await self._with_icms({**saved, "from_cache": True})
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
        previous = self.data or await self._store.async_load() or {}
        for key in ("icms", "icms_fetched_at"):
            if key in previous:
                data.setdefault(key, previous[key])
        data = await self._with_icms(data)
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
        icms_rate, icms_details, projected = self._icms(data)
        if data is self.data:
            self._last_icms_rate = icms_rate
        taxes = Taxes(
            icms=icms_rate / 100,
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
            icms_rate=icms_rate,
            icms_details=icms_details,
            projected_kwh=projected,
        )
