;what is this codefile doing?
;gps_parse.s – GPS Parsing and Coordinate Conversion

;Purpose: Converts raw NMEA text into usable numerical GPS data.
;- Extracts fields from GPRMC sentences.
;- Validates GPS fix status.
;- Converts ASCII numbers into 32-bit floating-point values.
;- Converts NMEA degrees-and-minutes coordinates into decimal degrees.
;- Handles North/South and East/West signs.
;- Converts speed from knots into km/h.

        GET     gps_defs.inc

        AREA    GPSCONST, DATA, READONLY
        ALIGN   4
; 10^0 .. 10^9. Indexed by the digit count after the decimal point,
; so the scale factor is a table load instead of a loop of multiplies.
POW10_TBL
        DCFS    1.0
        DCFS    10.0
        DCFS    100.0
        DCFS    1000.0
        DCFS    10000.0
        DCFS    100000.0
        DCFS    1000000.0
        DCFS    10000000.0
        DCFS    100000000.0
        DCFS    1000000000.0


        AREA    |.text|, CODE, READONLY
        THUMB
        PRESERVE8


; ---------------------------------------------------------------
;  find_field
;    in   R0 = sentence pointer, R1 = length, R2 = field number
;         (field 0 is "$GPRMC", field 3 is latitude, and so on)
;    out  R0 = pointer to the field, R1 = field length,
;         R2 = 1 if the field exists, 0 if the sentence ran out
;    A field ends at the next comma, at the '*' before the
;    checksum, or at the end of the sentence.
; ---------------------------------------------------------------
find_field PROC
        EXPORT  find_field
        PUSH    {R4-R8, LR}

        MOV     R4, R0                  ; base
        MOV     R5, R1                  ; length
        MOV     R6, R2                  ; field wanted
        MOVS    R7, #0                  ; cursor
        MOVS    R3, #0                  ; field the cursor sits in

        ; step 1: skip past R6 commas to reach the start of the wanted field
ff_seek
        CMP     R3, R6
        ; step 2: field runs from here to the next ',' or '*' or end of sentence
        BEQ     ff_start
ff_seek_loop
        CMP     R7, R5
        BHS     ff_fail                 ; no such field
        LDRB    R8, [R4, R7]
        ADDS    R7, R7, #1
        CMP     R8, #CH_COMMA
        BNE     ff_seek_loop
        ADDS    R3, R3, #1
        B       ff_seek

ff_start
        MOV     R0, R7                  ; R0 = start offset
        MOVS    R1, #0                  ; R1 = length
ff_len_loop
        ADDS    R2, R7, R1
        CMP     R2, R5
        BHS     ff_done
        LDRB    R8, [R4, R2]
        CMP     R8, #CH_COMMA
        BEQ     ff_done
        CMP     R8, #CH_STAR
        BEQ     ff_done
        ADDS    R1, R1, #1
        B       ff_len_loop

ff_done
        ADDS    R0, R4, R0              ; offset becomes a pointer
        MOVS    R2, #1
        POP     {R4-R8, PC}

ff_fail
        MOVS    R0, #0
        MOVS    R1, #0
        MOVS    R2, #0
        POP     {R4-R8, PC}
        ENDP


; ---------------------------------------------------------------
;  ascii_to_f32
;    in   R0 = pointer, R1 = length
;    out  R0 = 1 on success, 0 if the text is not a plain decimal
;         S0 = value
;
;  Digits accumulate in an integer register with MLA, so there is
;  exactly one integer-to-float conversion and one divide, rather
;  than a floating-point multiply-add per digit. "1258.5924"
;  becomes 12585924 / 10000.
; ---------------------------------------------------------------
ascii_to_f32 PROC
        EXPORT  ascii_to_f32
        PUSH    {R4-R8, LR}

        MOV     R4, R0                  ; base
        MOV     R5, R1                  ; length
        CMP     R5, #0
        BEQ     af_fail

        MOVS    R2, #0                  ; accumulator
        MOVS    R3, #0                  ; digits after the point
        MOVS    R6, #0                  ; cursor
        MOVS    R7, #0                  ; point seen
        MOVS    R8, #0                  ; digits seen

        ; single pass: accumulate digits as an integer, counting those after '.'
af_loop
        CMP     R6, R5
        BHS     af_end
        LDRB    R0, [R4, R6]
        ADDS    R6, R6, #1
        CMP     R0, #'.'
        BEQ     af_dot
        CMP     R0, #'0'
        BLO     af_fail
        CMP     R0, #'9'
        BHI     af_fail
        SUBS    R0, R0, #'0'
        MOVS    R1, #10
        MLA     R2, R2, R1, R0          ; acc = acc * 10 + digit
        ADDS    R8, R8, #1
        CMP     R7, #0
        IT      NE
        ADDNE   R3, R3, #1
        B       af_loop

af_dot
        CMP     R7, #0
        BNE     af_fail                 ; a second point
        MOVS    R7, #1
        B       af_loop

af_end
        CMP     R8, #0
        BEQ     af_fail                 ; no digits at all
        CMP     R3, #9
        BHI     af_fail                 ; beyond the scale table

        VMOV            S0, R2
        VCVT.F32.U32    S0, S0            ; one integer-to-float conversion for the whole number
        LDR     R0, =POW10_TBL
        LDR     R1, [R0, R3, LSL #2]    ; 10^R3 as a float bit pattern
        VMOV            S1, R1
        VDIV.F32        S0, S0, S1      ; one divide by 10^(digits after the point)

        MOVS    R0, #1
        POP     {R4-R8, PC}

af_fail
        MOVS    R0, #0
        POP     {R4-R8, PC}
        ENDP


; ---------------------------------------------------------------
;  ddmm_to_deg
;    in   R0 = pointer to ddmm.mmmm, R1 = length,
;         R2 = hemisphere character (N, S, E or W)
;    out  R0 = 1 on success, 0 otherwise
;         S0 = signed decimal degrees
;
;  NMEA packs degrees and minutes together: 1258.5924 is 12 degrees
;  and 58.5924 minutes. The minutes field is always two digits wide,
;  so the degrees run from the start up to two characters before the
;  decimal point, whatever the field width.
; ---------------------------------------------------------------
ddmm_to_deg PROC
        EXPORT  ddmm_to_deg
        PUSH    {R4-R8, LR}
        VPUSH   {S16-S17}

        MOV     R4, R0
        MOV     R5, R1
        MOV     R6, R2

        MOVS    R7, #0                  ; locate the decimal point
        ; minutes are always 2 digits wide, so degrees end 2 chars before the '.'
dd_find
        CMP     R7, R5
        BHS     dd_fail
        LDRB    R0, [R4, R7]
        CMP     R0, #'.'
        BEQ     dd_got
        ADDS    R7, R7, #1
        B       dd_find

dd_got
        CMP     R7, #3                  ; need at least d + mm
        BLO     dd_fail
        SUBS    R8, R7, #2              ; R8 = width of the degrees part

        MOV     R0, R4                  ; whole degrees
        MOV     R1, R8
        BL      ascii_to_f32
        CMP     R0, #0
        BEQ     dd_fail
        VMOV.F32 S16, S0

        ADDS    R0, R4, R8              ; minutes, mm.mmmm
        SUBS    R1, R5, R8
        BL      ascii_to_f32
        CMP     R0, #0
        BEQ     dd_fail

        VLDR.F32        S17, =60.0
        VDIV.F32        S0, S0, S17
        VADD.F32        S0, S16, S0    ; decimal degrees = dd + mm.mmmm / 60

        CMP     R6, #'S'
        BEQ     dd_neg
        CMP     R6, #'W'
        BEQ     dd_neg
        B       dd_ok
dd_neg
        VNEG.F32        S0, S0

dd_ok
        MOVS    R0, #1
        VPOP    {S16-S17}
        POP     {R4-R8, PC}

dd_fail
        MOVS    R0, #0
        VPOP    {S16-S17}
        POP     {R4-R8, PC}
        ENDP


; ---------------------------------------------------------------
;  parse_rmc
;    in   R0 = sentence pointer, R1 = length
;    out  R0 = 1 if the fix is valid and every field parsed
;         S0 = latitude  (signed decimal degrees)
;         S1 = longitude (signed decimal degrees)
;         S2 = speed     (km/h)
;
;  $GPRMC,time,status,lat,NS,lon,EW,speed,course,date,,,A*hh
;     f0    f1    f2    f3 f4  f5 f6  f7     f8    f9
;
;  A status field of 'V' means the receiver has no fix, so the
;  sentence is well formed but carries no position: rejected here.
; ---------------------------------------------------------------
parse_rmc PROC
        EXPORT  parse_rmc
        PUSH    {R4-R8, LR}
        VPUSH   {S16-S19}

        MOV     R4, R0
        MOV     R5, R1

        MOV     R0, R4                  ; f2: fix status
        MOV     R1, R5
        MOVS    R2, #2
        BL      find_field
        CMP     R2, #0
        BEQ     pr_fail
        CMP     R1, #0
        BEQ     pr_fail
        LDRB    R3, [R0]
        CMP     R3, #'A'               ; 'A' = receiver has a fix, 'V' = no fix, reject
        BNE     pr_fail

        ; hemisphere is fetched before the coordinate, because ddmm_to_deg
        ; needs it in R2 to decide the sign
        MOV     R0, R4                  ; f4: N or S
        MOV     R1, R5
        MOVS    R2, #4
        BL      find_field
        CMP     R2, #0
        BEQ     pr_fail
        CMP     R1, #0
        BEQ     pr_fail
        LDRB    R6, [R0]

        MOV     R0, R4                  ; f3: latitude
        MOV     R1, R5
        MOVS    R2, #3
        BL      find_field
        CMP     R2, #0
        BEQ     pr_fail
        MOV     R2, R6
        BL      ddmm_to_deg
        CMP     R0, #0
        BEQ     pr_fail
        VMOV.F32 S16, S0

        MOV     R0, R4                  ; f6: E or W
        MOV     R1, R5
        MOVS    R2, #6
        BL      find_field
        CMP     R2, #0
        BEQ     pr_fail
        CMP     R1, #0
        BEQ     pr_fail
        LDRB    R6, [R0]

        MOV     R0, R4                  ; f5: longitude
        MOV     R1, R5
        MOVS    R2, #5
        BL      find_field
        CMP     R2, #0
        BEQ     pr_fail
        MOV     R2, R6
        BL      ddmm_to_deg
        CMP     R0, #0
        BEQ     pr_fail
        VMOV.F32 S17, S0

        MOV     R0, R4                  ; f7: speed over ground, knots
        MOV     R1, R5
        MOVS    R2, #7
        BL      find_field
        CMP     R2, #0
        BEQ     pr_fail
        BL      ascii_to_f32
        CMP     R0, #0
        BEQ     pr_fail

        VLDR.F32        S19, =1.852     ; knots to km/h
        VMUL.F32        S18, S0, S19    ; NMEA gives knots; the whole project works in km/h

        VMOV.F32        S0, S16
        VMOV.F32        S1, S17
        VMOV.F32        S2, S18
        MOVS    R0, #1
        VPOP    {S16-S19}
        POP     {R4-R8, PC}

pr_fail
        MOVS    R0, #0
        VPOP    {S16-S19}
        POP     {R4-R8, PC}
        ENDP

        LTORG
        ALIGN
        END
