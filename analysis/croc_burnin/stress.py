"""Delivered stress: items 1 and 2 of the D&T 2027 reporting checklist (Table 2).

<AF> is the trajectory mean of the Arrhenius factor (D&T 2027 Eq. 2), with T_use = 55 degC
(SBCCI 2026 convention) and Ea over 0.5-0.9 eV (dtlib.EA_LIST), 0.7 eV the reference.

The thermometer's error is propagated as a systematic offset of the whole trajectory (the
worst case for an absolute AF): <AF> at T - err and T + err. For the UltraScale+ SYSMON with
the internal reference, AMD DS931 rev. 1.9 gives +-3.5 degC from -55 to 110 degC and
+-5 degC from 110 to 125 degC (CROC_BURNIN_DESIGN.md §9.1; methodology M9). The 7-series
XADC of the Nexys4 logs has its own data sheet figure, which this module does not assume:
pass it with `thermometer_err_c`.
"""
from __future__ import annotations

import math
from typing import Callable, Optional, Sequence, Union

import numpy as np

K_B = 8.617333262e-5                 # eV/K
T_USE_C = 55.0
EA_LIST = (0.5, 0.6, 0.7, 0.8, 0.9)
EA_REF = 0.7


def sysmon_err_ds931(T_c) -> np.ndarray:
    """DS931 rev. 1.9 SYSMON temperature error, internal reference (degC). 110 degC is the
    edge of both bands; the larger error is taken there."""
    T_c = np.asarray(T_c, float)
    return np.where(T_c >= 110.0, 5.0, 3.5)


def af(T_c, ea: float = EA_REF, tuse_c: float = T_USE_C):
    return np.exp(ea / K_B * (1.0 / (tuse_c + 273.15) - 1.0 / (np.asarray(T_c, float) + 273.15)))


def delta_budget(eta: float, ea: float = EA_REF, tset_c: float = 115.0) -> float:
    """Mean die error that keeps <AF> within a fraction eta (D&T 2027 Eq. 3)."""
    Tk = tset_c + 273.15
    return K_B * Tk ** 2 / ea * math.log(1.0 + eta)


def trajectory(t_s, T_c, V_v, target_c: Optional[float] = None, target_v: Optional[float] = None) -> dict:
    """Item 1: mean, standard deviation and error against the target, whole run."""
    T_c, V_v = np.asarray(T_c, float), np.asarray(V_v, float)
    out = dict(duration_h=float((t_s[-1] - t_s[0]) / 3600.0), n=int(len(T_c)),
               T_mean=float(T_c.mean()), T_sd=float(T_c.std(ddof=1)),
               V_mean=float(V_v.mean()), V_sd_mV=1000.0 * float(V_v.std(ddof=1)),
               T_min=float(T_c.min()), T_max=float(T_c.max()))
    if target_c is not None:
        out["T_target"] = target_c
        out["T_err"] = out["T_mean"] - target_c
    if target_v is not None:
        out["V_target"] = target_v
        out["V_err_mV"] = 1000.0 * (out["V_mean"] - target_v)
    return out


def delivered_af(T_c, ea_list: Sequence[float] = EA_LIST, tuse_c: float = T_USE_C,
                 thermometer_err_c: Union[None, float, Callable] = sysmon_err_ds931, duration_h: Optional[float] = None) -> dict:
    """Item 2: <AF> per Ea, AF(<T>), the ripple's (Jensen) share, and the range from the
    thermometer error."""
    T_c = np.asarray(T_c, float)
    rows = {}
    for ea in ea_list:
        a = af(T_c, ea, tuse_c)
        r = dict(AF_mean=float(a.mean()), AF_of_Tmean=float(af(T_c.mean(), ea, tuse_c)))
        r["ripple_pct"] = 100.0 * (r["AF_mean"] / r["AF_of_Tmean"] - 1.0)
        if thermometer_err_c is not None:
            err = thermometer_err_c(T_c) if callable(thermometer_err_c) else np.full(len(T_c), float(thermometer_err_c))
            lo, hi = float(af(T_c - err, ea, tuse_c).mean()), float(af(T_c + err, ea, tuse_c).mean())
            r.update(AF_lo=lo, AF_hi=hi, AF_lo_pct=100.0 * (lo / r["AF_mean"] - 1.0),
                     AF_hi_pct=100.0 * (hi / r["AF_mean"] - 1.0))
        if duration_h is not None:
            r["eq_h"] = r["AF_mean"] * duration_h
        rows[ea] = r
    out = dict(by_ea=rows, tuse_c=tuse_c, ea_ref=EA_REF)
    if thermometer_err_c is not None:
        err = thermometer_err_c(T_c) if callable(thermometer_err_c) else np.full(len(T_c), float(thermometer_err_c))
        out["thermometer_err_c"] = [float(err.min()), float(err.max())]
    return out
