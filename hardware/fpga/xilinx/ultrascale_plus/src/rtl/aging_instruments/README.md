# Instrument blocks (WP3)

Generic RTL for the aging instruments of `docs/architecture/CROC_BURNIN_DESIGN.md` §3 (S1–S4)
and the runtime profile change of P3/SLM3. Plain SystemVerilog with Xilinx primitives under
`FBS_XILINX` and a behavioural model otherwise (as `fbs_aging/`), no IP. **Not integrated in
`fbs_aging_top`**; the colleague's `fbs_croc_aging` (TVLSI---Slack-Scanner) and a later IC-Aging
payload include them through `files.f` (contract: design §13).

| Block | What | Clock domains |
|---|---|---|
| `ai_sensor` | FF1 (phase clock) / FF2 (launch clock) / XOR / FF3 (catcher), DONT_TOUCH (the `modern_sensible` of `aging_fabric.sv`) | the three probe clocks |
| `ai_ref_chain` | reference chain: static input at a polarity that flips every `flip_period_i` ticks (deferred past a measurement window, `flip_o` for EVENT REF_FLIP); toggles only inside `measure_i`; `STAGES` LUT1 buffers + sensor | control `clk_i`, drive `clk_meas` (2-FF synchronisers) |
| `ai_null_chain` | launch FF → one LUT → sensor; launches only while `en_i` | `clk_meas` |
| `ai_ring_osc` | NAND + inverters ring, 32-bit counter cleared while stopped, enabled for exactly `gate_cycles_i` platform cycles, read when static (two equal samples) | `clk_i`, ring |
| `ai_probe_gate` | BUFGCE on the phase and catcher clocks, and the scan sequence: enable → settle → arm → sweep (sweeper owns the PS port) → home by reverse steps, checked by the step count → disable; failure codes and `home_fail_o` (EVENT PHASE_HOME_FAIL) | `clk_i` = PSCLK |
| `ai_mmcm_drp` | MMCM reconfiguration: reset, read-modify-write of each (addr, mask, data) of a profile table over DRP, release, wait lock (`relock_o`), replay the saved fine-phase steps, `profile_o` | `clk_i` = DCLK = PSCLK |

Tests: `sim/test_instruments.py` (cocotb + Verilator, `sim/instruments/`), lint in
`tools/check_fbs.sh`. The test wrappers `sim/instruments/tb_*.sv` have no ports: with Verilator
5.053 and cocotb 2.1, writes to the top-level input ports of these blocks were lost (cocotb
wrote the port's internal copy, which the model then overwrote), so cocotb drives plain
variables of the wrapper.

## Integration notes

- **One phase-shift port.** `ai_probe_gate` and `ai_mmcm_drp` both drive PSEN/PSINCDEC; the
  integrator muxes them (they never run together: a profile change pauses the scanner, SLM3).
  `ai_probe_gate.phase_pos_o` is the position to pass as `ai_mmcm_drp.phase_target_i`.
- **Profile tables** (`ai_mmcm_drp` `TABLE`, `COUNT`) come from the MMCM DRP register map
  (XAPP888 for the dividers, or the clocking wizard's dynamic-reconfiguration output) for the
  routed design. None are given here. The phase replay restores the same phase only when the
  profile keeps the VCO frequency (one step is 1/56 of the VCO period); otherwise the caller
  scales the target.
- **Reference length** (`ai_ref_chain` `STAGES`): sized to the median routed delay of the
  group's qualified taps (±10 %, post-route STA, design S1). Only the build can tell.
- **Fixed placement and routing** of chains, sensors and probe clocks follows the V19 approach
  of `fbs_aging` (design §3, "PnR fixo"); these blocks carry DONT_TOUCH on every cell the
  constraints will name.

## Open checks

- **[VERIFY G1]** the fine-phase state survives the BUFGCE being off (simulation with the
  MMCME4_ADV model, then the null chain on silicon).
- **[VERIFY]** `BUFGCE` `CE_TYPE("HARDSYNC")` against UG974 for the Vivado version in use (the CE
  comes from the platform clock, asynchronous to the probe clocks).
- **[VERIFY F1]** the CROC survives a profile change without reset (design SLM3).
- No synthesis or implementation run yet (no `FBS_XILINX` build of these blocks).
