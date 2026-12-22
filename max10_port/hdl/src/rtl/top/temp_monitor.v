// Le o sensor de temperatura interno (TSD) do MAX 10 e publica a media
// de 4096 amostras via JTAG (In-System Sources and Probes, instancia "TEMP").
// probe[15:0] = codigo do ADC x 16 (12 bits inteiros + 4 fracionarios)
module temp_monitor (
    input  wire        clk_50,    // MAX10_CLK1_50 (PIN_P11)
    input  wire        clk_10,    // ADC_CLK_10    (PIN_N5)
    output reg  [15:0] code_x16,
    output reg         heartbeat  // inverte a cada media nova
);
    localparam [4:0] CH_TSD = 5'd17;  // canal do sensor de temperatura

    // PLL dedicada ao ADC: 10 MHz -> 10 MHz em c0
    wire [4:0] pll_clk;
    wire       pll_locked;
    altpll #(
        .intended_device_family("MAX 10"),
        .lpm_type("altpll"),
        .operation_mode("NORMAL"),
        .compensate_clock("CLK0"),
        .pll_type("AUTO"),
        .inclk0_input_frequency(100000),
        .clk0_multiply_by(1),
        .clk0_divide_by(1),
        .clk0_duty_cycle(50),
        .clk0_phase_shift("0"),
        .port_inclk0("PORT_USED"),
        .port_clk0("PORT_USED"),
        .port_locked("PORT_USED"),
        .width_clock(5)
    ) u_adc_pll (
        .inclk({1'b0, clk_10}),
        .clk(pll_clk),
        .locked(pll_locked)
    );

    // Reset liberado depois que a PLL trava
    reg [7:0] rst_sr = 8'h00;
    always @(posedge clk_50 or negedge pll_locked)
        if (!pll_locked) rst_sr <= 8'h00;
        else             rst_sr <= {rst_sr[6:0], 1'b1};
    wire rst_n = rst_sr[7];

    wire        rsp_valid;
    wire [4:0]  rsp_channel;
    wire [11:0] rsp_data;

    adc_tsd u_adc (
        .clock_clk              (clk_50),
        .reset_sink_reset_n     (rst_n),
        .adc_pll_clock_clk      (pll_clk[0]),
        .adc_pll_locked_export  (pll_locked),
        .command_valid          (rst_n),
        .command_channel        (CH_TSD),
        .command_startofpacket  (1'b1),
        .command_endofpacket    (1'b1),
        .command_ready          (),
        .response_valid         (rsp_valid),
        .response_channel       (rsp_channel),
        .response_data          (rsp_data),
        .response_startofpacket (),
        .response_endofpacket   ()
    );

    reg  [23:0] acc;
    reg  [11:0] cnt;
    wire [23:0] acc_next = acc + rsp_data;
    always @(posedge clk_50 or negedge rst_n)
        if (!rst_n) begin
            acc <= 0; cnt <= 0; code_x16 <= 0; heartbeat <= 0;
        end else if (rsp_valid && rsp_channel == CH_TSD) begin
            cnt <= cnt + 1'b1;
            if (&cnt) begin
                code_x16  <= acc_next[23:8];   // soma/4096*16
                acc       <= 0;
                heartbeat <= ~heartbeat;
            end else
                acc <= acc_next;
        end

    altsource_probe #(
        .sld_auto_instance_index("YES"),
        .sld_instance_index(0),
        .instance_id("TEMP"),
        .probe_width(16),
        .source_width(0),
        .enable_metastability("NO")
    ) u_issp (
        .probe(code_x16)
    );
endmodule
