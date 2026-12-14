# SPDX-License-Identifier: Apache-2.0
"""Golden models for module 09.

Two models of the array:
  - Stream: what the array does as seen from its ports. It keeps W, and
    every valid x comes back LAT edges later as x W, wrapped to ACC_W bits.
    The RTL tests compare against this one.
  - Systolic: every register of systolic_array, one edge at a time (the
    skew, the PE grid and the deskew). It is slow, but it shows what is in
    each PE on each cycle. Run this file to print a small wavefront.
test_model.py checks that the two agree with each other and with NumPy.
"""
import numpy as np


def wrap(value: int, bits: int) -> int:
    """value as a `bits`-bit two's-complement number would hold it."""
    value &= (1 << bits) - 1
    return value - (1 << bits) if value >> (bits - 1) else value


def matmul(x, w, acc_w=32):
    """x @ w in exact integers, then wrapped to acc_w bits, as the array does."""
    y = np.asarray(x, dtype=np.int64) @ np.asarray(w, dtype=np.int64)
    return np.vectorize(lambda v: wrap(int(v), acc_w), otypes=[np.int64])(y)


class Pe:
    """pe, one rising edge at a time."""

    def __init__(self, acc_w=32):
        self.acc_w = acc_w
        # The RTL has no reset: these start unknown there, and at 0 here.
        self.w = self.a = self.p = 0

    def step(self, w_load, w_in, a_in, p_in):
        self.p = wrap(p_in + a_in * self.w, self.acc_w)
        self.a = a_in
        if w_load:
            self.w = w_in


class Stream:
    """The array from outside: load rows of W, send x vectors, get x W back."""

    def __init__(self, n, lat, acc_w=32):
        self.n, self.lat, self.acc_w = n, lat, acc_w
        self.rows = [[0] * n for _ in range(n)]  # rows[k] = what PE row k holds
        self.pending = {}  # edge number -> y
        self.edge = 0

    @property
    def w(self):
        return np.array(self.rows, dtype=np.int64)

    def step(self, w_load, w_row, x_valid, x):
        """One rising edge. Returns (y_valid, y) as they are after it."""
        if x_valid:
            self.pending[self.edge + self.lat] = list(matmul([x], self.w, self.acc_w)[0])
        if w_load:
            self.rows = [list(w_row)] + self.rows[:-1]
        self.edge += 1
        y = self.pending.pop(self.edge, None)
        return y is not None, y


class Systolic:
    """systolic_array register by register: skew, N x N PEs, deskew."""

    def __init__(self, n, acc_w=32):
        self.n, self.acc_w = n, acc_w
        self.lat = 2 * n - 1
        # skew lane k has k registers, deskew lane j has n-1-j.
        self.skew = [[0] * k for k in range(n)]
        self.deskew = [[0] * (n - 1 - j) for j in range(n)]
        self.pe = [[Pe(acc_w) for _ in range(n)] for _ in range(n)]
        self.valid = [0] * self.lat

    def step(self, w_load, w_row, x_valid, x):
        n = self.n
        # Everything below reads the registers as they were before the edge.
        left = [x[0]] + [self.skew[k][-1] for k in range(1, n)]
        bottom = [self.pe[n - 1][j].p for j in range(n)]
        old = [[(pe.w, pe.a, pe.p) for pe in row] for row in self.pe]
        for k in range(n):
            for j in range(n):
                a_in = left[k] if j == 0 else old[k][j - 1][1]
                p_in = 0 if k == 0 else old[k - 1][j][2]
                w_in = w_row[j] if k == 0 else old[k - 1][j][0]
                self.pe[k][j].step(w_load, w_in, a_in, p_in)
        for k in range(1, n):
            self.skew[k] = [x[k]] + self.skew[k][:-1]
        for j in range(n - 1):
            self.deskew[j] = [bottom[j]] + self.deskew[j][:-1]
        self.valid = [x_valid] + self.valid[:-1]
        y = [self.deskew[j][-1] for j in range(n - 1)] + [self.pe[n - 1][n - 1].p]
        return bool(self.valid[-1]), y

    def snapshot(self):
        """(activation, partial sum) held by every PE right now."""
        return [[(pe.a, pe.p) for pe in row] for row in self.pe]


def load_rows(w):
    """The w_row values, in order, that leave W in the array: last row first."""
    return [list(row) for row in reversed(np.asarray(w).tolist())]


if __name__ == "__main__":
    # A 3 x 3 array, W = all ones, x vectors 1, 2, 3, ... in every lane:
    # watch each vector cross the grid as a diagonal wavefront.
    n = 3
    s = Systolic(n)
    for row in load_rows(np.ones((n, n), dtype=int)):
        s.step(1, row, 0, [0] * n)
    for t in range(2 * n + 2):
        v = t + 1 if t < 3 else 0
        y_valid, y = s.step(0, [0] * n, int(v > 0), [v] * n)
        grid = s.snapshot()
        cells = "  ".join(
            "[" + " ".join(f"{a if a else '.':>1}" for a, _ in row) + "]" for row in grid
        )
        print(f"after edge {t + 1:2d}: activations by row {cells}"
              + (f"   y = {y}" if y_valid else ""))
