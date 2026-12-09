#!/usr/bin/env python3
"""
Trava o POSICIONAMENTO do sensor (cadeia de 50 LUTs, XOR, FF_sys, FF_ps,
FF_alarm, launch) usando o build que voce ja compilou como referencia.
Receita do relatorio de revisao, item C8, automatizada:

  1. quartus_cdb <proj> -c <rev> --back_annotate=lc   (le a posicao real das celulas)
  2. filtra SO a hierarquia do sensor (o comando acima grava ~570 atribuicoes)
  3. salva em src/constraints/sensor_placement.qsf (com comentarios)
  4. aplica no .qsf do projeto dentro de um bloco marcado (idempotente) e
     remove as 3 atribuicoes LAB antigas desses mesmos nos
  5. restaura o .qsf original ANTES de aplicar (o back_annotate nunca deixa lixo)

Uso (dentro de max10_port/hdl, depois de COMPILAR o projeto uma vez):
    python scripts/extract_sensor_placement.py
    python scripts/extract_sensor_placement.py --quartus-bin "C:\\altera_lite\\25.1std\\quartus\\bin64"
    python scripts/extract_sensor_placement.py --dry-run      # so mostra, nao altera o .qsf

Depois: RECOMPILE e confira com  python scripts/sta_chain_delay.py
"""
import argparse, glob, os, re, shutil, subprocess, sys

HERE = os.path.dirname(os.path.abspath(__file__))
HDL = os.path.dirname(HERE)
BEGIN = "# >>> BEGIN sensor placement (gerado por scripts/extract_sensor_placement.py) >>>"
END = "# <<< END sensor placement <<<"

SENSOR_RE = re.compile(r"critical_path_chain|u_critical_path|aging_sensor_core|u_aging_sensor")
LAUNCH_RE = re.compile(r"^launch(~.*)?$")
LOC_RE = re.compile(r'^\s*set_location_assignment\s+(\S+)\s+-to\s+(.+?)\s*$')
XY_RE = re.compile(r"X(\d+)_Y(\d+)_N(\d+)")


def find_cdb(bin_dir):
    exe = "quartus_cdb.exe" if os.name == "nt" else "quartus_cdb"
    if bin_dir:
        p = os.path.join(bin_dir, exe)
        if os.path.isfile(p):
            return p
        sys.exit(f"ERRO: {p} nao existe. Confira --quartus-bin.")
    p = shutil.which("quartus_cdb")
    if p:
        return p
    pats = [r"C:\intelFPGA_lite\*\quartus\bin64\quartus_cdb.exe",
            r"C:\altera_lite\*\quartus\bin64\quartus_cdb.exe",
            r"C:\intelFPGA\*\quartus\bin64\quartus_cdb.exe",
            os.path.expanduser("~/intelFPGA_lite/*/quartus/bin/quartus_cdb")]
    for pat in pats:
        hits = sorted(glob.glob(pat))
        if hits:
            return hits[-1]
    sys.exit("ERRO: quartus_cdb nao encontrado. Use --quartus-bin <pasta bin64 do Quartus>.")


def eol_of(data):
    return b"\r\n" if b"\r\n" in data else b"\n"


def node_of(raw):
    return raw.strip().strip('"')


def is_sensor(node):
    return bool(SENSOR_RE.search(node) or LAUNCH_RE.match(node))


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--project", default="max10_aging_port")
    ap.add_argument("--revision", default="max10_aging_top")
    ap.add_argument("--quartus-bin", help="pasta do quartus_cdb (ex.: C:\\altera_lite\\25.1std\\quartus\\bin64)")
    ap.add_argument("--num-stages", type=int, default=50)
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--force", action="store_true", help="aplica mesmo com contagem de celulas inesperada")
    a = ap.parse_args()

    os.chdir(HDL)
    qsf_path = f"{a.revision}.qsf"
    fit = os.path.join("output_files", f"{a.revision}.fit.rpt")
    if not os.path.isfile(qsf_path):
        sys.exit(f"ERRO: {qsf_path} nao encontrado em {HDL}")
    if not os.path.isfile(fit):
        sys.exit(f"ERRO: {fit} nao existe. COMPILE o projeto (Processing > Start Compilation) antes.")
    cdb = find_cdb(a.quartus_bin)

    original = open(qsf_path, "rb").read()
    backup = qsf_path + ".before_back_annotate"
    open(backup, "wb").write(original)
    print(f"[1/5] back_annotate com {cdb}")
    try:
        r = subprocess.run([cdb, a.project, "-c", a.revision, "--back_annotate=lc"],
                           capture_output=True, text=True)
        annotated = open(qsf_path, "rb").read()
    finally:
        open(qsf_path, "wb").write(original)       # SEMPRE restaura o .qsf
    if r.returncode != 0:
        print(r.stdout[-1500:], r.stderr[-1500:])
        sys.exit("ERRO: quartus_cdb falhou (o .qsf foi restaurado). Mande a mensagem acima.")
    os.remove(backup)
    print("      .qsf restaurado ao estado original")

    text = annotated.decode("utf-8", "replace").replace("\r\n", "\n")
    found = []                                      # (loc, node)
    for line in text.split("\n"):
        m = LOC_RE.match(line)
        if not m or m.group(1).startswith("PIN_"):
            continue
        node = node_of(m.group(2))
        if is_sensor(node):
            found.append((m.group(1), node))
    # Um no pode aparecer mais de uma vez (ex.: a atribuicao LAB antiga + a nova por
    # celula). Fica a posicao POR CELULA (LCCOMB_/FF_...); LAB_ so se for a unica.
    best, order = {}, []
    for loc, node in found:
        if node not in best:
            order.append(node); best[node] = loc
        elif best[node].startswith("LAB_") and not loc.startswith("LAB_"):
            best[node] = loc
        elif not loc.startswith("LAB_"):
            best[node] = loc
    found = [(best[n], n) for n in order]
    only_lab = [n for l, n in found if l.startswith("LAB_")]
    if only_lab:
        print(f"AVISO: {len(only_lab)} no(s) do sensor so tem posicao de LAB (nao de celula): "
              + ", ".join(n.split('|')[-1] for n in only_lab[:5]))

    chain = [(l, n) for l, n in found if "inv_stage" in n]
    regs = {k: [(l, n) for l, n in found if n.split("|")[-1].startswith(k)]
            for k in ("ff_sys_clk_q", "ff_psclk_q", "ff_alarm_q", "launch")}
    print(f"[2/5] atribuicoes do sensor encontradas: {len(found)} (de {text.count('set_location_assignment')} no total)")
    print(f"      celulas da cadeia: {len(chain)} (esperado {a.num_stages})")
    for k, v in regs.items():
        print(f"      {k}: {v[0][0] if v else 'NAO ENCONTRADO'}")
    problems = []
    if len(chain) != a.num_stages:
        problems.append(f"cadeia com {len(chain)} celulas (esperado {a.num_stages})")
    for k, v in regs.items():
        if not v:
            problems.append(f"{k} sem posicao")
    if problems and not a.force:
        sys.exit("ERRO: " + "; ".join(problems) + ".\n      Nada foi alterado. Mande a saida acima ou use --force.")

    # sys x ps no mesmo LAB? (relatorio C8 item 3)
    def lab(v):
        m = XY_RE.search(v[0][0]) if v else None
        return (m.group(1), m.group(2)) if m else None
    if lab(regs["ff_sys_clk_q"]) and lab(regs["ff_psclk_q"]):
        same = lab(regs["ff_sys_clk_q"]) == lab(regs["ff_psclk_q"])
        print(f"[3/5] FF_sys e FF_ps no mesmo LAB: {'SIM' if same else 'NAO (X,Y: %s vs %s)' % (lab(regs['ff_sys_clk_q']), lab(regs['ff_psclk_q']))}")

    # arquivo proprio
    os.makedirs(os.path.join("src", "constraints"), exist_ok=True)
    body = [BEGIN,
            "# Posicao das celulas do sensor, extraida de um build de referencia.",
            "# Justificativa: o atraso da cadeia (a grandeza medida) depende do posicionamento;",
            "# sem isto, qualquer mudanca em outro modulo desloca o atraso em ns (relatorio C8).",
            "# So a hierarquia do sensor e travada; o resto do projeto continua livre.",
            "# Para regenerar: compile e rode  python scripts/extract_sensor_placement.py"]
    def emit(title, items):
        body.append(f"# --- {title}")
        for loc, node in items:
            body.append(f'set_location_assignment {loc} -to "{node}"')
    emit("launch (registrador de lancamento)", regs["launch"])
    emit("cadeia de %d inversores (LUTs)" % len(chain), chain)
    rest = [(l, n) for l, n in found if (l, n) not in chain and not LAUNCH_RE.match(n)]
    emit("FF_sys, FF_ps, FF_alarm e demais celulas do nucleo", rest)
    body.append(END)
    block = "\n".join(body) + "\n"
    with open(os.path.join("src", "constraints", "sensor_placement.qsf"), "w", newline="") as f:
        f.write(block)
    print("[4/5] gravado src/constraints/sensor_placement.qsf")

    if a.dry_run:
        print("[5/5] --dry-run: .qsf NAO foi alterado")
        return

    eol = eol_of(original)
    cur = original.decode("utf-8", "replace").replace("\r\n", "\n")
    cur = re.sub(re.escape(BEGIN) + r".*?" + re.escape(END) + r"\n?", "", cur, flags=re.S)
    removed = 0
    out = []
    for line in cur.split("\n"):
        m = LOC_RE.match(line)
        if m and m.group(1).startswith("LAB_") and is_sensor(node_of(m.group(2))):
            removed += 1
            continue
        out.append(line)
    cur = "\n".join(out)
    if not cur.endswith("\n"):
        cur += "\n"                                  # QSF da GUI pode nao terminar com quebra de linha
    cur += block
    shutil.copyfile(qsf_path, qsf_path + ".before_sensor_placement") if not os.path.exists(qsf_path + ".before_sensor_placement") else None
    open(qsf_path, "wb").write(cur.replace("\n", "\r\n" if eol == b"\r\n" else "\n").encode("utf-8"))
    print(f"[5/5] {qsf_path} atualizado: bloco de {len(found)} atribuicoes; {removed} atribuicao(oes) LAB antiga(s) removida(s)")
    print("      Backup do .qsf anterior: " + qsf_path + ".before_sensor_placement (nao versionar)")
    print("PROXIMO PASSO: recompile e rode  python scripts/sta_chain_delay.py")


if __name__ == "__main__":
    main()
