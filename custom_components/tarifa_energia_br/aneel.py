"""Reader for ANEEL's open data on tariff flags."""

import asyncio
import csv
import io
import logging
import math
import re
import unicodedata

import aiohttp

from .const import (
    ACTIVATION_URL,
    GREEN,
    RED_1,
    RED_2,
    SURCHARGE_URL,
    WATER_SCARCITY,
    YELLOW,
)

_LOGGER = logging.getLogger(__name__)

_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


class AneelError(Exception):
    """Data could not be fetched or has an unexpected format."""


def normalize_flag(name: str) -> str | None:
    """Map the flag name published by ANEEL to an internal key."""
    text = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode()
    text = text.lower()
    if "escassez" in text:
        return WATER_SCARCITY
    if "verde" in text:
        return GREEN
    if "amarela" in text:
        return YELLOW
    if "vermelha" in text:
        return RED_2 if "2" in text else RED_1
    return None


def _number(text: str) -> float:
    """Parse '18,85', ',00' or '18.85'."""
    text = text.strip()
    if "," in text:
        text = text.replace(".", "").replace(",", ".")
    value = float(text)
    if not math.isfinite(value) or not 0 <= value <= 1000:
        raise ValueError(f"surcharge out of range: {text}")
    return value


def _rows(content: str, date_column: str, value_column: str):
    reader = csv.DictReader(io.StringIO(content), delimiter=";")
    missing = {date_column, value_column, "NomBandeiraAcionada"} - set(
        reader.fieldnames or []
    )
    if missing:
        raise AneelError(f"missing columns in file: {sorted(missing)}")
    latest_valid = latest_skipped = ""
    for row in reader:
        day = (row[date_column] or "").strip()
        if not _DATE.match(day):
            continue
        flag = normalize_flag(row["NomBandeiraAcionada"] or "")
        try:
            value = _number(row[value_column] or "")
        except ValueError:
            value = None
        if flag is None or value is None:
            latest_skipped = max(latest_skipped, day)
            continue
        latest_valid = max(latest_valid, day)
        yield day, flag, value
    if latest_skipped > latest_valid:
        _LOGGER.warning(
            "Latest ANEEL record (%s) was not recognized and was skipped",
            latest_skipped,
        )


def parse_activations(content: str) -> dict[str, list]:
    """Return {"YYYY-MM": [flag, surcharge in R$/MWh]}."""
    data = {
        day[:7]: [flag, value]
        for day, flag, value in _rows(
            content, "DatCompetencia", "VlrAdicionalBandeira"
        )
    }
    if not data:
        raise AneelError("no valid activation in file")
    return data


def parse_surcharges(content: str) -> list[list]:
    """Return [[effective date, flag, R$/MWh]] sorted by date."""
    data = sorted(
        [day, flag, value]
        for day, flag, value in _rows(
            content, "DatVigencia", "VlrAdicionalBandeiraRSMWh"
        )
    )
    if not data:
        raise AneelError("no valid surcharge in file")
    return data


async def _download(session: aiohttp.ClientSession, url: str) -> str:
    try:
        async with session.get(url, timeout=aiohttp.ClientTimeout(total=60)) as resp:
            resp.raise_for_status()
            raw = await resp.read()
    except (TimeoutError, aiohttp.ClientError) as err:
        raise AneelError(f"failed to reach ANEEL: {err!r}") from err
    try:
        return raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        return raw.decode("latin-1")


async def fetch(session: aiohttp.ClientSession) -> dict:
    """Download and parse both files."""
    activations, surcharges = await asyncio.gather(
        _download(session, ACTIVATION_URL), _download(session, SURCHARGE_URL)
    )
    return {
        "activations": parse_activations(activations),
        "surcharges": parse_surcharges(surcharges),
    }
