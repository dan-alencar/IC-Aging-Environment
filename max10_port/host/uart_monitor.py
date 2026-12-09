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
    11-12 TSD (u16)         reservado (temperatura do nucleo, F3): 0 por enquanto
    13-14 CRC16-Modbus (poly 0xA001, init 0xFFFF) sobre os bytes 0..12

Um pacote por medida + um pacote de "heartbeat" a cada 1 s (mesma seq).
So use 'count' quando valid=1.  Perda de pacote = salto na seq.

Uso:
    python uart_monitor.py --selftest          # testa o decodificador, sem placa
    python uart_monitor.py --simulate 20       # gera 20 pacotes simulados e decodifica (sem placa)
    python uart_monitor.py COM5                # Windows
    python uart_monitor.py /dev/ttyUSB0        # Linux
    python uart_monitor.py COM5 --csv log.csv  # grava tambem em CSV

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

    print("Resultado:", "tudo OK" if ok else "HOUVE FALHAS")
    return 0 if ok else 1


def simulate(n, csv_path):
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
        fh = open(csv_path, "w", newline="", encoding="utf-8"); w = csv.writer(fh); w.writerow(CSV_HEADER)
    for f in frames:
        tr.update(f)
        print(fmt(f))
        if w:
            w.writerow(csv_row("simulado", f))
    if fh:
        fh.close()
    print(f"-- {len(frames)} pacotes validos, {disc} bytes descartados, {tr.lost} pacote(s) perdido(s) pela seq")
    return 0


def run(port, baud, csv_path):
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
            w.writerow(CSV_HEADER)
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
                    if w:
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


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("port", nargs="?", help="porta serial, ex.: COM5 ou /dev/ttyUSB0")
    ap.add_argument("--baud", type=int, default=115200)
    ap.add_argument("--csv", help="arquivo CSV para registrar as leituras")
    ap.add_argument("--selftest", action="store_true", help="testa o decodificador sem a placa")
    ap.add_argument("--simulate", type=int, metavar="N", help="decodifica N pacotes simulados (sem a placa)")
    a = ap.parse_args()
    if a.selftest:
        sys.exit(selftest())
    if a.simulate:
        sys.exit(simulate(a.simulate, a.csv))
    if not a.port:
        ap.error("informe a porta serial (ou use --selftest / --simulate N)")
    run(a.port, a.baud, a.csv)


if __name__ == "__main__":
    main()
