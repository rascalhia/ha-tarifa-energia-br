"""Rate calculation. No Home Assistant dependencies.

Rates are fractions (0.18 = 18%) and prices are R$/kWh.
"""

from dataclasses import dataclass
from datetime import date

from .const import REGIME_CBS_IBS, REGIME_PIS_COFINS


@dataclass(frozen=True)
class Taxes:
    """Tax rates entered by the user."""

    icms: float
    pis_cofins: float
    cbs_ibs: float
    cbs_in_icms_base: bool = True


def regime_on(day: date, cbs_start: date) -> str:
    """Federal tax regime in force on the given day."""
    return REGIME_CBS_IBS if day >= cbs_start else REGIME_PIS_COFINS


def tax_factor(taxes: Taxes, regime: str) -> float:
    """Multiplier from the pre-tax price to the billed price."""
    if regime == REGIME_PIS_COFINS:
        # Both are tax-inclusive; ICMS is not part of the PIS/COFINS base.
        return 1 / ((1 - taxes.pis_cofins) * (1 - taxes.icms))
    if taxes.cbs_in_icms_base:
        # CBS/IBS are added on top of the price before ICMS.
        return (1 + taxes.cbs_ibs) / (1 - taxes.icms)
    return 1 / (1 - taxes.icms) + taxes.cbs_ibs
