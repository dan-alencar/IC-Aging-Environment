// ============================================================================
// max10_top_tb -- integracao do TOPO com modelos comportamentais (PLL e LUT).
// Verifica de ponta a ponta: sensor -> laco continuo -> flags -> pacote UART.
//   +EXPECT_K=<n>   leitura esperada pela formula; -1 = nao checar (medida saturada)
//   +EXPECT_SAT=0|1 flag sat_hi esperada
// Atraso da cadeia d = 50 * STAGE_DELAY_PS ; catcher = CATCHER_PS (macros).
// ATENCAO: modelos simplificados -- isto NAO substitui Questa+ALTPLL oficial
// nem a validacao em placa.
// ============================================================================
`timescale 1ps/1ps
module max10_top_tb;
    reg clk50 = 0, cpu_resetn = 1;   // 1 -> 0 em t=1ps gera a borda de reset (ver initial)
    always #10000 clk50 = ~clk50;

    wire alarm, pll_locked, calibrated, uart_txd;
    wire [6:0] hex0, hex1, hex2, hex3;
    wire dbg_phasedone, dbg_idle, dbg_step, dbg_wait_low, dbg_wait_high, dbg_done, dbg_alarm_sync;

    max10_aging_top dut (.clk50(clk50), .adc_clk_10(1'b0), .cpu_resetn(cpu_resetn), .alarm(alarm),
        .pll_locked(pll_locked), .calibrated(calibrated), .uart_txd(uart_txd),
        .hex0(hex0), .hex1(hex1), .hex2(hex2), .hex3(hex3),
        .dbg_phasedone(dbg_phasedone), .dbg_idle(dbg_idle), .dbg_step(dbg_step),
        .dbg_wait_low(dbg_wait_low), .dbg_wait_high(dbg_wait_high),
        .dbg_done(dbg_done), .dbg_alarm_sync(dbg_alarm_sync));

    defparam dut.u_uart_sender.HEARTBEAT_MS = 1;   // heartbeat rapido na sim
    // O detector de saturacao do controlador precisa conhecer o catcher REAL da PLL
    // (no projeto, max10_aging_top.sv repete C_PS=2500 = clk2_phase_shift de aging_pll.v).
    defparam dut.u_scc_controller.C_PS = `CATCHER_PS;
`ifdef PIN_MODE
    defparam dut.CHAIN_PIN_MODE = `PIN_MODE;   // C8 experimental: 4 entradas de cada LUT ligadas ao mesmo no
`endif

    // ---- receptor UART 115200 8N1 (434 ciclos de 20 ns por bit) + decodificador do pacote v2 (C7) ----
    localparam integer BIT_PS = 434 * 20000;
    reg [7:0] rxb; integer i;
    reg [7:0] f [0:14]; integer fi = 0;
    integer frames = 0, bad = 0, last_slack = 0, last_flags = 0, last_seq16 = -1;
    integer seq_gaps = 0, seq_changes = 0, last_steppsx100 = 0, last_errsteps = 0, bad_hdr = 0;
    reg [15:0] crc_c;

    function [15:0] crc_b(input [15:0] c, input [7:0] b);
        integer k; reg [15:0] x;
        begin x = c ^ {8'h00, b};
            for (k = 0; k < 8; k = k + 1) x = x[0] ? ((x >> 1) ^ 16'hA001) : (x >> 1);
            crc_b = x; end
    endfunction

    integer q;
    always begin
        @(negedge uart_txd);
        #(BIT_PS/2);
        for (i = 0; i < 8; i = i + 1) begin #(BIT_PS); rxb[i] = uart_txd; end
        #(BIT_PS);   // stop bit
        if (fi == 0 && rxb != 8'hA5) begin /* ressincroniza */ end
        else if (fi == 1 && rxb != 8'h5A) begin bad_hdr = bad_hdr + 1; fi = 0; end
        else begin
            f[fi] = rxb; fi = fi + 1;
            if (fi == 15) begin
                fi = 0;
                crc_c = 16'hFFFF;
                for (q = 0; q < 13; q = q + 1) crc_c = crc_b(crc_c, f[q]);
                if (crc_c != {f[14], f[13]} || f[2] != 8'd2) bad = bad + 1;
                else begin
                    frames = frames + 1;
                    if (frames == 3) $display("PACOTE_HEX %02x %02x %02x %02x %02x %02x %02x %02x %02x %02x %02x %02x %02x %02x %02x", f[0],f[1],f[2],f[3],f[4],f[5],f[6],f[7],f[8],f[9],f[10],f[11],f[12],f[13],f[14]);
                    last_seq16 = (last_seq16 == -1) ? -1 : last_seq16;
                    if (last_seq16 != -1 && {f[4], f[3]} != last_seq16[15:0]) begin
                        seq_changes = seq_changes + 1;
                        if ({f[4], f[3]} != last_seq16[15:0] + 16'd1) seq_gaps = seq_gaps + 1;
                    end
                    last_seq16 = {f[4], f[3]};
                    last_slack = {f[6], f[5]}; last_flags = f[7]; last_errsteps = f[8];
                    last_steppsx100 = {f[10], f[9]};
                end
            end
        end
    end

    integer exp_k = -1, exp_sat = 0, errors = 0;
    initial begin
        if (!$value$plusargs("EXPECT_K=%d", exp_k)) exp_k = -1;
        if (!$value$plusargs("EXPECT_SAT=%d", exp_sat)) exp_sat = 0;
        #1 cpu_resetn = 0;      // borda de reset (assincrona) -- inicializa launch/FFs
        #100000 cpu_resetn = 1;
        // ~4 medicoes completas (cada uma ~6 ms com o passo de 96 ps)
        #28_000_000_000;
        $display("pacotes v2 validos=%0d  CRC/versao_ruins=%0d  cabecalho_ruim=%0d  medidas_distintas=%0d  lacunas_de_seq=%0d",
                 frames, bad, bad_hdr, seq_changes, seq_gaps);
        $display("ultimo pacote: seq=%0d contagem=%0d (0x%04h) flags=%b [valid=%b sat=%b fora_faixa=%b alarm=%b lock=%b lost=%b calib=%b] step_err=%0d STEP_PS=%0d/100 ps",
                 last_seq16, last_slack, last_slack[15:0], last_flags[7:0], last_flags[0], last_flags[1], last_flags[2],
                 last_flags[3], last_flags[4], last_flags[5], last_flags[6], last_errsteps, last_steppsx100);
        $display("d_caminho=%0d ps  catcher=%0d ps  esperado k=%0d sat=%0d", (50 * `STAGE_DELAY_PS), `CATCHER_PS, exp_k, exp_sat);
        if (frames < 5)           begin errors = errors + 1; $display("FALHA: poucos pacotes"); end
        if (bad != 0)             begin errors = errors + 1; $display("FALHA: CRC ou versao"); end
        if (bad_hdr != 0)         begin errors = errors + 1; $display("FALHA: cabecalho"); end
        if (seq_changes < 2)      begin errors = errors + 1; $display("FALHA: seq nao avanca (um pacote por medida)"); end
        if (seq_gaps != 0)        begin errors = errors + 1; $display("FALHA: lacuna de sequencia (pacote perdido)"); end
        if (last_steppsx100 != 9615) begin errors = errors + 1; $display("FALHA: STEP_PS no pacote"); end
        if (exp_k >= 0 && last_slack != exp_k) begin errors = errors + 1; $display("FALHA: k"); end
        if (last_flags[1] !== exp_sat[0])       begin errors = errors + 1; $display("FALHA: flag sat"); end
        if (last_flags[0] !== ~exp_sat[0])      begin errors = errors + 1; $display("FALHA: valid (esperado %0d: saturada => invalida)", ~exp_sat[0]); end
        if (last_flags[4] !== 1'b1)             begin errors = errors + 1; $display("FALHA: bit lock"); end
        if ({f[12], f[11]} != 16'hE520)         begin errors = errors + 1; $display("FALHA: temperatura no pacote"); end
        if (last_flags[7] !== 1'b0)             begin errors = errors + 1; $display("FALHA: bit reservado"); end
        if (errors == 0) $display("PASS"); else $display("FAIL");
        $finish;
    end
endmodule
