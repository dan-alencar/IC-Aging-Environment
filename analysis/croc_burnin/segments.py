"""Qualification and segmentation (methodology ic_aging_burnin.md §6, M7).

- The first hour of the log (thermal soak) is dropped from noise and drift statistics; the
  stress statistics (items 1-2 of the report) use the whole run, as in SBCCI 2026 and D&T 2027.
- The first hour after any stress change (a phase change, or a board event marked as one) is
  dropped too.
- Windows flagged NO_ALARM, STUCK, LOCK_LOST or PARTIAL are dropped.
- Operator-marked spans (`mask_spans`) are dropped.
- Optionally, the `mask_after_setpoint_h` hours after each oven-setpoint change are masked and
  the rest is analysed as separate segments (the D&T 2027 "steps masked" variant; the
  methodology's "windows within 3 h of a setpoint event are separate segments").
The result is a boolean mask and the contiguous runs of the kept samples; the noise and drift
estimators pool over the runs, so no difference or block spans a removed stretch.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import List, Optional, Sequence, Tuple

import numpy as np

from .data import Series, contiguous_runs

SOAK_S = 3600.0
STRESS_CHANGE_KINDS = ("phase",)


@dataclass
class Qualification:
    keep: np.ndarray
    runs: List[np.ndarray]              # index arrays into the kept (subset) series
    dropped: dict = field(default_factory=dict)
    notes: List[str] = field(default_factory=list)


def qualify(s: Series, soak_s: float = SOAK_S, mask_after_setpoint_h: Optional[float] = None,
            mask_spans: Sequence[Tuple[float, float]] = (), stress_change_kinds=STRESS_CHANGE_KINDS,
            min_run_s: float = 3 * 3600.0) -> Qualification:
    t = s.t
    keep = np.ones(len(t), bool)
    dropped = {}
    soak = t < t[0] + soak_s
    dropped["soak"] = int(soak.sum())
    keep &= ~soak
    for e in s.events:
        if e.kind in stress_change_kinds:
            m = (t >= e.t) & (t < e.t + soak_s)
            dropped["soak_after_" + e.kind] = dropped.get("soak_after_" + e.kind, 0) + int((m & keep).sum())
            keep &= ~m
    dropped["flags"] = int((s.bad & keep).sum())
    keep &= ~s.bad
    for a, b in mask_spans:
        m = (t >= a) & (t < b)
        dropped["operator"] = dropped.get("operator", 0) + int((m & keep).sum())
        keep &= ~m
    notes = []
    if mask_after_setpoint_h:
        m = np.zeros(len(t), bool)
        for e in s.events:
            if e.kind == "setpoint":
                m |= (t >= e.t) & (t < e.t + mask_after_setpoint_h * 3600.0)
        dropped["after_setpoint"] = int((m & keep).sum())
        keep &= ~m
        notes.append(f"{mask_after_setpoint_h:g} h after each setpoint change masked; segments analysed separately")
    # runs on the kept samples; a run is broken by a removed stretch or by a time gap
    kept_idx = np.where(keep)[0]
    runs = []
    if len(kept_idx):
        br = np.where(np.diff(kept_idx) > 1)[0]
        for part in np.split(np.arange(len(kept_idx)), br + 1):
            for r in contiguous_runs(t[kept_idx[part]]):
                runs.append(part[r])
    short = [r for r in runs if t[kept_idx[r[-1]]] - t[kept_idx[r[0]]] < min_run_s]
    if short and mask_after_setpoint_h:
        notes.append(f"{len(short)} segments shorter than {min_run_s / 3600:g} h kept for pooling")
    return Qualification(keep, runs, dropped, notes)


def apply(s: Series, q: Qualification) -> Series:
    return s.subset(q.keep)
