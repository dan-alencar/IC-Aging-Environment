#!/usr/bin/env python3
"""
Compara o ROTEAMENTO da cadeia do sensor entre compilacoes (relatorio C8).

Entrada: relatorios de caminho do Timing Analyzer (report_timing -detail full_path, corner Slow 85C) do
caminho launch -> FF_sys, um por build (gerados por c8_sweep.py via report_chain_path.tcl).
Para cada build extrai, estagio a estagio: posicao da LUT, PINO de entrada usado (dataa..datad),
atraso de interconexao (IC = roteamento) e atraso da celula. Depois compara com o build de referencia:

  * dispersao do atraso total (criterio do relatorio: < passo/4 = 24,04 ps);
  * posicao das 50 LUTs: igual entre builds?
  * de onde vem a diferenca: troca de POSICAO, troca de PINO (a celula tem atraso diferente por pino)
    ou so ROTA (mesma posicao e mesmo pino, IC diferente).

Uso:
    python scripts/c8_compare.py output_files/sweep            # pasta com path_*.txt (ou subpastas)
    python scripts/c8_compare.py a.txt b.txt c.txt [--ref a] [--csv saida.csv]
"""
import argparse, csv, glob, os, re, sys
from collections import Counter

STEP_PS = 96.154
STAGE_IC_RE = re.compile(r"gen_inv_stage\[(\d+)\]\.inv_stage\|(data[abcd])\s*$")
STAGE_OUT_RE = re.compile(r"gen_inv_stage\[(\d+)\]\.inv_stage\|combout\s*$")


def parse_path(path):
    """Devolve dict: label, slack, data_delay, model, stages{idx:{pin,ic,cell,loc,rf}}, head, tail."""
    txt = open(path, encoding="utf-8", errors="replace").read().splitlines()
    res = {"file": path, "stages": {}, "model": "", "slack": None, "data_delay": None}
    for i, ln in enumerate(txt):
        if ln.startswith("Delay Model:") and i + 1 < len(txt):
            res["model"] = txt[i + 1].strip()
            break
    # linha do "Summary of Paths": primeira com 'launch' e numeros
    for ln in txt:
        if ln.startswith(";") and "Data Delay" not in ln:
            c = [x.strip() for x in ln.strip().strip(";").split(";")]
            if len(c) >= 8 and re.fullmatch(r"-?\d+\.\d+", c[0]) and re.fullmatch(r"\d+\.\d+", c[-1]):
                res["slack"], res["data_delay"] = float(c[0]), float(c[-1])
                break
    inside = data = False
    cur = None
    head = tail = 0.0
    last_stage = -1
    for ln in txt:
        if "Data Arrival Path" in ln:
            inside = True
            continue
        if "Data Required Path" in ln:
            inside = False          # a partir daqui e o caminho do clock de captura: nao entra na soma
            continue
        if not inside or not ln.startswith(";"):
            continue
        c = [x.strip() for x in ln.strip().strip(";").split(";")]
        if len(c) < 7:
            continue
        if c[6] == "data path":
            data = True
            continue
        if not data or c[3] not in ("IC", "CELL", "uTco"):
            continue
        incr, typ, loc, el = float(c[1]), c[3], c[5], c[6]
        m = STAGE_IC_RE.search(el)
        if typ == "IC" and m:
            cur = int(m.group(1))
            res["stages"][cur] = {"pin": m.group(2), "ic": incr, "ic_rf": c[2], "cell": None, "loc": loc, "rf": ""}
            continue
        m = STAGE_OUT_RE.search(el)
        if typ == "CELL" and m:
            s = res["stages"][int(m.group(1))]
            s["cell"], s["rf"] = incr, c[2]
            last_stage = max(last_stage, int(m.group(1)))
            continue
        if last_stage < 0:
            head += incr
        else:
            tail += incr
    res["head"], res["tail"] = round(head, 3), round(tail, 3)
    return res


def label_of(path):
    b = os.path.basename(path)
    m = re.match(r"path_(.+)\.txt$", b)
    if m:
        return m.group(1)
    if b.endswith(".txt") and os.path.basename(os.path.dirname(path)):
        stem = b[:-4]
        return stem
    return b


def collect(paths):
    files = []
    for p in paths:
        if os.path.isdir(p):
            files += sorted(glob.glob(os.path.join(p, "**", "path_*.txt"), recursive=True))
        else:
            files.append(p)
    return files


def analyze(builds, ref_label=None, limit_ps=STEP_PS / 4):
    """builds: lista de dicts de parse_path (com 'label'). Devolve (linhas_texto, linhas_csv, veredito)."""
    ref = next((b for b in builds if b["label"] == ref_label), builds[0])
    out = []
    P = out.append
    n = len(ref["stages"])
    P(f"Builds comparados: {len(builds)}   referencia: {ref['label']}   estagios por cadeia: {n}")
    models = sorted({b["model"] for b in builds})
    P(f"Modelo de atraso: {', '.join(models)}")
    if any("Slow 1200mV 85C" not in m for m in models):
        P("AVISO: nem todos os relatorios sao do corner Slow 1200mV 85C; a comparacao perde o sentido.")
    P("")
    P(f"{'build':<14}{'atraso(ns)':>11}{'IC(ns)':>9}{'celula(ns)':>11}{'cab+cauda':>10}   pinos a/b/c/d      LUTs fora do lugar")
    csvrows = [["build", "data_delay_ns", "ic_ns", "cell_ns", "head_tail_ns", "pin_a", "pin_b", "pin_c", "pin_d",
                "stages_loc_diff", "stages_pin_diff", "delta_vs_ref_ns", "delta_loc_ns", "delta_pin_ns", "delta_route_ns"]]
    delays = []
    for b in builds:
        st = b["stages"]
        ic = sum(s["ic"] for s in st.values())
        ce = sum(s["cell"] or 0 for s in st.values())
        pins = Counter(s["pin"] for s in st.values())
        locdiff = sum(1 for k, s in st.items() if k in ref["stages"] and s["loc"] != ref["stages"][k]["loc"])
        pindiff = sum(1 for k, s in st.items() if k in ref["stages"] and s["pin"] != ref["stages"][k]["pin"])
        d_loc = d_pin = d_route = 0.0
        for k, s in st.items():
            r = ref["stages"].get(k)
            if not r:
                continue
            dd = (s["ic"] + (s["cell"] or 0)) - (r["ic"] + (r["cell"] or 0))
            if s["loc"] != r["loc"]:
                d_loc += dd
            elif s["pin"] != r["pin"]:
                d_pin += dd
            else:
                d_route += dd
        b["_m"] = dict(ic=ic, cell=ce, pins=pins, locdiff=locdiff, pindiff=pindiff, d_loc=d_loc, d_pin=d_pin, d_route=d_route,
                       d_other=(b["head"] + b["tail"]) - (ref["head"] + ref["tail"]))
        delays.append(b["data_delay"])
        P(f"{b['label']:<14}{b['data_delay']:>11.3f}{ic:>9.3f}{ce:>11.3f}{b['head'] + b['tail']:>10.3f}   "
          f"{pins['dataa']:>2}/{pins['datab']:>2}/{pins['datac']:>2}/{pins['datad']:>2}      {locdiff}")
        csvrows.append([b["label"], f"{b['data_delay']:.3f}", f"{ic:.3f}", f"{ce:.3f}", f"{b['head'] + b['tail']:.3f}",
                        pins["dataa"], pins["datab"], pins["datac"], pins["datad"], locdiff, pindiff,
                        f"{b['data_delay'] - ref['data_delay']:.3f}", f"{d_loc:.3f}", f"{d_pin:.3f}", f"{d_route:.3f}"])
    spread_ps = (max(delays) - min(delays)) * 1000
    P("")
    P("De onde vem a diferenca de cada build em relacao a referencia (ns; soma = diferenca do atraso total):")
    P(f"{'build':<14}{'total':>8}{'posicao':>9}{'pino':>8}{'so rota':>9}{'cab+cauda':>10}   estagios com pino trocado")
    for b in builds:
        m = b["_m"]
        P(f"{b['label']:<14}{b['data_delay'] - ref['data_delay']:>8.3f}{m['d_loc']:>9.3f}{m['d_pin']:>8.3f}{m['d_route']:>9.3f}"
          f"{m['d_other']:>10.3f}   {m['pindiff']}/{n}")
    P("  posicao = LUT mudou de lugar; pino = mesma LUT, outro pino de entrada (celula e IC mudam);")
    P("  so rota = mesma LUT e mesmo pino, IC diferente (o que o Lite nao deixa travar).")
    # atraso medio da celula por pino
    acc = {}
    for b in builds:
        for s in b["stages"].values():
            if s["cell"] is not None:
                acc.setdefault((s["pin"], s["rf"]), []).append(s["cell"])
    P("")
    P("Atraso da celula por pino (media nos estagios de todos os builds; RF = borda de saida):")
    for pin in ("dataa", "datab", "datac", "datad"):
        parts = []
        for rf in ("RF", "FR", "RR", "FF"):
            v = acc.get((pin, rf))
            if v:
                parts.append(f"{rf}: {sum(v) / len(v):.3f} ns (n={len(v)})")
        P(f"  {pin}: " + ("   ".join(parts) if parts else "nao usado"))
    P("")
    P(f"DISPERSAO do atraso total: {spread_ps:.1f} ps  (maximo - minimo; limite do relatorio: {limit_ps:.1f} ps = passo/4)")
    all_same_loc = all(b["_m"]["locdiff"] == 0 for b in builds)
    P(f"POSICAO das {n} LUTs identica em todos os builds: {'SIM' if all_same_loc else 'NAO'}")
    verdict = spread_ps < limit_ps and all_same_loc
    P("CRITERIO C8 (posicao igual e dispersao < passo/4): " + ("ATENDIDO" if verdict else "NAO ATENDIDO"))
    return out, csvrows, verdict


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("inputs", nargs="+", help="pasta(s) com path_*.txt ou os arquivos")
    ap.add_argument("--ref", help="rotulo do build de referencia (padrao: o primeiro)")
    ap.add_argument("--csv")
    ap.add_argument("--limit-ps", type=float, default=STEP_PS / 4)
    a = ap.parse_args(argv)
    files = collect(a.inputs)
    if len(files) < 2:
        sys.exit("ERRO: preciso de pelo menos 2 relatorios de caminho (path_*.txt).")
    builds = []
    for f in files:
        b = parse_path(f)
        b["label"] = label_of(f)
        if b["data_delay"] is None or not b["stages"]:
            sys.exit(f"ERRO: {f} nao parece um relatorio 'report_timing -detail full_path' do sensor.")
        builds.append(b)
    lines, rows, ok = analyze(builds, a.ref, a.limit_ps)
    print("\n".join(lines))
    if a.csv:
        with open(a.csv, "w", newline="", encoding="utf-8") as fh:
            csv.writer(fh).writerows(rows)
        print(f"\nCSV: {a.csv}")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
