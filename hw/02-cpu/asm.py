#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Module 02: the assembler for the OpenTPU control CPU.

Turns assembly text into 16-bit machine words.

    python3 asm.py program.s          # prints one hex word per line

The ISA: 8 registers (r0 to r7, 16 bits, all general purpose), 8 instructions,
every instruction one 16-bit word. Bits [15:13] are the opcode.

    op  mnemonic          encoding                                 meaning
    0   add rd, rs, rt    000 rd[12:10] rs[9:7] rt[6:4] 0000       rd = rs + rt
    1   sub rd, rs, rt    001 rd        rs      rt      0000       rd = rs - rt
    2   mul rd, rs, rt    010 rd        rs      rt      0000       rd = low 16 bits of rs * rt
    3   ldi rd, imm       011 rd        imm[9:0]                   rd = imm (signed, -512..511)
    4   ld  rd, off(rs)   100 rd        rs      off[6:0]           rd = mem[rs + off] (off: -64..63)
    5   st  rt, off(rs)   101 rt        rs      off[6:0]           mem[rs + off] = rt
    6   bnz rs, label     110 rs        off[9:0]                   if rs != 0: pc = pc + 1 + off
    7   halt              111 0000000000000                        stop

Syntax: one instruction per line; `name:` defines a label (on its own line or
before an instruction); `;` or `#` starts a comment; immediates are decimal or
0x hex, and may be negative. `bnz` takes a label (or a number, used as `off`
directly).
"""
import re
import sys

OPCODES = {"add": 0, "sub": 1, "mul": 2, "ldi": 3, "ld": 4, "st": 5, "bnz": 6, "halt": 7}


class AsmError(Exception):
    """An error in the source, with its line number."""

    def __init__(self, line_no: int, message: str):
        super().__init__(f"line {line_no}: {message}")
        self.line_no = line_no


def parse_reg(token: str, line_no: int) -> int:
    m = re.fullmatch(r"r([0-7])", token.strip().lower())
    if not m:
        raise AsmError(line_no, f"expected a register r0..r7, got {token!r}")
    return int(m.group(1))


def parse_int(token: str, line_no: int) -> int:
    try:
        return int(token.strip(), 0)
    except ValueError:
        raise AsmError(line_no, f"expected a number, got {token!r}") from None


def check_signed(value: int, bits: int, what: str, line_no: int) -> int:
    lo, hi = -(1 << (bits - 1)), (1 << (bits - 1)) - 1
    if not lo <= value <= hi:
        raise AsmError(line_no, f"{what} {value} does not fit in {bits} signed bits ({lo}..{hi})")
    return value & ((1 << bits) - 1)


def split_lines(text: str):
    """Yield (line_no, label or None, mnemonic or None, operand list)."""
    for line_no, raw in enumerate(text.splitlines(), start=1):
        line = re.split(r"[;#]", raw, maxsplit=1)[0].strip()
        label = None
        m = re.match(r"([A-Za-z_]\w*)\s*:(.*)", line)
        if m:
            label, line = m.group(1), m.group(2).strip()
        if not line:
            yield line_no, label, None, []
            continue
        parts = line.split(None, 1)
        mnemonic = parts[0].lower()
        operands = [o.strip() for o in parts[1].split(",")] if len(parts) > 1 else []
        yield line_no, label, mnemonic, operands


def assemble(text: str) -> list:
    """Assemble source text into a list of 16-bit instruction words."""
    lines = list(split_lines(text))

    # Pass 1: give every label the address of the next instruction.
    labels, pc = {}, 0
    for line_no, label, mnemonic, _ in lines:
        if label:
            if label in labels:
                raise AsmError(line_no, f"label {label!r} is defined twice")
            labels[label] = pc
        if mnemonic:
            pc += 1

    # Pass 2: encode.
    words, pc = [], 0
    for line_no, _, mnemonic, ops in lines:
        if not mnemonic:
            continue
        if mnemonic not in OPCODES:
            raise AsmError(line_no, f"unknown instruction {mnemonic!r}")
        op = OPCODES[mnemonic]
        expected = {"add": 3, "sub": 3, "mul": 3, "ldi": 2, "ld": 2, "st": 2, "bnz": 2, "halt": 0}[mnemonic]
        if len(ops) != expected:
            raise AsmError(line_no, f"{mnemonic} takes {expected} operands, got {len(ops)}")

        if mnemonic in ("add", "sub", "mul"):
            rd, rs, rt = (parse_reg(o, line_no) for o in ops)
            word = (op << 13) | (rd << 10) | (rs << 7) | (rt << 4)
        elif mnemonic == "ldi":
            rd = parse_reg(ops[0], line_no)
            imm = check_signed(parse_int(ops[1], line_no), 10, "immediate", line_no)
            word = (op << 13) | (rd << 10) | imm
        elif mnemonic in ("ld", "st"):
            r = parse_reg(ops[0], line_no)
            m = re.fullmatch(r"(.*)\(\s*(\w+)\s*\)", ops[1])
            if not m:
                raise AsmError(line_no, f"expected off(rs), got {ops[1]!r}")
            off_text = m.group(1).strip() or "0"
            off = check_signed(parse_int(off_text, line_no), 7, "offset", line_no)
            rs = parse_reg(m.group(2), line_no)
            word = (op << 13) | (r << 10) | (rs << 7) | off
        elif mnemonic == "bnz":
            rs = parse_reg(ops[0], line_no)
            target = ops[1]
            if re.fullmatch(r"[A-Za-z_]\w*", target):
                if target not in labels:
                    raise AsmError(line_no, f"unknown label {target!r}")
                off = labels[target] - (pc + 1)
            else:
                off = parse_int(target, line_no)
            word = (op << 13) | (rs << 10) | check_signed(off, 10, "branch offset", line_no)
        else:  # halt
            word = op << 13
        words.append(word)
        pc += 1
    return words


def main() -> int:
    if len(sys.argv) != 2:
        print("usage: asm.py program.s", file=sys.stderr)
        return 2
    try:
        words = assemble(open(sys.argv[1]).read())
    except AsmError as e:
        print(f"{sys.argv[1]}: {e}", file=sys.stderr)
        return 1
    for w in words:
        print(f"{w:04x}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
