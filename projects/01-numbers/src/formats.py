# SPDX-License-Identifier: Apache-2.0
"""Module 01: number formats, written as exact Python reference ("golden") models.

Fill in every function marked TODO. `make check P=01` runs the tests.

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
    # TODO
    raise NotImplementedError("to_twos")


def from_twos(pattern: int, bits: int) -> int:
    """The signed value of a `bits`-bit two's-complement pattern.

    from_twos(0xFF, 8) == -1.
    """
    # TODO
    raise NotImplementedError("from_twos")


def saturate(value: int, bits: int) -> int:
    """Clamp `value` into the range of a `bits`-bit signed integer."""
    # TODO
    raise NotImplementedError("saturate")


def round_half_even(x) -> int:
    """Round a float or Fraction to the nearest int; exact halves go to the even one.

    round_half_even(2.5) == 2, round_half_even(3.5) == 4, round_half_even(-0.5) == 0.
    """
    # TODO
    raise NotImplementedError("round_half_even")


# ---------------------------------------------------------------------------
# Part 2: fixed point and INT8 quantisation
# ---------------------------------------------------------------------------

def to_fixed(x, total_bits: int, frac_bits: int) -> int:
    """`x` as a signed fixed-point number with `frac_bits` fractional bits.

    Returns the raw integer (the value times 2**frac_bits), rounded half to even
    and saturated to `total_bits` signed bits. to_fixed(1.5, 8, 4) == 24.
    """
    # TODO
    raise NotImplementedError("to_fixed")


def from_fixed(raw: int, frac_bits: int) -> float:
    """The real value of a raw fixed-point integer."""
    # TODO
    raise NotImplementedError("from_fixed")


def quantize_int8(x, scale) -> int:
    """Symmetric INT8 quantisation: round(x / scale), half to even, saturated to [-128, 127]."""
    # TODO
    raise NotImplementedError("quantize_int8")


def dequantize_int8(q: int, scale) -> float:
    """The real value an INT8 code stands for."""
    # TODO
    raise NotImplementedError("dequantize_int8")


def int8_dot(a, b) -> int:
    """The exact dot product of two equal-length lists of INT8 values."""
    # TODO
    raise NotImplementedError("int8_dot")


def acc_bits(n: int) -> int:
    """The fewest signed bits that hold any dot product of `n` INT8 pairs.

    The largest product is (-128) * (-128) = 16384 and the most negative is
    -128 * 127 = -16256, so the sum lies in [-16256 n, 16384 n].
    """
    # TODO
    raise NotImplementedError("acc_bits")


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
    # TODO
    raise NotImplementedError("bf16_to_float")


def _round_to_bf16(sign: int, significand: int, exponent: int) -> int:
    """Round sign * significand * 2**exponent (significand > 0, an exact int) to BF16.

    Shared by float_to_bf16, bf16_mul and bf16_add. Once the significand is
    rounded to 8 bits (128 <= kept < 256), the value is kept * 2**exponent and
    the biased BF16 exponent is exponent + 7 + 127. Biased exponents of 255 or
    more become infinity; 0 or less become a signed zero.
    """
    # TODO: keep the top 8 bits of `significand`, round the rest RNE, fix the carry-out (256 -> 128 and exponent + 1), then bias the exponent and handle overflow and underflow
    raise NotImplementedError("_round_to_bf16")


def float_to_bf16(x: float) -> int:
    """Round a Python float to the nearest BF16 pattern, ties to even."""
    # TODO: handle NaN, inf and zero first. Fraction(abs(x)) gives an exact numerator / power-of-two denominator: pass them to _round_to_bf16
    raise NotImplementedError("float_to_bf16")


def _classify(bits: int):
    s, e, m = fields(bits)
    if e == 0xFF:
        return ("nan" if m else "inf"), s, 0, 0
    if e == 0:
        return "zero", s, 0, 0
    return "normal", s, e, 128 + m


def bf16_mul(a: int, b: int) -> int:
    """a * b in BF16, using integer operations on the fields."""
    # TODO: use _classify on both inputs, deal with NaN, inf and zero, then multiply the two 8-bit significands and round once with _round_to_bf16
    raise NotImplementedError("bf16_mul")


def bf16_add(a: int, b: int) -> int:
    """a + b in BF16, using integer operations on the fields."""
    # TODO: deal with NaN, inf and zero, then align both significands to the smaller exponent, add them as signed ints, and round once
    raise NotImplementedError("bf16_add")


# ---------------------------------------------------------------------------
# Part 4: FP8 (OCP E4M3)
# ---------------------------------------------------------------------------

def e4m3_to_float(bits: int) -> float:
    """The value of an OCP FP8 E4M3 pattern: 1 sign, 4 exponent (bias 7), 3 mantissa bits.

    E4M3 has no infinities. S.1111.111 is NaN, so the largest value is 448.
    Exponent 0 encodes subnormals: m/8 * 2**-6.
    """
    # TODO
    raise NotImplementedError("e4m3_to_float")
