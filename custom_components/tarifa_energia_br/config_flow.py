"""UI configuration."""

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

from .calculation import regime_on
from .const import (
    AUTOMATIC,
    CBS_START,
    CONF_BILL_REGIME,
    CONF_CBS_IBS,
    CONF_CBS_IN_ICMS_BASE,
    CONF_DISTRIBUTOR,
    CONF_FLAG,
    CONF_ICMS,
    CONF_PIS_COFINS,
    CONF_RATE,
    CONF_RATE_TYPE,
    DEFAULT_CBS_IBS,
    DOMAIN,
    FORCEABLE_FLAGS,
    MIN_RATE,
    REGIME_CBS_IBS,
    REGIME_PIS_COFINS,
    WITH_TAXES,
    WITHOUT_TAXES,
)


def _number(minimum: float, maximum: float, unit: str) -> NumberSelector:
    return NumberSelector(
        NumberSelectorConfig(
            min=minimum,
            max=maximum,
            step="any",
            unit_of_measurement=unit,
            mode=NumberSelectorMode.BOX,
        )
    )


def _select(options: list[str], key: str) -> SelectSelector:
    return SelectSelector(
        SelectSelectorConfig(
            options=options, translation_key=key, mode=SelectSelectorMode.DROPDOWN
        )
    )


def _validate(data: dict[str, Any]) -> dict[str, str]:
    """Reject combinations that are almost always typos."""
    errors: dict[str, str] = {}
    if data[CONF_RATE] < MIN_RATE:
        errors[CONF_RATE] = "rate_too_low"
    if data[CONF_RATE_TYPE] == WITH_TAXES:
        if data[CONF_BILL_REGIME] == REGIME_CBS_IBS and dt_util.now().date() < CBS_START:
            errors[CONF_BILL_REGIME] = "future_regime"
        if data[CONF_ICMS] == 0 and data[CONF_PIS_COFINS] == 0:
            errors[CONF_ICMS] = "missing_taxes"
    return errors


def _fields() -> dict:
    regime = regime_on(dt_util.now().date())
    return {
        vol.Required(CONF_RATE): _number(0.01, 10, "R$/kWh"),
        vol.Required(CONF_RATE_TYPE, default=WITH_TAXES): _select(
            [WITH_TAXES, WITHOUT_TAXES], CONF_RATE_TYPE
        ),
        vol.Required(CONF_BILL_REGIME, default=regime): _select(
            [REGIME_PIS_COFINS, REGIME_CBS_IBS], CONF_BILL_REGIME
        ),
        vol.Required(CONF_ICMS): _number(0, 40, "%"),
        vol.Required(CONF_PIS_COFINS): _number(0, 20, "%"),
        vol.Required(CONF_CBS_IBS, default=DEFAULT_CBS_IBS): _number(0, 40, "%"),
        vol.Required(CONF_CBS_IN_ICMS_BASE, default=True): BooleanSelector(),
        vol.Required(CONF_FLAG, default=AUTOMATIC): _select(
            [AUTOMATIC, *FORCEABLE_FLAGS], CONF_FLAG
        ),
    }


class TariffConfigFlow(ConfigFlow, domain=DOMAIN):
    """Initial configuration flow."""

    VERSION = 1

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Ask for the distributor, rate and taxes."""
        errors: dict[str, str] = {}
        if user_input is not None and not (errors := _validate(user_input)):
            options = dict(user_input)
            distributor = options.pop(CONF_DISTRIBUTOR).strip()
            return self.async_create_entry(
                title=distributor,
                data={CONF_DISTRIBUTOR: distributor},
                options=options,
            )
        schema = vol.Schema({vol.Required(CONF_DISTRIBUTOR): TextSelector(), **_fields()})
        if user_input is not None:
            schema = self.add_suggested_values_to_schema(schema, user_input)
        return self.async_show_form(step_id="user", data_schema=schema, errors=errors)

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> OptionsFlow:
        """Return the options flow."""
        return TariffOptionsFlow()


class TariffOptionsFlow(OptionsFlow):
    """Change the rate and taxes later."""

    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Show the current values for editing."""
        errors: dict[str, str] = {}
        if user_input is not None and not (errors := _validate(user_input)):
            return self.async_create_entry(data=user_input)
        return self.async_show_form(
            step_id="init",
            data_schema=self.add_suggested_values_to_schema(
                vol.Schema(_fields()), user_input or self.config_entry.options
            ),
            errors=errors,
        )
