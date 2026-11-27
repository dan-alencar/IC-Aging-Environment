// Port-less test wrapper (see tb_ai_mmcm_drp.sv): cocotb drives these variables directly.
module tb_ai_null_chain;
  logic        clk_meas, clk_phase, clk_catch, en_i, alarm_o, launch_o;
  int          sim_phase_i;
  logic [15:0] sim_slack_i;
  ai_null_chain dut (.*);
endmodule
