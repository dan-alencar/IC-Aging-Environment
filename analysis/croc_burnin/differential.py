"""Differential channel: tap - reference - null (CROC_BURNIN_DESIGN.md A2; methodology §6).

The reference chain (fbs_aging chain 9, or the CROC group references) is measured only in
measurement windows, every `ref_period` seconds; the null chain (CROC, one per clock region)
likewise. Both are interpolated linearly to the tap's sample times, and a tap sample farther
than `max_gap_s` from a reference sample on either side gets NaN. The differential is valid
only at averaging times above the reference's measurement period: below it, the
interpolation, not the reference, sets the noise. `min_valid_tau` returns that period and the
caller keeps the HDEV only above it.
"""
from __future__ import annotations

from typing import Optional, Tuple

import numpy as np


def measure_period(t_ref) -> float:
    """The reference's measurement period: the median spacing of the gaps between bursts.
    Inside a burst (consecutive windows) samples are ~1 window apart; the period is the
    typical gap between bursts, not that spacing."""
    d = np.diff(np.asarray(t_ref, float))
    if not len(d):
        return float("nan")
    small = np.median(d)
    big = d[d > 3 * small]
    return float(np.median(big)) if len(big) else float(small)


def interp_to(t, t_src, y_src, max_gap_s: float) -> np.ndarray:
    t, t_src, y_src = map(lambda a: np.asarray(a, float), (t, t_src, y_src))
    out = np.interp(t, t_src, y_src)
    i = np.searchsorted(t_src, t)
    lo = np.clip(i - 1, 0, len(t_src) - 1)
    hi = np.clip(i, 0, len(t_src) - 1)
    gap = np.maximum(np.abs(t - t_src[lo]), np.abs(t_src[hi] - t))
    out[(gap > max_gap_s) | (t < t_src[0]) | (t > t_src[-1])] = np.nan
    return out


def differential(t, tap, ref: Tuple[np.ndarray, np.ndarray], null: Optional[Tuple[np.ndarray, np.ndarray]] = None,
                 max_gap_factor: float = 2.5) -> dict:
    """tap - ref - null at the tap's times. Returns the series, its validity mask and the
    shortest valid averaging time."""
    t = np.asarray(t, float)
    period = measure_period(ref[0])
    d = np.asarray(tap, float) - interp_to(t, ref[0], ref[1], max_gap_factor * period)
    min_tau = period
    if null is not None:
        pn = measure_period(null[0])
        d = d - interp_to(t, null[0], null[1], max_gap_factor * pn)
        min_tau = max(min_tau, pn)
    return dict(y=d, valid=np.isfinite(d), min_valid_tau_s=float(min_tau), ref_period_s=period)


def restrict_taus(taus, dev, min_tau_s: float):
    dev = np.array(dev, float)
    dev[np.asarray(taus) < min_tau_s] = np.nan
    return dev
