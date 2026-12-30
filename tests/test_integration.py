"""Tests for the integration."""

import json
from pathlib import Path
import re

from homeassistant.config_entries import ConfigEntryState
import pytest
from pytest_homeassistant_custom_component.common import (
    MockConfigEntry,
    async_fire_time_changed,
)

from custom_components.tarifa_energia_br.aneel import (
    AneelError,
    normalize_flag,
    parse_activations,
)
from custom_components.tarifa_energia_br.calculation import Taxes, tax_factor
from custom_components.tarifa_energia_br.const import (
    ACTIVATION_URL,
    DOMAIN,
    PROVISIONAL_INTERVAL,
    RETRY_INTERVAL,
    SURCHARGE_URL,
    UPDATE_INTERVAL,
    WATT_CERTO_URL,
)

FIXTURES = Path(__file__).parent / "fixtures"
DISTRIBUTORS = json.loads((FIXTURES / "distributors.json").read_text())
TARIFFS = json.loads((FIXTURES / "tariffs_eletropaulo.json").read_text())
WATT_CERTO = (FIXTURES / "wattcerto.csv").read_text()
DISTRIBUTORS_URL = re.compile(r"datastore_search\?.*distinct=true")
TARIFFS_URL = re.compile(r"datastore_search\?")

ACTIVATION_HEADER = (
    '"DatGeracaoConjuntoDados";"DatCompetencia";'
    '"NomBandeiraAcionada";"VlrAdicionalBandeira"'
)
ACTIVATION = f"""{ACTIVATION_HEADER}
"2026-12-14";"2026-09-01";"Amarela";"18,85"
"2026-12-14";"2026-12-01";"Verde";",00"
"""
SURCHARGE_HEADER = (
    '"DatGeracaoConjuntoDados";"DscResolucao";"DatVigencia";'
    '"NomBandeiraAcionada";"VlrAdicionalBandeiraRSMWh"'
)
SURCHARGE = f"""{SURCHARGE_HEADER}
"2026-07-15";"REH antiga";"2023-04-01";"Vermelha P2";"97,95"
"2026-07-15";"REH nº 3.306/2024";"2024-04-01";"Amarela";"18,85"
"2026-07-15";"REH nº 3.306/2024";"2024-04-01";"Vermelha P1";"44,63"
"2026-07-15";"REH nº 3.306/2024";"2024-04-01";"Vermelha P2";"78,77"
"""
OPTIONS = {
    "rate": 0.99,
    "rate_type": "with_taxes",
    "bill_tax_regime": "pis_cofins",
    "icms": 18.0,
    "pis_cofins": 4.9,
    "cbs_ibs": 10.5,
    "cbs_in_icms_base": True,
    "flag": "automatic",
}
ANEEL_OPTION_KEYS = (
    "icms",
    "pis_cofins",
    "cbs_ibs",
    "cbs_in_icms_base",
    "flag",
    "icms_mode",
    "consumption_sensor",
    "cycle_start_day",
    "state",
)
FINAL = "sensor.energia_enel_sp_final_rate"
FLAG = "sensor.energia_enel_sp_tariff_flag"


@pytest.fixture(autouse=True)
def _enable(enable_custom_integrations):
    return


@pytest.fixture
async def in_december(hass, freezer):
    await hass.config.async_set_time_zone("America/Sao_Paulo")
    freezer.move_to("2026-12-20 15:00:00+00:00")
    return freezer


def _mock(aioclient_mock, activation=ACTIVATION):
    aioclient_mock.get(ACTIVATION_URL, text=activation)
    aioclient_mock.get(SURCHARGE_URL, text=SURCHARGE)
    aioclient_mock.get(DISTRIBUTORS_URL, json=DISTRIBUTORS)
    aioclient_mock.get(TARIFFS_URL, json=TARIFFS)
    aioclient_mock.get(WATT_CERTO_URL, text=WATT_CERTO)


async def _setup(hass, aneel_agent=None, **changes):
    data = {"distributor": "Enel SP"}
    options = {**OPTIONS, **changes}
    if aneel_agent:
        data["aneel_agent"] = aneel_agent
        options = {key: options[key] for key in ANEEL_OPTION_KEYS if key in options}
    entry = MockConfigEntry(domain=DOMAIN, title="Enel SP", data=data, options=options)
    entry.add_to_hass(hass)
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return entry


def test_factor_2026():
    # Enel SP: R$ 0.78938 before taxes, ICMS 18% and PIS/COFINS 6%.
    factor = tax_factor(Taxes(0.18, 0.06, 0.105), "pis_cofins")
    assert round(0.78938 * factor, 4) == 1.0241


def test_factor_2027():
    inside = tax_factor(Taxes(0.18, 0.06, 0.105, True), "cbs_ibs")
    outside = tax_factor(Taxes(0.18, 0.06, 0.105, False), "cbs_ibs")
    assert inside == pytest.approx(1.105 / 0.82)
    assert outside == pytest.approx(1 / 0.82 + 0.105)


def test_real_bill():
    # Enel SP bill: TUSD 0.47242 + TE 0.31696, ICMS 18%, PIS 0.60% + COFINS 2.75%.
    factor = tax_factor(Taxes(0.18, 0.0335, 0.105), "pis_cofins")
    assert 0.78938 * factor == pytest.approx(0.59601 + 0.39985, abs=5e-4)


@pytest.mark.parametrize(
    ("name", "key"),
    [
        ("Vermelha P1", "red_1"),
        ("Vermelha - Patamar 2", "red_2"),
        ("Escassez Hídrica", "water_scarcity"),
        ("Roxa", None),
    ],
)
def test_flag_names(name, key):
    assert normalize_flag(name) == key


def test_invalid_file():
    with pytest.raises(AneelError):
        parse_activations("<html>under maintenance</html>")


def test_dot_decimal():
    row = '"2026-12-01";"Amarela";"9.5"'
    header = '"DatCompetencia";"NomBandeiraAcionada";"VlrAdicionalBandeira"'
    assert parse_activations(f"{header}\n{row}") == {"2026-12": ["yellow", 9.5]}


async def test_unrecognized_month(hass, in_december, aioclient_mock, caplog):
    _mock(aioclient_mock, ACTIVATION.replace('"Verde"', '"Roxa"'))
    await _setup(hass)
    state = hass.states.get(FLAG)
    assert state.state == "yellow"
    assert state.attributes["provisional"] is True
    assert "was not recognized" in caplog.text


async def test_green_keeps_bill_rate(hass, in_december, aioclient_mock):
    _mock(aioclient_mock)
    await _setup(hass)
    assert float(hass.states.get(FINAL).state) == pytest.approx(0.99)
    state = hass.states.get(FLAG)
    assert state.state == "green"
    assert state.attributes["provisional"] is False


async def test_cbs_starts_on_configured_date(hass, in_december, aioclient_mock):
    _mock(aioclient_mock)
    await _setup(hass, cbs_start="2027-01-01")
    in_december.move_to("2027-01-01 03:00:02+00:00")
    # Only the date changes: no new ANEEL download needed.
    async_fire_time_changed(hass)
    await hass.async_block_till_done()
    state = hass.states.get(FINAL)
    expected = 0.99 * (1 - 0.049) * 1.105
    assert float(state.state) == pytest.approx(expected, abs=1e-5)
    assert state.attributes["tax_regime"] == "cbs_ibs"
    assert state.attributes["flag_provisional"] is True


async def test_forced_uses_current_surcharge(hass, in_december, aioclient_mock):
    _mock(aioclient_mock)
    await _setup(hass, flag="red_2")
    expected = 0.99 + 0.07877 / (0.951 * 0.82)
    assert float(hass.states.get(FINAL).state) == pytest.approx(expected, abs=1e-5)


async def test_outage_uses_cache(hass, in_december, aioclient_mock):
    _mock(aioclient_mock)
    entry = await _setup(hass)
    aioclient_mock.clear_requests()
    aioclient_mock.get(ACTIVATION_URL, status=503)
    aioclient_mock.get(SURCHARGE_URL, status=503)
    # Reloading simulates a restart: data comes from disk.
    await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    assert float(hass.states.get(FINAL).state) == pytest.approx(0.99)
    last = hass.states.get("sensor.energia_enel_sp_last_aneel_update")
    assert last.attributes["from_cache"] is True


async def test_outage_without_cache(hass, in_december, aioclient_mock):
    aioclient_mock.get(ACTIVATION_URL, status=503)
    aioclient_mock.get(SURCHARGE_URL, status=503)
    entry = await _setup(hass)
    assert entry.state is ConfigEntryState.SETUP_RETRY


async def test_configure_and_edit(hass, in_december, aioclient_mock):
    _mock(aioclient_mock)
    flow = await _start(hass, "manual")
    assert flow["type"] == "form"
    done = await hass.config_entries.flow.async_configure(
        flow["flow_id"], {"distributor": "Enel SP", **OPTIONS}
    )
    await hass.async_block_till_done()
    assert done["type"] == "create_entry"
    entry = done["result"]
    flow = await hass.config_entries.options.async_init(entry.entry_id)
    await hass.config_entries.options.async_configure(
        flow["flow_id"], {**OPTIONS, "rate": 1.05}
    )
    await hass.async_block_till_done()
    assert float(hass.states.get(FINAL).state) == pytest.approx(1.05)


@pytest.mark.parametrize(
    ("change", "field", "error"),
    [
        ({"rate": 0.01}, "rate", "rate_too_low"),
        ({"bill_tax_regime": "cbs_ibs"}, "bill_tax_regime", "future_regime"),
        ({"icms": 0, "pis_cofins": 0}, "icms", "missing_taxes"),
    ],
)
async def test_rejects_suspicious_values(
    hass, in_december, aioclient_mock, change, field, error
):
    _mock(aioclient_mock)
    entry = await _setup(hass)
    flow = await hass.config_entries.options.async_init(entry.entry_id)
    result = await hass.config_entries.options.async_configure(
        flow["flow_id"], {**OPTIONS, **change}
    )
    assert result["type"] == "form"
    assert result["errors"] == {field: error}
    assert entry.options["rate"] == 0.99


async def test_without_taxes_accepts_zero(hass, in_december, aioclient_mock):
    _mock(aioclient_mock)
    flow = await _start(hass, "manual")
    done = await hass.config_entries.flow.async_configure(
        flow["flow_id"],
        {
            "distributor": "Enel SP",
            **OPTIONS,
            "rate_type": "without_taxes",
            "rate": 0.78938,
            "icms": 0,
            "pis_cofins": 0,
        },
    )
    assert done["type"] == "create_entry"


async def _start(hass, path):
    flow = await hass.config_entries.flow.async_init(DOMAIN, context={"source": "user"})
    assert flow["type"] == "menu"
    return await hass.config_entries.flow.async_configure(
        flow["flow_id"], {"next_step_id": path}
    )


TAXES = {"icms": 18.0, "pis_cofins": 3.35}
RAW = "sensor.energia_enel_sp_rate_without_taxes"


async def test_aneel_rate_matches_bill(hass, in_december, aioclient_mock):
    # Same values as the user's Enel SP bill: R$ 0.59601 + 0.39985 per kWh.
    _mock(aioclient_mock)
    await _setup(hass, aneel_agent="ELETROPAULO", **TAXES)
    assert float(hass.states.get(FINAL).state) == pytest.approx(0.99586, abs=5e-4)
    raw = hass.states.get(RAW)
    assert float(raw.state) == pytest.approx(0.78938)
    assert raw.attributes["source"] == "aneel"
    assert raw.attributes["valid_from"] == "2026-07-04"
    assert "3.596" in raw.attributes["resolution"]
    assert raw.attributes["provisional"] is False


async def test_aneel_rate_past_end_date(hass, in_december, aioclient_mock):
    _mock(aioclient_mock)
    await _setup(hass, aneel_agent="ELETROPAULO", **TAXES)
    in_december.move_to("2027-07-10 15:00:00+00:00")
    async_fire_time_changed(hass)
    await hass.async_block_till_done()
    raw = hass.states.get(RAW)
    assert float(raw.state) == pytest.approx(0.78938)
    assert raw.attributes["provisional"] is True


async def test_aneel_flow(hass, in_december, aioclient_mock):
    _mock(aioclient_mock)
    form = await _start(hass, "aneel")
    selector = form["data_schema"].schema["aneel_agent"].config["options"]
    labels = {option["value"]: option["label"] for option in selector}
    assert labels["ELETROPAULO"] == "Enel SP (ELETROPAULO)"
    assert labels["Não Informado"] == "Não Informado (CNPJ 89.435.598/0001-55)"
    assert "CPFL JAGUARI" not in labels
    done = await hass.config_entries.flow.async_configure(
        form["flow_id"],
        {
            "aneel_agent": "ELETROPAULO",
            **TAXES,
            "cbs_ibs": 10.5,
            "cbs_in_icms_base": True,
            "flag": "automatic",
        },
    )
    await hass.async_block_till_done()
    assert done["type"] == "create_entry"
    assert done["title"] == "Enel SP (ELETROPAULO)"
    assert done["data"]["aneel_agent"] == "ELETROPAULO"
    again = await _start(hass, "aneel")
    repeat = await hass.config_entries.flow.async_configure(
        again["flow_id"],
        {
            "aneel_agent": "ELETROPAULO",
            **TAXES,
            "cbs_ibs": 10.5,
            "cbs_in_icms_base": True,
            "flag": "automatic",
        },
    )
    assert repeat["type"] == "abort"
    assert repeat["reason"] == "already_configured"


async def test_aneel_flow_requires_taxes(hass, in_december, aioclient_mock):
    _mock(aioclient_mock)
    form = await _start(hass, "aneel")
    result = await hass.config_entries.flow.async_configure(
        form["flow_id"],
        {
            "aneel_agent": "ELETROPAULO",
            "cbs_ibs": 10.5,
            "cbs_in_icms_base": True,
            "flag": "automatic",
        },
    )
    assert result["errors"] == {
        "icms": "required_value",
        "pis_cofins": "required_value",
    }


async def test_aneel_flow_offline(hass, in_december, aioclient_mock):
    aioclient_mock.get(TARIFFS_URL, status=503)
    result = await _start(hass, "aneel")
    assert result["type"] == "abort"
    assert result["reason"] == "cannot_connect"


async def test_aneel_options_only_taxes(hass, in_december, aioclient_mock):
    _mock(aioclient_mock)
    entry = await _setup(hass, aneel_agent="ELETROPAULO", **TAXES)
    flow = await hass.config_entries.options.async_init(entry.entry_id)
    assert "rate" not in flow["data_schema"].schema
    await hass.config_entries.options.async_configure(
        flow["flow_id"],
        {
            "icms": 12.0,
            "pis_cofins": 3.35,
            "cbs_ibs": 10.5,
            "cbs_in_icms_base": True,
            "flag": "automatic",
        },
    )
    await hass.async_block_till_done()
    expected = 0.78938 / ((1 - 0.0335) * (1 - 0.12))
    assert float(hass.states.get(FINAL).state) == pytest.approx(expected, abs=1e-5)


def _activation_calls(aioclient_mock):
    return sum(
        1 for _, url, _, _ in aioclient_mock.mock_calls if str(url) == ACTIVATION_URL
    )


async def test_daily_polling_when_up_to_date(hass, in_december, aioclient_mock):
    _mock(aioclient_mock)
    entry = await _setup(hass)
    assert entry.runtime_data.update_interval == UPDATE_INTERVAL


async def test_frequent_polling_while_month_missing(hass, in_december, aioclient_mock):
    # December not published yet: the November flag is carried over.
    november = ACTIVATION.replace('"2026-12-01";"Verde"', '"2026-11-01";"Verde"')
    _mock(aioclient_mock, november)
    entry = await _setup(hass)
    coordinator = entry.runtime_data
    assert hass.states.get(FLAG).attributes["provisional"] is True
    assert coordinator.update_interval == PROVISIONAL_INTERVAL
    # ANEEL publishes December: back to daily polling.
    aioclient_mock.clear_requests()
    _mock(aioclient_mock)
    await coordinator.async_refresh()
    await hass.async_block_till_done()
    assert hass.states.get(FLAG).attributes["provisional"] is False
    assert coordinator.update_interval == UPDATE_INTERVAL


async def test_frequent_polling_while_rate_expired(hass, in_december, aioclient_mock):
    _mock(aioclient_mock)
    in_december.move_to("2027-07-10 15:00:00+00:00")
    entry = await _setup(hass, aneel_agent="ELETROPAULO", **TAXES)
    assert hass.states.get(RAW).attributes["provisional"] is True
    assert entry.runtime_data.update_interval == PROVISIONAL_INTERVAL


async def test_quick_retry_after_failure(hass, in_december, aioclient_mock):
    _mock(aioclient_mock)
    entry = await _setup(hass)
    coordinator = entry.runtime_data
    aioclient_mock.clear_requests()
    aioclient_mock.get(ACTIVATION_URL, status=503)
    aioclient_mock.get(SURCHARGE_URL, status=503)
    await coordinator.async_refresh()
    await hass.async_block_till_done()
    assert coordinator.update_interval == RETRY_INTERVAL
    assert float(hass.states.get(FINAL).state) == pytest.approx(0.99)
    # ANEEL is back an hour later.
    aioclient_mock.clear_requests()
    _mock(aioclient_mock)
    await coordinator.async_refresh()
    await hass.async_block_till_done()
    assert _activation_calls(aioclient_mock) == 1
    assert coordinator.update_interval == UPDATE_INTERVAL


async def test_new_month_triggers_lookup(hass, in_december, aioclient_mock):
    _mock(aioclient_mock)
    entry = await _setup(hass)
    coordinator = entry.runtime_data
    assert coordinator.update_interval == UPDATE_INTERVAL
    aioclient_mock.clear_requests()
    _mock(aioclient_mock)
    # Midnight of January 1st, long before the next daily poll.
    in_december.move_to("2027-01-01 03:00:02+00:00")
    async_fire_time_changed(hass)
    await hass.async_block_till_done()
    assert _activation_calls(aioclient_mock) == 1
    assert coordinator.update_interval == PROVISIONAL_INTERVAL


async def test_cbs_default_start_is_march(hass, in_december, aioclient_mock):
    # Entries without the option (created before 0.2.2) use the default date.
    _mock(aioclient_mock)
    await _setup(hass)
    in_december.move_to("2027-01-01 03:00:02+00:00")
    async_fire_time_changed(hass)
    await hass.async_block_till_done()
    state = hass.states.get(FINAL)
    assert state.attributes["tax_regime"] == "pis_cofins"
    assert float(state.state) == pytest.approx(0.99)
    burden = hass.states.get("sensor.energia_enel_sp_tax_burden")
    assert burden.attributes["cbs_start"] == "2027-03-01"
    in_december.move_to("2027-03-01 03:00:02+00:00")
    async_fire_time_changed(hass)
    await hass.async_block_till_done()
    state = hass.states.get(FINAL)
    assert state.attributes["tax_regime"] == "cbs_ibs"
    assert float(state.state) == pytest.approx(0.99 * (1 - 0.049) * 1.105, abs=1e-5)


async def test_cbs_start_is_saved_from_form(hass, in_december, aioclient_mock):
    _mock(aioclient_mock)
    form = await _start(hass, "aneel")
    schema = form["data_schema"].schema
    default = next(key for key in schema if key == "cbs_start").default()
    assert default == "2027-03-01"
    done = await hass.config_entries.flow.async_configure(
        form["flow_id"],
        {
            "aneel_agent": "ELETROPAULO",
            **TAXES,
            "cbs_ibs": 10.5,
            "cbs_in_icms_base": True,
            "cbs_start": "2027-01-01",
            "flag": "automatic",
        },
    )
    assert done["options"]["cbs_start"] == "2027-01-01"


async def test_bill_regime_checked_against_start_date(
    hass, in_december, aioclient_mock
):
    _mock(aioclient_mock)
    entry = await _setup(hass)
    flow = await hass.config_entries.options.async_init(entry.entry_id)
    # A CBS/IBS bill is accepted once the configured start date has passed.
    result = await hass.config_entries.options.async_configure(
        flow["flow_id"],
        {**OPTIONS, "bill_tax_regime": "cbs_ibs", "cbs_start": "2026-12-01"},
    )
    assert result["type"] == "create_entry"
    # Saving reloads the entry: wait for it, or its timer outlives the test.
    await hass.async_block_till_done()
    assert entry.state is ConfigEntryState.LOADED


# --- ICMS by consumption -------------------------------------------------

from custom_components.tarifa_energia_br import wattcerto  # noqa: E402
from custom_components.tarifa_energia_br.calculation import (  # noqa: E402
    cycle_bounds,
    icms_for,
)

HOUSE = "sensor.energy_casa_ciclo_mensal"
BURDEN = "sensor.energia_enel_sp_tax_burden"
METER = {
    "unit_of_measurement": "kWh",
    "device_class": "energy",
    "last_reset": "2026-12-01T03:00:00+00:00",
    "next_reset": "2027-01-01T00:00:00-03:00",
}
BY_CONSUMPTION = {
    "icms": 12.0,
    "pis_cofins": 3.35,
    "icms_mode": "by_consumption",
    "consumption_sensor": HOUSE,
}


def _rate(icms):
    return 0.78938 / ((1 - 0.0335) * (1 - icms / 100))


def test_wattcerto_parse():
    data = wattcerto.parse(WATT_CERTO)
    assert data["ELETROPAULO"]["SP"]["brackets"] == [
        [0, 90, 0],
        [90, 200, 12],
        [200, None, 18],
    ]
    assert data["ELETROPAULO"]["SP"]["read_on"] == "2026-10-26"
    assert sorted(data["EMR"]) == ["MG", "RJ"]


def test_wattcerto_invalid():
    with pytest.raises(wattcerto.WattCertoError):
        wattcerto.parse("<html>maintenance</html>")


@pytest.mark.parametrize(
    ("kwh", "rate"),
    [(0, 0), (90, 0), (90.1, 12), (200, 12), (200.1, 18), (5000, 18)],
)
def test_icms_brackets(kwh, rate):
    brackets = wattcerto.parse(WATT_CERTO)["ELETROPAULO"]["SP"]["brackets"]
    assert icms_for(brackets, kwh)[0] == rate


def test_cycle_bounds():
    from datetime import date

    assert cycle_bounds(date(2026, 12, 29), 1) == (date(2026, 12, 1), date(2027, 1, 1))
    assert cycle_bounds(date(2026, 12, 10), 15) == (
        date(2026, 11, 15),
        date(2026, 12, 15),
    )
    assert cycle_bounds(date(2027, 2, 10), 31) == (date(2027, 1, 31), date(2027, 2, 28))


async def test_icms_from_projection(hass, in_december, aioclient_mock):
    # Dec 20, noon: 250 kWh in 19.5 of 31 days projects ~397 kWh, above 200.
    hass.states.async_set(HOUSE, "250", METER)
    _mock(aioclient_mock)
    await _setup(hass, aneel_agent="ELETROPAULO", **BY_CONSUMPTION)
    assert float(hass.states.get(FINAL).state) == pytest.approx(_rate(18), abs=1e-5)
    burden = hass.states.get(BURDEN).attributes
    assert burden["icms_rate"] == 18
    assert burden["icms_bracket"] == "200+ kWh"
    assert burden["icms_basis"] == "projection"
    assert burden["cycle_source"] == "meter"
    assert (
        burden["icms_law"] == "https://legislacao.fazenda.sp.gov.br/Paginas/art052.aspx"
    )
    assert "Watt Certo" in hass.states.get(FINAL).attributes["attribution"]
    assert burden["icms_source"] == "ICMS: Watt Certo (ODbL 1.0)"


async def test_bracket_follows_consumption(hass, in_december, aioclient_mock):
    hass.states.async_set(HOUSE, "60", METER)
    _mock(aioclient_mock)
    await _setup(hass, aneel_agent="ELETROPAULO", **BY_CONSUMPTION)
    assert float(hass.states.get(FINAL).state) == pytest.approx(_rate(12), abs=1e-5)
    hass.states.async_set(HOUSE, "150", METER)
    await hass.async_block_till_done()
    assert float(hass.states.get(FINAL).state) == pytest.approx(_rate(18), abs=1e-5)


async def test_early_cycle_uses_previous_total(hass, in_december, aioclient_mock):
    # Dec 3: the projection is unstable, so last month's 150 kWh decides.
    in_december.move_to("2026-12-03 15:00:00+00:00")
    members = ["sensor.room_a", "sensor.room_b"]
    for member, last in zip(members, ("80", "70"), strict=True):
        hass.states.async_set(member, "10", {**METER, "last_period": last})
    hass.states.async_set(
        HOUSE, "20", {"unit_of_measurement": "kWh", "entity_id": members}
    )
    _mock(aioclient_mock)
    await _setup(hass, aneel_agent="ELETROPAULO", **BY_CONSUMPTION)
    burden = hass.states.get(BURDEN).attributes
    assert burden["icms_basis"] == "previous_cycle"
    assert burden["icms_rate"] == 12
    assert burden["cycle_source"] == "meter"


async def test_cycle_from_start_day(hass, in_december, aioclient_mock):
    hass.states.async_set(HOUSE, "250", {"unit_of_measurement": "kWh"})
    _mock(aioclient_mock)
    await _setup(hass, aneel_agent="ELETROPAULO", cycle_start_day=10, **BY_CONSUMPTION)
    burden = hass.states.get(BURDEN).attributes
    # Cycle from Dec 10: 250 kWh in 10.5 of 31 days projects ~738 kWh.
    assert burden["cycle_source"] == "start_day"
    assert burden["cycle_start"] == "2026-12-10"
    assert burden["icms_rate"] == 18


async def test_watt_certo_down_uses_fixed(hass, in_december, aioclient_mock):
    hass.states.async_set(HOUSE, "250", METER)
    aioclient_mock.get(WATT_CERTO_URL, status=503)
    _mock(aioclient_mock)
    await _setup(hass, aneel_agent="ELETROPAULO", **BY_CONSUMPTION)
    assert float(hass.states.get(FINAL).state) == pytest.approx(_rate(12), abs=1e-5)
    burden = hass.states.get(BURDEN).attributes
    assert burden["icms_mode"] == "fixed_fallback"
    assert burden["icms_fallback_reason"] == "no_brackets"


async def test_options_require_sensor(hass, in_december, aioclient_mock):
    _mock(aioclient_mock)
    entry = await _setup(hass, aneel_agent="ELETROPAULO", **TAXES)
    flow = await hass.config_entries.options.async_init(entry.entry_id)
    assert "state" not in flow["data_schema"].schema
    base = {
        **TAXES,
        "cbs_ibs": 10.5,
        "cbs_in_icms_base": True,
        "flag": "automatic",
        "cycle_start_day": 1,
    }
    result = await hass.config_entries.options.async_configure(
        flow["flow_id"], {**base, "icms_mode": "by_consumption"}
    )
    assert result["errors"] == {"consumption_sensor": "required_value"}
    result = await hass.config_entries.options.async_configure(
        flow["flow_id"],
        {**base, "icms_mode": "by_consumption", "consumption_sensor": HOUSE},
    )
    await hass.async_block_till_done()
    assert result["type"] == "create_entry"
    assert entry.options["icms_mode"] == "by_consumption"


async def test_options_ask_state_when_needed(hass, in_december, aioclient_mock):
    _mock(aioclient_mock)
    entry = await _setup(hass, aneel_agent="EMR", **TAXES)
    flow = await hass.config_entries.options.async_init(entry.entry_id)
    assert "state" in flow["data_schema"].schema
    result = await hass.config_entries.options.async_configure(
        flow["flow_id"],
        {
            **TAXES,
            "cbs_ibs": 10.5,
            "cbs_in_icms_base": True,
            "flag": "automatic",
            "cycle_start_day": 1,
            "icms_mode": "by_consumption",
            "consumption_sensor": HOUSE,
        },
    )
    assert result["errors"] == {"state": "required_value"}


async def test_reset_keeps_last_cycle_total(hass, in_december, aioclient_mock):
    # A plain sensor with no utility_meter attributes: the drop marks a new cycle.
    in_december.move_to("2026-12-02 15:00:00+00:00")
    hass.states.async_set(HOUSE, "330", {"unit_of_measurement": "kWh"})
    _mock(aioclient_mock)
    entry = await _setup(hass, aneel_agent="ELETROPAULO", **BY_CONSUMPTION)
    hass.states.async_set(HOUSE, "4", {"unit_of_measurement": "kWh"})
    await hass.async_block_till_done()
    assert entry.runtime_data.cycle["last_total"] == 330
    # Same bracket as before, so the sensors are not rewritten (recorder).
    details = entry.runtime_data.calculate().icms_details
    assert details["icms_basis"] == "previous_cycle"
    assert details["icms_rate"] == 18
