; Rung 2: the dot product as an ordinary loop. The hardware finds the stalls.
        li   r1, 0          ; r1 = address of a[i]
        li   r2, 8          ; r2 = elements left
        li   r3, 0          ; r3 = the sum
loop:   ld   r4, 0(r1)      ; a[i]
        ld   r5, 8(r1)      ; b[i]
        addi r1, r1, 1      ; these two fill the wait for the loads
        addi r2, r2, -1
        mul  r6, r4, r5
        add  r3, r3, r6     ; stalls for the mul
        bnz  r2, loop
        st   r3, 16(r0)     ; r0 is never written, so it is 0
        halt
