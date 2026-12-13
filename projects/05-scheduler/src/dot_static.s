; Rung 6: the dot product as a timetable. One op per line, '@cycle op'.
; Per cycle: up to 2 ALU ops, 1 mul, 1 ld or st. No branches, no halt.
; Loads always take 2 cycles. The simulator rejects any read of a register
; whose value has not arrived yet.
;
; TODO: write it. 24 cycles or fewer; 22 is possible.
