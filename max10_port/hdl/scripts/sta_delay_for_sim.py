#!/usr/bin/env python3
"""
Extrai do relatorio do Timing Analyzer o atraso da cadeia e calcula os parametros da simulacao de
integracao (relatorio C5, nivel 2: "o script deve extrai-lo automaticamente do relatorio").

  atraso_cadeia = T - slack_setup(clk[0])      (corner escolhido; padrao Slow 1200mV 85C)
  STAGE_DELAY_PS = round(atraso / NUM_STAGES)  (cada LUT do modelo comportamental)
  k esperado     = floor((T - d_sim) / passo) + 1   com d_sim = NUM_STAGES * STAGE_DELAY_PS
  sat esperado   = 1 se k >= SAT_K - SAT_MARGIN (medida invalida, o RTL marca sat_hi)

Saida (uma linha, para o run_sim.sh):  STAGE_DELAY_PS=<n> EXPECT_K=<k> EXPECT_SAT=<0|1> D_NS=<atraso>
Uso:  python scripts/sta_delay_for_sim.py [--summary arquivo] [--corner "Slow 1200mV 85C"] [--delay-ns X]
"""
import argparse, os, re, sys

T_PS, STEP_X1000, C_PS, NUM_STAGES, SAT_MARGIN = 200000, 96154, 2500, 50, 2


def parse_clk0_slack(txt, corner):
    for m in re.finditer(r"Type\s*:\s*(\S.*?) Model Setup '(.*?)'\s*\nSlack\s*:\s*(-?[\d.]+)", txt):
        if m.group(1).strip() == corner and m.group(2).endswith("clk[0]"):
            return float(m.group(3))
    return None


def params(d_ns):
    stage = int(round(d_ns * 1000.0 / NUM_STAGES))
    d_sim = NUM_STAGES * stage
    k = ((T_PS - d_sim) * 1000) // STEP_X1000 + 1
    sat_k = ((T_PS - C_PS) * 1000 + STEP_X1000 // 2) // STEP_X1000
    sat = 1 if (d_sim <= C_PS or k >= sat_k - SAT_MARGIN) else 0
    return stage, k, sat


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--summary", default=os.path.join("output_files", "max10_aging_top.sta.summary"))
    ap.add_argument("--corner", default="Slow 1200mV 85C")
    ap.add_argument("--delay-ns", type=float)
    a = ap.parse_args()
    if a.delay_ns is not None:
        d = a.delay_ns
    else:
        if not os.path.isfile(a.summary):
            sys.exit(f"ERRO: {a.summary} nao encontrado (compile no Quartus antes, ou use --delay-ns).")
        sl = parse_clk0_slack(open(a.summary, encoding="utf-8", errors="replace").read(), a.corner)
        if sl is None:
            sys.exit(f"ERRO: nao achei 'Setup ... clk[0]' do corner '{a.corner}' em {a.summary}.")
        d = T_PS / 1000.0 - sl
    stage, k, sat = params(d)
    print(f"STAGE_DELAY_PS={stage} EXPECT_K={k if not sat else -1} EXPECT_SAT={sat} D_NS={d:.3f}")
