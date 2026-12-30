"""Rate calculation. No Home Assistant dependencies.

Rates are fractions (0.18 = 18%) and prices are R$/kWh.
"""

import calendar
from dataclasses import dataclass
from datetime import date, datetime, timedelta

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


def _on_day(year: int, month: int, day: int) -> date:
    """The given day of the month, or its last day if shorter."""
    return date(year, month, min(day, calendar.monthrange(year, month)[1]))


def cycle_bounds(today: date, start_day: int) -> tuple[date, date]:
    """First day of the current billing cycle and of the next one."""
    start = _on_day(today.year, today.month, start_day)
    if start > today:
        previous = today.replace(day=1) - timedelta(days=1)
        start = _on_day(previous.year, previous.month, start_day)
    following = start.replace(day=28) + timedelta(days=4)
    return start, _on_day(following.year, following.month, start_day)


def project_consumption(
    consumed: float, now: datetime, start: datetime, end: datetime
) -> tuple[float, float]:
    """Projected cycle total (kWh) and days elapsed in the cycle."""
    elapsed = max((now - start).total_seconds() / 86400, 1 / 24)
    total = max((end - start).total_seconds() / 86400, elapsed)
    return consumed / elapsed * total, elapsed


def cycle_from_day(now: datetime, start_day: int) -> tuple[datetime, datetime]:
    """Cycle start and end at midnight, from the day the sensor resets."""
    start, end = cycle_bounds(now.date(), start_day)
    return (
        datetime.combine(start, datetime.min.time(), tzinfo=now.tzinfo),
        datetime.combine(end, datetime.min.time(), tzinfo=now.tzinfo),
    )


def icms_for(brackets: list[list], kwh: float) -> tuple[float, list]:
    """ICMS rate (%) and bracket that hold the monthly consumption.

    Brackets are [above kWh, up to kWh or None, rate], sorted. A bracket
    holds consumption greater than "above" and up to "up to"; the first one
    also holds its lower limit.
    """
    for index, bracket in enumerate(brackets):
        above, up_to, rate = bracket
        if (kwh > above or index == 0) and (up_to is None or kwh <= up_to):
            return rate, bracket
    return brackets[-1][2], brackets[-1]
