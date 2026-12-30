"""Sensors for the Tarifa de Energia BR integration."""

from collections.abc import Callable
from dataclasses import dataclass
from datetime import timedelta
from typing import Any

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorEntityDescription,
    SensorStateClass,
)
from homeassistant.const import PERCENTAGE, EntityCategory, UnitOfEnergy
from homeassistant.core import HomeAssistant
from homeassistant.helpers.device_registry import DeviceEntryType, DeviceInfo
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.event import async_track_time_interval
from homeassistant.helpers.update_coordinator import CoordinatorEntity
from homeassistant.util import dt as dt_util

from . import TariffConfigEntry
from .const import CONF_DISTRIBUTOR, DOMAIN, FLAGS, WATT_CERTO_ATTRIBUTION
from .coordinator import RateResult, TariffCoordinator

RS_PER_KWH = "R$/kWh"


@dataclass(frozen=True, kw_only=True)
class TariffSensorDescription(SensorEntityDescription):
    """Description of a calculated sensor."""

    value_fn: Callable[[RateResult], float | str]
    attrs_fn: Callable[[RateResult], dict[str, Any]] = lambda r: {}


SENSORS = (
    TariffSensorDescription(
        key="final_rate",
        translation_key="final_rate",
        icon="mdi:cash",
        native_unit_of_measurement=RS_PER_KWH,
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=4,
        value_fn=lambda r: round(r.final_rate, 6),
        attrs_fn=lambda r: {
            "flag": r.flag,
            "flag_provisional": r.provisional,
            "rate_provisional": r.rate_provisional,
            "tax_regime": r.regime,
        },
    ),
    TariffSensorDescription(
        key="rate_without_taxes",
        translation_key="rate_without_taxes",
        icon="mdi:cash-minus",
        native_unit_of_measurement=RS_PER_KWH,
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=4,
        value_fn=lambda r: round(r.rate_without_taxes, 6),
        attrs_fn=lambda r: {
            "source": r.rate_source,
            "resolution": r.resolution,
            "valid_from": r.rate_valid_from,
            "valid_until": r.rate_valid_until,
            "provisional": r.rate_provisional,
        },
    ),
    TariffSensorDescription(
        key="flag_surcharge",
        translation_key="flag_surcharge",
        icon="mdi:cash-plus",
        native_unit_of_measurement=RS_PER_KWH,
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=5,
        value_fn=lambda r: round(r.surcharge_with_taxes, 6),
        attrs_fn=lambda r: {"without_taxes": round(r.surcharge, 6)},
    ),
    TariffSensorDescription(
        key="flag",
        translation_key="flag",
        icon="mdi:flag",
        device_class=SensorDeviceClass.ENUM,
        options=FLAGS,
        value_fn=lambda r: r.flag,
        attrs_fn=lambda r: {
            "period": r.period,
            "provisional": r.provisional,
            "forced": r.forced,
        },
    ),
    TariffSensorDescription(
        key="tax_burden",
        translation_key="tax_burden",
        icon="mdi:percent",
        native_unit_of_measurement=PERCENTAGE,
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=1,
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=lambda r: round(r.tax_burden, 2),
        attrs_fn=lambda r: {
            "regime": r.regime,
            "cbs_start": r.cbs_start,
            **r.icms_details,
        },
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: TariffConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Create the sensors."""
    coordinator = entry.runtime_data
    async_add_entities(
        [
            *(TariffSensor(coordinator, d) for d in SENSORS),
            LastUpdateSensor(coordinator),
            ProjectedConsumptionSensor(coordinator),
        ]
    )


class _BaseEntity(CoordinatorEntity[TariffCoordinator], SensorEntity):
    _attr_has_entity_name = True

    @property
    def attribution(self) -> str:
        """Data sources, with Watt Certo when its ICMS brackets are used."""
        if self.coordinator.icms_by_consumption:
            return f"ANEEL open data; {WATT_CERTO_ATTRIBUTION}"
        return "ANEEL open data"

    def __init__(self, coordinator: TariffCoordinator, key: str) -> None:
        super().__init__(coordinator)
        entry = coordinator.config_entry
        self._attr_unique_id = f"{entry.entry_id}_{key}"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, entry.entry_id)},
            name=f"Energia {entry.data[CONF_DISTRIBUTOR]}",
            manufacturer=entry.data[CONF_DISTRIBUTOR],
            entry_type=DeviceEntryType.SERVICE,
        )


class TariffSensor(_BaseEntity):
    """Sensor calculated from the rate and the tariff flag."""

    entity_description: TariffSensorDescription

    def __init__(
        self, coordinator: TariffCoordinator, description: TariffSensorDescription
    ) -> None:
        """Initialize the sensor."""
        super().__init__(coordinator, description.key)
        self.entity_description = description

    @property
    def available(self) -> bool:
        """Available whenever a flag is known."""
        return super().available and self.coordinator.calculate() is not None

    @property
    def native_value(self) -> float | str | None:
        """Current value."""
        result = self.coordinator.calculate()
        return self.entity_description.value_fn(result) if result else None

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        """Extra attributes."""
        result = self.coordinator.calculate()
        return self.entity_description.attrs_fn(result) if result else None


class LastUpdateSensor(_BaseEntity):
    """Time of the last successful ANEEL download."""

    _attr_translation_key = "last_update"
    _attr_device_class = SensorDeviceClass.TIMESTAMP
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    def __init__(self, coordinator: TariffCoordinator) -> None:
        """Initialize the sensor."""
        super().__init__(coordinator, "last_update")

    @property
    def native_value(self):
        """Download date and time."""
        value = self.coordinator.data.get("fetched_at")
        return dt_util.parse_datetime(value) if value else None

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Whether the data came from the saved copy."""
        return {"from_cache": self.coordinator.data["from_cache"]}


class ProjectedConsumptionSensor(_BaseEntity):
    """Projected consumption of the billing cycle, used to pick the ICMS bracket.

    Disabled by default: it changes often and is only useful to check the
    bracket choice.
    """

    _attr_translation_key = "projected_consumption"
    _attr_native_unit_of_measurement = UnitOfEnergy.KILO_WATT_HOUR
    _attr_suggested_display_precision = 0
    _attr_entity_category = EntityCategory.DIAGNOSTIC
    _attr_entity_registry_enabled_default = False
    _attr_icon = "mdi:chart-line"

    def __init__(self, coordinator: TariffCoordinator) -> None:
        """Initialize the sensor."""
        super().__init__(coordinator, "projected_consumption")

    async def async_added_to_hass(self) -> None:
        """Refresh the projection every 15 minutes."""
        await super().async_added_to_hass()
        self.async_on_remove(
            async_track_time_interval(
                self.hass,
                lambda _now: self.async_write_ha_state(),
                timedelta(minutes=15),
            )
        )

    @property
    def available(self) -> bool:
        """Available while ICMS follows the consumption."""
        return super().available and self.native_value is not None

    @property
    def native_value(self) -> float | None:
        """Projected kWh for the cycle."""
        result = self.coordinator.calculate()
        if result is None or result.projected_kwh is None:
            return None
        return round(result.projected_kwh, 1)
