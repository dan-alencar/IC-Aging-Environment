/*
  ESP32 como PONTE USB-serial para o monitor Python (uart_monitor.py).
  Repassa, byte a byte e sem interpretar, o que chega da FPGA para o PC. Quem decodifica (pacote v2, CRC, seq) e o Python.
  Ligacao igual a de esp32_uart_rx: FPGA JP1 pino 1 (PIN_V10, uart_txd) -> ESP32 GPIO25 (RX do Serial2); GND comum.
  PC: USB da ESP32, 115200 baud. NAO abra o Serial Monitor do Arduino junto com o Python (so um programa por porta).
  Para voltar ao receptor com estatisticas, grave de novo host/esp32_uart_rx/esp32_uart_rx.ino.
  Placa: "ESP32 Dev Module" (esp32:esp32:esp32).
*/
constexpr int      RX_PIN = 25;
constexpr int      TX_PIN = 26;          // nao usado
constexpr uint32_t BAUD   = 115200;

void setup() {
  Serial.begin(BAUD);
  Serial2.setRxBufferSize(2048);
  Serial2.begin(BAUD, SERIAL_8N1, RX_PIN, TX_PIN);
}

void loop() {
  uint8_t buf[128];
  int n = Serial2.available();
  if (n > 0) {
    if (n > (int)sizeof(buf)) n = sizeof(buf);
    n = Serial2.readBytes(buf, n);
    Serial.write(buf, n);
  }
}
