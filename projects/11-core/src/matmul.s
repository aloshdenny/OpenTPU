; cycles: 0
;
; Module 11, part C: Y = X W for X and W of 16 x 16 INT8, on the N = 8 core.
; Main memory on entry:
;   X block kb (columns 8kb .. 8kb+7, 16 rows)    rows 16kb .. 16kb+15
;   W tile (kb, nb), rows 8kb.., columns 8nb..    rows 32 + 8(2kb + nb) ..
; On exit, Y = requant(X W, scale 1, shift 8), no activation, block-column
; nb at main rows 64 + 16nb .. 64 + 16nb + 15.
;
; The first line must say how many cycles the core takes, from reset to
; halted, before you run it on the RTL. Work it out from the timing in
; tests/golden.py, then check it with
;     python3 ../tests/golden.py matmul.s
; which also lists any rule the program breaks.

; TODO: write the program.
        halt
