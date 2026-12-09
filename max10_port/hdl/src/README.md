# hdl/src/ — RTL, restrições e simulação

```
rtl/top/            max10_aging_top.sv       topo: PLL, sensor, controlador, UART, displays
rtl/aging_sensor/   aging_sensor_core.sv     XOR + FFs (sys, ps, alarm) do sensor
                    critical_path_chain.sv   cadeia de 50 LUTs (fiftyfivenm_lcell_comb)
                    scc_controller.sv        laco continuo: varre, trava, devolve a fase, repete
                    alarm_filter.sv          filtro do alarme em amostras do catcher (C6)
rtl/uart/           uart_packet_sender.sv    pacote de telemetria v2 (docs/telemetry_v2.md)
                    uart_tx.sv               transmissor 115200 8N1
rtl/display/        hex7seg.sv               slack_count em 4 displays de 7 segmentos (hex)
constraints/        max10_aging.sdc          timing (set_max_delay do XOR, false paths justificados)
                    sensor_placement.qsf     posicao travada do sensor (gerado, C8)
sim/                testbenches e modelos comportamentais (so simulacao; ver ../../docs/verificacao.md)
```

O `.qsf` unico do projeto fica em `hdl/` (`max10_aging_top.qsf`). Suíte de testes:
`bash scripts/run_sim.sh` (a partir de `hdl/`). Pacote de telemetria: `../../docs/telemetry_v2.md`.
