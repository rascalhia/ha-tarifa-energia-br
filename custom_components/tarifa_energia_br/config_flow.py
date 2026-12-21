"""Configuração pela interface."""

from typing import Any

import voluptuous as vol

from homeassistant.config_entries import (
    ConfigEntry,
    ConfigFlow,
    ConfigFlowResult,
    OptionsFlow,
)
from homeassistant.core import callback
from homeassistant.helpers.selector import (
    BooleanSelector,
    NumberSelector,
    NumberSelectorConfig,
    NumberSelectorMode,
    SelectSelector,
    SelectSelectorConfig,
    SelectSelectorMode,
    TextSelector,
)
from homeassistant.util import dt as dt_util

from .calculo import regime_em
from .const import (
    AUTOMATICA,
    BANDEIRAS_FORCAVEIS,
    CBS_IBS_PADRAO,
    COM_IMPOSTOS,
    CONF_BANDEIRA,
    CONF_CBS_IBS,
    CONF_CBS_NA_BASE_ICMS,
    CONF_DISTRIBUIDORA,
    CONF_ICMS,
    CONF_PIS_COFINS,
    CONF_REGIME_CONTA,
    CONF_TIPO_VALOR,
    CONF_VALOR,
    DOMAIN,
    REGIME_CBS_IBS,
    REGIME_PIS_COFINS,
    SEM_IMPOSTOS,
)


def _numero(minimo: float, maximo: float, unidade: str) -> NumberSelector:
    return NumberSelector(
        NumberSelectorConfig(
            min=minimo,
            max=maximo,
            step="any",
            unit_of_measurement=unidade,
            mode=NumberSelectorMode.BOX,
        )
    )


def _lista(opcoes: list[str], chave: str) -> SelectSelector:
    return SelectSelector(
        SelectSelectorConfig(
            options=opcoes, translation_key=chave, mode=SelectSelectorMode.DROPDOWN
        )
    )


def _campos() -> dict:
    regime = regime_em(dt_util.now().date())
    return {
        vol.Required(CONF_VALOR): _numero(0.01, 10, "R$/kWh"),
        vol.Required(CONF_TIPO_VALOR, default=COM_IMPOSTOS): _lista(
            [COM_IMPOSTOS, SEM_IMPOSTOS], "tipo_valor"
        ),
        vol.Required(CONF_REGIME_CONTA, default=regime): _lista(
            [REGIME_PIS_COFINS, REGIME_CBS_IBS], "regime_conta"
        ),
        vol.Required(CONF_ICMS): _numero(0, 40, "%"),
        vol.Required(CONF_PIS_COFINS): _numero(0, 20, "%"),
        vol.Required(CONF_CBS_IBS, default=CBS_IBS_PADRAO): _numero(0, 40, "%"),
        vol.Required(CONF_CBS_NA_BASE_ICMS, default=True): BooleanSelector(),
        vol.Required(CONF_BANDEIRA, default=AUTOMATICA): _lista(
            [AUTOMATICA, *BANDEIRAS_FORCAVEIS], "bandeira"
        ),
    }


class TarifaConfigFlow(ConfigFlow, domain=DOMAIN):
    """Fluxo de configuração inicial."""

    VERSION = 1

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Pede a distribuidora, a tarifa e os impostos."""
        if user_input is not None:
            distribuidora = user_input.pop(CONF_DISTRIBUIDORA).strip()
            return self.async_create_entry(
                title=distribuidora,
                data={CONF_DISTRIBUIDORA: distribuidora},
                options=user_input,
            )
        return self.async_show_form(
            step_id="user",
            data_schema=vol.Schema(
                {vol.Required(CONF_DISTRIBUIDORA): TextSelector(), **_campos()}
            ),
        )

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> OptionsFlow:
        """Retorna o fluxo de opções."""
        return TarifaOptionsFlow()


class TarifaOptionsFlow(OptionsFlow):
    """Permite alterar a tarifa e os impostos depois."""

    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Mostra os valores atuais para edição."""
        if user_input is not None:
            return self.async_create_entry(data=user_input)
        return self.async_show_form(
            step_id="init",
            data_schema=self.add_suggested_values_to_schema(
                vol.Schema(_campos()), self.config_entry.options
            ),
        )
