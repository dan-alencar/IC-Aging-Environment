"""Simulated burn-in logs with a known drift, for validating the estimators (M1a).

Noise: flicker-like, the sum of 12 AR(1) processes with log-spaced time constants from 1 min
to 1000 h, scaled so that its median Hadamard deviation over 1-4 h equals `floor`
(publications/papers/dt_sbcci2026/analysis/hybrid_checks.py:rule_simulation, the D&T 2027
simulation check). Optionally a white component at the sample rate.
Regressors: a die temperature with a slow wander and a faster cycle, and a VCCINT with a
small wander, entering the channel through known sensitivities (defaults are PID-214-like
orders of magnitude, not fitted values). Drift: linear, `beta` counts per hour, from the
start of the stress segment. The baseline segment has no drift.
"""
from __future__ import annotations

import math
from typing import Optional

import numpy as np

from . import noise
from .data import Series

TAUS_C_S = np.logspace(math.log10(60.0), math.log10(1000 * 3600.0), 12)


def flicker(n: int, dt_s: float, rng) -> np.ndarray:
    x = np.zeros(n)
    for tc in TAUS_C_S:
        a = math.exp(-dt_s / tc)
        e = rng.standard_normal(n) * math.sqrt(1 - a * a)
        e[0] = rng.standard_normal()
        z = np.empty(n)
        acc = 0.0
        for k in range(n):                     # AR(1); numpy only (no scipy.signal.lfilter)
            acc = a * acc + e[k]
            z[k] = acc
        x += z
    return x


def scale_to_floor(x: np.ndarray, dt_s: float, floor: float) -> np.ndarray:
    tg = np.array([3600.0 * h for h in (1, 2, 3, 4)])
    return x * (floor / float(np.median(noise.ohdev(x, dt_s, tg))))


def burnin(floor: float = 0.25, beta: float = -0.0183, baseline_h: float = 48.0, stress_h: float = 214.0,
           dt_s: float = 60.0, white_sd: float = 0.0, k_T: float = -0.9, k_V: float = 380.0,
           seed: int = 0, scale_from: Optional[np.ndarray] = None) -> tuple:
    """(baseline Series, stress Series, truth dict). Times are hours from the start of each
    segment. Defaults: PID-214's floor and drift (D&T 2027), a 48 h baseline (>= 5 windows of
    4 h, methodology §5, with room for the 1-4 h band)."""
    rng = np.random.default_rng(seed)
    nb, ns = int(baseline_h * 3600 / dt_s), int(stress_h * 3600 / dt_s)
    n = nb + ns
    x = flicker(n, dt_s, rng)
    x = scale_to_floor(x, dt_s, floor) if scale_from is None else x * scale_from
    if white_sd:
        x = x + rng.normal(0.0, white_sd, n)
    t = np.arange(n) * dt_s
    h = t / 3600.0
    T = 110.0 + 0.6 * np.sin(2 * np.pi * h / 37.0) + 0.3 * np.sin(2 * np.pi * h / 0.2) + rng.normal(0, 0.1, n)
    V = 0.95 + 0.002 * np.sin(2 * np.pi * h / 53.0) + rng.normal(0, 0.0003, n)
    d = np.where(t >= nb * dt_s, beta * (t - nb * dt_s) / 3600.0, 0.0)
    y = 400.0 + k_T * (T - 110.0) + k_V * (V - 0.95) + d + x
    base = Series("sim:baseline", t[:nb] - t[0], y[:nb], {"tj": T[:nb], "vccint": V[:nb]})
    st = Series("sim:stress", t[nb:] - t[nb], y[nb:], {"tj": T[nb:], "vccint": V[nb:]})
    return base, st, dict(beta=beta, floor=floor, k_T=k_T, k_V=k_V, dt_s=dt_s, seed=seed)
