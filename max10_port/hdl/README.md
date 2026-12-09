# hdl/ — Aging sensor on MAX 10 (DE10-Lite)

*[Português](README.pt-BR.md)*

## Target
- Device: **10M50DAF484C7G** (DE10-Lite)
- Toolchain: **Quartus Prime Lite 25.1std, build 1129** (`25.1std.0 Lite Edition`). Use this exact version: fitter changes between versions invalidate comparisons.

## Build (clean clone)
```
cd max10_port/hdl
bash scripts/create_project.sh                  # integrity check of the versioned project (files, device, SignalTap OFF, placement lock)
bash scripts/build_bitstream.sh                 # compile + checks
bash scripts/build_bitstream.sh --bitstream     # ...and keep the .sof in bitstreams/ named with the git hash
```
(or open `max10_aging_port.qpf` in the GUI.) Quartus is found through `QUARTUS_BIN`, the `PATH`, or `C:\altera_lite\25.1std` when run from WSL.
Output goes to `output_files/` (git-ignored). Program `output_files/max10_aging_top.sof`.

`build_bitstream.sh` fails (exit 1) if: the Quartus version differs from 25.1std build 1129; any `scc_controller`/`alarm_filter`/`critical_path_chain`/`aging_sensor_core`
register is "stuck at GND/VCC" in `map.rpt`; any slack in `sta.summary` is negative; the `.sof` is missing. `--check-only` re-checks an existing build without compiling.
Policy (C8): **one `.sof` per campaign** — keep it in `bitstreams/` (the only place `.sof` is not git-ignored) with its `.txt` (commit, Quartus version, sha256, chain delay) and take a baseline reading with it.
`--bitstream` refuses a dirty source tree unless `--allow-dirty` (then the name gets `-dirty`).

## Layout
```
max10_aging_port.qpf / .qsf   project + assignments (pins, placement, sources)
aging_pll.v / .qip / .ppf     PLL IP (dynamic phase shift)
src/rtl/                      top/, aging_sensor/, uart/, display/
src/constraints/max10_aging.sdc   timing constraints
src/sim/                      testbenches + behavioral models (simulation only)
scripts/run_sim.sh            3-level test suite (unit / integration / atoms), Icarus Verilog, no Quartus needed
scripts/mutation_check.sh     injects defects and checks the suite catches them
scripts/sta_chain_delay.py    chain delay from the Timing Analyzer summary (C8: compare builds)
scripts/extract_sensor_placement.py   locks the sensor placement (C8)
scripts/c8_sweep.py           N builds + comparison of placement and routing (C8)
scripts/create_project.*      integrity check of the versioned project (does not compile)
scripts/build_bitstream.sh    compile + checks (stuck-at, slack, version) + optional bitstreams/ copy
scripts/check_layout.sh       checks the scripts/layout exist and have valid syntax
scripts/dut_size_run.py       board test: slack vs chain size (CHAIN_STAGES=25/50/75/100), needs the board + ESP32 with the `esp32_uart_rx` sketch (text statistics)
scripts/calibration_run.py    board test: catcher/saturation calibration and repeatability (C_PS variants); needs the board + ESP32 with the `esp32_uart_bridge` sketch (raw bytes)
scripts/serial_diag.py        lists COM ports and counts bytes received (is the ESP32 sending?)
bitstreams/                   one .sof per campaign + .txt (created by build_bitstream.sh --bitstream)
../docs/                      telemetry_v2.md (UART packet), verificacao.md (test suite), c8_reprodutibilidade.md, validacao_placa_2026-12-09.md
../host/                      PC tools: uart_monitor.py (--live, --compat-csv), plot_csv.py, ESP32 sketches (see ../host/README.md)
```

## Rules
- Commit only text sources. Never commit `db/`, `output_files/`, `.pof`, `.bak` or stray `.sof` (see `../.gitignore`); the only `.sof` kept are the campaign ones in `bitstreams/`.
- SignalTap is OFF in the committed `.qsf`; enable it only in your local copy.
- Sensor placement is locked by `src/constraints/sensor_placement.qsf` (block inside the `.qsf`). If you change the sensor RTL, recompile and run `python scripts/extract_sensor_placement.py`; compare builds with `python scripts/sta_chain_delay.py`.
- If you change `aging_pll.v` (periods, catcher phase, phase step), update the matching parameters in `max10_aging_top.sv`.
