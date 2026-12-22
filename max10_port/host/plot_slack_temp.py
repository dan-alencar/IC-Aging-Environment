#!/usr/bin/env python3
"""Curva slack x temperatura a partir dos CSV do scripts/medir.tcl.

    python3 plot_slack_temp.py aquecendo.csv esfriando.csv --out slack_temp.png
Requer matplotlib (Ubuntu: sudo apt install python3-matplotlib)."""
import argparse, csv, os

SALTO_C = 10.0


def ler(p):
    with open(p, newline="") as fh:
        d = [(float(r["temp_nucleo_c"]), float(r["slack_ns"])) for r in csv.DictReader(fh) if r["slack_ns"]]
    # Leitura espuria do ADC: isolada, mais de SALTO_C distante da mediana das vizinhas. O CSV bruto nao e alterado.
    bons = []
    for i, x in enumerate(d):
        viz = sorted(t for t, _ in d[max(0, i - 2):i + 3])
        if abs(x[0] - viz[len(viz) // 2]) > SALTO_C:
            print(f"{p}: leitura de temperatura descartada na medida {i + 1}: {x[0]:.1f} C (isolada)")
        else:
            bons.append(x)
    return bons


def reta(pts):
    n = len(pts); mx = sum(x for x, _ in pts) / n; my = sum(y for _, y in pts) / n
    sxx = sum((x - mx) ** 2 for x, _ in pts); syy = sum((y - my) ** 2 for _, y in pts)
    sxy = sum((x - mx) * (y - my) for x, y in pts)
    if not sxx:
        return None
    a = sxy / sxx
    return a, my - a * mx, (sxy * sxy / (sxx * syy) if syy else 0.0)


ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
ap.add_argument("csv", nargs="+"); ap.add_argument("--out", default="slack_temp.png")
a = ap.parse_args()
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
fig, ax = plt.subplots(figsize=(8, 5), constrained_layout=True)
tudo = []
for p in a.csv:
    d = ler(p)
    if not d:
        print(f"{p}: sem leitura valida"); continue
    tudo += d
    ax.plot([x for x, _ in d], [y for _, y in d], ".", ms=4, alpha=.6, label=os.path.splitext(os.path.basename(p))[0])
    r = reta(d)
    print(f"{p}: {len(d)} pontos, {min(d)[0]:.1f} a {max(d)[0]:.1f} C" + (f", {r[0]*1000:+.1f} ps/C, R2={r[2]:.3f}" if r else ""))
if not tudo:
    raise SystemExit("nenhum dado valido")
r = reta(tudo)
if r:
    xs = [min(tudo)[0], max(tudo)[0]]
    ax.plot(xs, [r[0] * x + r[1] for x in xs], "k-", lw=1.2, label=f"ajuste: {r[0]*1000:+.1f} ps/°C (R² = {r[2]:.3f})")
    print(f"TOTAL: {r[0]*1000:+.1f} ps/C, R2={r[2]:.3f}")
ax.set_xlabel("temperatura do núcleo (°C)"); ax.set_ylabel("slack estimado (ns)"); ax.grid(alpha=.3); ax.legend()
fig.savefig(a.out, dpi=150); print("salvo:", a.out)
