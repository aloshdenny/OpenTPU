#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Module 07: harden the FIFO again and again, changing one knob, and watch.

    python3 sweep.py period                   # bisect for the fastest clock (about 8 runs)
    python3 sweep.py period --lo 3 --hi 10 --tol 0.25
    python3 sweep.py util 30 50 70 85         # one run per core utilisation, in parallel

Run it from the repository root with `make sweep P=07 KIND=period`, or from
this folder. Each run lands in build/07-flow/<impl>/flow-fifo-<tag>/, and the
table is saved as build/07-flow/<impl>/sweep-<kind>.csv.

This file is given. It uses your ppa.py to read every run.
"""
import argparse
import csv
import json
import os
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1] if HERE.parent.name == "hw" else HERE.parents[2]
sys.path[:0] = [str(HERE), str(ROOT / "tools")]

import harden  # noqa: E402
import ppa     # noqa: E402

IMPL = "hw" if HERE.parent.name == "hw" else "src"
COLUMNS = ["tag", "period", "util", "ok", "cells", "flops", "cell_area", "die_area",
           "utilisation", "setup_slack", "hold_slack", "power_mw", "violations", "clean"]


def harden_once(tag, **overrides):
    """Run the flow once with these config keys changed. Returns a row."""
    code, run = harden.run_flow("07", IMPL, "fifo", overrides, tag=tag, quiet=True)
    row = {"tag": tag, "period": overrides.get("CLOCK_PERIOD", 10),
           "util": overrides.get("FP_CORE_UTIL", 40), "ok": code == 0}
    metrics = run / "final" / "metrics.json" if run else None
    # A run that fails a check at the end (setup at the typical corner, say)
    # exits with an error but still writes its metrics: read them anyway.
    if metrics and metrics.exists():
        row.update(ppa.summary(json.loads(metrics.read_text())))
        row["clean"] = row["clean"] and row["ok"]
    else:
        row["clean"] = False
    print(line(row), flush=True)
    return row


def line(row):
    if "setup_slack" not in row:
        return f"  {row['tag']:<10} the flow stopped before the end: see the error in its runs/ folder"
    return (f"  {row['tag']:<10} {row['period']:>6.3f} ns  util {row['utilisation']:>5.1%}  "
            f"cells {row['cells']:>5}  area {row['cell_area']:>8.0f} um2  "
            f"setup {row['setup_slack']:>+7.3f}  hold {row['hold_slack']:>+6.3f}  "
            f"{row['power_mw']:>5.2f} mW  {'clean' if row['clean'] else 'FAILS'}"
            f"{'' if row['ok'] else ' (the flow exited with an error)'}")


def save(rows, kind):
    out = ROOT / "build" / "07-flow" / IMPL / f"sweep-{kind}.csv"
    out.parent.mkdir(parents=True, exist_ok=True)
    with out.open("w", newline="") as f:
        w = csv.DictWriter(f, COLUMNS, extrasaction="ignore")
        w.writeheader()
        w.writerows(rows)
    print(f"\nsaved {out.relative_to(ROOT)}")


def main():
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="kind", required=True)
    p = sub.add_parser("period", help="bisect for the shortest clock period that signs off")
    p.add_argument("--lo", type=float, default=3.0)
    p.add_argument("--hi", type=float, default=10.0)
    p.add_argument("--tol", type=float, default=0.25)
    u = sub.add_parser("util", help="one run per core utilisation (percent)")
    u.add_argument("utils", type=int, nargs="+")
    u.add_argument("--period", type=float, default=10.0)
    args = ap.parse_args()

    if args.kind == "period":
        rows = []

        def passes(period):
            row = harden_once(f"p{period:g}", CLOCK_PERIOD=round(period, 4))
            rows.append(row)
            return row["clean"]

        edge, tried = ppa.find_edge(passes, args.lo, args.hi, args.tol)
        best = next(r for r in rows if r["period"] == round(edge, 4))
        print(f"\nshortest clean period: {edge:g} ns, "
              f"fmax there {ppa.fmax_mhz(best['period'], best['setup_slack']):.0f} MHz "
              f"after {len(tried)} runs")
        save(sorted(rows, key=lambda r: r["period"]), "period")
    else:
        jobs = min(len(args.utils), max(1, (os.cpu_count() or 2) // 2))
        with ThreadPoolExecutor(jobs) as pool:
            rows = list(pool.map(
                lambda u: harden_once(f"u{u}", FP_CORE_UTIL=u, CLOCK_PERIOD=args.period,
                                      PL_TARGET_DENSITY_PCT=min(u + 10, 95)),
                args.utils))
        save(rows, "util")


if __name__ == "__main__":
    main()
