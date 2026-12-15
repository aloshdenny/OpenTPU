; cycles: 271
;
; Module 11, part C: Y = X W for X and W of 16 x 16 INT8, on the N = 8 core.
; Main memory on entry:
;   X block kb (columns 8kb .. 8kb+7, 16 rows)    rows 16kb .. 16kb+15
;   W tile (kb, nb), rows 8kb.., columns 8nb..    rows 32 + 8(2kb + nb) ..
; On exit, Y = requant(X W, scale 1, shift 8), no activation, block-column
; nb at main rows 64 + 16nb .. 64 + 16nb + 15.
;
; Every add r0, r0, r0 is a wait of 6 cycles that a rule needs; the comment
; after it says which.

        ldi  r1, 32
        st   r1, -14(r0)        ; DMA_ROWS = 32
        st   r0, -13(r0)        ; DMA_MAIN = 0
        st   r0, -6(r0)         ; DMA_TO_A: X into A rows 0..31        (edge 22)
        ldi  r2, 16
        st   r2, -9(r0)         ; MX_ROWS = 16
        ldi  r3, 1
        st   r3, -10(r0)        ; MX_SCALE = 1
        ldi  r3, 8
        st   r3, -11(r0)        ; MX_SHIFT = 8 (MX_ACT is 0 after reset: none)
        st   r1, -13(r0)        ; DMA_MAIN = 32
        st   r0, -5(r0)         ; DMA_TO_W: W into W rows 0..31         (edge 70)
        add  r0, r0, r0         ;   (the DMA is busy with X until edge 54; fine.
                                ;    LOAD_W reads W row 7 first: written on edge 79)
        st   r0, -1(r0)         ; LOAD_W tile (0, 0)                      (edge 82)
        add  r0, r0, r0         ;   (MATMUL waits N = 8 edges for the weights)
        st   r0, -2(r0)         ; MATMUL A 0..15 -> C 0..15               (edge 94)
        ldi  r3, 16
        add  r0, r0, r0         ;   (LOAD_W waits 2N - 2 = 14 edges after a MATMUL)
        st   r3, -1(r0)         ; LOAD_W tile (1, 0)                      (edge 112)
        add  r0, r0, r0         ;   (ACC waits N edges after the LOAD_W)
        st   r2, -3(r0)         ; ACC A 16..31 -> C 0..15                 (edge 124)
        ldi  r3, 8
        add  r0, r0, r0         ;   (2N - 2 after the ACC)
        st   r3, -1(r0)         ; LOAD_W tile (0, 1)                      (edge 142)
        st   r2, -8(r0)         ; MX_DST = 16
        st   r0, -2(r0)         ; MATMUL A 0..15 -> C 16..31              (edge 154)
        ldi  r3, 24
        add  r0, r0, r0         ;   (2N - 2 after the MATMUL)
        st   r3, -1(r0)         ; LOAD_W tile (1, 1)                      (edge 172)
        add  r0, r0, r0         ;   (N after the LOAD_W)
        st   r2, -3(r0)         ; ACC A 16..31 -> C 16..31                (edge 184)
        st   r1, -8(r0)         ; MX_DST = 32
        add  r0, r0, r0         ;   (the stream unit is busy with the ACC until edge 200)
        st   r0, -4(r0)         ; POP C 0..15 -> A 32..47                 (edge 202)
        ldi  r3, 48
        st   r3, -8(r0)         ; MX_DST = 48
        st   r2, -4(r0)         ; POP C 16..31 -> A 48..63                (edge 220)
        ldi  r3, 64
        st   r3, -13(r0)        ; DMA_MAIN = 64
        st   r1, -7(r0)         ; DMA_FROM_A: A 32..63 -> main 64..95     (edge 238)
        halt                    ; the last row reaches main memory on edge 271
