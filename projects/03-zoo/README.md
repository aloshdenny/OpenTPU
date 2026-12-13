# 03 · The accelerator zoo

Read [the chapter](../../book/src/03-zoo.md) and [the slides](../../slides/03-zoo.md) first.

There is no RTL in this module. You write a small roofline model in Python, describe one layer of GPT-2 small as six matrix multiplies, and place it on three real chips: a 2014 server CPU, Google's first TPU, and a 2022 data-centre GPU.

`make check P=03` runs 17 tests. They all fail until you fill in the TODOs in `src/roofline.py`.

## The files

| File | What it is |
|---|---|
| `src/chips.py` | Given. The three chips, with the source of every figure. |
| `src/roofline.py` | Yours. The functions marked TODO. |
| `src/study.py` | Given. Prints the full study once your functions work. |

The conventions are at the top of `roofline.py`. Read them before you start: one multiply-accumulate is two operations, and every tensor moves exactly once.

## Part A · The roofline

Fill in `matmul_flops`, `intensity`, `ridge_point`, `attainable` and `bound`. Each is one line. `chip.peak` is a dictionary from bytes per number (1 for INT8, 2 for BF16) to peak operations per second, because a chip is faster on smaller numbers.

## Part B · One GPT-2 layer

Fill in `gpt2_layer`. It returns the layer's six matrix multiplies, each as an `Op` with its operations and the bytes it moves:

| Op | Multiplies | Shape (m × k × n) |
|---|---|---|
| `qkv` | input by the query, key and value weights | tokens × d × 3d |
| `scores` | queries by keys, per head | new tokens × 64 × context |
| `mix` | attention probabilities by values, per head | new tokens × context × 64 |
| `out` | attention output by the output weights | tokens × d × d |
| `up` | by the first MLP weights | tokens × d × 4d |
| `down` | by the second MLP weights | tokens × 4d × d |

Here "tokens" means batch × new tokens, and d is 768 in GPT-2 small. Split each op's bytes in two:

- **stored bytes** come from DRAM every time: the weights, and the keys and values of earlier tokens held in the KV cache;
- **activation bytes** are the op's inputs and outputs, which a chip with a large enough buffer can keep on chip.

`test_prefill_by_hand` and `test_decode_by_hand` use a tiny model (d = 8, 2 heads) whose numbers you can check on paper. Do that before you fix code.

Then fill in `op_time`, which is the roofline in units of seconds, and `layer_time`.

## Part C · The whole model

Fill in `weight_bytes`, `fits_on_chip` and `decode_tokens_per_second`. Then run the study:

```bash
cd projects/03-zoo/src
python3 study.py          # INT8
python3 study.py --bf16   # BF16, on the H100 only
python3 study.py --prompt 4096
```

The last three tests check the conclusions the numbers lead to. Read them once everything passes.

## Questions to answer

1. TPU v1 has 35 times the Haswell's compute. Why is it slower at decode? What one change to TPU v1 would fix that? (The TPU paper's section 7 answers this. Compare your answer with it.)
2. How many tokens must a prefill batch hold before TPU v1 becomes compute-bound with its activations on chip? Before the H100 does?
3. Decode on the H100 gets 32,128 tokens/s for one user and 170,337 for 256. Why does it not get 256 times as many? Which ops stop scaling, and why does batching not help them?
4. You have one TPU v1 and one Haswell. Which should run prefill, and which decode?
5. GPT-2 small's weights are 85 MB in INT8. Groq's chip has 220 MiB of SRAM and no DRAM. What does decode look like on it? What happens with a 7-billion-parameter model?
6. The `tdp / tokens per second` column in the study is energy per token at full power. Why does it fall as the batch grows?

## Going further

- **Add a chip.** Put a chip you care about into `chips.py`: your laptop's CPU or GPU, a phone NPU, a newer TPU. Take its figures from the maker's datasheet, and write the source next to them.
- **Add module 02's CPU.** It runs at 40 MHz on Tiny Tapeout. Count the cycles per multiply-accumulate in the dot-product loop, and the bytes each `ld` brings in. Where is its ridge point?
- **Draw the roofline.** Plot attainable performance against intensity on log-log axes for all three chips, and mark each op of a prefill and a decode layer.
