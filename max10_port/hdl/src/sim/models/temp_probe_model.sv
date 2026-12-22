// Modelos so de simulacao: temperatura fixa e sonda JTAG vazia.
`timescale 1ps/1ps
module temp_monitor (input wire clk_50, input wire clk_10,
                     output reg [15:0] code_x16, output reg heartbeat);
    initial begin code_x16 = 16'hE520; heartbeat = 0; end   // 3666,0 -> 30,0 C
endmodule
module altsource_probe #(parameter sld_auto_instance_index="", sld_instance_index=0,
    instance_id="", probe_width=1, source_width=0, enable_metastability="")
    (input wire [probe_width-1:0] probe);
endmodule
