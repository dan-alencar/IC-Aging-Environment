#!/usr/bin/env bash
# Suite de verificacao em TRES NIVEIS (relatorio C5). Resultado PASS/FAIL automatico, sem olhar forma de onda.
# Codigo de saida 0 SO se todos os testes rodados passaram.
#
#   bash scripts/run_sim.sh                     # tudo (unit + integration + atoms)
#   bash scripts/run_sim.sh unit                # nivel 1: controlador, filtro, UART/CRC, host (Python e ESP32)
#   bash scripts/run_sim.sh integration         # nivel 2: topo completo (PLL e LUT comportamentais)
#   bash scripts/run_sim.sh atoms               # nivel 3: cadeia real / mascaras das LUTs
#   bash scripts/run_sim.sh integration --sta   # nivel 2 com o atraso lido de output_files/*.sta.summary
#   bash scripts/run_sim.sh --sta ARQUIVO.sta.summary
#   bash scripts/run_sim.sh --only NOME         # um teste so;  --list mostra os nomes;  -j N paralelismo (padrao 2)
#
# Requer: Icarus Verilog >= 11. Opcionais: python3 (testes do host), g++ (parser do ESP32), vsim (Questa).
# IMPORTANTE: Icarus usa MODELOS COMPORTAMENTAIS (sim/models), nao os modelos oficiais da Intel e nao ha
# timing de silicio (T8): prova a LOGICA (laco, flags, telemetria, mascaras), nao o atraso real.
# Niveis 2 e 3 com os modelos oficiais (ALTPLL e fiftyfivenm_ver): scripts/run_questa.sh.
set -uo pipefail
HDL="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
SRC="${SIM_SRC:-$HDL/src}"            # SIM_SRC: usado pelo mutation_check.sh para simular uma copia alterada
cd "$SRC"
LEVELS=(); ONLY=""; LIST=0; JOBS=2; STA=""; STA_FILE=""
while [ $# -gt 0 ]; do
  case "$1" in
    unit|integration|atoms|all) [ "$1" != all ] && LEVELS+=("$1") ;;
    --only) ONLY="$2"; shift ;;
    --list) LIST=1 ;;
    -j) JOBS="$2"; shift ;;
    --sta) STA=1; if [ $# -gt 1 ] && [ "${2#-}" = "$2" ] && [ -f "$2" ]; then STA_FILE="$2"; shift; fi ;;
    *) echo "argumento desconhecido: $1"; exit 2 ;;
  esac; shift
done
[ ${#LEVELS[@]} -eq 0 ] && LEVELS=(unit integration atoms)
[ -z "$STA_FILE" ] && STA_FILE="$HDL/output_files/max10_aging_top.sta.summary"
command -v iverilog >/dev/null || { echo "iverilog nao encontrado (Ubuntu/WSL: sudo apt install iverilog)"; exit 2; }
PY=$(command -v python3 || command -v python || true)
out="$(mktemp -d)"

RTL_TOP="rtl/top/max10_aging_top.sv rtl/top/slack_probe.sv rtl/aging_sensor/aging_sensor_core.sv rtl/aging_sensor/critical_path_chain.sv rtl/aging_sensor/scc_controller.sv rtl/aging_sensor/alarm_filter.sv rtl/uart/uart_tx.sv rtl/uart/uart_packet_sender.sv rtl/display/hex7seg.sv"
CTRL="rtl/aging_sensor/scc_controller.sv rtl/aging_sensor/alarm_filter.sv"
UART="rtl/uart/uart_packet_sender.sv rtl/uart/uart_tx.sv"
MODELS="sim/models/fiftyfivenm_lcell_comb_model.sv sim/models/aging_pll_model.sv sim/models/temp_probe_model.sv"

NAMES=(); LVL=(); CMDS=()
reg() { NAMES+=("$1"); LVL+=("$2"); CMDS+=("$3"); }          # nome, nivel, comando (avaliado em $SRC)

# iv NOME <args do iverilog> [-- <args do vvp>]: compila, roda e exige "PASS" na saida
iv() {
  local name="$1"; shift; local comp=() plus=()
  while [ $# -gt 0 ]; do [ "$1" = "--" ] && { shift; plus=("$@"); break; }; comp+=("$1"); shift; done
  iverilog -g2012 "${comp[@]}" -o "$out/$name.vvp" || return 1
  vvp "$out/$name.vvp" "${plus[@]}" | tee "$out/$name.vvp.log" | grep -q "^PASS"
}
# integracao do topo com atraso d = 50 x STAGE_DELAY_PS
top() { # nome stage_ps catcher_ps k sat
  iv "$1" -DSTAGE_DELAY_PS=$2 -DCATCHER_PS=$3 ${EXTRA:-} -I sim $MODELS sim/max10_top_tb.sv $RTL_TOP -- +EXPECT_K=$4 +EXPECT_SAT=$5
}

# ---------------- NIVEL 1: unitarios ----------------
reg scc_loop_c2500   unit "iv scc_loop_c2500 sim/scc_loop_tb.sv $CTRL"
reg scc_table7_c10000 unit "iv scc_table7_c10000 -P scc_loop_tb.C_PS=10000 -P scc_loop_tb.TABLE7_ONLY=1 sim/scc_loop_tb.sv $CTRL"
reg scc_loop_nopd    unit "iv scc_loop_nopd -P scc_loop_tb.PD_PULSE=0 sim/scc_loop_tb.sv $CTRL"
reg alarm_filter     unit "iv alarm_filter sim/alarm_filter_tb.sv rtl/aging_sensor/alarm_filter.sv"
noise() { reg "noise_N$1_Q$2" unit "iv noise_N$1_Q$2 -P scc_noise_tb.N_FILT=$1 -P scc_noise_tb.Q=$2 -P scc_noise_tb.MIN_EARLY=$3 -P scc_noise_tb.MAX_EARLY=$4 sim/scc_noise_tb.sv $CTRL"; }
noise 1 50 150 300    # sem filtro (comportamento antigo): >=50% de paradas prematuras
noise 4 50 10 80      # padrao: ~14%
noise 8 30 0 5        # N=8: <2%
reg uart_packet      unit "iv uart_packet -I sim sim/uart_packet_tb.sv $UART"
if [ -n "$PY" ]; then
  reg host_py_selftest unit "$PY $HDL/../host/uart_monitor.py --selftest | tail -1 | grep -q 'tudo OK'"
  reg golden_vectors   unit "$PY $HDL/scripts/gen_golden_packets.py --check"
  reg c8_tools         unit "$PY $HDL/scripts/test_c8_tools.py | tail -1 | grep -q '^PASS'"
  reg sta_extract      unit "$PY $HDL/scripts/sta_delay_for_sim.py --summary sim/fixtures/c6c7.sta.summary | grep -q 'STAGE_DELAY_PS=666 EXPECT_K=1734 EXPECT_SAT=0'"
fi
command -v g++ >/dev/null && reg host_esp32_parser unit "g++ -I $HDL/../host/esp32_uart_rx $HDL/../host/esp32_uart_rx/test_parser.cpp -o $out/test_parser && $out/test_parser | grep -q 'ESP32 parser OK'"

# ---------------- NIVEL 2: integracao (topo completo, PLL e LUT comportamentais) ----------------
reg top_d29200_c2500 integration "top top_d29200_c2500 584 2500 1777 0"   # d = 29,2 ns (corner lento)
reg top_d17400_c2500 integration "top top_d17400_c2500 348 2500 1900 0"   # d = 17,4 ns (ambiente, medido em placa)
reg top_d6000_c2500  integration "top top_d6000_c2500  120 2500 2018 0"   # d =  6,0 ns (com o catcher antigo de 10 ns saturava)
reg top_d6000_c10000 integration "top top_d6000_c10000 120 10000 -1 1"    # catcher antigo: satura e e MARCADO
reg top_pinmode1     integration "EXTRA=-DPIN_MODE=1 top top_pinmode1 348 2500 1900 0"   # C8 experimental: 4 entradas por LUT, mesma leitura
# atraso EXTRAIDO do relatorio do Timing Analyzer (fixture = build c6c7 real; com --sta, o seu build)
sta_top() { # nome arquivo
  [ -n "$PY" ] || { echo "python necessario"; return 1; }
  local p; p=$($PY "$HDL/scripts/sta_delay_for_sim.py" --summary "$2") || return 1
  echo "$p"; local s=${p#STAGE_DELAY_PS=}; s=${s%% *}
  local k=${p#*EXPECT_K=}; k=${k%% *}; local sat=${p#*EXPECT_SAT=}; sat=${sat%% *}
  top "$1" "$s" 2500 "$k" "$sat"
}
[ -n "$PY" ] && reg top_sta_fixture integration "sta_top top_sta_fixture sim/fixtures/c6c7.sta.summary"
if [ -n "$STA" ]; then
  if [ -f "$STA_FILE" ]; then reg top_sta_build integration "sta_top top_sta_build '$STA_FILE'"
  else echo "AVISO: --sta pedido mas $STA_FILE nao existe (compile no Quartus antes)"; fi
fi

# ---------------- NIVEL 3: atomos (cadeia real, mascaras das LUTs) ----------------
reg chain_atoms_behav atoms "iv chain_atoms_behav sim/chain_atoms_tb.sv sim/models/fiftyfivenm_lcell_comb_model.sv rtl/aging_sensor/critical_path_chain.sv"
command -v vsim >/dev/null && reg chain_atoms_questa atoms "bash $HDL/scripts/run_questa.sh atoms"

# ---------------- execucao ----------------
if [ $LIST -eq 1 ]; then for i in "${!NAMES[@]}"; do printf '%-12s %s\n' "${LVL[$i]}" "${NAMES[$i]}"; done; exit 0; fi
run_one() { # indice
  local n="${NAMES[$1]}"
  ( eval "${CMDS[$1]}" ) >"$out/$n.log" 2>&1 && echo OK >"$out/$n.res" || echo FAIL >"$out/$n.res"
}
sel=()
for i in "${!NAMES[@]}"; do
  [ -n "$ONLY" ] && [ "${NAMES[$i]}" != "$ONLY" ] && continue
  for l in "${LEVELS[@]}"; do [ "${LVL[$i]}" = "$l" ] && sel+=("$i"); done
done
[ ${#sel[@]} -eq 0 ] && { echo "nenhum teste selecionado (use --list)"; exit 2; }
# os mais lentos primeiro (integracao), para aproveitar o paralelismo
for i in $(printf '%s\n' "${sel[@]}" | sort -rn); do
  while [ "$(jobs -rp | wc -l)" -ge "$JOBS" ]; do sleep 0.2; done
  run_one "$i" &
done
wait
fail=0; pass=0
for l in unit integration atoms; do
  for i in "${sel[@]}"; do
    [ "${LVL[$i]}" = "$l" ] || continue
    n="${NAMES[$i]}"
    if [ "$(cat "$out/$n.res" 2>/dev/null)" = "OK" ]; then
      pass=$((pass+1)); det=$(grep -h "^PASS" "$out/$n.vvp.log" 2>/dev/null | head -1)
      printf '[ OK ] %-12s %-22s %s\n' "$l" "$n" "${det:+| $det}"
    else
      fail=$((fail+1)); printf '[FAIL] %-12s %-22s (log: %s)\n' "$l" "$n" "$out/$n.log"
    fi
  done
done
if [ $fail -eq 0 ]; then echo "TODOS OS TESTES PASSARAM ($pass)"; else echo "HOUVE FALHAS ($fail de $((pass+fail)))"; fi
exit $((fail>0))
