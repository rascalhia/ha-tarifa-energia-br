"""Constantes da integração Tarifa de Energia BR."""

from datetime import date, timedelta

DOMAIN = "tarifa_energia_br"

CONF_DISTRIBUIDORA = "distribuidora"
CONF_VALOR = "valor_tarifa"
CONF_TIPO_VALOR = "tipo_valor"
CONF_REGIME_CONTA = "regime_conta"
CONF_ICMS = "icms"
CONF_PIS_COFINS = "pis_cofins"
CONF_CBS_IBS = "cbs_ibs"
CONF_CBS_NA_BASE_ICMS = "cbs_na_base_icms"
CONF_BANDEIRA = "bandeira"

COM_IMPOSTOS = "com_impostos"
SEM_IMPOSTOS = "sem_impostos"

REGIME_PIS_COFINS = "pis_cofins"
REGIME_CBS_IBS = "cbs_ibs"
# Data em que a CBS substitui PIS/COFINS (LC 214/2025).
INICIO_CBS = date(2027, 1, 1)
# CBS de 10,4% + IBS de 0,1% em 2027. Editável pela interface.
CBS_IBS_PADRAO = 10.5

AUTOMATICA = "automatica"
VERDE = "verde"
AMARELA = "amarela"
VERMELHA_P1 = "vermelha_p1"
VERMELHA_P2 = "vermelha_p2"
ESCASSEZ = "escassez_hidrica"
BANDEIRAS = [VERDE, AMARELA, VERMELHA_P1, VERMELHA_P2, ESCASSEZ]
BANDEIRAS_FORCAVEIS = [VERDE, AMARELA, VERMELHA_P1, VERMELHA_P2]

# R$/MWh, sem impostos (REH ANEEL nº 3.306/2024). Usados somente ao forçar
# uma bandeira antes da primeira leitura bem-sucedida da ANEEL.
ADICIONAIS_RESERVA = {
    VERDE: 0.0,
    AMARELA: 18.85,
    VERMELHA_P1: 44.63,
    VERMELHA_P2: 78.77,
}

_BASE = "https://dadosabertos.aneel.gov.br/dataset/bandeiras-tarifarias/resource"
URL_ACIONAMENTO = (
    f"{_BASE}/0591b8f6-fe54-437b-b72b-1aa2efd46e42"
    "/download/bandeira-tarifaria-acionamento.csv"
)
URL_ADICIONAL = (
    f"{_BASE}/5879ca80-b3bd-45b1-a135-d9b77c1d5b36"
    "/download/bandeira-tarifaria-adicional.csv"
)
INTERVALO = timedelta(hours=12)
