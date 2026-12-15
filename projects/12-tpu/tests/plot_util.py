# SPDX-License-Identifier: Apache-2.0
"""How busy each unit of the TPU core is while it runs GPT-2's block 0, as
an SVG: python3 plot_util.py out.svg. Uses golden.run's busy trace, so it
draws the schedule in gpt2.py exactly as the RTL runs it."""
import sys

import numpy as np

import golden as g
import gpt2

UNITS = [("MXU", "the 4 MXUs", "#2b6cb0"), ("DMA", "DMA", "#c05621"),
         ("MOVE", "mover", "#2f855a"), ("VPU", "vector unit", "#6b46c1")]
WINDOW = 4000


def trace():
    d = gpt2.load("gpt2_block0")
    cfg = gpt2.config(d)
    words, img, lay, _ = gpt2.program(d, cfg)
    r = g.run(words, img, cfg, busy_trace=True)
    assert not r.hazards and (lay.output(r.main) == gpt2.reference(d)["y"]).all()
    use = {}
    for u, _, _ in UNITS:
        on = np.zeros(r.cycles + 2)
        for start, length in r.busy[u]:
            on[start] += 1
            on[start + length] -= 1
        on = np.cumsum(on)[:r.cycles]
        if u == "MXU":
            on /= cfg.m
        nw = len(on) // WINDOW
        use[u] = (on[:nw * WINDOW].reshape(nw, WINDOW).mean(1), on.mean())
    # The phases, from the vector unit's instructions.
    vpu = [(e, n) for e, n in r.events if n in ("NORM", "SOFTMAX", "ADD")]
    norms = [e for e, n in vpu if n.startswith("NORM")]
    soft = [e for e, n in vpu if n.startswith("SOFTMAX")]
    adds = [e for e, n in vpu if n.startswith("ADD")]
    marks = [(0, ""), (norms[0], "LN 1, Q K V"), (soft[0], "attention"), (soft[-1], "proj"),
             (norms[-1], "LN 2, fc, GELU, fc2"), (adds[-1], "")]
    return r.cycles, use, marks, norms, soft, adds


def svg(cycles, use, marks):
    W, H, L, R, T = 900, 470, 120, 30, 40
    lane, gap = 80, 20
    x = lambda c: L + (W - L - R) * c / cycles
    out = [f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W} {H}" font-family="sans-serif" font-size="13">',
           f'<rect width="{W}" height="{H}" fill="white"/>',
           f'<text x="{L}" y="22" font-size="15" font-weight="bold">GPT-2 block 0 on the TPU core: '
           f'how busy each unit is ({cycles:,} cycles)</text>']
    for i, (u, label, colour) in enumerate(UNITS):
        y0 = T + i * (lane + gap)
        series, mean = use[u]
        out.append(f'<rect x="{L}" y="{y0}" width="{W - L - R}" height="{lane}" fill="#f4f4f4"/>')
        pts = [(x(0), y0 + lane)]
        for j, v in enumerate(series):
            pts += [(x(j * WINDOW), y0 + lane * (1 - v)), (x((j + 1) * WINDOW), y0 + lane * (1 - v))]
        pts.append((x(len(series) * WINDOW), y0 + lane))
        out.append(f'<polygon fill="{colour}" fill-opacity="0.85" points="'
                   + " ".join(f"{a:.1f},{b:.1f}" for a, b in pts) + '"/>')
        out.append(f'<text x="{L - 10}" y="{y0 + lane / 2}" text-anchor="end">{label}</text>')
        out.append(f'<text x="{L - 10}" y="{y0 + lane / 2 + 16}" text-anchor="end" fill="#555">'
                   f'{mean:.0%} busy</text>')
    bottom = T + len(UNITS) * (lane + gap) - gap
    for (e, name), nxt in zip(marks, marks[1:] + [(cycles, "")]):
        out.append(f'<line x1="{x(e):.1f}" x2="{x(e):.1f}" y1="{T - 4}" y2="{bottom}" stroke="#333" '
                   'stroke-dasharray="3,3" stroke-width="0.8"/>')
        if name:
            mid = (x(e) + x(nxt[0])) / 2
            out.append(f'<text x="{mid:.1f}" y="{bottom + 18}" text-anchor="middle">{name}</text>')
    for c in range(0, cycles, 200000):
        out.append(f'<text x="{x(c):.1f}" y="{bottom + 40}" text-anchor="middle" fill="#555">{c // 1000}k</text>')
    out.append(f'<text x="{(L + W - R) / 2}" y="{bottom + 60}" text-anchor="middle" fill="#555">'
               f'cycle (each bar is the mean over {WINDOW:,} cycles)</text>')
    out.append("</svg>")
    return "\n".join(out) + "\n"


if __name__ == "__main__":
    cycles, use, marks, *_ = trace()
    for u, _, _ in UNITS:
        print(f"{u}: {use[u][1]:.1%}")
    print(marks)
    open(sys.argv[1], "w").write(svg(cycles, use, marks))
