// Reference chain with alternating polarity (CROC_BURNIN_DESIGN.md S1).
//
// Outside measurement the chain input is held at one level, so it sees DC stress only on one
// side; the level is inverted every flip_period_i ticks, so the DC (BTI) stress is split
// between both polarities instead of building up on one. A flip that falls inside a
// measurement window waits for the window to end, so a window never contains a flip. Each
// flip gives a one-cycle flip_o pulse (the platform EVENT REF_FLIP, design B4).
// During a measurement window (measure_i) the input toggles every launch cycle, which is
// what the sensor needs to see an edge; the chain switches only then.
//
// The chain: STAGES LUT1 buffers in series (DONT_TOUCH). Its length is the integrator's
// choice: the design sizes it to the median routed delay of the group's qualified taps
// (+-10 %, checked in the post-route STA), which only the routed build can tell.
// Control (tick, period, window) is in the platform clock domain clk_i; the drive register
// is in the launch domain clk_meas, reached through 2-FF synchronisers (both are levels).
module ai_ref_chain #(
  parameter int unsigned STAGES = 16
) (
  input  logic        clk_i,          // platform clock
  input  logic        rst_i,
  input  logic        tick_i,         // one-cycle strobe, the unit of flip_period_i (e.g. 1 s)
  input  logic [15:0] flip_period_i,  // ticks between polarity flips; 0 = never flip
  input  logic        measure_i,      // measurement window (level)
  output logic        polarity_o,     // static level outside measurement
  output logic        flip_o,         // one-cycle pulse when the polarity flips
  output logic [31:0] flips_o,        // flips since reset
  input  logic        clk_meas,
  input  logic        clk_phase,
  input  logic        clk_catch,
  output logic        alarm_o,        // clk_catch domain
  output logic        drive_o,        // chain input, clk_meas domain (observation)
  input  int          sim_phase_i,
  input  logic [15:0] sim_slack_i
);
  // ------------------------------------------------------------ polarity (clk_i)
  logic [15:0] ticks;
  logic        due;
  always_ff @(posedge clk_i) begin
    if (rst_i) begin
      ticks      <= '0;
      due        <= 1'b0;
      polarity_o <= 1'b0;
      flip_o     <= 1'b0;
      flips_o    <= '0;
    end else begin
      flip_o <= 1'b0;
      if (flip_period_i == 16'd0) begin
        ticks <= '0;
        due   <= 1'b0;
      end else if (tick_i) begin
        if (ticks + 16'd1 >= flip_period_i) begin
          ticks <= '0;
          due   <= 1'b1;
        end else begin
          ticks <= ticks + 16'd1;
        end
      end
      if (due && !measure_i) begin
        due        <= 1'b0;
        polarity_o <= !polarity_o;
        flip_o     <= 1'b1;
        flips_o    <= flips_o + 32'd1;
      end
    end
  end

  // ------------------------------------------------------------ drive (clk_meas)
  (* ASYNC_REG = "TRUE" *) logic [1:0] meas_s, pol_s;
  (* DONT_TOUCH = "yes" *) logic drive;
  always_ff @(posedge clk_meas) begin
    meas_s <= {meas_s[0], measure_i};
    pol_s  <= {pol_s[0], polarity_o};
    drive  <= meas_s[1] ? !drive : pol_s[1];
  end
  assign drive_o = drive;

  // ------------------------------------------------------------ chain and sensor
  logic chain_out;
`ifdef FBS_XILINX
  (* DONT_TOUCH = "yes" *) logic [STAGES:0] st;
  assign st[0] = drive;
  for (genvar s = 0; s < STAGES; s++) begin : g_stage
    (* DONT_TOUCH = "yes" *) LUT1 #(.INIT(2'b10)) u_buf (.I0(st[s]), .O(st[s+1]));
  end
  assign chain_out = st[STAGES];
`else
  assign chain_out = drive;
  wire unused_p = ^{32'(STAGES)};
`endif
  ai_sensor u_sensor (.clk_meas, .clk_phase, .clk_catch, .d_i(chain_out), .alarm_o,
                      .sim_phase_i, .sim_slack_i);
endmodule
