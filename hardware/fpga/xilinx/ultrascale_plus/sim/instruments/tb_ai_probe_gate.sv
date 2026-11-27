// Port-less test wrapper (see tb_ai_mmcm_drp.sv): cocotb drives these variables directly.
module tb_ai_probe_gate;
  logic               clk_i, rst_i, start_i, busy_o, done_o, home_fail_o;
  logic [15:0]        settle_cycles_i, step_timeout_i, sw_reject_o;
  logic [31:0]        max_home_steps_i, home_steps_o, scans_o;
  logic [2:0]         fail_code_o;
  logic               clk_phase_raw_i, clk_catch_raw_i, clk_phase_o, clk_catch_o, ce_o;
  logic               arm_o, sweep_start_o, sweep_done_i;
  logic               sw_psen_i, sw_psincdec_i, sw_psdone_o;
  logic               psen_o, psincdec_o, psdone_i;
  logic signed [31:0] phase_pos_o;
  ai_probe_gate dut (.*);
endmodule
