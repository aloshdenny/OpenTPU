"""Your predictions, made by hand before you run anything.

Each is the cycle count of your program on its machine, run once from a cold
(empty) cache, with machines.py's rules. Write how you got each number in the
comment beside it.
"""

# Rung 2: 3 setup + 8 iterations of 17 cycles (two misses at 10 cycles each
# put the mul at +11 from the first load; mul 3 more; add; bnz and its bubble)
# minus the last bubble, then st + halt waiting for it: 3 + 8*17 - 1 + 1 = 139.
INORDER = 139

# Rung 3: the 22-cycle timetable, plus 16 loads that each miss and freeze the
# machine for 8 cycles: 22 + 16*8 = 150.
VLIW = 150

# Rung 6: the last load issues at 15 and lands at 17; mul at 17 lands at 20;
# add at 20 lands at 21; st at 21 finishes at 22.
STATIC = 22
