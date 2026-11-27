// Test wrapper for ai_mmcm_drp: two profiles with made-up register entries (the test checks
// the read-modify-write, not real MMCM values). No ports: cocotb drives the stimulus
// variables directly (writes to top-level ports did not stick with Verilator 5.053 here).
module tb_ai_mmcm_drp;
  logic               clk_i, rst_i, start_i;
  logic [7:0]         profile_i;
  logic signed [31:0] phase_target_i;
  logic [15:0]        drp_timeout_i;
  logic [31:0]        lock_timeout_i;
  logic [15:0]        step_timeout_i;
  logic               busy_o, done_o, error_o, relock_o, profile_o;
  logic [2:0]         err_code_o;
  logic [7:0]         active_profile_o;
  logic [6:0]         daddr_o;
  logic               den_o, dwe_o;
  logic [15:0]        di_o, do_i;
  logic               drdy_i, mmcm_rst_o, locked_i, psen_o, psincdec_o, psdone_i;
  localparam int NP = 2, NE = 4;
  function automatic logic [38:0] e(input logic [6:0] a, input logic [15:0] m, input logic [15:0] d);
    return {a, m, d};
  endfunction
  // profile 0: three entries; profile 1: two (entries 2-3 unused)
  localparam logic [NP*NE*39-1:0] TABLE = {
    39'd0, 39'd0, e(7'h0A, 16'hF000, 16'h0123), e(7'h08, 16'h1000, 16'h0041),
    39'd0, e(7'h16, 16'hC000, 16'h0208), e(7'h09, 16'h8000, 16'h0005), e(7'h08, 16'h1000, 16'h0082)};
  localparam logic [NP*8-1:0] COUNT = {8'd2, 8'd3};
  ai_mmcm_drp #(.NP(NP), .NE(NE), .TABLE(TABLE), .COUNT(COUNT)) dut (.*);
endmodule
