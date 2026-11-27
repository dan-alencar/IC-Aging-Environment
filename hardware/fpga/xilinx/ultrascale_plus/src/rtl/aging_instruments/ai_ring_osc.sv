// Ring oscillator with enable and a 32-bit counter over a fixed window
// (CROC_BURNIN_DESIGN.md S2): a local thermometer, switched on only while it is measured so it
// neither ages nor heats the die between measurements.
//
// start_i (a one-cycle pulse, clk_i) runs one measurement:
//   CLEAR   the counter is cleared asynchronously while the ring is stopped (CLEAR_CYCLES)
//   RUN     the ring runs for exactly gate_cycles_i platform cycles (default design value:
//           10 ms at 100 MHz = 1 000 000)
//   SETTLE  the ring is stopped; SETTLE_CYCLES let the last edge reach the counter
//   READ    the counter is static now: it is sampled through two flops twice and accepted when
//           both samples agree (a static bus needs no gray code)
// count_o holds the edges counted in the window and valid_o pulses for one cycle.
// The ring: a NAND (enable) and STAGES-1 inverters in a loop (as aging_fabric.sv), DONT_TOUCH.
// Without FBS_XILINX the model counts sim_rate_i / 256 edges per platform cycle while enabled.
module ai_ring_osc #(
  parameter int unsigned STAGES        = 21,
  parameter int unsigned CLEAR_CYCLES  = 4,
  parameter int unsigned SETTLE_CYCLES = 8
) (
  input  logic        clk_i,
  input  logic        rst_i,
  input  logic        start_i,
  input  logic [31:0] gate_cycles_i,
  output logic        busy_o,
  output logic        en_o,           // the ring's enable (observation)
  output logic [31:0] count_o,
  output logic        valid_o,
  input  logic [15:0] sim_rate_i
);
  typedef enum logic [2:0] {S_IDLE, S_CLEAR, S_RUN, S_SETTLE, S_READ} state_t;
  state_t      st;
  logic [31:0] n;
  logic        clr;
  logic [31:0] ro_cnt;               // ring domain (static outside RUN)
  (* ASYNC_REG = "TRUE" *) logic [31:0] s1, s2;
  logic [31:0] prev;
  logic        have_prev;

  always_ff @(posedge clk_i) begin
    if (rst_i) begin
      st <= S_IDLE; n <= '0; clr <= 1'b0; en_o <= 1'b0; valid_o <= 1'b0; count_o <= '0;
      have_prev <= 1'b0; prev <= '0;
    end else begin
      valid_o <= 1'b0;
      case (st)
        S_IDLE: if (start_i) begin
          st <= S_CLEAR; n <= '0; clr <= 1'b1;
        end
        S_CLEAR: begin
          n <= n + 32'd1;
          if (n + 32'd1 >= CLEAR_CYCLES) begin
            clr <= 1'b0; n <= '0;
            if (gate_cycles_i == 32'd0) st <= S_SETTLE;
            else begin st <= S_RUN; en_o <= 1'b1; end
          end
        end
        S_RUN: begin
          n <= n + 32'd1;
          if (n + 32'd1 >= gate_cycles_i) begin
            en_o <= 1'b0; n <= '0; st <= S_SETTLE;
          end
        end
        S_SETTLE: begin
          n <= n + 32'd1;
          if (n + 32'd1 >= SETTLE_CYCLES) begin
            n <= '0; st <= S_READ; have_prev <= 1'b0;
          end
        end
        S_READ: begin
          prev <= s2;
          have_prev <= 1'b1;
          if (have_prev && prev == s2) begin
            count_o <= s2; valid_o <= 1'b1; st <= S_IDLE;
          end
        end
        default: st <= S_IDLE;
      endcase
    end
  end
  always_ff @(posedge clk_i) begin
    s1 <= ro_cnt;
    s2 <= s1;
  end
  assign busy_o = st != S_IDLE;

`ifdef FBS_XILINX
  (* DONT_TOUCH = "yes", ALLOW_COMBINATORIAL_LOOPS = "TRUE" *) logic [STAGES-1:0] r;
  (* DONT_TOUCH = "yes" *) LUT2 #(.INIT(4'b0111)) u_nand (.I0(en_o), .I1(r[STAGES-1]), .O(r[0]));
  for (genvar k = 1; k < STAGES; k++) begin : g_inv
    (* DONT_TOUCH = "yes" *) LUT1 #(.INIT(2'b01)) u_inv (.I0(r[k-1]), .O(r[k]));
  end
  (* DONT_TOUCH = "yes" *) logic [31:0] cnt;
  always_ff @(posedge r[STAGES-1] or posedge clr)
    if (clr) cnt <= '0;
    else cnt <= cnt + 32'd1;
  assign ro_cnt = cnt;
  wire unused_sim = ^sim_rate_i;
`else
  logic [39:0] acc;
  always_ff @(posedge clk_i) begin
    if (clr) acc <= '0;
    else if (en_o) acc <= acc + 40'(sim_rate_i);
  end
  assign ro_cnt = acc[39:8];
  wire unused_p = ^{32'(STAGES)};
`endif
endmodule
