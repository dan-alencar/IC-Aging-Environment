/*
  ESP32 como receptor UART do sensor de aging (DE10-Lite / MAX10) - pacote v2 (C7)

  Pacote enviado pela FPGA (15 bytes, little-endian, 115200 baud, 8N1; docs/telemetry_v2.md):
    0-1   0xA5 0x5A (sincronismo)       2     versao = 2
    3-4   seq u16 (medidas concluidas)  5-6   count u16 (slack_count, em passos)
    7     flags: b0 valid b1 sat_hi b2 fora_de_faixa b3 alarm b4 lock b5 pll_lost b6 calibrated
    8     step_err u8                   9-10  STEP_PS u16 (centesimos de ps)
    11-12 TSD u16 (reservado, 0)        13-14 CRC16-Modbus dos bytes 0..12
  Um pacote por medida + heartbeat a cada 1 s (seq repetida: nao entra na estatistica).

  Ligacao (tudo em 3,3 V):
    FPGA JP1 pino 1 (PIN_V10, uart_txd)  ->  ESP32 GPIO25 (RX do Serial2)
    FPGA GND (JP1 pino 12 ou 30)         ->  ESP32 GND
  O TX do ESP32 (GPIO26) nao e usado: nao ligue nada nele. Cada placa fica ligada ao PC/fonte pelo proprio cabo USB.

  Abra o Monitor Serial do Arduino IDE em 115200 baud.
  Placa no IDE: "ESP32 Dev Module" (ou a sua).
*/

// ------------------------ PARSER (testado no PC) ------------------------
#include <math.h>
struct SensorFrame {
  unsigned int seq, count, step_x100, tsd;
  unsigned char valid, sat_hi, out_of_range, alarm, lock, pll_lost, calibrated, step_err;
};

static unsigned int crc16_modbus_update(unsigned int crc, unsigned char b) {
  crc ^= b;
  for (int i = 0; i < 8; i++) crc = (crc & 1) ? ((crc >> 1) ^ 0xA001) : (crc >> 1);
  return crc & 0xFFFF;
}

struct FrameParser {
  static const unsigned char LEN = 15;
  unsigned char buf[LEN];
  unsigned char n = 0;
  unsigned long crc_errors = 0;   // pacotes completos rejeitados (CRC ou versao)

  bool check_and_decode(SensorFrame &o) {
    unsigned int crc = 0xFFFF;
    for (int i = 0; i < 13; i++) crc = crc16_modbus_update(crc, buf[i]);
    if (crc != (unsigned int)(buf[13] | (buf[14] << 8)) || buf[2] != 2) return false;
    o.seq = buf[3] | (buf[4] << 8);
    o.count = buf[5] | (buf[6] << 8);
    unsigned char f = buf[7];
    o.valid = f & 1; o.sat_hi = (f >> 1) & 1; o.out_of_range = (f >> 2) & 1; o.alarm = (f >> 3) & 1;
    o.lock = (f >> 4) & 1; o.pll_lost = (f >> 5) & 1; o.calibrated = (f >> 6) & 1;
    o.step_err = buf[8];
    o.step_x100 = buf[9] | (buf[10] << 8);
    o.tsd = buf[11] | (buf[12] << 8);
    return true;
  }

  // Alimenta 1 byte. true quando um pacote valido foi completado (em 'out').
  // Falha de CRC/versao: descarta 1 byte e re-sincroniza no proximo A5 5A ja presente no buffer.
  bool feed(unsigned char b, SensorFrame &out) {
    if (n == 0 && b != 0xA5) return false;
    if (n == 1 && b != 0x5A) { n = (b == 0xA5) ? 1 : 0; return false; }
    buf[n++] = b;
    if (n < LEN) return false;
    if (check_and_decode(out)) { n = 0; return true; }
    crc_errors++;
    unsigned char i = 1;
    while (i + 1 < LEN && !(buf[i] == 0xA5 && buf[i + 1] == 0x5A)) i++;
    if (i + 1 >= LEN) { i = (buf[LEN - 1] == 0xA5) ? LEN - 1 : LEN; }
    n = LEN - i;
    for (unsigned char k = 0; k < n; k++) buf[k] = buf[i + k];
    return false;
  }
};

// Estatistica por janela de MEDIDAS (heartbeat nao conta): sigma em passos (ensaio H3),
// pacotes perdidos pela seq, avisos e step_err.
struct StatWindow {
  unsigned long total = 0, n = 0, invalid = 0, flagged = 0, lost = 0, step_err_pkts = 0;
  unsigned int mn = 0xFFFF, mx = 0;
  double sum = 0, sumsq = 0;
  long last_seq = -1;

  // devolve false se for heartbeat (seq repetida)
  bool add(const SensorFrame &f) {
    if (last_seq >= 0) {
      unsigned int d = (f.seq - (unsigned int)last_seq) & 0xFFFF;
      if (d == 0) return false;
      if (d > 1) lost += d - 1;
    }
    last_seq = f.seq;
    total++;
    if (f.sat_hi || f.out_of_range || f.pll_lost || !f.lock) flagged++;
    if (f.step_err) step_err_pkts++;
    if (!f.valid) { invalid++; return true; }
    n++;
    if (f.count < mn) mn = f.count;
    if (f.count > mx) mx = f.count;
    sum   += f.count;
    sumsq += (double)f.count * f.count;
    return true;
  }
  double mean()  const { return n ? sum / n : 0.0; }
  double sigma() const {
    if (n < 2) return 0.0;
    double v = sumsq / n - mean() * mean();
    return v > 0 ? sqrt(v) : 0.0;
  }
  void reset() { long keep = last_seq; *this = StatWindow(); last_seq = keep; }
};
// ---------------------- FIM DO PARSER (testado no PC) --------------------

#ifdef ARDUINO
constexpr int      RX_PIN  = 25;        // GPIO25 recebe o TX do FPGA
constexpr int      TX_PIN  = 26;        // so ocupa a configuracao; NAO ligue nada nele
constexpr uint32_t BAUD    = 115200;

FrameParser parser;
StatWindow  stats;
constexpr unsigned long WINDOW = 100;     // pacotes por resumo (100 pacotes = ~10 s)
#define PRINT_EACH_FRAME 0                 // 1 = imprime cada pacote (verboso)

void setup() {
  Serial.begin(115200);
  Serial2.begin(BAUD, SERIAL_8N1, RX_PIN, TX_PIN);   // so o RX e usado
  Serial.println("Aguardando pacotes do FPGA...");
}

void loop() {
  static uint32_t lastData = 0;
  static unsigned long totalBytes = 0, frames_ok = 0;
  static SensorFrame last_f; static bool have_f = false;
  static uint32_t lastDiag = 0;

  while (Serial2.available()) {
    unsigned char b = Serial2.read();
    totalBytes++;
    lastData = millis();
    SensorFrame f;
    if (parser.feed(b, f)) {
      frames_ok++; last_f = f; have_f = true;
      float step_ps = f.step_x100 / 100.0f;      // vem no proprio pacote (C4 item 3)
      if (!stats.add(f)) continue;               // heartbeat
#if PRINT_EACH_FRAME
      Serial.printf("seq=%u count=%u (0x%04X) = %.2f ns | valid=%u alarm=%u lock=%u calibrated=%u step_err=%u",
                    f.seq, f.count, f.count, f.count * step_ps / 1000.0f,
                    (unsigned)f.valid, (unsigned)f.alarm, (unsigned)f.lock, (unsigned)f.calibrated, (unsigned)f.step_err);
      if (!f.valid)        Serial.print(" | INVALIDO");
      if (f.sat_hi)        Serial.print(" | SATURADO");
      if (f.out_of_range)  Serial.print(" | FORA_DE_FAIXA");
      if (f.pll_lost)      Serial.print(" | PLL_PERDEU_LOCK");
      Serial.println();
#endif
      if (stats.total >= WINDOW) {
        Serial.printf("[%lu medidas] validas=%lu invalidas=%lu | min=%u max=%u media=%.2f sigma=%.2f passos (%.2f ps) | com_aviso=%lu perdidos=%lu step_err=%lu crc_err=%lu passo=%.2f ps\n",
                      stats.total, stats.n, stats.invalid, stats.n ? stats.mn : 0u, stats.mx,
                      stats.mean(), stats.sigma(), stats.sigma() * step_ps,
                      stats.flagged, stats.lost, stats.step_err_pkts, parser.crc_errors, step_ps);
        stats.reset();
      }
    }
  }

  // diagnostico a cada 2 s (sempre): mostra se chegam bytes, se o CRC passa e o ultimo pacote
  if (millis() - lastDiag > 2000) {
    lastDiag = millis();
    Serial.printf("[diag] bytes=%lu pacotes_ok=%lu crc_err=%lu", totalBytes, frames_ok, parser.crc_errors);
    if (have_f) Serial.printf(" | ultimo: seq=%u count=%u valid=%u lock=%u step_err=%u passo=%.2f ps",
                    last_f.seq, last_f.count, (unsigned)last_f.valid, (unsigned)last_f.lock,
                    (unsigned)last_f.step_err, last_f.step_x100 / 100.0f);
    Serial.println();
  }

  // ajuda a diagnosticar quando nada chega
  static uint32_t lastWarn = 0;
  if (millis() - lastData > 3000 && millis() - lastWarn > 3000) {
    Serial.printf("(sem dados ha 3 s; bytes recebidos ate agora: %lu)\n", totalBytes);
    lastWarn = millis();
  }
}
#endif
