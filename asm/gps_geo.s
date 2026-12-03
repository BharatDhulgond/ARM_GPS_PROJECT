;what is this codefile doing?
;gps_geo.s – Distance and Vehicle Monitoring
;Purpose: Performs geographical calculations and checks vehicle restrictions.
;- Implements sine and cosine using Taylor-series approximations.
;- Calculates distance between GPS points using the Haversine formula.
;- Maintains cumulative trip distance and maximum speed.
;- Detects geofence exits and speed-limit violations.
;- Updates corresponding status and alert flags.



        GET     gps_defs.inc

        AREA    |.text|, CODE, READONLY
        THUMB
        PRESERVE8



; ---------------------------------------------------------------
;  sin_taylor
;    in   S0 = x in radians, |x| <= pi/2
;    out  S0 = sin x
;
;  Maclaurin series to x^11, evaluated by Horner's method in y = x^2:
;      sin x = x * (1 - y/6 + y^2/120 - y^3/5040 + y^4/362880 - y^5/39916800)

; ---------------------------------------------------------------
sin_taylor PROC
        EXPORT  sin_taylor
        VMUL.F32        S1, S0, S0              ; y = x*x

        ; Horner, innermost (smallest) term first: S2 = ((..*y + c)*y + c)*y + c
        VLDR.F32        S2, =-0.000000025052108 ; -1/39916800
        VLDR.F32        S3, =0.0000027557319    ;  1/362880
        VMUL.F32        S2, S2, S1
        VADD.F32        S2, S2, S3

        VLDR.F32        S3, =-0.00019841270     ; -1/5040
        VMUL.F32        S2, S2, S1
        VADD.F32        S2, S2, S3

        VLDR.F32        S3, =0.0083333333       ;  1/120
        VMUL.F32        S2, S2, S1
        VADD.F32        S2, S2, S3

        VLDR.F32        S3, =-0.16666667        ; -1/6
        VMUL.F32        S2, S2, S1
        VADD.F32        S2, S2, S3

        VLDR.F32        S3, =1.0
        VMUL.F32        S2, S2, S1
        VADD.F32        S2, S2, S3

        VMUL.F32        S0, S0, S2
        BX      LR
        ENDP


; ---------------------------------------------------------------
;  cos_taylor
;    in   S0 = x in radians, |x| <= pi/2
;    out  S0 = cos x
;
;      cos x = 1 - y/2 + y^2/24 - y^3/720 + y^4/40320 - y^5/3628800
; ---------------------------------------------------------------
cos_taylor PROC
        EXPORT  cos_taylor
        VMUL.F32        S1, S0, S0              ; y = x*x

        VLDR.F32        S2, =-0.00000027557319  ; -1/3628800
        VLDR.F32        S3, =0.000024801587     ;  1/40320
        VMUL.F32        S2, S2, S1
        VADD.F32        S2, S2, S3

        VLDR.F32        S3, =-0.0013888889      ; -1/720
        VMUL.F32        S2, S2, S1
        VADD.F32        S2, S2, S3

        VLDR.F32        S3, =0.041666667        ;  1/24
        VMUL.F32        S2, S2, S1
        VADD.F32        S2, S2, S3

        VLDR.F32        S3, =-0.5
        VMUL.F32        S2, S2, S1
        VADD.F32        S2, S2, S3

        VLDR.F32        S3, =1.0
        VMUL.F32        S2, S2, S1
        VADD.F32        S0, S2, S3
        BX      LR
        ENDP



;  haversine
;    in   S0 = lat1, S1 = lon1, S2 = lat2, S3 = lon2, all in
;         signed decimal degrees
;    out  S0 = great-circle distance in kilometres
;
;      a = sin^2(dphi/2) + cos(phi1) * cos(phi2) * sin^2(dlambda/2)
;      d = 2 * R * asin(sqrt(a))

haversine PROC
        EXPORT  haversine
        PUSH    {R4, LR}
        VPUSH   {S16-S21}

        ; S20 converts degrees to radians, S21 = 0.5 forms the half-deltas
        VLDR.F32        S20, =0.017453292       ; pi/180
        VLDR.F32        S21, =0.5

        VMUL.F32        S16, S0, S20            ; phi1
        VMUL.F32        S17, S2, S20            ; phi2

        VSUB.F32        S18, S2, S0             ; (lat2 - lat1)/2 in radians
        VMUL.F32        S18, S18, S20
        VMUL.F32        S18, S18, S21

        VSUB.F32        S19, S3, S1             ; (lon2 - lon1)/2 in radians
        VMUL.F32        S19, S19, S20
        VMUL.F32        S19, S19, S21

        ; a = sin^2(dphi/2) + cos(phi1) * cos(phi2) * sin^2(dlambda/2)
        VMOV.F32        S0, S18
        BL              sin_taylor
        VMUL.F32        S18, S0, S0             ; sin^2(dphi/2)

        VMOV.F32        S0, S19
        BL              sin_taylor
        VMUL.F32        S19, S0, S0             ; sin^2(dlambda/2)

        VMOV.F32        S0, S16
        BL              cos_taylor
        VMOV.F32        S16, S0

        VMOV.F32        S0, S17
        BL              cos_taylor
        VMUL.F32        S16, S16, S0            ; cos(phi1) * cos(phi2)

        VMUL.F32        S19, S19, S16
        VADD.F32        S18, S18, S19           ; a

        VSQRT.F32       S0, S18        ; d = 2R * sqrt(a), since asin(x) ~ x here
        VLDR.F32        S1, =12742.0            ; 2 * 6371 km
        VMUL.F32        S0, S0, S1

        VPOP    {S16-S21}
        POP     {R4, PC}
        ENDP



;  process_fix
;    in   R0 = trace record pointer, or 0 if the buffer is full
;         R1 = 1-based sentence index
;         CUR_FIX holds this sentence's lat, lon and speed
;    out  R0 = status bits to fold into the record
;
;  Does everything that depends on a position: segment distance
;  against the previous fix, running total, geofence test, speed
;  limit test, running maximum. Alert flags are raised through the
;  bit-band alias, one store per bit.

process_fix PROC
        EXPORT  process_fix
        PUSH    {R4-R8, LR}
        VPUSH   {S16-S19}

        MOV     R4, R0                  ; record pointer, may be 0
        MOV     R5, R1                  ; sentence index
        MOVS    R6, #0                  ; status bits accumulated here

        LDR     R0, =CUR_ADDR
        VLDR    S16, [R0, #CF_LAT]
        VLDR    S17, [R0, #CF_LON]
        VLDR    S18, [R0, #CF_SPEED]

        ;  segment distance
        MOVS    R0, #0
        VMOV            S19, R0         ; 0x00000000 is +0.0f
        ; the very first fix has no predecessor, so its segment distance stays 0
        LDR     R0, =F_FIRSTFIX
        LDR     R1, [R0]
        CMP     R1, #0
        BNE     pf_have_prev

        MOVS    R1, #1                  ; first fix: no segment yet
        STR     R1, [R0]
        ORR     R6, R6, #ST_FIRSTFIX
        B       pf_dist_done

pf_have_prev
        LDR     R0, =PREV_ADDR
        VLDR    S0, [R0, #PV_LAT]
        VLDR    S1, [R0, #PV_LON]
        VMOV.F32        S2, S16
        VMOV.F32        S3, S17
        BL      haversine
        VMOV.F32        S19, S0

pf_dist_done
        LDR     R0, =PREV_ADDR          ; this fix becomes the previous one
        VSTR    S16, [R0, #PV_LAT]
        VSTR    S17, [R0, #PV_LON]

        ; running total: TRIP_STATE.DIST = DIST + this segment
        LDR     R7, =TRIP_ADDR
        VLDR    S0, [R7, #TS_DIST]
        VADD.F32        S0, S0, S19
        VSTR    S0, [R7, #TS_DIST]

        ; R4 = 0 means the 64-record buffer is full: still compute, just do not store
        CMP     R4, #0
        BEQ     pf_fence
        VSTR    S16, [R4, #R_LAT]
        VSTR    S17, [R4, #R_LON]
        VSTR    S18, [R4, #R_SPEED]
        VSTR    S19, [R4, #R_SEGDIST]
        VSTR    S0,  [R4, #R_CUMDIST]

        ;  geofence 
pf_fence
        LDR     R8, =CONFIG_ADDR
        VLDR    S0, [R8, #CFG_LAT]
        VLDR    S1, [R8, #CFG_LON]
        VMOV.F32        S2, S16
        VMOV.F32        S3, S17
        BL      haversine               ; distance from the fence centre
        VLDR    S1, [R8, #CFG_RADIUS]
        ; a VFP compare sets flags in FPSCR; VMRS copies them into APSR
        ; so an ordinary conditional branch can be used
        VCMP.F32        S0, S1
        VMRS            APSR_nzcv, FPSCR
        BGT     pf_outside                ; distance from centre > radius -> outside
        ORR     R6, R6, #ST_INFENCE
        B       pf_speed

pf_outside
        LDR     R0, =F_FENCE_EXIT       ; record only the first exit
        LDR     R1, [R0]
        CMP     R1, #0
        BNE     pf_speed
        MOVS    R1, #1
        STR     R1, [R0]
        STR     R5, [R7, #TS_FENCELINE]  ; sentence number of the first fence exit

        ; speed limit 
pf_speed
        VLDR    S1, [R8, #CFG_SPDLIM]
        VCMP.F32        S18, S1
        VMRS            APSR_nzcv, FPSCR
        BLE     pf_maxspd
        ORR     R6, R6, #ST_SPDVIOL
        LDR     R0, =F_OVERSPEED
        LDR     R1, [R0]
        CMP     R1, #0
        BNE     pf_maxspd
        MOVS    R1, #1
        STR     R1, [R0]
        STR     R5, [R7, #TS_SPDLINE]

        ; running maximum 
pf_maxspd
        VLDR    S0, [R7, #TS_MAXSPD]
        VCMP.F32        S18, S0
        VMRS            APSR_nzcv, FPSCR
        BLE     pf_done
        VSTR    S18, [R7, #TS_MAXSPD]     ; new running maximum

pf_done
        ; hand the collected status bits back to the SysTick handler
        MOV     R0, R6
        VPOP    {S16-S19}
        POP     {R4-R8, PC}
        ENDP

        LTORG
        ALIGN
        END
