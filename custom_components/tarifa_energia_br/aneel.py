"""Reader for ANEEL's open data on tariff flags."""

import asyncio
import csv
from datetime import date
import io
import json
import logging
import math
import re
import unicodedata

import aiohttp

from .const import (
    ACTIVATION_URL,
    API_URL,
    GREEN,
    KNOWN_NAMES,
    RED_1,
    RED_2,
    RESIDENTIAL_FILTERS,
    SURCHARGE_URL,
    TARIFF_RESOURCE,
    UNKNOWN_AGENT,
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
        for day, flag, value in _rows(content, "DatCompetencia", "VlrAdicionalBandeira")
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


async def fetch(session: aiohttp.ClientSession, agent: str | None) -> dict:
    """Download flags and, for ANEEL-sourced entries, the distributor rate."""
    jobs = [_download(session, ACTIVATION_URL), _download(session, SURCHARGE_URL)]
    if agent:
        jobs.append(fetch_tariffs(session, agent))
    activations, surcharges, *tariffs = await asyncio.gather(*jobs)
    return {
        "activations": parse_activations(activations),
        "surcharges": parse_surcharges(surcharges),
        "tariffs": tariffs[0] if tariffs else None,
    }


def _amount(text: str, maximum: float) -> float:
    """Parse a Brazilian number and check its range."""
    text = (text or "").strip()
    if "," in text:
        text = text.replace(".", "").replace(",", ".")
    value = float(text)
    if not math.isfinite(value) or not 0 <= value <= maximum:
        raise ValueError(f"value out of range: {text}")
    return value


def distributor_label(agent: str, cnpj: str = "") -> str:
    """Name shown to the user for an ANEEL agent code."""
    if agent == UNKNOWN_AGENT and len(cnpj) == 14:
        return f"{agent} (CNPJ {cnpj[:2]}.{cnpj[2:5]}.{cnpj[5:8]}/{cnpj[8:12]}-{cnpj[12:]})"
    if agent in KNOWN_NAMES:
        return f"{KNOWN_NAMES[agent]} ({agent})"
    return agent


async def _query(session: aiohttp.ClientSession, params: dict[str, str]) -> list[dict]:
    query = {"resource_id": TARIFF_RESOURCE, **params}
    try:
        async with session.get(
            API_URL, params=query, timeout=aiohttp.ClientTimeout(total=60)
        ) as resp:
            resp.raise_for_status()
            body = await resp.json(content_type=None)
    except (TimeoutError, aiohttp.ClientError, ValueError) as err:
        raise AneelError(f"failed to query ANEEL tariffs: {err!r}") from err
    if not isinstance(body, dict) or not body.get("success"):
        raise AneelError("ANEEL tariff API returned an error")
    records = body.get("result", {}).get("records")
    if not isinstance(records, list):
        raise AneelError("ANEEL tariff API returned no records")
    return records


async def fetch_distributors(
    session: aiohttp.ClientSession, today: date
) -> dict[str, str]:
    """Return {agent code: label} for distributors with a current rate."""
    records = await _query(
        session,
        {
            "filters": json.dumps(RESIDENTIAL_FILTERS, ensure_ascii=False),
            "fields": "SigAgente,NumCNPJDistribuidora,DatFimVigencia",
            "distinct": "true",
            "limit": "10000",
        },
    )
    current: dict[str, str] = {}
    for row in records:
        agent = (row.get("SigAgente") or "").strip()
        end = (row.get("DatFimVigencia") or "").strip()
        if agent and _DATE.match(end) and end >= today.isoformat():
            current[agent] = distributor_label(
                agent, row.get("NumCNPJDistribuidora") or ""
            )
    if not current:
        raise AneelError("no distributor with a current rate")
    return dict(sorted(current.items(), key=lambda item: item[1].casefold()))


def parse_tariffs(records: list[dict]) -> list[list]:
    """Return [[start, end, TUSD, TE, resolution]] in R$/kWh, newest first."""
    rows: dict[str, list] = {}
    for row in records:
        start = (row.get("DatInicioVigencia") or "").strip()
        end = (row.get("DatFimVigencia") or "").strip()
        unit = (row.get("DscUnidadeTerciaria") or "").strip()
        if not (_DATE.match(start) and _DATE.match(end)) or start in rows:
            continue
        divisor = {"MWh": 1000, "kWh": 1}.get(unit)
        try:
            tusd = _amount(row.get("VlrTUSD"), 5000)
            te = _amount(row.get("VlrTE"), 5000)
        except ValueError:
            continue
        if divisor is None or tusd + te == 0:
            continue
        rows[start] = [
            start,
            end,
            tusd / divisor,
            te / divisor,
            row.get("DscREH") or "",
        ]
    if not rows:
        raise AneelError("no valid residential rate for this distributor")
    return sorted(rows.values(), reverse=True)


async def fetch_tariffs(session: aiohttp.ClientSession, agent: str) -> list[list]:
    """Latest residential rates of one distributor."""
    records = await _query(
        session,
        {
            "filters": json.dumps(
                {**RESIDENTIAL_FILTERS, "SigAgente": agent}, ensure_ascii=False
            ),
            "fields": (
                "DatInicioVigencia,DatFimVigencia,DscREH,"
                "VlrTUSD,VlrTE,DscUnidadeTerciaria"
            ),
            "sort": "DatInicioVigencia desc",
            "limit": "10",
        },
    )
    return parse_tariffs(records)


def select_tariff(rows: list[list], day: date) -> tuple[list, bool] | None:
    """Rate in force on the day, and whether it is past its end date."""
    started = [row for row in rows if row[0] <= day.isoformat()]
    if not started:
        return None
    row = max(started)
    return row, row[1] < day.isoformat()
