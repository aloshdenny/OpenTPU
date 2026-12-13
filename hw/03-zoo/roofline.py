"""The roofline model, and GPT-2 small placed on it.

Conventions used throughout:
  - One multiply-accumulate is two operations ("ops"), the way chip makers
    count peak rates. (The TPU paper's roofline counts one op per MAC, so its
    ridge points are half of the ones computed here.)
  - Every tensor moves between memory and the chip exactly once. Real kernels
    do worse; this is the best case, which is what a roofline shows.
  - "Stored" bytes are the ones that must come from off-chip memory on every
    pass: the weights, and in decode the KV cache. "Activation" bytes are the
    inputs and outputs of each op, which a chip with a big enough on-chip
    buffer can keep on chip.
"""

from dataclasses import dataclass


@dataclass(frozen=True)
class Op:
    name: str
    flops: int             # operations (2 per multiply-accumulate)
    stored_bytes: int      # weights and KV cache, read from off-chip memory
    activation_bytes: int  # inputs read plus outputs written


@dataclass(frozen=True)
class GPT2:
    d_model: int = 768
    n_head: int = 12
    d_ff: int = 3072
    n_layer: int = 12


GPT2_SMALL = GPT2()


# --- Part A: the roofline ----------------------------------------------------

def matmul_flops(m: int, k: int, n: int) -> int:
    """Operations to multiply an m x k matrix by a k x n matrix."""
    return 2 * m * k * n


def intensity(flops: float, nbytes: float) -> float:
    """Arithmetic intensity: operations per byte moved."""
    return flops / nbytes


def ridge_point(chip, dtype_bytes: int) -> float:
    """The intensity at which the chip stops being memory-bound."""
    return chip.peak[dtype_bytes] / chip.bandwidth


def attainable(chip, dtype_bytes: int, ai: float) -> float:
    """The best operations per second the chip can reach at intensity ai."""
    return min(chip.peak[dtype_bytes], chip.bandwidth * ai)


def bound(chip, dtype_bytes: int, ai: float) -> str:
    """'memory' below the ridge point, 'compute' at or above it."""
    return "memory" if ai < ridge_point(chip, dtype_bytes) else "compute"


# --- Part B: one GPT-2 layer -------------------------------------------------

def gpt2_layer(batch: int, new_tokens: int, context: int, dtype_bytes: int,
               cfg: GPT2 = GPT2_SMALL) -> list:
    """The six matrix multiplies of one transformer layer.

    batch       sequences processed together
    new_tokens  tokens per sequence computed in this pass: the whole prompt
                in prefill, 1 in decode
    context     tokens each new token attends to, itself included: equal to
                new_tokens in prefill, the cache length plus 1 in decode.
                K and V for the context - new_tokens older tokens come from
                the KV cache (stored bytes); the new tokens' K and V were
                just computed (activation bytes).

    Returns Ops named, in order: qkv, scores, mix, out, up, down.
    Layer norms, softmax, GELU and biases are left out: they are a few
    percent of the work.
    """
    s = dtype_bytes
    d, h, f = cfg.d_model, cfg.n_head, cfg.d_ff
    dh = d // h
    m = batch * new_tokens

    def dense(name, k, n):
        return Op(name, matmul_flops(m, k, n), k * n * s, (m * k + m * n) * s)

    q = batch * h * new_tokens * dh * s          # queries, or the mix output
    cached = batch * h * (context - new_tokens) * dh * s  # K (or V) from the cache
    fresh = batch * h * new_tokens * dh * s      # K (or V) made in this pass
    p = batch * h * new_tokens * context * s     # attention probabilities
    attn_flops = batch * h * matmul_flops(new_tokens, dh, context)
    return [
        dense("qkv", d, 3 * d),
        Op("scores", attn_flops, cached, q + fresh + p),
        Op("mix", attn_flops, cached, p + fresh + q),
        dense("out", d, d),
        dense("up", d, f),
        dense("down", f, d),
    ]


def op_time(chip, dtype_bytes: int, op: Op, resident: bool = False) -> float:
    """Seconds for one op on the roofline: the slower of compute and memory.

    With resident=True, activations stay on chip and only stored bytes move.
    """
    nbytes = op.stored_bytes + (0 if resident else op.activation_bytes)
    return max(op.flops / chip.peak[dtype_bytes], nbytes / chip.bandwidth)


def layer_time(chip, dtype_bytes: int, ops: list, resident: bool = False) -> float:
    """Seconds for a list of ops run one after another."""
    return sum(op_time(chip, dtype_bytes, op, resident) for op in ops)


# --- Part C: the whole model -------------------------------------------------

def weight_bytes(dtype_bytes: int, cfg: GPT2 = GPT2_SMALL) -> int:
    """Bytes of weights in all the layers' matrix multiplies."""
    d, f = cfg.d_model, cfg.d_ff
    return cfg.n_layer * (4 * d * d + 2 * d * f) * dtype_bytes


def fits_on_chip(chip, nbytes: int) -> bool:
    return nbytes <= chip.on_chip


def decode_tokens_per_second(chip, dtype_bytes: int, batch: int, context: int,
                             cfg: GPT2 = GPT2_SMALL) -> float:
    """Tokens per second, across the batch, while generating.

    One decode step makes one new token for each of the batch's sequences and
    runs every layer once (new_tokens=1, with `context` tokens attended to).
    """
    ops = gpt2_layer(batch, 1, context, dtype_bytes, cfg)
    step = cfg.n_layer * layer_time(chip, dtype_bytes, ops)
    return batch / step
