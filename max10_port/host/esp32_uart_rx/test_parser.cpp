// Teste no PC do parser do ESP32 (pacote v2). Compilar e rodar:
//   g++ test_parser.cpp -o test_parser && ./test_parser        (imprime "ESP32 parser OK" se passar)
// Inclui o .ino como se fosse C++ (a parte ARDUINO fica desligada). Pacote de referencia = pacote real
// gerado pelo RTL na simulacao (max10_top_tb, vetor 0 do scripts/gen_golden_packets.py).
#include <cstdio>
#include <cstring>
#include "esp32_uart_rx.ino"

int main() {
  unsigned char p[15] = {0xa5,0x5a,2,1,0,0x6c,7,0x51,0,0x8f,0x25,0,0,0x4b,0xc9};
  FrameParser fp; SensorFrame f; int e = 0, ok = 0;

  // 1) lixo + A5 solto antes do pacote
  unsigned char junk[] = {0x12, 0xA5};
  for (unsigned char b : junk) if (fp.feed(b, f)) ok++;
  for (int i = 0; i < 15; i++) if (fp.feed(p[i], f)) ok++;
  e += !(ok == 1 && f.seq == 1 && f.count == 1900 && f.valid && f.lock && f.calibrated &&
         !f.alarm && !f.sat_hi && !f.out_of_range && !f.pll_lost && f.step_err == 0 && f.step_x100 == 9615);

  // 2) pacote com 1 bit errado e rejeitado; o seguinte, bom, e aceito
  unsigned char q[15]; memcpy(q, p, 15); q[8] ^= 1;
  for (int i = 0; i < 15; i++) fp.feed(q[i], f);
  int ok2 = 0; for (int i = 0; i < 15; i++) if (fp.feed(p[i], f)) ok2++;
  e += !(ok2 == 1 && fp.crc_errors == 1);

  // 3) qualquer erro de 1 bit em qualquer posicao e rejeitado (120 casos)
  int accepted = 0;
  for (int i = 0; i < 15; i++) for (int b = 0; b < 8; b++) {
    FrameParser g; SensorFrame h; unsigned char r[15]; memcpy(r, p, 15); r[i] ^= (1 << b);
    for (int k = 0; k < 15; k++) if (g.feed(r[k], h)) accepted++;
  }
  e += !(accepted == 0);

  // 4) estatistica: heartbeat (seq repetida) nao conta, perdas pela seq, volta de 65535 para 0
  StatWindow w; SensorFrame g = f;
  g.seq = 5; w.add(g); bool hb = !w.add(g); g.seq = 8; w.add(g);
  e += !(hb && w.lost == 2 && w.total == 2);
  StatWindow w2; g.seq = 65535; w2.add(g); g.seq = 0; w2.add(g);
  e += !(w2.lost == 0);

  printf(e ? "FALHA (%d)\n" : "ESP32 parser OK\n", e);
  return e;
}
