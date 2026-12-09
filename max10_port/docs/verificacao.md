# Verificação (relatório C5): suíte em três níveis

Um único comando, resultado PASS/FAIL automático, código de saída 0 só se tudo passa:

```
bash scripts/run_sim.sh                  # tudo (a partir de max10_port/hdl)
bash scripts/run_sim.sh unit             # nível 1
bash scripts/run_sim.sh integration      # nível 2
bash scripts/run_sim.sh atoms            # nível 3
bash scripts/run_sim.sh integration --sta   # nível 2 com o atraso lido do SEU build (output_files/*.sta.summary)
bash scripts/run_sim.sh --list           # nomes dos testes;  --only NOME roda um;  -j N paralelismo
bash scripts/mutation_check.sh           # injeta 16 defeitos e confere que algum teste falha
```
Requer Icarus Verilog ≥ 11. Opcionais: `python3` (testes do host), `g++` (parser do ESP32), `vsim` (Questa).

**Limite que vale para tudo isto:** Icarus usa modelos comportamentais (`src/sim/models`), não os oficiais da
Intel, e o MAX 10 não tem simulação com timing (T8). A suíte prova a **lógica** (laço, flags, filtro, telemetria,
máscaras das LUTs), não o atraso real. O atraso real vem do STA e da placa.

## O que cada teste prova

| Nível | Teste | Prova | Correção |
|---|---|---|---|
| 1 | `scc_loop_c2500` | laço fechado: 20 varreduras, degrau +500 ps, +10% envelhecimento, saturação marcada, timeout, lock, `meas_seq`, `step_err=0` com `phasedone` real, Tabela 7 | C2, C3, C7 |
| 1 | `scc_table7_c10000` | com o catcher antigo (10 ns) a leitura satura no patamar e o detector marca | C3 |
| 1 | `scc_loop_nopd` | `phasedone` que nunca cai → `step_err` satura em 255 | C7 |
| 1 | `alarm_filter` | filtro: placar exato para N=1,2,3,4,8 e taxa de aceite = p^N | C6 |
| 1 | `noise_N1/N4/N8` | controlador com alarme intermitente no último passo: paradas prematuras caem de 72% (N=1) para 14% (N=4) e 0,3% (N=8, ruído 30%); nunca ultrapassa o ponto de parada | C6 |
| 1 | `uart_packet` | 15 bytes **idênticos** a vetores gerados pelo Python (CRC16, little-endian, flags, `A5 5A` dentro da carga, `seq` que dá a volta), snapshot consistente, medida nova durante o envio fica pendente, heartbeat repete o pacote, nenhum pacote sem motivo | C7 |
| 1 | `golden_vectors` | `golden_packets.svh` está em dia com o gerador Python | C7 |
| 1 | `host_py_selftest` | decodificador Python: CRC (vetor 0x4B37), pacote real do RTL, erro de 1 bit rejeitado, `seq`, flags | C7 |
| 1 | `host_esp32_parser` | o mesmo parser do `.ino` compilado no PC: sincronismo, CRC, 120 erros de 1 bit, estatística, heartbeat | C7 |
| 1 | `c8_tools` | `c8_compare.py` com relatórios REAIS do Timing Analyzer (32 de 50 estágios com pino trocado = 5,701 ns) e `c8_sweep.py` contra um Quartus falso (variações aplicadas, `.qsf` restaurado byte a byte, falha de compilação tratada) | C8 |
| 1 | `sta_extract` | extração do atraso do relatório do Timing Analyzer (fixture do build c6c7) | C5 |
| 2 | `top_d*_c*` | topo completo (PLL e LUT comportamentais): sensor → laço → flags → pacote UART decodificado com CRC; atrasos 29,2 / 17,4 / 6,0 ns; catcher antigo satura e é marcado | C2, C3, C4, C7 |
| 2 | `top_pinmode1` | topo com `CHAIN_PIN_MODE=1` (4 entradas por LUT): mesma leitura que o modo normal | C8 (experimental) |
| 2 | `top_sta_fixture` | atraso **extraído** do `sta.summary` do build c6c7 (33,298 ns): k esperado 1734 | C5 |
| 2 | `top_sta_build` (`--sta`) | o mesmo com o relatório do build que você acabou de compilar | C5 |
| 3 | `chain_atoms_behav` | máscara `16'h5555` é inversor nas 16 combinações; cadeias de 50, 49 e 1 estágio: polaridade e atraso N × atraso/estágio nas duas bordas | C5 |
| 2/3 | `run_questa.sh` | mesmos testes com `altera_mf_ver` e `fiftyfivenm_ver` oficiais | **não executado** |

## Teste de mutação
`mutation_check.sh` copia o código, injeta um defeito por vez (16 ao todo: filtro com N+1 amostras, contador que não zera,
fase que não segura, saturação deslocada, MAX_STEPS truncado, `meas_seq` parado, `step_err` mudo, CRC com polinômio errado,
bytes trocados, bits `lock`/`alarm` trocados, heartbeat desligado, LUT que vira buffer, STEP_PS errado…) e exige que ao
menos um teste falhe. Resultado atual: **16 de 16 detectados**. Um mutante que sobrevive é uma lacuna da suíte.
Quando mudar o RTL, rode o script: ele também serve de rede de segurança para a própria suíte.

## Atualizar os vetores de referência
Se mudar o formato do pacote: edite `V` em `scripts/gen_golden_packets.py` (e o `host/uart_monitor.py`),
rode `python scripts/gen_golden_packets.py` e commite o `golden_packets.svh` novo.
