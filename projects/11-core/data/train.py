#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Train module 11's MLP on MNIST and quantise it to INT8. NumPy only.

    python3 train.py        # downloads MNIST (about 11 MB), writes mnist_mlp.npz

You do not need to run this: mnist_mlp.npz is in the repository. It holds:

  w1 (784, 32) and w2 (32, 10)   INT8 weights, no biases
  scale1, shift1                 the POP after layer 1 (then ReLU)
  scale2, shift2                 the POP after layer 2 (the logits)
  x (64, 784), y (64,)           the first 64 test images as INT8 (pixel / 2)
                                 and their labels

An image's INT8 input is its pixels divided by 2 (0..127), so x stands for
x / 127. Each layer's weights are scaled so the largest is 127, and each
layer's requantisation is set so that the largest hidden value seen on the
training set maps to 127.
"""
import gzip
import urllib.request
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
URL = "https://storage.googleapis.com/cvdf-datasets/mnist/"
FILES = {"xtr": "train-images-idx3-ubyte.gz", "ytr": "train-labels-idx1-ubyte.gz",
         "xte": "t10k-images-idx3-ubyte.gz", "yte": "t10k-labels-idx1-ubyte.gz"}


def fetch(name):
    cache = Path.home() / ".cache" / "opentpu-mnist"
    cache.mkdir(parents=True, exist_ok=True)
    path = cache / name
    if not path.exists():
        urllib.request.urlretrieve(URL + name, path)
    data = gzip.decompress(path.read_bytes())
    offset = 16 if "images" in name else 8
    arr = np.frombuffer(data, dtype=np.uint8, offset=offset)
    return arr.reshape(-1, 784) if "images" in name else arr


def requant(acc, scale, shift):
    t = acc.astype(np.int64) * scale
    if shift:
        t = (t + (1 << (shift - 1))) >> shift
    return np.clip(t, -128, 127)


def fit_scale(m):
    """scale, shift with scale / 2**shift close to m and scale < 2**15."""
    shift = 0
    while m * 2 ** (shift + 1) < 2 ** 15 and shift < 31:
        shift += 1
    return int(round(m * 2 ** shift)), shift


def main():
    d = {k: fetch(v) for k, v in FILES.items()}
    xtr = (d["xtr"] >> 1).astype(np.float32) / 127
    xte_q = (d["xte"] >> 1).astype(np.int64)
    ytr, yte = d["ytr"].astype(np.int64), d["yte"].astype(np.int64)
    rng = np.random.default_rng(0)
    h = 32
    w1 = rng.normal(0, np.sqrt(2 / 784), (784, h)).astype(np.float32)
    w2 = rng.normal(0, np.sqrt(2 / h), (h, 10)).astype(np.float32)
    params = [w1, w2]
    m = [np.zeros_like(p) for p in params]
    v = [np.zeros_like(p) for p in params]
    lr, step = 1e-3, 0
    for epoch in range(15):
        order = rng.permutation(len(xtr))
        for i in range(0, len(order), 128):
            idx = order[i:i + 128]
            x, y = xtr[idx], ytr[idx]
            a = x @ w1
            hid = np.maximum(a, 0)
            z = hid @ w2
            p = np.exp(z - z.max(1, keepdims=True))
            p /= p.sum(1, keepdims=True)
            p[np.arange(len(y)), y] -= 1
            p /= len(y)
            g2 = hid.T @ p
            g1 = x.T @ ((p @ w2.T) * (a > 0))
            step += 1
            for j, g in enumerate((g1, g2)):
                m[j] = 0.9 * m[j] + 0.1 * g
                v[j] = 0.999 * v[j] + 0.001 * g * g
                params[j] -= lr * (m[j] / (1 - 0.9 ** step)) / (np.sqrt(v[j] / (1 - 0.999 ** step)) + 1e-8)
        acc = ((np.maximum((xte_q / 127) @ w1, 0) @ w2).argmax(1) == yte).mean()
        print(f"epoch {epoch}: float test accuracy {acc:.4f}")

    # Quantise.
    s1 = np.abs(w1).max() / 127
    s2 = np.abs(w2).max() / 127
    w1q = np.round(w1 / s1).astype(np.int64)
    w2q = np.round(w2 / s2).astype(np.int64)
    xtr_q = (d["xtr"] >> 1).astype(np.int64)
    acc1 = xtr_q[:10000] @ w1q
    sh = np.percentile(np.maximum(acc1, 0), 99.9) / 127   # hidden INT8 step, in acc1 units
    scale1, shift1 = fit_scale(1 / sh)
    hq = np.maximum(requant(acc1, scale1, shift1), 0)
    acc2 = hq @ w2q
    sz = np.abs(acc2).max() / 127
    scale2, shift2 = fit_scale(1 / sz)

    def run(xq):
        hq = np.maximum(requant(xq @ w1q, scale1, shift1), 0)
        return requant(hq @ w2q, scale2, shift2)

    logits = run(xte_q)
    print(f"INT8 test accuracy {(logits.argmax(1) == yte).mean():.4f} "
          f"(scale1 {scale1} >> {shift1}, scale2 {scale2} >> {shift2})")
    np.savez_compressed(
        HERE / "mnist_mlp.npz",
        w1=w1q.astype(np.int8), w2=w2q.astype(np.int8),
        scale1=scale1, shift1=shift1, scale2=scale2, shift2=shift2,
        x=xte_q[:64].astype(np.int8), y=yte[:64].astype(np.int8),
    )


if __name__ == "__main__":
    main()
