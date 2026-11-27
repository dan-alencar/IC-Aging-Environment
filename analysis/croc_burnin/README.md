# Burn-in analysis (WP6)

Analysis of burn-in logs for `ic_aging.burnin` (fbs_aging chains) and `ic_aging.croc_burnin`
(CROC taps), by the pre-registered plan of the methodology files in
`external/fpgaging-board-support/docs/methodology/` and `docs/architecture/CROC_BURNIN_DESIGN.md`
§5 (A2, A3). numpy only, so it runs in the fbs `.venv`.

    python3 analysis/croc_burnin/report.py --csv <App_Nexys CSV> --name PID-214 --target-c 125 --target-v 1.4 --out r.md
    python3 analysis/croc_burnin/report.py --session <fbs session> --board A --channel chain0 \
        --stress-phase stress --baseline-phase baseline --target-c 110 --target-v 0.95 --out r.md --json r.json
    python3 analysis/croc_burnin/validate_m1a.py --runs 100          # M1a validation on simulated data
    python3 -m pytest analysis/croc_burnin                            # also in tools/check_fbs.sh

| Module | What |
|---|---|
| `data.py` | `Series`; loaders for App_Nexys CSVs and fbs session folders (summary.csv, `<board>_AGING_WINDOW.csv`, a future `<board>_EVENT.csv`); setpoint and phase events |
| `segments.py` | qualification: soak hour, the hour after a stress change, AgingFlags NO_ALARM/STUCK/LOCK_LOST/PARTIAL, operator spans; optional masking after setpoint changes, analysed as separate segments |
| `regress.py` | the primary correction on {Tj, VCCINT, RO} and the **regressor rule** (`RegressorRuleError` for anything else); sensitivity table; bad-control check (does a channel drift at fixed T, V?) |
| `noise.py` | overlapping ADEV/HDEV pooled over contiguous runs, the 1–4 h floor and the 6–30 h level |
| `drift.py` | HAC drift (10-min blocks, 8 h Newey–West), floor-widened interval, floor rule T_min = 2·3√2·floor/\|β\|, Eq. 5, window slopes and W\*, power law; a last-window helper for the live monitor |
| `differential.py` | tap − reference − null, interpolated, valid only above the reference's measurement period |
| `oscillator.py` | M8: board-oscillator frequency offset from `t_board_ms` against `t_host_s` (wraps, resets, HAC error), hourly series for the sensitivity table, edge displacement |
| `stress.py` | items 1–2: trajectory, ⟨AF⟩ over 0.5–0.9 eV, the thermometer error (DS931 rev. 1.9 SYSMON: ±3.5 °C to 110 °C, ±5 °C at 110–125 °C) |
| `statespace.py` | M1a: local linear trend + random-walk sensitivities + K Gauss–Markov states fitted to the baseline's HDEV and frozen; innovations check; agreement criterion |
| `simulate.py` | flicker noise matched to a floor (the D&T simulation) plus a known linear drift |
| `report.py` | the Markdown report (Table 2 of D&T 2027 + detection table, sensitivity, differential, M8, M1a, verdict) and JSON |

The estimators are ports of `publications/papers/dt_sbcci2026/analysis/` (`dtlib.py`,
`timescales.py`, `hybrid_checks.py`, `run_analysis.py`) with the same definitions, extended to
logs with gaps (pooled over contiguous runs; gaps up to 60 s are bridged as the paper's
pipeline does). `analysis/dt2027/sbcci_metrics.py` stays the tool for the SBCCI 2026 tables
(Tables I–III); its Arrhenius convention (T_use 55 °C, Ea 0.7 eV) is the same here.

## Acceptance: PID-214 (data/campaigns/2026-05_rca_pid_212h)

Reproduced by `test_reproduces_dt2027_pid214`, against `publications/papers/dt_sbcci2026/generated/values.tex`:

| | This package | D&T 2027 |
|---|---|---|
| T mean / sd / error (°C) | 125.05 / 1.83 / +0.05 | 125.05 / 1.83 / +0.05 |
| ⟨AF⟩ at 0.7 eV | 78.1 | 78.1 |
| Residual floor, median HDEV 1–4 h (cnt) | 0.250 | 0.250 |
| 6–30 h level (cnt) | 0.321 | 0.32 |
| Drift, T and V (m cnt/h), 95 % HAC | −18.3 (−22.1 to −14.4) | −18.3 (−22.1 to −14.4) |
| Floor-limited widening of the interval | 1.39× | 1.4× |
| T_min, Hadamard rule 1–4 h / 6–30 h (h) | 116 / 149 | 116 / 149 |
| Window-slope spread W\* (h) | 91 | 91 |
| White-noise bound, Eq. 5 (h) | 19.5 | 19.5 |
| Allan floor, same rule (h) | 138 | 138 |
| 34 h windows: min / max / wrong sign | −76 / +44 / 30 % | −76 / +44 / 30 % |
| Power law n, 2 h blocks | 0.35 | 0.35 |
| Sensitivity: +P / +I / +O / +O,P (m cnt/h) | −5.9 / −14.6 / −14.0 / −5.1 | −5.9 / −14.6 / −14.0 / −5.1 |

**Differences**

- *Setpoint steps masked* (3 h after each of the 55 changes, 39 % of the log): floor 0.149 cnt,
  level 0.221 cnt, T_min 69 / 103 h. The paper gives 0.15 cnt and 71–111 h. The difference is
  only the averaging-time grid: the paper's `floor_excluding_steps` uses 11 fixed times
  (1, 1.5, 2, 3, 4, 6, 8, 12, 16, 24, 30 h); this package uses the same 60-point grid as every
  other HDEV. With the paper's 11 times, the same residual gives 0.152 / 0.240 cnt, i.e.
  71 / 111 h.
- *Long-run-variance row* of the paper's Table 1 (66–96 h) is not computed: the paper shows it
  "for comparison" and does not use it for detection.
- *Thermometer error in the PID-214 report:* the log's thermometer is the 7-series XADC. The
  report applies the DS931 SYSMON figure as the methodology asks (M10), labelled as an
  illustration; the XADC's own data-sheet figure is not applied (no traceable value here).
- *M1a on PID-214* has no pre-stress baseline, so the report fits its noise model on the first
  48 h of the stress residual and labels the result exploratory: −19.8 m cnt/h
  (−24.0 to −15.6), agreeing with the primary.

## M1a validation (simulated data)

`validate_m1a.py --runs 100` (seeds 0–99; 48 h baseline, 214 h stress, floor 0.25 cnt, drift
−18.3 m cnt/h, 60 s cadence, K = 4):

| | Primary, HAC | Primary, floor-widened | M1a |
|---|---|---|---|
| 95 % interval coverage | 0.65 | 0.86 | 0.88 |
| Spread of the estimates (m cnt/h) | 3.09 | | 2.94 |
| Mean standard error (m cnt/h) | | 2.92 | 2.66 |

- Model check passes on 95 % of the runs, agreement with the primary on 94 %; M1a's 3 SE time
  has a median of 91 h, the floor rule's 117 h (the paper's simulation: 122 h by the OLS
  detector against the rule's 116 h).
- **Flat-floor extension.** A 48 h baseline resolves averaging times only to ~16 h, so a plain
  fit gives the multi-day states no variance: coverage then falls to 0.43 (mean SE 1.15 vs a
  spread of 3.19 m cnt/h; `--no-extend`). The fit therefore extends the baseline's 1–4 h floor
  flat to the longest Gauss–Markov time constant (10 days), which is the "flicker-like floor"
  assumption of M1a made explicit.
- **What the model check does not see.** It flags 78 % of runs whose stress noise is twice the
  frozen baseline's, but passes 90 % of the runs fitted without the extension: slow noise
  missing from the model is absorbed into the drift, not into the innovations. The extension
  is what guards against that, not the check.
- The acceptance band of the check (slope −0.60 to −0.18, level 0.85–1.95) is the central 95 %
  over seeds 200–399, disjoint from the validation seeds. On those seeds the coverages are
  0.78 (primary floor-widened) and 0.85 (M1a): both intervals run below nominal 95 % for a
  flicker floor that extends to 1000 h.

## Not done yet

- Multi-channel M1a (one shared slow state per board for the CROC groups): single channel only.
- Live HDEV in `dt_monitor/stats.py` (A2): `drift.last_window_drift` and `noise.hdev_profile`
  are the pieces; the GUI does not call them yet.
- PDF output of the report (Markdown and JSON only).
- The platform `EVENT` message (M7) does not exist in fbs yet; `<board>_EVENT.csv` is read when it does.
