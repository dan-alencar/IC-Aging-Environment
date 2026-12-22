# hdl/ — Sensor de envelhecimento no MAX 10 (DE10-Lite)

*[English](README.md)*

## Alvo
- Dispositivo: **10M50DAF484C7G** (DE10-Lite)
- Ferramenta: **Quartus Prime Lite 25.1std, build 1129** (`25.1std.0 Lite Edition`). Use exatamente esta versão: mudanças do fitter entre versões invalidam comparações.

## Build (clone limpo)
```
cd max10_port/hdl
bash scripts/create_project.sh                  # confere o projeto versionado (arquivos, dispositivo, SignalTap OFF, trava de posicionamento)
bash scripts/build_bitstream.sh                 # compila + verificações
bash scripts/build_bitstream.sh --bitstream     # ...e guarda o .sof em bitstreams/ com o hash do commit no nome
```
(ou abra `max10_aging_port.qpf` na interface.) O Quartus é achado por `QUARTUS_BIN`, pelo `PATH`, ou em `C:\altera_lite\25.1std` quando rodado no WSL.
A saída vai para `output_files/` (ignorada pelo git). Grave `output_files/max10_aging_top.sof`.

O `build_bitstream.sh` falha (saída 1) se: a versão do Quartus difere de 25.1std build 1129; algum registrador de `scc_controller`/`alarm_filter`/`critical_path_chain`/`aging_sensor_core`
aparece "stuck at GND/VCC" no `map.rpt`; alguma folga do `sta.summary` é negativa; falta o `.sof`. `--check-only` reconfere um build existente sem compilar.
Política (C8): **um `.sof` por campanha** — guarde-o em `bitstreams/` (único lugar onde `.sof` não é ignorado pelo git) com o `.txt` (commit, versão do Quartus, sha256, atraso da cadeia) e faça uma leitura-base com ele.
`--bitstream` recusa fontes não commitadas, a menos que use `--allow-dirty` (aí o nome ganha `-dirty`).

## Estrutura
```
max10_aging_port.qpf / .qsf   projeto + atribuições (pinos, posicionamento, fontes)
adc_tsd.qsys / adc_tsd/       IP Modular ADC Core (sensor de temperatura interno, 1o ADC); regenerar pelo Platform Designer se faltar
aging_pll.v / .qip / .ppf     IP da PLL (deslocamento dinâmico de fase)
src/rtl/                      top/, aging_sensor/, uart/, display/
src/constraints/max10_aging.sdc   restrições de timing
src/sim/                      testbenches + modelos comportamentais (só simulação)
scripts/run_sim.sh            suíte de testes em 3 níveis (unitário / integração / átomos), Icarus Verilog, sem Quartus
scripts/mutation_check.sh     injeta defeitos e confere que a suíte os detecta
scripts/sta_chain_delay.py    atraso da cadeia pelo resumo do Timing Analyzer (C8: comparar builds)
scripts/extract_sensor_placement.py   trava o posicionamento do sensor (C8)
scripts/c8_sweep.py           N compilações + comparação de posição e roteamento (C8)
scripts/create_project.*      confere a integridade do projeto versionado (não compila)
scripts/build_bitstream.sh    compila + verificações (stuck-at, folga, versão) + cópia opcional em bitstreams/
scripts/check_layout.sh       confere que os scripts/layout existem e têm sintaxe válida
scripts/dut_size_run.py       teste na placa: slack x tamanho da cadeia (CHAIN_STAGES=25/50/75/100), precisa da placa + ESP32 com o sketch `esp32_uart_rx` (estatísticas em texto)
scripts/calibration_run.py    teste na placa: calibração do catcher/saturação e repetibilidade (variantes de C_PS); precisa da placa + ESP32 com o sketch `esp32_uart_bridge` (bytes crus)
scripts/medir.tcl            le slack + temperatura do nucleo pelo USB-Blaster, sem ESP32 (`quartus_stp -t scripts/medir.tcl NOME`, grava NOME.csv)
scripts/serial_diag.py        lista portas COM e conta bytes recebidos (a ESP32 está enviando?)
bitstreams/                   um .sof por campanha + .txt (criado por build_bitstream.sh --bitstream)
../docs/                      telemetry_v2.md (pacote UART), verificacao.md (suíte de testes), c8_reprodutibilidade.md, validacao_placa_2026-12-09.md
../host/                      ferramentas do PC: uart_monitor.py (--live, --compat-csv), plot_csv.py, sketches ESP32 (ver ../host/README.pt-BR.md)
```

## Regras
- Versione só texto-fonte. Nunca `db/`, `output_files/`, `.pof`, `.bak` nem `.sof` soltos (ver `../.gitignore`); os únicos `.sof` guardados são os de campanha em `bitstreams/`.
- SignalTap está DESLIGADO no `.qsf` versionado; ligue só na sua cópia local.
- O posicionamento do sensor é travado por `src/constraints/sensor_placement.qsf` (bloco dentro do `.qsf`). Se mudar o RTL do sensor, recompile e rode `python scripts/extract_sensor_placement.py`; compare builds com `python scripts/sta_chain_delay.py`.
- Se mudar `aging_pll.v` (períodos, fase do catcher, passo de fase), atualize os parâmetros correspondentes em `max10_aging_top.sv`.
