"""Coordenador: busca os dados da ANEEL e calcula a tarifa."""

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
from .calculo import Impostos, fator_impostos, regime_em
from .const import (
    ADICIONAIS_RESERVA,
    AUTOMATICA,
    COM_IMPOSTOS,
    CONF_BANDEIRA,
    CONF_CBS_IBS,
    CONF_CBS_NA_BASE_ICMS,
    CONF_ICMS,
    CONF_PIS_COFINS,
    CONF_REGIME_CONTA,
    CONF_TIPO_VALOR,
    CONF_VALOR,
    DOMAIN,
    INTERVALO,
    VERDE,
)

_LOGGER = logging.getLogger(__name__)


@dataclass(frozen=True)
class Resultado:
    """Tarifa calculada para um dia. Valores em R$/kWh."""

    bandeira: str
    competencia: str
    provisoria: bool
    forcada: bool
    regime: str
    adicional: float
    adicional_com_impostos: float
    base_sem_impostos: float
    tarifa_final: float
    carga_impostos: float


class TarifaCoordinator(DataUpdateCoordinator[dict]):
    """Mantém os dados da ANEEL, com cópia em disco para falhas."""

    config_entry: ConfigEntry

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry) -> None:
        """Inicializa o coordenador."""
        super().__init__(
            hass,
            _LOGGER,
            config_entry=entry,
            name=DOMAIN,
            update_interval=INTERVALO,
        )
        self._store: Store[dict] = Store(hass, 1, f"{DOMAIN}.bandeiras")

    async def _async_update_data(self) -> dict:
        try:
            dados = await aneel.buscar(async_get_clientsession(self.hass))
        except aneel.ErroAneel as erro:
            salvos = self.data or await self._store.async_load()
            if salvos:
                _LOGGER.warning("Usando os últimos dados salvos da ANEEL: %s", erro)
                return {**salvos, "em_cache": True}
            if self.config_entry.options[CONF_BANDEIRA] != AUTOMATICA:
                return {
                    "acionamentos": {},
                    "adicionais": [],
                    "consultado_em": None,
                    "em_cache": True,
                }
            raise UpdateFailed(str(erro)) from erro
        dados["consultado_em"] = dt_util.utcnow().isoformat()
        await self._store.async_save(dados)
        return {**dados, "em_cache": False}

    def _bandeira(self, dia: date) -> tuple[str, str, bool, bool, float] | None:
        """Retorna bandeira, competência, provisória, forçada e R$/MWh."""
        mes = f"{dia:%Y-%m}"
        escolhida = self.config_entry.options[CONF_BANDEIRA]
        if escolhida != AUTOMATICA:
            valor = ADICIONAIS_RESERVA[escolhida]
            if escolhida != VERDE:
                for vigencia, bandeira, adicional in self.data["adicionais"]:
                    if bandeira == escolhida and vigencia <= dia.isoformat():
                        valor = adicional
            return escolhida, mes, False, True, valor
        meses = [m for m in self.data["acionamentos"] if m <= mes]
        if not meses:
            return None
        ultimo = max(meses)
        bandeira, valor = self.data["acionamentos"][ultimo]
        return bandeira, ultimo, ultimo != mes, False, valor

    def calcular(self) -> Resultado | None:
        """Calcula a tarifa de hoje."""
        dia = dt_util.now().date()
        if (encontrada := self._bandeira(dia)) is None:
            return None
        bandeira, competencia, provisoria, forcada, rs_mwh = encontrada
        opcoes = self.config_entry.options
        impostos = Impostos(
            icms=opcoes[CONF_ICMS] / 100,
            pis_cofins=opcoes[CONF_PIS_COFINS] / 100,
            cbs_ibs=opcoes[CONF_CBS_IBS] / 100,
            cbs_na_base_icms=opcoes[CONF_CBS_NA_BASE_ICMS],
        )
        base = opcoes[CONF_VALOR]
        if opcoes[CONF_TIPO_VALOR] == COM_IMPOSTOS:
            # Retira os impostos da conta usando o regime da própria conta.
            base /= fator_impostos(impostos, opcoes[CONF_REGIME_CONTA])
        regime = regime_em(dia)
        fator = fator_impostos(impostos, regime)
        adicional = rs_mwh / 1000
        return Resultado(
            bandeira=bandeira,
            competencia=competencia,
            provisoria=provisoria,
            forcada=forcada,
            regime=regime,
            adicional=adicional,
            adicional_com_impostos=adicional * fator,
            base_sem_impostos=base,
            tarifa_final=(base + adicional) * fator,
            carga_impostos=(1 - 1 / fator) * 100,
        )
