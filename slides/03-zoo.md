---
marp: true
paginate: true
title: "03 · The accelerator zoo"
style: |
  section { font-family: Inter, Helvetica, Arial, sans-serif; background: #fff; color: #111; }
  h1, h2 { font-weight: 600; }
  code { background: #f3f3f3; }
  table { font-size: 0.75em; }
---

# 03 · the accelerator zoo

every ai chip does matrix multiplies

they differ in two decisions

---

## the two questions

1. where does the data live?
2. who decides what happens on each cycle?

---

## two numbers per chip

- **peak**: operations per second (a MAC counts as 2)
- **bandwidth**: bytes per second from DRAM

## two numbers per job

- operations
- bytes moved

`intensity = operations / bytes`

---

## the roofline

```
attainable = min(peak, bandwidth × intensity)
ridge      = peak / bandwidth
```

left of the ridge: **memory-bound**, the multipliers wait

right of the ridge: **compute-bound**, memory keeps up

---

## tpu v1

92 T op/s, 34 GB/s

ridge = 92e12 / 34e9 ≈ **2,700 op/B**

every byte fetched must be used 2,700 times

(the paper says 1,350: it counts a MAC as one op)

---

## a matmul on the roofline

m × k activations times k × n weights

- ops: 2mkn
- weight bytes: kns

intensity = **2m / s**

m = tokens that share each weight. nothing else matters

---

## prefill and decode

- **prefill**: the whole prompt at once, m = 1,024 → ~2,048 op/B
- **decode**: one token at a time, m = 1 → **2 op/B**

decode is memory-bound on every chip ever built

time per token = time to read the weights

---

## gpt-2 small, int8, three chips

| | haswell | tpu v1 | h100 |
|---|---|---|---|
| ridge | 51 | 2,706 | 591 |
| prefill 1,024 tokens | 81.8 ms | 2.92 ms | 0.107 ms |
| decode, 1 user | 489 tok/s | 326 tok/s | 32,128 tok/s |
| decode, 256 users | 2,265 | 1,729 | 170,337 |

---

## what the table says

- **tpu v1 loses to the cpu at decode**: 35× the compute, ⅔ the bandwidth
- tpu v1 is memory-bound even in prefill: it needs 1,353+ tokens
- the h100 wins decode with **memory**: 3.35 TB/s

decide which half of inference you are building for

---

## the zoo

| | data lives in | scheduled by |
|---|---|---|
| cpu | dram + caches | hardware, every cycle |
| gpu | hbm + caches + shared mem | warp schedulers + programmer |
| tpu | dram/hbm + software buffers | compiler + coarse instructions |
| lpu | on-chip sram only | compiler, to the cycle |
| wse | sram beside every core | dataflow |
| ipu | sram per tile | compute · sync · exchange |
| npu | shared dram + local sram | vendor compiler |

---

## gpu

- thousands of threads, warps of 32 in lockstep (SIMT)
- a warp waits → switch to another, free
- latency hidden by **oversubscription**
- tensor cores do nearly all the ai work

dynamic scheduling, so timing varies run to run

---

## tpu

- a 256 × 256 systolic array (v1)
- weights stay put, activations flow through
- 24 MiB software-managed buffer, not a cache
- a host sends a dozen CISC instructions

later: bf16, hbm, 128 × 128 arrays, several per core

---

## lpu (groq)

- no caches, no arbiters, **no dram**
- 220 MiB of on-chip sram
- the compiler schedules every unit, every cycle
- runtime known before the program runs

cost: capacity. big models need many chips

---

## wse, ipu, npu

- **wse**: a whole wafer, ~900,000 cores, sram beside each
- **ipu**: >1,000 tiles, bulk-synchronous: compute, sync, exchange
- **npu**: a few watts in your phone, int8/int4, shared dram

---

## dpu: ask which one

- data centre: a smart network card (bluefield). no ai
- fpga: a neural-net engine overlay (vitis ai)

## and briefly

- neuromorphic: spikes (loihi, truenorth)
- in-memory compute: multiply inside the memory array

---

## where opentpu sits

- systolic arrays, software-managed sram
- int8 first, then bf16
- scheduled entirely by the compiler, like groq
- every cycle count known in advance

---

## your turn

```bash
make check P=03                  # 17 tests
cd projects/03-zoo/src && python3 study.py
python3 study.py --bf16
```

then: which chip runs prefill, and which runs decode?
