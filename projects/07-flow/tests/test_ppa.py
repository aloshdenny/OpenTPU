# SPDX-License-Identifier: Apache-2.0
"""Tests for module 07: reading what the flow made.

Run with `make check P=07` from the repository root. These tests need no
flow run: they use a metrics file saved from a real run of the FIFO at 10 ns
(fifo_10ns_metrics.json) and small netlists written out below.
"""

import json
import math
from collections import Counter
from pathlib import Path

import pytest

import ppa

METRICS = json.loads((Path(__file__).parent / "fifo_10ns_metrics.json").read_text())

NETLIST = """\
module fifo (clk,
    rst,
    rdata);
 input clk;
 input rst;
 output [1:0] rdata;

 wire _0000_;
 wire \\mem[0][1] ;

 sky130_fd_sc_hd__decap_3 FILLER_0_102 ();
 sky130_fd_sc_hd__tapvpwrvgnd_1 TAP_TAPCELL_ROW_0_10 ();
 sky130_fd_sc_hd__dfxtp_2 _1222_ (.CLK(clknet_leaf_7_clk),
    .D(_0114_),
    .Q(_0000_));
 sky130_fd_sc_hd__dfxtp_2 \\mem[0][1]$_DFFE_PP_  (.CLK(clknet_leaf_3_clk),
    .D(_0007_),
    .Q(\\mem[0][1] ));
 sky130_fd_sc_hd__dfrtp_4 _1223_ (.CLK(clk),
    .D(_0115_),
    .RESET_B(rst),
    .Q(rdata[0]));
 sky130_fd_sc_hd__mux4_2 _0511_ (.A0(_0000_),
    .S0(net151),
    .X(_0344_));
 sky130_fd_sc_hd__mux2_1 _0512_ (.A0(_0344_),
    .X(_0345_));
 sky130_fd_sc_hd__mux2_1 _0513_ (.A0(_0345_),
    .X(rdata[1]));
 sky130_fd_sc_hd__dlxtp_1 _0600_ (.D(_0001_),
    .GATE(clk),
    .Q(_0002_));
 sky130_fd_sc_hd__clkbuf_16 clkbuf_0_clk (.A(clk),
    .X(clknet_0_clk));
 sky130_fd_sc_hd__clkbuf_2 hold12 (.A(_0003_),
    .X(_0004_));
 sky130_fd_sc_hd__decap_3 FILLER_0_116 ();
endmodule
"""


# --- summary ---------------------------------------------------------------

def test_summary_of_a_real_run():
    s = ppa.summary(METRICS)
    assert s["cells"] == 1963
    assert s["flops"] == 273
    assert s["cell_area"] == pytest.approx(16498.3, abs=0.1)
    assert s["die_area"] == pytest.approx(34619.4, abs=0.1)
    assert s["utilisation"] == pytest.approx(16498.3 / 34619.4, rel=1e-4)
    assert s["setup_slack"] == pytest.approx(1.718, abs=1e-3)
    assert s["hold_slack"] == pytest.approx(0.115, abs=1e-3)
    assert s["power_mw"] == pytest.approx(4.243, abs=1e-3), "power__total is in watts: report mW"
    assert s["violations"] == 0
    assert s["clean"] is True


def test_violations_add_up():
    m = dict(METRICS)
    m["design__max_slew_violation__count"] = 3
    m["design__lvs_error__count"] = 1
    m["route__drc_errors"] = 2
    s = ppa.summary(m)
    assert s["violations"] == 6
    assert s["clean"] is False, "a run with violations does not sign off"


def test_a_missing_violation_metric_counts_as_zero():
    m = {k: v for k, v in METRICS.items() if k not in ("route__drc_errors", "klayout__drc_error__count")}
    s = ppa.summary(m)
    assert s["violations"] == 0
    assert s["clean"] is True


@pytest.mark.parametrize("key,value,clean", [
    ("timing__setup__ws", -0.001, False),
    ("timing__setup__ws", 0.0, True),
    ("timing__hold__ws", -0.02, False),
    ("timing__hold__ws", 0.0, True),
])
def test_negative_slack_fails(key, value, clean):
    m = dict(METRICS)
    m[key] = value
    assert ppa.summary(m)["clean"] is clean


# --- fmax ------------------------------------------------------------------

def test_fmax():
    assert ppa.fmax_mhz(10, 0) == pytest.approx(100)
    assert ppa.fmax_mhz(10, 1.718) == pytest.approx(1e3 / 8.282)
    assert ppa.fmax_mhz(4, -1.4) == pytest.approx(1e3 / 5.4), \
        "negative slack: the path takes longer than the period, so fmax is lower"


# --- find_edge -------------------------------------------------------------

def threshold(edge):
    return lambda period: period >= edge


@pytest.mark.parametrize("edge", [3.3, 5.0, 6.77, 9.9])
def test_find_edge_lands_within_tolerance(edge):
    best, tried = ppa.find_edge(threshold(edge), 3.0, 10.0, 0.25)
    assert best >= edge, f"{best} ns fails: find_edge must return a passing period"
    assert best - edge <= 0.25, f"{best} ns is more than 0.25 ns above the edge at {edge}"
    assert all(ok == (p >= edge) for p, ok in tried), "tried must record what passes() said"


def test_find_edge_bisects():
    best, tried = ppa.find_edge(threshold(6.77), 3.0, 10.0, 0.25)
    # 7 ns halved down to 0.25 ns is 5 halvings, plus the two ends.
    assert len(tried) <= 2 + math.ceil(math.log2(7 / 0.25)), \
        f"{len(tried)} runs: each flow run takes a minute, so halve the gap every time"
    assert tried[0] == (10.0, True), "try hi first: if it fails, nothing else will pass"


def test_find_edge_when_lo_passes():
    best, tried = ppa.find_edge(threshold(1.0), 3.0, 10.0, 0.25)
    assert best == 3.0
    assert len(tried) == 2


def test_find_edge_when_nothing_passes():
    with pytest.raises(ValueError):
        ppa.find_edge(threshold(20.0), 3.0, 10.0, 0.25)


def test_find_edge_does_not_assume_a_boolean():
    # passes() may return any truthy or falsy value, such as a row's "clean".
    best, tried = ppa.find_edge(lambda p: 1 if p >= 5 else 0, 3.0, 10.0, 0.5)
    assert 5 <= best <= 5.5
    assert all(isinstance(ok, bool) for _, ok in tried)


# --- netlists --------------------------------------------------------------

def test_cell_histogram():
    h = ppa.cell_histogram(NETLIST)
    assert h == Counter({
        "decap_3": 2, "tapvpwrvgnd_1": 1, "dfxtp_2": 2, "dfrtp_4": 1, "mux4_2": 1,
        "mux2_1": 2, "dlxtp_1": 1, "clkbuf_16": 1, "clkbuf_2": 1,
    }), "count one per instance, named without the sky130_fd_sc_hd__ prefix"


def test_cell_histogram_other_libraries():
    text = " sky130_fd_sc_hs__dfxtp_1 _1_ (.CLK(clk));\n sky130_fd_sc_hs__inv_4 _2_ (.A(a));\n"
    assert ppa.cell_histogram(text) == Counter({"dfxtp_1": 1, "inv_4": 1})


@pytest.mark.parametrize("cell,flop", [
    ("dfxtp_2", True), ("dfrtp_4", True), ("dfbbn_1", True), ("edfxtp_1", True),
    ("sdfxbp_1", True), ("sedfxtp_1", True),
    ("dlxtp_1", False), ("mux2_1", False), ("clkbuf_16", False), ("decap_3", False),
    ("fill_1", False), ("dlygate4sd3_1", False), ("a21bo_2", False), ("and2b_2", False),
])
def test_is_flop(cell, flop):
    assert ppa.is_flop(cell) is flop, f"{cell} is {'a' if flop else 'not a'} flip-flop"


def test_flops_in_a_netlist():
    assert ppa.flops(ppa.cell_histogram(NETLIST)) == 3, "a latch (dlxtp) is not a flip-flop"
