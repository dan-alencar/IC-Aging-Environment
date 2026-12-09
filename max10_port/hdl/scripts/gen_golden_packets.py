#!/usr/bin/env python3
"""
Gera src/sim/golden_packets.svh: vetores de referencia do pacote UART v2 (C7).

Os 15 bytes esperados vem do codificador do HOST (host/uart_monitor.py: build_frame + crc16_modbus),
escrito de forma independente do RTL. O testbench uart_packet_tb.sv alimenta o uart_packet_sender com os
mesmos campos e exige bytes IDENTICOS. Assim RTL e host se verificam mutuamente.

    python scripts/gen_golden_packets.py            # regrava o .svh
    python scripts/gen_golden_packets.py --check    # so confere se o .svh esta atualizado (codigo 1 se nao)
"""
import os, sys
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "..", "host"))
from uart_monitor import build_frame            # noqa: E402

OUT = os.path.join(HERE, "..", "src", "sim", "golden_packets.svh")

# (seq, count, valid, sat, at_origin, timeout, pll_lost, calibrated, alarm, lock, step_err, tsd, descricao)
V = [
    (1,      1900,   1, 0, 0, 0, 0, 1, 0, 1, 0,   0,      "medida tipica"),
    (2,      1870,   1, 0, 0, 0, 0, 1, 1, 1, 0,   0,      "alarm=1"),
    (3,      2054,   0, 1, 0, 0, 0, 1, 0, 1, 0,   0,      "saturada: valid=0 sat=1"),
    (4,      0,      0, 0, 1, 0, 0, 1, 1, 1, 0,   0,      "alarme na origem -> fora_de_faixa"),
    (5,      2080,   0, 0, 0, 1, 0, 1, 0, 1, 0,   0,      "timeout -> fora_de_faixa"),
    (6,      1900,   1, 0, 0, 0, 1, 1, 0, 1, 0,   0,      "pll_lost"),
    (7,      1900,   1, 0, 0, 0, 0, 0, 0, 1, 0,   0,      "calibrated=0"),
    (8,      1900,   1, 0, 0, 0, 0, 1, 0, 0, 0,   0,      "lock=0"),
    (9,      1900,   1, 0, 0, 0, 0, 1, 0, 1, 255, 0,      "step_err saturado"),
    (10,     0xA55A, 1, 0, 0, 0, 0, 1, 0, 1, 0,   0,      "A5 5A dentro da carga util (count)"),
    (0xA55A, 1900,   1, 0, 0, 0, 0, 1, 0, 1, 0,   0,      "A5 5A dentro da carga util (seq)"),
    (11,     1900,   1, 0, 0, 0, 0, 1, 0, 1, 0,   0xA55A, "A5 5A dentro da carga util (tsd)"),
    (0xFFFF, 0xFFFF, 1, 1, 1, 1, 1, 1, 1, 1, 255, 0xFFFF, "tudo em 1 (seq maximo)"),
    (0,      0,      0, 0, 0, 0, 0, 0, 0, 0, 0,   0,      "tudo em 0 (seq deu a volta)"),
    (0x0102, 0x0304, 1, 0, 0, 0, 0, 1, 0, 1, 0x05, 0x0607, "bytes distintos: confere a ordem little-endian"),
]


def flags_byte(valid, sat, at_origin, timeout, pll_lost, calib, alarm, lock):
    """Definicao do host (docs/telemetry_v2.md), independente do RTL."""
    out_of_range = 1 if (at_origin or timeout) else 0
    return (valid | sat << 1 | out_of_range << 2 | alarm << 3 | lock << 4 | pll_lost << 5 | calib << 6)


def render():
    L = ["// GERADO por scripts/gen_golden_packets.py -- NAO edite a mao.",
         "// Vetores de referencia do pacote UART v2; bytes esperados vem do codificador do host (Python).",
         f"localparam integer NV = {len(V)};",
         "reg [15:0] v_seq, v_cnt, v_tsd; reg [7:0] v_step_err;",
         "reg v_valid, v_sat, v_org, v_to, v_lost, v_cal, v_alarm, v_lock;",
         "reg [119:0] v_exp;   // byte 0 em [7:0] ... byte 14 em [119:112]",
         "task load_vec(input integer i);",
         "    begin case (i)"]
    for i, (seq, cnt, val, sat, org, to, lost, cal, alarm, lock, serr, tsd, desc) in enumerate(V):
        fl = flags_byte(val, sat, org, to, lost, cal, alarm, lock)
        pk = build_frame(seq, cnt, fl, serr, 9615, tsd)
        hexs = "".join(f"{b:02x}" for b in reversed(pk))
        L.append(f"        {i}: begin // {desc}")
        L.append(f"            v_seq=16'd{seq}; v_cnt=16'd{cnt}; v_tsd=16'd{tsd}; v_step_err=8'd{serr};")
        L.append(f"            v_valid={val}; v_sat={sat}; v_org={org}; v_to={to}; v_lost={lost}; v_cal={cal}; v_alarm={alarm}; v_lock={lock};")
        L.append(f"            v_exp=120'h{hexs};")
        L.append("        end")
    L += ["        default: begin v_seq=0; v_cnt=0; v_tsd=0; v_step_err=0; v_valid=0; v_sat=0; v_org=0; v_to=0;",
          "                 v_lost=0; v_cal=0; v_alarm=0; v_lock=0; v_exp=120'h0; end",
          "    endcase end", "endtask", ""]
    return "\n".join(L)


if __name__ == "__main__":
    text = render()
    if "--check" in sys.argv:
        cur = open(OUT, encoding="utf-8").read() if os.path.exists(OUT) else ""
        if cur != text:
            print("golden_packets.svh DESATUALIZADO: rode python scripts/gen_golden_packets.py"); sys.exit(1)
        print("golden_packets.svh atualizado (%d vetores)" % len(V)); sys.exit(0)
    open(OUT, "w", encoding="utf-8", newline="\n").write(text)
    print(f"escrito {os.path.normpath(OUT)} ({len(V)} vetores)")
