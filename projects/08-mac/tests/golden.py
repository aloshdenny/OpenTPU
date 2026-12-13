# SPDX-License-Identifier: Apache-2.0
"""Golden models for module 08, in plain Python integers.

The BF16 rules are module 01's (hw/01-numbers/formats.py): subnormal inputs
count as zero with their sign, results are rounded to nearest, ties to even,
results too small for a normal number become a signed zero, and every NaN
result is the one pattern 0x7FC0.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "hw" / "01-numbers"))
from formats import BF16_NAN, _classify, _round_to_bf16, pack  # noqa: E402


def wrap(value: int, bits: int) -> int:
    """value as a `bits`-bit two's-complement number would hold it."""
    value &= (1 << bits) - 1
    return value - (1 << bits) if value >> (bits - 1) else value


def clamp(value: int, bits: int):
    """(value saturated to `bits` signed bits, whether it had to be)."""
    lo, hi = -(1 << (bits - 1)), (1 << (bits - 1)) - 1
    return min(max(value, lo), hi), not lo <= value <= hi


class Mac:
    """mac_int8, one clock edge at a time."""

    def __init__(self, acc_w=32, saturate=True):
        self.acc_w, self.saturate = acc_w, saturate
        self.acc, self.sat = 0, False

    def step(self, a, b, en=1, clear=0):
        if not en:
            return
        base = 0 if clear else self.acc
        sat = False if clear else self.sat
        total = base + a * b
        if self.saturate:
            self.acc, over = clamp(total, self.acc_w)
        else:
            self.acc = wrap(total, self.acc_w)
            over = self.acc != total
        self.sat = sat or over


def bf16_fma(a: int, b: int, c: int) -> int:
    """a * b + c in BF16 with a single rounding."""
    ka, sa, ea, ma = _classify(a)
    kb, sb, eb, mb = _classify(b)
    kc, sc, ec, mc = _classify(c)
    sp = sa ^ sb
    if "nan" in (ka, kb, kc):
        return BF16_NAN
    if "inf" in (ka, kb):
        if "zero" in (ka, kb):
            return BF16_NAN            # inf * 0
        if kc == "inf" and sc != sp:
            return BF16_NAN            # inf - inf
        return pack(sp, 0xFF, 0)
    if kc == "inf":
        return pack(sc, 0xFF, 0)
    product_zero = "zero" in (ka, kb)
    if product_zero and kc == "zero":
        return pack(sp & sc, 0, 0)     # -0 only when both are -0
    if product_zero:
        return pack(sc, ec, mc - 128)
    if kc == "zero":
        return _round_to_bf16(sp, ma * mb, ea + eb - 268)
    # a*b = ma*mb * 2**(ea+eb-268) and c = mc * 2**(ec-134), both exact.
    ep, e_c = ea + eb - 268, ec - 134
    base = min(ep, e_c)
    total = (-1 if sp else 1) * (ma * mb << (ep - base)) + (-1 if sc else 1) * (mc << (e_c - base))
    if total == 0:
        return pack(0, 0, 0)
    return _round_to_bf16(1 if total < 0 else 0, abs(total), base)
