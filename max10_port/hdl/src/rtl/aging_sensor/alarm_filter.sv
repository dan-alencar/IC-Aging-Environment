// ============================================================================
// Modulo: alarm_filter   (C6 -- filtro de alarme no dominio do catcher)
// Descricao: exige SAMPLES amostras CONSECUTIVAS de alarm_in == 1, onde cada
//            amostra e uma borda de subida de clk (= catcher_clk, a mesma que
//            captura ff_alarm_q). alarm_ok sobe na N-esima amostra consecutiva
//            e cai na primeira amostra 0.
//
// Por que aqui e nao no controlador (scanclk, 50 MHz): o alarme so pode mudar a
// cada ciclo do catcher (5 MHz), entao cada valor aparece ~10 vezes em scanclk.
// Contar 16 ciclos de 50 MHz equivalia a ~1,6 amostras independentes. Contando
// no dominio do catcher, N e N amostras independentes de verdade (relatorio C6).
//
// Sem reset: o contador se auto-corrige (qualquer amostra 0 o zera) e os valores
// iniciais vem da inicializacao dos registradores (initial). Isso evita um caminho
// de reset entre dominios de clock. A saida e UM bit; o consumidor a sincroniza.
// ============================================================================
module alarm_filter #(
    parameter integer SAMPLES = 4          // >= 1
)(
    input  wire clk,        // catcher_clk
    input  wire alarm_in,   // ff_alarm_q (mesmo dominio)
    output reg  alarm_ok
);
    reg [7:0] cnt;
    initial begin cnt = 8'd0; alarm_ok = 1'b0; end

    always @(posedge clk) begin
        if (!alarm_in) begin
            cnt      <= 8'd0;
            alarm_ok <= 1'b0;
        end else begin
            if (cnt < SAMPLES[7:0]) cnt <= cnt + 8'd1;
            alarm_ok <= (cnt >= SAMPLES[7:0] - 8'd1);   // esta e a N-esima amostra consecutiva
        end
    end
endmodule
