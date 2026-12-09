#!/usr/bin/env python3
"""Grafico de acompanhamento a partir do CSV do uart_monitor.py (item 3 do checklist).
Uso:  python plot_csv.py ARQUIVO.csv [--out figura.png] [--show]
Mostra: slack estimado (ns) ao longo das medicoes, histograma da leitura (passos), e flags/perdas."""
import argparse, csv, statistics as st
import matplotlib
ap = argparse.ArgumentParser(); ap.add_argument("csv"); ap.add_argument("--out"); ap.add_argument("--show", action="store_true")
a = ap.parse_args()
if not a.show:
    matplotlib.use("Agg")
import matplotlib.pyplot as plt
rows = [r for r in csv.DictReader(open(a.csv, newline="", encoding="utf-8")) if r.get("heartbeat", "0") != "1" and r["valid"] == "1"]
for r in rows:                       # CSV --compat-csv: nao tem a coluna 'count' (e dut_slack)
    r.setdefault("count", r.get("dut_slack", ""))
rows = [r for r in rows if r["count"] != ""]
if not rows:
    raise SystemExit("sem medicoes validas no CSV")
cnt = [int(r["count"]) for r in rows]; sl = [float(r["slack_ns"]) for r in rows]
lost = int(rows[-1]["lost_packets"]); n = len(rows)
bad = sum(1 for r in rows if r["step_err"] != "0" or r["pll_lost"] == "1" or r["sat_hi"] == "1" or r["out_of_range"] == "1")
fig, ax = plt.subplots(1, 3, figsize=(15, 4.2))
ax[0].plot(range(n), sl, lw=.6); ax[0].set_xlabel("medicao #"); ax[0].set_ylabel("slack estimado (ns)")
ax[0].set_title("Slack estimado = contagem x passo")
lo, hi = min(cnt), max(cnt); bins = range(lo, hi + 2)
ax[1].bar([b for b in range(lo, hi + 1)], [cnt.count(b) for b in range(lo, hi + 1)], width=.8)
ax[1].set_xticks(list(range(lo, hi + 1))); ax[1].set_xlabel("leitura (passos de 96,15 ps)"); ax[1].set_ylabel("ocorrencias")
ax[1].set_title(f"media {st.mean(cnt):.2f}  sigma {st.pstdev(cnt):.2f} passos ({st.pstdev(cnt)*96.154:.0f} ps)")
ax[2].axis("off")
txt = (f"medicoes validas: {n}\npacotes perdidos (seq): {lost}\nmedicoes com aviso: {bad}\n"
       f"alarme=1 em {sum(r['alarm']=='1' for r in rows)}/{n}\nlock=1 em {sum(r['lock']=='1' for r in rows)}/{n}\n"
       f"calibrado em {sum(r['calibrated']=='1' for r in rows)}/{n}\nTSD (nucleo): reservado, 0")
ax[2].text(0, .9, txt, va="top", family="monospace", fontsize=11); ax[2].set_title("Resumo")
fig.tight_layout()
out = a.out or a.csv.rsplit(".", 1)[0] + ".png"
fig.savefig(out, dpi=130); print("salvo:", out)
if a.show:
    plt.show()
