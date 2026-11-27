"""Secondary analysis M1a: state-space drift estimator (fbs docs/methodology/README.md M1a).

Model, on block means of `agg_s` (default 300 s):

    y_k = L_k + sum_j s_j,k (u_j,k - c_j) + sum_i g_i,k + v_k           v_k ~ N(0, R)
    L_k+1 = L_k + beta * dt_h            local linear trend (slope noise q_beta, default 0:
                                         the run-mean rate, comparable with the primary slope)
    s_j,k+1 = s_j,k + w_j                sensitivities to the primary regressors only (Tj,
                                         VCCINT, RO), random walk; prior = baseline regression
    g_i,k+1 = phi_i g_i,k + e_i          K = 3-5 first-order Gauss-Markov states,
                                         phi_i = exp(-dt / tau_i), tau_i log-spaced from
                                         minutes to days, stationary variance sigma_i^2

Noise fit (frozen before stress): sigma_i^2 and R are chosen by non-negative least squares
so that the model's Hadamard variance matches the measured Hadamard variance of the
**pre-stress baseline's** corrected residual, in relative terms, over the baseline's
averaging times. The model's Hadamard variance is exact for the block cadence (sum over the
Toeplitz autocovariance of each state). Stress data never tunes them.

Output: the drift rate with its 95 % interval (final filtered state), the first time the
filtered rate exceeds 3 standard errors and stays above, and the model check: the Hadamard
deviation of the standardised innovations must fall as white noise (tau^-1/2).

Agreement with the primary (M1a): same sign, the secondary rate inside the primary's
floor-widened 95 % interval, and the primary rate inside the secondary's 95 % interval.

Multi-channel use (one shared slow state per board, CROC groups) is not implemented here;
the single-channel estimator is what ic_aging.burnin pre-registers (chain 0 and the
differential).
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Dict, Optional, Sequence

import numpy as np

from . import noise
from .drift import block_means, ols
from .regress import check_primary

AGG_S = 300.0
K_DEFAULT = 4
TAU_RANGE_S = (600.0, 10 * 86400.0)       # "time constants from minutes to days" (M1a); 10 d ~ a run
# Model-check acceptance band, fixed before any stress data is analysed (M1). It is the
# central 95 % of the statistics over 200 simulated runs whose noise the model represents
# (simulate.burnin seeds 200-399, disjoint from the validation seeds 0-99; README, M1a):
# log-log slope of the innovations' HDEV -0.58 .. -0.19 (white: -0.5), level 0.86 .. 1.91.
WHITE_SLOPE_BAND = (-0.60, -0.18)          # log-log slope of the standardised innovations' HDEV
WHITE_LEVEL_TOL = (0.85, 1.95)             # median of HDEV * sqrt(m) of the standardised innovations


# ----------------------------------------------------------------------- NNLS
def nnls(A, b, max_iter: int = 500):
    """Lawson-Hanson non-negative least squares (numpy only)."""
    A, b = np.asarray(A, float), np.asarray(b, float)
    m, n = A.shape
    x = np.zeros(n)
    P = np.zeros(n, bool)
    w = A.T @ (b - A @ x)
    it = 0
    while (~P).any() and w[~P].max() > 1e-12 and it < max_iter:
        it += 1
        j = np.argmax(np.where(~P, w, -np.inf))
        P[j] = True
        while True:
            z = np.zeros(n)
            z[P] = np.linalg.lstsq(A[:, P], b, rcond=None)[0]
            if (z[P] > 0).all():
                x = z
                break
            neg = P & (z <= 0)
            alpha = np.min(x[neg] / (x[neg] - z[neg]))
            x = x + alpha * (z - x)
            P &= x > 1e-15
        w = A.T @ (b - A @ x)
    return x


# ------------------------------------------------- Hadamard variance of the model
def hvar_basis_white(m: np.ndarray) -> np.ndarray:
    """Hadamard variance of unit white noise averaged over m samples."""
    return 1.0 / np.asarray(m, float)


def hvar_basis_ar1(m_list, phi: float) -> np.ndarray:
    """Hadamard variance of a unit-variance AR(1) sequence (coefficient phi), m-sample means.
    d = mean(x[2m:3m]) - 2 mean(x[m:2m]) + mean(x[0:m]); hvar = Var(d)/6 = w' C w / 6."""
    out = []
    for m in np.asarray(m_list, int):
        w = np.concatenate([np.ones(m), -2 * np.ones(m), np.ones(m)]) / m
        aw = np.correlate(w, w, mode="full")[len(w) - 1:]          # lags 0..3m-1
        lags = np.arange(len(aw))
        r = phi ** lags
        v = aw[0] * r[0] + 2.0 * np.sum(aw[1:] * r[1:])
        out.append(max(v, 0.0) / 6.0)
    return np.array(out)


@dataclass
class NoiseModel:
    agg_s: float
    taus_gm_s: np.ndarray
    var_gm: np.ndarray                    # stationary variances (counts^2)
    var_white: float                      # R, block-level white variance (counts^2)
    fit_taus_s: np.ndarray = field(default_factory=lambda: np.array([]))
    fit_hdev: np.ndarray = field(default_factory=lambda: np.array([]))
    model_hdev: np.ndarray = field(default_factory=lambda: np.array([]))
    floor_baseline: float = float("nan")

    def hdev(self, taus_s) -> np.ndarray:
        m = np.maximum(np.round(np.asarray(taus_s, float) / self.agg_s).astype(int), 1)
        hv = self.var_white * hvar_basis_white(m)
        for tau, v in zip(self.taus_gm_s, self.var_gm):
            hv = hv + v * hvar_basis_ar1(m, math.exp(-self.agg_s / tau))
        return np.sqrt(hv)


def fit_noise(t_s, r, agg_s: float = AGG_S, K: int = K_DEFAULT, tau_range_s=TAU_RANGE_S, runs=None,
              extend_floor: bool = True) -> NoiseModel:
    """Fit the white + K Gauss-Markov noise model to the Hadamard deviation of a baseline
    residual (block means of agg_s). The fit is in relative terms over averaging times from
    2 blocks to a third of the baseline."""
    if not 3 <= K <= 5:
        raise ValueError("M1a uses K = 3-5 Gauss-Markov states")
    tb, rb = block_means(t_s, r, agg_s, runs)
    # runs on the block series: blocks never span a gap; split where block spacing jumps
    from .data import contiguous_runs
    bruns = contiguous_runs(tb, max_gap_s=1.5 * agg_s)
    T_s = float(tb[-1] - tb[0])
    taus = noise.tau_grid(agg_s, T_s, 40)
    taus = taus[taus >= 2 * agg_s]
    meas = noise.ohdev(rb, agg_s, taus, bruns)
    ok = np.isfinite(meas) & (meas > 0)
    taus, meas = taus[ok], meas[ok]
    floor_b = noise.band_median(taus, meas, *noise.FLOOR_BAND_H)
    n_meas = len(taus)
    if extend_floor and math.isfinite(floor_b):
        # the floor is flicker-like (M1a): its HDEV stays flat beyond the longest averaging time
        # the baseline can resolve. Without this the slow states get no variance from a short
        # baseline and the drift's interval is far too narrow (README, M1a validation).
        ext = np.logspace(math.log10(taus[-1] * 1.5), math.log10(tau_range_s[1]), 8)
        taus = np.concatenate([taus, ext])
        meas = np.concatenate([meas, np.full(len(ext), floor_b)])
    m = np.round(taus / agg_s).astype(int)
    taus_gm = np.logspace(math.log10(tau_range_s[0]), math.log10(tau_range_s[1]), K)
    cols = [hvar_basis_white(m)] + [hvar_basis_ar1(m, math.exp(-agg_s / tc)) for tc in taus_gm]
    A = np.column_stack(cols) / (meas[:, None] ** 2)
    x = nnls(A, np.ones(len(taus)))
    nm = NoiseModel(agg_s, taus_gm, x[1:], float(x[0]), taus[:n_meas], meas[:n_meas])
    nm.model_hdev = nm.hdev(taus[:n_meas])
    nm.floor_baseline = floor_b
    return nm


# ----------------------------------------------------------------- Kalman filter
@dataclass
class SSResult:
    beta: float
    se: float
    lo: float
    hi: float
    t_detect_h: float
    innov_slope: float
    innov_level: float
    white_ok: bool
    sens: Dict[str, float]
    beta_path: np.ndarray
    se_path: np.ndarray
    t_path_h: np.ndarray
    innov_taus: np.ndarray
    innov_hdev: np.ndarray
    noise: NoiseModel


def run_filter(t_s, y, U: Dict[str, np.ndarray], nm: NoiseModel, prior_sens: Dict[str, tuple],
               q_beta: float = 0.0, q_sens: Optional[Dict[str, float]] = None, runs=None,
               beta_prior=(0.0, 1.0)) -> SSResult:
    """Run the filter on block means of the stress data. U: primary regressors (centred with
    the baseline centres in prior_sens: name -> (mean, sd, centre)). beta_prior: (mean, sd)
    per hour, diffuse by default (1 count/h)."""
    names = check_primary(list(U))
    agg = nm.agg_s
    tb, yb = block_means(t_s, y, agg, runs)
    Ub = {k: block_means(t_s, U[k], agg, runs)[1] for k in names}
    p, K = len(names), len(nm.taus_gm_s)
    n_x = 2 + p + K
    x = np.zeros(n_x)
    P = np.zeros((n_x, n_x))
    x[0] = float(np.mean(yb[: max(3, int(3600 / agg))]))
    P[0, 0] = float(np.var(yb)) * 10 + 1.0
    x[1], P[1, 1] = beta_prior[0], beta_prior[1] ** 2
    for j, k in enumerate(names):
        x[2 + j], P[2 + j, 2 + j] = prior_sens[k][0], prior_sens[k][1] ** 2
    for i, v in enumerate(nm.var_gm):
        P[2 + p + i, 2 + p + i] = v
    qs = q_sens or {}
    q_diag = np.zeros(n_x)
    q_diag[1] = q_beta
    for j, k in enumerate(names):
        q_diag[2 + j] = qs.get(k, 0.0)
    phis = np.array([math.exp(-agg / tc) for tc in nm.taus_gm_s])
    q_diag[2 + p:] = nm.var_gm * (1.0 - phis ** 2)
    R = max(nm.var_white, 1e-12)
    centres = np.array([prior_sens[k][2] for k in names])
    beta_path, se_path, innov = np.empty(len(tb)), np.empty(len(tb)), np.empty(len(tb))
    t_prev = tb[0]
    for k in range(len(tb)):
        dt_h = (tb[k] - t_prev) / 3600.0
        t_prev = tb[k]
        if k:
            # predict; a time gap advances the GM states by the elapsed time
            F = np.eye(n_x)
            F[0, 1] = dt_h
            steps = max(dt_h * 3600.0 / agg, 1.0)
            ph = phis ** steps
            F[2 + p:, 2 + p:] = np.diag(ph)
            Q = np.diag(q_diag * np.r_[1.0, steps, np.full(p, steps), (1 - ph ** 2) / np.maximum(1 - phis ** 2, 1e-300)])
            x = F @ x
            P = F @ P @ F.T + Q
        H = np.zeros(n_x)
        H[0] = 1.0
        H[2:2 + p] = np.array([Ub[nm_][k] for nm_ in names]) - centres
        H[2 + p:] = 1.0
        S = float(H @ P @ H) + R
        nu = yb[k] - float(H @ x)
        Kg = P @ H / S
        x = x + Kg * nu
        P = P - np.outer(Kg, H @ P)
        P = 0.5 * (P + P.T)
        beta_path[k], se_path[k] = x[1], math.sqrt(max(P[1, 1], 0.0))
        innov[k] = nu / math.sqrt(S)
    t_h = (tb - tb[0]) / 3600.0
    z = np.abs(beta_path) / np.maximum(se_path, 1e-300)
    ok = (z > 3.0) & (np.sign(beta_path) == np.sign(beta_path[-1]))
    t_det = float("nan")
    if ok[-1]:
        last_bad = np.where(~ok)[0]
        i0 = int(last_bad[-1] + 1) if len(last_bad) else 0
        t_det = float(t_h[i0])
    # model check on the standardised innovations, after the first day (filter start-up)
    skip = min(int(24 * 3600 / agg), len(innov) // 4)
    e = innov[skip:]
    taus = noise.tau_grid(agg, (len(e) - 1) * agg, 30)
    taus = taus[(taus >= 2 * agg) & (taus <= len(e) * agg / 10)]
    h = noise.ohdev(e, agg, taus)
    sl = noise.loglog_slope(taus, h, taus.min(), taus.max()) if len(taus) >= 3 else float("nan")
    lvl = float(np.nanmedian(h * np.sqrt(taus / agg))) if len(taus) else float("nan")
    white = bool(WHITE_SLOPE_BAND[0] <= sl <= WHITE_SLOPE_BAND[1] and WHITE_LEVEL_TOL[0] <= lvl <= WHITE_LEVEL_TOL[1])
    beta, se = float(beta_path[-1]), float(se_path[-1])
    return SSResult(beta, se, beta - 1.96 * se, beta + 1.96 * se, t_det, sl, lvl, white,
                    {k: float(x[2 + j]) for j, k in enumerate(names)}, beta_path, se_path, t_h, taus, h, nm)


def prior_from_baseline(t_s, y, U: Dict[str, np.ndarray], agg_s: float = AGG_S, runs=None, inflate: float = 3.0):
    """Baseline regression on block means: residual (for the noise fit), the sensitivity
    prior (mean, sd, centre) per regressor, and the random-walk variance per block from the
    change of the coefficients between the two halves of the baseline (0 if it is too short).
    The sd is the OLS standard error times `inflate`, because block-mean residuals are not
    white (an OLS error on them is too small)."""
    names = check_primary(list(U))
    tb, yb = block_means(t_s, y, agg_s, runs)
    Ub = [block_means(t_s, U[k], agg_s, runs)[1] for k in names]
    c = [float(np.mean(u)) for u in Ub]
    X = np.column_stack([np.ones(len(tb))] + [u - ci for u, ci in zip(Ub, c)])
    b, e = ols(X, yb)
    s2 = float(e @ e) / max(len(yb) - X.shape[1], 1)
    cov = s2 * np.linalg.inv(X.T @ X)
    prior = {k: (float(b[1 + j]), inflate * math.sqrt(cov[1 + j, 1 + j]), c[j]) for j, k in enumerate(names)}
    # residual at the sample level (for the noise fit)
    Xs = np.column_stack([np.ones(len(t_s))] + [np.asarray(U[k], float) - ci for k, ci in zip(names, c)])
    r = np.asarray(y, float) - Xs @ b
    half = len(tb) // 2
    q = {}
    if half > 10:
        b1 = ols(X[:half], yb[:half])[0]
        b2 = ols(X[half:], yb[half:])[0]
        nblk = half
        for j, k in enumerate(names):
            q[k] = float((b2[1 + j] - b1[1 + j]) ** 2 / nblk)
    return r, prior, q


def estimate(baseline, stress, regressors: Sequence[str] = ("tj", "vccint"), agg_s: float = AGG_S,
             K: int = K_DEFAULT, base_runs=None, stress_runs=None, q_beta: float = 0.0,
             extend_floor: bool = True) -> SSResult:
    """M1a end to end: baseline (a Series before stress) -> frozen noise model and priors ->
    filter on the stress Series."""
    names = check_primary(regressors)
    Ub = {k: baseline.regs[k] for k in names}
    r, prior, q = prior_from_baseline(baseline.t, baseline.y, Ub, agg_s, base_runs)
    nm = fit_noise(baseline.t, r, agg_s, K, runs=base_runs, extend_floor=extend_floor)
    Us = {k: stress.regs[k] for k in names}
    return run_filter(stress.t, stress.y, Us, nm, prior, q_beta=q_beta, q_sens=q, runs=stress_runs)


def agreement(primary: dict, ss: SSResult) -> dict:
    """M1a agreement criterion against the primary (`drift.drift_summary` output)."""
    same = bool(np.sign(primary["beta"]) == np.sign(ss.beta))
    sec_in_pri = bool(primary["lo_floor"] <= ss.beta <= primary["hi_floor"])
    pri_in_sec = bool(ss.lo <= primary["beta"] <= ss.hi)
    return dict(same_sign=same, secondary_in_primary=sec_in_pri, primary_in_secondary=pri_in_sec,
                agree=same and sec_in_pri and pri_in_sec)
