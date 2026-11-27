// Null chain (CROC_BURNIN_DESIGN.md S3): a sensor on an almost empty path, launch FF -> one
// LUT -> FF1/FF2 of the sensor. With nearly no logic delay its edge measures only the skew
// between the phase-shifted clock and the launch clock, and the drift of the MMCM and of the
// clock distribution to its clock region. One per clock region that holds taps; the
// placement (LOCs) comes from the post-route script, not from this RTL.
// The launch FF toggles only while en_i is high (the measurement window), so the null chain
// is not stressed between scans either.
module ai_null_chain (
  input  logic        clk_meas,
  input  logic        clk_phase,
  input  logic        clk_catch,
  input  logic        en_i,           // asynchronous level
  output logic        alarm_o,        // clk_catch domain
  output logic        launch_o,       // launch FF (observation)
  input  int          sim_phase_i,
  input  logic [15:0] sim_slack_i
);
  (* ASYNC_REG = "TRUE" *) logic [1:0] en_s;
  (* DONT_TOUCH = "yes" *) logic launch;
  always_ff @(posedge clk_meas) begin
    en_s   <= {en_s[0], en_i};
    if (en_s[1]) launch <= !launch;
  end
  assign launch_o = launch;

  logic path;
`ifdef FBS_XILINX
  (* DONT_TOUCH = "yes" *) LUT1 #(.INIT(2'b10)) u_lut (.I0(launch), .O(path));
`else
  assign path = launch;
`endif
  ai_sensor u_sensor (.clk_meas, .clk_phase, .clk_catch, .d_i(path), .alarm_o, .sim_phase_i, .sim_slack_i);
endmodule
