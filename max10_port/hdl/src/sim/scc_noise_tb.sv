// ============================================================================
// scc_noise_tb -- C6 no CONTROLADOR: ruido (alarme intermitente) no ULTIMO passo
// antes da borda real. Cada amostra do catcher vem com alarme espurio com
// probabilidade Q%. Uma "parada prematura" e uma medida que termina um passo cedo
// (k = k_real - 1). Tambem verifica que NAO ha estouro (k > k_real): o controlador
// segura a fase enquanto confirma, entao o ponto de parada continua exato.
// NOTA: na pratica a taxa fica ~2-3x acima de Q^N, porque o passo fica parado ~4-5 amostras
// (varias janelas de N amostras por passo) e o controlador segura a fase enquanto confirma.
// O filtro isolado bate Q^N exatamente (alarm_filter_tb).
//   +parametros: N_FILT (amostras exigidas), Q (% de ruido), MEAS (n. de medidas)
// Geometria reduzida (T = 20 ns) so para a simulacao ser rapida.
// ============================================================================
`timescale 1ns/1ps
module scc_noise_tb;
    parameter integer N_FILT = 4, Q = 50, MEAS = 300;
    parameter integer MIN_EARLY = 0, MAX_EARLY = 1000;   // faixa aceita de paradas prematuras
    localparam integer T_PS = 20000, C_PS = 2500, STEP_X1000 = 96154, D_PS = 10000;
    localparam integer K_REAL = ((T_PS - D_PS) * 1000) / STEP_X1000 + 1;   // 104

    reg scanclk = 0;  always #10 scanclk = ~scanclk;
    reg catcher_clk = 0;  initial begin #3.3; forever #100 catcher_clk = ~catcher_clk; end
    reg reset = 1, pll_locked = 0;
    integer p = 0, seed = 777;
    reg noise = 0;

    wire phasestep, phaseupdown, calibrated, dbg_idle, dbg_step, dbg_wait_low, dbg_wait_high, dbg_done,
         dbg_alarm_sync, lock_ok;
    wire [15:0] slack_count, meas_seq; wire [7:0] step_err; wire [5:0] flags;
    reg alarm_ff = 0;

    wire real_alarm = (p * STEP_X1000 > (T_PS - D_PS) * 1000);
    always @(posedge catcher_clk) begin
        noise    <= (($random(seed) & 32'h7fffffff) % 100) < Q;
        alarm_ff <= real_alarm | ((p == K_REAL - 1) & noise);     // p = k_real-1 -> ultimo passo SEM alarme real
    end

    scc_controller #(.T_PS(T_PS), .C_PS(C_PS), .STEP_X1000(STEP_X1000),
                     .ALARM_FILTER_SAMPLES(N_FILT), .GAP_CYCLES(60), .SETTLE_CYCLES(64))
    dut (.scanclk(scanclk), .catcher_clk(catcher_clk), .reset(reset), .pll_locked(pll_locked),
         .alarm(alarm_ff), .phasedone(1'b1), .phasestep(phasestep), .phaseupdown(phaseupdown),
         .slack_count(slack_count), .calibrated(calibrated), .flags(flags),
         .meas_seq(meas_seq), .step_err(step_err), .lock_ok(lock_ok),
         .dbg_idle(dbg_idle), .dbg_step(dbg_step), .dbg_wait_low(dbg_wait_low),
         .dbg_wait_high(dbg_wait_high), .dbg_done(dbg_done), .dbg_alarm_sync(dbg_alarm_sync));

    reg ps_d = 0;
    always @(posedge scanclk) begin
        ps_d <= phasestep;
        if (phasestep && !ps_d) p <= p + (phaseupdown ? -1 : 1);
    end

    integer m = 0, early = 0, late = 0, ok = 0, other = 0, last_seq = 0;
    initial begin
        repeat (10) @(posedge scanclk); reset = 0; repeat (5) @(posedge scanclk); pll_locked = 1;
        while (m < MEAS) begin
            @(posedge scanclk);
            if (meas_seq != last_seq[15:0]) begin
                last_seq = meas_seq; m = m + 1;
                if (slack_count == K_REAL)          ok    = ok + 1;
                else if (slack_count == K_REAL - 1) early = early + 1;
                else if (slack_count >  K_REAL)     late  = late + 1;
                else                                other = other + 1;
            end
        end
        $display("N=%0d Q=%0d%%: medidas=%0d  exatas(k=%0d)=%0d  PREMATURAS(k-1)=%0d (%0.1f%%)  estouro(k>%0d)=%0d  outras=%0d",
                 N_FILT, Q, MEAS, K_REAL, ok, early, 100.0*early/MEAS, K_REAL, late, other);
        if (late != 0 || other != 0) $display("FAIL (estouro ou valor inesperado)");
        else if (early < MIN_EARLY || early > MAX_EARLY)
            $display("FAIL (prematuras=%0d fora de [%0d,%0d])", early, MIN_EARLY, MAX_EARLY);
        else $display("PASS");
        $finish;
    end
    initial begin #4_000_000_000; $display("FAIL: watchdog"); $finish; end
endmodule
