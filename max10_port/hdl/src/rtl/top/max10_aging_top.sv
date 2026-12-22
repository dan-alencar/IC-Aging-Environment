// ============================================================================
// Modulo: max10_aging_top
// Descricao: Modulo de topo que integra a PLL (aging_pll), o caminho critico
//            (critical_path_chain) e o nucleo do sensor de envelhecimento
//            (aging_sensor_core).
//
//            Um registrador de "lancamento" (launch) alterna de valor a
//            cada borda de sys_clk, injetando uma transicao na cadeia de
//            inversores a cada ciclo -- similar ao "critical_path_start"
//            mencionado na Fig. 8 do artigo de referencia.
//
// Pontos que quem mexe neste arquivo precisa saber:
//   * Laco continuo (C2/C3): scc_controller varre a fase do psclk (phaseupdown=0
//     = AVANCAR, +1 passo por pedido) ate o alarme confirmado, trava o resultado,
//     devolve a fase e repete. slack_count mostra a ULTIMA medicao valida.
//   * Passo de fase (C4): aging_pll.v pede vco_phase_shift_step = 96; o Fitter
//     realiza com VCO 1300 MHz (M=26), passo = 1/8 do periodo do VCO = 96,154 ps,
//     o PISO do MAX 10 (nao e herdado do Xilinx, cujo MMCM da 19,8 ps). Conferir
//     o valor efetivo no fit.rpt (PLL Summary). O host NAO usa constante: o
//     pacote UART v2 leva STEP_PS (docs/telemetry_v2.md).
//   * catcher_clk em 2,5 ns (26 passos; antes 10 ns, que saturava a leitura).
//   * Filtro de alarme (C6): o alarme so muda 1x por ciclo do catcher (5 MHz);
//     o controlador exige ALARM_FILTER_SAMPLES amostras CONSECUTIVAS do catcher.
//   * phasecounterselect = 3'b011 seleciona o contador C1 (psclk) como alvo do
//     deslocamento (000=todos, 001=M, 010=C0, 011=C1, 100=C2 -- MAX 10 Clocking
//     and PLL User Guide).
//   * u_scc_controller.pll_locked DEVE estar ligado a 'locked' da PLL: sem isso o
//     Quartus amarra a entrada em GND, rst_i fica preso em 1 e a FSM nunca sai de
//     S_IDLE (sintoma: LEDs de debug presos, slack_count sempre 0). O Connectivity
//     Check do Quartus avisa ("port ... not connected by instance").
//   * Historico: phasecounterselect e pll_locked ja foram perdidos uma vez por uma
//     reextracao do .zip antigo por cima da copia corrigida. Ao editar a partir de
//     uma copia nova, confirme que as duas coisas estao presentes.
// ============================================================================

module max10_aging_top #(
    // Geometria do sensor (C3/C4): DEVE refletir aging_pll.v.
    //   T_PS       periodo de sys_clk/psclk/catcher_clk (clk*_divide_by=10 sobre 50 MHz)
    //   C_PS       clk2_phase_shift (fase do catcher_clk)
    //   STEP_X1000 passo de fase em ps*1000 = 1/8 do periodo do VCO (C4: VCO 1300 MHz,
    //              M=26 -> 96,154 ps; piso do MAX 10). CONFERIR no fit.rpt (PLL Summary)
    //   MAX_STEPS  uma volta completa do psclk = T / passo (timeout da varredura)
    parameter integer T_PS       = 200000,
    parameter integer C_PS       = 2500,
    parameter integer STEP_X1000 = 96154,
    parameter integer MAX_STEPS  = (T_PS * 1000 + STEP_X1000 / 2) / STEP_X1000,
    // C6: amostras consecutivas do catcher_clk exigidas para confirmar o alarme
    parameter integer ALARM_FILTER_SAMPLES = 4,
    // C8 (EXPERIMENTAL): 0 = cadeia atual (so dataa); 1 = as 4 entradas de cada LUT ligadas ao mesmo no.
    // Ver critical_path_chain.sv. Padrao 0 = netlist identico ao validado em placa.
    parameter integer CHAIN_PIN_MODE = 0,
    // Numero de inversores do caminho critico (item 1.3 do checklist: DUTs de tamanhos diferentes). Padrao 50 = validado.
    parameter integer CHAIN_STAGES   = 50
)(
    input  wire clk50,               // MAX10_CLK1_50: oscilador on-board de 50 MHz
    input  wire adc_clk_10,           // ADC_CLK_10: 10 MHz on-board (PIN_N5), so para o ADC de temperatura
    input  wire cpu_resetn,           // KEY0: botao fisico, ATIVO EM NIVEL BAIXO
    output wire alarm,                // saida do sensor: erosao de slack / falha de timing
    output wire pll_locked,           // sinal de depuracao: indica se a PLL travou (locked)
    output wire calibrated,           // em 1 apos a primeira medicao valida (o laco continua medindo)
    output wire uart_txd,             // saida serial (ligar a um adaptador USB-TTL externo, ou futuramente ao ESP32)
    output wire [6:0] hex0,           // display de 7 segmentos: slack_count[3:0]   (nibble 0, menos significativo)
    output wire [6:0] hex1,           // display de 7 segmentos: slack_count[7:4]   (nibble 1)
    output wire [6:0] hex2,           // display de 7 segmentos: slack_count[11:8]  (nibble 2)
    output wire [6:0] hex3,           // display de 7 segmentos: slack_count[15:12] (nibble 3, mais significativo)

    // LEDs de depuracao: mostram o estado da FSM do scc_controller e o
    // nivel bruto de phasedone, para diagnostico no hardware real
    output wire dbg_phasedone,
    output wire dbg_idle,
    output wire dbg_step,
    output wire dbg_wait_low,
    output wire dbg_wait_high,
    output wire dbg_done,
    output wire dbg_alarm_sync  // alarm ja sincronizado no dominio scanclk (compare com o LEDR1/alarm bruto)
);

    // slack_count, launch_probe e critical_path_probe agora sao fios
    // INTERNOS (nao mais portas de topo) -- sao usados apenas para
    // alimentar os displays de 7 segmentos e a UART, nao precisam de
    // pino fisico proprio. Isso tambem resolve os 18 pinos sem
    // atribuicao (16 bits de slack_count + esses 2 probes).
    wire [15:0] slack_count;
    wire [15:0] meas_seq;
    wire [7:0]  step_err;
    wire        scc_lock_ok;
    wire        alarm_sync_w;
    wire launch_probe;
    wire critical_path_probe;

    // reset interno ativo em nivel ALTO, gerado a partir do botao (ativo em nivel baixo)
    wire reset = ~cpu_resetn;

    // ------------------------------------------------------------------
    // PLL: gera sys_clk (c0), psclk (c1, deslocamento dinamico) e
    // catcher_clk (c2, deslocamento fixo) a partir do clock de 50 MHz
    // ------------------------------------------------------------------
    wire sys_clk;
    wire psclk;
    wire catcher_clk;
    wire pll_phasedone;
    wire scc_phasestep;
    wire scc_phaseupdown;
    wire alarm_w;
    wire [5:0] scc_flags;   // {seq, pll_lost, timeout, at_origin, sat_hi, valid}

    aging_pll u_aging_pll (
        .inclk0            (clk50),
        .areset            (reset),

        // Controle de deslocamento dinamico de fase: agora vindo do scc_controller
        .phasecounterselect (3'b011),        // seleciona o contador c1 (psclk) -- CORRIGIDO (regrediu para 3'b100=c2 numa reextracao acidental; ver nota no cabecalho)
        .phaseupdown        (scc_phaseupdown),
        .phasestep          (scc_phasestep),
        .scanclk            (clk50),         // clock do scan chain interno da PLL

        .c0                (sys_clk),
        .c1                (psclk),
        .c2                (catcher_clk),
        .phasedone         (pll_phasedone),
        .locked            (pll_locked)
    );
	 
	 // ------------------------------------------------------------------
    // Controlador SCC: avanca a fase do psclk (phaseupdown=0) ate o alarme confirmado
    // ------------------------------------------------------------------
    // Geometria do sensor: parametros do topo (acima). Se algo mudar em
    // aging_pll.v, mude la: o detector de saturacao e o MAX_STEPS usam estes valores.
    scc_controller #(
        .COUNT_WIDTH (16),
        .T_PS        (T_PS),
        .C_PS        (C_PS),
        .STEP_X1000  (STEP_X1000),
        .MAX_STEPS   (MAX_STEPS),
        .ALARM_FILTER_SAMPLES (ALARM_FILTER_SAMPLES)
    ) u_scc_controller (
        .scanclk      (clk50),
        .catcher_clk  (catcher_clk),   // C6: o filtro de alarme roda no dominio do catcher
        .reset        (reset),
        .pll_locked   (pll_locked),   // RECONECTADO -- estava ausente (Connectivity Check confirmou:
                                        // porta nao conectada = amarrada em GND, prendendo rst_i em 1
                                        // para sempre; causa do travamento com reset permanente)
        .alarm        (alarm_w),
        .phasedone    (pll_phasedone),
        .phasestep    (scc_phasestep),
        .phaseupdown  (scc_phaseupdown),
        .slack_count  (slack_count),
        .calibrated   (calibrated),
        .flags        (scc_flags),
        .meas_seq     (meas_seq),
        .step_err     (step_err),
        .lock_ok      (scc_lock_ok),
        .dbg_idle       (dbg_idle),
        .dbg_step       (dbg_step),
        .dbg_wait_low   (dbg_wait_low),
        .dbg_wait_high  (dbg_wait_high),
        .dbg_done       (dbg_done),
        .dbg_alarm_sync (alarm_sync_w)
    );

    assign dbg_alarm_sync = alarm_sync_w;
    assign dbg_phasedone = pll_phasedone;

    // ------------------------------------------------------------------
    // Registrador de lancamento: alterna de valor a cada ciclo de sys_clk,
    // gerando uma transicao que percorre a cadeia de inversores
    // ------------------------------------------------------------------
    reg launch;

    always @(posedge sys_clk or posedge reset) begin
        if (reset)
            launch <= 1'b0;
        else
            launch <= ~launch;
    end

    wire critical_path_out;

    // Caminho critico: cadeia de 50 inversores (LUTs WYSIWYG)
    critical_path_chain #(
        .NUM_STAGES (CHAIN_STAGES),
        .PIN_MODE   (CHAIN_PIN_MODE)
    ) u_critical_path (
        .in  (launch),
        .out (critical_path_out)
    );

    // Nucleo do sensor de envelhecimento
    aging_sensor_core u_aging_sensor (
        .critical_path (critical_path_out),
        .sys_clk       (sys_clk),
        .psclk         (psclk),
        .catcher_clk   (catcher_clk),
        .reset         (reset),
        .alarm         (alarm_w)
    );

    assign alarm = alarm_w;

    // ------------------------------------------------------------------
    // F3: temperatura do nucleo (TSD interno, ADC1) e sonda JTAG que
    // publica slack + temperatura juntos (scripts/medir.tcl)
    // ------------------------------------------------------------------
    wire [15:0] temp_code_x16;

    temp_monitor u_temp (
        .clk_50    (clk50),
        .clk_10    (adc_clk_10),
        .code_x16  (temp_code_x16),
        .heartbeat ()
    );

    slack_probe u_slack_probe (
        .clk           (clk50),
        .reset         (reset),
        .meas_seq      (meas_seq),
        .slack_count   (slack_count),
        .flags         (scc_flags),
        .lock          (scc_lock_ok),
        .step_err      (step_err),
        .temp_code_x16 (temp_code_x16)
    );

    // Probes de depuracao (uteis para observar no Signal Tap depois)
    assign launch_probe          = launch;
    assign critical_path_probe   = critical_path_out;

    // ------------------------------------------------------------------
    // UART: envia slack_count, calibrated e alarm periodicamente.
    // Usa clk50 diretamente (nao sys_clk) para funcionar de forma
    // independente/robusta, mesmo se a PLL nao estiver travada ainda.
    // ------------------------------------------------------------------
    uart_packet_sender #(
        .CLK_FREQ_HZ      (50_000_000),
        .BAUD_RATE        (115200),
        .HEARTBEAT_MS     (1000),
        .STEP_PS_X100     ((STEP_X1000 + 5) / 10)   // 96154 -> 9615 (centesimos de ps)
    ) u_uart_sender (
        .clk          (clk50),
        .reset        (reset),
        .meas_seq     (meas_seq),
        .slack_count  (slack_count),
        .calibrated   (calibrated),
        .flags        (scc_flags),
        .alarm        (alarm_sync_w),   // C7: alarm SINCRONIZADO (antes: bruto, de outro dominio)
        .lock         (scc_lock_ok),
        .step_err     (step_err),
        .tsd          (temp_code_x16),   // F3: codigo do ADC TSD x 16 (docs/telemetry_v2.md)
        .uart_txd     (uart_txd)
    );

    // ------------------------------------------------------------------
    // Displays de 7 segmentos: mostram os 16 bits COMPLETOS de
    // slack_count em hexadecimal (0000-FFFF), para verificacao visual
    // direto na placa, sem precisar de PC.
    //
    // ANTES, so hex0/hex1 existiam (8 bits, 0-255): com margens de
    // dezenas ou centenas de ns e passo de ~96 ps, o numero real de
    // incrementos facilmente ultrapassa 255 e da a volta (wraparound)
    // silenciosamente -- o valor exibido parecia pequeno mesmo quando
    // o sensor tinha calibrado corretamente com uma contagem bem maior.
    // Com os 4 displays, o valor mostrado e sempre o slack_count real,
    // sem ambiguidade.
    // ------------------------------------------------------------------
    hex7seg u_hex0 (
        .hex_in (slack_count[3:0]),
        .seg    (hex0)
    );

    hex7seg u_hex1 (
        .hex_in (slack_count[7:4]),
        .seg    (hex1)
    );

    hex7seg u_hex2 (
        .hex_in (slack_count[11:8]),
        .seg    (hex2)
    );

    hex7seg u_hex3 (
        .hex_in (slack_count[15:12]),
        .seg    (hex3)
    );

endmodule
