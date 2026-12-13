"""Run a program on one of the three machines.

    python3 run.py inorder dot_inorder.s           # cold cache
    python3 run.py vliw dot_vliw.s --warm          # run twice, report the second
    python3 run.py static dot_static.s
    python3 run.py inorder dot_inorder.s --trace   # what happened on every cycle
"""

import argparse
import random

from machines import Cache, ProgramError, run_inorder, run_static, run_vliw


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("machine", choices=["inorder", "vliw", "static"])
    ap.add_argument("program")
    ap.add_argument("--warm", action="store_true", help="run once first, then report a second run")
    ap.add_argument("--trace", action="store_true")
    ap.add_argument("--seed", type=int, default=0, help="for the random a and b")
    args = ap.parse_args()
    source = open(args.program).read()
    r = random.Random(args.seed)
    data = {i: r.randrange(-128, 128) for i in range(16)}
    want = sum(data[i] * data[8 + i] for i in range(8))
    trace = [] if args.trace else None
    try:
        if args.machine == "static":
            result = run_static(source, data)
        else:
            run = run_inorder if args.machine == "inorder" else run_vliw
            cache = Cache()
            if args.warm:
                run(source, data, cache)
            result = run(source, data, cache, trace=trace)
    except ProgramError as e:
        raise SystemExit(f"rejected: {e}")
    for cycle, what in trace or []:
        print(f"  {cycle:>4}  {what}")
    got = result.mem.get(16)
    print(f"{result.cycles} cycles ({result.stalls} stalled), "
          f"mem[16] = {got}, expected {want}: {'right' if got == want else 'WRONG'}")


if __name__ == "__main__":
    main()
