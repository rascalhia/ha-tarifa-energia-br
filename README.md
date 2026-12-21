# Tarifa de Energia BR

Integração do Home Assistant que calcula o preço do kWh no Brasil, com bandeira tarifária e impostos.

- Busca a bandeira do mês nos [dados abertos da ANEEL](https://dadosabertos.aneel.gov.br/dataset/bandeiras-tarifarias), sem cadastro.
- Aplica ICMS e PIS/COFINS e, a partir de 01/01/2027, troca sozinha para CBS/IBS.
- Se a ANEEL estiver fora do ar, usa os últimos dados salvos.

## Instalação

1. No HACS, abra **⋮ → Repositórios personalizados**.
2. Adicione `https://github.com/rascalhia/ha-tarifa-energia-br` com o tipo **Integração**.
3. Baixe a integração e reinicie o Home Assistant.
4. Em **Configurações → Dispositivos e serviços**, adicione **Tarifa de Energia BR**.

## Configuração

Tenha uma conta de luz em mãos.

| Campo | O que informar |
| --- | --- |
| Tarifa | Valor total do kWh (TE + TUSD), sem o adicional de bandeira |
| O valor informado está | Com ou sem impostos |
| Impostos federais da conta usada | PIS/COFINS para contas até dezembro de 2026 |
| ICMS | Alíquota impressa na conta |
| PIS + COFINS | Soma das alíquotas da mesma conta |
| CBS + IBS | 10,5% em 2027 (10,4% + 0,1%) |
| CBS/IBS na base do ICMS | Ligado por padrão, conforme o entendimento da Sefaz-SP |
| Bandeira | Automática ou uma cor fixa |

Para alterar depois, use **Configurar** na integração. Atualize a tarifa após o reajuste anual da distribuidora.

## Sensores

| Sensor | Unidade |
| --- | --- |
| Tarifa final | R$/kWh |
| Tarifa sem impostos | R$/kWh |
| Adicional da bandeira (com impostos) | R$/kWh |
| Bandeira tarifária | cor |
| Carga de impostos | % |
| Última consulta à ANEEL | data e hora |

No painel de Energia, escolha **Usar uma entidade com o preço atual** e selecione **Tarifa final**.

## Cálculo

Até 31/12/2026:

    final = (tarifa + bandeira) ÷ [(1 − PIS/COFINS) × (1 − ICMS)]

A partir de 01/01/2027, com CBS/IBS na base do ICMS:

    final = (tarifa + bandeira) × (1 + CBS/IBS) ÷ (1 − ICMS)

Com CBS/IBS fora da base do ICMS:

    final = (tarifa + bandeira) × [1 ÷ (1 − ICMS) + CBS/IBS]

## Limitações

- A tarifa da distribuidora ainda é digitada. A busca automática está prevista para a versão 0.2.
- Se a ANEEL ainda não publicou o mês atual, a última bandeira é mantida e o atributo `provisional` fica `true`.
- O ICMS não muda sozinho por faixa de consumo.
- A regra de 2027 ainda precisa ser conferida com uma conta real.
- Não inclui iluminação pública (COSIP), multas, tarifa branca nem cashback da tarifa social.
