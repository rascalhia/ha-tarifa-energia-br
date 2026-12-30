"""UI configuration."""

from datetime import date
from typing import Any

from homeassistant.config_entries import (
    ConfigEntry,
    ConfigFlow,
    ConfigFlowResult,
    OptionsFlow,
)
from homeassistant.core import callback
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.selector import (
    BooleanSelector,
    DateSelector,
    EntitySelector,
    EntitySelectorConfig,
    NumberSelector,
    NumberSelectorConfig,
    NumberSelectorMode,
    SelectOptionDict,
    SelectSelector,
    SelectSelectorConfig,
    SelectSelectorMode,
    TextSelector,
)
from homeassistant.util import dt as dt_util
import voluptuous as vol

from . import aneel, wattcerto
from .calculation import regime_on
from .const import (
    AUTOMATIC,
    CONF_AGENT,
    CONF_BILL_REGIME,
    CONF_CBS_IBS,
    CONF_CBS_IN_ICMS_BASE,
    CONF_CBS_START,
    CONF_CONSUMPTION_SENSOR,
    CONF_CYCLE_START_DAY,
    CONF_DISTRIBUTOR,
    CONF_FLAG,
    CONF_ICMS,
    CONF_ICMS_MODE,
    CONF_PIS_COFINS,
    CONF_RATE,
    CONF_RATE_TYPE,
    CONF_STATE,
    DEFAULT_CBS_IBS,
    DEFAULT_CBS_START,
    DOMAIN,
    FORCEABLE_FLAGS,
    ICMS_BY_CONSUMPTION,
    ICMS_FIXED,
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


def _tax_fields() -> dict:
    # Optional so the frontend does not prefill them with the minimum value;
    # _validate makes them mandatory.
    return {
        vol.Optional(CONF_ICMS): _number(0, 40, "%"),
        vol.Optional(CONF_PIS_COFINS): _number(0, 20, "%"),
        vol.Required(CONF_CBS_IBS, default=DEFAULT_CBS_IBS): _number(0, 40, "%"),
        vol.Required(CONF_CBS_IN_ICMS_BASE, default=True): BooleanSelector(),
        vol.Required(
            CONF_CBS_START, default=DEFAULT_CBS_START.isoformat()
        ): DateSelector(),
        vol.Required(CONF_FLAG, default=AUTOMATIC): _select(
            [AUTOMATIC, *FORCEABLE_FLAGS], CONF_FLAG
        ),
    }


def _icms_fields(states: list[str]) -> dict:
    fields: dict = {
        vol.Required(CONF_ICMS_MODE, default=ICMS_FIXED): _select(
            [ICMS_FIXED, ICMS_BY_CONSUMPTION], CONF_ICMS_MODE
        ),
        vol.Optional(CONF_CONSUMPTION_SENSOR): EntitySelector(
            EntitySelectorConfig(domain="sensor", device_class="energy")
        ),
        vol.Required(CONF_CYCLE_START_DAY, default=1): NumberSelector(
            NumberSelectorConfig(min=1, max=31, step=1, mode=NumberSelectorMode.BOX)
        ),
    }
    if len(states) > 1:
        fields[vol.Optional(CONF_STATE)] = SelectSelector(
            SelectSelectorConfig(options=states, mode=SelectSelectorMode.DROPDOWN)
        )
    return fields


def _aneel_option_fields(states: list[str]) -> dict:
    taxes = _tax_fields()
    keys = list(taxes)
    icms_index = keys.index(CONF_ICMS) + 1
    ordered = dict(
        zip(keys[:icms_index], [taxes[k] for k in keys[:icms_index]], strict=True)
    )
    ordered.update(_icms_fields(states))
    ordered.update({key: taxes[key] for key in keys[icms_index:]})
    return ordered


def _manual_fields() -> dict:
    regime = regime_on(dt_util.now().date(), DEFAULT_CBS_START)
    return {
        vol.Optional(CONF_RATE): _number(0.01, 10, "R$/kWh"),
        vol.Required(CONF_RATE_TYPE, default=WITH_TAXES): _select(
            [WITH_TAXES, WITHOUT_TAXES], CONF_RATE_TYPE
        ),
        vol.Required(CONF_BILL_REGIME, default=regime): _select(
            [REGIME_PIS_COFINS, REGIME_CBS_IBS], CONF_BILL_REGIME
        ),
        **_tax_fields(),
    }


def _cbs_start(data: dict[str, Any]) -> date:
    value = data.get(CONF_CBS_START)
    return date.fromisoformat(value) if value else DEFAULT_CBS_START


def _validate(data: dict[str, Any], manual: bool) -> dict[str, str]:
    """Reject missing values and combinations that are almost always typos."""
    errors: dict[str, str] = {}
    required = [CONF_ICMS, CONF_PIS_COFINS] + ([CONF_RATE] if manual else [])
    for key in required:
        if data.get(key) is None:
            errors[key] = "required_value"
    if errors:
        return errors
    taxes_included = manual and data[CONF_RATE_TYPE] == WITH_TAXES
    if manual and data[CONF_RATE] < MIN_RATE:
        errors[CONF_RATE] = "rate_too_low"
    if (
        taxes_included
        and data[CONF_BILL_REGIME] == REGIME_CBS_IBS
        and dt_util.now().date() < _cbs_start(data)
    ):
        errors[CONF_BILL_REGIME] = "future_regime"
    if (taxes_included or not manual) and data[CONF_ICMS] == 0 == data[CONF_PIS_COFINS]:
        errors[CONF_ICMS] = "missing_taxes"
    return errors


class TariffConfigFlow(ConfigFlow, domain=DOMAIN):
    """Initial configuration flow."""

    VERSION = 1

    def __init__(self) -> None:
        """Initialize the flow."""
        self._distributors: dict[str, str] = {}

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Choose where the rate comes from."""
        return self.async_show_menu(step_id="user", menu_options=["aneel", "manual"])

    async def async_step_aneel(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Pick a distributor from ANEEL and enter the taxes."""
        if not self._distributors:
            try:
                self._distributors = await aneel.fetch_distributors(
                    async_get_clientsession(self.hass), dt_util.now().date()
                )
            except aneel.AneelError:
                return self.async_abort(reason="cannot_connect")
        errors: dict[str, str] = {}
        if user_input is not None and not (errors := _validate(user_input, False)):
            options = dict(user_input)
            agent = options.pop(CONF_AGENT)
            label = self._distributors[agent]
            await self.async_set_unique_id(agent)
            self._abort_if_unique_id_configured()
            return self.async_create_entry(
                title=label,
                data={CONF_DISTRIBUTOR: label, CONF_AGENT: agent},
                options=options,
            )
        distributor = SelectSelector(
            SelectSelectorConfig(
                options=[
                    SelectOptionDict(value=agent, label=label)
                    for agent, label in self._distributors.items()
                ],
                mode=SelectSelectorMode.DROPDOWN,
            )
        )
        schema = vol.Schema({vol.Required(CONF_AGENT): distributor, **_tax_fields()})
        if user_input is not None:
            schema = self.add_suggested_values_to_schema(schema, user_input)
        return self.async_show_form(step_id="aneel", data_schema=schema, errors=errors)

    async def async_step_manual(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Enter the distributor name, rate and taxes by hand."""
        errors: dict[str, str] = {}
        if user_input is not None and not (errors := _validate(user_input, True)):
            options = dict(user_input)
            distributor = options.pop(CONF_DISTRIBUTOR).strip()
            return self.async_create_entry(
                title=distributor,
                data={CONF_DISTRIBUTOR: distributor},
                options=options,
            )
        schema = vol.Schema(
            {vol.Required(CONF_DISTRIBUTOR): TextSelector(), **_manual_fields()}
        )
        if user_input is not None:
            schema = self.add_suggested_values_to_schema(schema, user_input)
        return self.async_show_form(step_id="manual", data_schema=schema, errors=errors)

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> OptionsFlow:
        """Return the options flow."""
        return TariffOptionsFlow()


class TariffOptionsFlow(OptionsFlow):
    """Change the taxes (and the rate, for manual entries) later."""

    def __init__(self) -> None:
        """Initialize the flow."""
        self._icms_states: list[str] | None = None

    async def _load_icms_states(self) -> list[str] | None:
        """States where Watt Certo has ICMS brackets for this distributor."""
        if self._icms_states is None:
            try:
                brackets = await wattcerto.fetch(async_get_clientsession(self.hass))
            except wattcerto.WattCertoError:
                return None
            self._icms_states = sorted(
                brackets.get(self.config_entry.data[CONF_AGENT], {})
            )
        return self._icms_states

    async def _validate_icms(self, data: dict[str, Any]) -> dict[str, str]:
        if data.get(CONF_ICMS_MODE) != ICMS_BY_CONSUMPTION:
            return {}
        if not data.get(CONF_CONSUMPTION_SENSOR):
            return {CONF_CONSUMPTION_SENSOR: "required_value"}
        states = await self._load_icms_states()
        if states is None:
            return {"base": "watt_certo_unavailable"}
        if not states:
            return {CONF_ICMS_MODE: "no_icms_brackets"}
        if len(states) > 1 and data.get(CONF_STATE) not in states:
            return {CONF_STATE: "required_value"}
        return {}

    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Show the current values for editing."""
        manual = CONF_AGENT not in self.config_entry.data
        errors: dict[str, str] = {}
        if user_input is not None:
            errors = _validate(user_input, manual)
            if not errors and not manual:
                errors = await self._validate_icms(user_input)
            if not errors:
                return self.async_create_entry(data=user_input)
        if manual:
            fields = _manual_fields()
        else:
            fields = _aneel_option_fields(await self._load_icms_states() or [])
        return self.async_show_form(
            step_id="init",
            data_schema=self.add_suggested_values_to_schema(
                vol.Schema(fields), user_input or self.config_entry.options
            ),
            errors=errors,
        )
