"""Tests of analysis/croc_burnin (run by tools/check_fbs.sh).

- the regressor rule refuses the supply current, the supply voltage, the oven air, the
  oscillator offset and unknown names in the primary estimate, in the API and the CLI;
- estimators on synthetic noise with known answers (white noise HDEV, drift cancelling);
- M1a validation on simulated data (flicker matched to the floor plus a known linear drift);
- M8 on a synthetic board clock with a known offset, a u32 wrap and a reset;
- the differential removes a common mode;
- an fbs session folder end to end (loader, flags, RO, reference, clock, report);
- acceptance: the D&T 2027 numbers for PID-214 (data/campaigns/2026-05_rca_pid_212h).
"""
import csv
import math
import sys
from pathlib import Path

import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from croc_burnin import data as D            # noqa: E402
from croc_burnin import differential as DIFF  # noqa: E402
from croc_burnin import drift as DR          # noqa: E402
from croc_burnin import noise as N           # noqa: E402
from croc_burnin import oscillator as OSC    # noqa: E402
from croc_burnin import regress as RG        # noqa: E402
from croc_burnin import report as REP        # noqa: E402
from croc_burnin import simulate as SIM      # noqa: E402
from croc_burnin import statespace as SS     # noqa: E402
from croc_burnin import stress as ST         # noqa: E402

ROOT = Path(__file__).resolve().parents[2]
PID214 = ROOT / "data" / "campaigns" / "2026-05_rca_pid_212h" / "Tentative_1_20260524_203756.csv"


# ------------------------------------------------------------------ the rule
def _series(n=5000, seed=1):
    rng = np.random.default_rng(seed)
    t = np.arange(n, dtype=float)
    T = 110 + rng.normal(0, 1, n)
    V = 0.95 + rng.normal(0, 0.002, n)
    I = 1.2 + 0.01 * (T - 110) + rng.normal(0, 0.001, n)
    y = 400 - 0.9 * (T - 110) + 300 * (V - 0.95) + rng.normal(0, 0.5, n)
    return D.from_arrays(t, y, tj=T, vccint=V, psu_i=I, psu_v=V + 0.05, oven_air=T - 30)


@pytest.mark.parametrize("bad", ["psu_i", "psu_v", "oven_air", "osc_ppm", "whatever"])
def test_rule_refuses_non_primary_regressors(bad):
    s = _series()
    with pytest.raises(RG.RegressorRuleError):
        RG.primary_residual(s, ("tj", "vccint", bad))
    with pytest.raises(RG.RegressorRuleError):
        REP.analyze(s, ("tj", bad), m1a=False)


def test_rule_accepts_primary_and_sensitivity_table_labels_the_rest():
    s = _series()
    f = RG.primary_residual(s, ("tj", "vccint"))
    assert f["coef"]["tj"] == pytest.approx(-0.9, abs=0.02)
    rows = RG.sensitivity_table(s, ("tj", "vccint"))
    assert rows[0]["role"] == "primary" and all(r["role"] == "sensitivity only" for r in rows[1:])
    assert {"psu_i"} <= {k for r in rows for k in r["set"]}


def test_cli_refuses_supply_current(tmp_path, capsys):
    path = tmp_path / "log.csv"
    s = _series(8000)
    with open(path, "w") as f:
        f.write("# test\ntime_sec,oven_temp_c,oven_setpoint_c,oven_output_pct,psu_voltage_v,psu_current_a,dut_temp_c,dut_slack,dut_volt\n")
        for i in range(len(s.t)):
            f.write(f"{s.t[i]},{s.sens['oven_air'][i]},80,10,{s.sens['psu_v'][i]},{s.sens['psu_i'][i]},"
                    f"{s.regs['tj'][i]},{s.y[i]},{s.regs['vccint'][i]}\n")
    assert REP.main(["--csv", str(path), "--regressors", "tj,psu_i", "--no-m1a"]) == 2
    assert "refused" in capsys.readouterr().err


# --------------------------------------------------------------- estimators
def test_white_noise_hdev_and_drift_cancels():
    rng = np.random.default_rng(3)
    y = rng.normal(0, 1.0, 200000)
    taus = np.array([1.0, 10.0, 100.0, 1000.0])
    h = N.ohdev(y, 1.0, taus)
    assert np.allclose(h, 1 / np.sqrt(taus), rtol=0.1)
    h2 = N.ohdev(y + 1e-3 * np.arange(len(y)), 1.0, taus)        # a strong linear drift
    assert np.allclose(h, h2, rtol=1e-6)
    # pooled over two runs equals one long run for white noise
    runs = [np.arange(0, 100000), np.arange(100000, 200000)]
    assert np.allclose(N.ohdev(y, 1.0, taus, runs), h, rtol=0.05)


def test_floor_rule_and_window_estimators_on_white_noise_drift():
    rng = np.random.default_rng(5)
    t = np.arange(0, 100 * 3600, 10.0)
    r = -0.02 * t / 3600 + rng.normal(0, 0.5, len(t))
    p = N.hdev_profile(t, r)
    d = DR.drift_summary(t, r, p["floor"], p["plateau"])
    assert d["beta"] == pytest.approx(-0.02, abs=4 * d["se_hac"])
    assert d["t_min_floor"] == pytest.approx(DR.K_RULE * p["floor"] / abs(d["beta"]))
    assert d["sd_exponent"] < -1.2                      # white noise: slope spread ~ W^-1.5


def test_af_and_thermometer_error():
    T = np.full(1000, 110.0)
    a = ST.delivered_af(T)
    r = a["by_ea"][0.7]
    # D&T 2027 / M10: the +-5 degC SYSMON error at 110 degC and 0.7 eV is about +-32 %
    assert r["AF_hi_pct"] == pytest.approx(31.9, abs=0.5)
    assert r["AF_lo_pct"] == pytest.approx(-24.4, abs=0.5)
    assert r["ripple_pct"] == pytest.approx(0.0, abs=1e-9)


# --------------------------------------------------------------------- M1a
def test_m1a_recovers_simulated_drift_and_agrees_with_primary():
    hits_p = hits_s = agree = white = 0
    B = 12
    for seed in range(B):
        base, st, tr = SIM.burnin(seed=seed)
        r = RG.primary_residual(st)["residual"]
        p = N.hdev_profile(st.t, r)
        assert p["floor"] == pytest.approx(tr["floor"], rel=0.35)
        d = DR.drift_summary(st.t, r, p["floor"], p["plateau"])
        ss = SS.estimate(base, st)
        hits_p += d["lo_floor"] <= tr["beta"] <= d["hi_floor"]
        hits_s += ss.lo <= tr["beta"] <= ss.hi
        agree += SS.agreement(d, ss)["agree"]
        white += ss.white_ok
    assert hits_s >= 0.75 * B and hits_p >= 0.75 * B
    assert agree >= 0.75 * B
    assert white >= 0.75 * B


def test_m1a_noise_model_matches_baseline_hdev():
    base, st, tr = SIM.burnin(seed=21)
    r, prior, q = SS.prior_from_baseline(base.t, base.y, {"tj": base.regs["tj"], "vccint": base.regs["vccint"]})
    # the baseline slope is a prior: flicker over a 48 h baseline biases it, its sd covers that
    assert abs(prior["tj"][0] - tr["k_T"]) < 3 * prior["tj"][1]
    nm = SS.fit_noise(base.t, r)
    rel = np.abs(nm.model_hdev / nm.fit_hdev - 1)
    assert np.median(rel) < 0.15
    with pytest.raises(ValueError):
        SS.fit_noise(base.t, r, K=2)


def test_m1a_flags_noise_worse_than_the_frozen_baseline():
    # the stress noise is twice the baseline's: the innovations are not white
    flagged = 0
    for seed in range(6):
        base, st, _ = SIM.burnin(seed=seed)
        quiet = D.Series(base.name, base.t, 400 + 0.5 * (base.y - 400), base.regs)
        flagged += not SS.estimate(quiet, st).white_ok
    assert flagged >= 4


def test_nnls():
    A = np.array([[1.0, 0.0], [0.0, 1.0], [1.0, 1.0]])
    x = SS.nnls(A, np.array([1.0, -1.0, 0.0]))
    assert (x >= 0).all() and x[1] == 0


# ---------------------------------------------------------------------- M8
def test_oscillator_offset_with_wrap_and_reset():
    rng = np.random.default_rng(9)
    th = 1.7e9 + np.arange(0, 30 * 3600, 1.0)
    ppm = 12.5
    b = (th - th[0]) * 1000 * (1 + ppm * 1e-6) + OSC.WRAP_MS - 5 * 3600e3     # wraps after 5 h
    b += rng.normal(0, 1.0, len(b))                                            # 1 ms USB jitter
    b = np.mod(np.floor(b), OSC.WRAP_MS)
    b[20 * 3600:] = (th[20 * 3600:] - th[20 * 3600]) * 1000 * (1 + ppm * 1e-6)  # a reset at 20 h
    o = OSC.frequency_offset(th, b)
    assert len(o["segments"]) == 2
    assert o["ppm"] == pytest.approx(ppm, abs=max(4 * o["se_ppm"], 0.02))
    tc, pp = OSC.offset_series(th, b)
    assert np.median(pp) == pytest.approx(ppm, abs=0.5)
    # M8: ~0.2 ps per 10 ppm at 48 MHz
    assert OSC.slack_effect_counts(10, 48e6, 1e-12) == pytest.approx(0.208, abs=0.001)


# -------------------------------------------------------------- differential
def test_differential_removes_common_mode():
    rng = np.random.default_rng(4)
    t = np.arange(0, 48 * 3600, 1.0)
    common = 2.0 * np.sin(2 * np.pi * t / (9 * 3600)) + np.cumsum(rng.normal(0, 0.002, len(t)))
    tap = 400 + common - 0.03 * t / 3600 + rng.normal(0, 0.3, len(t))
    m = (t % 600) < 3                                                          # reference: 3 s every 10 min
    ref = (t[m], 300 + common[m] + rng.normal(0, 0.3, m.sum()))
    df = DIFF.differential(t, tap, ref)
    assert df["ref_period_s"] == pytest.approx(600, abs=2)
    ok = df["valid"]
    b, se = DR.hac_slope(t[ok], df["y"][ok])
    assert b == pytest.approx(-0.03, abs=4 * se + 0.002)
    assert np.std(df["y"][ok] - np.mean(df["y"][ok])) < np.std(tap)


# ----------------------------------------------------------------- sessions
def _write_session(folder: Path, hours=30.0, seed=2):
    rng = np.random.default_rng(seed)
    n = int(hours * 3600)
    t0 = 1.78e9
    th = t0 + np.arange(n, dtype=float)
    T = 110 + 0.8 * np.sin(2 * np.pi * np.arange(n) / 7200) + rng.normal(0, 0.1, n)
    V = 0.95 + rng.normal(0, 0.0005, n)
    y = 350 - 0.9 * (T - 110) + 300 * (V - 0.95) - 0.02 * np.arange(n) / 3600 + rng.normal(0, 0.4, n)
    ref = 300 - 0.9 * (T - 110) + rng.normal(0, 0.4, n)
    flags = np.zeros(n, int)
    flags[5000:5010] = 1 << 2                                              # STUCK
    meas = (np.arange(n) % 60) < 3
    flags[meas] |= 1 << 4
    phase = np.where(np.arange(n) < 6 * 3600, "baseline", "stress")
    cols = ["t_host_s", "time", "phase", "oven_temp_c", "oven_setpoint_c", "A_die_temp_c", "A_sysmon_vccint_v",
            "A_vccint_v", "A_iout_a", "A_slack_mean", "A_window_id", "A_aging_flags", "A_ref_slack_mean", "A_ro0_hz"]
    with open(folder / "summary.csv", "w", newline="") as f:
        f.write("# session test\n")
        w = csv.writer(f)
        w.writerow(cols)
        for i in range(n):
            w.writerow([f"{th[i]:.3f}", "", phase[i], f"{T[i] - 30:.2f}", "80", f"{T[i]:.3f}", f"{V[i]:.4f}",
                        f"{V[i] + 0.03:.4f}", f"{1.2 + 0.01 * (T[i] - 110):.4f}", f"{y[i]:.4f}", i, flags[i],
                        f"{ref[i]:.4f}" if meas[i] else "", f"{5e8 * (1 - 0.001 * (T[i] - 110)):.1f}" if meas[i] else ""])
    with open(folder / "A_AGING_WINDOW.csv", "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["t_host_s", "src", "seq", "t_board_ms", "window_id", "sweeps", "last"])
        for i in range(n):
            w.writerow([f"{th[i] + 0.002:.6f}", "FPGA_APP", i, int(i * 1000 * (1 + 3e-6)) + 1000, i, 9000, int(round(y[i]))])


def test_session_end_to_end(tmp_path):
    _write_session(tmp_path)
    s = D.load_session(tmp_path, "A", phase="stress")
    assert set(s.regs) == {"tj", "vccint", "ro"}
    assert {"psu_v", "psu_i", "oven_air"} <= set(s.sens)
    assert s.ref is not None and s.clock is not None
    base = D.load_session(tmp_path, "A", phase="baseline")
    res = REP.analyze(s, target_c=110, target_v=0.95, baseline=base)
    assert res["qualification"]["dropped"]["flags"] == 0          # the STUCK windows are in the baseline
    assert res["regressors"] == ["tj", "vccint", "ro"]
    assert res["drift"]["beta"] == pytest.approx(-0.02, abs=0.006)
    assert res["oscillator"]["ppm"] == pytest.approx(3.0, abs=0.1)
    assert res["differential"]["min_valid_tau_s"] == pytest.approx(58, abs=3)
    assert res["m1a"]["source"] == "pre-stress baseline"
    md = REP.render(res)
    for item in ("1. Die T and V trajectory", "2. ⟨AF⟩", "3. Allan/Hadamard", "4. Drift", "5. Detection time",
                 "Sensitivity table", "M8", "M1a", "Differential"):
        assert item in md
    sl = D.load_session(tmp_path, "A", slack="last", phase="stress")
    assert np.allclose(sl.y, np.rint(s.y), atol=1.0)
    b2 = D.load_session(tmp_path, "A", phase="baseline")
    from croc_burnin import segments as SEG
    assert SEG.qualify(b2).dropped["flags"] == 10


# --------------------------------------------------------------- acceptance
@pytest.mark.skipif(not PID214.exists(), reason="PID-214 log not in the repository")
def test_reproduces_dt2027_pid214():
    """D&T 2027 (publications/papers/dt_sbcci2026, generated/values.tex): floor 0.250 cnt,
    6-30 h level 0.32 cnt, drift -18.3 m cnt/h (95 % -22.1 to -14.4), interval widened 1.4x,
    T_min 116 / 149 h by the Hadamard rule, W* 91 h, 19.5 h white, 138 h with the Allan floor,
    34 h windows -76 to +44 with 30 % of the wrong sign; <AF> 78.1; T 125.05 / 1.83 degC;
    sensitivity sets TVP -5.9, TVI -14.6, TVO -14.0, TVOP -5.1."""
    s = D.load_app_csv(PID214, "PID-214")
    res = REP.analyze(s, target_c=125.0, target_v=1.4, m1a=False)
    tr, nz, d = res["trajectory"], res["noise"], res["drift"]
    assert round(tr["T_mean"], 2) == 125.05 and round(tr["T_sd"], 2) == 1.83 and round(tr["T_err"], 2) == 0.05
    assert round(res["af"]["by_ea"][0.7]["AF_mean"], 1) == 78.1
    assert round(nz["floor"], 3) == 0.250 and round(nz["plateau"], 2) == 0.32
    assert round(1000 * d["beta"], 1) == -18.3
    assert round(1000 * d["lo"], 1) == -22.1 and round(1000 * d["hi"], 1) == -14.4
    assert round(d["widen"], 1) == 1.4
    assert round(d["t_min_floor"]) == 116 and round(d["t_min_plateau"]) == 149
    assert round(d["w_star"]) == 91 and round(d["t_min_white"], 1) == 19.5
    assert round(d["t_min_adev"]) == 138
    assert round(d["powerlaw"]["n"], 2) == 0.35
    w34 = d["windows"][34.0]
    assert round(1000 * w34["min"]) == -76 and round(1000 * w34["max"]) == 44 and round(100 * w34["frac_pos"]) == 30
    sens = {tuple(r["set"][2:]): round(1000 * r["beta"], 1) for r in res["sensitivity"]}
    assert sens[("psu_v",)] == -5.9 and sens[("psu_i",)] == -14.6 and sens[("oven_air",)] == -14.0
    assert sens[("psu_v", "oven_air")] == -5.1
    # documented difference: masked variant on the 60-point tau grid gives 69 / 103 h, the paper's
    # 11-point grid 71 / 111 h (README)
    assert 60 < res["masked"]["t_min_floor"] < 80
    assert res["verdict"]["primary_3sigma"]
