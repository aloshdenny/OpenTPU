"""Three example chips, with every figure taken from a primary source.

Peak rates are dense (no sparsity), in operations per second, where one
multiply-accumulate counts as two operations. Bandwidth is to off-chip DRAM.

Sources:
  Haswell, TPU v1  Jouppi et al., "In-Datacenter Performance Analysis of a
                   Tensor Processing Unit", ISCA 2017, Table 2.
                   https://arxiv.org/abs/1704.04760
  H100 SXM         NVIDIA H100 Tensor Core GPU datasheet. Its headline INT8
                   and BF16 figures assume 2:4 structured sparsity; the dense
                   rates used here are half of them.
                   https://www.nvidia.com/en-us/data-center/h100/
"""

from dataclasses import dataclass, field

MiB = 1 << 20


@dataclass(frozen=True)
class Chip:
    name: str
    peak: dict          # bytes per element -> peak operations per second
    bandwidth: float    # off-chip memory bandwidth, bytes per second
    on_chip: int        # on-chip memory, bytes
    tdp: float          # thermal design power, watts
    year: int
    source: str = field(default="", compare=False)


HASWELL = Chip(
    name="Haswell E5-2699 v3 (CPU)",
    peak={1: 2.6e12},
    bandwidth=51e9,
    on_chip=51 * MiB,
    tdp=145,
    year=2014,
    source="ISCA 2017 TPU paper, Table 2 (per die)",
)

TPU_V1 = Chip(
    name="TPU v1",
    peak={1: 92e12},
    bandwidth=34e9,
    on_chip=28 * MiB,
    tdp=75,
    year=2015,
    source="ISCA 2017 TPU paper, Table 2",
)

H100 = Chip(
    name="H100 SXM (GPU)",
    peak={1: 1979e12, 2: 989e12},
    bandwidth=3.35e12,
    on_chip=50 * MiB,
    tdp=700,
    year=2022,
    source="NVIDIA H100 datasheet, dense rates (half the sparse figures)",
)

CHIPS = [HASWELL, TPU_V1, H100]
