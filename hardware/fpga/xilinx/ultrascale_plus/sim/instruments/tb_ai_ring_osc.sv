// Port-less test wrapper (see tb_ai_mmcm_drp.sv): cocotb drives these variables directly.
module tb_ai_ring_osc;
  logic        clk_i, rst_i, start_i, busy_o, en_o, valid_o;
  logic [31:0] gate_cycles_i, count_o;
  logic [15:0] sim_rate_i;
  ai_ring_osc dut (.*);
endmodule
