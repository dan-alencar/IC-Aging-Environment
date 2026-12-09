// ============================================================================
// chain_atoms_tb -- nivel 3 (atomos): a cadeia REAL (critical_path_chain com as LUTs
// fiftyfivenm_lcell_comb) e a logica dos lut_mask.
// Verifica: (a) a mascara 16'h5555 e um inversor puro para as 16 combinacoes das 4 entradas;
// (b) a cadeia de N estagios tem polaridade (-1)^N e atraso N x atraso_por_estagio nas DUAS bordas;
// (c) o atraso nao depende do valor anterior (sem estado escondido).
// (+define+NO_DELAY_CHECK: pula so a checagem de atraso, para a celula oficial sem atraso.)
// Aqui roda com o MODELO COMPORTAMENTAL da celula (Icarus). Com a biblioteca OFICIAL da Intel
// (-L fiftyfivenm_ver) o mesmo teste roda em Questa: scripts/run_questa.sh atoms (nao executado aqui).
// ============================================================================
`ifndef STAGE_DELAY_PS
 `define STAGE_DELAY_PS 348
`endif
`timescale 1ps/1ps
module chain_atoms_tb;
    integer errors = 0, i;

    // (a) truth table da LUT usada na cadeia
    reg [3:0] sel; wire cell_o;
    fiftyfivenm_lcell_comb #(.lut_mask(16'h5555)) u_cell (.dataa(sel[0]), .datab(sel[1]), .datac(sel[2]), .datad(sel[3]), .combout(cell_o));

    // (a2) PIN_MODE=1 (experimental): mascara 7FFF = ~(a&b&c&d)
    reg [3:0] sel2; wire cell2_o;
    fiftyfivenm_lcell_comb #(.lut_mask(16'h7FFF)) u_cell2 (.dataa(sel2[0]), .datab(sel2[1]), .datac(sel2[2]), .datad(sel2[3]), .combout(cell2_o));

    // (b) cadeias de 50, 49 e 1 estagios
    reg in = 0;
    wire o50, o49, o1, o50m1, o49m1;
    critical_path_chain #(.NUM_STAGES(50)) c50 (.in(in), .out(o50));
    critical_path_chain #(.NUM_STAGES(49)) c49 (.in(in), .out(o49));
    critical_path_chain #(.NUM_STAGES(1))  c1  (.in(in), .out(o1));
    critical_path_chain #(.NUM_STAGES(50), .PIN_MODE(1)) c50m1 (.in(in), .out(o50m1));
    critical_path_chain #(.NUM_STAGES(49), .PIN_MODE(1)) c49m1 (.in(in), .out(o49m1));

    time t0;
    task edge_check(input val, input integer n, input [127:0] name, input integer which);
        // aplica 'val' na entrada e mede quando a saida atinge o valor final esperado
        reg exp_final; time dt; reg got;
        begin
            exp_final = (n % 2) ? ~val : val;
            t0 = $time; in = val;
            // espera n*atraso + folga e confere o instante da mudanca
            #(n * `STAGE_DELAY_PS - 1);
            got = (which == 0) ? o50 : (which == 1) ? o49 : (which == 2) ? o1 : (which == 3) ? o50m1 : o49m1;
`ifndef NO_DELAY_CHECK   // celula oficial em simulacao funcional tem atraso zero: so a logica e verificada
            if (got === exp_final) begin errors = errors + 1; $display("FALHA %0s: saida mudou ANTES de N x atraso (%0d ps)", name, n * `STAGE_DELAY_PS - 1); end
`endif
            #2;
            got = (which == 0) ? o50 : (which == 1) ? o49 : (which == 2) ? o1 : (which == 3) ? o50m1 : o49m1;
            if (got !== exp_final) begin errors = errors + 1; $display("FALHA %0s: saida=%b esperado=%b apos N x atraso", name, got, exp_final); end
            #5000;
        end
    endtask

    initial begin
        // (a)
        for (i = 0; i < 16; i = i + 1) begin
            sel = i[3:0]; #1000;
            if (cell_o !== ~sel[0]) begin errors = errors + 1; $display("FALHA mascara 5555: entradas=%b saida=%b", sel, cell_o); end
        end
        for (i = 0; i < 16; i = i + 1) begin
            sel2 = i[3:0]; #1000;
            if (cell2_o !== ~(&sel2)) begin errors = errors + 1; $display("FALHA mascara 7FFF: entradas=%b saida=%b", sel2, cell2_o); end
        end
        // (b)/(c): estabiliza com in=0, depois alterna varias vezes
        in = 0; #(60 * `STAGE_DELAY_PS);
        if (o50m1 !== 1'b0 || o49m1 !== 1'b1) begin errors = errors + 1; $display("FALHA polaridade PIN_MODE=1: o50m1=%b o49m1=%b", o50m1, o49m1); end
        if (o50 !== 1'b0 || o49 !== 1'b1 || o1 !== 1'b1) begin errors = errors + 1; $display("FALHA polaridade com in=0: o50=%b o49=%b o1=%b", o50, o49, o1); end
        for (i = 0; i < 3; i = i + 1) begin
            edge_check(1'b1, 50, "cadeia50 subida", 0);
            edge_check(1'b0, 50, "cadeia50 descida", 0);
        end
        edge_check(1'b1, 49, "cadeia49 subida", 1);
        edge_check(1'b0, 49, "cadeia49 descida", 1);
        edge_check(1'b1, 1,  "cadeia1 subida", 2);
        edge_check(1'b0, 1,  "cadeia1 descida", 2);
        edge_check(1'b1, 50, "cadeia50 PIN_MODE=1 subida", 3);
        edge_check(1'b0, 50, "cadeia50 PIN_MODE=1 descida", 3);
        edge_check(1'b1, 49, "cadeia49 PIN_MODE=1 subida", 4);
        edge_check(1'b0, 49, "cadeia49 PIN_MODE=1 descida", 4);
        if (errors == 0) $display("PASS (mascaras 5555 e 7FFF = inversor; cadeias de 50/49/1 estagios (e PIN_MODE=1): polaridade e atraso N x %0d ps nas duas bordas)", `STAGE_DELAY_PS);
        else $display("FAIL (%0d erros)", errors);
        $finish;
    end
endmodule
