"""pytest entry for the instrument blocks (src/rtl/aging_instruments; cocotb + Verilator).

Each block is built inside its test wrapper and runs the tests of instruments/test_ai_blocks.py whose
name starts with the block's short name. The blocks are not part of fbs_aging_top.
Needs Verilator >= 5.036 and cocotb >= 2.0.
"""
from __future__ import annotations

import os
import shutil
import sys
from pathlib import Path

import pytest

runner = pytest.importorskip("cocotb_tools.runner")

HERE = Path(__file__).resolve().parent
TOP = HERE.parent
FBS = TOP.parents[3] / "external" / "fpgaging-board-support" / "fpga"
INSTR = HERE / "instruments"
if str(INSTR) not in sys.path:
    sys.path.insert(0, str(INSTR))

# test wrapper (sim/instruments/<top>.sv) -> test-name prefix. The wrappers have no ports: with
# Verilator 5.053 and cocotb 2.1, writes to the top-level input ports of these blocks did not
# stick (the internal copy of the port was written and then overwritten), so cocotb drives
# plain variables of a wrapper instead.
BLOCKS = {
    "tb_ai_ref_chain": "ref_chain",
    "tb_ai_null_chain": "null_chain",
    "tb_ai_ring_osc": "ring_osc",
    "tb_ai_probe_gate": "probe_gate",
    "tb_ai_mmcm_drp": "mmcm_drp",
}


def sources():
    fl = TOP / "src" / "rtl" / "aging_instruments" / "files.f"
    return [TOP / ln.strip() for ln in fl.read_text().splitlines() if ln.strip() and not ln.startswith("//")]


@pytest.mark.parametrize("top", sorted(BLOCKS))
def test_block(top):
    if shutil.which(os.environ.get("VERILATOR", "verilator")) is None:
        pytest.skip("verilator not on PATH")
    prefix = BLOCKS[top]
    r = runner.get_runner("verilator")
    build = HERE / "build" / top
    waves = bool(os.environ.get("WAVES"))
    r.build(sources=sources() + [INSTR / f"{top}.sv"], hdl_toplevel=top, build_dir=build,
            build_args=[str(FBS / "verilator.vlt"), "-Wno-fatal", "--timescale", "1ns/1ps"],
            waves=waves, always=True)
    xml = r.test(hdl_toplevel=top, test_module="test_ai_blocks", build_dir=build, test_dir=build,
                 test_filter=rf"(^|\.){prefix}_", waves=waves,
                 extra_env={"PYTHONPATH": os.pathsep.join([str(INSTR), os.environ.get("PYTHONPATH", "")])})
    n, failed = runner.get_results(xml)
    assert n > 0 and failed == 0, f"{failed} of {n} cocotb tests failed, see {xml}"
