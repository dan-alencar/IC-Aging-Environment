"""Diagnostico: lista as portas e conta os bytes que chegam em cada uma em 6 s. Uso: python scripts/serial_diag.py"""
import time, serial, serial.tools.list_ports as lp
for p in lp.comports():
    print(f"{p.device}: {p.description} | VID:PID={p.vid}:{p.pid}")
    try:
        with serial.Serial(p.device, 115200, timeout=0.3) as s:
            t0, n, first = time.time(), 0, b""
            while time.time() - t0 < 6:
                d = s.read(256); n += len(d); first = first or d[:24]
            print(f"   bytes em 6 s: {n}; inicio: {first.hex(' ')}")
    except Exception as e:
        print("   erro ao abrir:", e)
