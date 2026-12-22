# Telemetria UART — pacote v2 (relatório C7)

115200 baud, 8N1, FPGA → host. **15 bytes, little-endian.** Um pacote por medida concluída e um
*heartbeat* a cada 1 s (repete o último pacote, com a mesma `seq`, para o host saber que a placa está viva).

| Bytes | Campo | Descrição |
|---|---|---|
| 0–1 | sync | `0xA5 0x5A` |
| 2 | version | `2` |
| 3–4 | seq (u16) | medidas concluídas desde o reset; avança 1 por medida; dá a volta em 65535→0 |
| 5–6 | count (u16) | `slack_count`: número de passos de fase até o alarme. Só vale com `valid=1` |
| 7 | flags | b0 valid · b1 sat_hi · b2 fora_de_faixa (timeout ou alarme na origem) · b3 alarm (já filtrado) · b4 lock da PLL · b5 pll_lost · b6 calibrated · b7 = 0 |
| 8 | step_err (u8) | passos em que **não** se viu `phasedone` cair; satura em 255. Informativo |
| 9–10 | STEP_PS (u16) | passo de fase em centésimos de ps (96,15 ps → 9615). O host usa este valor, não uma constante |
| 11–12 | TSD (u16) | temperatura do núcleo: código do ADC (TSD) × 16. 0 = ainda sem leitura. Conversão para °C em `host/uart_monitor.py` (`tsd_to_c`) |
| 13–14 | CRC16 | CRC-16/MODBUS (poly 0xA001 refletido, init 0xFFFF) sobre os bytes 0..12, gravado em LE |

Mesmo CRC do app do Artix (`protocol.py`: `compute_crc16_modbus`, little-endian). Vetor de teste:
CRC("123456789") = 0x4B37.

Pacote real gerado pelo RTL na simulação (atraso 17,4 ns, `count = 1900`):
`a5 5a 02 01 00 6c 07 51 00 8f 25 00 00 4b c9`

## Como usar
- Só use `count` com `valid = 1`. `sat_hi`, `fora_de_faixa` e `pll_lost` explicam por que uma medida é inválida.
- **Perda de pacote** = salto na `seq`. O envio pega sempre a medida mais recente; se uma medida termina
  enquanto o pacote anterior ainda está sendo transmitido, ela é pulada e aparece como salto na `seq`
  (não é corrupção: corrupção é pega pelo CRC e o pacote é descartado).
- `step_err > 0` significa que a PLL não confirmou algum passo (ou o pulso de `phasedone` foi curto demais
  para ser visto). Não invalida a medida por si só; é um alerta de que o passo efetivo pode estar errado.
- Um pacote com `seq` repetida é heartbeat: não entra na estatística.

## Mudança em relação ao v1
O v1 (5 bytes, `0xAA`, checksum XOR, bit `seq` de 1 bit) foi removido. Não há compatibilidade: `uart_monitor.py`
e `esp32_uart_rx.ino` foram atualizados juntos. O app do Artix (`App_FPGAging_Slack_Sensor`) tem outro formato e
não decodifica este pacote sem adaptação.

## Filtro de alarme (C6) — o que muda no que o sensor mede
O alarme só muda uma vez por ciclo do catcher (5 MHz). O controlador agora só aceita o alarme quando ele
aparece em `ALARM_FILTER_SAMPLES` (padrão 4) amostras **consecutivas do catcher**; enquanto o alarme está alto
mas ainda não confirmado, a fase é mantida parada (não avança nem recua) e a decisão espera. Se o alarme cair,
o contador zera e a varredura segue. A taxa de parada prematura por ruído cai de p para ≈ p^N.
O LED/pino `alarm` continua mostrando o alarme bruto; o bit `alarm` do pacote é o alarme sincronizado.
