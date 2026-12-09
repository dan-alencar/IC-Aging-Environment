#!/usr/bin/env python3
"""Item 1.3 do checklist: slack de DUTs de tamanhos diferentes com o MESMO clock, medido NA PLACA.

Para cada N (numero de inversores): compila (CHAIN_STAGES=N, CHAIN_PIN_MODE=pm), le a folga do STA,
programa a DE10-Lite (quartus_pgm) e captura as linhas '[100 medidas]' da ESP32 pela porta serial.
Saida: output_files/dut_size/resultado.txt e .csv. O .qsf e SEMPRE restaurado.

Uso (em max10_port/hdl, com o Quartus FECHADO e o Serial Monitor do Arduino FECHADO):
  python scripts/dut_size_run.py --quartus-bin "C:\\altera_lite\\25.1std\\quartus\\bin64" [--stages 25 50 75 100] [--pin-mode 1] [--port COM5]
"""
import argparse, csv, os, re, shutil, subprocess, sys, time

HDL = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
MARK_B, MARK_E = "# >>> DUT SIZE (temporario, dut_size_run.py) >>>", "# <<< DUT SIZE <<<"
T_NS = 200.0
STEP_PS = 96.154


def exe(b, n):
    for c in (n + ".exe", n):
        p = os.path.join(b, c)
        if os.path.isfile(p):
            return p
    sys.exit(f"ERRO: {n} nao encontrado em {b}")


def run(cmd, log):
    with open(log, "w", encoding="utf-8", errors="replace") as fh:
        return subprocess.run(cmd, cwd=HDL, stdout=fh, stderr=subprocess.STDOUT).returncode


def find_port(want):
    import serial.tools.list_ports as lp
    ports = list(lp.comports())
    if want:
        return want
    keys = ("cp210", "ch340", "ch910", "usb-serial", "silicon labs", "usb serial", "esp32")
    for p in ports:
        if any(k in (p.description + " " + (p.manufacturer or "")).lower() for k in keys):
            return p.device
    sys.exit("ERRO: porta da ESP32 nao encontrada. Portas: " + "; ".join(f"{p.device} ({p.description})" for p in ports) + ". Use --port.")


def capture(port, seconds):
    import serial
    rx = re.compile(r"media=([\d.]+) sigma=([\d.]+).*?perdidos=(\d+) step_err=(\d+) crc_err=(\d+)")
    rows, mn, mx = [], [], []
    with serial.Serial(port, 115200, timeout=0.5) as ser:
        ser.reset_input_buffer()
        t0 = time.time()
        while time.time() - t0 < seconds:
            ln = ser.readline().decode("utf-8", "replace")
            m = rx.search(ln)
            if m:
                rows.append(tuple(float(x) for x in m.groups()))
                m2 = re.search(r"min=(\d+) max=(\d+)", ln)
                if m2:
                    mn.append(int(m2.group(1))); mx.append(int(m2.group(2)))
    return rows, mn, mx


def slack_slow85(summary):
    t = open(summary, encoding="utf-8", errors="replace").read()
    m = re.search(r"Slow 1200mV 85C Model Setup 'u_aging_pll\|altpll_component\|auto_generated\|pll1\|clk\[0\]'\s*\n\s*Slack\s*:\s*(-?[\d.]+)", t)
    return float(m.group(1)) if m else None


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--quartus-bin", required=True)
    ap.add_argument("--stages", type=int, nargs="+", default=[25, 50, 75, 100])
    ap.add_argument("--pin-mode", type=int, default=1)
    ap.add_argument("--port", default="")
    ap.add_argument("--cable", default="USB-Blaster [USB-0]")
    ap.add_argument("--capture-seconds", type=float, default=14)
    ap.add_argument("--settle", type=float, default=6)
    ap.add_argument("--project", default="max10_aging_port")
    ap.add_argument("--revision", default="max10_aging_top")
    ap.add_argument("--no-program", action="store_true")
    a = ap.parse_args()
    sh, pgm = exe(a.quartus_bin, "quartus_sh"), exe(a.quartus_bin, "quartus_pgm")
    port = None
    if not a.no_program:
        try:
            import serial  # noqa
        except ImportError:
            sys.exit("ERRO: falta pyserial. Rode: python -m pip install pyserial")
        port = find_port(a.port)
        print("Porta da ESP32:", port, flush=True)
    out = os.path.join(HDL, "output_files", "dut_size")
    os.makedirs(out, exist_ok=True)
    qsf = os.path.join(HDL, a.revision + ".qsf")
    original = open(qsf, "rb").read()
    eol = "\r\n" if b"\r\n" in original else "\n"
    results = []
    try:
        for n in a.stages:
            text = original.decode("utf-8", "replace").replace("\r\n", "\n")
            if not text.endswith("\n"):
                text += "\n"
            text += MARK_B + f"\nset_parameter -name CHAIN_STAGES {n}\nset_parameter -name CHAIN_PIN_MODE {a.pin_mode}\n" + MARK_E + "\n"
            open(qsf, "wb").write(text.replace("\n", eol).encode("utf-8"))
            print(f"[N={n}] compilando ...", flush=True)
            if run([sh, "--flow", "compile", a.project, "-c", a.revision], os.path.join(out, f"compile_{n}.log")) != 0:
                sys.exit(f"ERRO: compilacao de N={n} falhou (veja output_files/dut_size/compile_{n}.log). .qsf sera restaurado.")
            of = os.path.join(HDL, "output_files")
            sof = os.path.join(out, f"N{n}.sof")
            shutil.copyfile(os.path.join(of, a.revision + ".sof"), sof)
            shutil.copyfile(os.path.join(of, a.revision + ".sta.summary"), os.path.join(out, f"N{n}.sta.summary"))
            sl = slack_slow85(os.path.join(out, f"N{n}.sta.summary"))
            d_sta = None if sl is None else T_NS - sl
            row = {"N": n, "d_sta_ns": d_sta, "k_mean": None, "sigma": None, "k_min": None, "k_max": None, "perdidos": None, "lines": 0}
            if not a.no_program:
                print(f"[N={n}] programando e medindo ...", flush=True)
                if run([pgm, "-c", a.cable, "-m", "jtag", "-o", f"p;{sof}"], os.path.join(out, f"pgm_{n}.log")) != 0:
                    print(f"      AVISO: quartus_pgm falhou (veja pgm_{n}.log)")
                else:
                    time.sleep(a.settle)
                    rows, mn, mx = capture(port, a.capture_seconds)
                    if rows:
                        use = rows[2:] if len(rows) > 4 else rows      # descarta as 2 primeiras janelas (assentamento)
                        row.update(k_mean=sum(r[0] for r in use) / len(use), sigma=sum(r[1] for r in use) / len(use),
                                   k_min=min(mn[-len(use):]), k_max=max(mx[-len(use):]), perdidos=int(max(r[2] for r in use)), lines=len(use))
            results.append(row)
            print("      ", row, flush=True)
    finally:
        open(qsf, "wb").write(original)
        print(".qsf restaurado.")
    rep = ["Item 1.3: slack x tamanho do DUT (mesmo clock T=200 ns, catcher 2,5 ns, PIN_MODE=%d)" % a.pin_mode, "",
           "   N   d_STA(ns,85C)  k_placa(media)  sigma  min  max  perd.  folga_placa=k*96.154ps (ns)  T-folga (ns)"]
    for r in results:
        fk = None if r["k_mean"] is None else r["k_mean"] * STEP_PS / 1000
        rep.append(f"{r['N']:4d}  {r['d_sta_ns'] if r['d_sta_ns'] is not None else float('nan'):10.3f}   "
                   + ("sem leitura" if fk is None else f"{r['k_mean']:12.2f}  {r['sigma']:6.2f} {r['k_min']:4d} {r['k_max']:4d} {r['perdidos']:5d}  {fk:12.3f}  {T_NS - fk:12.3f}"))
    good = [r for r in results if r["k_mean"] is not None]
    if len(good) >= 2:
        xs = [r["N"] for r in good]; ys = [r["k_mean"] * STEP_PS / 1000 for r in good]
        mx_, my_ = sum(xs) / len(xs), sum(ys) / len(ys)
        sl = sum((x - mx_) * (y - my_) for x, y in zip(xs, ys)) / sum((x - mx_) ** 2 for x in xs)
        rep += ["", f"Regressao folga_placa(ns) = {my_ - sl * mx_:.3f} + ({sl:.4f}) * N   -> atraso por inversor na placa = {-sl * 1000:.1f} ps"]
        ss = sum((y - (my_ + sl * (x - mx_))) ** 2 for x, y in zip(xs, ys)); st = sum((y - my_) ** 2 for y in ys)
        rep.append(f"R^2 = {1 - ss / st:.5f}" if st else "")
    txt = "\n".join(rep)
    print("\n" + txt)
    open(os.path.join(out, "resultado.txt"), "w", encoding="utf-8").write(txt + "\n")
    with open(os.path.join(out, "resultado.csv"), "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=list(results[0].keys())); w.writeheader(); w.writerows(results)
    print("\nATENCAO: a placa ficou com o ultimo build de teste. Recompile o projeto normal e regrave para voltar ao validado.")


if __name__ == "__main__":
    main()
