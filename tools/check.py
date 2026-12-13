#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Run a project's tests against your src/ or against the reference in hw/.

    python3 tools/check.py 01            # your code
    python3 tools/check.py 01 --impl hw  # the reference solution
    python3 tools/check.py 06 --impl bugs/1   # any folder inside the project

A project's project.json lists what to run:

    {
      "python":  ["tests/test_formats.py"],          # pytest files (optional)
      "benches": [                                    # cocotb benches (optional)
        {"name": "rca4", "top": "rca", "tests": "test_adders",
         "parameters": {"N": 4}}
      ]
    }

Python tests import your modules from the implementation folder, which is
put first on sys.path and passed in OPENTPU_IMPL_DIR. Every bench compiles all
.sv and .v files of that folder and tells its tests which bench it is through
OPENTPU_BENCH. A bench's "uses" adds files from earlier modules' reference
solutions, as globs from the repository root, such as "hw/02-cpu/cpu.sv".
"""
import argparse
import json
import os
import subprocess
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def project_dir(number: str) -> Path:
    matches = sorted((ROOT / "projects").glob(f"{int(number):02d}-*"))
    if not matches:
        sys.exit(f"no project {number} in projects/")
    return matches[0]


def junit_counts(xml_path: Path):
    tree = ET.parse(xml_path)
    cases = [c for c in tree.findall(".//testcase") if c.find("skipped") is None]
    failed = [
        c.get("name")
        for c in cases
        if c.find("failure") is not None or c.find("error") is not None
    ]
    return len(cases), failed


def run_python(proj: Path, impl_dir: Path, build: Path, files):
    build.mkdir(parents=True, exist_ok=True)
    xml = build / "pytest.xml"
    env = dict(os.environ, OPENTPU_IMPL_DIR=str(impl_dir))
    env["PYTHONPATH"] = os.pathsep.join(
        [str(impl_dir), env.get("PYTHONPATH", "")]
    ).rstrip(os.pathsep)
    subprocess.call(
        [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider",
         f"--junitxml={xml}", *[str(proj / f) for f in files]],
        cwd=proj,
        env=env,
    )
    if not xml.exists():
        return 0, ["pytest did not run"]
    return junit_counts(xml)


def run_bench(proj: Path, impl_dir: Path, build: Path, bench: dict, sim: str, waves: bool):
    from cocotb_tools.runner import get_runner

    sources = sorted(impl_dir.glob("*.sv")) + sorted(impl_dir.glob("*.v"))
    if not sources:
        return 0, [f"no .sv or .v files in {impl_dir}"]
    # Files from earlier modules' reference solutions, e.g. "hw/02-cpu/cpu.sv".
    for pattern in bench.get("uses", []):
        sources += sorted(ROOT.glob(pattern))
    runner = get_runner(sim)
    build_args = ["-g2012"] if sim == "icarus" else ["--timing", "-Wno-fatal"]
    try:
        runner.build(
            sources=sources,
            hdl_toplevel=bench["top"],
            build_dir=build,
            build_args=build_args,
            parameters=bench.get("parameters", {}),
            waves=waves,
            always=True,
            timescale=("1ns", "1ps"),
        )
    except Exception as e:  # a compile error: report it as a failure of this bench
        return 1, [f"{bench['name']}: did not compile ({e})"]
    results = runner.test(
        hdl_toplevel=bench["top"],
        test_module=bench["tests"],
        test_dir=proj / "tests",
        build_dir=build,
        waves=waves,
        extra_env={"OPENTPU_BENCH": bench["name"], "OPENTPU_IMPL_DIR": str(impl_dir)},
    )
    total, failed = junit_counts(Path(results))
    return total, [f"{bench['name']}: {n}" for n in failed]


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("project")
    ap.add_argument("--impl", default="src",
                    help="src (yours), hw (the reference), or a folder inside the "
                         "project, such as bugs/1")
    ap.add_argument("--sim", choices=["icarus", "verilator"], default="icarus")
    ap.add_argument("--waves", action="store_true")
    ap.add_argument("--bench", help="run only this bench")
    args = ap.parse_args()

    proj = project_dir(args.project)
    meta = json.loads((proj / "project.json").read_text())
    if args.impl == "hw":
        impl_dir = ROOT / "hw" / proj.name
    else:
        impl_dir = proj / args.impl
        if not impl_dir.is_dir():
            sys.exit(f"no folder {args.impl} in {proj.relative_to(ROOT)}")
    build_root = ROOT / "build" / proj.name / args.impl

    summary = []  # (label, total, failed)
    if meta.get("python") and not args.bench:
        total, failed = run_python(proj, impl_dir, build_root / "python", meta["python"])
        summary.append(("python", total, failed))
    for bench in meta.get("benches", []):
        if args.bench and bench["name"] != args.bench:
            continue
        total, failed = run_bench(
            proj, impl_dir, build_root / bench["name"], bench, args.sim, args.waves
        )
        summary.append((f"rtl {bench['name']}", total, failed))

    print()
    print(f"project {proj.name} ({args.impl})")
    all_total = all_failed = 0
    for label, total, failed in summary:
        print(f"  {label:<16} {total - len(failed)}/{total} pass")
        for name in failed:
            print(f"      FAIL {name}")
        all_total += total
        all_failed += len(failed)
    print(f"{all_total - all_failed}/{all_total} tests pass")
    return 1 if all_failed or not all_total else 0


if __name__ == "__main__":
    sys.exit(main())
