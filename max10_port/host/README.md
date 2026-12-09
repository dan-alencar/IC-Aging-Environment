# host/ — PC-side acquisition and monitoring

*[Leia em português](README.pt-BR.md)*

The board streams a 15-byte UART packet (see [`../docs/telemetry_v2.md`](../docs/telemetry_v2.md)) through an
ESP32 UART bridge (or any 3.3 V USB-serial adapter). The PC tools below decode, check (CRC, sequence), log and plot it.

## Python (needs `pip install pyserial matplotlib`)

| File | What it does |
|---|---|
| `uart_monitor.py` | Reads the serial port, validates CRC16 and `seq` (counts lost packets), prints one line per measurement. |
| `plot_csv.py` | Summary figure from a CSV: slack over time, histogram, lost/warning counts. |

```
python uart_monitor.py --selftest                 # decoder self-test, no board
python uart_monitor.py COM5 --csv log.csv         # text monitor + CSV (native MAX10 columns)
python uart_monitor.py COM5 --live --csv log.csv  # LIVE window: slack plot, histogram, flags, rate, losses
python uart_monitor.py --live --demo              # live window with simulated data (no board)
python uart_monitor.py --live --demo --seconds 5 --png snap.png   # no window: saves a snapshot
python uart_monitor.py COM5 --csv log.csv --compat-csv           # CSV in the Artix-7 pipeline format
python plot_csv.py log.csv --out log.png
```

Only one program can hold the serial port: close the Arduino Serial Monitor first.

### CSV formats
- **Default**: `timestamp,seq,count,slack_ns,valid,sat_hi,out_of_range,alarm,lock,pll_lost,calibrated,step_err,step_ps,tsd,lost_packets,heartbeat`.
- **`--compat-csv`**: the first 9 columns are the ones written by `App_*/logger.py` (Artix-7):
  `time_sec,oven_temp_c,oven_setpoint_c,oven_output_pct,psu_voltage_v,psu_current_a,dut_temp_c,dut_slack,dut_volt`.
  `dut_slack` holds the **reading `k` (steps)**, empty when the reading is invalid/out of range; `oven_*`, `psu_*` and `dut_volt`
  are empty (the MAX10 board does not measure them; another tool can fill them). MAX10 extras follow
  (`seq,valid,sat_hi,out_of_range,alarm,lock,pll_lost,calibrated,step_err,step_ps,slack_ns,lost_packets,tsd`). Heartbeats are skipped.
  Metadata (start time, port, baud, host git hash) goes to `<csv>.meta.txt`, so the CSV stays clean for the pipeline.
  *Verified:* column order/names and plotting with `plot_csv.py`. *Not verified:* loading it in the `analysis/` pipeline itself (no data there to test with).
- `slack_ns` = `count × step_ps / 1000`. It is the measured delay reading, not the STA slack.

## ESP32 (Arduino, FQBN `esp32:esp32:esp32`, core 2.0.x)

| Folder | What it does |
|---|---|
| `esp32_uart_bridge/` | **Use this one with the PC tools.** Reads the FPGA UART on GPIO25 (115200 8N1) and forwards the raw bytes to USB at 115200. |
| `esp32_uart_rx/` | Stand-alone mode: the ESP32 itself parses packets and prints statistics (`[100 medidas] ...`). Has `test_parser.cpp` for the parser. |

Wiring: FPGA TX pin → ESP32 GPIO25, common GND. The ESP32 can hold only one of the two sketches at a time.
