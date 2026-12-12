# SPDX-License-Identifier: Apache-2.0
"""Module 02 Python tests: your assembler, src/asm.py.

Every expected word below was encoded by hand from the table in asm.py.
"""
import pytest

from asm import AsmError, assemble


@pytest.mark.parametrize(
    "line, word",
    [
        ("add r1, r2, r3", 0b000_001_010_011_0000),
        ("sub r7, r0, r5", 0b001_111_000_101_0000),
        ("mul r4, r4, r4", 0b010_100_100_100_0000),
        ("ldi r2, 5", 0b011_010_0000000101),
        ("ldi r2, -1", 0b011_010_1111111111),
        ("ldi r0, 511", 0b011_000_0111111111),
        ("ldi r0, -512", 0b011_000_1000000000),
        ("ldi r3, 0x10", 0b011_011_0000010000),
        ("ld r1, 3(r2)", 0b100_001_010_0000011),
        ("ld r1, -1(r2)", 0b100_001_010_1111111),
        ("ld r6, (r7)", 0b100_110_111_0000000),
        ("st r5, 63(r0)", 0b101_101_000_0111111),
        ("st r5, -64(r0)", 0b101_101_000_1000000),
        ("halt", 0b111_0000000000000),
    ],
)
def test_one_instruction(line, word):
    got = assemble(line)
    assert got == [word], f"{line!r}: expected {word:016b}, got {[f'{w:016b}' for w in got]}"


def test_case_spaces_and_comments():
    src = """
        ; a comment on its own line
        ADD  R1 ,R2,  r3   ; trailing comment
        # another comment style
        halt
    """
    assert assemble(src) == [0b000_001_010_011_0000, 0xE000]


def test_backward_branch():
    src = """
    top:  sub r1, r1, r2
          bnz r1, top
          halt
    """
    # bnz is at address 1; top is 0; offset = 0 - (1 + 1) = -2
    assert assemble(src) == [0b001_001_001_010_0000, 0b110_001_1111111110, 0xE000]


def test_forward_branch_and_label_on_its_own_line():
    src = """
          bnz r3, done
          ldi r1, 1
          ldi r1, 2
    done:
          halt
    """
    # bnz at 0, done is 3: offset = 3 - 1 = 2
    assert assemble(src)[0] == 0b110_011_0000000010


def test_numeric_branch_offset():
    assert assemble("bnz r2, -3") == [0b110_010_1111111101]


def test_empty_program():
    assert assemble("; nothing here\n\n") == []


@pytest.mark.parametrize(
    "src",
    [
        "jmp r1",              # unknown instruction
        "add r1, r2",          # too few operands
        "add r1, r2, r8",      # no r8
        "ldi r1, 512",         # immediate too big
        "ldi r1, -513",        # immediate too small
        "ld r1, 64(r2)",       # offset too big
        "ld r1, r2",           # not off(rs)
        "bnz r1, nowhere",     # unknown label
        "x: halt\nx: halt",    # label defined twice
        "ldi r1, twelve",      # not a number
    ],
)
def test_errors_are_reported(src):
    with pytest.raises(AsmError):
        assemble(src)


def test_error_has_the_line_number():
    with pytest.raises(AsmError) as err:
        assemble("halt\nhalt\nfoo r1\n")
    assert err.value.line_no == 3


def test_the_dot_product_program():
    from pathlib import Path

    src = (Path(__file__).parent / "programs" / "dot.s").read_text()
    words = assemble(src)
    assert len(words) == 14
    assert words[0] == 0b011_001_0000000000  # ldi r1, 0
    assert words[-1] == 0xE000              # halt
