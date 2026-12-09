#!/usr/bin/env python3
"""
C8 -- N compilacoes com mudancas FORA do sensor, e comparacao automatica do roteamento da cadeia.

Para cada build: acrescenta uma variacao temporaria no .qsf, compila (quartus_sh --flow compile),
gera o relatorio de caminho (quartus_sta -t report_chain_path.tcl) e guarda .sof, sta.summary e o relatorio.
No fim chama c8_compare.py: posicao das LUTs, pinos usados, dispersao do atraso (criterio < passo/4).
O .qsf e RESTAURADO byte a byte ao final (mesmo com Ctrl+C ou erro).

Uso (pasta max10_port/hdl):
    python scripts/c8_sweep.py --quartus-bin "C:\\altera_lite\\25.1std\\quartus\\bin64"            # 5 builds, variacao de RTL
    python scripts/c8_sweep.py --quartus-bin ... --mode seed                                      # variacao da semente do Fitter
    python scripts/c8_sweep.py --quartus-bin ... --lock off                                       # mesma coisa SEM a trava de posicao
    python scripts/c8_sweep.py --quartus-bin ... --pin-mode 1                                     # variante experimental da cadeia
    python scripts/c8_sweep.py --compare-only                                                     # so recompara o que ja foi gerado
    python scripts/c8_sweep.py --dry-run                                                          # mostra o plano, nao compila

Modos de variacao (o build 0 e SEMPRE o projeto sem alteracao):
    rtl   : set_parameter ALARM_FILTER_SAMPLES = 4(padrao),5,6,7,8  -> RTL do controlador muda, o sensor nao
    seed  : SEED = (padrao),2,3,4,5                                  -> o Fitter recomeca; testa a trava de posicao
Cada build leva alguns minutos (5 builds ~ 15 a 25 min).
"""
import argparse, os, re, shutil, subprocess, sys, time

HERE = os.path.dirname(os.path.abspath(__file__))
HDL = os.path.dirname(HERE)
sys.path.insert(0, HERE)
import c8_compare                                        # noqa: E402

MARK_B = "# >>> C8 SWEEP (temporario, c8_sweep.py) >>>"
MARK_E = "# <<< C8 SWEEP <<<"
PLACE_B = "# >>> BEGIN sensor placement"
PLACE_E = "# <<< END sensor placement <<<"


def exe(bin_dir, name):
    cands = [name + ".exe", name] if os.name == "nt" else [name]
    for c in cands:
        if bin_dir:
            p = os.path.join(bin_dir, c)
            if os.path.isfile(p):
                return p
        else:
            p = shutil.which(c)
            if p:
                return p
    sys.exit(f"ERRO: {name} nao encontrado" + (f" em {bin_dir}" if bin_dir else " no PATH (use --quartus-bin)"))


def variation(mode, i, pin_mode):
    """Linhas de .qsf acrescentadas no build i (i=0 e a base)."""
    lines = []
    if pin_mode:
        lines.append(f"set_parameter -name CHAIN_PIN_MODE {pin_mode}")
    if i > 0:
        if mode == "rtl":
            lines.append(f"set_parameter -name ALARM_FILTER_SAMPLES {4 + i}")
        else:
            lines.append(f"set_global_assignment -name SEED {i + 1}")
    return lines


def strip_lock(text):
    return re.sub(re.escape(PLACE_B) + r".*?" + re.escape(PLACE_E) + r"\n?", "", text, flags=re.S)


def run(cmd, log):
    with open(log, "w", encoding="utf-8", errors="replace") as fh:
        r = subprocess.run(cmd, cwd=HDL, stdout=fh, stderr=subprocess.STDOUT)
    return r.returncode


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--quartus-bin")
    ap.add_argument("--project", default="max10_aging_port")
    ap.add_argument("--revision", default="max10_aging_top")
    ap.add_argument("--n", type=int, default=5)
    ap.add_argument("--mode", choices=["rtl", "seed"], default="rtl")
    ap.add_argument("--lock", choices=["on", "off"], default="on", help="off: remove o bloco de posicionamento do .qsf temporario")
    ap.add_argument("--pin-mode", type=int, choices=[0, 1], default=0, help="1: CHAIN_PIN_MODE experimental (4 entradas por LUT)")
    ap.add_argument("--tag", default="", help="prefixo dos rotulos (ex.: lockoff_)")
    ap.add_argument("--out", default=os.path.join("output_files", "sweep"))
    ap.add_argument("--compare-only", action="store_true")
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args()

    out = os.path.join(HDL, a.out)
    qsf = os.path.join(HDL, f"{a.revision}.qsf")
    tag = a.tag or (("pm1_" if a.pin_mode else "") + ("lockoff_" if a.lock == "off" else "") + a.mode + "_")
    labels = [f"{tag}{i}" for i in range(a.n)]

    if a.dry_run or not a.compare_only:
        print(f"Plano: {a.n} builds, modo={a.mode}, trava={a.lock}, pin-mode={a.pin_mode}, saida={out}")
        for i, l in enumerate(labels):
            v = variation(a.mode, i, a.pin_mode)
            print(f"  {l}: " + ("; ".join(v) if v else "(projeto sem alteracao)"))
    if a.dry_run:
        return 0

    if not a.compare_only:
        sh, sta = exe(a.quartus_bin, "quartus_sh"), exe(a.quartus_bin, "quartus_sta")
        original = open(qsf, "rb").read()
        eol = "\r\n" if b"\r\n" in original else "\n"
        os.makedirs(out, exist_ok=True)
        t0 = time.time()
        try:
            for i, label in enumerate(labels):
                d = os.path.join(out, label)
                os.makedirs(d, exist_ok=True)
                text = original.decode("utf-8", "replace").replace("\r\n", "\n")
                if a.lock == "off":
                    text = strip_lock(text)
                if not text.endswith("\n"):
                    text += "\n"                              # QSF da GUI pode nao terminar com quebra de linha
                v = variation(a.mode, i, a.pin_mode)
                if v:
                    text += MARK_B + "\n" + "\n".join(v) + "\n" + MARK_E + "\n"
                open(qsf, "wb").write(text.replace("\n", eol).encode("utf-8"))
                print(f"[{i + 1}/{a.n}] {label}: compilando ({'; '.join(v) or 'sem alteracao'}) ...", flush=True)
                if run([sh, "--flow", "compile", a.project, "-c", a.revision], os.path.join(d, "compile.log")) != 0:
                    sys.exit(f"ERRO: a compilacao de {label} falhou. Veja {os.path.join(d, 'compile.log')} "
                             "(o .qsf sera restaurado).")
                if run([sta, "-t", os.path.join("scripts", "report_chain_path.tcl"), label], os.path.join(d, "sta.log")) != 0:
                    sys.exit(f"ERRO: quartus_sta falhou em {label}. Veja {os.path.join(d, 'sta.log')}.")
                of = os.path.join(HDL, "output_files")
                for src, dst in ((f"path_{label}.txt", f"path_{label}.txt"),
                                 (f"{a.revision}.sta.summary", "sta.summary"),
                                 (f"{a.revision}.sof", "build.sof")):
                    if os.path.isfile(os.path.join(of, src)):
                        shutil.copyfile(os.path.join(of, src), os.path.join(d, dst))
                if not os.path.isfile(os.path.join(d, f"path_{label}.txt")):
                    sys.exit(f"ERRO: {label}: relatorio de caminho nao foi gerado (veja sta.log).")
                print(f"      ok ({(time.time() - t0) / 60:.1f} min decorridos)", flush=True)
        finally:
            open(qsf, "wb").write(original)                  # SEMPRE restaura o .qsf
            print("      .qsf restaurado ao estado original")
        # o ultimo build deixou output_files do ultimo rotulo: o projeto volta ao normal ao recompilar

    files = c8_compare.collect([out])
    files = [f for f in files if re.search(r"path_" + re.escape(tag), os.path.basename(f))]
    if len(files) < 2:
        sys.exit("ERRO: menos de 2 relatorios para comparar.")
    builds = []
    for f in files:
        b = c8_compare.parse_path(f)
        b["label"] = c8_compare.label_of(f)
        builds.append(b)
    lines, rows, ok = c8_compare.analyze(builds)
    report = "\n".join(lines)
    print("\n" + report)
    import csv
    with open(os.path.join(out, f"{tag}comparacao.csv"), "w", newline="", encoding="utf-8") as fh:
        csv.writer(fh).writerows(rows)
    with open(os.path.join(out, f"{tag}comparacao.txt"), "w", encoding="utf-8") as fh:
        fh.write(report + "\n")
    print(f"\nSalvo em {os.path.join(a.out, tag + 'comparacao.txt')} e .csv")
    if not a.compare_only:
        print("ATENCAO: output_files/ agora tem o ULTIMO build do teste (variacao temporaria). Antes de gravar a placa para uma\n"
              "campanha, recompile o projeto normal (Processing > Start Compilation) ou use o build_0 de output_files/sweep/.")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
