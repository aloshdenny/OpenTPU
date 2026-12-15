#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Makes data/gpt2_block0.npz and data/mini_block.npz. You do not need to run
this: both files are in the repository. It needs numpy, safetensors and
tiktoken, and downloads GPT-2 small (548 MB) once.

    python3 data/make_data.py            # both blocks
    python3 data/make_data.py --check    # also: how much of GPT-2's output changes

How a float block becomes an INT8 one:
  - Every tensor between two units is INT8 with one scale, chosen from the
    largest value it takes on three calibration texts (not the test text).
  - LayerNorm's weight and bias fold into the matmul after it, so NORM only
    has to compute (x - mean) / std, at 16 steps per unit (k = 4).
  - Weights are INT8 with one scale per tile of N output columns, so every
    POP has its own scale and shift.
  - Biases go into the constant tile's weights, exactly (gpt2.py).
  - Softmax logits are in 1/16 units, so EXP is a fixed table.
  - GELU is a table of 256 INT8 values, loaded into the vector unit.
"""
import argparse
import math
import sys
import urllib.request
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "tests"))
import golden as g  # noqa: E402
import gpt2  # noqa: E402

CACHE = Path.home() / ".cache" / "opentpu-gpt2"
URL = "https://huggingface.co/openai-community/gpt2/resolve/main/model.safetensors"
T = 32
CAL = [
    "The quick brown fox jumps over the lazy dog while the farmer watches from the porch and "
    "drinks his morning coffee slowly, thinking about the long day of work ahead and the rain "
    "that might come.",
    "In 1969, astronauts landed on the Moon for the first time, and millions of people around "
    "the world watched it on television, holding their breath as the small lander touched the "
    "grey dust.",
    "def fibonacci(n):\n    if n < 2:\n        return n\n    return fibonacci(n - 1) + "
    "fibonacci(n - 2)\n\nprint(fibonacci(10))\n",
]
TEST = ("Once upon a time, in a small village by the sea, there lived an old fisherman who told "
        "stories to the children every evening, about storms, whales and the lights that danced "
        "over the water at night.")


# --- float GPT-2 --------------------------------------------------------------

def ln(x, w, b):
    mu = x.mean(-1, keepdims=True)
    var = ((x - mu) ** 2).mean(-1, keepdims=True)
    return (x - mu) / np.sqrt(var + 1e-5) * w + b


def gelu_new(x):
    return 0.5 * x * (1 + np.tanh(math.sqrt(2 / math.pi) * (x + 0.044715 * x ** 3)))


def block_f(P, x, H, trace=None):
    """One block in float. P: its weights. trace gets every intermediate."""
    t, dm = x.shape
    dh = dm // H
    h = ln(x, P["ln1_w"], P["ln1_b"])
    qkv = h @ P["wqkv"] + P["bqkv"]
    q, k, v = np.split(qkv, 3, -1)
    o = np.zeros_like(q)
    mask = np.triu(np.ones((t, t), bool), 1)
    for i in range(H):
        s = slice(i * dh, (i + 1) * dh)
        a = q[:, s] @ k[:, s].T / math.sqrt(dh)
        a[mask] = -1e9
        a = np.exp(a - a.max(-1, keepdims=True))
        o[:, s] = (a / a.sum(-1, keepdims=True)) @ v[:, s]
    a = o @ P["wproj"] + P["bproj"]
    x2 = x + a
    f = ln(x2, P["ln2_w"], P["ln2_b"]) @ P["wfc"] + P["bfc"]
    m = gelu_new(f) @ P["wfc2"] + P["bfc2"]
    y = x2 + m
    if trace is not None:
        trace.update(x=x, qkv=qkv, o=o, a=a, x2=x2, f=f, gelu=gelu_new(f), m=m, y=y)
    return y


def gpt2_weights():
    from safetensors.numpy import load_file
    path = CACHE / "model.safetensors"
    if not path.exists():
        CACHE.mkdir(parents=True, exist_ok=True)
        print(f"downloading GPT-2 small to {path}")
        urllib.request.urlretrieve(URL, path)
    return {k: v.astype(np.float64) for k, v in load_file(str(path)).items()}


def block_params(Wt, layer):
    p = lambda k: Wt[f"h.{layer}.{k}"]
    return dict(ln1_w=p("ln_1.weight"), ln1_b=p("ln_1.bias"), wqkv=p("attn.c_attn.weight"),
                bqkv=p("attn.c_attn.bias"), wproj=p("attn.c_proj.weight"), bproj=p("attn.c_proj.bias"),
                ln2_w=p("ln_2.weight"), ln2_b=p("ln_2.bias"), wfc=p("mlp.c_fc.weight"),
                bfc=p("mlp.c_fc.bias"), wfc2=p("mlp.c_proj.weight"), bfc2=p("mlp.c_proj.bias"))


# --- quantising ---------------------------------------------------------------

def mult(m, bits=16):
    """(scale, shift): scale / 2^shift ~= m, scale < 2^bits, shift < 32."""
    for sh in range(31, -1, -1):
        sc = round(m * 2 ** sh)
        if sc < 1 << bits:
            return max(sc, 1), sh
    raise ValueError(f"no scale for {m}")


def scale_of(a):
    return max(float(np.abs(a).max()), 1e-9) / 127


def quant_linear(w, b, s_in, s_out, n):
    """w (K, C) float, b (C,). Input at scale s_in, output at s_out (scalar or
    per column). Returns INT8 weights with the bias tile, scales, shifts."""
    K, C = w.shape
    wq = np.zeros(((K // n + 1) * n, C), np.int64)
    sw = np.zeros(C // n)
    for c in range(C // n):
        t = w[:, c * n:(c + 1) * n]
        sw[c] = max(np.abs(t).max(), 1e-12) / 127
        wq[:K, c * n:(c + 1) * n] = np.round(t / sw[c])
    # The bias, as weights on the constant tile: 127 * (w_0 + .. + w_{n-2}) + w_{n-1}.
    bias = np.round(b / (s_in * np.repeat(sw, n))).astype(np.int64)
    r = (bias + 63) % 127 - 63
    s = (bias - r) // 127
    mag, sign = np.abs(s), np.sign(s)
    q, rem = mag // (n - 1), mag % (n - 1)
    for i in range(n - 1):
        wq[K + i] = sign * (q + (i < rem))
    wq[K + n - 1] = r
    assert np.abs(wq).max() <= 127, f"a bias is too large for the constant tile: {np.abs(bias).max()}"
    s_out = np.broadcast_to(np.asarray(s_out, float), (C,))
    sc, sh = zip(*[mult(s_in * sw[c] / s_out[c * n]) for c in range(C // n)])
    return wq.astype(np.int8), np.array(sc), np.array(sh)


def add_params(s_a, s_b, s_out):
    al, sa = mult(s_a / s_out)
    be, sb = mult(s_b / s_out)
    sh = min(sa, sb)
    return np.array([al >> (sa - sh), be >> (sb - sh), sh])


def quantise(P, H, n, cal_traces, x, ln_k=4):
    """A float block P -> the arrays gpt2.load() returns."""
    cal = {k: np.concatenate([t[k] for t in cal_traces]) for k in cal_traces[0]}
    dm = P["wqkv"].shape[0]
    F = P["wfc"].shape[1]
    dh = dm // H
    s = {k: scale_of(cal[k]) for k in ("x", "o", "a", "x2", "f", "gelu", "m", "y")}
    sq, sk, sv = (scale_of(cal["qkv"][:, i * dm:(i + 1) * dm]) for i in range(3))
    s_ln = 1 / 2 ** ln_k
    d = dict(T=T if x is None else len(x), d=dm, H=H, F=F, N=n, ln_k=ln_k)
    d["x"] = np.clip(np.round(x / s["x"]), -128, 127).astype(np.int8)
    d["wqkv"], d["qkv_scale"], d["qkv_shift"] = quant_linear(
        P["ln1_w"][:, None] * P["wqkv"], P["bqkv"] + P["ln1_b"] @ P["wqkv"], s_ln,
        np.repeat([sq, sk, sv], dm), n)
    ls = mult(sq * sk / math.sqrt(dh) * 16)
    d["logit_scale"], d["logit_shift"] = np.full(H, ls[0]), np.full(H, ls[1])
    os_ = mult(sv / 127 / s["o"])
    d["o_scale"], d["o_shift"] = np.full(H, os_[0]), np.full(H, os_[1])
    d["wproj"], d["proj_scale"], d["proj_shift"] = quant_linear(P["wproj"], P["bproj"], s["o"], s["a"], n)
    d["add1"] = add_params(s["x"], s["a"], s["x2"])
    d["wfc"], d["fc_scale"], d["fc_shift"] = quant_linear(
        P["ln2_w"][:, None] * P["wfc"], P["bfc"] + P["ln2_b"] @ P["wfc"], s_ln, s["f"], n)
    q = np.arange(256)
    q = np.where(q >= 128, q - 256, q)   # table entry u holds GELU of the INT8 value whose bits are u
    d["table"] = np.clip(np.round(gelu_new(q * s["f"]) / s["gelu"]), -128, 127).astype(np.int8)
    d["wfc2"], d["fc2_scale"], d["fc2_shift"] = quant_linear(P["wfc2"], P["bfc2"], s["gelu"], s["m"], n)
    d["add2"] = add_params(s["x2"], s["m"], s["y"])
    d["x_scale"], d["y_scale"] = s["x"], s["y"]
    return d


def cos(a, b):
    return float((a * b).sum() / np.linalg.norm(a) / np.linalg.norm(b))


def make_gpt2(check):
    import tiktoken
    enc = tiktoken.get_encoding("gpt2")
    Wt = gpt2_weights()

    def embed(text):
        tok = enc.encode(text)[:T]
        assert len(tok) == T
        return tok, Wt["wte.weight"][tok] + Wt["wpe.weight"][:T]

    P = block_params(Wt, 0)
    traces = []
    for text in CAL:
        tr = {}
        block_f(P, embed(text)[1], 12, tr)
        traces.append(tr)
    tok, x = embed(TEST)
    d = quantise(P, 12, 8, traces, x)
    yf = block_f(P, x, 12)
    yq = gpt2.reference(d)["y"] * d["y_scale"]
    xq = d["x"] * d["x_scale"]
    d["tokens"] = np.array(tok)
    d["y_float"] = yf.astype(np.float32)
    print(f"block 0: cos(y) {cos(yq, yf):.4f}, cos(y - x) {cos(yq - xq, yf - x):.4f}")
    if check:
        def rest(h):
            for layer in range(1, 12):
                h = block_f(block_params(Wt, layer), h, 12)
            h = ln(h, Wt["ln_f.weight"], Wt["ln_f.bias"])
            z = h @ Wt["wte.weight"].T
            z = z - z.max(-1, keepdims=True)
            return z - np.log(np.exp(z).sum(-1, keepdims=True))
        zf, zq = rest(yf), rest(yq)
        nxt = np.array(tok[1:])
        nll = lambda z: float(-z[np.arange(T - 1), nxt].mean())
        print(f"GPT-2 with block 0 in INT8: the same next token at {(zf.argmax(-1) == zq.argmax(-1)).sum()} "
              f"of {T} positions; loss {nll(zq[:-1]):.3f} (float: {nll(zf[:-1]):.3f})")
    np.savez_compressed(HERE / "gpt2_block0.npz", **d)


def make_mini():
    """A random block of the same shape, small enough for any simulator."""
    rng = np.random.default_rng(12)
    dm, H, F, n, t = 32, 2, 128, 4, 8
    r = lambda *s, sd=1.0: rng.normal(0, sd, s)
    P = dict(ln1_w=1 + r(dm, sd=0.1), ln1_b=r(dm, sd=0.1), wqkv=r(dm, 3 * dm, sd=dm ** -0.5),
             bqkv=r(3 * dm, sd=0.1), wproj=r(dm, dm, sd=dm ** -0.5), bproj=r(dm, sd=0.1),
             ln2_w=1 + r(dm, sd=0.1), ln2_b=r(dm, sd=0.1), wfc=r(dm, F, sd=dm ** -0.5),
             bfc=r(F, sd=0.1), wfc2=r(F, dm, sd=F ** -0.5), bfc2=r(dm, sd=0.1))
    traces = []
    for _ in range(4):
        tr = {}
        block_f(P, r(t, dm), H, tr)
        traces.append(tr)
    x = r(t, dm)
    d = quantise(P, H, n, traces, x)
    d["T"] = t
    yf = block_f(P, x, H)
    yq = gpt2.reference(d)["y"] * d["y_scale"]
    d["y_float"] = yf.astype(np.float32)
    print(f"mini block: cos(y) {cos(yq, yf):.4f}")
    np.savez_compressed(HERE / "mini_block.npz", **d)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--check", action="store_true")
    ap.add_argument("--mini-only", action="store_true")
    args = ap.parse_args()
    make_mini()
    if not args.mini_only:
        make_gpt2(args.check)
