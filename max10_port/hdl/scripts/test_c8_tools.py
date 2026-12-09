#!/usr/bin/env python3
"""Testes dos utilitarios do C8 (sem Quartus): c8_compare.py com relatorios REAIS de caminho do Timing
Analyzer (build gap50000 x gap50001 da DE10-Lite) e c8_sweep.py contra um 'Quartus' falso."""
import os, shutil, stat, subprocess, sys, tempfile
HERE = os.path.dirname(os.path.abspath(__file__))
HDL = os.path.dirname(HERE)
FIX = os.path.join(HDL, "src", "sim", "fixtures")
sys.path.insert(0, HERE)
import c8_compare

errors = []
def check(name, cond, extra=""):
    print(f"  [{'OK' if cond else 'FALHA'}] {name} {extra if not cond else ''}")
    if not cond:
        errors.append(name)

A, B = os.path.join(FIX, "path_gap50000.txt"), os.path.join(FIX, "path_gap50001.txt")
a, b = c8_compare.parse_path(A), c8_compare.parse_path(B)
a["label"], b["label"] = "a", "b"
check("parse: 50 estagios, atraso 37.034 e 31.333 ns, corner Slow 85C",
      len(a["stages"]) == 50 and a["data_delay"] == 37.034 and b["data_delay"] == 31.333 and "Slow 1200mV 85C" in a["model"])
check("parse: soma IC + celula + cabeca/cauda = atraso total",
      all(abs(sum(s["ic"] + s["cell"] for s in x["stages"].values()) + x["head"] + x["tail"] - x["data_delay"]) < 0.005 for x in (a, b)))
from collections import Counter
pa, pb = Counter(s["pin"] for s in a["stages"].values()), Counter(s["pin"] for s in b["stages"].values())
check("parse: pinos usados (a/b/c/d) = 4/16/28/2 e 7/7/20/16",
      (pa["dataa"], pa["datab"], pa["datac"], pa["datad"]) == (4, 16, 28, 2) and (pb["dataa"], pb["datab"], pb["datac"], pb["datad"]) == (7, 7, 20, 16))
lines, rows, ok = c8_compare.analyze([a, b])
m = b["_m"]
check("compare: mesma posicao das 50 LUTs, 32 estagios com pino trocado", m["locdiff"] == 0 and m["pindiff"] == 32)
check("compare: toda a diferenca (-5,701 ns) vem da troca de pino; rota e posicao = 0",
      abs(m["d_pin"] + 5.701) < 0.003 and abs(m["d_route"]) < 0.003 and abs(m["d_loc"]) < 0.003)
check("compare: criterio C8 NAO atendido (dispersao 5701 ps > 24 ps)", ok is False and any("5701" in l for l in lines))
a2 = dict(a); a2["label"] = "a2"
_, _, ok2 = c8_compare.analyze([a, a2])
check("compare: dois builds iguais -> dispersao 0 -> criterio atendido", ok2 is True)

# ---- c8_sweep contra um Quartus falso ----
tmp = tempfile.mkdtemp()
try:
    h = os.path.join(tmp, "hdl"); os.makedirs(os.path.join(h, "scripts")); os.makedirs(os.path.join(h, "output_files"))
    for f in ("c8_sweep.py", "c8_compare.py", "report_chain_path.tcl"):
        shutil.copy(os.path.join(HERE, f), os.path.join(h, "scripts", f))
    qsf_bytes = (b"set_global_assignment -name TOP_LEVEL_ENTITY max10_aging_top\r\n"
                 b"# >>> BEGIN sensor placement (gerado) >>>\r\nset_location_assignment LCCOMB_X1_Y1_N0 -to x\r\n"
                 b"# <<< END sensor placement <<<\r\nset_global_assignment -name FOO bar")   # CRLF, sem quebra final
    open(os.path.join(h, "max10_aging_top.qsf"), "wb").write(qsf_bytes)
    bindir = os.path.join(tmp, "bin"); os.makedirs(bindir)
    seen = os.path.join(tmp, "seen.log")
    open(os.path.join(bindir, "quartus_sh"), "w").write(f"""#!/usr/bin/env python3
import sys
q=open('max10_aging_top.qsf').read()
open({seen!r},'a').write('LOCK=%d | ' % ('BEGIN sensor placement' in q) + ' / '.join(l for l in q.replace('\\r','').split('\\n') if 'SWEEP' not in l and ('set_parameter' in l or 'SEED' in l)) + '\\n')
open('output_files/max10_aging_top.sta.summary','w').write('x'); open('output_files/max10_aging_top.sof','w').write('sof')
""")
    open(os.path.join(bindir, "quartus_sta"), "w").write(f"""#!/usr/bin/env python3
import sys,shutil
label=sys.argv[3]
src={A!r} if not label.endswith('_1') else {B!r}
shutil.copy(src,'output_files/path_%s.txt'%label)
""")
    for n in ("quartus_sh", "quartus_sta"):
        p = os.path.join(bindir, n); os.chmod(p, os.stat(p).st_mode | stat.S_IEXEC)
    def sweep(*extra):
        if os.path.exists(seen): os.remove(seen)
        r = subprocess.run([sys.executable, os.path.join(h, "scripts", "c8_sweep.py"), "--quartus-bin", bindir, "--n", "3", *extra],
                           capture_output=True, text=True)
        return r, (open(seen).read() if os.path.exists(seen) else "")
    r, log = sweep()
    check("sweep (rtl): 3 builds, variacoes ALARM_FILTER_SAMPLES 5 e 6 aplicadas, trava ligada",
          "ALARM_FILTER_SAMPLES 5" in log and "ALARM_FILTER_SAMPLES 6" in log and log.count("LOCK=1") == 3, log)
    check("sweep: .qsf restaurado byte a byte (CRLF, sem quebra final)", open(os.path.join(h, "max10_aging_top.qsf"), "rb").read() == qsf_bytes)
    check("sweep: compara e acusa criterio nao atendido (codigo 1) e a causa 'pino'",
          r.returncode == 1 and "NAO ATENDIDO" in r.stdout and "estagios com pino trocado" in r.stdout, r.stdout[-400:] + r.stderr[-300:])
    check("sweep: arquivos gerados (comparacao.txt/.csv, build.sof, sta.summary)",
          all(os.path.exists(os.path.join(h, "output_files", "sweep", x)) for x in
              ("rtl_comparacao.txt", "rtl_comparacao.csv", os.path.join("rtl_0", "build.sof"), os.path.join("rtl_0", "sta.summary"))))
    r, log = sweep("--mode", "seed", "--lock", "off", "--pin-mode", "1")
    check("sweep (seed, trava off, pin-mode 1): SEED 2 e 3, CHAIN_PIN_MODE 1, bloco de trava removido",
          "SEED 2" in log and "SEED 3" in log and log.count("CHAIN_PIN_MODE 1") == 3 and log.count("LOCK=0") == 3, log)
    check("sweep: .qsf restaurado de novo", open(os.path.join(h, "max10_aging_top.qsf"), "rb").read() == qsf_bytes)
    # falha de compilacao: o .qsf tambem tem que voltar
    open(os.path.join(bindir, "quartus_sh"), "w").write("#!/usr/bin/env python3\nimport sys\nsys.exit(1)\n")
    r, log = sweep()
    check("sweep: compilacao que falha para com erro e ainda restaura o .qsf",
          r.returncode != 0 and "falhou" in (r.stdout + r.stderr) and open(os.path.join(h, "max10_aging_top.qsf"), "rb").read() == qsf_bytes)
finally:
    shutil.rmtree(tmp, ignore_errors=True)

print("PASS (c8_compare com relatorios reais + c8_sweep com Quartus falso)" if not errors else f"FAIL ({len(errors)})")
sys.exit(1 if errors else 0)
