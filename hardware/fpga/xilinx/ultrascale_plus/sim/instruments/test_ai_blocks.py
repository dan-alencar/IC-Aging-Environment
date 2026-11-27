"""cocotb tests of the instrument blocks (src/rtl/aging_instruments, CROC_BURNIN_DESIGN.md WP3).

One module for every block; the runner (sim/test_instruments.py) builds each top on its own
and runs only the tests whose name starts with the top's short name (TESTCASE filter). All
blocks run on their simulation models (no FBS_XILINX).
"""
from __future__ import annotations

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import ClockCycles, FallingEdge, RisingEdge, Timer

PERIOD_NS = 10


async def start(dut, clk="clk_i", *others, offset_ns=3):
    cocotb.start_soon(Clock(getattr(dut, clk), PERIOD_NS, unit="ns").start())
    for name in others:
        async def later(n=name):
            await Timer(offset_ns, unit="ns")
            await Clock(getattr(dut, n), PERIOD_NS, unit="ns").start()
        cocotb.start_soon(later())
    dut.rst_i.value = 1
    await ClockCycles(getattr(dut, clk), 3)
    dut.rst_i.value = 0
    await ClockCycles(getattr(dut, clk), 2)


class Counter:
    """Counts rising edges of a signal, sampled on a clock."""

    def __init__(self, sig, clk):
        self.sig, self.clk, self.n, self.toggles, self.cycles = sig, clk, 0, 0, 0
        cocotb.start_soon(self._run())

    async def _run(self):
        prev = None
        while True:
            await RisingEdge(self.clk)
            v = int(self.sig.value)
            self.cycles += 1
            if prev is not None and v != prev:
                self.toggles += 1
                self.n += v
            prev = v


# =========================================================================== ai_ref_chain
async def ref_setup(dut, period=3):
    dut.tick_i.value = 0
    dut.flip_period_i.value = period
    dut.measure_i.value = 0
    dut.sim_phase_i.value = 0
    dut.sim_slack_i.value = 5
    for s in ("clk_phase", "clk_catch"):
        getattr(dut, s).value = 0
    await start(dut, "clk_i", "clk_meas", "clk_phase", "clk_catch")


async def ticker(dut, every=10):
    while True:
        await ClockCycles(dut.clk_i, every - 1)
        dut.tick_i.value = 1
        await RisingEdge(dut.clk_i)
        dut.tick_i.value = 0


@cocotb.test()
async def ref_chain_polarity_flips_and_holds(dut):
    """Outside measurement the input is static at the polarity, which flips every period."""
    await ref_setup(dut, period=3)
    cocotb.start_soon(ticker(dut, 10))
    flips = Counter(dut.flip_o, dut.clk_i)
    drv = Counter(dut.drive_o, dut.clk_meas)
    await ClockCycles(dut.clk_i, 305)
    # 30 cycles per flip: 10 flips in 300 cycles (+-1 for the start)
    assert 9 <= flips.n <= 11, flips.n
    assert int(dut.flips_o.value) == flips.n
    # the drive follows the polarity: one toggle per flip, nothing else
    assert abs(drv.toggles - flips.n) <= 1, (drv.toggles, flips.n)
    await ClockCycles(dut.clk_meas, 4)
    assert int(dut.drive_o.value) == int(dut.polarity_o.value)


@cocotb.test()
async def ref_chain_toggles_only_in_window_and_defers_flip(dut):
    await ref_setup(dut, period=2)
    flips = Counter(dut.flip_o, dut.clk_i)
    drv = Counter(dut.drive_o, dut.clk_meas)
    await ClockCycles(dut.clk_i, 50)
    assert drv.toggles == 0 and flips.n == 0           # no ticks yet: static
    dut.measure_i.value = 1
    base = drv.toggles
    for _ in range(2):                                 # the flip falls due inside the window
        dut.tick_i.value = 1
        await RisingEdge(dut.clk_i)
        dut.tick_i.value = 0
        await ClockCycles(dut.clk_i, 5)
    await ClockCycles(dut.clk_i, 40)
    assert flips.n == 0, "a flip happened inside the measurement window"
    in_window = drv.toggles - base
    assert in_window >= 45, in_window                  # toggles every launch cycle
    dut.measure_i.value = 0
    await ClockCycles(dut.clk_i, 3)
    assert flips.n == 1                                # the deferred flip, right after the window
    t0 = drv.toggles
    await ClockCycles(dut.clk_i, 40)
    assert drv.toggles - t0 <= 1                       # static again (one step to the new level)


@cocotb.test()
async def ref_chain_period_zero_never_flips_and_alarm_needs_activity(dut):
    await ref_setup(dut, period=0)
    cocotb.start_soon(ticker(dut, 5))
    flips = Counter(dut.flip_o, dut.clk_i)
    dut.sim_phase_i.value = -10                        # beyond the slack of 5 steps
    await ClockCycles(dut.clk_i, 10)                   # past the start-up transient of the drive
    al = Counter(dut.alarm_o, dut.clk_catch)
    await ClockCycles(dut.clk_i, 100)
    assert flips.n == 0
    assert al.n == 0                                   # static path: no alarm
    dut.measure_i.value = 1
    await ClockCycles(dut.clk_i, 20)
    assert int(dut.alarm_o.value) == 1
    dut.sim_phase_i.value = -3                         # inside the slack: no alarm
    await ClockCycles(dut.clk_i, 5)
    assert int(dut.alarm_o.value) == 0


# ========================================================================== ai_null_chain
async def null_setup(dut):
    dut.en_i.value = 0
    dut.sim_phase_i.value = 0
    dut.sim_slack_i.value = 2
    cocotb.start_soon(Clock(dut.clk_meas, PERIOD_NS, unit="ns").start())
    cocotb.start_soon(Clock(dut.clk_catch, PERIOD_NS, unit="ns").start())
    dut.clk_phase.value = 0
    await ClockCycles(dut.clk_meas, 3)


@cocotb.test()
async def null_chain_launches_only_when_enabled(dut):
    await null_setup(dut)
    lc = Counter(dut.launch_o, dut.clk_meas)
    dut.sim_phase_i.value = -5
    await ClockCycles(dut.clk_meas, 30)
    assert lc.toggles == 0 and int(dut.alarm_o.value) == 0
    dut.en_i.value = 1
    await ClockCycles(dut.clk_meas, 30)
    assert lc.toggles >= 25
    assert int(dut.alarm_o.value) == 1
    dut.sim_phase_i.value = -1
    await ClockCycles(dut.clk_meas, 4)
    assert int(dut.alarm_o.value) == 0
    dut.en_i.value = 0
    await ClockCycles(dut.clk_meas, 5)
    t = lc.toggles
    await ClockCycles(dut.clk_meas, 20)
    assert lc.toggles == t


# ============================================================================ ai_ring_osc
async def ro_run(dut, gate, rate):
    dut.gate_cycles_i.value = gate
    dut.sim_rate_i.value = rate
    await RisingEdge(dut.clk_i)
    dut.start_i.value = 1
    await RisingEdge(dut.clk_i)
    dut.start_i.value = 0
    en = 0
    for _ in range(gate + 200):
        await RisingEdge(dut.clk_i)
        en += int(dut.en_o.value)
        if int(dut.valid_o.value):
            return int(dut.count_o.value), en
    raise AssertionError("no valid_o")


@cocotb.test()
async def ring_osc_counts_over_a_fixed_window(dut):
    dut.start_i.value = 0
    dut.gate_cycles_i.value = 0
    dut.sim_rate_i.value = 0
    await start(dut)
    assert int(dut.en_o.value) == 0
    c, en = await ro_run(dut, 1000, 384)              # 1.5 edges per platform cycle
    assert en == 1000                                  # enabled exactly for the window
    assert abs(c - 1500) <= 1, c
    c2, _ = await ro_run(dut, 500, 384)                # cleared between measurements
    assert abs(c2 - 750) <= 1, c2
    c0, en0 = await ro_run(dut, 0, 384)
    assert c0 == 0 and en0 == 0
    await ClockCycles(dut.clk_i, 50)
    assert int(dut.en_o.value) == 0 and int(dut.busy_o.value) == 0


# =========================================================================== ai_probe_gate
class PSModel:
    """The MMCM phase-shift port: PSDONE 4 cycles after PSEN, unless stalled."""

    def __init__(self, dut, latency=4):
        self.dut, self.latency, self.stall, self.pos = dut, latency, False, 0
        dut.psdone_i.value = 0
        cocotb.start_soon(self._run())

    async def _run(self):
        d = self.dut
        while True:
            await RisingEdge(d.clk_i)
            if int(d.psen_o.value):
                inc = int(d.psincdec_o.value)
                if self.stall:
                    continue
                await ClockCycles(d.clk_i, self.latency)
                self.pos += 1 if inc else -1
                d.psdone_i.value = 1
                await RisingEdge(d.clk_i)
                d.psdone_i.value = 0


async def sweeper(dut, steps=7):
    """Waits for sweep_start, moves the phase back `steps` steps, then signals done."""
    while not int(dut.sweep_start_o.value):
        await RisingEdge(dut.clk_i)
    for _ in range(steps):
        assert int(dut.arm_o.value) == 1
        dut.sw_psen_i.value = 1
        dut.sw_psincdec_i.value = 0
        await RisingEdge(dut.clk_i)
        dut.sw_psen_i.value = 0
        while not int(dut.sw_psdone_o.value):
            await RisingEdge(dut.clk_i)
        await RisingEdge(dut.clk_i)
    dut.sweep_done_i.value = 1
    await RisingEdge(dut.clk_i)
    dut.sweep_done_i.value = 0


async def gate_setup(dut, settle=6, max_home=100, timeout=50):
    for s in ("start_i", "sweep_done_i", "sw_psen_i", "sw_psincdec_i"):
        getattr(dut, s).value = 0
    dut.settle_cycles_i.value = settle
    dut.step_timeout_i.value = timeout
    dut.max_home_steps_i.value = max_home
    dut.clk_phase_raw_i.value = 0
    dut.clk_catch_raw_i.value = 0
    await start(dut, "clk_i", "clk_phase_raw_i", "clk_catch_raw_i")


async def one_scan(dut, steps=7):
    cocotb.start_soon(sweeper(dut, steps))
    await RisingEdge(dut.clk_i)
    dut.start_i.value = 1
    await RisingEdge(dut.clk_i)
    dut.start_i.value = 0
    t_ce = t_arm = None
    for k in range(2000):
        await RisingEdge(dut.clk_i)
        if t_ce is None and int(dut.ce_o.value):
            t_ce = k
        if t_arm is None and int(dut.arm_o.value):
            t_arm = k
        if int(dut.done_o.value):
            return dict(t_ce=t_ce, t_arm=t_arm, fail=int(dut.home_fail_o.value), code=int(dut.fail_code_o.value),
                        home=int(dut.home_steps_o.value))
    raise AssertionError(f"scan did not finish: state {int(dut.dut.st.value)} pos {dut.phase_pos_o.value} "
                         f"home {int(dut.home_steps_o.value)} pending {dut.dut.pending.value} scans {int(dut.scans_o.value)} "
                         f"start {dut.start_i.value} busy {dut.busy_o.value} rst {dut.rst_i.value} ce {dut.ce_o.value}")


@cocotb.test()
async def probe_gate_sequence_and_homing(dut):
    await gate_setup(dut, settle=6)
    ps = PSModel(dut)
    gp = Counter(dut.clk_phase_o, dut.clk_phase_raw_i)
    gc = Counter(dut.clk_catch_o, dut.clk_catch_raw_i)
    await ClockCycles(dut.clk_i, 30)
    assert gp.toggles == 0 and gc.toggles == 0, "probe clocks run while gated off"
    r = await one_scan(dut, 7)
    assert r["fail"] == 0 and r["code"] == 0
    assert r["t_arm"] - r["t_ce"] >= 6                  # armed only after the settle time
    assert r["home"] == 7                                # 7 reverse steps, counted
    assert int(dut.phase_pos_o.value.to_signed()) == 0 and ps.pos == 0
    assert int(dut.ce_o.value) == 0 and int(dut.arm_o.value) == 0
    assert int(dut.scans_o.value) == 1
    await ClockCycles(dut.clk_i, 5)
    t = gp.toggles
    await ClockCycles(dut.clk_i, 30)
    assert gp.toggles == t                               # gated off again
    # a request from the sweeper outside a scan is ignored and counted
    dut.sw_psen_i.value = 1
    await RisingEdge(dut.clk_i)
    dut.sw_psen_i.value = 0
    await ClockCycles(dut.clk_i, 10)
    assert int(dut.sw_reject_o.value) == 1 and ps.pos == 0


@cocotb.test()
async def probe_gate_home_failures(dut):
    await gate_setup(dut, max_home=3)
    ps = PSModel(dut)
    r = await one_scan(dut, 7)
    assert r["fail"] == 1 and r["code"] == 2             # more than max_home_steps
    assert int(dut.ce_o.value) == 0                      # disabled even on failure
    dut.max_home_steps_i.value = 100
    await ClockCycles(dut.clk_i, 5)
    # the MMCM stops answering during homing: step timeout
    async def stall_after_sweep():
        while not int(dut.sweep_done_i.value):
            await RisingEdge(dut.clk_i)
        ps.stall = True
    cocotb.start_soon(stall_after_sweep())
    r = await one_scan(dut, 2)
    assert r["fail"] == 1 and r["code"] == 1
    assert int(dut.ce_o.value) == 0


# ============================================================================ ai_mmcm_drp
INIT = {0x08: 0x1FFF, 0x09: 0x8ABC, 0x0A: 0xF00F, 0x16: 0xFFFF}
PROFILES = {0: [(0x08, 0x1000, 0x0082), (0x09, 0x8000, 0x0005), (0x16, 0xC000, 0x0208)],
            1: [(0x08, 0x1000, 0x0041), (0x0A, 0xF000, 0x0123)]}


class DRPModel:
    def __init__(self, dut, lock_cycles=20, lock=True):
        self.dut, self.regs, self.lock_cycles, self.lock = dut, dict(INIT), lock_cycles, lock
        self.writes, self.writes_in_reset = [], 0
        self.steps = []
        for s in ("drdy_i", "do_i", "locked_i", "psdone_i"):
            getattr(dut, s).value = 0
        dut.locked_i.value = 1
        cocotb.start_soon(self._drp())
        cocotb.start_soon(self._lock())
        cocotb.start_soon(self._ps())

    async def _drp(self):
        d = self.dut
        while True:
            await RisingEdge(d.clk_i)
            if int(d.den_o.value):
                a, we, di = int(d.daddr_o.value), int(d.dwe_o.value), int(d.di_o.value)
                rst = int(d.mmcm_rst_o.value)
                await ClockCycles(d.clk_i, 3)
                if we:
                    self.regs[a] = di
                    self.writes.append((a, di))
                    self.writes_in_reset += rst
                else:
                    d.do_i.value = self.regs.get(a, 0)
                d.drdy_i.value = 1
                await RisingEdge(d.clk_i)
                d.drdy_i.value = 0

    async def _lock(self):
        d = self.dut
        while True:
            await RisingEdge(d.clk_i)
            if int(d.mmcm_rst_o.value):
                d.locked_i.value = 0
                while int(d.mmcm_rst_o.value):
                    await RisingEdge(d.clk_i)
                if self.lock:
                    await ClockCycles(d.clk_i, self.lock_cycles)
                    d.locked_i.value = 1

    async def _ps(self):
        d = self.dut
        while True:
            await RisingEdge(d.clk_i)
            if int(d.psen_o.value):
                assert int(d.locked_i.value) == 1, "phase step before lock"
                self.steps.append(int(d.psincdec_o.value))
                await ClockCycles(d.clk_i, 4)
                d.psdone_i.value = 1
                await RisingEdge(d.clk_i)
                d.psdone_i.value = 0


async def drp_change(dut, profile, target):
    dut.profile_i.value = profile
    dut.phase_target_i.value = target
    await RisingEdge(dut.clk_i)
    dut.start_i.value = 1
    await RisingEdge(dut.clk_i)
    dut.start_i.value = 0
    relock = prof = 0
    for _ in range(5000):
        await RisingEdge(dut.clk_i)
        relock += int(dut.relock_o.value)
        prof += int(dut.profile_o.value)
        if int(dut.done_o.value):
            return dict(err=int(dut.error_o.value), code=int(dut.err_code_o.value), relock=relock, profile=prof)
    raise AssertionError(f"no done_o: state {int(dut.dut.dut.st.value)} ent {int(dut.dut.ent.value)} rst {dut.mmcm_rst_o.value}")


async def drp_setup(dut):
    for s in ("start_i", "profile_i", "phase_target_i"):
        getattr(dut, s).value = 0
    dut.drp_timeout_i.value = 50
    dut.lock_timeout_i.value = 500
    dut.step_timeout_i.value = 50
    await start(dut)


@cocotb.test()
async def mmcm_drp_profile_change_restores_phase(dut):
    await drp_setup(dut)
    m = DRPModel(dut)
    r = await drp_change(dut, 0, -6)
    assert r["err"] == 0 and r["relock"] == 1 and r["profile"] == 1
    for a, mask, data in PROFILES[0]:
        assert m.regs[a] == (INIT[a] & mask) | data, hex(a)
    assert m.regs[0x0A] == INIT[0x0A]                    # untouched register
    assert len(m.writes) == 3 and m.writes_in_reset == 3 # every write with the MMCM in reset
    assert m.steps == [0] * 6                            # 6 steps back, after lock
    assert int(dut.mmcm_rst_o.value) == 0 and int(dut.active_profile_o.value) == 0
    m.steps.clear()
    r = await drp_change(dut, 1, 4)
    assert r["err"] == 0 and m.steps == [1] * 4
    assert m.regs[0x0A] == (INIT[0x0A] & 0xF000) | 0x0123
    assert int(dut.active_profile_o.value) == 1


@cocotb.test()
async def mmcm_drp_errors(dut):
    await drp_setup(dut)
    m = DRPModel(dut, lock=False)
    r = await drp_change(dut, 1, 3)
    assert r["err"] == 1 and r["code"] == 2 and r["profile"] == 0    # lock timeout
    assert m.steps == []                                              # no phase steps without lock
    assert int(dut.mmcm_rst_o.value) == 0
    r = await drp_change(dut, 5, 0)
    assert r["err"] == 1 and r["code"] == 4                           # no such profile

