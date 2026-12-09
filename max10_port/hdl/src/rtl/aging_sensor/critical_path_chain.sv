// ============================================================================
// Modulo: critical_path_chain
// Descricao: Modela o "caminho critico" monitorado pelo sensor de
//            envelhecimento como uma cadeia de NUM_STAGES inversores em
//            serie (Secao II-D do artigo de referencia: "modeled, for
//            simplicity, as a chain of 50 inverter gates in series").
//
// Por que usar primitivas WYSIWYG (fiftyfivenm_lcell_comb) em vez de
// portas 'not' comuns:
//   Uma cadeia de inversores e logicamente redundante (todo par de dois
//   inversores equivale a um buffer). O otimizador logico do Quartus
//   normalmente reduziria essa cadeia a poucas LUTs (ou ate a removeria),
//   o que anularia o proposito dela aqui: gerar um atraso de propagacao
//   FISICO e controlavel, usado para simular o comportamento de um
//   caminho critico real.
//
//   Ao instanciar diretamente a primitiva do LUT (fiftyfivenm_lcell_comb,
//   especifica da familia MAX 10 / processo de 55nm) com o atributo
//   dont_touch="on", garantimos que cada estagio ocupe exatamente um LUT
//   fisico, prevenindo fusao/otimizacao entre estagios.
//
//   lut_mask = 16'h5555 implementa out = ~dataa, ignorando datab/datac/datad
//   (mantidos em 0). Essa mascara foi derivada bit a bit a partir da tabela
//   verdade de 4 entradas do LUT (ver conversa anterior sobre WYSIWYG).
// ============================================================================

// PIN_MODE (C8, EXPERIMENTAL, padrao 0 = comportamento validado em placa):
//   Medido nos relatorios de caminho: com a posicao das LUTs travada, o Fitter ainda escolhe
//   QUAL pino (dataa..datad) cada estagio usa, e o atraso da celula muda com o pino
//   (~0,15 ns em datad ... ~0,45 ns em datab). Isso desloca o atraso total em ns entre builds.
//   PIN_MODE=1 liga as 4 entradas de cada LUT ao MESMO no e usa lut_mask = ~(a&b&c&d) (16'h7FFF),
//   que com as 4 entradas iguais ainda e um inversor. O conjunto de pinos usados passa a ser sempre
//   os 4, entao a permutacao de pinos nao muda o atraso (o STA considera o pior dos 4 arcos).
//   NAO validado no Quartus: o Fitter pode simplificar entradas iguais. Hipotese a testar (c8_sweep.py).
module critical_path_chain #(
    parameter NUM_STAGES = 50,
    parameter PIN_MODE   = 0
)(
    input  wire in,   // entrada do caminho critico (ligada ao registrador de "lancamento")
    output wire out   // saida do caminho critico (ligada ao critical_path do aging_sensor_core)
);

    wire [NUM_STAGES:0] stage;

    assign stage[0] = in;

    genvar i;
    generate
        for (i = 0; i < NUM_STAGES; i = i + 1) begin : gen_inv_stage
            // ATENCAO: uma UNICA instancia com o nome gen_inv_stage[i].inv_stage (sem sub-bloco de generate):
            // o sensor_placement.qsf trava as celulas por este nome hierarquico. Mudar o nome solta a trava.
            fiftyfivenm_lcell_comb #(
                .lut_mask   (PIN_MODE == 0 ? 16'h5555 : 16'h7FFF),  // 5555: ~dataa; 7FFF: ~(a&b&c&d)
                .dont_touch ("on")       // impede o Quartus de otimizar/fundir os estagios
            ) inv_stage (
                .dataa   (stage[i]),
                .datab   (PIN_MODE == 0 ? 1'b0 : stage[i]),
                .datac   (PIN_MODE == 0 ? 1'b0 : stage[i]),
                .datad   (PIN_MODE == 0 ? 1'b0 : stage[i]),
                .combout (stage[i+1])
            );
        end
    endgenerate

    assign out = stage[NUM_STAGES];

endmodule
