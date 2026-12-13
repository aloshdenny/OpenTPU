; Rung 3: the dot product as bundles, one per cycle. Up to 2 ALU ops, 1 mul,
; 1 ld or st and 1 bnz or halt in a bundle, separated by '|'. 'nop' is an
; empty bundle. Nothing checks your timing: read a register too early and you
; get its old value.
;
; TODO: write it.
halt
