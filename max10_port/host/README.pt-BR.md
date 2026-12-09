# host/ — Aquisição e monitoramento no PC

*[Read in English](README.md)*

A placa envia um pacote UART de 15 bytes (ver [`../docs/telemetry_v2.md`](../docs/telemetry_v2.md)) por uma ponte ESP32
(ou qualquer adaptador USB-serial 3,3 V). As ferramentas abaixo decodificam, verificam (CRC, sequência), registram e plotam.

## Python (precisa de `pip install pyserial matplotlib`)

| Arquivo | O que faz |
|---|---|
| `uart_monitor.py` | Lê a porta serial, valida CRC16 e `seq` (conta pacotes perdidos), imprime uma linha por medida. |
| `plot_csv.py` | Figura-resumo de um CSV: slack no tempo, histograma, contagem de perdas e avisos. |

```
python uart_monitor.py --selftest                 # autoteste do decodificador, sem placa
python uart_monitor.py COM5 --csv log.csv         # monitor em texto + CSV (colunas nativas da MAX10)
python uart_monitor.py COM5 --live --csv log.csv  # janela AO VIVO: gráfico, histograma, flags, taxa, perdas
python uart_monitor.py --live --demo              # janela ao vivo com dados simulados (sem placa)
python uart_monitor.py --live --demo --seconds 5 --png snap.png   # sem janela: salva um instantâneo
python uart_monitor.py COM5 --csv log.csv --compat-csv           # CSV no formato do pipeline do Artix-7
python plot_csv.py log.csv --out log.png
```

Só um programa pode usar a porta serial: feche o Serial Monitor do Arduino antes.

### Formatos de CSV
- **Padrão**: `timestamp,seq,count,slack_ns,valid,sat_hi,out_of_range,alarm,lock,pll_lost,calibrated,step_err,step_ps,tsd,lost_packets,heartbeat`.
- **`--compat-csv`**: as 9 primeiras colunas são as do `App_*/logger.py` (Artix-7):
  `time_sec,oven_temp_c,oven_setpoint_c,oven_output_pct,psu_voltage_v,psu_current_a,dut_temp_c,dut_slack,dut_volt`.
  `dut_slack` guarda a **leitura `k` (passos)**, vazia se a leitura for inválida/fora de faixa; `oven_*`, `psu_*` e `dut_volt`
  ficam vazias (a placa MAX10 não mede isso; outra ferramenta pode preencher). Depois vêm os extras da MAX10
  (`seq,valid,sat_hi,out_of_range,alarm,lock,pll_lost,calibrated,step_err,step_ps,slack_ns,lost_packets,tsd`). Heartbeats são omitidos.
  A metadata (início, porta, baud, hash git do host) vai para `<csv>.meta.txt`, mantendo o CSV limpo para o pipeline.
  *Verificado:* ordem/nomes das colunas e o gráfico com `plot_csv.py`. *Não verificado:* carregar no pipeline `analysis/` em si (não há dados lá para testar).
- `slack_ns` = `count × step_ps / 1000`. É a leitura de atraso medida, não a folga do STA.

## ESP32 (Arduino, FQBN `esp32:esp32:esp32`, core 2.0.x)

| Pasta | O que faz |
|---|---|
| `esp32_uart_bridge/` | **Use esta com as ferramentas do PC.** Lê a UART da FPGA no GPIO25 (115200 8N1) e repassa os bytes crus pelo USB a 115200. |
| `esp32_uart_rx/` | Modo autônomo: a própria ESP32 decodifica e imprime estatísticas (`[100 medidas] ...`). Tem `test_parser.cpp` para o parser. |

Ligação: pino TX da FPGA → GPIO25 da ESP32, GND comum. A ESP32 guarda só um dos dois sketches por vez.
