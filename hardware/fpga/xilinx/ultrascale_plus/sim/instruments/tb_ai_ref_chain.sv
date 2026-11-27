// Port-less test wrapper (see tb_ai_mmcm_drp.sv): cocotb drives these variables directly.
module tb_ai_ref_chain;
  logic        clk_i, rst_i, tick_i, measure_i, polarity_o, flip_o;
  logic [15:0] flip_period_i, sim_slack_i;
  logic [31:0] flips_o;
  logic        clk_meas, clk_phase, clk_catch, alarm_o, drive_o;
  int          sim_phase_i;
  ai_ref_chain #(.STAGES(4)) dut (.*);
endmodule
