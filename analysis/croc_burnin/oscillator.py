"""Board-oscillator check by software (methodology M8).

The sensors measure slack against the period of the board's 100 MHz oscillator, which sits
in the oven. Every window record carries the board time (`t_board_ms`, fbs t_ms) next to the
host time (`t_host_s`) at which the frame arrived (fbs SPEC §9.4). With the host clock
disciplined by NTP, the slope of board time against host time is the oscillator's frequency
offset:  offset_ppm = (d t_board / d t_host - 1) * 1e6.

- Board time is u32 milliseconds; it wraps after 2^32 ms (49.7 days) and restarts at a board
  reset. Wraps are unwrapped; a reset (time going backwards by more than a wrap would explain)
  starts a new segment, fitted on its own.
- The slope's error is Newey-West on 10-min block means, so USB latency jitter and its
  correlation enter the error.
- The hourly offset series can be passed to the sensitivity table as `osc_ppm`. It is never a
  primary regressor (regress.py).
- Effect on the sensor: a fractional frequency change df/f moves the clock period T by
  df/f * T, i.e. (df/f) * T / step counts for a phase step `step` (M8: about 0.2 ps per 10 ppm
  at 48 MHz).
"""
from __future__ import annotations

from typing import List

import numpy as np

from .drift import block_means, newey_west_slope

WRAP_MS = float(2 ** 32)


def unwrap_board_ms(t_board_ms) -> List[np.ndarray]:
    """Unwrapped board time, split into segments at resets. Returns index arrays and the
    unwrapped values as (idx, ms) pairs."""
    b = np.asarray(t_board_ms, float)
    out = []
    start, offset = 0, 0.0
    u = np.empty_like(b)
    u[0] = b[0]
    for i in range(1, len(b)):
        d = b[i] - b[i - 1]
        if d < 0 and b[i - 1] > 0.75 * WRAP_MS and b[i] < 0.25 * WRAP_MS:
            offset += WRAP_MS
        elif d < 0:                                    # reset: new segment
            out.append((np.arange(start, i), u[start:i].copy()))
            start, offset = i, 0.0
        u[i] = b[i] + offset
    out.append((np.arange(start, len(b)), u[start:]))
    return out


def frequency_offset(t_host_s, t_board_ms, agg_s: float = 600.0, bandwidth_h: float = 8.0,
                     min_span_s: float = 3600.0) -> dict:
    """Frequency offset (ppm) of the board clock against the host clock, per reset segment and
    pooled (span-weighted)."""
    th = np.asarray(t_host_s, float)
    segs = []
    for idx, ms in unwrap_board_ms(t_board_ms):
        if len(idx) < 10 or th[idx[-1]] - th[idx[0]] < min_span_s:
            continue
        h = th[idx]
        x = ms / 1000.0 - (h - h[0])               # board seconds minus host seconds (s)
        tb, xb = block_means(h - h[0], x, agg_s)
        if len(tb) < 4:
            continue
        lag = min(max(int(round(bandwidth_h * 3600.0 / agg_s)), 1), len(tb) - 2)
        slope_h, se_h = newey_west_slope(tb / 3600.0, xb, lag)       # s per hour
        segs.append(dict(t0=float(h[0]), span_h=float((h[-1] - h[0]) / 3600.0),
                         ppm=slope_h / 3600.0 * 1e6, se_ppm=se_h / 3600.0 * 1e6, n=int(len(idx))))
    if not segs:
        return dict(segments=[], ppm=float("nan"), se_ppm=float("nan"))
    w = np.array([s["span_h"] for s in segs])
    ppm = float(np.sum(w * [s["ppm"] for s in segs]) / w.sum())
    se = float(np.sqrt(np.sum((w / w.sum()) ** 2 * np.array([s["se_ppm"] for s in segs]) ** 2)))
    return dict(segments=segs, ppm=ppm, se_ppm=se)


def offset_series(t_host_s, t_board_ms, block_s: float = 3600.0) -> tuple:
    """Hourly frequency offset (ppm): (block centre host time, ppm), for the sensitivity table."""
    th = np.asarray(t_host_s, float)
    tc, pp = [], []
    for idx, ms in unwrap_board_ms(t_board_ms):
        h = th[idx]
        edges = np.arange(h[0], h[-1] + block_s, block_s)
        for a, b in zip(edges[:-1], edges[1:]):
            m = (h >= a) & (h < b)
            if m.sum() >= 10:
                p = np.polyfit(h[m] - a, ms[m] / 1000.0, 1)[0]
                tc.append((a + b) / 2.0)
                pp.append((p - 1.0) * 1e6)
    return np.array(tc), np.array(pp)


def slack_effect_counts(ppm: float, clock_hz: float, step_s: float) -> float:
    """Counts the measured edge moves for an offset of `ppm` at clock `clock_hz` with phase step
    `step_s`: (df/f) * T / step."""
    return ppm * 1e-6 * (1.0 / clock_hz) / step_s
