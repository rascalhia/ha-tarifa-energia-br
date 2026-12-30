"""Constants for the Tarifa de Energia BR integration."""

from datetime import date, timedelta

DOMAIN = "tarifa_energia_br"

CONF_DISTRIBUTOR = "distributor"
CONF_AGENT = "aneel_agent"
CONF_RATE = "rate"
CONF_RATE_TYPE = "rate_type"
CONF_BILL_REGIME = "bill_tax_regime"
CONF_ICMS = "icms"
CONF_PIS_COFINS = "pis_cofins"
CONF_CBS_IBS = "cbs_ibs"
CONF_CBS_IN_ICMS_BASE = "cbs_in_icms_base"
CONF_CBS_START = "cbs_start"
CONF_FLAG = "flag"
CONF_ICMS_MODE = "icms_mode"
CONF_CONSUMPTION_SENSOR = "consumption_sensor"
CONF_CYCLE_START_DAY = "cycle_start_day"
CONF_STATE = "state"

ICMS_FIXED = "fixed"
ICMS_BY_CONSUMPTION = "by_consumption"
# Days at the start of a cycle when the projection is still unreliable and
# the previous cycle's total is used instead, when known.
EARLY_CYCLE_DAYS = 5

WITH_TAXES = "with_taxes"
WITHOUT_TAXES = "without_taxes"

REGIME_PIS_COFINS = "pis_cofins"
REGIME_CBS_IBS = "cbs_ibs"
# Date CBS replaces PIS/COFINS. Complementary Law 214/2025 set 2027-01-01;
# an agreement approved by the Supreme Court on 2026-12-22 moved it to
# 2027-03-01. Editable in the UI in case it changes again.
DEFAULT_CBS_START = date(2027, 3, 1)
# 2027 rates: CBS 10.4% + IBS 0.1%. Editable in the UI.
DEFAULT_CBS_IBS = 10.5

AUTOMATIC = "automatic"
GREEN = "green"
YELLOW = "yellow"
RED_1 = "red_1"
RED_2 = "red_2"
WATER_SCARCITY = "water_scarcity"
FLAGS = [GREEN, YELLOW, RED_1, RED_2, WATER_SCARCITY]
FORCEABLE_FLAGS = [GREEN, YELLOW, RED_1, RED_2]

# R$/MWh before taxes (ANEEL REH 3,306/2024). Only used when a flag is
# forced before the first successful ANEEL download.
FALLBACK_SURCHARGES = {
    GREEN: 0.0,
    YELLOW: 18.85,
    RED_1: 44.63,
    RED_2: 78.77,
}

MIN_RATE = 0.1

_BASE = "https://dadosabertos.aneel.gov.br/dataset/bandeiras-tarifarias/resource"
ACTIVATION_URL = (
    f"{_BASE}/0591b8f6-fe54-437b-b72b-1aa2efd46e42"
    "/download/bandeira-tarifaria-acionamento.csv"
)
SURCHARGE_URL = (
    f"{_BASE}/5879ca80-b3bd-45b1-a135-d9b77c1d5b36"
    "/download/bandeira-tarifaria-adicional.csv"
)
# Flags and rates change at most once a month. Poll daily, more often while
# the current month or rate period is still missing, and soon after a failure.
UPDATE_INTERVAL = timedelta(hours=24)
PROVISIONAL_INTERVAL = timedelta(hours=3)
RETRY_INTERVAL = timedelta(hours=1)

API_URL = "https://dadosabertos.aneel.gov.br/api/3/action/datastore_search"
TARIFF_RESOURCE = "fcf2906c-7c32-4b9b-a637-054e7a5234f4"
# Residential B1, conventional, final rate (not the economic base),
# without distributed-generation (SCEE) or social-tariff variants.
RESIDENTIAL_FILTERS = {
    "DscSubGrupo": "B1",
    "DscBaseTarifaria": "Tarifa de Aplicação",
    "DscModalidadeTarifaria": "Convencional",
    "DscSubClasse": "Residencial",
    "DscDetalhe": "Não se aplica",
}
UNKNOWN_AGENT = "Não Informado"
# Commercial names for agents whose ANEEL code is hard to recognize.
KNOWN_NAMES = {
    "CEEE-D": "CEEE Equatorial",
    "CEMIG-D": "Cemig",
    "COELBA": "Neoenergia Coelba",
    "COPEL-DIS": "Copel",
    "COSERN": "Neoenergia Cosern",
    "CPFL-PAULISTA": "CPFL Paulista",
    "CPFL-PIRATINING": "CPFL Piratininga",
    "EAC": "Energisa Acre",
    "ELEKTRO": "Neoenergia Elektro",
    "ELETROPAULO": "Enel SP",
    "EMR": "Energisa Minas Rio",
    "EMS": "Energisa MS",
    "EMT": "Energisa MT",
    "ENEL RJ": "Enel Rio",
    "EPB": "Energisa Paraíba",
    "ERO": "Energisa Rondônia",
    "ESE": "Energisa Sergipe",
    "ESS": "Energisa Sul-Sudeste",
    "ETO": "Energisa Tocantins",
    "LIGHT SESA": "Light",
}

# ICMS brackets per distributor, published by Watt Certo under ODbL 1.0.
WATT_CERTO_URL = "https://wattcerto.com.br/dados/kwh_com_impostos.csv"
WATT_CERTO_ATTRIBUTION = "ICMS: Watt Certo (ODbL 1.0)"
