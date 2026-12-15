# Module 11's data

`mnist_mlp.npz` holds the MLP the core runs and the digits it runs on. `train.py` made it, with NumPy only, and you do not need to run it again.

| Array | Shape | What |
|---|---|---|
| `w1` | 784 × 32, INT8 | the first layer's weights |
| `w2` | 32 × 10, INT8 | the second layer's weights |
| `scale1`, `shift1` | | the requantisation after layer 1 (then ReLU): 25003 >> 25 |
| `scale2`, `shift2` | | the requantisation after layer 2, the scores: 29443 >> 23 |
| `x` | 64 × 784, INT8 | the first 64 MNIST test digits, each pixel divided by 2 (0 to 127) |
| `y` | 64 | their labels |

The network has no biases. It gets 96.4% of the 10,000 test digits right in INT8, and 96.5% in floating point. `golden.mlp_numpy()` is the reference the core must match bit for bit.

MNIST is by Yann LeCun, Corinna Cortes and Christopher J. C. Burges, under the Creative Commons Attribution-Share Alike 3.0 licence. The 64 images here are under that licence too.
