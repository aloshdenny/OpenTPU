#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Take a project from RTL to GDS with LibreLane on sky130, then print its PPA.

    python3 tools/harden.py 00                    # harden your src/
    python3 tools/harden.py 00 --impl hw          # harden the reference solution
    python3 tools/harden.py 01 --flow cla32       # a project with several flows
    python3 tools/harden.py 00 --view             # open the latest GDS in KLayout
    python3 tools/harden.py 00 --report           # PPA of the latest run
    python3 tools/harden.py 07 --set CLOCK_PERIOD=4 --tag p4   # override a knob

Each JSON file in a project's flow/ folder is one flow. Runs land in
build/NN-name/<impl>/flow-<name>[-<tag>]/runs/. A flow may list "uses":
RTL files from earlier modules' reference solutions, as globs from the
repository root (module 07 hardens module 06's FIFO this way). A flow may
also name "pins": a LibreLane pin-order file in its flow/ folder, which
fixes the side each port sits on (module 10 puts the clock alone on one side).
And it may name "pnr_sdc": an SDC in its flow/ folder that place and route
uses instead of LibreLane's base.sdc. Signoff still checks base.sdc (left
alone, LibreLane would sign off with the pnr_sdc too), so a pnr_sdc may only
ask for more, never less (module 12 asks for more hold on its inputs).
"""
import argparse
import importlib.util
import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

# Course-wide settings, applied to every flow unless its config sets them.
#  - The resizer otherwise picks sky130's delay cells (clkdlybuf4s*, dlymetal6s*)
#    as fanout buffers, and its hold fixing picks the delay gates (dlygate*).
#    All of them are deliberately slow and weak: chains of them added several
#    ns to module 02's critical path and broke the slew limit. Without them,
#    both repairs use ordinary buffers.
#  - It also leans on the weakest buffers (buf_1, clkbuf_1), whose output slew
#    breaks the limit at the slow corner once a net is long.
#  - A fanout limit of 6 (the default is 10) and a 30% slew margin for the
#    resizer (the default is 20) keep every net's slew inside the limit at the
#    slow, high-parasitic corner. That repair runs after placement, on
#    estimated wires. Clock-tree leaf buffers drive more than 6 flip-flops by
#    design, so the report counts them as fanout violations: those are advisory.
#  - A flow's own EXTRA_EXCLUDED_CELLS are added to the list below.
DEFAULTS = {
    "MAX_FANOUT_CONSTRAINT": 6,
    "DESIGN_REPAIR_MAX_SLEW_PCT": 30,
    "EXTRA_EXCLUDED_CELLS": [
        "sky130_fd_sc_hd__clkdlybuf4s*",
        "sky130_fd_sc_hd__dlymetal6s*",
        "sky130_fd_sc_hd__dlygate4sd*",
        "sky130_fd_sc_hd__buf_1",
        "sky130_fd_sc_hd__clkbuf_1",
    ],
}


def project_dir(number: str) -> Path:
    matches = sorted((ROOT / "projects").glob(f"{int(number):02d}-*"))
    if not matches:
        sys.exit(f"no project {number} in projects/")
    return matches[0]


def latest_run(flow_dir: Path) -> Path:
    runs = sorted((flow_dir / "runs").glob("*"), key=lambda p: p.stat().st_mtime)
    if not runs:
        sys.exit(f"no runs in {flow_dir / 'runs'}: run `make harden` first")
    return runs[-1]


def report(run: Path) -> None:
    metrics = run / "final" / "metrics.json"
    if not metrics.exists():
        print(f"no final metrics in {run}: the flow did not finish")
        return
    m = json.loads(metrics.read_text())
    rows = [
        ("cells", "design__instance__count__stdcell"),
        ("flip-flops", "design__instance__count__class:sequential_cell"),
        ("cell area (um^2)", "design__instance__area__stdcell"),
        ("die area (um^2)", "design__die__area"),
        ("worst setup slack (ns)", "timing__setup__ws"),
        ("worst hold slack (ns)", "timing__hold__ws"),
        ("total power (W)", "power__total"),
        ("max slew violations", "design__max_slew_violation__count"),
        ("max cap violations", "design__max_cap_violation__count"),
        ("max fanout (advisory)", "design__max_fanout_violation__count"),
        ("DRC errors (Magic)", "magic__drc_error__count"),
        ("DRC errors (KLayout)", "klayout__drc_error__count"),
        ("LVS errors", "design__lvs_error__count"),
    ]
    print(f"\nPPA of {run.parent.parent.name}/{run.name}")
    for label, key in rows:
        print(f"  {label:<26} {m.get(key, 'n/a')}")
    # Setup slack at the three process corners: typical, slow (ss, hot, low
    # voltage) and fast. Signoff needs the slow corner to pass.
    for corner, label in (("nom_tt_025C_1v80", "typical"), ("nom_ss_100C_1v60", "slow"),
                          ("nom_ff_n40C_1v95", "fast")):
        key = f"timing__setup__ws__corner:{corner}"
        if key in m:
            print(f"  {'setup slack, ' + label + ' (ns)':<26} {m[key]:.3f}")
    # Area straight after synthesis, before placement and timing repair add buffers.
    synth = sorted(run.glob("*-yosys-synthesis/state_out.json"))
    if synth:
        sm = json.loads(synth[0].read_text()).get("metrics", {})
        if "design__instance__area" in sm:
            print(f"  {'area after synthesis':<26} {sm['design__instance__area']:.1f} um^2 "
                  f"({sm.get('design__instance__count', '?')} cells)")


def pick_flow(proj: Path, flow):
    flows = sorted(p.stem for p in (proj / "flow").glob("*.json"))
    if flow:
        if flow not in flows:
            sys.exit(f"no flow {flow!r} in {proj / 'flow'}: choose from {', '.join(flows)}")
        return flow
    if len(flows) == 1:
        return flows[0]
    sys.exit(f"{proj.name} has several flows; pick one with FLOW=...: {', '.join(flows)}")


def flow_dir_for(proj: Path, impl: str, flow: str, tag=None) -> Path:
    return ROOT / "build" / proj.name / impl / (f"flow-{flow}" + (f"-{tag}" if tag else ""))


def run_flow(project: str, impl="src", flow=None, overrides=None, tag=None, quiet=False):
    """Harden one flow, with any config keys in overrides replaced.
    Returns (exit code, the run's folder or None)."""
    proj = project_dir(project)
    flow = pick_flow(proj, flow)
    flow_dir = flow_dir_for(proj, impl, flow, tag)
    own = json.loads((proj / "flow" / f"{flow}.json").read_text())
    own.update(overrides or {})
    uses = own.pop("uses", [])
    pins = own.pop("pins", None)
    if pins:
        own["IO_PIN_ORDER_CFG"] = str(proj / "flow" / pins)
    pnr_sdc = own.pop("pnr_sdc", None)
    if pnr_sdc:
        own["PNR_SDC_FILE"] = str(proj / "flow" / pnr_sdc)
        librelane = Path(importlib.util.find_spec("librelane").origin).parent
        own["SIGNOFF_SDC_FILE"] = str(librelane / "scripts" / "base.sdc")
    cfg = dict(DEFAULTS)
    cfg.update(own)
    # A flow's own excluded cells add to the course-wide ones.
    cfg["EXTRA_EXCLUDED_CELLS"] = DEFAULTS["EXTRA_EXCLUDED_CELLS"] + own.get("EXTRA_EXCLUDED_CELLS", [])
    src_dir = proj / "src" if impl == "src" else ROOT / "hw" / proj.name
    files = sorted(src_dir.glob("*.sv")) + sorted(src_dir.glob("*.v"))
    for pattern in uses:
        files += sorted(ROOT.glob(pattern))
    if not files:
        sys.exit(f"no RTL to harden in {src_dir}")
    cfg["VERILOG_FILES"] = [str(p) for p in files]
    flow_dir.mkdir(parents=True, exist_ok=True)
    (flow_dir / "config.json").write_text(json.dumps(cfg, indent=2))
    out = subprocess.DEVNULL if quiet else None
    code = subprocess.call([sys.executable, "-m", "librelane", "config.json"], cwd=flow_dir,
                           stdout=out, stderr=out)
    runs = sorted((flow_dir / "runs").glob("*"), key=lambda p: p.stat().st_mtime)
    return code, (runs[-1] if runs else None)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("project")
    ap.add_argument("--impl", choices=["src", "hw"], default="src")
    ap.add_argument("--flow", help="which flow/<name>.json (needed when there are several)")
    ap.add_argument("--view", action="store_true", help="open the latest GDS in KLayout")
    ap.add_argument("--report", action="store_true", help="print the latest run's PPA")
    ap.add_argument("--set", action="append", default=[], metavar="KEY=VALUE",
                    help="override a config key for this run (the value is read as JSON)")
    ap.add_argument("--tag", help="keep this run apart: build/.../flow-<name>-<tag>")
    args = ap.parse_args()

    proj = project_dir(args.project)
    flow = pick_flow(proj, args.flow)

    if args.view or args.report:
        run = latest_run(flow_dir_for(proj, args.impl, flow, args.tag))
        if args.report:
            report(run)
            return 0
        gds = sorted((run / "final" / "gds").glob("*.gds"))
        if not gds:
            sys.exit(f"no GDS in {run}/final/gds")
        return subprocess.call(["klayout", str(gds[0])])

    overrides = {}
    for item in args.set:
        key, _, value = item.partition("=")
        try:
            overrides[key] = json.loads(value)
        except json.JSONDecodeError:
            overrides[key] = value
    code, run = run_flow(args.project, args.impl, flow, overrides, args.tag)
    if code == 0 and run:
        report(run)
    return code


if __name__ == "__main__":
    sys.exit(main())
