// Gating of the probe clocks and the sequence of one scan (CROC_BURNIN_DESIGN.md S4).
//
// The phase-shifted clock (dpsclk) and the catcher clock go through BUFGCEs, so FF2,
// catchers and holders stop between scans. The MMCM keeps running; only the tree below the
// buffers stops ([VERIFY G1]: the fine-phase state survives the buffer being off).
// One scan, started by start_i:
//   1. ENABLE  the BUFGCEs are enabled (ce_o)
//   2. SETTLE  wait settle_cycles_i
//   3. ARM     arm_o rises (the holders are armed only now, after the clocks run: the same
//              rule as "arm only after lock", design §2)
//   4. SWEEP   sweep_start_o pulses; the sweeper owns the MMCM phase-shift port (its
//              sw_psen_i / sw_psincdec_i pass through, psdone comes back on sw_psdone_o)
//              until sweep_done_i
//   5. HOME    arm_o falls; the phase is driven back to its origin by reverse steps, one at a
//              time, each answered by PSDONE within step_timeout_i cycles. The block counts
//              every PSDONE with its direction (phase_pos_o), so the origin is "phase_pos_o
//              back to 0", and it checks that the steps taken home equal the steps the sweep
//              moved. A timeout, more than max_home_steps_i steps, or a count mismatch is a
//              failure: home_fail_o pulses with done_o (the platform EVENT PHASE_HOME_FAIL, design B4)
//   6. DISABLE the BUFGCEs are disabled; done_o pulses
// Outside SWEEP a phase-shift request from the sweeper is ignored and counted (sw_reject_o).
// Without FBS_XILINX the gated clocks are clk & ce, with ce latched while the clock is low
// (glitch-free, as a BUFGCE).
module ai_probe_gate (
  input  logic        clk_i,              // platform clock = PSCLK of the MMCM
  input  logic        rst_i,
  input  logic [15:0] settle_cycles_i,
  input  logic [15:0] step_timeout_i,     // cycles to wait for one PSDONE
  input  logic [31:0] max_home_steps_i,
  input  logic        start_i,
  output logic        busy_o,
  output logic        done_o,
  output logic        home_fail_o,
  output logic [2:0]  fail_code_o,        // 1 timeout, 2 too many steps, 3 count mismatch
  output logic [31:0] home_steps_o,       // steps taken home in the last scan
  output logic [31:0] scans_o,
  // probe clocks
  input  logic        clk_phase_raw_i,
  input  logic        clk_catch_raw_i,
  output logic        clk_phase_o,
  output logic        clk_catch_o,
  output logic        ce_o,
  // scan control
  output logic        arm_o,
  output logic        sweep_start_o,
  input  logic        sweep_done_i,
  // the sweeper's phase-shift port
  input  logic        sw_psen_i,
  input  logic        sw_psincdec_i,
  output logic        sw_psdone_o,
  output logic [15:0] sw_reject_o,
  // the MMCM's phase-shift port
  output logic        psen_o,
  output logic        psincdec_o,
  input  logic        psdone_i,
  output logic signed [31:0] phase_pos_o
);
  typedef enum logic [2:0] {S_IDLE, S_SETTLE, S_ARM, S_SWEEP, S_HOME, S_WAIT, S_DISABLE} state_t;
  state_t      st;
  logic [31:0] n;
  logic        own_psen, own_dir, pend_dir, pending;
  logic signed [31:0] pos_at_home;
  logic [31:0] moved_abs;

  wire in_sweep = st == S_SWEEP;
  assign psen_o      = in_sweep ? sw_psen_i : own_psen;
  assign psincdec_o  = in_sweep ? sw_psincdec_i : own_dir;
  assign sw_psdone_o = in_sweep && psdone_i;
  assign busy_o      = st != S_IDLE;

  // phase position: every PSDONE with the direction of the request it answers
  always_ff @(posedge clk_i) begin
    if (rst_i) begin
      phase_pos_o <= '0; pending <= 1'b0; pend_dir <= 1'b0; sw_reject_o <= '0;
    end else begin
      if (psen_o) begin
        pending <= 1'b1; pend_dir <= psincdec_o;
      end
      if (psdone_i && pending) begin
        pending <= psen_o;
        phase_pos_o <= pend_dir ? phase_pos_o + 32'sd1 : phase_pos_o - 32'sd1;
      end
      if (!in_sweep && sw_psen_i && sw_reject_o != 16'hFFFF) sw_reject_o <= sw_reject_o + 16'd1;
    end
  end

  always_ff @(posedge clk_i) begin
    if (rst_i) begin
      st <= S_IDLE; n <= '0; ce_o <= 1'b0; arm_o <= 1'b0; sweep_start_o <= 1'b0; own_psen <= 1'b0;
      own_dir <= 1'b0; done_o <= 1'b0; home_fail_o <= 1'b0; fail_code_o <= '0; home_steps_o <= '0;
      scans_o <= '0; pos_at_home <= '0; moved_abs <= '0;
    end else begin
      sweep_start_o <= 1'b0;
      own_psen      <= 1'b0;
      done_o        <= 1'b0;
      home_fail_o   <= 1'b0;
      case (st)
        S_IDLE: if (start_i) begin
          ce_o <= 1'b1; n <= '0; st <= S_SETTLE; fail_code_o <= '0;
        end
        S_SETTLE: begin
          n <= n + 32'd1;
          if (n + 32'd1 >= 32'(settle_cycles_i)) st <= S_ARM;
        end
        S_ARM: begin
          arm_o <= 1'b1; sweep_start_o <= 1'b1; st <= S_SWEEP;
        end
        S_SWEEP: if (sweep_done_i) begin
          arm_o <= 1'b0; st <= S_HOME; home_steps_o <= '0; pos_at_home <= phase_pos_o;
          moved_abs <= phase_pos_o < 0 ? 32'(-phase_pos_o) : 32'(phase_pos_o);
        end
        S_HOME: begin
          if (pending) begin
            // a sweeper step still outstanding: let it finish first
          end else if (phase_pos_o == 0) begin
            if (home_steps_o != moved_abs) fail_code_o <= 3'd3;
            st <= S_DISABLE;
          end else if (home_steps_o >= max_home_steps_i) begin
            fail_code_o <= 3'd2; st <= S_DISABLE;
          end else begin
            own_psen <= 1'b1; own_dir <= phase_pos_o < 0; n <= '0; st <= S_WAIT;
            home_steps_o <= home_steps_o + 32'd1;
          end
        end
        S_WAIT: begin
          n <= n + 32'd1;
          if (psdone_i) st <= S_HOME;
          else if (n >= 32'(step_timeout_i)) begin fail_code_o <= 3'd1; st <= S_DISABLE; end
        end
        S_DISABLE: begin
          ce_o <= 1'b0; done_o <= 1'b1; home_fail_o <= fail_code_o != 3'd0;
          scans_o <= scans_o + 32'd1; st <= S_IDLE;
        end
        default: st <= S_IDLE;
      endcase
    end
  end
  wire unused_pos = ^pos_at_home;

`ifdef FBS_XILINX
  // CE is driven from clk_i, asynchronous to the probe clocks: HARDSYNC adds the buffer's own
  // synchroniser ([VERIFY] the CE_TYPE value against UG974 for this Vivado version)
  BUFGCE #(.CE_TYPE("HARDSYNC")) u_bg_phase (.I(clk_phase_raw_i), .CE(ce_o), .O(clk_phase_o));
  BUFGCE #(.CE_TYPE("HARDSYNC")) u_bg_catch (.I(clk_catch_raw_i), .CE(ce_o), .O(clk_catch_o));
`else
  logic ce_p, ce_c;
  always_latch if (!clk_phase_raw_i) ce_p = ce_o;
  always_latch if (!clk_catch_raw_i) ce_c = ce_o;
  assign clk_phase_o = clk_phase_raw_i & ce_p;
  assign clk_catch_o = clk_catch_raw_i & ce_c;
`endif
endmodule
