"""Sensores da integração Tarifa de Energia BR."""

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorEntityDescription,
    SensorStateClass,
)
from homeassistant.const import PERCENTAGE, EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.device_registry import DeviceEntryType, DeviceInfo
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity
from homeassistant.util import dt as dt_util

from . import TarifaConfigEntry
from .const import BANDEIRAS, CONF_DISTRIBUIDORA, DOMAIN
from .coordinator import Resultado, TarifaCoordinator

RS_KWH = "R$/kWh"


@dataclass(frozen=True, kw_only=True)
class TarifaDescription(SensorEntityDescription):
    """Descrição de um sensor calculado."""

    valor: Callable[[Resultado], float | str]
    atributos: Callable[[Resultado], dict[str, Any]] = lambda r: {}


SENSORES = (
    TarifaDescription(
        key="tarifa_final",
        translation_key="tarifa_final",
        icon="mdi:cash",
        native_unit_of_measurement=RS_KWH,
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=4,
        valor=lambda r: round(r.tarifa_final, 6),
        atributos=lambda r: {
            "bandeira": r.bandeira,
            "bandeira_provisoria": r.provisoria,
            "regime_impostos": r.regime,
        },
    ),
    TarifaDescription(
        key="tarifa_sem_impostos",
        translation_key="tarifa_sem_impostos",
        icon="mdi:cash-minus",
        native_unit_of_measurement=RS_KWH,
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=4,
        valor=lambda r: round(r.base_sem_impostos, 6),
    ),
    TarifaDescription(
        key="adicional_bandeira",
        translation_key="adicional_bandeira",
        icon="mdi:cash-plus",
        native_unit_of_measurement=RS_KWH,
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=5,
        valor=lambda r: round(r.adicional_com_impostos, 6),
        atributos=lambda r: {"sem_impostos": round(r.adicional, 6)},
    ),
    TarifaDescription(
        key="bandeira",
        translation_key="bandeira",
        icon="mdi:flag",
        device_class=SensorDeviceClass.ENUM,
        options=BANDEIRAS,
        valor=lambda r: r.bandeira,
        atributos=lambda r: {
            "competencia": r.competencia,
            "provisoria": r.provisoria,
            "forcada": r.forcada,
        },
    ),
    TarifaDescription(
        key="carga_impostos",
        translation_key="carga_impostos",
        icon="mdi:percent",
        native_unit_of_measurement=PERCENTAGE,
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=1,
        entity_category=EntityCategory.DIAGNOSTIC,
        valor=lambda r: round(r.carga_impostos, 2),
        atributos=lambda r: {"regime": r.regime},
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: TarifaConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Cria os sensores."""
    coordinator = entry.runtime_data
    async_add_entities(
        [
            *(TarifaSensor(coordinator, d) for d in SENSORES),
            UltimaConsultaSensor(coordinator),
        ]
    )


class _Base(CoordinatorEntity[TarifaCoordinator], SensorEntity):
    _attr_has_entity_name = True
    _attr_attribution = "Dados abertos da ANEEL"

    def __init__(self, coordinator: TarifaCoordinator, chave: str) -> None:
        super().__init__(coordinator)
        entry = coordinator.config_entry
        self._attr_unique_id = f"{entry.entry_id}_{chave}"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, entry.entry_id)},
            name=f"Energia {entry.data[CONF_DISTRIBUIDORA]}",
            manufacturer=entry.data[CONF_DISTRIBUIDORA],
            entry_type=DeviceEntryType.SERVICE,
        )


class TarifaSensor(_Base):
    """Sensor calculado a partir da tarifa e da bandeira."""

    entity_description: TarifaDescription

    def __init__(
        self, coordinator: TarifaCoordinator, description: TarifaDescription
    ) -> None:
        """Inicializa o sensor."""
        super().__init__(coordinator, description.key)
        self.entity_description = description

    @property
    def available(self) -> bool:
        """Disponível sempre que houver bandeira conhecida."""
        return super().available and self.coordinator.calcular() is not None

    @property
    def native_value(self) -> float | str | None:
        """Valor atual."""
        resultado = self.coordinator.calcular()
        return self.entity_description.valor(resultado) if resultado else None

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        """Atributos extras."""
        resultado = self.coordinator.calcular()
        return self.entity_description.atributos(resultado) if resultado else None


class UltimaConsultaSensor(_Base):
    """Horário da última leitura bem-sucedida da ANEEL."""

    _attr_translation_key = "ultima_consulta"
    _attr_device_class = SensorDeviceClass.TIMESTAMP
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    def __init__(self, coordinator: TarifaCoordinator) -> None:
        """Inicializa o sensor."""
        super().__init__(coordinator, "ultima_consulta")

    @property
    def native_value(self):
        """Data e hora da consulta."""
        valor = self.coordinator.data.get("consultado_em")
        return dt_util.parse_datetime(valor) if valor else None

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Informa se os dados vieram da cópia salva."""
        return {"em_cache": self.coordinator.data["em_cache"]}
