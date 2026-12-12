#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Run a project's cocotb tests against your src/ or against the reference in hw/.

    python3 tools/check.py 00            # your code
    python3 tools/check.py 00 --impl hw  # the reference solution
"""
import argparse
import json
import sys
from pathlib import Path

from cocotb_tools.runner import get_runner

ROOT = Path(__file__).resolve().parent.parent


def project_dir(number: str) -> Path:
    matches = sorted((ROOT / "projects").glob(f"{int(number):02d}-*"))
    if not matches:
        sys.exit(f"no project {number} in projects/")
    return matches[0]


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("project")
    ap.add_argument("--impl", choices=["src", "hw"], default="src")
    ap.add_argument("--sim", choices=["icarus", "verilator"], default="icarus")
    ap.add_argument("--waves", action="store_true")
    args = ap.parse_args()

    proj = project_dir(args.project)
    meta = json.loads((proj / "project.json").read_text())
    src_dir = proj / "src" if args.impl == "src" else ROOT / "hw" / proj.name
    sources = sorted(src_dir.glob("*.sv")) + sorted(src_dir.glob("*.v"))
    if not sources:
        sys.exit(f"no .sv or .v files in {src_dir}")

    build = ROOT / "build" / proj.name / args.impl
    runner = get_runner(args.sim)
    build_args = ["-g2012"] if args.sim == "icarus" else ["--timing", "-Wno-fatal"]
    runner.build(
        sources=sources,
        hdl_toplevel=meta["top"],
        build_dir=build,
        build_args=build_args,
        waves=args.waves,
        always=True,
        timescale=("1ns", "1ps"),
    )
    results = runner.test(
        hdl_toplevel=meta["top"],
        test_module=meta["tests"],
        test_dir=proj / "tests",
        build_dir=build,
        waves=args.waves,
    )
    # results is the path of the JUnit XML file; count failures from it.
    import xml.etree.ElementTree as ET

    tree = ET.parse(results)
    cases = tree.findall(".//testcase")
    failed = [c.get("name") for c in cases if c.find("failure") is not None or c.find("error") is not None]
    print()
    print(f"project {proj.name} ({args.impl}): {len(cases) - len(failed)}/{len(cases)} tests pass")
    for name in failed:
        print(f"  FAIL {name}")
    return 1 if failed or not cases else 0


if __name__ == "__main__":
    sys.exit(main())
