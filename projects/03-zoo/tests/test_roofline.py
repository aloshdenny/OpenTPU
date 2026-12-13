"""Tests for roofline.py. Run with `make check P=03` from the repository root."""

import math

import pytest

from chips import H100, HASWELL, TPU_V1, Chip
from roofline import (GPT2, GPT2_SMALL, Op, attainable, bound, decode_tokens_per_second,
                      fits_on_chip, gpt2_layer, intensity, layer_time, matmul_flops,
                      op_time, ridge_point, weight_bytes)

# A chip small enough to work out by hand: ridge point 10 op/B.
TOY = Chip(name="toy", peak={1: 100.0, 2: 50.0}, bandwidth=10.0, on_chip=1000, tdp=1, year=2000)
# A GPT-2 small enough to work out by hand: head dimension 4.
TINY = GPT2(d_model=8, n_head=2, d_ff=32, n_layer=3)


def approx(x):
    return pytest.approx(x, rel=1e-9)


# --- Part A: the roofline ----------------------------------------------------

def test_matmul_flops():
    assert matmul_flops(1, 1, 1) == 2
    assert matmul_flops(2, 3, 4) == 48
    assert matmul_flops(1024, 768, 3072) == 4_831_838_208


def test_intensity():
    assert intensity(100, 4) == approx(25)
    assert intensity(48, 96) == approx(0.5)


def test_ridge_point():
    assert ridge_point(TOY, 1) == approx(10)
    assert ridge_point(TOY, 2) == approx(5)
    assert ridge_point(TPU_V1, 1) == approx(92e12 / 34e9)
    assert ridge_point(H100, 2) == approx(989e12 / 3.35e12)


def test_attainable():
    assert attainable(TOY, 1, 2) == approx(20)       # on the slope
    assert attainable(TOY, 1, 10) == approx(100)     # at the ridge
    assert attainable(TOY, 1, 1000) == approx(100)   # on the flat roof
    assert attainable(TPU_V1, 1, 100) == approx(3.4e12)


def test_bound():
    assert bound(TOY, 1, 9.99) == "memory"
    assert bound(TOY, 1, 10) == "compute"
    assert bound(TOY, 2, 9.99) == "compute"
    assert bound(H100, 1, 2) == "memory"


# --- Part B: one GPT-2 layer -------------------------------------------------

def test_layer_names():
    assert [op.name for op in gpt2_layer(1, 4, 4, 1, TINY)] == \
        ["qkv", "scores", "mix", "out", "up", "down"]


def test_prefill_by_hand():
    qkv, scores, mix, out, up, down = gpt2_layer(1, 4, 4, 1, TINY)
    assert qkv == Op("qkv", 1536, 192, 128)
    assert scores == Op("scores", 256, 0, 96)
    assert mix == Op("mix", 256, 0, 96)
    assert out == Op("out", 512, 64, 64)
    assert up == Op("up", 2048, 256, 160)
    assert down == Op("down", 2048, 256, 160)


def test_decode_by_hand():
    qkv, scores, mix, out, up, down = gpt2_layer(2, 1, 5, 2, TINY)
    assert qkv == Op("qkv", 768, 384, 128)
    assert scores == Op("scores", 160, 128, 104)
    assert mix == Op("mix", 160, 128, 104)
    assert down == Op("down", 1024, 512, 160)


def test_gpt2_small_prefill():
    ops = gpt2_layer(1, 1024, 1024, 1)
    assert sum(op.flops for op in ops) == 17_716_740_096
    weights = [op for op in ops if op.name in ("qkv", "out", "up", "down")]
    assert sum(op.stored_bytes for op in weights) == 7_077_888


def test_op_time():
    fast = Op("fast", 1000, 50, 50)    # 10 s of compute, 10 s of memory
    slow = Op("slow", 100, 50, 50)     # 1 s of compute, 10 s of memory
    assert op_time(TOY, 1, fast) == approx(10)
    assert op_time(TOY, 1, fast, resident=True) == approx(10)
    assert op_time(TOY, 1, slow) == approx(10)
    assert op_time(TOY, 1, slow, resident=True) == approx(5)
    assert op_time(TOY, 2, fast, resident=True) == approx(20)


def test_layer_time():
    ops = [Op("a", 1000, 50, 50), Op("b", 100, 50, 50)]
    assert layer_time(TOY, 1, ops) == approx(20)
    assert layer_time(TOY, 1, ops, resident=True) == approx(15)
    assert layer_time(TOY, 1, []) == 0


# --- Part C: the whole model -------------------------------------------------

def test_weight_bytes():
    assert weight_bytes(1) == 84_934_656
    assert weight_bytes(2) == 2 * 84_934_656
    assert weight_bytes(1, TINY) == 2304


def test_fits_on_chip():
    assert not fits_on_chip(TPU_V1, weight_bytes(1))
    assert fits_on_chip(TOY, 1000)
    assert not fits_on_chip(TOY, 1001)


def test_decode_tokens_per_second():
    ops = gpt2_layer(4, 1, 9, 1, TINY)
    expected = 4 / (TINY.n_layer * layer_time(TOY, 1, ops))
    assert decode_tokens_per_second(TOY, 1, 4, 9, TINY) == approx(expected)
    assert decode_tokens_per_second(H100, 1, 1, 1024) == pytest.approx(32_128, rel=1e-3)


# --- What the numbers say -----------------------------------------------------

def test_decode_is_memory_bound_everywhere():
    for chip in (HASWELL, TPU_V1, H100):
        for op in gpt2_layer(1, 1, 1024, 1):
            moved = op.stored_bytes + op.activation_bytes
            assert bound(chip, 1, intensity(op.flops, moved)) == "memory"


def test_tpu_v1_needs_a_bigger_batch():
    # Even with every activation on chip, 1024 tokens per weight byte read is
    # not enough to reach the TPU's ridge point. Twice as many is.
    w = gpt2_layer(1, 1024, 1024, 1)[0]
    assert bound(TPU_V1, 1, intensity(w.flops, w.stored_bytes)) == "memory"
    w = gpt2_layer(2, 1024, 1024, 1)[0]
    assert bound(TPU_V1, 1, intensity(w.flops, w.stored_bytes)) == "compute"


def test_the_cpu_beats_tpu_v1_at_decode():
    cpu = decode_tokens_per_second(HASWELL, 1, 1, 1024)
    tpu = decode_tokens_per_second(TPU_V1, 1, 1, 1024)
    assert cpu > tpu
    assert math.isclose(cpu / tpu, 51 / 34, rel_tol=0.01)
