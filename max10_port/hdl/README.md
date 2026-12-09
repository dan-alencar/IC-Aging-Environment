# hdl/ — Aging sensor on MAX 10 (DE10-Lite)

*[Português](README.pt-BR.md)*

## Target
- Device: **10M50DAF484C7G** (DE10-Lite)
- Toolchain: **Quartus Prime Lite 25.1std, build 1129** (`25.1std.0 Lite Edition`). Use this exact version: fitter changes between versions invalidate comparisons.

## Build (clean clone)
```
cd max10_port/hdl
quartus_sh --flow compile max10_aging_port -c max10_aging_top   # or open max10_aging_port.qpf in the GUI
```
Output goes to `output_files/` (git-ignored). Program `output_files/max10_aging_top.sof`.

After building, check `output_files/*.map.rpt`: it must **not** list `scc_controller` registers as "stuck at GND".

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
scripts/check_layout.sh, create_project.*, build_bitstream.sh   project scaffolding
../docs/                      telemetry_v2.md (UART packet), verificacao.md (test suite)
```

## Rules
- Commit only text sources. Never commit `db/`, `output_files/`, `.sof/.pof`, `.bak` (see `../.gitignore`).
- SignalTap is OFF in the committed `.qsf`; enable it only in your local copy.
- Sensor placement is locked by `src/constraints/sensor_placement.qsf` (block inside the `.qsf`). If you change the sensor RTL, recompile and run `python scripts/extract_sensor_placement.py`; compare builds with `python scripts/sta_chain_delay.py`.
- If you change `aging_pll.v` (periods, catcher phase, phase step), update the matching parameters in `max10_aging_top.sv`.
