#!/usr/bin/env python3
"""M1a validation on simulated data: coverage of the 95 % intervals of the primary
(floor-widened) and of the state-space estimator, agreement rate, model-check pass rate and
detection times, over B simulated runs (simulate.burnin: flicker matched to the floor plus a
known linear drift; PID-214's floor 0.25 cnt and drift -18.3 m cnt/h by default).

    python3 analysis/croc_burnin/validate_m1a.py --runs 100            # the README numbers
    python3 analysis/croc_burnin/validate_m1a.py --runs 100 --no-extend # without the floor extension
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from croc_burnin import drift as DR           # noqa: E402
from croc_burnin import noise as N            # noqa: E402
from croc_burnin import regress as RG         # noqa: E402
from croc_burnin import simulate as SIM       # noqa: E402
from croc_burnin import statespace as SS      # noqa: E402


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--runs", type=int, default=100)
    ap.add_argument("--first-seed", type=int, default=0)
    ap.add_argument("--floor", type=float, default=0.25)
    ap.add_argument("--beta", type=float, default=-0.0183)
    ap.add_argument("--baseline-h", type=float, default=48.0)
    ap.add_argument("--stress-h", type=float, default=214.0)
    ap.add_argument("-K", type=int, default=SS.K_DEFAULT)
    ap.add_argument("--no-extend", action="store_true", help="fit the noise model without the flat-floor extension")
    a = ap.parse_args(argv)
    rows = []
    for seed in range(a.first_seed, a.first_seed + a.runs):
        b, s, tr = SIM.burnin(a.floor, a.beta, a.baseline_h, a.stress_h, seed=seed)
        r = RG.primary_residual(s)["residual"]
        p = N.hdev_profile(s.t, r)
        d = DR.drift_summary(s.t, r, p["floor"], p["plateau"])
        ss = SS.estimate(b, s, K=a.K, extend_floor=not a.no_extend)
        ag = SS.agreement(d, ss)
        rows.append((d["beta"], d["lo"], d["hi"], d["lo_floor"], d["hi_floor"], ss.beta, ss.lo, ss.hi,
                     ss.white_ok, ag["agree"], ss.t_detect_h, d["t_min_floor"], p["floor"]))
    o = np.array(rows, float)
    tb = a.beta
    cov = lambda i, j: float(np.mean((o[:, i] <= tb) & (tb <= o[:, j])))     # noqa: E731
    print(f"{a.runs} runs, floor {a.floor} cnt, drift {1000 * a.beta:.1f} m cnt/h, baseline {a.baseline_h:g} h, "
          f"stress {a.stress_h:g} h, K = {a.K}, floor extension {'off' if a.no_extend else 'on'}")
    print(f"  measured floor: median {np.median(o[:, 12]):.3f} cnt")
    print(f"  95 % coverage: primary HAC {cov(1, 2):.2f}, primary floor-widened {cov(3, 4):.2f}, M1a {cov(6, 7):.2f}")
    print(f"  spread of the estimates (m cnt/h): primary {1000 * o[:, 0].std():.2f}, M1a {1000 * o[:, 5].std():.2f}; "
          f"mean standard error: floor-widened {1000 * np.mean((o[:, 4] - o[:, 3]) / 3.92):.2f}, "
          f"M1a {1000 * np.mean((o[:, 7] - o[:, 6]) / 3.92):.2f}")
    print(f"  M1a model check passes: {o[:, 8].mean():.2f}; agreement with the primary: {o[:, 9].mean():.2f}")
    print(f"  detection: M1a median {np.nanmedian(o[:, 10]):.0f} h; floor rule median {np.median(o[:, 11]):.0f} h")
    return 0


if __name__ == "__main__":
    sys.exit(main())
