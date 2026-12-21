"""Constants for the Tarifa de Energia BR integration."""

from datetime import date, timedelta

DOMAIN = "tarifa_energia_br"

CONF_DISTRIBUTOR = "distributor"
CONF_RATE = "rate"
CONF_RATE_TYPE = "rate_type"
CONF_BILL_REGIME = "bill_tax_regime"
CONF_ICMS = "icms"
CONF_PIS_COFINS = "pis_cofins"
CONF_CBS_IBS = "cbs_ibs"
CONF_CBS_IN_ICMS_BASE = "cbs_in_icms_base"
CONF_FLAG = "flag"

WITH_TAXES = "with_taxes"
WITHOUT_TAXES = "without_taxes"

REGIME_PIS_COFINS = "pis_cofins"
REGIME_CBS_IBS = "cbs_ibs"
# Date CBS replaces PIS/COFINS (Complementary Law 214/2025).
CBS_START = date(2027, 1, 1)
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
UPDATE_INTERVAL = timedelta(hours=12)
