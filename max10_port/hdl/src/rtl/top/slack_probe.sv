// ============================================================================
// Modulo: slack_probe
// Publica slack + temperatura do nucleo pelo cabo USB-Blaster (JTAG), sem
// precisar da UART/ESP32. Instancia "SLCK" do In-System Sources and Probes.
//
// Acumula WINDOW medidas (256, ~1 s) e congela tudo no mesmo instante:
//   [75:68] janela    contador de janelas (muda quando ha dado novo)
//   [67:56] n_valid   medidas validas na janela (0..256)
//   [55:32] soma      soma dos slack_count validos   media = soma / n_valid
//   [31:16] temp      codigo do ADC x 16 (ver temp_monitor.v)
//   [15:8]  step_err  passos sem phasedone observado
//   [7:0]   {lock, 0, flags[5:0]} no fim da janela
// ============================================================================
module slack_probe #(
    parameter integer WINDOW = 256
)(
    input  wire        clk,
    input  wire        reset,
    input  wire [15:0] meas_seq,
    input  wire [15:0] slack_count,
    input  wire [5:0]  flags,
    input  wire        lock,
    input  wire [7:0]  step_err,
    input  wire [15:0] temp_code_x16
);
    reg  [75:0] snap;
    reg  [15:0] last_seq;
    reg  [11:0] n, nv;
    reg  [23:0] sum;

    wire        new_meas = (meas_seq != last_seq);
    wire [11:0] nv_next  = nv + (flags[0] ? 12'd1 : 12'd0);
    wire [23:0] sum_next = sum + (flags[0] ? {8'd0, slack_count} : 24'd0);

    always @(posedge clk or posedge reset) begin
        if (reset) begin
            snap <= 76'd0; last_seq <= 16'd0;
            n <= 12'd0; nv <= 12'd0; sum <= 24'd0;
        end else if (new_meas) begin
            last_seq <= meas_seq;
            if (n == WINDOW - 1) begin
                snap <= {snap[75:68] + 8'd1, nv_next, sum_next, temp_code_x16,
                         step_err, lock, 1'b0, flags};
                n <= 12'd0; nv <= 12'd0; sum <= 24'd0;
            end else begin
                n <= n + 12'd1; nv <= nv_next; sum <= sum_next;
            end
        end
    end

    altsource_probe #(
        .sld_auto_instance_index("YES"),
        .sld_instance_index(0),
        .instance_id("SLCK"),
        .probe_width(76),
        .source_width(0),
        .enable_metastability("NO")
    ) u_issp (
        .probe(snap)
    );
endmodule
