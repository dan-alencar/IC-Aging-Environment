# Validação em placa (DE10-Lite) — 09/12/2026

Build padrão (`CHAIN_PIN_MODE=0`, `CHAIN_STAGES=50`, `C_PS=2500`): setup clk[2] +0,402 ns (slow 85 °C), atraso da cadeia 33,298 ns (STA), `.sof` checksum `002D0F5E`.
Leitura na placa: média ≈ 1870 passos (display 074E/074D), sigma 0,25–0,44 passos (24–42 ps), 0 perdidos, `step_err=0`.

## Monitor Python (ESP32 como ponte USB-serial)
10756 pacotes em 47 s (≈229/s): 0 saltos de `seq`, todos `valid=1`, `lock=1`, `calibrated=1`, `step_err=0`, `STEP_PS`=96,15 ps; leitura 1870 (93%) e 1871 (7%).
Heartbeat não apareceu (só é enviado sem medição por 1 s) — não visto em hardware. Corrigido: `slack_ns` do `uart_monitor.py` estava 10× maior.
Reproduzir: `scripts/` do host (`uart_monitor.py PORTA --csv ...`, `plot_csv.py ARQ.csv`); ponte: `host/esp32_uart_bridge/`.

## Item 1.3 — slack × tamanho do DUT (`scripts/dut_size_run.py`, `PIN_MODE=1`, T=200 ns, C=2,5 ns)
| N inversores | atraso STA 85 °C (ns) | leitura média (passos) | sigma (passos) | perdidos |
|---|---|---|---|---|
| 25 | 26,909 | 1948,90 | 0,29 | 0 |
| 50 | 48,581 | 1840,09 | 0,38 | 0 |
| 75 | 70,457 | 1737,12 | 0,40 | 0 |
| 100 | 92,328 | 1625,52 | 0,68 | 0 |

Regressão: folga = 197,711 − 0,4127·N (ns), R² = 0,99978 → ≈ 413 ps por inversor na placa (STA pior caso ≈ 870 ps; razão ≈ 0,47 estável).
A trava de posição cobre só os 50 primeiros estágios (N=25 aponta nós inexistentes; N=75/100 têm estágios extras livres); não verificados os avisos do Quartus.

## Itens 1.2 e 1.4 (`scripts/calibration_run.py`, `PIN_MODE=1`)
| Variante | Leitura | valid / sat_hi | Observação |
|---|---|---|---|
| N=50, C=5 ns | 1840,17 | 1 / 0 | igual a C=2,5 ns (1840,1) |
| N=50, C=10 ns | 1840,18 | 1 / 0 | idem |
| N=10, C=2,5 ns | 2020,00 | 1 / 0 | a regressão extrapolada previa 2013,3 |
| N=10, C=5 ns | 2020,00 | 1 / 0 | caso de limite |
| N=10, C=10 ns | 1983,9 | 0 / 1 | saturada e sinalizada; 7,9 passos acima de SAT_K=1976 (causa não verificada) |

Com atraso > C a leitura não depende de C; com atraso < C satura e é marcada inválida. 224 pacotes perdidos na 1ª variante (causa não confirmada; 0 nas demais).
Repetibilidade: mesmo `.sof` reprogramado 4×: 1840,17 / 1840,18 / 1840,18 / 1840,18 (1 ps).

## Verificação (C5)
`scripts/run_sim.sh`: 20/20 testes; `scripts/mutation_check.sh`: 16/16 mutantes detectados (Icarus 13.0, modelos comportamentais).

## Monitor ao vivo (`uart_monitor.py PORTA --live --csv ARQ.csv`, item 3.3)
Janela que atualiza em tempo real (slack em ns com média móvel, histograma da leitura, flags, avisos, taxa, perdas por `seq`, bytes descartados,
heartbeats) e grava o CSV ao mesmo tempo. `--live --demo` usa dados simulados (sem placa); `--live --png ARQ --seconds N` salva um instantâneo.
Teste na placa (30 s): 6368 medições, todas `valid=1`/`lock=1`/`calibrated=1`/`step_err=0`; leitura 1870 (86%) e 1871 (14%), sigma 0,34 passos;
`slack_ns` = 179,800 ns. Um único salto de `seq` de 519 pacotes (lacuna de ≈2,15 s sem dados), compatível com mau contato momentâneo no cabo da
ESP32 (hipótese; não confirmada). A janela exibe "SEM DADOS HÁ x s" e o contador de perdas quando isso ocorre.
