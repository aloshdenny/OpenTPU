; The dot product of two 8-element vectors.
;   a is at data addresses 0..7, b at 8..15. The result goes to address 16.
        ldi r1, 0          ; r1 = address of a[i]
        ldi r2, 8          ; r2 = elements left
        ldi r3, 0          ; r3 = the sum
        ldi r7, 1          ; r7 = the constant 1
loop:   ld  r4, 0(r1)      ; a[i]
        ld  r5, 8(r1)      ; b[i]
        mul r6, r4, r5
        add r3, r3, r6
        add r1, r1, r7     ; next element
        sub r2, r2, r7
        bnz r2, loop
        ldi r6, 0
        st  r3, 16(r6)     ; mem[16] = sum
        halt
