// ============================================================================
// uart_packet_tb -- nivel 1 (unitario): uart_packet_sender + uart_tx, C7.
// Compara os 15 bytes recebidos com vetores de REFERENCIA gerados pelo codificador do host
// (Python, scripts/gen_golden_packets.py): RTL e host se verificam mutuamente.
// Verifica: bytes identicos (inclui CRC16, ordem LE, flags, A5 5A dentro da carga util, seq que da
// a volta), pacote consistente mesmo se as entradas mudam durante o envio (snapshot), nenhum pacote
// sem medida nova nem heartbeat, medida nova durante o envio fica pendente e e enviada depois,
// heartbeat repete o ultimo pacote.   Resultado: PASS/FAIL.
// ============================================================================
`timescale 1ps/1ps
`include "golden_packets.svh"

module pkt_rx (input wire txd, output reg [119:0] last, output reg [31:0] npk, output reg [31:0] nbytes);
    localparam integer BIT_PS = 434 * 20000;
    reg [7:0] b; integer i, k; reg [119:0] acc;
    initial begin last = 0; npk = 0; nbytes = 0; k = 0; acc = 0; end
    always begin
        @(negedge txd);
        #(BIT_PS/2);
        for (i = 0; i < 8; i = i + 1) begin #(BIT_PS); b[i] = txd; end
        #(BIT_PS);
        acc[8*k +: 8] = b; k = k + 1; nbytes = nbytes + 1;
        if (k == 15) begin last = acc; npk = npk + 1; k = 0; end
    end
endmodule

module uart_packet_tb;
    reg clk = 0, reset = 1;
    always #10000 clk = ~clk;

    reg [15:0] meas_seq = 0, slack = 0, tsd = 0; reg [5:0] flags = 0;
    reg calibrated = 0, alarm = 0, lock = 0; reg [7:0] step_err = 0;
    wire txA, txB;
    wire [119:0] lastA, lastB; wire [31:0] npkA, nbA, npkB, nbB;

    // A: heartbeat praticamente desligado (so medidas novas disparam)
    uart_packet_sender #(.HEARTBEAT_MS(100000)) dutA (.clk(clk), .reset(reset), .meas_seq(meas_seq),
        .slack_count(slack), .flags(flags), .calibrated(calibrated), .alarm(alarm), .lock(lock),
        .step_err(step_err), .tsd(tsd), .uart_txd(txA));
    pkt_rx rxA (.txd(txA), .last(lastA), .npk(npkA), .nbytes(nbA));

    // B: heartbeat de 2 ms, entradas fixas no vetor 0 (seq=1: primeiro pacote sai ja por medida nova)
    reg [15:0] bseq = 0, bslack = 0, btsd = 0; reg [5:0] bflags = 0; reg bcal = 0, balarm = 0, block = 0; reg [7:0] bserr = 0;
    uart_packet_sender #(.HEARTBEAT_MS(2)) dutB (.clk(clk), .reset(reset), .meas_seq(bseq),
        .slack_count(bslack), .flags(bflags), .calibrated(bcal), .alarm(balarm), .lock(block),
        .step_err(bserr), .tsd(btsd), .uart_txd(txB));
    pkt_rx rxB (.txd(txB), .last(lastB), .npk(npkB), .nbytes(nbB));

    integer errors = 0, i, t;
    reg [119:0] exp0;

    task drive(input integer idx);   // coloca o vetor idx nas entradas de A (seq por ultimo)
        begin
            load_vec(idx);
            slack = v_cnt; tsd = v_tsd; step_err = v_step_err;
            flags = {1'b0, v_lost, v_to, v_org, v_sat, v_valid};
            calibrated = v_cal; alarm = v_alarm; lock = v_lock;
            #1000 meas_seq = v_seq;
        end
    endtask

    task wait_pkt(input [31:0] base, input integer ms);   // espera npkA > base, ate ms milissegundos
        begin t = 0; while (npkA <= base && t < ms * 1000) begin #1000000; t = t + 1; end end
    endtask

    task check(input [119:0] got, input [119:0] exp, input [255:0] what);
        begin
            if (got !== exp) begin
                errors = errors + 1;
                $display("FALHA %0s\n   recebido=%h\n   esperado=%h", what, got, exp);
            end
        end
    endtask

    // B: todo pacote (medida + heartbeats) deve ser identico ao vetor 0
    integer bmis = 0; reg [31:0] bprev = 0;
    always @(npkB) if (npkB != bprev) begin bprev = npkB; if (lastB !== exp0) bmis = bmis + 1; end

    reg [31:0] base, nb0;
    initial begin
        load_vec(0); exp0 = v_exp;
        bseq = v_seq; bslack = v_cnt; btsd = v_tsd; bserr = v_step_err;
        bflags = {1'b0, v_lost, v_to, v_org, v_sat, v_valid}; bcal = v_cal; balarm = v_alarm; block = v_lock;
        #100000 reset = 0;

        // 1) todos os vetores de referencia
        for (i = 0; i < NV; i = i + 1) begin
            base = npkA;
            drive(i);
            wait_pkt(base, 5);
            load_vec(i);
            if (npkA != base + 1) begin errors = errors + 1; $display("FALHA vetor %0d: pacote nao chegou", i); end
            else check(lastA, v_exp, "vetor");
        end

        // 2) snapshot: muda os dados (nao a seq) no meio do envio; pacote sai com os valores do disparo
        base = npkA; nb0 = nbA;
        drive(1);
        t = 0; while (nbA < nb0 + 4 && t < 3000) begin #1000000; t = t + 1; end
        slack = 16'h1111; flags = 6'h3F; step_err = 8'd77; tsd = 16'hBEEF; alarm = ~alarm; lock = ~lock; calibrated = ~calibrated;
        wait_pkt(base, 5);
        load_vec(1); check(lastA, v_exp, "snapshot (dados mudaram durante o envio)");
        // 3) sem medida nova e sem heartbeat: nenhum pacote extra
        nb0 = nbA;
        #4_000_000_000;               // 4 ms (3 vezes o tempo de um pacote)
        if (nbA != nb0) begin errors = errors + 1; $display("FALHA: bytes enviados sem medida nova nem heartbeat"); end

        // 4) medida nova durante o envio fica pendente e sai depois, com os dados dela
        base = npkA; nb0 = nbA;
        drive(2);
        t = 0; while (nbA < nb0 + 4 && t < 3000) begin #1000000; t = t + 1; end
        drive(3);                                  // chega com o pacote 2 ainda em transmissao
        wait_pkt(base, 5);      load_vec(2); check(lastA, v_exp, "pendente: pacote em andamento");
        wait_pkt(base + 1, 5);  load_vec(3); check(lastA, v_exp, "pendente: pacote da medida que chegou durante o envio");
        if (npkA != base + 2) begin errors = errors + 1; $display("FALHA: esperava 2 pacotes, vieram %0d", npkA - base); end

        // 5) heartbeat de B: ate aqui ja passaram >20 ms
        if (npkB < 4) begin errors = errors + 1; $display("FALHA: heartbeat enviou so %0d pacotes", npkB); end
        if (bmis != 0) begin errors = errors + 1; $display("FALHA: %0d pacotes de heartbeat diferentes do vetor 0", bmis); end

        if (errors == 0) $display("PASS (%0d vetores, snapshot, pendente, heartbeat=%0d pacotes)", NV, npkB);
        else $display("FAIL (%0d erros)", errors);
        $finish;
    end
endmodule
