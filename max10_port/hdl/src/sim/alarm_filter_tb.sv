// ============================================================================
// alarm_filter_tb -- C6: o filtro conta AMOSTRAS do catcher (nao ciclos de 50 MHz).
//  (a) placar exato: alarm_ok(i) == AND das ultimas N amostras (para N = 1..8)
//  (b) alarme intermitente com probabilidade p: a taxa de saida em 1 deve ser p^N
//      (criterio do relatorio: "taxa de parada prematura deve bater com p^N")
// ============================================================================
`timescale 1ns/1ps
module alarm_filter_tb;
    integer N;
    reg clk = 0; always #100 clk = ~clk;       // catcher 5 MHz
    reg in = 0;
    wire ok1, ok2, ok3, ok4, ok8;
    alarm_filter #(.SAMPLES(1)) f1 (.clk(clk), .alarm_in(in), .alarm_ok(ok1));
    alarm_filter #(.SAMPLES(2)) f2 (.clk(clk), .alarm_in(in), .alarm_ok(ok2));
    alarm_filter #(.SAMPLES(3)) f3 (.clk(clk), .alarm_in(in), .alarm_ok(ok3));
    alarm_filter #(.SAMPLES(4)) f4 (.clk(clk), .alarm_in(in), .alarm_ok(ok4));
    alarm_filter #(.SAMPLES(8)) f8 (.clk(clk), .alarm_in(in), .alarm_ok(ok8));

    integer errors = 0, i, t;
    reg [31:0] hist = 0;                       // historico das amostras (bit0 = mais recente)
    integer ones1 = 0, ones2 = 0, ones3 = 0, ones4 = 0, ones8 = 0, total = 0;
    integer seed = 12345;
    integer P_NUM;                              // p = P_NUM / 100

    // modelo: o que o filtro deve dar DEPOIS da borda em que 'in' foi amostrado
    function exp_ok(input integer n, input [31:0] h);
        reg [31:0] m;
        begin m = (32'd1 << n) - 1; exp_ok = ((h & m) == m); end
    endfunction

    initial begin
        for (P_NUM = 50; P_NUM <= 80; P_NUM = P_NUM + 30) begin
            ones1 = 0; ones2 = 0; ones3 = 0; ones4 = 0; ones8 = 0; total = 0; hist = 0;
            for (t = 0; t < 200000; t = t + 1) begin
                in = (($random(seed) & 32'h7fffffff) % 100) < P_NUM;
                @(posedge clk);                  // amostra 'in'
                hist = {hist[30:0], in};
                #1;                              // deixa o <= assentar
                if (ok1 !== exp_ok(1, hist)) errors = errors + 1;
                if (ok2 !== exp_ok(2, hist)) errors = errors + 1;
                if (ok3 !== exp_ok(3, hist)) errors = errors + 1;
                if (ok4 !== exp_ok(4, hist)) errors = errors + 1;
                if (ok8 !== exp_ok(8, hist)) errors = errors + 1;
                ones1 = ones1 + ok1; ones2 = ones2 + ok2; ones3 = ones3 + ok3; ones4 = ones4 + ok4; ones8 = ones8 + ok8;
                total = total + 1;
            end
            $display("p=%0d%%: taxa(N=1)=%f p^1=%f | N=2 %f vs %f | N=3 %f vs %f | N=4 %f vs %f | N=8 %f vs %f",
                P_NUM,
                ones1*1.0/total, (P_NUM/100.0),
                ones2*1.0/total, (P_NUM/100.0)**2,
                ones3*1.0/total, (P_NUM/100.0)**3,
                ones4*1.0/total, (P_NUM/100.0)**4,
                ones8*1.0/total, (P_NUM/100.0)**8);
            // tolerancia: 4 desvios-padrao de uma binomial (amostras correlacionadas => folga x3)
            if (!(((ones4*1.0/total) - (P_NUM/100.0)**4) < 0.01 && ((ones4*1.0/total) - (P_NUM/100.0)**4) > -0.01)) begin
                errors = errors + 1; $display("FALHA: taxa N=4 fora de p^N"); end
            if (!(((ones3*1.0/total) - (P_NUM/100.0)**3) < 0.01 && ((ones3*1.0/total) - (P_NUM/100.0)**3) > -0.01)) begin
                errors = errors + 1; $display("FALHA: taxa N=3 fora de p^N"); end
        end
        // independencia de scanclk: um alarme que dura MENOS de N amostras nunca confirma
        in = 0; repeat (5) @(posedge clk); #1;
        in = 1; repeat (3) @(posedge clk); #1;
        if (ok4 !== 1'b0) begin errors = errors + 1; $display("FALHA: 3 amostras confirmaram N=4"); end
        @(posedge clk); #1;
        if (ok4 !== 1'b1) begin errors = errors + 1; $display("FALHA: 4a amostra nao confirmou N=4"); end
        in = 0; @(posedge clk); #1;
        if (ok4 !== 1'b0) begin errors = errors + 1; $display("FALHA: amostra 0 nao derrubou"); end
        if (errors == 0) $display("PASS"); else $display("FAIL (%0d erros)", errors);
        $finish;
    end
endmodule
