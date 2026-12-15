# The data

`make_data.py` made both files; you do not need to run it. Each `.npz` holds one quantised block:

| Array | What it is |
|---|---|
| `T`, `d`, `H`, `F`, `N` | tokens, model width, heads, MLP width, the MXU's N |
| `ln_k` | `NORM`'s output steps per unit, as a shift: 16 steps for k = 4 |
| `x` | the input, (T, d) INT8: the token and position embeddings, quantised |
| `wqkv`, `wproj`, `wfc`, `wfc2` | the weights, INT8, (K + N, C): K input rows, then the constant tile's N rows, which hold the bias |
| `qkv_scale`, `qkv_shift`, ... | each matmul's requantisation, one scale and shift per tile of N output columns |
| `logit_scale`, `logit_shift`, `o_scale`, `o_shift` | attention's requantisation, one per head: logits in 1/16 units, then P V |
| `add1`, `add2` | the residual adds: alpha, beta, shift |
| `table` | GELU as 256 INT8 values, indexed by the fc output's byte |
| `x_scale`, `y_scale` | what one step of the input and of the output is worth, as a float |
| `y_float` | GPT-2's own float output of the block, for the same input |
| `tokens` | the 32 GPT-2 tokens of the test text (`gpt2_block0.npz` only) |

`gpt2_block0.npz` is GPT-2 small's first block (d = 768, 12 heads, F = 3072) over 32 tokens. Its INT8 output, times `y_scale`, has a cosine similarity of 0.979 with GPT-2's float output. `mini_block.npz` is a random block of the same shape, small enough for Icarus: d = 32, 2 heads, F = 128, T = 8, N = 4.

GPT-2 is © 2019 OpenAI, under the Modified MIT License in [`LICENSE-GPT2`](LICENSE-GPT2). The quantised block was made using GPT-2.
