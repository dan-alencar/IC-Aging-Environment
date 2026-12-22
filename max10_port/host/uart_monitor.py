#!/usr/bin/env python3
"""
Monitor UART do sensor de aging (MAX10 / DE10-Lite) - pacote v2 (C7).

Pacote de 15 bytes, little-endian, 115200 8N1 (detalhes em docs/telemetry_v2.md):
    0-1   0xA5 0x5A         sincronismo
    2     versao = 2
    3-4   seq  (u16)        medidas concluidas desde o reset (avanca 1 por medida)
    5-6   count (u16)       slack_count (numero de passos de fase)
    7     flags             b0 valid  b1 sat_hi  b2 fora_de_faixa(timeout|at_origin)
                            b3 alarm  b4 lock    b5 pll_lost  b6 calibrated  b7 =0
    8     step_err (u8)     passos sem queda de phasedone observada (satura em 255)
    9-10  STEP_PS (u16)     passo de fase em centesimos de ps (9615 = 96,15 ps)
    11-12 TSD (u16)         temperatura do nucleo: codigo do ADC x 16 (0 = sem leitura)
    13-14 CRC16-Modbus (poly 0xA001, init 0xFFFF) sobre os bytes 0..12

Um pacote por medida + um pacote de "heartbeat" a cada 1 s (mesma seq).
So use 'count' quando valid=1.  Perda de pacote = salto na seq.

Uso:
    python uart_monitor.py --selftest          # testa o decodificador, sem placa
    python uart_monitor.py --simulate 20       # gera 20 pacotes simulados e decodifica (sem placa)
    python uart_monitor.py COM5                # Windows
    python uart_monitor.py /dev/ttyUSB0        # Linux
    python uart_monitor.py COM5 --csv log.csv  # grava tambem em CSV
    python uart_monitor.py COM5 --csv log.csv --compat-csv   # CSV no formato do pipeline do Artix-7 (metadata em log.csv.meta.txt)
    python uart_monitor.py COM5 --live --csv log.csv   # janela AO VIVO (grafico, flags, taxa, perdas) + CSV
    python uart_monitor.py --live --demo       # a mesma janela com dados simulados, sem placa

Requer: pip install pyserial   (so para ler a porta; --selftest/--simulate nao precisam)
"""

import argparse
import csv
import random
import struct
import sys
from datetime import datetime

SYNC = b"\xA5\x5A"
FRAME_LEN = 15
VERSION = 2
FLAG_NAMES = ["valid", "sat_hi", "out_of_range", "alarm", "lock", "pll_lost", "calibrated"]
CSV_HEADER = ["timestamp", "seq", "count", "slack_ns", "valid", "sat_hi", "out_of_range",
              "alarm", "lock", "pll_lost", "calibrated", "step_err", "step_ps", "tsd",
              "lost_packets", "heartbeat"]


# (temperatura C, codigo do ADC): MAX 10 ADC User Guide, Temperature Measurement Code Conversion
TSD_TABLE = [(20, 3688), (25, 3677), (30, 3666), (35, 3656), (40, 3643), (45, 3636), (50, 3625), (55, 3610), (60, 3595), (65, 3590), (70, 3576), (75, 3561), (80, 3550), (85, 3542)]


def tsd_to_c(tsd):
    """Codigo x 16 -> graus C (interpolado; extrapola fora de 20-85 C). None se nao ha leitura."""
    if not tsd:
        return None
    c = tsd / 16.0
    for (t0, c0), (t1, c1) in zip(TSD_TABLE, TSD_TABLE[1:]):
        if c >= c1 or t1 == TSD_TABLE[-1][0]:
            return t0 + (c0 - c) * (t1 - t0) / (c0 - c1)


def crc16_modbus(data):
    crc = 0xFFFF
    for b in data:
        crc ^= b
        for _ in range(8):
            crc = (crc >> 1) ^ 0xA001 if crc & 1 else crc >> 1
    return crc


def build_frame(seq, count, flags, step_err=0, step_x100=9615, tsd=0):
    body = SYNC + struct.pack("<BHHBBHH", VERSION, seq & 0xFFFF, count & 0xFFFF,
                              flags & 0xFF, step_err & 0xFF, step_x100 & 0xFFFF, tsd & 0xFFFF)
    return bytearray(body + struct.pack("<H", crc16_modbus(body)))


def parse_frames(buf):
    """Extrai pacotes validos de 'buf' (bytearray). Devolve (pacotes, bytes_descartados).

    Falso sincronismo ou CRC errado: descarta so 1 byte e procura o proximo A5 5A.
    Versao diferente de 2: o pacote e descartado e contado (nao se tenta interpretar).
    """
    frames, discarded = [], 0
    while True:
        idx = buf.find(SYNC)
        if idx < 0:
            keep = 1 if buf and buf[-1] == SYNC[0] else 0     # pode ser o inicio de um sincronismo
            discarded += len(buf) - keep
            del buf[:len(buf) - keep]
            break
        if idx > 0:
            discarded += idx
            del buf[:idx]
        if len(buf) < FRAME_LEN:
            break
        if crc16_modbus(buf[:13]) != (buf[13] | buf[14] << 8) or buf[2] != VERSION:
            discarded += 1
            del buf[:1]
            continue
        _, _, ver, seq, count, fl, serr, stp, tsd, _ = struct.unpack("<BBBHHBBHHH", bytes(buf[:FRAME_LEN]))
        f = {"seq": seq, "count": count, "step_err": serr, "step_ps": stp / 100.0, "tsd": tsd}
        for i, n in enumerate(FLAG_NAMES):
            f[n] = (fl >> i) & 1
        frames.append(f)
        del buf[:FRAME_LEN]
    return frames, discarded


class SeqTracker:
    """Conta pacotes perdidos pela seq e marca heartbeats (seq repetida)."""
    def __init__(self):
        self.last = None
        self.lost = 0

    def update(self, f):
        hb = 0
        if self.last is not None:
            d = (f["seq"] - self.last) & 0xFFFF
            if d == 0:
                hb = 1
            elif d > 1:
                self.lost += d - 1
        self.last = f["seq"]
        f["heartbeat"] = hb
        f["lost_packets"] = self.lost
        return f

# Formato compativel com o pipeline do Artix-7 (App_*/logger.py): mesmas 9 primeiras colunas, na mesma ordem.
# oven_*/psu_*/dut_volt ficam vazios (a MAX10 nao mede); dut_slack = contagem (k) quando a leitura e valida.
# As colunas extras da MAX10 vem DEPOIS, entao leitores por nome/posicao das 9 primeiras continuam funcionando.
COMPAT_HEADER = ["time_sec", "oven_temp_c", "oven_setpoint_c", "oven_output_pct", "psu_voltage_v",
                 "psu_current_a", "dut_temp_c", "dut_slack", "dut_volt",
                 "seq", "valid", "sat_hi", "out_of_range", "alarm", "lock", "pll_lost", "calibrated",
                 "step_err", "step_ps", "slack_ns", "lost_packets", "tsd"]


def compat_row(t_sec, f):
    """Linha no formato compativel com o Artix. t_sec = segundos desde o inicio da captura."""
    valid = f["valid"] and not f["out_of_range"]
    return [f"{t_sec:.3f}", "", "", "", "", "", f"{tsd_to_c(f['tsd']):.2f}" if f["tsd"] else "",
            f["count"] if valid else "", "",
            f["seq"], f["valid"], f["sat_hi"], f["out_of_range"], f["alarm"], f["lock"], f["pll_lost"],
            f["calibrated"], f["step_err"], f"{f['step_ps']:.2f}", f"{f['count'] * f['step_ps'] / 1000:.3f}",
            f["lost_packets"], f["tsd"]]


def git_hash():
    import subprocess, os
    try:
        here = os.path.dirname(os.path.abspath(__file__))
        h = subprocess.run(["git", "-C", here, "rev-parse", "--short", "HEAD"], capture_output=True, text=True, timeout=5).stdout.strip()
        d = subprocess.run(["git", "-C", here, "status", "--porcelain", "--", ".."], capture_output=True, text=True, timeout=5).stdout.strip()
        return (h or "desconhecido") + ("-dirty" if d else "")
    except Exception:
        return "desconhecido"


def write_meta(csv_path, port, baud, extra=""):
    """Metadata da captura num arquivo AO LADO do CSV (o CSV fica limpo para o pipeline)."""
    path = csv_path + ".meta.txt"
    with open(path, "a", encoding="utf-8") as m:
        m.write(f"inicio:      {datetime.now().isoformat(timespec='seconds')}\n")
        m.write(f"porta/baud:  {port} / {baud}\n")
        m.write("formato:     compat (colunas do Artix + extras MAX10); dut_slack = contagem k\n")
        m.write(f"passo (ps):  96.154 nominal (o valor real de cada leitura esta na coluna step_ps)\n")
        m.write(f"git (host):  {git_hash()}\n")
        if extra:
            m.write(extra + "\n")
        m.write("\n")
    return path


def fmt(f):
    n = f["count"]
    warn = [k for k in ("sat_hi", "out_of_range", "pll_lost") if f[k]]
    if not f["valid"]:
        warn.insert(0, "INVALIDO")
    if f["step_err"]:
        warn.append(f"step_err={f['step_err']}")
    if not f["lock"]:
        warn.append("sem_lock")
    return (f"seq={f['seq']} count={n} (0x{n:04X}) = {n * f['step_ps'] / 1000:.2f} ns | "
            + (f"T={tsd_to_c(f['tsd']):.1f} C | " if f.get("tsd") else "") +
            f"valid={f['valid']} alarm={f['alarm']} calibrated={f['calibrated']} lock={f['lock']}"
            + (" | HB" if f.get("heartbeat") else "")
            + (f" | perdidos={f['lost_packets']}" if f.get("lost_packets") else "")
            + (f" | ATENCAO: {', '.join(warn)}" if warn else ""))


def csv_row(ts, f):
    return [ts, f["seq"], f["count"], f"{f['count'] * f['step_ps'] / 1000:.3f}", f["valid"], f["sat_hi"],
            f["out_of_range"], f["alarm"], f["lock"], f["pll_lost"], f["calibrated"], f["step_err"],
            f"{f['step_ps']:.2f}", f["tsd"], f["lost_packets"], f["heartbeat"]]


def selftest():
    ok = True

    def check(name, cond):
        nonlocal ok
        print(f"  [{'OK' if cond else 'FALHA'}] {name}")
        ok = ok and cond

    print("Autoteste do decodificador v2:")
    # CRC: vetor padrao CRC-16/MODBUS de "123456789" = 0x4B37
    check("CRC16-Modbus('123456789') = 0x4B37", crc16_modbus(b"123456789") == 0x4B37)

    # pacote REAL gerado pelo RTL na simulacao (max10_top_tb, atraso 17,4 ns, terceiro pacote)
    RTL = bytes.fromhex("a55a0201006c0751008f2500004bc9")
    fr, _ = parse_frames(bytearray(RTL))
    check("pacote do RTL: seq=1 count=1900 valid lock calibrated, STEP=96,15 ps",
          len(fr) == 1 and fr[0]["seq"] == 1 and fr[0]["count"] == 1900 and fr[0]["valid"] == 1
          and fr[0]["lock"] == 1 and fr[0]["calibrated"] == 1
          and fr[0]["step_ps"] == 96.15 and fr[0]["step_err"] == 0)
    print("     ", fmt(SeqTracker().update(fr[0])))
    _f = SeqTracker().update(fr[0])
    check("slack em ns: 1900 x 96,15 ps = 182,69 ns (texto e CSV; step_ps ja vem em ps)",
          "= 182.69 ns" in fmt(_f) and csv_row("t", _f)[3] == "182.685")
    check("build_frame reproduz byte a byte o pacote do RTL",
          build_frame(1, 1900, 0b01010001, 0, 9615) == bytearray.fromhex("a55a0201006c0751008f2500004bc9"))

    # erro de bit unico em qualquer byte e detectado
    bad = 0
    for i in range(FRAME_LEN):
        for b in range(8):
            p = bytearray(RTL); p[i] ^= 1 << b
            fr, _ = parse_frames(p)
            bad += len(fr)
    check("nenhum erro de 1 bit (120 casos) e aceito", bad == 0)

    # lixo + 2 pacotes + sincronismo falso dentro dos dados
    buf = bytearray(b"\x12\x34\xA5") + build_frame(5, 0xA55A, 0x41) + build_frame(6, 1900, 0x41)
    fr, disc = parse_frames(buf)
    check("lixo descartado; A5 5A dentro dos dados (count=0xA55A) nao quebra", len(fr) == 2 and fr[0]["count"] == 0xA55A)

    check("temperatura: codigo 3666,0 -> 30,0 C; 3542 -> 85 C; 0 -> sem leitura",
          tsd_to_c(3666 * 16) == 30.0 and tsd_to_c(3542 * 16) == 85.0 and tsd_to_c(0) is None)

    # pacote em pedacos
    p = build_frame(7, 1234, 0x41)
    buf = bytearray(p[:6]); a, _ = parse_frames(buf); buf.extend(p[6:]); b, _ = parse_frames(buf)
    check("pacote incompleto espera o resto", len(a) == 0 and len(b) == 1)

    # versao diferente
    p = build_frame(1, 1, 0x41); p[2] = 3
    p[13:15] = struct.pack("<H", crc16_modbus(p[:13]))
    fr, _ = parse_frames(p)
    check("versao != 2 e descartada", len(fr) == 0)

    # seq: perda e heartbeat
    t = SeqTracker()
    out = [t.update(f) for f in parse_frames(bytearray(b"".join(
        bytes(build_frame(s, 100, 0x41)) for s in (10, 11, 11, 14, 15))))[0]]
    check("seq: 12 e 13 perdidos (2) e heartbeat detectado", t.lost == 2 and out[2]["heartbeat"] == 1)
    check("seq: volta de 65535 para 0 nao conta perda", (lambda t: [t.update({"seq": s}) for s in (65535, 0)] and t.lost == 0)(SeqTracker()))

    # flags
    fr, _ = parse_frames(build_frame(1, 0, 0b00100100, 3))
    check("flags: out_of_range+pll_lost, valid=0, step_err=3 avisados",
          fr[0]["out_of_range"] == 1 and fr[0]["pll_lost"] == 1 and fr[0]["valid"] == 0
          and "INVALIDO" in fmt(SeqTracker().update(fr[0])) and "step_err=3" in fmt(fr[0]))

    # CSV compativel com o Artix
    fv, _ = parse_frames(build_frame(5, 1900, 0b01010001))          # valid, lock, calibrated
    r = compat_row(1.5, SeqTracker().update(fv[0]))
    check("compat: 9 primeiras colunas do Artix; dut_slack=1900; oven/psu/volt vazios",
          COMPAT_HEADER[:9] == ["time_sec", "oven_temp_c", "oven_setpoint_c", "oven_output_pct", "psu_voltage_v",
                                "psu_current_a", "dut_temp_c", "dut_slack", "dut_volt"]
          and len(r) == len(COMPAT_HEADER) and r[0] == "1.500" and r[7] == 1900 and r[1:6] == [""] * 5 and r[8] == "")
    fs, _ = parse_frames(build_frame(6, 2054, 0b00000010))          # sat_hi, valid=0
    r2 = compat_row(2.0, SeqTracker().update(fs[0]))
    check("compat: leitura invalida/saturada deixa dut_slack vazio e mantem sat_hi", r2[7] == "" and r2[COMPAT_HEADER.index("sat_hi")] == 1)

    print("Resultado:", "tudo OK" if ok else "HOUVE FALHAS")
    return 0 if ok else 1


def simulate(n, csv_path, compat=False):
    """Gera n pacotes (com ruido, uma perda, um heartbeat e um byte corrompido) e decodifica."""
    random.seed(1)
    raw = bytearray()
    seq = 0
    for i in range(n):
        seq += 1
        if i == n // 2:
            seq += 1                                    # um pacote perdido
        p = build_frame(seq, 1900 + random.randint(-2, 2), 0x51)
        if i == n // 3:
            p[8] ^= 0x10                                # corrompe 1 byte -> CRC rejeita
        raw += p
        if i == 3:
            raw += build_frame(seq, 1900, 0x51)         # heartbeat (seq repetida)
    buf, tr = raw, SeqTracker()
    frames, disc = parse_frames(buf)
    w = fh = None
    if csv_path:
        fh = open(csv_path, "w", newline="", encoding="utf-8"); w = csv.writer(fh); w.writerow(COMPAT_HEADER if compat else CSV_HEADER)
        if compat:
            write_meta(csv_path, "simulado", 0)
    for k, f in enumerate(frames):
        tr.update(f)
        print(fmt(f))
        if w and compat:
            if not f["heartbeat"]:
                w.writerow(compat_row(k * 0.00417, f))
        elif w:
            w.writerow(csv_row("simulado", f))
    if fh:
        fh.close()
    print(f"-- {len(frames)} pacotes validos, {disc} bytes descartados, {tr.lost} pacote(s) perdido(s) pela seq")
    return 0


def run(port, baud, csv_path, compat=False):
    try:
        import serial
    except ImportError:
        sys.exit("Falta o pyserial. Instale com:  pip install pyserial")
    try:
        ser = serial.Serial(port, baud, timeout=1)
    except serial.SerialException as e:
        sys.exit(f"Nao consegui abrir {port}: {e}")
    w = fh = None
    if csv_path:
        fh = open(csv_path, "a", newline="", encoding="utf-8")
        w = csv.writer(fh)
        if fh.tell() == 0:
            w.writerow(COMPAT_HEADER if compat else CSV_HEADER)
        if compat:
            write_meta(csv_path, port, baud)
    t_start = datetime.now()
    print(f"Lendo {port} a {baud} baud (Ctrl+C para parar)...")
    buf, tr = bytearray(), SeqTracker()
    total = good = bad = 0
    last = datetime.now()
    try:
        while True:
            data = ser.read(64)
            if data:
                total += len(data)
                buf.extend(data)
                frames, disc = parse_frames(buf)
                bad += disc
                for f in frames:
                    good += 1
                    tr.update(f)
                    ts = datetime.now().isoformat(timespec="milliseconds")
                    print(ts, fmt(f))
                    if w and compat:
                        if not f["heartbeat"]:
                            w.writerow(compat_row((datetime.now() - t_start).total_seconds(), f)); fh.flush()
                    elif w:
                        w.writerow(csv_row(ts, f)); fh.flush()
            elif (datetime.now() - last).total_seconds() >= 3:
                print(f"(sem dados ha 3 s; bytes recebidos: {total}, pacotes ok: {good}, bytes descartados: {bad})")
                last = datetime.now()
    except KeyboardInterrupt:
        print(f"\nEncerrado. pacotes ok={good} bytes descartados={bad} perdidos pela seq={tr.lost}")
    finally:
        ser.close()
        if fh:
            fh.close()


def live(port, baud, csv_path, demo=False, seconds=0.0, png=None, window_s=30.0, compat=False):
    """Janela ao vivo (item 3.3): slack ao longo do tempo, histograma da leitura, flags, taxa e perdas.
    Le a serial numa thread e grava o CSV ao mesmo tempo (so um programa na porta).
    demo=True usa dados simulados (sem placa). seconds/png: encerra sozinho e salva um instantaneo (teste sem janela)."""
    import collections, threading, time
    import matplotlib
    if png:
        matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    lock = threading.Lock()
    pts = collections.deque(maxlen=60000)          # (t, count, slack_ns)
    st = {"last": None, "total": 0, "ok": 0, "bad": 0, "t_last": None, "lost": 0, "hb": 0, "err": None}
    stop = threading.Event()
    t0 = time.time()
    w = fh = None
    if csv_path:
        fh = open(csv_path, "a", newline="", encoding="utf-8"); w = csv.writer(fh)
        if fh.tell() == 0:
            w.writerow(COMPAT_HEADER if compat else CSV_HEADER)
        if compat:
            write_meta(csv_path, port or "demo", baud)

    def consume(frames, disc, tr):
        now = time.time()
        with lock:
            st["bad"] += disc
            for f in frames:
                tr.update(f); st["ok"] += 1; st["lost"] = tr.lost
                st["last"], st["t_last"] = f, now
                if f.get("heartbeat"):
                    st["hb"] += 1
                else:
                    pts.append((now - t0, f["count"], f["count"] * f["step_ps"] / 1000.0))
                if w and compat:
                    if not f.get("heartbeat"):
                        w.writerow(compat_row(now - t0, f))
                elif w:
                    w.writerow(csv_row(datetime.now().isoformat(timespec="milliseconds"), f))
        if fh:
            fh.flush()

    def reader():
        tr, buf = SeqTracker(), bytearray()
        try:
            if demo:
                random.seed(3); seq = 0; nxt = time.time()
                while not stop.is_set():
                    raw = bytearray()
                    for _ in range(12):
                        seq += 1
                        if random.random() < 0.002:
                            seq += 1                                  # perda simulada
                        raw += build_frame(seq, 1870 + (1 if random.random() < 0.07 else 0), 0x59)
                    buf.extend(raw); fr, disc = parse_frames(buf); consume(fr, disc, tr)
                    nxt += 0.052; time.sleep(max(0.0, nxt - time.time()))
            else:
                import serial
                ser = serial.Serial(port, baud, timeout=0.2)
                while not stop.is_set():
                    d = ser.read(256)
                    if d:
                        with lock:
                            st["total"] += len(d)
                        buf.extend(d); fr, disc = parse_frames(buf); consume(fr, disc, tr)
                ser.close()
        except Exception as e:                                         # porta ocupada, cabo solto etc.
            with lock:
                st["err"] = f"{type(e).__name__}: {e}"

    th = threading.Thread(target=reader, daemon=True); th.start()

    fig = plt.figure(figsize=(14, 6.5), constrained_layout=True)
    gs = fig.add_gridspec(2, 3, height_ratios=[3, 2])
    ax1 = fig.add_subplot(gs[0, :2]); ax2 = fig.add_subplot(gs[1, :2]); ax3 = fig.add_subplot(gs[:, 2]); ax3.axis("off")
    fig.suptitle("Sensor de envelhecimento (MAX10) - ao vivo" + ("  [DEMONSTRACAO: dados simulados]" if demo else f"  [{port}]"))
    dots, = ax1.plot([], [], ".", ms=2, alpha=.35, label="cada medida"); line, = ax1.plot([], [], lw=1.6, color="C3", label="media de 50 medidas"); ax1.legend(loc="upper left", fontsize=8); ax1.set_ylabel("slack estimado (ns)"); ax1.set_xlabel("segundos atras"); ax1.grid(alpha=.3)
    txt = ax3.text(0, 1, "", va="top", family="monospace", fontsize=10)

    def update(_=None):
        now = time.time() - t0
        with lock:
            data = [x for x in list(pts)[-8000:] if now - x[0] <= window_s]
            last, s = st["last"], dict(st)
        if data:
            xs = [x[0] - now for x in data]; ys = [x[2] for x in data]
            dots.set_data(xs, ys)
            k = 50; ma = [sum(ys[max(0, i - k + 1):i + 1]) / len(ys[max(0, i - k + 1):i + 1]) for i in range(len(ys))] if len(ys) < 3000 else ys
            line.set_data(xs, ma); ax1.set_xlim(-window_s, 0)
            lo, hi = min(ys), max(ys); pad = max(0.05, (hi - lo) * 0.3); ax1.set_ylim(lo - pad, hi + pad)
            cs = [x[1] for x in data[-2000:]]; ax2.clear()
            a, b = min(cs), max(cs); ax2.bar(range(a, b + 1), [cs.count(k) for k in range(a, b + 1)], width=.8)
            ax2.set_xticks(range(a, b + 1)); ax2.set_xlabel("leitura (passos)"); ax2.set_ylabel("ocorrencias (ultimas 2000)")
            mean = sum(cs) / len(cs); sig = (sum((c - mean) ** 2 for c in cs) / len(cs)) ** 0.5
            ax2.set_title(f"media {mean:.2f}  sigma {sig:.2f} passos ({sig * 96.154:.0f} ps)", fontsize=9)
        L = []
        if s["err"]:
            import textwrap; L += ["ERRO NA SERIAL:"] + textwrap.wrap(s["err"], 40) + ["(porta ocupada? cabo solto?)", ""]
        if last:
            idle = time.time() - s["t_last"]
            n = last["count"]; slack = n * last["step_ps"] / 1000.0
            L += [f"seq      {last['seq']}", f"count    {n} (0x{n:04X})", f"slack    {slack:.2f} ns", f"passo    {last['step_ps']:.2f} ps", ""]
            for k in ("valid", "lock", "calibrated", "alarm"):
                L.append(f"{k:11s}{'sim' if last[k] else 'NAO'}")
            alerts = [k for k in ("sat_hi", "out_of_range", "pll_lost") if last[k]] + (["step_err=%d" % last["step_err"]] if last["step_err"] else [])
            L += ["", "AVISOS: " + (", ".join(alerts) if alerts else "nenhum")]
            L += ["", f"pacotes ok     {s['ok']}", f"perdidos (seq) {s['lost']}", f"bytes descart. {s['bad']}", f"heartbeats     {s['hb']}",
                  f"taxa media     {s['ok'] / max(1e-3, time.time() - t0):.0f} pac/s", f"T nucleo       {tsd_to_c(last['tsd']):.1f} C" if last["tsd"] else "T nucleo       sem leitura"]
            if idle > 2:
                L += ["", f"*** SEM DADOS HA {idle:.0f} s ***"]
        elif not s["err"]:
            L += ["aguardando pacotes...", f"bytes recebidos: {s['total']}", "", "(sem bytes: confira o cabo,", "a ESP32 em modo ponte e a porta)"]
        txt.set_text("\n".join(L))

    try:
        if png:
            end = time.time() + max(seconds, 1.0)
            while time.time() < end:
                time.sleep(0.25)
            update(); fig.savefig(png, dpi=110); print("salvo:", png)
        else:
            from matplotlib.animation import FuncAnimation
            _anim = FuncAnimation(fig, update, interval=250, cache_frame_data=False)
            if seconds:
                fig.canvas.new_timer(interval=int(seconds * 1000)).start()
            plt.show()
    finally:
        stop.set(); th.join(timeout=1.5)
        if fh:
            fh.close()
        print(f"Encerrado. pacotes ok={st['ok']} perdidos={st['lost']} bytes descartados={st['bad']}")
    return 0


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("port", nargs="?", help="porta serial, ex.: COM5 ou /dev/ttyUSB0")
    ap.add_argument("--baud", type=int, default=115200)
    ap.add_argument("--csv", help="arquivo CSV para registrar as leituras")
    ap.add_argument("--live", action="store_true", help="janela ao vivo (grafico, flags, taxa, perdas); grava o --csv ao mesmo tempo")
    ap.add_argument("--demo", action="store_true", help="com --live: usa dados simulados, sem placa")
    ap.add_argument("--seconds", type=float, default=0.0, help="com --live --png: duracao do instantaneo")
    ap.add_argument("--png", help="com --live: nao abre janela; salva um instantaneo apos --seconds")
    ap.add_argument("--compat-csv", action="store_true",
                    help="CSV no formato do pipeline do Artix-7 (time_sec,oven_*,psu_*,dut_temp_c,dut_slack,dut_volt + extras MAX10); metadata em <csv>.meta.txt; sem heartbeats")
    ap.add_argument("--selftest", action="store_true", help="testa o decodificador sem a placa")
    ap.add_argument("--simulate", type=int, metavar="N", help="decodifica N pacotes simulados (sem a placa)")
    a = ap.parse_args()
    if a.selftest:
        sys.exit(selftest())
    if a.simulate:
        sys.exit(simulate(a.simulate, a.csv, a.compat_csv))
    if a.live:
        if not a.port and not a.demo:
            ap.error("informe a porta serial (ou use --demo)")
        sys.exit(live(a.port, a.baud, a.csv, a.demo, a.seconds, a.png, compat=a.compat_csv))
    if not a.port:
        ap.error("informe a porta serial (ou use --selftest / --simulate N)")
    run(a.port, a.baud, a.csv, a.compat_csv)


if __name__ == "__main__":
    main()
