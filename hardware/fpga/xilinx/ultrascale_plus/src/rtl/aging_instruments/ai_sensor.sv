// The slack sensor shared by the instrument blocks (modern_sensible, as in aging_fabric.sv):
// FF1 samples the path end on the phase-shifted clock, FF2 on the launch clock, their XOR is
// latched by FF3 on the catcher clock (the alarm). DONT_TOUCH so synthesis keeps the cells
// the fixed placement and routing refers to.
// Without FBS_XILINX a model replaces it: the alarm rises on a catcher edge when the path
// toggled in the previous launch cycle and the phase has moved back by at least sim_slack_i
// steps. A path that does not toggle never alarms, as on silicon.
module ai_sensor (
  input  logic        clk_meas,     // launch clock (FF2)
  input  logic        clk_phase,    // fine-phase-shifted clock (FF1)
  input  logic        clk_catch,    // catcher clock (FF3)
  input  logic        d_i,          // end of the measured path
  output logic        alarm_o,      // clk_catch domain
  // simulation model only
  input  int          sim_phase_i,
  input  logic [15:0] sim_slack_i
);
`ifdef FBS_XILINX
  logic ff1, ff2, x;
  (* DONT_TOUCH = "true" *) FDCE #(.INIT(1'b0)) FF1 (.Q(ff1), .C(clk_phase), .CE(1'b1), .CLR(1'b0), .D(d_i));
  (* DONT_TOUCH = "true" *) FDCE #(.INIT(1'b0)) FF2 (.Q(ff2), .C(clk_meas), .CE(1'b1), .CLR(1'b0), .D(d_i));
  (* DONT_TOUCH = "true" *) LUT2 #(.INIT(4'b0110)) XOR1 (.O(x), .I0(ff1), .I1(ff2));
  (* DONT_TOUCH = "true" *) FDCE #(.INIT(1'b0)) FF3 (.Q(alarm_o), .C(clk_catch), .CE(1'b1), .CLR(1'b0), .D(x));
  wire unused_sim = ^{sim_phase_i, sim_slack_i};
`else
  logic d_q, act;
  always_ff @(posedge clk_meas) begin
    d_q <= d_i;
    act <= d_q != d_i;
  end
  always_ff @(posedge clk_catch) alarm_o <= act && (-sim_phase_i >= int'(sim_slack_i));
  wire unused_sim = clk_phase;
`endif
endmodule
