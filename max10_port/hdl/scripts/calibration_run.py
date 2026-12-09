#!/usr/bin/env python3
"""Itens 1.2 e 1.4 do checklist, NA PLACA.

1.2  Alarme x calibracao: varia o deslocamento do catcher C (clk2_phase_shift do aging_pll.v e C_PS do topo) e o DUT (N inversores).
     Esperado: com atraso d > C a leitura NAO muda com C e vale (valid=1, sat_hi=0); com d < C a leitura satura em
     SAT_K=(T-C)/passo e e MARCADA (sat_hi=1, valid=0).
1.4  Repetibilidade: o mesmo .sof reprogramado varias vezes deve dar a mesma leitura (politica "um .sof por campanha").

Compila cada variante (PIN_MODE=1), programa, le os pacotes brutos da ESP32 em modo PONTE e decodifica com uart_monitor.py.
aging_pll.v e o .qsf sao SEMPRE restaurados. Uso (em max10_port/hdl, Quartus e programas de serial FECHADOS):
  python scripts/calibration_run.py --quartus-bin "C:\\altera_lite\\25.1std\\quartus\\bin64" [--port COM5]
"""
import argparse, os, re, shutil, subprocess, sys, time, statistics as st

HDL = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, os.path.join(HDL, "..", "host"))
sys.path.insert(0, os.path.dirname(__file__))
import dut_size_run as D            # exe, run, find_port, slack_slow85
import uart_monitor as U

T_PS, STEP = 200000, 96.154
# (rotulo, N inversores, C_ps, esperado)  esperado: "valido" | "satura" | "limite"
VARIANTS = [("N50_C5000", 50, 5000, "valido"), ("N50_C10000", 50, 10000, "valido"),
            ("N10_C2500", 10, 2500, "valido"), ("N10_C5000", 10, 5000, "limite"), ("N10_C10000", 10, 10000, "satura")]
K_REF = {50: 1840.1}                # medido na placa (dut_size_run, C=2500, PIN_MODE=1)


def k_ref(n):
    return K_REF.get(n, (197.711 - 0.4127 * n) / (STEP / 1000))   # regressao do item 1.3


def sat_k(c):
    return ((T_PS - c) * 1000 + 48077) // 96154


def read_frames(port, seconds):
    import serial
    buf, frames, total, tr = bytearray(), [], 0, U.SeqTracker()
    with serial.Serial(port, 115200, timeout=0.3) as ser:
        ser.reset_input_buffer(); t0 = time.time()
        while time.time() - t0 < seconds:
            d = ser.read(256)
            if d:
                total += len(d); buf.extend(d); fr, _ = U.parse_frames(buf)
                frames += [tr.update(f) for f in fr]
    print(f"      bytes recebidos: {total}, pacotes decodificados: {len(frames)}", flush=True)
    return frames


def stats(frames):
    fr = [f for f in frames if not f.get("heartbeat")][200:] or [f for f in frames if not f.get("heartbeat")]
    if not fr:
        return None
    c = [f["count"] for f in fr]
    return dict(n=len(fr), mean=st.mean(c), sigma=st.pstdev(c), kmin=min(c), kmax=max(c),
                valid=sum(f["valid"] for f in fr) / len(fr), sat=sum(f["sat_hi"] for f in fr) / len(fr),
                oor=sum(f["out_of_range"] for f in fr) / len(fr), lost=fr[-1]["lost_packets"], serr=max(f["step_err"] for f in fr))


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--quartus-bin", required=True); ap.add_argument("--port", default="")
    ap.add_argument("--cable", default="USB-Blaster [USB-0]"); ap.add_argument("--seconds", type=float, default=10)
    ap.add_argument("--repeats", type=int, default=3, help="reprogramacoes do mesmo .sof (item 1.4)")
    a = ap.parse_args()
    sh, pgm = D.exe(a.quartus_bin, "quartus_sh"), D.exe(a.quartus_bin, "quartus_pgm")
    port = D.find_port(a.port); print("Porta da ESP32:", port, flush=True)
    out = os.path.join(HDL, "output_files", "calibration"); os.makedirs(out, exist_ok=True)
    qsf, pll = os.path.join(HDL, "max10_aging_top.qsf"), os.path.join(HDL, "aging_pll.v")
    q0, p0 = open(qsf, "rb").read(), open(pll, "rb").read()
    eol = "\r\n" if b"\r\n" in q0 else "\n"
    res, sofs = [], {}
    try:
        for lab, n, c, exp in VARIANTS:
            t = q0.decode("utf-8", "replace").replace("\r\n", "\n")
            if not t.endswith("\n"): t += "\n"
            t += f"# >>> CAL (temporario) >>>\nset_parameter -name CHAIN_STAGES {n}\nset_parameter -name CHAIN_PIN_MODE 1\nset_parameter -name C_PS {c}\n# <<< CAL <<<\n"
            open(qsf, "wb").write(t.replace("\n", eol).encode("utf-8"))
            ptxt = p0.decode("utf-8", "replace")
            new, k = re.subn(r'(altpll_component\.clk2_phase_shift\s*=\s*)"\d+"', r'\g<1>"%d"' % c, ptxt)
            assert k == 1, "clk2_phase_shift nao encontrado em aging_pll.v"
            open(pll, "wb").write(new.encode("utf-8"))
            print(f"[{lab}] compilando (N={n}, C={c} ps) ...", flush=True)
            if D.run([sh, "--flow", "compile", "max10_aging_port", "-c", "max10_aging_top"], os.path.join(out, f"compile_{lab}.log")) != 0:
                sys.exit(f"ERRO: compilacao {lab} falhou (veja output_files/calibration/compile_{lab}.log)")
            sof = os.path.join(out, lab + ".sof")
            shutil.copyfile(os.path.join(HDL, "output_files", "max10_aging_top.sof"), sof); sofs[lab] = sof
            shutil.copyfile(os.path.join(HDL, "output_files", "max10_aging_top.sta.summary"), os.path.join(out, lab + ".sta.summary"))
    finally:
        open(qsf, "wb").write(q0); open(pll, "wb").write(p0); print("aging_pll.v e .qsf restaurados.", flush=True)

    def program_and_read(lab):
        if D.run([pgm, "-c", a.cable, "-m", "jtag", "-o", f"p;{sofs[lab]}"], os.path.join(out, f"pgm_{lab}.log")) != 0:
            return None
        time.sleep(5); return stats(read_frames(port, a.seconds))

    for lab, n, c, exp in VARIANTS:
        print(f"[{lab}] programando e medindo ...", flush=True)
        s = program_and_read(lab); res.append((lab, n, c, exp, s)); print("      ", s, flush=True)
    first = VARIANTS[0][0]; rep = []
    for i in range(a.repeats):
        print(f"[repeticao {i + 1}/{a.repeats}] reprogramando {first} ...", flush=True)
        rep.append(program_and_read(first))

    L = ["Itens 1.2 e 1.4 (PIN_MODE=1, T=200 ns, N = inversores, C = catcher)", "",
         "variante      N    C(ns)  esperado  k_ref  SAT_K    k_med  sigma  min  max  valido  sat_hi  perd  step_err  veredito"]
    allok = True
    for lab, n, c, exp, s in res:
        if s is None:
            L.append(f"{lab:12s} {n:3d}  {c/1000:5.1f}  {exp:8s}  sem leitura"); allok = False; continue
        kr, sk = k_ref(n), sat_k(c)
        if exp == "valido":
            ok = abs(s["mean"] - kr) <= 12 and s["valid"] > 0.99 and s["sat"] < 0.01
        elif exp == "satura":
            ok = s["sat"] > 0.99 and s["valid"] < 0.01 and abs(s["mean"] - sk) <= 6
        else:
            ok = True
        allok &= ok
        L.append(f"{lab:12s} {n:3d}  {c/1000:5.1f}  {exp:8s} {kr:6.1f} {sk:6d} {s['mean']:8.2f} {s['sigma']:6.2f} {s['kmin']:4d} {s['kmax']:4d}  {s['valid']:6.2f}  {s['sat']:6.2f} {s['lost']:5d} {s['serr']:8d}  "
                 + ("OK" if ok else "DIVERGE") + (" (informativo)" if exp == "limite" else ""))
    L += ["", "Item 1.4: mesmo .sof (%s) reprogramado %d vezes:" % (first, len(rep))]
    ms = [r["mean"] for r in rep if r]
    for i, r in enumerate(rep): L.append(f"  repeticao {i+1}: " + ("sem leitura" if not r else f"media={r['mean']:.2f} sigma={r['sigma']:.2f} min={r['kmin']} max={r['kmax']}"))
    if res[0][4] and ms:
        ms = [res[0][4]["mean"]] + ms
        L.append(f"  medias: {', '.join(f'{m:.2f}' for m in ms)}  -> dispersao entre reprogramacoes = {(max(ms)-min(ms))*STEP:.0f} ps")
    L += ["", "RESULTADO GERAL: " + ("TODAS as variantes conforme o esperado" if allok else "HA DIVERGENCIAS (veja acima)")]
    txt = "\n".join(L); print("\n" + txt)
    open(os.path.join(out, "resultado.txt"), "w", encoding="utf-8").write(txt + "\n")
    print("\nATENCAO: a placa ficou com o ultimo build de teste. Recompile o projeto normal e regrave.")


if __name__ == "__main__":
    main()
