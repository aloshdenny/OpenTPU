; Rung 6: every op, on every unit, at a cycle fixed in advance.
; a[i] loads at cycle 2i and b[i] at 2i+1; each product starts the cycle
; b[i] lands and is added to the sum the cycle it lands.
@0   ld   r1, 0(r0)        ; a[0]
@1   ld   r2, 8(r0)        ; b[0]
@2   ld   r4, 1(r0)        ; a[1]
@3   mul  r3, r1, r2       ; lands at 6
@3   ld   r5, 9(r0)        ; b[1]
@4   ld   r1, 2(r0)        ; a[2]
@5   mul  r6, r4, r5       ; lands at 8
@5   ld   r2, 10(r0)       ; b[2]
@6   addi r7, r3, 0        ; sum = a[0]*b[0]
@6   ld   r4, 3(r0)        ; a[3]
@7   mul  r3, r1, r2       ; lands at 10
@7   ld   r5, 11(r0)       ; b[3]
@8   add  r7, r7, r6       
@8   ld   r1, 4(r0)        ; a[4]
@9   mul  r6, r4, r5       ; lands at 12
@9   ld   r2, 12(r0)       ; b[4]
@10  add  r7, r7, r3       
@10  ld   r4, 5(r0)        ; a[5]
@11  mul  r3, r1, r2       ; lands at 14
@11  ld   r5, 13(r0)       ; b[5]
@12  add  r7, r7, r6       
@12  ld   r1, 6(r0)        ; a[6]
@13  mul  r6, r4, r5       ; lands at 16
@13  ld   r2, 14(r0)       ; b[6]
@14  add  r7, r7, r3       
@14  ld   r4, 7(r0)        ; a[7]
@15  mul  r3, r1, r2       ; lands at 18
@15  ld   r5, 15(r0)       ; b[7]
@16  add  r7, r7, r6       
@17  mul  r6, r4, r5       ; lands at 20
@18  add  r7, r7, r3       
@20  add  r7, r7, r6       
@21  st   r7, 16(r0)       ; the sum is in r7 at 21
