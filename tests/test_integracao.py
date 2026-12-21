"""Testes da integração."""


import pytest
from homeassistant.config_entries import ConfigEntryState
from pytest_homeassistant_custom_component.common import (
    MockConfigEntry,
    async_fire_time_changed,
)

from custom_components.tarifa_energia_br.aneel import (
    ErroAneel,
    ler_acionamentos,
    normalizar_bandeira,
)
from custom_components.tarifa_energia_br.calculo import Impostos, fator_impostos
from custom_components.tarifa_energia_br.const import (
    DOMAIN,
    URL_ACIONAMENTO,
    URL_ADICIONAL,
)

ACIONAMENTO = '''"DatGeracaoConjuntoDados";"DatCompetencia";"NomBandeiraAcionada";"VlrAdicionalBandeira"
"2026-12-14";"2026-09-01";"Amarela";"18,85"
"2026-12-14";"2026-12-01";"Verde";",00"
'''
ADICIONAL = '''"DatGeracaoConjuntoDados";"DscResolucao";"DatVigencia";"NomBandeiraAcionada";"VlrAdicionalBandeiraRSMWh"
"2026-07-15";"REH antiga";"2023-04-01";"Vermelha P2";"97,95"
"2026-07-15";"REH nº 3.306/2024";"2024-04-01";"Amarela";"18,85"
"2026-07-15";"REH nº 3.306/2024";"2024-04-01";"Vermelha P1";"44,63"
"2026-07-15";"REH nº 3.306/2024";"2024-04-01";"Vermelha P2";"78,77"
'''
OPCOES = {
    "valor_tarifa": 0.99,
    "tipo_valor": "com_impostos",
    "regime_conta": "pis_cofins",
    "icms": 18.0,
    "pis_cofins": 4.9,
    "cbs_ibs": 10.5,
    "cbs_na_base_icms": True,
    "bandeira": "automatica",
}


@pytest.fixture(autouse=True)
def _habilitar(enable_custom_integrations):
    return


@pytest.fixture
async def em_dezembro(hass, freezer):
    await hass.config.async_set_time_zone("America/Sao_Paulo")
    freezer.move_to("2026-12-20 15:00:00+00:00")
    return freezer


def _mock(aioclient_mock, acionamento=ACIONAMENTO):
    aioclient_mock.get(URL_ACIONAMENTO, text=acionamento)
    aioclient_mock.get(URL_ADICIONAL, text=ADICIONAL)


async def _iniciar(hass, **mudancas):
    entry = MockConfigEntry(
        domain=DOMAIN,
        title="Enel SP",
        data={"distribuidora": "Enel SP"},
        options={**OPCOES, **mudancas},
    )
    entry.add_to_hass(hass)
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return entry


FINAL = "sensor.energia_enel_sp_tarifa_final"
BANDEIRA = "sensor.energia_enel_sp_bandeira_tarifaria"


def test_fator_2026():
    # Enel SP: R$ 0,78938 sem impostos, ICMS 18% e PIS/COFINS 6%.
    fator = fator_impostos(Impostos(0.18, 0.06, 0.105), "pis_cofins")
    assert round(0.78938 * fator, 4) == 1.0241


def test_fator_2027():
    dentro = fator_impostos(Impostos(0.18, 0.06, 0.105, True), "cbs_ibs")
    fora = fator_impostos(Impostos(0.18, 0.06, 0.105, False), "cbs_ibs")
    assert dentro == pytest.approx(1.105 / 0.82)
    assert fora == pytest.approx(1 / 0.82 + 0.105)


@pytest.mark.parametrize(
    ("nome", "chave"),
    [
        ("Vermelha P1", "vermelha_p1"),
        ("Vermelha - Patamar 2", "vermelha_p2"),
        ("Escassez Hídrica", "escassez_hidrica"),
        ("Roxa", None),
    ],
)
def test_nomes(nome, chave):
    assert normalizar_bandeira(nome) == chave


def test_arquivo_invalido():
    with pytest.raises(ErroAneel):
        ler_acionamentos("<html>em manutenção</html>")


def test_decimal_com_ponto():
    linha = '"2026-12-01";"Amarela";"9.5"'
    cabecalho = '"DatCompetencia";"NomBandeiraAcionada";"VlrAdicionalBandeira"'
    assert ler_acionamentos(f"{cabecalho}\n{linha}") == {"2026-12": ["amarela", 9.5]}


async def test_mes_nao_reconhecido(hass, em_dezembro, aioclient_mock, caplog):
    _mock(aioclient_mock, ACIONAMENTO.replace('"Verde"', '"Roxa"'))
    await _iniciar(hass)
    estado = hass.states.get(BANDEIRA)
    assert estado.state == "amarela"
    assert estado.attributes["provisoria"] is True
    assert "não foi reconhecido" in caplog.text


async def test_verde_mantem_valor_da_conta(hass, em_dezembro, aioclient_mock):
    _mock(aioclient_mock)
    await _iniciar(hass)
    assert float(hass.states.get(FINAL).state) == pytest.approx(0.99)
    estado = hass.states.get(BANDEIRA)
    assert estado.state == "verde"
    assert estado.attributes["provisoria"] is False


async def test_virada_do_ano(hass, em_dezembro, aioclient_mock):
    _mock(aioclient_mock)
    await _iniciar(hass)
    em_dezembro.move_to("2027-01-01 03:00:02+00:00")
    # Apenas a virada: não depende de nova consulta à ANEEL.
    async_fire_time_changed(hass)
    await hass.async_block_till_done()
    estado = hass.states.get(FINAL)
    esperado = 0.99 * (1 - 0.049) * 1.105
    assert float(estado.state) == pytest.approx(esperado, abs=1e-5)
    assert estado.attributes["regime_impostos"] == "cbs_ibs"
    assert estado.attributes["bandeira_provisoria"] is True


async def test_forcada_usa_valor_vigente(hass, em_dezembro, aioclient_mock):
    _mock(aioclient_mock)
    await _iniciar(hass, bandeira="vermelha_p2")
    esperado = 0.99 + 0.07877 / (0.951 * 0.82)
    assert float(hass.states.get(FINAL).state) == pytest.approx(esperado, abs=1e-5)


async def test_falha_usa_cache(hass, em_dezembro, aioclient_mock):
    _mock(aioclient_mock)
    entry = await _iniciar(hass)
    aioclient_mock.clear_requests()
    aioclient_mock.get(URL_ACIONAMENTO, status=503)
    aioclient_mock.get(URL_ADICIONAL, status=503)
    # Recarregar simula um reinício: os dados vêm do disco.
    await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    assert float(hass.states.get(FINAL).state) == pytest.approx(0.99)
    consulta = hass.states.get("sensor.energia_enel_sp_ultima_consulta_a_aneel")
    assert consulta.attributes["em_cache"] is True


async def test_falha_sem_cache(hass, em_dezembro, aioclient_mock):
    aioclient_mock.get(URL_ACIONAMENTO, status=503)
    aioclient_mock.get(URL_ADICIONAL, status=503)
    entry = await _iniciar(hass)
    assert entry.state is ConfigEntryState.SETUP_RETRY


async def test_configurar_e_editar(hass, em_dezembro, aioclient_mock):
    _mock(aioclient_mock)
    fluxo = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": "user"}
    )
    assert fluxo["type"] == "form"
    fim = await hass.config_entries.flow.async_configure(
        fluxo["flow_id"], {"distribuidora": "Enel SP", **OPCOES}
    )
    await hass.async_block_till_done()
    assert fim["type"] == "create_entry"
    entry = fim["result"]
    fluxo = await hass.config_entries.options.async_init(entry.entry_id)
    await hass.config_entries.options.async_configure(
        fluxo["flow_id"], {**OPCOES, "valor_tarifa": 1.05}
    )
    await hass.async_block_till_done()
    assert float(hass.states.get(FINAL).state) == pytest.approx(1.05)


@pytest.mark.parametrize(
    ("mudanca", "campo", "erro"),
    [
        ({"valor_tarifa": 0.01}, "valor_tarifa", "tarifa_baixa"),
        ({"regime_conta": "cbs_ibs"}, "regime_conta", "regime_futuro"),
        ({"icms": 0, "pis_cofins": 0}, "icms", "sem_impostos"),
    ],
)
async def test_recusa_valores_suspeitos(
    hass, em_dezembro, aioclient_mock, mudanca, campo, erro
):
    _mock(aioclient_mock)
    entry = await _iniciar(hass)
    fluxo = await hass.config_entries.options.async_init(entry.entry_id)
    resultado = await hass.config_entries.options.async_configure(
        fluxo["flow_id"], {**OPCOES, **mudanca}
    )
    assert resultado["type"] == "form"
    assert resultado["errors"] == {campo: erro}
    assert entry.options["valor_tarifa"] == 0.99


async def test_sem_impostos_aceita_zero(hass, em_dezembro, aioclient_mock):
    _mock(aioclient_mock)
    fluxo = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": "user"}
    )
    fim = await hass.config_entries.flow.async_configure(
        fluxo["flow_id"],
        {
            "distribuidora": "Enel SP",
            **OPCOES,
            "tipo_valor": "sem_impostos",
            "valor_tarifa": 0.78938,
            "icms": 0,
            "pis_cofins": 0,
        },
    )
    assert fim["type"] == "create_entry"
