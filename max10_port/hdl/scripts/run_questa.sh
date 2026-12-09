#!/usr/bin/env bash
# Niveis 2 e 3 da suite (relatorio C5) com os MODELOS OFICIAIS da Intel, em Questa/ModelSim.
#   bash scripts/run_questa.sh integration   # topo com o ALTPLL oficial (altera_mf_ver) e cadeia comportamental
#   bash scripts/run_questa.sh atoms         # cadeia real com fiftyfivenm_ver (atomos oficiais)
# Variaveis: QUARTUS_ROOTDIR (padrao: pasta do quartus), STA_SUMMARY (padrao output_files/max10_aging_top.sta.summary)
#
# ATENCAO -- ESTE SCRIPT NAO FOI EXECUTADO por quem o escreveu (sem Questa no ambiente de desenvolvimento).
# Trate como ponto de partida: nomes de biblioteca e caminhos dependem da sua instalacao. Se algo falhar
# na compilacao das bibliotecas, copie a mensagem inteira. Nao ha timing de silicio no MAX 10 (T8): o
# atraso vem do STA (sta_delay_for_sim.py), nao da simulacao.
set -uo pipefail
HDL="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"; cd "$HDL"
MODE="${1:-integration}"
Q="${QUARTUS_ROOTDIR:-C:/altera_lite/25.1std/quartus}"
LIB="$Q/eda/sim_lib"
command -v vsim >/dev/null || { echo "vsim (Questa/ModelSim) nao encontrado no PATH"; exit 2; }
[ -f "$LIB/altera_mf.v" ] || { echo "nao achei $LIB/altera_mf.v (ajuste QUARTUS_ROOTDIR)"; exit 2; }
W=sim_questa; rm -rf $W; mkdir -p $W; cd $W
vlib work; vlib altera_mf_ver; vlib fiftyfivenm_ver
vlog -work altera_mf_ver "$LIB/altera_mf.v" >/dev/null || exit 1
S=../src; RTL="$S/rtl/top/max10_aging_top.sv $S/rtl/aging_sensor/aging_sensor_core.sv $S/rtl/aging_sensor/critical_path_chain.sv $S/rtl/aging_sensor/scc_controller.sv $S/rtl/aging_sensor/alarm_filter.sv $S/rtl/uart/uart_tx.sv $S/rtl/uart/uart_packet_sender.sv $S/rtl/display/hex7seg.sv"
PYBIN=$(command -v python3 || command -v python)

if [ "$MODE" = "integration" ]; then
  # atraso da cadeia extraido do STA; PLL OFICIAL (aging_pll.v usa altpll de altera_mf_ver)
  P=$($PYBIN scripts/sta_delay_for_sim.py --summary "${STA_SUMMARY:-output_files/max10_aging_top.sta.summary}") || exit 1
  echo "$P"; SD=${P#STAGE_DELAY_PS=}; SD=${SD%% *}; K=${P#*EXPECT_K=}; K=${K%% *}; SAT=${P#*EXPECT_SAT=}; SAT=${SAT%% *}
  # modelo comportamental SO da celula (a cadeia vira atraso parametrizado); a PLL e a oficial
  vlog -sv -work work +define+STAGE_DELAY_PS=$SD +define+CATCHER_PS=2500 +incdir+$S/sim \
       ../aging_pll.v $S/sim/models/fiftyfivenm_lcell_comb_model.sv $RTL $S/sim/max10_top_tb.sv || exit 1
  vsim -c -L altera_mf_ver work.max10_top_tb +EXPECT_K=$K +EXPECT_SAT=$SAT -do "run -all; quit" | tee run.log
  grep -q "^# PASS" run.log && echo "[ OK ] integracao Questa" || { echo "[FAIL] integracao Questa"; exit 1; }
elif [ "$MODE" = "atoms" ]; then
  vlog -work fiftyfivenm_ver "$LIB/fiftyfivenm_atoms.v" >/dev/null || exit 1
  vlog -sv -work work +define+NO_DELAY_CHECK $S/rtl/aging_sensor/critical_path_chain.sv $S/sim/chain_atoms_tb.sv || exit 1
  # a celula oficial na simulacao funcional tem atraso zero: NO_DELAY_CHECK pula so a checagem de atraso
  vsim -c -L fiftyfivenm_ver work.chain_atoms_tb -do "run -all; quit" | tee run.log
  grep -q "^# PASS" run.log && echo "[ OK ] atomos Questa" || { echo "[FAIL] atomos Questa"; exit 1; }
else
  echo "uso: run_questa.sh integration|atoms"; exit 2
fi
