"""Reader for the ICMS brackets published by Watt Certo (ODbL 1.0)."""

import csv
import io
import math
import re

import aiohttp

from .const import WATT_CERTO_URL

_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


class WattCertoError(Exception):
    """Data could not be fetched or has an unexpected format."""


_COLUMNS = {"sigla", "uf", "consumo_acima_de_kwh", "consumo_ate_kwh", "icms_pct"}


def _number(text: str | None, maximum: float) -> float:
    value = float((text or "").strip().replace(",", "."))
    if not math.isfinite(value) or not 0 <= value <= maximum:
        raise ValueError(f"value out of range: {text}")
    return value


def parse(content: str) -> dict[str, dict[str, dict]]:
    """Return {agent: {state: {"brackets": [...], "source": url, "read_on": date}}}.

    Each bracket is [above kWh, up to kWh or None, ICMS %], sorted by "above".
    """
    reader = csv.DictReader(io.StringIO(content))
    if missing := _COLUMNS - set(reader.fieldnames or []):
        raise WattCertoError(f"missing columns: {sorted(missing)}")
    data: dict[str, dict[str, dict]] = {}
    for row in reader:
        agent = (row["sigla"] or "").strip()
        state = (row["uf"] or "").strip().upper()
        try:
            above = _number(row["consumo_acima_de_kwh"], 100_000)
            up_to = (
                _number(row["consumo_ate_kwh"], 100_000)
                if (row["consumo_ate_kwh"] or "").strip()
                else None
            )
            icms = _number(row["icms_pct"], 40)
        except ValueError:
            continue
        if not agent or len(state) != 2 or (up_to is not None and up_to <= above):
            continue
        entry = data.setdefault(agent, {}).setdefault(
            state, {"brackets": [], "source": None, "read_on": None}
        )
        entry["brackets"].append([above, up_to, icms])
        entry["source"] = (
            entry["source"] or (row.get("icms_fonte") or "").strip() or None
        )
        read_on = (row.get("icms_lido_em") or "").strip()
        if _DATE.match(read_on):
            entry["read_on"] = max(entry["read_on"] or "", read_on)
    for states in data.values():
        for entry in states.values():
            entry["brackets"].sort(key=lambda bracket: bracket[0])
    if not data:
        raise WattCertoError("no valid ICMS bracket in file")
    return data


async def fetch(session: aiohttp.ClientSession) -> dict[str, dict[str, dict]]:
    """Download and parse the brackets."""
    try:
        async with session.get(
            WATT_CERTO_URL, timeout=aiohttp.ClientTimeout(total=60)
        ) as resp:
            resp.raise_for_status()
            raw = await resp.read()
    except (TimeoutError, aiohttp.ClientError) as err:
        raise WattCertoError(f"failed to reach Watt Certo: {err!r}") from err
    return parse(raw.decode("utf-8-sig", errors="replace"))
