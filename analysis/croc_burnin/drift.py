"""Drift estimates and detection times (D&T 2027, "How long until drift is resolvable").

Same definitions as publications/papers/dt_sbcci2026/analysis (dtlib, run_analysis,
timescales, hybrid_checks):

- Drift beta: OLS slope of the corrected residual on time, on 10-min block means, with a
  Newey-West (Bartlett) standard error of 8 h bandwidth, so that hour-scale wander enters the
  error ("autocorrelation-robust interval", dtlib.hac_slope).
- Floor-widened interval: the slope's standard error from the spread of window slopes of the
  noise alone (residual minus the fitted power-law drift), extrapolated as a power law in the
  window length to the run length (timescales.window_slopes, `sd_extrap_full`). The interval
  uses the larger of that and the HAC error; the ratio is the "1.4-fold" widening of the paper.
- Floor rule: T_min = 2 * 3 * sqrt(2) * floor / |beta| (primer): the two halves of the run then
  differ by three times the two-window noise sqrt(2) * floor.
- White-noise bound, Eq. 5: T_min = (216 sigma^2 tau_int / beta^2)^(1/3), sigma and tau_int
  (Sokal, c = 5) of the residual minus its 1 h moving average.
- Window-slope spread W*: the shortest window whose 3-sigma noise-only slope spread falls
  below |beta| (log-log interpolation over windows of 6-96 h, 2 h stride).
- Power law t^n fitted on 2 h block means (reported, never used for detection).
"""
from __future__ import annotations

import math
from typing import Dict, Optional, Sequence, Tuple

import numpy as np

AGG_S = 600.0                    # block length for the HAC slope (dtlib.hac_slope)
BANDWIDTH_H = 8.0                # Newey-West bandwidth (dtlib.hac_slope)
DETREND_S = 3600.0               # moving average removed before sigma / tau_int (dtlib.DETREND_S)
WINDOWS_H = (6, 12, 24, 34, 48, 72, 96)
STRIDE_H = 2.0
K_RULE = 2.0 * 3.0 * math.sqrt(2.0)


def ols(X, y):
    b, *_ = np.linalg.lstsq(X, y, rcond=None)
    return b, y - X @ b


def block_means(t, y, agg_s: float, runs=None) -> Tuple[np.ndarray, np.ndarray]:
    """Non-overlapping means of `agg_s` worth of samples, inside each contiguous run (a block
    never spans a gap; the last partial block of a run is dropped). Gap-free, this is
    dtlib.block_means."""
    t, y = np.asarray(t, float), np.asarray(y, float)
    dt = float(np.median(np.diff(t)))
    b = max(int(round(agg_s / dt)), 1)
    runs = runs if runs is not None else [np.arange(len(t))]
    tb, yb = [], []
    for r in runs:
        m = len(r) // b
        if m:
            tb.append(t[r[:m * b]].reshape(m, b).mean(1))
            yb.append(y[r[:m * b]].reshape(m, b).mean(1))
    if not tb:
        return np.array([]), np.array([])
    return np.concatenate(tb), np.concatenate(yb)


def newey_west_slope(t_h, y, lag: int) -> Tuple[float, float]:
    """OLS slope of y on t (per hour) with the Newey-West (Bartlett) standard error."""
    X = np.column_stack([np.ones_like(t_h), t_h])
    beta, u = ols(X, y)
    XtX_inv = np.linalg.inv(X.T @ X)
    Xu = X * u[:, None]
    S = Xu.T @ Xu
    for L in range(1, lag + 1):
        w = 1.0 - L / (lag + 1.0)
        G = Xu[L:].T @ Xu[:-L]
        S += w * (G + G.T)
    cov = XtX_inv @ S @ XtX_inv
    return float(beta[1]), math.sqrt(cov[1, 1])


def hac_slope(t_s, y, agg_s: float = AGG_S, bandwidth_h: float = BANDWIDTH_H, runs=None) -> Tuple[float, float]:
    tb, yb = block_means(t_s, y, agg_s, runs)
    lag = max(int(round(bandwidth_h * 3600.0 / agg_s)), 1)
    lag = min(lag, len(yb) - 2)
    return newey_west_slope(tb / 3600.0, yb, lag)


def moving_average(x, win: int):
    win = max(int(round(win)), 1)
    return np.convolve(x, np.ones(win) / win, mode="same")


def detrend_ma(x, dt: float, window_s: float = DETREND_S):
    """x minus its centred moving average; half a window trimmed at each end (dtlib.detrend)."""
    w = int(round(window_s / dt))
    h = w // 2
    return (x - moving_average(x, w))[h:-h] if h else x - moving_average(x, w)


def _acf(x, maxlag: int):
    x = np.asarray(x, float) - np.mean(x)
    n = len(x)
    f = np.fft.rfft(x, n=2 * n)
    a = np.fft.irfft(f * np.conj(f))[:min(n - 1, maxlag)]
    return a / a[0]


def tau_int_samples(x, c: float = 5.0, maxlag: int = 200000) -> float:
    """Integrated autocorrelation time in samples, Sokal: 1/2 + sum rho, window >= c tau."""
    a = _acf(x, maxlag)
    cs = np.cumsum(a[1:])
    for w in range(1, len(a)):
        tau = 0.5 + cs[w - 1]
        if w >= c * tau:
            return max(tau, 0.5)
    return max(0.5 + cs[-1], 0.5)


def t_min_white(sigma: float, tau_h: float, beta: float) -> float:
    """Eq. 5: duration for |beta| to exceed 3 standard errors under short-memory noise (h)."""
    return (216.0 * sigma ** 2 * tau_h / beta ** 2) ** (1.0 / 3.0)


def t_min_floor(floor: float, beta: float) -> float:
    """The floor rule (primer): 2 * 3 * sqrt(2) * floor / |beta| (h, with beta per hour)."""
    return K_RULE * floor / abs(beta)


def powerlaw_blocks(t_s, r, block_s: float = 7200.0, runs=None) -> Dict[str, float]:
    """r ~ a + b t^n on 2 h block means, n on a 0.05-1.5 grid; dBIC against a line."""
    tb, yb = block_means(t_s, r, block_s, runs)
    tb = tb / 3600.0
    best = None
    for n in np.linspace(0.05, 1.5, 146):
        _, e = ols(np.column_stack([np.ones_like(tb), tb ** n]), yb)
        sse = float(e @ e)
        if best is None or sse < best[1]:
            best = (float(n), sse)
    _, el = ols(np.column_stack([np.ones_like(tb), tb]), yb)
    m = len(tb)
    dbic = (m * math.log(float(el @ el) / m) + 2 * math.log(m)) - (m * math.log(best[1] / m) + 3 * math.log(m))
    return dict(n=best[0], m=m, dbic=dbic)


def window_slopes(t_s, r, n_pow: float, W_list: Sequence[float] = WINDOWS_H, stride_h: float = STRIDE_H,
                  runs=None) -> dict:
    """Slopes over sliding windows of 10-min block means (timescales.window_slopes): raw, and of
    the noise alone (residual minus the fitted power-law drift)."""
    t_s = np.asarray(t_s, float)
    tb, rb = block_means(t_s - t_s[0], r, AGG_S, runs)
    tb = tb / 3600.0
    X = np.column_stack([np.ones_like(tb), (tb + 1.0) ** n_pow])
    _, e = ols(X, rb)
    table = {}
    for W in W_list:
        s_raw, s_noise = [], []
        st = 0.0
        while st + W <= tb[-1] + 1e-9:
            m = (tb >= st) & (tb < st + W)
            if m.sum() >= 3:
                Xw = np.column_stack([np.ones(m.sum()), tb[m]])
                s_raw.append(float(ols(Xw, rb[m])[0][1]))
                s_noise.append(float(ols(Xw, e[m])[0][1]))
            st += stride_h
        if len(s_raw) < 2:
            continue
        s_raw, s_noise = np.array(s_raw), np.array(s_noise)
        table[float(W)] = dict(n=len(s_raw), min=float(s_raw.min()), max=float(s_raw.max()),
                               frac_pos=float(np.mean(s_raw > 0)), mean=float(s_raw.mean()),
                               sd_raw=float(s_raw.std()), sd_noise=float(s_noise.std()))
    return table


def w_star(table: dict, beta: float) -> float:
    """Shortest window whose 3-sigma noise-only slope spread is below |beta|."""
    Ws = np.array(sorted(table))
    sd = np.array([table[w]["sd_noise"] for w in Ws])
    lw, ls_ = np.log(Ws), np.log(3 * sd)
    target = math.log(abs(beta))
    for i in range(len(Ws) - 1):
        if ls_[i] >= target >= ls_[i + 1]:
            f = (ls_[i] - target) / (ls_[i] - ls_[i + 1])
            return float(math.exp(lw[i] + f * (lw[i + 1] - lw[i])))
    return float("nan")


def sd_extrapolated(table: dict, T_h: float) -> Tuple[float, float]:
    """Noise-only slope spread extrapolated (power law in W) to a run of T_h; and the exponent
    (-1.5 white noise, -1 a flicker floor)."""
    Ws = np.array(sorted(table))
    sd = np.array([table[w]["sd_noise"] for w in Ws])
    p = np.polyfit(np.log(Ws), np.log(sd), 1)
    return float(math.exp(np.polyval(p, math.log(T_h)))), float(p[0])


def drift_summary(t_s, r, floor: float, plateau: float, runs=None, windows: Sequence[float] = WINDOWS_H) -> dict:
    """The primary drift and detection numbers for one residual series."""
    t_s = np.asarray(t_s, float)
    r = np.asarray(r, float)
    T_h = float((t_s[-1] - t_s[0]) / 3600.0)
    beta, se = hac_slope(t_s, r, runs=runs)
    pw = powerlaw_blocks(t_s, r, runs=runs)           # t from the start of the log, as the paper
    out = dict(T_h=T_h, beta=beta, se_hac=se, lo=beta - 1.96 * se, hi=beta + 1.96 * se,
               drift_total=beta * T_h, powerlaw=pw)
    W_list = [w for w in windows if w <= T_h / 2.0]
    if len(W_list) >= 3:
        tab = window_slopes(t_s, r, pw["n"], W_list, runs=runs)
        sdx, expo = sd_extrapolated(tab, T_h)
        out.update(windows=tab, w_star=w_star(tab, beta), sd_extrap=sdx, sd_exponent=expo)
    else:
        sdx = float("nan")
        out.update(windows={}, w_star=float("nan"), sd_extrap=sdx, sd_exponent=float("nan"))
    se_w = max(se, sdx) if math.isfinite(sdx) else float("nan")
    out.update(se_floor=se_w, widen=se_w / se if math.isfinite(se_w) else float("nan"),
               lo_floor=beta - 1.96 * se_w, hi_floor=beta + 1.96 * se_w,
               z_floor=abs(beta) / se_w if math.isfinite(se_w) else float("nan"),
               t_min_floor=t_min_floor(floor, beta), t_min_plateau=t_min_floor(plateau, beta))
    # white-noise bound (Eq. 5) from the fast residual
    dt = float(np.median(np.diff(t_s)))
    rev = detrend_ma(r, dt)
    tau = tau_int_samples(rev) * dt
    sigma = float(rev.std())
    out.update(sigma_fast=sigma, tau_int_s=tau, t_min_white=t_min_white(sigma, tau / 3600.0, beta))
    out["resolved_3sigma"] = bool(math.isfinite(out["z_floor"]) and out["z_floor"] > 3.0)
    return out


def sliding_slopes(t_s, r, W_h: float, stride_h: float = STRIDE_H, runs=None) -> np.ndarray:
    """(start_h, slope per hour) of every window of W_h, for plots and the live monitor."""
    t_s = np.asarray(t_s, float)
    tb, rb = block_means(t_s - t_s[0], r, AGG_S, runs)
    tb = tb / 3600.0
    out = []
    st = 0.0
    while st + W_h <= tb[-1] + 1e-9:
        m = (tb >= st) & (tb < st + W_h)
        if m.sum() >= 3:
            out.append((st, float(ols(np.column_stack([np.ones(m.sum()), tb[m]]), rb[m])[0][1])))
        st += stride_h
    return np.array(out)


def last_window_drift(t_s, r, W_h: float, floor: Optional[float] = None) -> dict:
    """Drift over the last W_h hours, for the live monitor (A2): HAC slope, its floor-aware
    standard error 2 sqrt(2) floor / W (the rule's error at that length), and T_min."""
    t_s = np.asarray(t_s, float)
    m = t_s >= t_s[-1] - W_h * 3600.0
    b, se = hac_slope(t_s[m], np.asarray(r)[m], bandwidth_h=min(BANDWIDTH_H, W_h / 4.0))
    out = dict(beta=b, se_hac=se)
    if floor is not None and math.isfinite(floor):
        se_f = 2.0 * math.sqrt(2.0) * floor / W_h
        out.update(se_floor=max(se, se_f), t_min=t_min_floor(floor, b) if b else float("inf"))
        out["resolved_3sigma"] = abs(b) > 3.0 * out["se_floor"]
    return out
