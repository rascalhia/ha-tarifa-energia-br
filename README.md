<p align="center">
  <img src="https://raw.githubusercontent.com/rascalhia/ha-tarifa-energia-br/main/custom_components/tarifa_energia_br/brand/icon.png" alt="" width="120">
</p>

<h1 align="center">Tarifa de Energia BR</h1>

<p align="center">
  O preço real do kWh no Home Assistant, com a tarifa da sua distribuidora, a bandeira do mês e os impostos.
</p>

<p align="center">
  <a href="https://github.com/rascalhia/ha-tarifa-energia-br/releases"><img src="https://img.shields.io/github/v/release/rascalhia/ha-tarifa-energia-br" alt="Versão"></a>
  <a href="https://hacs.xyz"><img src="https://img.shields.io/badge/HACS-personalizado-41BDF5.svg" alt="HACS"></a>
  <a href="https://github.com/rascalhia/ha-tarifa-energia-br/actions/workflows/validate.yml"><img src="https://github.com/rascalhia/ha-tarifa-energia-br/actions/workflows/validate.yml/badge.svg" alt="Validação"></a>
  <a href="https://github.com/rascalhia/ha-tarifa-energia-br/blob/main/LICENSE"><img src="https://img.shields.io/github/license/rascalhia/ha-tarifa-energia-br" alt="Licença"></a>
</p>

<p align="center">
  <img src="https://raw.githubusercontent.com/rascalhia/ha-tarifa-energia-br/main/docs/images/how-it-works.png" alt="A integração busca na ANEEL a bandeira do mês e a tarifa da distribuidora, aplica os impostos da sua conta e entrega a tarifa final por kWh para o painel de Energia" width="800">
</p>

## Por que usar

Um valor fixo de kWh num helper fica errado sempre que muda a bandeira, a distribuidora reajusta a tarifa ou mudam os impostos. Esta integração acompanha tudo isso sozinha:

- Busca a tarifa residencial da sua distribuidora nos [dados abertos da ANEEL](https://dadosabertos.aneel.gov.br/dataset/tarifas-distribuidoras-energia-eletrica) e atualiza sozinha nos reajustes.
- Busca a bandeira do mês nos [dados de bandeiras da ANEEL](https://dadosabertos.aneel.gov.br/dataset/bandeiras-tarifarias).
- Aplica ICMS e PIS/COFINS e, na data de início da CBS/IBS (01/03/2027 por padrão), troca sozinha para o novo regime.
- Consulta a ANEEL uma vez por dia. Quando o mês ou a vigência da tarifa começa sem dados publicados, consulta a cada 3 horas até eles saírem.
- Se a ANEEL estiver fora do ar, usa os últimos dados salvos e tenta de novo em 1 hora.

Numa conta real da Enel SP, o kWh com impostos saiu a R$ 0,99586. A integração calculou R$ 0,9960.

<p align="center">
  <img src="https://raw.githubusercontent.com/rascalhia/ha-tarifa-energia-br/main/docs/images/device.png" alt="Tela do dispositivo no Home Assistant com bandeira verde, tarifa final de R$ 0,9960 por kWh, tarifa sem impostos de R$ 0,7894 e carga de impostos de 20,8%" width="320">
</p>

## Instalação

Requer o Home Assistant 2026.12 ou mais novo.

[![Abrir no HACS](https://my.home-assistant.io/badges/hacs_repository.svg)](https://my.home-assistant.io/redirect/hacs_repository/?owner=rascalhia&repository=ha-tarifa-energia-br&category=integration)

Ou, manualmente:

1. No HACS, abra **⋮ → Repositórios personalizados**.
2. Adicione `https://github.com/rascalhia/ha-tarifa-energia-br` com o tipo **Integração**.
3. Baixe a integração e reinicie o Home Assistant.
4. Em **Configurações → Dispositivos e serviços**, adicione **Tarifa de Energia BR**.

[![Adicionar integração](https://my.home-assistant.io/badges/config_flow_start.svg)](https://my.home-assistant.io/redirect/config_flow_start/?domain=tarifa_energia_br)

## Configuração

Escolha de onde vem a tarifa:

- **Buscar na ANEEL (recomendado):** escolha a distribuidora na lista. A tarifa usada é a residencial convencional (B1).
- **Informar manualmente:** para tarifa social, tarifa branca ou distribuidora fora da lista.

Nos dois casos, informe os impostos que aparecem na sua conta de luz:

| Campo | O que informar |
| --- | --- |
| ICMS | Alíquota impressa na conta |
| PIS + COFINS | Soma das duas alíquotas da conta (por exemplo, 0,60 + 2,75 = 3,35) |
| CBS + IBS | 10,5% em 2027 (10,4% + 0,1%) |
| CBS/IBS na base do ICMS | Ligado por padrão, conforme o entendimento da Sefaz-SP |
| Início da CBS/IBS | 01/03/2027 por padrão. A lei previa 01/01/2027, mas o STF homologou o adiamento. Altere se a data mudar de novo |
| Bandeira | Automática ou uma cor fixa |

No modo manual, informe também a tarifa e se ela está com ou sem impostos. A tarifa sem impostos aparece na coluna "Tarifa unit" da conta (TUSD + TE).

Algumas distribuidoras aparecem com o nome comercial e o código da ANEEL, por exemplo **Enel SP (ELETROPAULO)**.

Para alterar os impostos depois, use **Configurar** na integração.

### ICMS pelo consumo do ciclo

Em vários estados, a alíquota do ICMS residencial depende do consumo do mês, e ela vale para a conta inteira. Em SP, por exemplo, a conta é isenta até 90 kWh, paga 12% de 91 a 200 kWh e 18% acima disso.

No modo ANEEL, a integração pode escolher a faixa sozinha. Em **Configurar**:

1. Em **ICMS**, escolha **Pelo consumo do ciclo**.
2. Em **Sensor de consumo do ciclo**, escolha um sensor com a energia acumulada desde o início do ciclo, em kWh. Pode ser um `utility_meter` mensal ou um sensor que some vários deles.
3. Se o sensor não for um `utility_meter`, informe o **dia em que o ciclo recomeça**.

Como funciona:

- As faixas de cada estado vêm do [Watt Certo](https://wattcerto.com.br), consultadas uma vez por dia junto com a ANEEL.
- A faixa é escolhida pelo consumo **projetado** do ciclo (consumo até agora ÷ dias passados × dias do ciclo). Assim o custo não começa o mês com isenção e pula para 18% depois.
- Nos primeiros 5 dias do ciclo, quando a projeção ainda é instável, vale o total do ciclo anterior.
- O início e o fim do ciclo, e o total do ciclo anterior, são lidos dos atributos `last_reset`, `next_reset` e `last_period` do `utility_meter`. Num sensor que soma vários medidores, a integração lê os medidores somados.
- O campo de ICMS fixo continua valendo como reserva, se as faixas ou o sensor estiverem indisponíveis.
- O sensor **Carga de impostos** mostra a faixa aplicada, a base usada (projeção ou ciclo anterior), o estado e o link da lei.
- O sensor de diagnóstico **Consumo projetado do ciclo** vem desativado, para não gravar no histórico a cada poucos minutos. Ative se quiser acompanhar.

## Sensores

| Sensor | Unidade |
| --- | --- |
| Tarifa final | R$/kWh |
| Tarifa sem impostos | R$/kWh |
| Adicional da bandeira (com impostos) | R$/kWh |
| Bandeira tarifária | cor |
| Carga de impostos | % |
| Última consulta à ANEEL | data e hora |
| Consumo projetado do ciclo (desativado por padrão) | kWh |

O sensor **Tarifa sem impostos** mostra também a resolução da ANEEL e o período de vigência.

No painel de Energia, escolha **Usar uma entidade com o preço atual** e selecione **Tarifa final**.

## Exemplo: aviso quando a bandeira muda

Esta automação manda uma notificação para o celular quando a ANEEL muda a bandeira, já com a tarifa final atualizada e o adicional por kWh. Ela ignora as passagens por indisponível, como num reinício do Home Assistant.

Troque os IDs dos sensores pelos da sua instalação (eles dependem da distribuidora e do idioma do Home Assistant) e o `notify.mobile_app_seu_celular` pelo seu serviço de notificação.

```yaml
alias: Energia - Bandeira tarifária mudou
description: >-
  Avisa quando a ANEEL muda a bandeira, com a tarifa final já atualizada e o
  adicional por kWh. Ignora passagens por indisponível.
triggers:
  - trigger: state
    entity_id: sensor.energia_enel_sp_eletropaulo_bandeira_tarifaria
    not_from:
      - unavailable
      - unknown
    not_to:
      - unavailable
      - unknown
actions:
  - delay: "00:00:05"
  - action: notify.mobile_app_seu_celular
    data:
      title: >-
        ⚡ Bandeira {{ nomes.get(trigger.to_state.state, trigger.to_state.state)
        }}
      message: >-
        Antes: {{ nomes.get(trigger.from_state.state, trigger.from_state.state)
        }}. Tarifa final: R$ {{ '%.4f' |
        format(states('sensor.energia_enel_sp_eletropaulo_tarifa_final') |
        float(0)) }}/kWh (adicional de R$ {{ '%.4f' |
        format(states('sensor.energia_enel_sp_eletropaulo_adicional_da_bandeira')
        | float(0)) }}).
      data:
        tag: bandeira_tarifaria
variables:
  nomes:
    green: verde
    yellow: amarela
    red_1: vermelha patamar 1
    red_2: vermelha patamar 2
    water_scarcity: escassez hídrica
mode: single
```

O estado do sensor de bandeira vem em inglês (`green`, `yellow`, `red_1`, `red_2`, `water_scarcity`), e a interface mostra a tradução. Por isso a variável `nomes` converte os valores para o texto da notificação. A `tag` faz cada aviso novo substituir o anterior no celular.

## Cálculo

Antes do início da CBS/IBS:

    final = (tarifa + bandeira) ÷ [(1 − PIS/COFINS) × (1 − ICMS)]

A partir do início da CBS/IBS, com CBS/IBS na base do ICMS:

    final = (tarifa + bandeira) × (1 + CBS/IBS) ÷ (1 − ICMS)

Com CBS/IBS fora da base do ICMS:

    final = (tarifa + bandeira) × [1 ÷ (1 − ICMS) + CBS/IBS]

## Limitações

- A busca na ANEEL cobre só a tarifa residencial convencional. Tarifa social, tarifa branca e geração distribuída usam o modo manual.
- Se a vigência da tarifa terminar antes de a ANEEL publicar a nova, a última é mantida e o atributo `provisional` fica `true`. O mesmo vale para a bandeira.
- O ICMS por faixa de consumo só está disponível no modo ANEEL, e depende das faixas publicadas pelo Watt Certo. Faltam AP, MA e RR.
- O ciclo do sensor de consumo pode não coincidir com o ciclo de leitura da conta. Nesse caso, a faixa é uma aproximação.
- A regra da CBS/IBS ainda precisa ser conferida com uma conta real.
- O adiamento da CBS/IBS para 01/03/2027 ainda será analisado pelo Plenário do STF. Se ele mudar a data, ajuste o campo **Início da CBS/IBS**.
- Não inclui iluminação pública (COSIP), multas nem cashback da tarifa social.

## Créditos

- Tarifas e bandeiras: [dados abertos da ANEEL](https://dadosabertos.aneel.gov.br).
- Faixas de ICMS por estado: [Watt Certo](https://wattcerto.com.br), que processa dados da ANEEL e a legislação de cada estado. Os dados estão sob a licença [Open Database License (ODbL) 1.0](https://opendatacommons.org/licenses/odbl/1-0/).
  - A integração usa as colunas de faixa de consumo, alíquota de ICMS, lei (`icms_fonte`) e data de leitura (`icms_lido_em`) do arquivo [`kwh_com_impostos.csv`](https://wattcerto.com.br/dados/kwh_com_impostos.csv), e guarda uma cópia na sua instalação do Home Assistant.
  - O crédito aparece também na tela **Configurar** e no atributo `attribution` dos sensores.
  - O arquivo `tests/fixtures/wattcerto.csv` reproduz algumas linhas desses dados para os testes e continua sob a ODbL (veja `tests/fixtures/NOTICE.md`). A licença MIT do repositório vale para o código, não para esses dados.
