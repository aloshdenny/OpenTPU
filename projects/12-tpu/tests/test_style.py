# SPDX-License-Identifier: Apache-2.0
"""Is your SystemVerilog the kind a synthesiser turns into the circuit you meant?

Two tools check it, the way a real project's CI would:
  - Verilator's linter, failing on the warnings that point at real bugs
    (latches, a signal driven from two places, blocking assignments in
    clocked logic, mismatched widths, nets nobody drives);
  - Yosys, which synthesises each module to gates and fails if it finds a
    latch or a net with more than one driver.
"""
import os
import re
import shutil
import subprocess
from pathlib import Path

import pytest

IMPL = Path(os.environ["OPENTPU_IMPL_DIR"])
ROOT = Path(__file__).resolve().parents[3]
TOPS = ["dma", "mover", "vpu", "tpu"]
# The fewest cells each top can synthesise to once it is written, and the
# fewest flip-flops. Synthesis runs with small buffers, to be quick.
PARAMS = {"dma": {"N": 4, "LAT": 2},
          "mover": {"N": 4},
          "vpu": {"N": 4},
          "tpu": {"N": 4, "M": 2, "WD": 8, "AD": 16, "CD": 16, "VD": 16, "PB": 8}}
MIN_CELLS = {"dma": 150, "mover": 300, "vpu": 3000, "tpu": 12000}
MIN_FLOPS = {"dma": 60, "mover": 150, "vpu": 300, "tpu": 2000}

# Verilator warnings that mean the circuit is not what the code seems to say.
SERIOUS = {
    "LATCH": "a latch: some path through an always_comb block leaves an output unassigned",
    "NOLATCH": "always_latch that does not make a latch",
    "MULTIDRIVEN": "a signal assigned from more than one always block",
    "BLKSEQ": "a blocking assignment (=) in clocked logic: use <= there",
    "COMBDLY": "a non-blocking assignment (<=) in combinational logic: use = there",
    "WIDTHEXPAND": "operands of different widths: the narrow one is zero-extended",
    "WIDTHTRUNC": "a value wider than where it goes: the top bits are lost",
    "UNDRIVEN": "a signal that nothing drives",
    "IMPLICIT": "a net used without being declared",
    "CASEINCOMPLETE": "a case statement with no default that does not cover every value",
    "UNOPTFLAT": "a combinational loop",
}


def sources():
    files = sorted(IMPL.glob("*.sv"))
    assert files, f"no .sv files in {IMPL}"
    # The skew and the MXU come from the reference solutions of modules 09
    # and 10.
    used = [ROOT / "hw" / "09-systolic" / "skew.sv"] + sorted((ROOT / "hw" / "10-mxu").glob("*.sv"))
    return [str(f) for f in files] + [str(f) for f in used]


def need(tool):
    if not shutil.which(tool):
        pytest.skip(f"{tool} is not installed: run inside nix develop")


@pytest.mark.parametrize("top", TOPS)
def test_verilator_lint(top):
    need("verilator")
    run = subprocess.run(
        ["verilator", "--lint-only", "-Wall", "-Wno-fatal", "--top-module", top, *sources()],
        capture_output=True, text=True,
    )
    found = []
    for m in re.finditer(r"%(?:Warning|Error)-?(\w*): ([^\n]*)", run.stderr):
        code, where = m.group(1), m.group(2)
        if code in SERIOUS or not code:
            found.append(f"{code or 'Error'}: {where}\n    ({SERIOUS.get(code, 'does not compile')})")
    assert not found, f"verilator finds {len(found)} problem(s) in {top}:\n" + "\n".join(found)


@pytest.mark.parametrize("top", TOPS)
def test_yosys_synthesis(top):
    need("yosys")
    script = (
        f"read_verilog -sv {' '.join(sources())}; "
        + "".join(f"chparam -set {k} {v} {top}; " for k, v in PARAMS.get(top, {}).items())
        + f"synth -flatten -top {top}; "
        "select -assert-none t:$dlatch t:$_DLATCH_* t:$_DLATCHSR_*; "
        "check -assert; "
        f"select -assert-min {MIN_FLOPS[top]} t:$_*DFF*; "
        f"select -assert-min {MIN_CELLS[top]} t:$_*; "
        "stat"
    )
    run = subprocess.run(["yosys", "-p", script], capture_output=True, text=True)
    if run.returncode:
        tail = "\n".join(l for l in run.stdout.splitlines() + run.stderr.splitlines()
                         if re.search(r"ERROR|Warning|latch|driver", l, re.I))[-1500:]
        pytest.fail(
            f"yosys cannot turn {top} into a clean circuit. A latch, a net with two drivers, "
            f"or a design with no flip-flops (is it still a TODO?):\n{tail}")
