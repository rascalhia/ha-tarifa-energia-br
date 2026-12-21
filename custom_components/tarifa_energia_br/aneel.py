"""Leitura dos dados abertos de bandeiras tarifárias da ANEEL."""

import asyncio
import csv
import io
import logging
import math
import re
import unicodedata

import aiohttp

from .const import (
    AMARELA,
    ESCASSEZ,
    URL_ACIONAMENTO,
    URL_ADICIONAL,
    VERDE,
    VERMELHA_P1,
    VERMELHA_P2,
)

_LOGGER = logging.getLogger(__name__)

_DATA = re.compile(r"^\d{4}-\d{2}-\d{2}$")


class ErroAneel(Exception):
    """Os dados não puderam ser obtidos ou estão em formato inesperado."""


def normalizar_bandeira(nome: str) -> str | None:
    """Converte o nome publicado pela ANEEL para a chave interna."""
    texto = unicodedata.normalize("NFKD", nome).encode("ascii", "ignore").decode()
    texto = texto.lower()
    if "escassez" in texto:
        return ESCASSEZ
    if "verde" in texto:
        return VERDE
    if "amarela" in texto:
        return AMARELA
    if "vermelha" in texto:
        return VERMELHA_P2 if "2" in texto else VERMELHA_P1
    return None


def _numero(texto: str) -> float:
    """Converte '18,85', ',00' ou '18.85'."""
    texto = texto.strip()
    if "," in texto:
        texto = texto.replace(".", "").replace(",", ".")
    valor = float(texto)
    if not math.isfinite(valor) or not 0 <= valor <= 1000:
        raise ValueError(f"adicional fora da faixa: {texto}")
    return valor


def _linhas(conteudo: str, coluna_data: str, coluna_valor: str):
    leitor = csv.DictReader(io.StringIO(conteudo), delimiter=";")
    faltando = {coluna_data, coluna_valor, "NomBandeiraAcionada"} - set(
        leitor.fieldnames or []
    )
    if faltando:
        raise ErroAneel(f"colunas ausentes no arquivo: {sorted(faltando)}")
    ultimo_valido = ultimo_ignorado = ""
    for linha in leitor:
        dia = (linha[coluna_data] or "").strip()
        if not _DATA.match(dia):
            continue
        bandeira = normalizar_bandeira(linha["NomBandeiraAcionada"] or "")
        try:
            valor = _numero(linha[coluna_valor] or "")
        except ValueError:
            valor = None
        if bandeira is None or valor is None:
            ultimo_ignorado = max(ultimo_ignorado, dia)
            continue
        ultimo_valido = max(ultimo_valido, dia)
        yield dia, bandeira, valor
    if ultimo_ignorado > ultimo_valido:
        _LOGGER.warning(
            "Registro mais recente da ANEEL (%s) não foi reconhecido e foi ignorado",
            ultimo_ignorado,
        )


def ler_acionamentos(conteudo: str) -> dict[str, list]:
    """Retorna {"AAAA-MM": [bandeira, adicional em R$/MWh]}."""
    dados = {
        dia[:7]: [bandeira, valor]
        for dia, bandeira, valor in _linhas(
            conteudo, "DatCompetencia", "VlrAdicionalBandeira"
        )
    }
    if not dados:
        raise ErroAneel("nenhum acionamento válido no arquivo")
    return dados


def ler_adicionais(conteudo: str) -> list[list]:
    """Retorna [[vigência, bandeira, R$/MWh]] em ordem de vigência."""
    dados = sorted(
        [dia, bandeira, valor]
        for dia, bandeira, valor in _linhas(
            conteudo, "DatVigencia", "VlrAdicionalBandeiraRSMWh"
        )
    )
    if not dados:
        raise ErroAneel("nenhum adicional válido no arquivo")
    return dados


async def _baixar(sessao: aiohttp.ClientSession, url: str) -> str:
    try:
        async with sessao.get(url, timeout=aiohttp.ClientTimeout(total=60)) as resp:
            resp.raise_for_status()
            bruto = await resp.read()
    except (aiohttp.ClientError, asyncio.TimeoutError) as erro:
        raise ErroAneel(f"falha ao acessar a ANEEL: {erro!r}") from erro
    try:
        return bruto.decode("utf-8-sig")
    except UnicodeDecodeError:
        return bruto.decode("latin-1")


async def buscar(sessao: aiohttp.ClientSession) -> dict:
    """Baixa e interpreta os dois arquivos."""
    acionamento, adicional = await asyncio.gather(
        _baixar(sessao, URL_ACIONAMENTO), _baixar(sessao, URL_ADICIONAL)
    )
    return {
        "acionamentos": ler_acionamentos(acionamento),
        "adicionais": ler_adicionais(adicional),
    }
