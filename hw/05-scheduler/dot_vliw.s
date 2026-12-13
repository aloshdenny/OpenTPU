; Rung 3: the rung 6 timetable as bundles, one per cycle. The compiler
; packed them; the hardware checks nothing, but a cache miss freezes it all.
ld   r1, 0(r0)
ld   r2, 8(r0)
ld   r4, 1(r0)
mul  r3, r1, r2 | ld   r5, 9(r0)
ld   r1, 2(r0)
mul  r6, r4, r5 | ld   r2, 10(r0)
addi r7, r3, 0 | ld   r4, 3(r0)
mul  r3, r1, r2 | ld   r5, 11(r0)
add  r7, r7, r6 | ld   r1, 4(r0)
mul  r6, r4, r5 | ld   r2, 12(r0)
add  r7, r7, r3 | ld   r4, 5(r0)
mul  r3, r1, r2 | ld   r5, 13(r0)
add  r7, r7, r6 | ld   r1, 6(r0)
mul  r6, r4, r5 | ld   r2, 14(r0)
add  r7, r7, r3 | ld   r4, 7(r0)
mul  r3, r1, r2 | ld   r5, 15(r0)
add  r7, r7, r6
mul  r6, r4, r5
add  r7, r7, r3
nop
add  r7, r7, r6
st   r7, 16(r0)
halt
