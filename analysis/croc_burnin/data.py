"""Loading burn-in logs into one shape, whatever bench wrote them.

A `Series` is one measured channel (a slack/edge in sensor counts) with its timebase, the
regressors the primary correction may use (die temperature, SYSMON/XADC VCCINT, the local
ring oscillator), the channels that may only appear in the sensitivity table (supply
voltage and current, oven air, board-oscillator offset), the oven setpoint, the run phase,
per-sample quality flags, a reference and a null channel when the payload has them, and the
board/host clock pair for the oscillator check (M8).

Two sources are read:
  - App_Nexys / App_2Nexys CSVs (`#` header, then time_sec, oven_*, psu_*, dut_temp_c,
    dut_slack, dut_volt), the logs behind the D&T 2027 paper (data/campaigns/);
  - fbs session folders written by App_DT_Monitor (fbs SPEC §9.4): summary.csv, one row per
    second, and <board>_AGING_WINDOW.csv / <board>_AGING_CHAIN.csv for the window records.
    A future platform EVENT message (methodology M7) is read from <board>_EVENT.csv when it
    exists.

Everything here is plain numpy, so the analysis runs in the fbs .venv without scipy.
"""
from __future__ import annotations

import csv
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional, Sequence

import numpy as np

# AgingFlags bits (protocol/messages.icaging.yaml) that disqualify a window (methodology
# ic_aging_burnin.md §6: NO_ALARM, STUCK, LOCK_LOST, PARTIAL)
AGING_BAD_FLAGS = (1 << 0) | (1 << 2) | (1 << 3) | (1 << 5)
AGING_MEASURE_WINDOW = 1 << 4


@dataclass
class Event:
    t: float            # s, on the series' timebase
    kind: str           # "setpoint", "phase", "flag", "board", "operator", ...
    text: str = ""


@dataclass
class Series:
    name: str
    t: np.ndarray                                   # s from the first sample, host clock
    y: np.ndarray                                   # the measured channel (counts)
    regs: Dict[str, np.ndarray] = field(default_factory=dict)    # tj, vccint, ro
    sens: Dict[str, np.ndarray] = field(default_factory=dict)    # psu_v, psu_i, oven_air, ...
    setpoint: Optional[np.ndarray] = None
    phase: Optional[np.ndarray] = None              # str per sample, or None
    bad: Optional[np.ndarray] = None                # True = disqualified sample
    ref: Optional[tuple] = None                     # (t, y) of the reference channel
    null: Optional[tuple] = None                    # (t, y) of the null channel
    clock: Optional[tuple] = None                   # (t_host_s, t_board_ms), absolute
    events: List[Event] = field(default_factory=list)
    meta: Dict[str, object] = field(default_factory=dict)

    def __post_init__(self):
        n = len(self.t)
        if self.bad is None:
            self.bad = np.zeros(n, bool)
        for d in (self.regs, self.sens):
            for k, v in d.items():
                if len(v) != n:
                    raise ValueError(f"{self.name}: column {k} has {len(v)} samples, expected {n}")

    @property
    def dt(self) -> float:
        return float(np.median(np.diff(self.t))) if len(self.t) > 1 else float("nan")

    @property
    def duration_h(self) -> float:
        return float((self.t[-1] - self.t[0]) / 3600.0) if len(self.t) > 1 else 0.0

    def subset(self, m: np.ndarray) -> "Series":
        """The samples where m is True (events and side channels are kept as they are)."""
        return Series(self.name, self.t[m], self.y[m], {k: v[m] for k, v in self.regs.items()},
                      {k: v[m] for k, v in self.sens.items()},
                      None if self.setpoint is None else self.setpoint[m],
                      None if self.phase is None else self.phase[m], self.bad[m],
                      self.ref, self.null, self.clock, list(self.events), dict(self.meta))


# --------------------------------------------------------------------------- helpers
def _rows(path: Path) -> List[dict]:
    with open(path, encoding="utf-8", errors="replace") as f:
        return list(csv.DictReader(line for line in f if line.strip() and not line.startswith("#")))


def _col(rows: Sequence[dict], key: str) -> np.ndarray:
    """A numeric column; empty or missing fields become NaN (fbs rule: empty = no data)."""
    out = np.full(len(rows), np.nan)
    for i, r in enumerate(rows):
        v = r.get(key)
        if v not in (None, ""):
            try:
                out[i] = float(v)
            except ValueError:
                pass
    return out


def setpoint_events(t: np.ndarray, sp: Optional[np.ndarray]) -> List[Event]:
    if sp is None:
        return []
    ok = np.isfinite(sp)
    idx = np.where(ok[1:] & ok[:-1] & (np.diff(sp) != 0))[0] + 1
    return [Event(float(t[i]), "setpoint", f"{sp[i - 1]:g} -> {sp[i]:g}") for i in idx]


def phase_events(t: np.ndarray, phase: Optional[np.ndarray]) -> List[Event]:
    if phase is None or not len(phase):
        return []
    idx = [i for i in range(1, len(phase)) if phase[i] != phase[i - 1]]
    return [Event(float(t[i]), "phase", f"{phase[i - 1]} -> {phase[i]}") for i in idx]


# --------------------------------------------------------------- App_Nexys CSV logs
def load_app_csv(path, name: Optional[str] = None) -> Series:
    """An App_Nexys-format CSV (D&T 2027 PID logs). Samples where the DUT link was down
    (slack, temperature or voltage <= 0, the app's placeholder) are dropped, as in the paper.
    Regressors: tj = dut_temp_c (XADC), vccint = dut_volt (XADC). Sensitivity channels:
    psu_v, psu_i, oven_air."""
    path = Path(path)
    rows = _rows(path)
    t = _col(rows, "time_sec")
    S, T, V = _col(rows, "dut_slack"), _col(rows, "dut_temp_c"), _col(rows, "dut_volt")
    extra = {k: _col(rows, c) for k, c in (("psu_v", "psu_voltage_v"), ("psu_i", "psu_current_a"),
                                          ("oven_air", "oven_temp_c"), ("setpoint", "oven_setpoint_c"))}
    finite = np.isfinite(t) & np.isfinite(S) & np.isfinite(T) & np.isfinite(V)
    for v in extra.values():
        if np.isfinite(v).any():
            finite &= np.isfinite(v)
    ok = finite & (S > 0) & (T > 0) & (V > 0)
    n_raw, n_drop = int(finite.sum()), int((finite & ~ok).sum())
    t, S, T, V = t[ok], S[ok], T[ok], V[ok]
    extra = {k: v[ok] for k, v in extra.items()}
    sp = extra.pop("setpoint") if np.isfinite(extra["setpoint"]).any() else None
    t0 = float(t[0])
    s = Series(name or path.stem, t - t0, S, {"tj": T, "vccint": V},
               {k: v for k, v in extra.items() if np.isfinite(v).any()}, sp,
               meta={"source": str(path), "format": "app_csv", "n_raw": n_raw, "n_dropout": n_drop,
                     "thermometer": "XADC (7-series)"})
    s.events = setpoint_events(s.t, sp)
    return s


# ------------------------------------------------------------- fbs session folders
def load_session(folder, board: str = "A", channel: str = "chain0", slack: str = "mean",
                 phase: str = "") -> Series:
    """An fbs session (App_DT_Monitor, ic_aging.burnin). One sample per summary.csv row
    that has a window.

    channel: "chain0" (slack_mean, or the window's last sweep with slack="last"), "c1".."c8"
    (window means of the other chains), "ref" (the reference chain).
    phase: keep only rows whose run phase starts with this prefix ("" = all).
    Regressors: tj = die_temp_c, vccint = sysmon_vccint_v (both SYSMON), ro = ro0_hz (only in
    measurement windows; interpolated in time). Sensitivity: psu_v = vccint_v (PMBus
    readback), psu_i = iout_a, oven_air = oven_temp_c. The reference chain comes along as
    `ref` for the differential; the board clock from <board>_AGING_WINDOW.csv for M8."""
    folder = Path(folder)
    rows = _rows(folder / "summary.csv")
    if phase:
        rows = [r for r in rows if (r.get("phase") or "").startswith(phase)]
    p = f"{board}_"
    th = _col(rows, "t_host_s")
    if channel == "chain0" and slack == "last":
        last = {}
        wpath = folder / f"{board}_AGING_WINDOW.csv"
        for r in _rows(wpath):
            if int(float(r.get("sweeps") or 0)):
                last[int(float(r["window_id"]))] = float(r["last"])
        wid = _col(rows, p + "window_id")
        y = np.array([last.get(int(w), np.nan) if np.isfinite(w) else np.nan for w in wid])
    else:
        key = {"chain0": "slack_mean", "ref": "ref_slack_mean"}.get(channel, f"{channel}_slack_mean")
        y = _col(rows, p + key)
    T, V = _col(rows, p + "die_temp_c"), _col(rows, p + "sysmon_vccint_v")
    flags = _col(rows, p + "aging_flags")
    ro = _col(rows, p + "ro0_hz")
    ref = _col(rows, p + "ref_slack_mean")
    sens = {"psu_v": _col(rows, p + "vccint_v"), "psu_i": _col(rows, p + "iout_a"),
            "oven_air": _col(rows, "oven_temp_c")}
    sp = _col(rows, "oven_setpoint_c")
    ph = np.array([r.get("phase") or "" for r in rows], dtype=object)

    ok = np.isfinite(th) & np.isfinite(y) & np.isfinite(T) & np.isfinite(V)
    if not ok.any():
        raise ValueError(f"{folder}: no rows with {board} {channel}, die temperature and SYSMON VCCINT")
    t0 = float(th[ok][0])
    bad = np.zeros(len(rows), bool)
    fin = np.isfinite(flags)
    bad[fin] = (flags[fin].astype(np.int64) & AGING_BAD_FLAGS) != 0
    regs = {"tj": T[ok], "vccint": V[ok]}
    if np.isfinite(ro).sum() >= 2:
        m = np.isfinite(ro) & np.isfinite(th)
        regs["ro"] = np.interp(th[ok], th[m], ro[m])
    s = Series(f"{folder.name}:{board}:{channel}", th[ok] - t0, y[ok], regs,
               {k: np.where(np.isfinite(v[ok]), v[ok], np.nan) for k, v in sens.items() if np.isfinite(v[ok]).any()},
               sp[ok] if np.isfinite(sp[ok]).any() else None, ph[ok], bad[ok],
               meta={"source": str(folder), "format": "fbs_session", "board": board, "channel": channel,
                     "slack": slack, "thermometer": "SYSMON (UltraScale+), internal reference"})
    # sensitivity channels with gaps: fill by interpolation where possible, else drop the channel
    for k in list(s.sens):
        v = s.sens[k]
        m = np.isfinite(v)
        if m.sum() < 2:
            del s.sens[k]
        elif not m.all():
            s.sens[k] = np.interp(s.t, s.t[m], v[m])
    if channel != "ref":
        m = np.isfinite(ref) & np.isfinite(th)
        if m.sum() >= 2:
            s.ref = (th[m] - t0, ref[m])
    wpath = folder / f"{board}_AGING_WINDOW.csv"
    if wpath.exists():
        wr = _rows(wpath)
        h, b = _col(wr, "t_host_s"), _col(wr, "t_board_ms")
        m = np.isfinite(h) & np.isfinite(b)
        if m.sum() >= 2:
            s.clock = (h[m], b[m])
    s.events = setpoint_events(s.t, s.setpoint) + phase_events(s.t, s.phase)
    epath = folder / f"{board}_EVENT.csv"              # platform EVENT (M7), once fbs has it
    if epath.exists():
        for r in _rows(epath):
            try:
                te = float(r["t_host_s"]) - t0
            except (KeyError, ValueError):
                continue
            s.events.append(Event(te, "board", f"{r.get('source', '')} {r.get('code', '')} {r.get('value', '')}".strip()))
    s.events.sort(key=lambda e: e.t)
    return s


def from_arrays(t, y, tj=None, vccint=None, ro=None, name="series", **sens) -> Series:
    """A Series from arrays (simulation, tests). Keyword arguments become sensitivity channels."""
    t = np.asarray(t, float)
    regs = {k: np.asarray(v, float) for k, v in (("tj", tj), ("vccint", vccint), ("ro", ro)) if v is not None}
    return Series(name, t - t[0], np.asarray(y, float), regs,
                  {k: np.asarray(v, float) for k, v in sens.items() if k != "setpoint"},
                  None if sens.get("setpoint") is None else np.asarray(sens["setpoint"], float))


BRIDGE_GAP_S = 60.0     # shorter link gaps are bridged (sample-index time, as the D&T 2027 pipeline)


def contiguous_runs(t: np.ndarray, max_gap_s: Optional[float] = None) -> List[np.ndarray]:
    """Index arrays of runs without a gap longer than max_gap_s (default: the larger of
    BRIDGE_GAP_S and 3 sampling intervals). Shorter gaps are bridged: the estimators then
    treat the samples as evenly spaced, which is what the D&T 2027 pipeline does with
    PID-214's 6 s link gap at 91.4 h."""
    if len(t) == 0:
        return []
    dt = float(np.median(np.diff(t))) if len(t) > 1 else 1.0
    g = max_gap_s if max_gap_s is not None else max(BRIDGE_GAP_S, 3.0 * dt)
    br = np.where(np.diff(t) > g)[0]
    return [r for r in np.split(np.arange(len(t)), br + 1) if len(r)]


__all__ = ["Event", "Series", "load_app_csv", "load_session", "from_arrays", "contiguous_runs",
           "setpoint_events", "phase_events", "AGING_BAD_FLAGS", "AGING_MEASURE_WINDOW"]
