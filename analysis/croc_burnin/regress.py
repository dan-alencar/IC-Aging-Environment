"""The correction and the regressor rule (methodology M8/M10; CROC_BURNIN_DESIGN.md A3).

Primary estimate: least squares of the channel on die temperature and VCCINT from the
on-die monitor (XADC/SYSMON) and the local ring oscillator. Nothing else. The supply
current and voltage and the oven air follow the device or drift at fixed die reading, so
they remove part of the drift along with the PVT term ("bad controls", D&T 2027); the
board-oscillator offset (M8) is a candidate that has not been shown safe. Those channels
appear only in the sensitivity table. `primary_residual` refuses any of them, and anything
unknown, with RegressorRuleError: the rule is in code, not in the operator's discipline.
"""
from __future__ import annotations

from typing import Dict, Iterable, Optional, Sequence

import numpy as np

from .drift import hac_slope, ols

PRIMARY_REGRESSORS = ("tj", "vccint", "ro")
SENSITIVITY_ONLY = ("psu_v", "psu_i", "oven_air", "osc_ppm")
DEFAULT_PRIMARY = ("tj", "vccint")
LABELS = {"tj": "die T (on-die monitor)", "vccint": "VCCINT (on-die monitor)", "ro": "local RO",
          "psu_v": "supply voltage", "psu_i": "supply current", "oven_air": "oven air",
          "osc_ppm": "board-oscillator offset (M8)"}


class RegressorRuleError(ValueError):
    """A regressor outside {Tj, VCCINT, RO} was asked for in the primary estimate."""


def check_primary(names: Iterable[str]) -> tuple:
    names = tuple(names)
    bad = [n for n in names if n not in PRIMARY_REGRESSORS]
    if bad:
        kind = ["sensitivity-only" if n in SENSITIVITY_ONLY else "unknown" for n in bad]
        raise RegressorRuleError(
            "primary estimate accepts only " + ", ".join(PRIMARY_REGRESSORS) + "; refused: " +
            ", ".join(f"{n} ({k})" for n, k in zip(bad, kind)) + ". Use sensitivity_table() for these.")
    if not names:
        raise RegressorRuleError("primary estimate needs at least one regressor")
    return names


def design(cols: Sequence[np.ndarray], centers: Optional[Sequence[float]] = None) -> np.ndarray:
    centers = centers if centers is not None else [float(np.mean(c)) for c in cols]
    return np.column_stack([np.ones(len(cols[0]))] + [np.asarray(c, float) - c0 for c, c0 in zip(cols, centers)])


def fit(y, cols: Dict[str, np.ndarray], fit_mask: Optional[np.ndarray] = None) -> dict:
    """OLS of y on the centred columns. The coefficients come from `fit_mask` (a calibration
    stretch: the baseline, say) and are applied to every sample. Returns the coefficients,
    the residual, R^2 over the fit stretch and which stretch was used."""
    y = np.asarray(y, float)
    names = list(cols)
    arrs = [np.asarray(cols[k], float) for k in names]
    m = np.ones(len(y), bool) if fit_mask is None else np.asarray(fit_mask, bool)
    centers = [float(np.mean(a[m])) for a in arrs]
    b, _ = ols(design([a[m] for a in arrs], centers), y[m])
    r = y - design(arrs, centers) @ b
    r2 = 1.0 - float(np.var(r[m]) / np.var(y[m]))
    return dict(names=names, coef=dict(zip(names, map(float, b[1:]))), intercept=float(b[0]),
                centers=dict(zip(names, centers)), residual=r, r2=r2,
                fit_stretch="whole qualified run" if fit_mask is None else f"{int(m.sum())} samples (calibration stretch)")


def primary_residual(series, regressors: Sequence[str] = DEFAULT_PRIMARY, fit_mask=None) -> dict:
    """The primary correction. Raises RegressorRuleError for any regressor outside the rule,
    and KeyError when the series lacks one that was asked for."""
    names = check_primary(regressors)
    missing = [n for n in names if n not in series.regs]
    if missing:
        raise KeyError(f"{series.name}: no column for {missing} (has {sorted(series.regs)})")
    return fit(series.y, {n: series.regs[n] for n in names}, fit_mask)


def default_primary(series) -> tuple:
    """All of the allowed regressors the series has."""
    return tuple(n for n in PRIMARY_REGRESSORS if n in series.regs)


def sensitivity_table(series, base: Sequence[str] = DEFAULT_PRIMARY, extras: Optional[Sequence[Sequence[str]]] = None,
                      runs=None) -> list:
    """Drift (HAC slope, 95 % interval) with the primary set and with each extra set added.
    Rows other than the first are labelled sensitivity-only; they never enter detection."""
    base = check_primary(base)
    if extras is None:
        avail = [k for k in SENSITIVITY_ONLY if k in series.sens]
        extras = [[k] for k in avail]
        if "psu_v" in avail and "oven_air" in avail:
            extras.append(["psu_v", "oven_air"])            # D&T 2027 Fig. 3b set "TVOP"
        if len(avail) > 2:
            extras.append(avail)
    rows = []
    for ex in [[]] + [list(e) for e in extras]:
        cols = {n: series.regs[n] for n in base}
        for k in ex:
            if k not in series.sens:
                break
            cols[k] = series.sens[k]
        else:
            r = fit(series.y, cols)["residual"]
            b, se = hac_slope(series.t, r, runs=runs)
            rows.append(dict(set=list(base) + list(ex), role="primary" if not ex else "sensitivity only",
                             beta=b, lo=b - 1.96 * se, hi=b + 1.96 * se))
    return rows


def drift_at_fixed_tv(series, channel: str, block_s: float = 3600.0) -> dict:
    """Does a candidate regressor itself drift at fixed die T and V? Hourly means of the
    channel on [T, V, t] (timescales.regressor_sets 'drift_at_fixed_TV'). A drift here is
    what makes the channel a bad control."""
    from .drift import block_means
    y = series.sens[channel]
    tb, cb = block_means(series.t, y, block_s)
    Tb = block_means(series.t, series.regs["tj"], block_s)[1]
    Vb = block_means(series.t, series.regs["vccint"], block_s)[1]
    th = tb / 3600.0
    X = np.column_stack([np.ones_like(th), Tb - Tb.mean(), Vb - Vb.mean(), th - th.mean()])
    b, _ = ols(X, cb)
    return dict(per_h=float(b[3]), per_degC=float(b[1]))
