"""Allan-family deviations and the hour-scale floor (D&T 2027 primer, Eq. 4).

The estimators are the overlapping ones of publications/papers/dt_sbcci2026/analysis/
timescales.py (oadev, ohdev, tau_grid, band_median), unchanged for a gap-free series, so the
paper's floors are reproduced. A series with gaps or masked stretches is split into
contiguous runs and the squared differences are pooled over the runs, as the paper's
`floor_excluding_steps` does; no difference ever spans a gap.

Hadamard variance (normalised to equal the Allan variance for white noise):
    sigma_H^2(tau) = 1/6 < (ybar_{k+2} - 2 ybar_{k+1} + ybar_k)^2 >
A linear drift cancels in it, so it shows the noise alone. The floor is the median HDEV over
averaging times of 1-4 h (FLOOR_BAND_H); the 6-30 h "plateau" is the paper's second level.
"""
from __future__ import annotations

import math
from typing import Iterable, List, Optional, Sequence, Tuple

import numpy as np

FLOOR_BAND_H = (1.0, 4.0)        # D&T 2027: median HDEV over 1-4 h
PLATEAU_BAND_H = (6.0, 30.0)     # D&T 2027: the hour-to-day level of PID-214


def tau_grid(dt: float, T_s: float, n: int = 60) -> np.ndarray:
    """60 log-spaced averaging times from dt to a third of the run, on multiples of dt
    (timescales.tau_grid)."""
    g = np.unique(np.round(np.logspace(math.log10(dt), math.log10(T_s / 3.0), n) / dt) * dt)
    return g[g >= dt]


def _pooled(runs: Sequence[np.ndarray], dt: float, taus: Iterable[float], order: int) -> Tuple[np.ndarray, np.ndarray]:
    taus = np.asarray(list(taus), float)
    num, den = np.zeros(len(taus)), np.zeros(len(taus))
    for y in runs:
        y = np.asarray(y, float)
        if len(y) < 3:
            continue
        cs = np.concatenate([[0.0], np.cumsum(y)])
        for k, tau in enumerate(taus):
            m = int(round(tau / dt))
            if m < 1 or (order + 1) * m > len(y) - 1:
                continue
            yb = (cs[m:] - cs[:-m]) / m
            if order == 1:
                d = yb[m:] - yb[:-m]
            else:
                d = yb[2 * m:] - 2 * yb[m:-m] + yb[:-2 * m]
            num[k] += float(np.sum(d * d))
            den[k] += len(d)
    return num, den


def oadev(y, dt: float, taus, runs: Optional[List[np.ndarray]] = None) -> np.ndarray:
    """Overlapping Allan deviation. `runs` (index arrays of contiguous stretches) pools gaps."""
    parts = [np.asarray(y, float)] if runs is None else [np.asarray(y, float)[r] for r in runs]
    num, den = _pooled(parts, dt, taus, 1)
    with np.errstate(invalid="ignore", divide="ignore"):
        out = np.sqrt(0.5 * num / den)
    out[den == 0] = np.nan
    return out


def ohdev(y, dt: float, taus, runs: Optional[List[np.ndarray]] = None) -> np.ndarray:
    """Overlapping Hadamard deviation, pooled over contiguous runs when `runs` is given."""
    parts = [np.asarray(y, float)] if runs is None else [np.asarray(y, float)[r] for r in runs]
    num, den = _pooled(parts, dt, taus, 2)
    with np.errstate(invalid="ignore", divide="ignore"):
        out = np.sqrt(num / den / 6.0)
    out[den == 0] = np.nan
    return out


def band_median(taus, dev, lo_h: float, hi_h: float) -> float:
    taus, dev = np.asarray(taus, float), np.asarray(dev, float)
    m = (taus >= lo_h * 3600 - 1) & (taus <= hi_h * 3600 + 1) & np.isfinite(dev)
    return float(np.median(dev[m])) if m.any() else float("nan")


def n_windows(taus, T_s: float) -> np.ndarray:
    """Independent windows at each averaging time (the right end of a curve is the least sure)."""
    return np.floor(T_s / np.asarray(taus, float))


def hdev_profile(t, y, runs=None, n: int = 60) -> dict:
    """ADEV and HDEV of y on the paper's tau grid, with the floor and plateau."""
    t = np.asarray(t, float)
    dt = float(np.median(np.diff(t)))
    T_s = float(t[-1] - t[0])
    taus = tau_grid(dt, T_s, n)
    h, a = ohdev(y, dt, taus, runs), oadev(y, dt, taus, runs)
    return dict(dt=dt, T_s=T_s, taus=taus, hdev=h, adev=a,
                floor=band_median(taus, h, *FLOOR_BAND_H), plateau=band_median(taus, h, *PLATEAU_BAND_H),
                floor_adev=band_median(taus, a, *FLOOR_BAND_H), n_windows=n_windows(taus, T_s))


def loglog_slope(taus, dev, lo_s: float, hi_s: float) -> float:
    """Log-log slope of a deviation between two averaging times (-0.5 white, 0 flicker floor)."""
    taus, dev = np.asarray(taus, float), np.asarray(dev, float)
    m = (taus >= lo_s) & (taus <= hi_s) & np.isfinite(dev) & (dev > 0)
    if m.sum() < 3:
        return float("nan")
    return float(np.polyfit(np.log(taus[m]), np.log(dev[m]), 1)[0])
