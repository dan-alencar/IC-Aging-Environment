#!/usr/bin/env python3
"""Burn-in analysis report: the D&T 2027 reporting checklist (Table 2) and the
pre-registered analyses of the methodology (fbs docs/methodology, M1a, M8, M10).

    # a D&T 2027 log (App_Nexys CSV): reproduces the paper's PID-214 numbers
    python3 analysis/croc_burnin/report.py --csv data/campaigns/2026-05_rca_pid_212h/Tentative_1_20260524_203756.csv \
        --name PID-214 --target-c 125 --target-v 1.4 --out report.md

    # an fbs session (App_DT_Monitor, ic_aging.burnin), with a pre-stress baseline for M1a
    python3 analysis/croc_burnin/report.py --session <folder> --board A --channel chain0 \
        --stress-phase stress --baseline-phase baseline --target-c 110 --out report.md

Primary analysis (decides detection; the D&T 2027 method unchanged):
  qualification (soak hour, flags, stress changes) -> OLS on {Tj, VCCINT, RO} only ->
  overlapping Hadamard of Tj and of the residual, floor = median 1-4 h -> HAC drift with the
  floor-widened interval -> T_min by the floor rule, the window-slope spread and Eq. 5.
Sensitivity table: supply V and I, oven air, oscillator offset; never in the primary.
Secondary (M1a): state-space estimator, its model check and the agreement criterion.
Needs numpy only.
"""
from __future__ import annotations

import argparse
import json
import math
import sys
from pathlib import Path
from typing import Optional, Sequence

import numpy as np

if __package__ in (None, ""):                       # run as a script
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    __package__ = "croc_burnin"

from croc_burnin import data as D                    # noqa: E402
from croc_burnin import differential as DIFF         # noqa: E402
from croc_burnin import drift as DR                  # noqa: E402
from croc_burnin import noise as N                   # noqa: E402
from croc_burnin import oscillator as OSC            # noqa: E402
from croc_burnin import regress as RG                # noqa: E402
from croc_burnin import segments as SEG              # noqa: E402
from croc_burnin import statespace as SS             # noqa: E402
from croc_burnin import stress as ST                 # noqa: E402

REPORT_TAUS_S = (10, 60, 600, 3600, 2 * 3600, 4 * 3600, 8 * 3600, 16 * 3600, 30 * 3600)
MASK_AFTER_SETPOINT_H = 3.0                          # D&T 2027 "steps masked" variant


def _nearest(taus, dev, tau):
    taus = np.asarray(taus)
    i = int(np.argmin(np.abs(taus - tau)))
    return float(dev[i]) if abs(taus[i] - tau) <= 0.2 * tau else float("nan")


def analyze(s: D.Series, regressors: Optional[Sequence[str]] = None, target_c: Optional[float] = None,
            target_v: Optional[float] = None, baseline: Optional[D.Series] = None,
            thermometer_err_c=ST.sysmon_err_ds931, clock_hz: Optional[float] = None,
            step_s: Optional[float] = None, mask_spans=(), m1a: bool = True) -> dict:
    """Every number of the report, as a dict (also written as JSON)."""
    regressors = tuple(regressors) if regressors else RG.default_primary(s)
    RG.check_primary(regressors)                     # the rule, before anything is computed
    res = dict(name=s.name, meta=s.meta, regressors=list(regressors))
    # items 1-2: delivered stress over the whole run
    res["trajectory"] = ST.trajectory(s.t, s.regs["tj"], s.regs["vccint"], target_c, target_v)
    res["af"] = ST.delivered_af(s.regs["tj"], thermometer_err_c=thermometer_err_c, duration_h=s.duration_h)
    res["af"]["thermometer_err_source"] = (
        "DS931 rev. 1.9 SYSMON, internal reference" if thermometer_err_c is ST.sysmon_err_ds931 else
        "none" if thermometer_err_c is None else "given by the caller")
    if thermometer_err_c is ST.sysmon_err_ds931 and "XADC" in str(s.meta.get("thermometer", "")):
        res["af"]["thermometer_err_source"] += " (applied to a 7-series XADC log for illustration; its own figure is not applied)"
    # qualification and the primary correction
    q = SEG.qualify(s, mask_spans=mask_spans)
    ss = s.subset(q.keep)
    res["qualification"] = dict(dropped=q.dropped, kept=int(q.keep.sum()), runs=len(q.runs),
                                kept_h=ss.duration_h)
    fit = RG.primary_residual(ss, regressors)
    r = fit["residual"]
    res["fit"] = {k: v for k, v in fit.items() if k != "residual"}
    # item 3: noise
    pr = N.hdev_profile(ss.t, r, q.runs)
    pT = N.hdev_profile(ss.t, ss.regs["tj"], q.runs)
    res["noise"] = dict(floor=pr["floor"], plateau=pr["plateau"], floor_adev=pr["floor_adev"],
                        floor_T=pT["floor"], dt=pr["dt"],
                        table=[dict(tau_s=tau, hdev_res=_nearest(pr["taus"], pr["hdev"], tau),
                                    adev_res=_nearest(pr["taus"], pr["adev"], tau),
                                    hdev_T=_nearest(pT["taus"], pT["hdev"], tau),
                                    windows=int(ss.duration_h * 3600 // tau)) for tau in REPORT_TAUS_S
                               if tau < ss.duration_h * 3600 / 3],
                        curve=dict(taus=pr["taus"].tolist(), hdev_res=pr["hdev"].tolist(), hdev_T=pT["hdev"].tolist()))
    # items 4-5: drift and detection
    d = DR.drift_summary(ss.t, r, pr["floor"], pr["plateau"], q.runs)
    d["t_min_adev"] = DR.t_min_floor(pr["floor_adev"], d["beta"])
    res["drift"] = d
    res["sensitivity"] = RG.sensitivity_table(ss, regressors, runs=q.runs)
    res["bad_controls"] = {k: RG.drift_at_fixed_tv(ss, k) for k in ss.sens if "tj" in ss.regs and "vccint" in ss.regs}
    # masked variant around oven-setpoint changes
    if any(e.kind == "setpoint" for e in s.events):
        qm = SEG.qualify(s, mask_after_setpoint_h=MASK_AFTER_SETPOINT_H, mask_spans=mask_spans)
        keep_in = qm.keep[q.keep]
        pm = N.hdev_profile(ss.t[keep_in], r[keep_in], qm.runs)
        res["masked"] = dict(after_h=MASK_AFTER_SETPOINT_H, frac_masked=float(1 - qm.keep.sum() / q.keep.sum()),
                             segments=len(qm.runs), floor=pm["floor"], plateau=pm["plateau"],
                             t_min_floor=DR.t_min_floor(pm["floor"], d["beta"]),
                             t_min_plateau=DR.t_min_floor(pm["plateau"], d["beta"]),
                             n_setpoint_events=sum(e.kind == "setpoint" for e in s.events))
    # differential
    if s.ref is not None:
        df = DIFF.differential(ss.t, ss.y, s.ref, s.null)
        m = df["valid"]
        if m.sum() > 100:
            sd = ss.subset(m)
            sd.y = df["y"][m]
            fd = RG.primary_residual(sd, regressors)["residual"]
            runs_d = D.contiguous_runs(sd.t)
            pdif = N.hdev_profile(sd.t, fd, runs_d)
            hd = DIFF.restrict_taus(pdif["taus"], pdif["hdev"], df["min_valid_tau_s"])
            fl = N.band_median(pdif["taus"], hd, *N.FLOOR_BAND_H)
            dd = DR.drift_summary(sd.t, fd, fl, N.band_median(pdif["taus"], hd, *N.PLATEAU_BAND_H), runs_d)
            res["differential"] = dict(min_valid_tau_s=df["min_valid_tau_s"], ref_period_s=df["ref_period_s"],
                                       floor=fl, beta=dd["beta"], lo_floor=dd["lo_floor"], hi_floor=dd["hi_floor"],
                                       t_min_floor=dd["t_min_floor"], with_null=s.null is not None)
    # M8
    if s.clock is not None:
        o = OSC.frequency_offset(*s.clock)
        if clock_hz and step_s and math.isfinite(o["ppm"]):
            o["slack_effect_counts"] = OSC.slack_effect_counts(o["ppm"], clock_hz, step_s)
        res["oscillator"] = o
    # M1a
    if m1a:
        if baseline is not None:
            qb = SEG.qualify(baseline, mask_spans=mask_spans)
            bs = baseline.subset(qb.keep)
            sr = SS.estimate(bs, ss, regressors, base_runs=qb.runs, stress_runs=q.runs)
            src = "pre-stress baseline"
        else:
            # no baseline: the noise model is fitted on the first 48 h of the stress data's own
            # residual. That breaks the "stress data never tunes it" rule, so it is exploratory.
            first = ss.t < ss.t[0] + min(48 * 3600.0, 0.25 * (ss.t[-1] - ss.t[0]))
            sr = SS.estimate(ss.subset(first), ss, regressors, stress_runs=q.runs)
            src = "first 48 h of the stress data (no baseline: exploratory, M1a rule not met)"
        res["m1a"] = dict(source=src, beta=sr.beta, lo=sr.lo, hi=sr.hi, se=sr.se, t_detect_h=sr.t_detect_h,
                          white_ok=sr.white_ok, innov_slope=sr.innov_slope, innov_level=sr.innov_level,
                          gm_taus_s=sr.noise.taus_gm_s.tolist(), gm_sd=np.sqrt(sr.noise.var_gm).tolist(),
                          white_sd=math.sqrt(sr.noise.var_white), floor_baseline=sr.noise.floor_baseline,
                          agreement=SS.agreement(d, sr))
    # events and the detection verdict (methodology §6)
    kinds = {}
    for e in s.events:
        kinds[e.kind] = kinds.get(e.kind, 0) + 1
    res["events"] = dict(counts=kinds, first=[(e.t / 3600.0, e.kind, e.text) for e in s.events[:10]])
    cond1 = bool(d["resolved_3sigma"])
    cond2 = None if "differential" not in res else bool(np.sign(res["differential"]["beta"]) == np.sign(d["beta"]))
    res["verdict"] = dict(primary_3sigma=cond1, differential_same_sign=cond2, control_board=None, replicates=None,
                          scope="within-device (one board; no control board, M2/M3)")
    return res


# ------------------------------------------------------------------ Markdown
def _f(x, nd=2):
    return "n/a" if x is None or (isinstance(x, float) and not math.isfinite(x)) else f"{x:.{nd}f}"


def _m(x, nd=1):
    """counts/h -> m counts/h"""
    return _f(None if x is None else 1000.0 * x, nd)


def _tau(s):
    return f"{s / 3600:.3g} h" if s >= 3600 else (f"{s / 60:.3g} min" if s >= 60 else f"{s:.3g} s")


def render(res: dict) -> str:
    tr, af, nz, d = res["trajectory"], res["af"], res["noise"], res["drift"]
    L = [f"# Burn-in report: {res['name']}", ""]
    meta = res["meta"]
    L += [f"- Source: `{meta.get('source', '')}` ({meta.get('format', '')})",
          f"- Thermometer: {meta.get('thermometer', 'n/a')}",
          f"- Duration {tr['duration_h']:.1f} h, {tr['n']} samples; analysed {res['qualification']['kept_h']:.1f} h "
          f"after qualification (dropped: {res['qualification']['dropped']}; {res['qualification']['runs']} contiguous runs)",
          f"- Primary regressors: {', '.join(RG.LABELS.get(k, k) for k in res['regressors'])} "
          f"(R² {100 * res['fit']['r2']:.1f} %, fitted on the {res['fit']['fit_stretch']}; "
          + ", ".join(f"{k} {v:.4g}" for k, v in res["fit"]["coef"].items()) + ")",
          "- Rule: the primary estimate refuses any other regressor; supply, air and oscillator channels appear only in the sensitivity table.",
          ""]
    L += ["## Reporting checklist (D&T 2027, Table 2)", "", "| Item | Value |", "|---|---|"]
    t1 = (f"T: mean {tr['T_mean']:.2f} °C, sd {tr['T_sd']:.2f} °C" +
          (f", error vs. target {tr['T_err']:+.2f} °C ({tr['T_target']:g} °C)" if "T_err" in tr else "") +
          f"; V: mean {tr['V_mean']:.4f} V, sd {tr['V_sd_mV']:.1f} mV" +
          (f", error {tr['V_err_mV']:+.1f} mV" if "V_err_mV" in tr else ""))
    a7 = af["by_ea"][ST.EA_REF]
    eas = sorted(af["by_ea"])
    t2 = (f"⟨AF⟩ {a7['AF_mean']:.1f} at {ST.EA_REF} eV (AF(⟨T⟩) {a7['AF_of_Tmean']:.1f}, ripple +{a7['ripple_pct']:.2f} %); "
          f"{af['by_ea'][eas[0]]['AF_mean']:.1f}–{af['by_ea'][eas[-1]]['AF_mean']:.1f} over {eas[0]}–{eas[-1]} eV; "
          f"T_use {af['tuse_c']:g} °C")
    if "AF_lo" in a7:
        t2 += (f"; thermometer error ±{af['thermometer_err_c'][0]:g}–{af['thermometer_err_c'][1]:g} °C gives "
               f"{a7['AF_lo']:.1f}–{a7['AF_hi']:.1f} ({a7['AF_lo_pct']:+.0f} / {a7['AF_hi_pct']:+.0f} %) at {ST.EA_REF} eV "
               f"[{af['thermometer_err_source']}]")
    t3 = (f"Residual floor (median HDEV 1–4 h) {nz['floor']:.3f} cnt; 6–30 h level {_f(nz['plateau'], 3)} cnt; "
          f"die T floor {nz['floor_T']:.3f} °C")
    t4 = (f"{_m(d['beta'])} m cnt/h with {{{', '.join(res['regressors'])}}}; 95 % HAC interval {_m(d['lo'])} to {_m(d['hi'])}; "
          f"floor-widened ({_f(d['widen'], 2)}×) {_m(d['lo_floor'])} to {_m(d['hi_floor'])}")
    t5 = (f"{_f(d['t_min_white'], 1)} h (white, Eq. 5) vs. {_f(min(d['t_min_floor'], d['w_star']) if math.isfinite(d['w_star']) else d['t_min_floor'], 0)}–"
          f"{_f(max(d['t_min_plateau'], d['w_star']) if math.isfinite(d['w_star']) else d['t_min_plateau'], 0)} h (floor-aware)")
    for i, (k, v) in enumerate((("1. Die T and V trajectory", t1), ("2. ⟨AF⟩ with Ea range", t2),
                                ("3. Allan/Hadamard of T and residual", t3), ("4. Drift with its regressor set", t4),
                                ("5. Detection time, with method", t5))):
        L.append(f"| {k} | {v} |")
    L += ["", "## Noise (overlapping estimators)", "",
          "| τ | HDEV residual (cnt) | ADEV residual (cnt) | HDEV die T (°C) | windows |", "|---|---|---|---|---|"]
    for row in nz["table"]:
        L.append(f"| {_tau(row['tau_s'])} | {_f(row['hdev_res'], 3)} | {_f(row['adev_res'], 3)} | {_f(row['hdev_T'], 3)} | {row['windows']} |")
    L += ["", "## Detection time (3σ)", "", "| Method | Noise model | h |", "|---|---|---|",
          f"| Eq. 5, fast residual | white, σ {d['sigma_fast']:.3f} cnt, τ_int {d['tau_int_s']:.0f} s | {_f(d['t_min_white'], 1)} |",
          f"| Window-slope spread W* | drift law t^{d['powerlaw']['n']:.2f} removed | {_f(d['w_star'], 0)} |",
          f"| Hadamard level, rule 2·3√2·floor/|β| | 1–4 h / 6–30 h | {_f(d['t_min_floor'], 0)} / {_f(d['t_min_plateau'], 0)} |",
          f"| Allan level (same rule) | 1–4 h | {_f(d['t_min_adev'], 0)} |"]
    if "masked" in res:
        mk = res["masked"]
        L.append(f"| Hadamard, {mk['after_h']:g} h after each of {mk['n_setpoint_events']} setpoint changes masked "
                 f"({100 * mk['frac_masked']:.0f} %, {mk['segments']} segments) | floor {mk['floor']:.3f} / level {_f(mk['plateau'], 3)} | "
                 f"{_f(mk['t_min_floor'], 0)} / {_f(mk['t_min_plateau'], 0)} |")
    L += ["", f"Drift over the run {_f(d['drift_total'], 2)} cnt; power law n = {d['powerlaw']['n']:.2f} on 2 h blocks "
          f"(ΔBIC {d['powerlaw']['dbic']:.1f}; reported, not used for detection). "
          f"Window-slope spread exponent {_f(d['sd_exponent'], 2)} (−1.5 white, −1 floor)."]
    if d["windows"]:
        L += ["", "| Window (h) | n | min | max | wrong sign | noise-only sd (m cnt/h) |", "|---|---|---|---|---|---|"]
        for W, w in sorted(d["windows"].items()):
            frac = w["frac_pos"] if d["beta"] < 0 else 1 - w["frac_pos"]
            L.append(f"| {W:g} | {w['n']} | {_m(w['min'], 0)} | {_m(w['max'], 0)} | {100 * frac:.0f} % | {_m(w['sd_noise'], 1)} |")
    L += ["", "## Sensitivity table (never in the primary estimate)", "", "| Regressors | Role | β (m cnt/h) | 95 % HAC |", "|---|---|---|---|"]
    for row in res["sensitivity"]:
        L.append(f"| {', '.join(row['set'])} | {row['role']} | {_m(row['beta'])} | {_m(row['lo'])} to {_m(row['hi'])} |")
    if res["bad_controls"]:
        L += ["", "Candidate regressors at fixed die T and V (a drift here makes the channel a bad control):", ""]
        for k, v in res["bad_controls"].items():
            L.append(f"- {RG.LABELS.get(k, k)}: {v['per_h']:.3g} per h at fixed T, V ({v['per_degC']:.3g} per °C)")
    if "differential" in res:
        df = res["differential"]
        L += ["", "## Differential (tap − reference" + (" − null" if df["with_null"] else "") + ")", "",
              f"Valid above τ = {_tau(df['min_valid_tau_s'])} (reference measured every {_tau(df['ref_period_s'])}). "
              f"Floor {_f(df['floor'], 3)} cnt; drift {_m(df['beta'])} m cnt/h (floor-widened {_m(df['lo_floor'])} to {_m(df['hi_floor'])}); "
              f"T_min {_f(df['t_min_floor'], 0)} h."]
    if "oscillator" in res:
        o = res["oscillator"]
        L += ["", "## Board oscillator (M8, software only)", "",
              f"Frequency offset {_f(o['ppm'], 3)} ± {_f(o['se_ppm'], 3)} ppm (board time vs. host time, "
              f"{len(o['segments'])} segment(s)). Sensitivity-table candidate only."]
        if "slack_effect_counts" in o:
            L.append(f"Edge displacement at that offset: {o['slack_effect_counts']:.4f} cnt.")
    if "m1a" in res:
        m = res["m1a"]
        ag = m["agreement"]
        L += ["", "## Secondary: state-space estimator (M1a)", "",
              f"- Noise model from the {m['source']}: white {m['white_sd']:.3f} cnt per block, Gauss–Markov "
              + ", ".join(f"{_tau(tc)}: {sd:.3f}" for tc, sd in zip(m["gm_taus_s"], m["gm_sd"])) + " cnt",
              f"- Drift {_m(m['beta'])} m cnt/h, 95 % {_m(m['lo'])} to {_m(m['hi'])}; exceeds 3 SE from {_f(m['t_detect_h'], 0)} h on",
              f"- Model check (innovations' HDEV): slope {m['innov_slope']:.2f}, level {m['innov_level']:.2f} → "
              + ("white, passes" if m["white_ok"] else "NOT white: model misspecified; compare its HDEV with the stress data's"),
              f"- Agreement with the primary: same sign {ag['same_sign']}, secondary inside primary {ag['secondary_in_primary']}, "
              f"primary inside secondary {ag['primary_in_secondary']} → **{'agree' if ag['agree'] else 'disagree'}** (the primary decides)"]
    v = res["verdict"]
    L += ["", "## Detection verdict (methodology §6)", "",
          f"1. Primary drift above 3× its floor-aware standard error: **{v['primary_3sigma']}** (z = {_f(d['z_floor'], 1)})",
          f"2. Differential with the same sign: {'n/a (no reference channel)' if v['differential_same_sign'] is None else v['differential_same_sign']}",
          "3. Control board (M2): not available; the instrument drift is not measured separately",
          "4. Replicates (M3): one board",
          f"Scope: {v['scope']}."]
    ev = res["events"]
    if ev["counts"]:
        L += ["", "## Events", "", ", ".join(f"{k}: {n}" for k, n in ev["counts"].items()) + "."]
    return "\n".join(L) + "\n"


def _jsonable(o):
    if isinstance(o, dict):
        return {str(k): _jsonable(v) for k, v in o.items()}
    if isinstance(o, (list, tuple)):
        return [_jsonable(v) for v in o]
    if isinstance(o, (np.floating, np.integer)):
        return o.item()
    if isinstance(o, np.ndarray):
        return o.tolist()
    if isinstance(o, np.bool_):
        return bool(o)
    return o


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    src = ap.add_mutually_exclusive_group(required=True)
    src.add_argument("--csv", help="an App_Nexys-format CSV")
    src.add_argument("--session", help="an fbs session folder")
    ap.add_argument("--board", default="A")
    ap.add_argument("--channel", default="chain0")
    ap.add_argument("--slack", choices=("mean", "last"), default="mean")
    ap.add_argument("--stress-phase", default="", help="session rows whose phase starts with this (default all)")
    ap.add_argument("--baseline-phase", default=None, help="session rows of the pre-stress baseline (M1a)")
    ap.add_argument("--regressors", default=None, help="comma list from tj,vccint,ro (default: all the log has)")
    ap.add_argument("--target-c", type=float)
    ap.add_argument("--target-v", type=float)
    ap.add_argument("--thermometer-err", default="sysmon",
                    help="'sysmon' (DS931 rev. 1.9), 'none', or a number in degC")
    ap.add_argument("--clock-hz", type=float, help="sensor clock, for the M8 edge displacement")
    ap.add_argument("--step-ps", type=float, help="phase step, for the M8 edge displacement")
    ap.add_argument("--name")
    ap.add_argument("--no-m1a", action="store_true")
    ap.add_argument("--out", help="Markdown file (default: stdout)")
    ap.add_argument("--json", help="also write every number to this JSON file")
    a = ap.parse_args(argv)
    if a.csv:
        s = D.load_app_csv(a.csv, a.name)
        base = None
    else:
        s = D.load_session(a.session, a.board, a.channel, a.slack, a.stress_phase)
        base = D.load_session(a.session, a.board, a.channel, a.slack, a.baseline_phase) if a.baseline_phase else None
        if a.name:
            s.name = a.name
    te = {"sysmon": ST.sysmon_err_ds931, "none": None}.get(a.thermometer_err)
    if te is None and a.thermometer_err not in ("none",):
        te = float(a.thermometer_err)
    regs = a.regressors.split(",") if a.regressors else None
    try:
        res = analyze(s, regs, a.target_c, a.target_v, base, te, a.clock_hz,
                      a.step_ps * 1e-12 if a.step_ps else None, m1a=not a.no_m1a)
    except RG.RegressorRuleError as e:
        print(f"refused: {e}", file=sys.stderr)
        return 2
    md = render(res)
    if a.out:
        Path(a.out).write_text(md, encoding="utf-8")
    else:
        sys.stdout.write(md)
    if a.json:
        Path(a.json).write_text(json.dumps(_jsonable(res), indent=1), encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
