# Slack × temperatura do núcleo (DE10-Lite) — 21/12/2026

Mesmo `.sof` nos dois ciclos: `hdl/bitstreams/max10_aging_top_temperatura_2026-12-21.sof`.
Dados brutos: `data/temperatura_2026-12-21/`. Leitura: `hdl/scripts/medir.tcl` (média de 256 medidas por linha, cerca de 1 s).

| Ciclo | Arquivos | Leituras | Faixa (°C) | Coeficiente (ps/°C) | R² |
|---|---|---|---|---|---|
| 1 (quarto, ~33 °C) | aquecendo, esfriando | 2298 | 40,7 a 76,4 | -17,7 | 0,995 |
| 2 (laboratório) | tensao | 940 | 32,8 a 76,9 | -17,3 | 0,995 |

- Todas as linhas: 256/256 medidas válidas, `lock=1`, `step_err=0`.
- No ciclo 2 foi descartada uma leitura isolada de temperatura (94,2 °C às 16:35:00, entre 58,6 e 58,4 °C; slack normal). Causa não confirmada; ocorreu perto do horário de uma medida com multímetro. O CSV bruto a mantém.
- Na mesma temperatura, o ciclo 2 leu em média cerca de 20 ps abaixo do ciclo 1 (0,2 passo). O aquecimento foi mais rápido.
- Os degraus da curva vêm principalmente da resolução de 96 ps por passo.

## Tensão em VCC1P2 (Fluke 115, durante o ciclo 2)
| T núcleo (°C) | Tensão (V) | Horário |
|---|---|---|
| 32,9 | 1,214 | 16:30 |
| ~60 | 1,215 | 16:35 |
| ~75 | 1,214 | ~16:42 |

## Limitações
Temperatura absoluta não aferida; uma única placa; tensão medida em três pontos, não continuamente nem dentro do chip.

## Verificação
Integração testada em simulação: 13/13 testes unitários e 2 dos 6 de integração (`run_sim.sh`); os demais não foram repetidos após a mudança. Build no Quartus com `RESULTADO: OK`.
Gráfico: `python3 host/plot_slack_temp.py data/temperatura_2026-12-21/*.csv`
