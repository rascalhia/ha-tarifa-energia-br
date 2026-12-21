"""Cálculo da tarifa. Sem dependência do Home Assistant.

Alíquotas em fração (0.18 = 18%) e valores em R$/kWh.
"""

from dataclasses import dataclass
from datetime import date

from .const import INICIO_CBS, REGIME_CBS_IBS, REGIME_PIS_COFINS


@dataclass(frozen=True)
class Impostos:
    """Alíquotas informadas pelo usuário."""

    icms: float
    pis_cofins: float
    cbs_ibs: float
    cbs_na_base_icms: bool = True


def regime_em(dia: date) -> str:
    """Regime federal vigente no dia."""
    return REGIME_CBS_IBS if dia >= INICIO_CBS else REGIME_PIS_COFINS


def fator_impostos(impostos: Impostos, regime: str) -> float:
    """Multiplicador que leva do valor sem impostos ao valor da conta."""
    if regime == REGIME_PIS_COFINS:
        # Ambos "por dentro"; o ICMS não entra na base do PIS/COFINS.
        return 1 / ((1 - impostos.pis_cofins) * (1 - impostos.icms))
    if impostos.cbs_na_base_icms:
        # CBS/IBS "por fora", somados ao preço antes do ICMS.
        return (1 + impostos.cbs_ibs) / (1 - impostos.icms)
    return 1 / (1 - impostos.icms) + impostos.cbs_ibs
