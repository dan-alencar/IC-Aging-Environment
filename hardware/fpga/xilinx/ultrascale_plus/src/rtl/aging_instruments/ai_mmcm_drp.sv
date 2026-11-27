// MMCM reconfiguration at run time over DRP: change of clock profile (dividers) with the fine
// phase restored afterwards (CROC_BURNIN_DESIGN.md P3, SLM3; methodology ic_aging_croc_burnin
// §3 "profile change").
//
// One change, started by start_i with profile_i:
//   1. RESET    the MMCM is held in reset (mmcm_rst_o) while its registers are rewritten
//   2. RMW      for each (addr, mask, data) entry of the profile: DRP read, then write
//               (DO & mask) | data. mask = bits to keep, data = new bits (already 0 where kept).
//               Every DRP access waits DRDY for at most drp_timeout_i cycles
//   3. RELEASE  reset released; wait LOCKED for at most lock_timeout_i cycles (relock_o pulses
//               when it locks: the platform EVENT MMCM_RELOCK)
//   4. RESTORE  the reset returned the fine phase to its static value, so the saved position
//               (phase_target_i steps, signed, sampled at start) is replayed one step at a time,
//               each step waiting PSDONE within step_timeout_i. The count restores the same
//               phase only if the profile keeps the VCO frequency (the step is 1/56 of the VCO
//               period); otherwise the caller passes the scaled target. The null chains check it
//               on silicon (design S3)
//   5. DONE     done_o and profile_o (EVENT PROFILE) pulse; error_o with err_code_o on failure
//               (1 DRDY timeout, 2 lock timeout, 3 PSDONE timeout); the MMCM is left out of reset.
// The profile tables are parameters. Their register values come from the MMCM DRP map
// (XAPP888 for the divider registers; the clocking wizard's dynamic-reconfiguration output)
// for the routed design: they are not invented here. XAPP888 does not cover the fine phase
// shift, hence step 4.
module ai_mmcm_drp #(
  parameter int unsigned NP = 2,                    // profiles
  parameter int unsigned NE = 8,                    // entries per profile (max)
  // entry e of profile p at bit offset ((p*NE)+e)*39: {addr[6:0], mask[15:0], data[15:0]}
  parameter logic [NP*NE*39-1:0] TABLE = '0,
  parameter logic [NP*8-1:0]     COUNT = '0         // used entries per profile
) (
  input  logic                  clk_i,             // DCLK and PSCLK
  input  logic                  rst_i,
  input  logic                  start_i,
  input  logic [7:0]            profile_i,
  input  logic signed [31:0]    phase_target_i,
  input  logic [15:0]           drp_timeout_i,
  input  logic [31:0]           lock_timeout_i,
  input  logic [15:0]           step_timeout_i,
  output logic                  busy_o,
  output logic                  done_o,
  output logic                  error_o,
  output logic [2:0]            err_code_o,
  output logic                  relock_o,
  output logic                  profile_o,
  output logic [7:0]            active_profile_o,
  // DRP
  output logic [6:0]            daddr_o,
  output logic                  den_o,
  output logic                  dwe_o,
  output logic [15:0]           di_o,
  input  logic [15:0]           do_i,
  input  logic                  drdy_i,
  output logic                  mmcm_rst_o,
  input  logic                  locked_i,
  // phase shift
  output logic                  psen_o,
  output logic                  psincdec_o,
  input  logic                  psdone_i
);
  typedef enum logic [3:0] {S_IDLE, S_RST, S_RD, S_RD_W, S_WR, S_WR_W, S_REL, S_LOCK, S_PS, S_PS_W, S_DONE} state_t;
  state_t      st;
  logic [7:0]  prof, ent;
  logic [31:0] n;
  logic [31:0] left;
  logic        dir;
  logic [15:0] rd;
  logic [38:0] cur;

  always_comb begin
    cur = TABLE[((32'(prof) * NE) + 32'(ent)) * 39 +: 39];
  end
  wire [6:0]  e_addr = cur[38:32];
  wire [15:0] e_mask = cur[31:16];
  wire [15:0] e_data = cur[15:0];
  wire [7:0]  n_ent  = COUNT[8 * prof +: 8];
  assign busy_o = st != S_IDLE;

  always_ff @(posedge clk_i) begin
    if (rst_i) begin
      st <= S_IDLE; prof <= '0; ent <= '0; n <= '0; left <= '0; dir <= 1'b0; rd <= '0;
      daddr_o <= '0; den_o <= 1'b0; dwe_o <= 1'b0; di_o <= '0; mmcm_rst_o <= 1'b0; psen_o <= 1'b0;
      psincdec_o <= 1'b0; done_o <= 1'b0; error_o <= 1'b0; err_code_o <= '0; relock_o <= 1'b0;
      profile_o <= 1'b0; active_profile_o <= '0;
    end else begin
      den_o <= 1'b0; dwe_o <= 1'b0; psen_o <= 1'b0;
      done_o <= 1'b0; error_o <= 1'b0; relock_o <= 1'b0; profile_o <= 1'b0;
      case (st)
        S_IDLE: if (start_i) begin
          if (profile_i >= 8'(NP)) begin
            err_code_o <= 3'd4; error_o <= 1'b1; done_o <= 1'b1;
          end else begin
            prof <= profile_i; ent <= '0; err_code_o <= '0;
            left <= phase_target_i < 0 ? 32'(-phase_target_i) : 32'(phase_target_i);
            dir  <= phase_target_i > 0;
            mmcm_rst_o <= 1'b1; n <= '0; st <= S_RST;
          end
        end
        S_RST: begin                                // a few cycles of reset before the writes
          n <= n + 32'd1;
          if (n >= 32'd3) st <= (n_ent == 8'd0) ? S_REL : S_RD;
        end
        S_RD: begin
          daddr_o <= e_addr; den_o <= 1'b1; n <= '0; st <= S_RD_W;
        end
        S_RD_W: begin
          n <= n + 32'd1;
          if (drdy_i) begin rd <= do_i; st <= S_WR; end
          else if (n >= 32'(drp_timeout_i)) begin err_code_o <= 3'd1; st <= S_DONE; end
        end
        S_WR: begin
          daddr_o <= e_addr; di_o <= (rd & e_mask) | e_data; den_o <= 1'b1; dwe_o <= 1'b1; n <= '0;
          st <= S_WR_W;
        end
        S_WR_W: begin
          n <= n + 32'd1;
          if (drdy_i) begin
            if (ent + 8'd1 >= n_ent) st <= S_REL;
            else begin ent <= ent + 8'd1; st <= S_RD; end
          end else if (n >= 32'(drp_timeout_i)) begin err_code_o <= 3'd1; st <= S_DONE; end
        end
        S_REL: begin
          mmcm_rst_o <= 1'b0; n <= '0; st <= S_LOCK;
        end
        S_LOCK: begin
          n <= n + 32'd1;
          if (locked_i && n >= 32'd2) begin relock_o <= 1'b1; st <= S_PS; end
          else if (n >= lock_timeout_i) begin err_code_o <= 3'd2; st <= S_DONE; end
        end
        S_PS: begin
          if (left == 32'd0) st <= S_DONE;
          else begin psen_o <= 1'b1; psincdec_o <= dir; n <= '0; st <= S_PS_W; end
        end
        S_PS_W: begin
          n <= n + 32'd1;
          if (psdone_i) begin left <= left - 32'd1; st <= S_PS; end
          else if (n >= 32'(step_timeout_i)) begin err_code_o <= 3'd3; st <= S_DONE; end
        end
        S_DONE: begin
          mmcm_rst_o <= 1'b0;
          done_o <= 1'b1;
          if (err_code_o != 3'd0) error_o <= 1'b1;
          else begin profile_o <= 1'b1; active_profile_o <= prof; end
          st <= S_IDLE;
        end
        default: st <= S_IDLE;
      endcase
    end
  end
endmodule
