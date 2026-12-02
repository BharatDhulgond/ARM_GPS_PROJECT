; ===============================================================
;  gps_nmea.s  -  sentence framing and XOR checksum validation
;
;  Register contract used throughout this project:
;    arguments and results in R0-R3
;    R4-R11 preserved by every subroutine
;    each routine saves LR and returns with POP {.., PC}
; ===============================================================

        GET     gps_defs.inc

        AREA    |.text|, CODE, READONLY
        THUMB
        PRESERVE8


; ---------------------------------------------------------------
;  next_line
;    in   none; reads and updates SCRATCH.SC_LINEPTR
;    out  R0 = pointer to the first character of the sentence
;         R1 = length in bytes, excluding CR and LF
;         R2 = 1 if a sentence was returned, 0 at end of log
;    preserves R4-R11
; ---------------------------------------------------------------
next_line PROC
        EXPORT  next_line
        PUSH    {R4-R6, LR}

        LDR     R4, =SCRATCH_ADDR
        LDR     R0, [R4, #SC_LINEPTR]

        LDRB    R1, [R0]                ; sentinel byte ends the log
        CMP     R1, #0
        BEQ     nl_end

        MOVS    R1, #0                  ; R1 = running length
nl_scan
        LDRB    R2, [R0, R1]
        CMP     R2, #0
        BEQ     nl_stop
        CMP     R2, #CH_LF
        BEQ     nl_stop
        ADDS    R1, R1, #1
        B       nl_scan

nl_stop
        ADDS    R3, R0, R1              ; advance the stored cursor
        CMP     R2, #CH_LF
        IT      EQ
        ADDEQ   R3, R3, #1              ; step over the newline itself
        STR     R3, [R4, #SC_LINEPTR]

        CMP     R1, #0                  ; drop a trailing CR if present
        BEQ     nl_ok
        SUBS    R5, R1, #1
        LDRB    R6, [R0, R5]
        CMP     R6, #CH_CR
        IT      EQ
        MOVEQ   R1, R5

nl_ok
        MOVS    R2, #1
        POP     {R4-R6, PC}

nl_end
        MOVS    R1, #0
        MOVS    R2, #0
        POP     {R4-R6, PC}
        ENDP


; ---------------------------------------------------------------
;  checksum_validate
;    in   R0 = pointer to sentence, R1 = length
;    out  R0 = 1 if the sentence is well formed and the checksum
;             matches, 0 otherwise
;    preserves R4-R11
;
;  An NMEA sentence is  $<payload>*HH  where HH is the hexadecimal
;  XOR of every payload byte, excluding the '$' and the '*'.
;  Three ways to fail are caught here: a payload byte altered after
;  the checksum was computed, wrong checksum digits, and a checksum
;  field that is not hexadecimal at all.
; ---------------------------------------------------------------
checksum_validate PROC
        EXPORT  checksum_validate
        PUSH    {R4-R8, LR}

        MOV     R4, R0                  ; R4 = sentence base
        MOV     R5, R1                  ; R5 = length

        CMP     R5, #5                  ; shortest possible: $X*HH
        BLO     cv_fail

        LDRB    R6, [R4]
        CMP     R6, #CH_DOLLAR
        BNE     cv_fail

        MOVS    R2, #0                  ; R2 = running XOR
        MOVS    R3, #1                  ; R3 = cursor, first payload byte

cv_loop
        CMP     R3, R5
        BHS     cv_fail                 ; hit the end without finding '*'
        LDRB    R6, [R4, R3]
        CMP     R6, #CH_STAR
        BEQ     cv_star
        EORS    R2, R2, R6
        ADDS    R3, R3, #1
        B       cv_loop

cv_star
        ADDS    R3, R3, #1              ; first checksum digit
        ADDS    R7, R3, #1              ; second checksum digit
        CMP     R7, R5
        BHS     cv_fail                 ; fewer than two digits present

        LDRB    R0, [R4, R3]
        BL      hex2nib
        CMP     R0, #0xFF
        BEQ     cv_fail
        LSLS    R6, R0, #4

        LDRB    R0, [R4, R7]
        BL      hex2nib
        CMP     R0, #0xFF
        BEQ     cv_fail
        ORRS    R6, R6, R0              ; R6 = checksum the sentence claims

        CMP     R6, R2
        BNE     cv_fail

        MOVS    R0, #1
        POP     {R4-R8, PC}

cv_fail
        MOVS    R0, #0
        POP     {R4-R8, PC}
        ENDP


; ---------------------------------------------------------------
;  hex2nib
;    in   R0 = one ASCII character
;    out  R0 = 0..15, or 0xFF if the character is not hexadecimal
;    preserves R1-R11
; ---------------------------------------------------------------
hex2nib PROC
        EXPORT  hex2nib
        PUSH    {R1, LR}

        CMP     R0, #'0'
        BLO     hn_bad
        CMP     R0, #'9'
        BHI     hn_upper
        SUBS    R0, R0, #'0'
        POP     {R1, PC}

hn_upper
        CMP     R0, #'A'
        BLO     hn_bad
        CMP     R0, #'F'
        BHI     hn_lower
        SUBS    R0, R0, #0x37           ; 'A' -> 10
        POP     {R1, PC}

hn_lower
        CMP     R0, #'a'
        BLO     hn_bad
        CMP     R0, #'f'
        BHI     hn_bad
        SUBS    R0, R0, #0x57           ; 'a' -> 10
        POP     {R1, PC}

hn_bad
        MOVS    R0, #0xFF
        POP     {R1, PC}
        ENDP

        ALIGN
        END
