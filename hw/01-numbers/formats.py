# SPDX-License-Identifier: Apache-2.0
"""Module 01: number formats, written as exact Python reference ("golden") models.

These functions are the ground truth that every later piece of hardware is
tested against. They work on bit patterns held in Python ints, exactly as the
hardware will, so a mistake here shows up as a mismatch later.

Rules for the floating-point functions (the same rules the module 08 FMA uses):
  * Rounding is round-to-nearest, ties-to-even (RNE), done once, at the end.
  * Subnormal inputs are treated as zero, keeping their sign ("flush to zero").
  * A result whose exponent is too small after rounding becomes a signed zero.
  * A result whose exponent is too large becomes infinity.
  * Any NaN input, inf - inf and inf * 0 give the canonical NaN, 0x7FC0.
"""
from fractions import Fraction
import math

BF16_NAN = 0x7FC0
BF16_INF = 0x7F80


# ---------------------------------------------------------------------------
# Part 1: integers and two's complement
# ---------------------------------------------------------------------------

def to_twos(value: int, bits: int) -> int:
    """The `bits`-bit two's-complement pattern of `value`, as an unsigned int.

    to_twos(-1, 8) == 0xFF. Raises ValueError if `value` does not fit.
    """
    lo, hi = -(1 << (bits - 1)), (1 << (bits - 1)) - 1
    if not lo <= value <= hi:
        raise ValueError(f"{value} does not fit in {bits} signed bits")
    return value & ((1 << bits) - 1)


def from_twos(pattern: int, bits: int) -> int:
    """The signed value of a `bits`-bit two's-complement pattern.

    from_twos(0xFF, 8) == -1.
    """
    pattern &= (1 << bits) - 1
    return pattern - (1 << bits) if pattern >> (bits - 1) else pattern


def saturate(value: int, bits: int) -> int:
    """Clamp `value` into the range of a `bits`-bit signed integer."""
    lo, hi = -(1 << (bits - 1)), (1 << (bits - 1)) - 1
    return max(lo, min(hi, value))


def round_half_even(x) -> int:
    """Round a float or Fraction to the nearest int; exact halves go to the even one.

    round_half_even(2.5) == 2, round_half_even(3.5) == 4, round_half_even(-0.5) == 0.
    """
    x = Fraction(x)
    floor = math.floor(x)
    diff = x - floor
    if diff > Fraction(1, 2) or (diff == Fraction(1, 2) and floor % 2 == 1):
        return floor + 1
    return floor


# ---------------------------------------------------------------------------
# Part 2: fixed point and INT8 quantisation
# ---------------------------------------------------------------------------

def to_fixed(x, total_bits: int, frac_bits: int) -> int:
    """`x` as a signed fixed-point number with `frac_bits` fractional bits.

    Returns the raw integer (the value times 2**frac_bits), rounded half to even
    and saturated to `total_bits` signed bits. to_fixed(1.5, 8, 4) == 24.
    """
    return saturate(round_half_even(Fraction(x) * (1 << frac_bits)), total_bits)


def from_fixed(raw: int, frac_bits: int) -> float:
    """The real value of a raw fixed-point integer."""
    return raw / (1 << frac_bits)


def quantize_int8(x, scale) -> int:
    """Symmetric INT8 quantisation: round(x / scale), half to even, saturated to [-128, 127]."""
    return saturate(round_half_even(Fraction(x) / Fraction(scale)), 8)


def dequantize_int8(q: int, scale) -> float:
    """The real value an INT8 code stands for."""
    return float(q * Fraction(scale))


def int8_dot(a, b) -> int:
    """The exact dot product of two equal-length lists of INT8 values."""
    if len(a) != len(b):
        raise ValueError("vectors differ in length")
    return sum(x * y for x, y in zip(a, b))


def acc_bits(n: int) -> int:
    """The fewest signed bits that hold any dot product of `n` INT8 pairs.

    The largest product is (-128) * (-128) = 16384 and the most negative is
    -128 * 127 = -16256, so the sum lies in [-16256 n, 16384 n].
    """
    hi, lo = 16384 * n, -16256 * n
    bits = 1
    while not (-(1 << (bits - 1)) <= lo and hi <= (1 << (bits - 1)) - 1):
        bits += 1
    return bits


# ---------------------------------------------------------------------------
# Part 3: BF16
# ---------------------------------------------------------------------------

def fields(bits: int):
    """Split a 16-bit BF16 pattern into (sign, exponent, mantissa): 1, 8 and 7 bits."""
    return (bits >> 15) & 1, (bits >> 7) & 0xFF, bits & 0x7F


def pack(sign: int, exponent: int, mantissa: int) -> int:
    """Join (sign, exponent, mantissa) into a 16-bit BF16 pattern."""
    return (sign << 15) | (exponent << 7) | mantissa


def bf16_to_float(bits: int) -> float:
    """The exact value of a BF16 pattern (subnormals included, as IEEE defines them)."""
    s, e, m = fields(bits)
    sign = -1.0 if s else 1.0
    if e == 0xFF:
        return sign * math.inf if m == 0 else math.nan
    if e == 0:
        return sign * m * 2.0 ** (-126 - 7)
    return sign * (128 + m) * 2.0 ** (e - 127 - 7)


def _round_to_bf16(sign: int, significand: int, exponent: int) -> int:
    """Round sign * significand * 2**exponent (significand > 0, an exact int) to BF16.

    Shared by float_to_bf16, bf16_mul and bf16_add. Once the significand is
    rounded to 8 bits (128 <= kept < 256), the value is kept * 2**exponent and
    the biased BF16 exponent is exponent + 7 + 127. Biased exponents of 255 or
    more become infinity; 0 or less become a signed zero.
    """
    # Keep the top 8 bits of the significand and round away the rest, RNE.
    shift = significand.bit_length() - 8
    if shift > 0:
        kept = significand >> shift
        rest = significand & ((1 << shift) - 1)
        half = 1 << (shift - 1)
        if rest > half or (rest == half and kept & 1):
            kept += 1
    else:
        kept = significand << -shift
    exponent += shift
    if kept == 256:  # rounding carried out: 1.1111111 + ulp = 10.0000000
        kept, exponent = 128, exponent + 1
    # Now the value is kept * 2**exponent with 128 <= kept < 256, so the
    # biased BF16 exponent is exponent + 7 + 127.
    biased = exponent + 7 + 127
    if biased >= 0xFF:
        return pack(sign, 0xFF, 0)
    if biased <= 0:
        return pack(sign, 0, 0)
    return pack(sign, biased, kept - 128)


def float_to_bf16(x: float) -> int:
    """Round a Python float to the nearest BF16 pattern, ties to even."""
    if math.isnan(x):
        return BF16_NAN
    sign = 1 if math.copysign(1.0, x) < 0 else 0
    if math.isinf(x):
        return pack(sign, 0xFF, 0)
    if x == 0:
        return pack(sign, 0, 0)
    f = Fraction(abs(x))
    # f = numerator / denominator, and the denominator is a power of two.
    return _round_to_bf16(sign, f.numerator, -(f.denominator.bit_length() - 1))


def _classify(bits: int):
    s, e, m = fields(bits)
    if e == 0xFF:
        return ("nan" if m else "inf"), s, 0, 0
    if e == 0:
        return "zero", s, 0, 0
    return "normal", s, e, 128 + m


def bf16_mul(a: int, b: int) -> int:
    """a * b in BF16, using integer operations on the fields."""
    ka, sa, ea, ma = _classify(a)
    kb, sb, eb, mb = _classify(b)
    s = sa ^ sb
    if "nan" in (ka, kb):
        return BF16_NAN
    if "inf" in (ka, kb):
        return BF16_NAN if "zero" in (ka, kb) else pack(s, 0xFF, 0)
    if "zero" in (ka, kb):
        return pack(s, 0, 0)
    # a = ma * 2**(ea - 134) and b = mb * 2**(eb - 134), so the product is exact:
    return _round_to_bf16(s, ma * mb, (ea - 134) + (eb - 134))


def bf16_add(a: int, b: int) -> int:
    """a + b in BF16, using integer operations on the fields."""
    ka, sa, ea, ma = _classify(a)
    kb, sb, eb, mb = _classify(b)
    if "nan" in (ka, kb):
        return BF16_NAN
    if ka == "inf" and kb == "inf":
        return BF16_NAN if sa != sb else a
    if ka == "inf":
        return a
    if kb == "inf":
        return b
    if ka == "zero" and kb == "zero":
        return pack(sa & sb, 0, 0)
    if ka == "zero":
        return pack(sb, eb, mb - 128)
    if kb == "zero":
        return pack(sa, ea, ma - 128)
    # Align both to the smaller exponent. Python ints never overflow, so the
    # sum is exact; hardware keeps only guard, round and sticky bits instead.
    base = min(ea, eb)
    va = (ma << (ea - base)) * (-1 if sa else 1)
    vb = (mb << (eb - base)) * (-1 if sb else 1)
    total = va + vb
    if total == 0:
        return pack(0, 0, 0)  # x + (-x) is +0 when rounding to nearest
    return _round_to_bf16(1 if total < 0 else 0, abs(total), base - 134)


# ---------------------------------------------------------------------------
# Part 4: FP8 (OCP E4M3)
# ---------------------------------------------------------------------------

def e4m3_to_float(bits: int) -> float:
    """The value of an OCP FP8 E4M3 pattern: 1 sign, 4 exponent (bias 7), 3 mantissa bits.

    E4M3 has no infinities. S.1111.111 is NaN, so the largest value is 448.
    Exponent 0 encodes subnormals: m/8 * 2**-6.
    """
    s, e, m = (bits >> 7) & 1, (bits >> 3) & 0xF, bits & 0x7
    sign = -1.0 if s else 1.0
    if e == 0xF and m == 0x7:
        return math.nan
    if e == 0:
        return sign * (m / 8) * 2.0 ** -6
    return sign * (1 + m / 8) * 2.0 ** (e - 7)
