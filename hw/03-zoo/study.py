"""Place one GPT-2 small layer on the roofline of three chips.

    python3 study.py            # INT8
    python3 study.py --bf16     # BF16, on the chips that support it

Uses your roofline.py: run it once your tests pass.
"""

import argparse

from chips import CHIPS
from roofline import (GPT2_SMALL, bound, decode_tokens_per_second, fits_on_chip,
                      gpt2_layer, intensity, layer_time, ridge_point, weight_bytes)


def show(title, chip, s, ops, resident):
    print(f"  {title}")
    for op in ops:
        moved = op.stored_bytes + (0 if resident else op.activation_bytes)
        ai = intensity(op.flops, moved) if moved else float("inf")
        print(f"    {op.name:<7} {op.flops / 1e9:9.3f} Gop {moved / 1e6:9.3f} MB"
              f"  {ai:8.1f} op/B  {bound(chip, s, ai)}")
    t = layer_time(chip, s, ops, resident)
    print(f"    layer   {t * 1e6:9.1f} us   x{GPT2_SMALL.n_layer} layers = {t * GPT2_SMALL.n_layer * 1e3:.3f} ms")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--bf16", action="store_true")
    ap.add_argument("--prompt", type=int, default=1024)
    args = ap.parse_args()
    s = 2 if args.bf16 else 1
    n = args.prompt
    w = weight_bytes(s)
    print(f"GPT-2 small, {'BF16' if s == 2 else 'INT8'}: {w / 1e6:.1f} MB of layer weights\n")
    for chip in CHIPS:
        if s not in chip.peak:
            continue
        print(f"{chip.name}: ridge {ridge_point(chip, s):.0f} op/B, "
              f"weights {'fit' if fits_on_chip(chip, w) else 'do not fit'} on chip")
        show(f"prefill, 1 x {n} tokens, activations in DRAM", chip, s,
             gpt2_layer(1, n, n, s), resident=False)
        show(f"prefill, 1 x {n} tokens, activations on chip", chip, s,
             gpt2_layer(1, n, n, s), resident=True)
        show(f"decode, 1 sequence, {n} tokens of context", chip, s,
             gpt2_layer(1, 1, n, s), resident=False)
        for b in (1, 16, 256):
            tps = decode_tokens_per_second(chip, s, b, n)
            print(f"    decode batch {b:>3}: {tps:12,.0f} tokens/s, "
                  f"{chip.tdp / tps * 1e3:9.3f} mJ/token at TDP")
        print()


if __name__ == "__main__":
    main()
