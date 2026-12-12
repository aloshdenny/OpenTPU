# SPDX-License-Identifier: Apache-2.0
"""Module 01 Python tests: the number-format reference models in formats.py.

The floating-point tests do not trust any shortcut: they compute every
expected result with exact rational arithmetic (fractions.Fraction) and round
it by brute force, so a wrong rounding rule cannot pass by agreeing with itself.
"""
import math
import random
import struct
from fractions import Fraction

import pytest

import formats as F

rng = random.Random(2024)


# ---------------------------------------------------------------------------
# Part 1: integers
# ---------------------------------------------------------------------------

def test_to_twos_examples():
    assert F.to_twos(0, 8) == 0x00
    assert F.to_twos(1, 8) == 0x01
    assert F.to_twos(-1, 8) == 0xFF
    assert F.to_twos(127, 8) == 0x7F
    assert F.to_twos(-128, 8) == 0x80
    assert F.to_twos(-3, 4) == 0b1101


def test_to_twos_rejects_values_that_do_not_fit():
    for v in (128, -129, 1000):
        with pytest.raises(ValueError):
            F.to_twos(v, 8)


@pytest.mark.parametrize("bits", [4, 8, 16])
def test_twos_round_trip(bits):
    for v in range(-(1 << (bits - 1)), 1 << (bits - 1), max(1, (1 << bits) // 512)):
        assert F.from_twos(F.to_twos(v, bits), bits) == v


def test_saturate():
    assert F.saturate(300, 8) == 127
    assert F.saturate(-300, 8) == -128
    assert F.saturate(-5, 8) == -5


@pytest.mark.parametrize(
    "x, want",
    [(0.5, 0), (1.5, 2), (2.5, 2), (3.5, 4), (-0.5, 0), (-1.5, -2), (-2.5, -2),
     (2.4999, 2), (2.5001, 3), (-2.5001, -3), (Fraction(7, 2), 4), (10, 10)],
)
def test_round_half_even(x, want):
    assert F.round_half_even(x) == want


# ---------------------------------------------------------------------------
# Part 2: fixed point and INT8
# ---------------------------------------------------------------------------

def test_to_fixed():
    assert F.to_fixed(1.5, 8, 4) == 24
    assert F.to_fixed(-1.5, 8, 4) == -24
    assert F.to_fixed(0.03125, 8, 4) == 0, "0.5 of an LSB is a tie: round to even (0)"
    assert F.to_fixed(0.09375, 8, 4) == 2, "1.5 LSBs is a tie: round to even (2)"
    assert F.to_fixed(100, 8, 4) == 127, "too big: saturate"
    assert F.to_fixed(-100, 8, 4) == -128, "too small: saturate"


def test_from_fixed():
    assert F.from_fixed(24, 4) == 1.5
    assert F.from_fixed(-1, 4) == -0.0625


def test_quantize_int8():
    scale = 1 / 127
    assert F.quantize_int8(1.0, scale) == 127
    assert F.quantize_int8(-1.0, scale) == -127
    assert F.quantize_int8(0.0, scale) == 0
    assert F.quantize_int8(5.0, scale) == 127, "saturate high"
    assert F.quantize_int8(-5.0, scale) == -128, "saturate low"
    assert F.quantize_int8(0.25, 0.5) == 0, "half an LSB rounds to even"
    assert F.quantize_int8(0.75, 0.5) == 2, "1.5 LSBs rounds to even"


def test_quantize_error_is_at_most_half_a_step():
    scale = 0.05
    for _ in range(2000):
        x = rng.uniform(-6, 6)
        q = F.quantize_int8(x, scale)
        assert abs(F.dequantize_int8(q, scale) - x) <= scale / 2 + 1e-12


def test_int8_dot():
    for n in (1, 7, 64, 256):
        a = [rng.randint(-128, 127) for _ in range(n)]
        b = [rng.randint(-128, 127) for _ in range(n)]
        assert F.int8_dot(a, b) == sum(x * y for x, y in zip(a, b))
    assert F.int8_dot([-128] * 4, [-128] * 4) == 65536


@pytest.mark.parametrize("n", [1, 2, 8, 64, 256, 4096, 1000])
def test_acc_bits(n):
    hi, lo = 16384 * n, -16256 * n
    want = next(b for b in range(2, 64) if -(1 << (b - 1)) <= lo and hi <= (1 << (b - 1)) - 1)
    assert F.acc_bits(n) == want


# ---------------------------------------------------------------------------
# Part 3: BF16. The oracle.
# ---------------------------------------------------------------------------

def bf16_from_exact(x: Fraction, negative_zero=False) -> int:
    """Round an exact rational to BF16 under the module's rules, by brute force."""
    if x == 0:
        return 0x8000 if negative_zero else 0x0000
    sign = 0x8000 if x < 0 else 0
    a = abs(x)
    # Find e with 2**e <= a < 2**(e+1).
    e = a.numerator.bit_length() - a.denominator.bit_length()
    while Fraction(2) ** e > a:
        e -= 1
    while Fraction(2) ** (e + 1) <= a:
        e += 1
    lo = math.floor(a / Fraction(2) ** (e - 7))  # 8-bit significand, rounded down
    candidates = [lo, lo + 1]
    dist = [abs(a - c * Fraction(2) ** (e - 7)) for c in candidates]
    if dist[0] < dist[1] or (dist[0] == dist[1] and lo % 2 == 0):
        sig = lo
    else:
        sig = lo + 1
    if sig == 256:
        sig, e = 128, e + 1
    biased = e + 127
    if biased >= 255:
        return sign | 0x7F80
    if biased <= 0:
        return sign
    return sign | (biased << 7) | (sig - 128)


def exact(bits: int):
    """The value a BF16 input has under the rules: subnormals read as zero."""
    e = (bits >> 7) & 0xFF
    if e == 0:
        return Fraction(0)
    return Fraction((-1) ** (bits >> 15) * (128 + (bits & 0x7F))) * Fraction(2) ** (e - 134)


def is_nan(bits):
    return (bits & 0x7F80) == 0x7F80 and (bits & 0x7F)


def is_inf(bits):
    return (bits & 0x7FFF) == 0x7F80


def is_zero_or_sub(bits):
    return (bits & 0x7F80) == 0


def random_normal_bf16(lo_exp=1, hi_exp=254):
    return (rng.randint(0, 1) << 15) | (rng.randint(lo_exp, hi_exp) << 7) | rng.randint(0, 127)


def test_bf16_to_float_every_pattern():
    """BF16 is the top half of FP32, so every pattern can be checked against struct."""
    for bits in range(1 << 16):
        want = struct.unpack(">f", struct.pack(">I", bits << 16))[0]
        got = F.bf16_to_float(bits)
        if math.isnan(want):
            assert math.isnan(got), f"{bits:#06x} should be NaN"
        else:
            assert got == want and math.copysign(1, got) == math.copysign(1, want), (
                f"{bits:#06x}: expected {want}, got {got}"
            )


@pytest.mark.parametrize(
    "x, want",
    [(1.0, 0x3F80), (-2.0, 0xC000), (0.0, 0x0000), (-0.0, 0x8000),
     (math.inf, 0x7F80), (-math.inf, 0xFF80), (3.140625, 0x4049),
     (1 + 2 ** -8, 0x3F80), (1 + 3 * 2 ** -8, 0x3F82), (1 + 2 ** -8 + 2 ** -20, 0x3F81),
     (3.4e38, 0x7F80), (1e-39, 0x0000)],
)
def test_float_to_bf16_examples(x, want):
    assert F.float_to_bf16(x) == want, f"{x}: expected {want:#06x}, got {F.float_to_bf16(x):#06x}"


def test_float_to_bf16_nan():
    assert F.float_to_bf16(math.nan) == F.BF16_NAN


def test_float_to_bf16_random():
    for _ in range(20000):
        x = struct.unpack(">f", struct.pack(">I", rng.getrandbits(32)))[0]
        if math.isnan(x) or math.isinf(x) or x == 0:
            continue
        want = bf16_from_exact(Fraction(x), negative_zero=x < 0)
        got = F.float_to_bf16(x)
        assert got == want, f"{x!r}: expected {want:#06x}, got {got:#06x}"


def mul_oracle(a, b):
    if is_nan(a) or is_nan(b):
        return F.BF16_NAN
    neg = (a ^ b) >> 15
    if is_inf(a) or is_inf(b):
        if is_zero_or_sub(a) or is_zero_or_sub(b):
            return F.BF16_NAN
        return (neg << 15) | 0x7F80
    return bf16_from_exact(exact(a) * exact(b), negative_zero=bool(neg))


def add_oracle(a, b):
    if is_nan(a) or is_nan(b):
        return F.BF16_NAN
    if is_inf(a) and is_inf(b):
        return F.BF16_NAN if (a ^ b) >> 15 else a
    if is_inf(a):
        return a
    if is_inf(b):
        return b
    both_negative_zero = is_zero_or_sub(a) and is_zero_or_sub(b) and (a >> 15) and (b >> 15)
    return bf16_from_exact(exact(a) + exact(b), negative_zero=bool(both_negative_zero))


SPECIALS = [0x0000, 0x8000, 0x0001, 0x8040, 0x7F80, 0xFF80, 0x7FC0, 0x3F80, 0xBF80,
            0x0080, 0x8080, 0x7F7F, 0xFF7F, 0x3F81, 0x4000]


def check(op, oracle, a, b):
    want, got = oracle(a, b), op(a, b)
    if is_nan(want):
        assert got == F.BF16_NAN, f"{op.__name__}({a:#06x}, {b:#06x}): expected NaN 0x7fc0, got {got:#06x}"
    else:
        assert got == want, f"{op.__name__}({a:#06x}, {b:#06x}): expected {want:#06x}, got {got:#06x}"


def test_bf16_mul_specials():
    for a in SPECIALS:
        for b in SPECIALS:
            check(F.bf16_mul, mul_oracle, a, b)


def test_bf16_mul_random():
    for _ in range(20000):
        check(F.bf16_mul, mul_oracle, random_normal_bf16(), random_normal_bf16())


def test_bf16_mul_near_overflow_and_underflow():
    for _ in range(5000):
        check(F.bf16_mul, mul_oracle, random_normal_bf16(100, 254), random_normal_bf16(100, 254))
        check(F.bf16_mul, mul_oracle, random_normal_bf16(1, 70), random_normal_bf16(1, 70))


def test_bf16_add_specials():
    for a in SPECIALS:
        for b in SPECIALS:
            check(F.bf16_add, add_oracle, a, b)


def test_bf16_add_random():
    for _ in range(20000):
        check(F.bf16_add, add_oracle, random_normal_bf16(), random_normal_bf16())


def test_bf16_add_close_exponents_and_cancellation():
    for _ in range(20000):
        e = rng.randint(2, 252)
        a = random_normal_bf16(e, e + 2)
        b = random_normal_bf16(e - 1, e + 1) ^ (0x8000 if rng.random() < 0.7 else 0)
        check(F.bf16_add, add_oracle, a, b)
    check(F.bf16_add, add_oracle, 0x3F80, 0xBF80)  # 1 + (-1) = +0


# ---------------------------------------------------------------------------
# Part 4: FP8 E4M3
# ---------------------------------------------------------------------------

@pytest.mark.parametrize(
    "bits, want",
    [(0x00, 0.0), (0x38, 1.0), (0x40, 2.0), (0x7E, 448.0), (0xFE, -448.0),
     (0x08, 2.0 ** -6), (0x01, 2.0 ** -9), (0x07, 7 * 2.0 ** -9), (0x3C, 1.5)],
)
def test_e4m3_values(bits, want):
    assert F.e4m3_to_float(bits) == want


def test_e4m3_nan_and_negative_zero():
    assert math.isnan(F.e4m3_to_float(0x7F))
    assert math.isnan(F.e4m3_to_float(0xFF))
    z = F.e4m3_to_float(0x80)
    assert z == 0 and math.copysign(1, z) < 0


def test_e4m3_is_monotonic():
    values = [F.e4m3_to_float(b) for b in range(0x7F)]
    assert all(x < y for x, y in zip(values, values[1:])), "0x00..0x7E must increase strictly"
    assert len(values) - 1 == 126, "126 positive finite values"
