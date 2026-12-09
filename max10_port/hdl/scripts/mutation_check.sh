#!/usr/bin/env bash
# Teste de MUTACAO (relatorio C5: "cada correcao entra acompanhada do teste que falhava antes e passa depois").
# Para cada defeito injetado (mutante) numa COPIA do codigo, ao menos um teste da suite TEM que falhar.
# Mutante que "sobrevive" (todos passam) = lacuna da suite. Nao altera seus arquivos.
#   bash scripts/mutation_check.sh            # todos os mutantes
#   bash scripts/mutation_check.sh m03        # um so
set -uo pipefail
HDL="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
PY=$(command -v python3 || command -v python) || { echo "python necessario"; exit 2; }
ONLY="${1:-}"
# id | arquivo (relativo a src) | texto exato a trocar (deve ocorrer 1x) | novo texto | testes (falhar em ALGUM = morto) | descricao
MUT=(
"m01|rtl/aging_sensor/alarm_filter.sv|SAMPLES[7:0] - 8'd1|SAMPLES[7:0] - 8'd2|alarm_filter,noise_N4_Q50|C6: filtro exige N+1 amostras em vez de N"
"m02|rtl/aging_sensor/alarm_filter.sv|cnt      <= 8'd0;|cnt      <= cnt;|alarm_filter,noise_N4_Q50|C6: contador nao zera quando o alarme cai"
"m03|rtl/aging_sensor/scc_controller.sv|else if (alarm_sync)|else if (1'b0)|noise_N4_Q50,scc_loop_c2500|C6: fase nao fica parada enquanto o alarme nao e confirmado"
"m04|rtl/aging_sensor/scc_controller.sv|steps >= (SAT_K - SAT_MARGIN)|steps >= (SAT_K + 50)|scc_table7_c10000,scc_loop_c2500|C3: deteccao de saturacao deslocada"
"m05|rtl/aging_sensor/scc_controller.sv|(T_PS * 1000 + STEP_X1000 / 2) / STEP_X1000,|(T_PS * 1000) / STEP_X1000,|scc_loop_c2500|C2: MAX_STEPS truncado (2079 em vez de 2080)"
"m06|rtl/aging_sensor/scc_controller.sv|meas_seq  <= meas_seq + 16'd1;|meas_seq  <= meas_seq;|scc_loop_c2500|C7: meas_seq nunca avanca"
"m07|rtl/aging_sensor/scc_controller.sv|step_err <= step_err + 8'd1;|step_err <= step_err;|scc_loop_nopd|C7: step_err nunca conta"
"m08|rtl/aging_sensor/scc_controller.sv|at_origin <= ~lat_timeout & (steps == {COUNT_WIDTH{1'b0}});|at_origin <= 1'b0;|scc_loop_c2500|C3: flag at_origin nunca sobe"
"m09|rtl/uart/uart_packet_sender.sv|16'hA001|16'hA000|uart_packet,golden_vectors,top_d17400_c2500|C7: polinomio do CRC errado"
"m10|rtl/uart/uart_packet_sender.sv|pkt[5]  <= slack_count[7:0];    pkt[6]  <= slack_count[15:8];|pkt[6]  <= slack_count[7:0];    pkt[5]  <= slack_count[15:8];|uart_packet|C7: bytes de count trocados (endianness)"
"m11|rtl/uart/uart_packet_sender.sv|flags[4], lock, alarm,|flags[4], alarm, lock,|uart_packet|C7: bits lock e alarm trocados"
"m12|rtl/uart/uart_packet_sender.sv|hb_timer >= HB_CYCLES - 1|1'b0|uart_packet|C7: heartbeat desligado"
"m13|rtl/uart/uart_packet_sender.sv|pkt[8]  <= step_err;|pkt[8]  <= 8'd0;|uart_packet|C7: step_err nao vai no pacote"
"m14|rtl/aging_sensor/critical_path_chain.sv|.lut_mask   (PIN_MODE == 0 ? 16'h5555 : 16'h7FFF),|.lut_mask   (PIN_MODE == 0 ? 16'hAAAA : 16'h7FFF),|chain_atoms_behav|C5 n3: LUT da cadeia vira buffer em vez de inversor"
"m16|rtl/aging_sensor/critical_path_chain.sv|16'h5555 : 16'h7FFF|16'h5555 : 16'h7FF0|chain_atoms_behav|C8: mascara do PIN_MODE=1 errada (nao e inversor com 4 entradas iguais)"
"m15|rtl/top/max10_aging_top.sv|(STEP_X1000 + 5) / 10|9000|top_d17400_c2500|C4/C7: STEP_PS errado no pacote"
)
tmp="$(mktemp -d)"; survivors=0; killed=0; total=0
for m in "${MUT[@]}"; do
  IFS='|' read -r id file old new tests desc <<<"$m"
  [ -n "$ONLY" ] && [ "$ONLY" != "$id" ] && continue
  total=$((total+1)); d="$tmp/$id"; mkdir -p "$d"; cp -r "$HDL/src" "$d/src"
  if ! "$PY" - "$d/src/$file" "$old" "$new" <<'PYEOF'
import sys
p, old, new = sys.argv[1:4]
s = open(p, encoding="utf-8").read()
if s.count(old) != 1:
    print("   (texto aparece %d vezes; esperado 1)" % s.count(old)); sys.exit(1)
open(p, "w", encoding="utf-8", newline="\n").write(s.replace(old, new))
PYEOF
  then echo "[ERRO ] $id nao aplicou: $desc"; survivors=$((survivors+1)); continue; fi
  dead=""
  for t in ${tests//,/ }; do
    if ! SIM_SRC="$d/src" bash "$HDL/scripts/run_sim.sh" --only "$t" -j 1 unit integration atoms >"$d/$t.out" 2>&1; then dead="$t"; break; fi
  done
  if [ -n "$dead" ]; then echo "[MORTO] $id  (detectado por $dead)  $desc"; killed=$((killed+1))
  else echo "[SOBREVIVEU] $id  $desc   <- LACUNA na suite (testes tentados: $tests)"; survivors=$((survivors+1)); fi
done
echo "Mutantes: $total   detectados: $killed   sobreviventes/erros: $survivors"
exit $((survivors>0))
