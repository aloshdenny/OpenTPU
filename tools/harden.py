#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Take a project from RTL to GDS with LibreLane on sky130, then print its PPA.

    python3 tools/harden.py 00            # harden your src/
    python3 tools/harden.py 00 --impl hw  # harden the reference solution
    python3 tools/harden.py 00 --view     # open the latest GDS in KLayout

Runs land in build/NN-name/<impl>/flow/runs/.
"""
import argparse
import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def project_dir(number: str) -> Path:
    matches = sorted((ROOT / "projects").glob(f"{int(number):02d}-*"))
    if not matches:
        sys.exit(f"no project {number} in projects/")
    return matches[0]


def latest_run(flow_dir: Path) -> Path:
    runs = sorted((flow_dir / "runs").glob("*"), key=lambda p: p.stat().st_mtime)
    if not runs:
        sys.exit(f"no runs in {flow_dir / 'runs'}: run `make harden P=..` first")
    return runs[-1]


def report(run: Path) -> None:
    metrics = run / "final" / "metrics.json"
    if not metrics.exists():
        print(f"no final metrics in {run}: the flow did not finish")
        return
    m = json.loads(metrics.read_text())
    rows = [
        ("cells", "design__instance__count__stdcell"),
        ("cell area (um^2)", "design__instance__area__stdcell"),
        ("die area (um^2)", "design__die__area"),
        ("worst setup slack (ns)", "timing__setup__ws"),
        ("worst hold slack (ns)", "timing__hold__ws"),
        ("total power (W)", "power__total"),
        ("DRC errors (Magic)", "magic__drc_error__count"),
        ("DRC errors (KLayout)", "klayout__drc_error__count"),
        ("LVS errors", "design__lvs_error__count"),
    ]
    print(f"\nPPA of {run.name}")
    for label, key in rows:
        print(f"  {label:<24} {m.get(key, 'n/a')}")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("project")
    ap.add_argument("--impl", choices=["src", "hw"], default="src")
    ap.add_argument("--view", action="store_true", help="open the latest GDS in KLayout")
    ap.add_argument("--report", action="store_true", help="print the latest run's PPA")
    args = ap.parse_args()

    proj = project_dir(args.project)
    flow_dir = ROOT / "build" / proj.name / args.impl / "flow"

    if args.view or args.report:
        run = latest_run(flow_dir)
        if args.report:
            report(run)
            return 0
        gds = sorted((run / "final" / "gds").glob("*.gds"))
        if not gds:
            sys.exit(f"no GDS in {run}/final/gds")
        return subprocess.call(["klayout", str(gds[0])])

    cfg = json.loads((proj / "flow" / "config.json").read_text())
    src_dir = proj / "src" if args.impl == "src" else ROOT / "hw" / proj.name
    cfg["VERILOG_FILES"] = [str(p) for p in sorted(src_dir.glob("*.sv")) + sorted(src_dir.glob("*.v"))]
    flow_dir.mkdir(parents=True, exist_ok=True)
    (flow_dir / "config.json").write_text(json.dumps(cfg, indent=2))

    code = subprocess.call([sys.executable, "-m", "librelane", "config.json"], cwd=flow_dir)
    if code == 0:
        report(latest_run(flow_dir))
    return code


if __name__ == "__main__":
    sys.exit(main())
