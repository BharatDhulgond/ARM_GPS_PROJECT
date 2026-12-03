;gps_main.s : Main Program and Execution Controller
;Purpose: Controls the complete GPS processing workflow.
;- Defines the interrupt vector table and startup sequence.
;- Enables the FPU and initializes SRAM, configuration and SysTick.
;- Processes one GPS sentence per SysTick interrupt.
;- Calls validation, parsing and trip-processing routines.
;- Finalizes the trip and performs the on-target self-test.

        GET     gps_defs.inc

; ---------------------------------------------------------------
        AREA    RESET, DATA, READONLY
        EXPORT  __Vectors

__Vectors
; The core fetches the stack pointer from entry 0 and the reset address from
; entry 1. Faults we do not handle point at a spin loop, easy to spot in the
; debugger.
        DCD     STACK_TOP               ;  0  initial main stack pointer
        DCD     Reset_Handler           ;  1  reset
        DCD     Default_Handler         ;  2  NMI
        DCD     Default_Handler         ;  3  HardFault
        DCD     Default_Handler         ;  4  MemManage
        DCD     Default_Handler         ;  5  BusFault
        DCD     Default_Handler         ;  6  UsageFault
        DCD     0                       ;  7  reserved
        DCD     0                       ;  8  reserved
        DCD     0                       ;  9  reserved
        DCD     0                       ; 10  reserved
        DCD     Default_Handler         ; 11  SVCall
        DCD     Default_Handler         ; 12  DebugMonitor
        DCD     0                       ; 13  reserved
        DCD     Default_Handler         ; 14  PendSV
        DCD     SysTick_Handler         ; 15  SysTick
        ALIGN

; ---------------------------------------------------------------
        AREA    |.text|, CODE, READONLY
        THUMB
        PRESERVE8
        ENTRY                           ; armlink entry point: no C library,
                                        ; no __main, so we must name it here

        IMPORT  GPS_LOG
        IMPORT  CFG_SRC
        IMPORT  next_line
        IMPORT  checksum_validate
        IMPORT  parse_rmc
        IMPORT  process_fix
        IMPORT  EXPECT_SRC
        IMPORT  ROUTE_SRC


; ---------------------------------------------------------------
;  Reset_Handler
;  Bring up the FPU and the cycle counter, clear the result blocks,
;  start the 1-sentence-per-tick timer, then idle until the log runs
;  out. All the work happens in SysTick_Handler.
; ---------------------------------------------------------------
Reset_Handler PROC
        EXPORT  Reset_Handler

        ; start-up order: FPU on -> cycle counter -> clear SRAM and load CONFIG
        ; -> start the tick. Only then can S registers be touched.
        BL      init_fpu
        BL      init_dwt
        BL      init_state
        BL      init_systick

        ; nothing to do in the foreground: one sentence is processed per SysTick,
        ; and the handler sets F_COMPLETE when the log runs out
main_loop
        LDR     R0, =F_COMPLETE         ; bit-band read: one LDR, one bit
        LDR     R0, [R0]
        CMP     R0, #0
        BNE     main_done
        WFI                             ; sleep until the next SysTick
        B       main_loop

main_done
        BL      finalise
        BKPT    #0                      ; halt here; dump memory from Keil
stop    B       stop
        ENDP


; ---------------------------------------------------------------
;  init_fpu  -  CPACR CP10/CP11 full access
;  The FPU is disabled out of reset; touching an S register before
;  this runs raises a NOCP usage fault.
; ---------------------------------------------------------------
init_fpu PROC
        LDR     R0, =CPACR
        LDR     R1, [R0]
        ORR     R1, R1, #0x00F00000     ; CP10 and CP11, full access
        STR     R1, [R0]
        DSB
        ISB
        BX      LR
        ENDP


; ---------------------------------------------------------------
;  init_dwt  -  enable the DWT cycle counter
;  TRCENA in DEMCR gates the whole DWT block; CYCCNTENA starts the
;  free-running counter the stage timings are measured against.
; ---------------------------------------------------------------
init_dwt PROC
        IF      USE_DWT
        LDR     R0, =DEMCR
        LDR     R1, [R0]
        ORR     R1, R1, #0x01000000     ; TRCENA, bit 24
        STR     R1, [R0]
        LDR     R0, =DWT_CYCCNT
        MOVS    R1, #0
        STR     R1, [R0]
        LDR     R0, =DWT_CTRL
        LDR     R1, [R0]
        ORR     R1, R1, #0x00000001     ; CYCCNTENA, bit 0
        STR     R1, [R0]
        ENDIF
        BX      LR
        ENDP


; ---------------------------------------------------------------
;  read_cycles  -  the single place the cycle counter is read
;    out  R0 = free-running cycle count, or 0 where DWT is absent
;    touches R0 only, so callers may hold values in R1-R12
;  Every timing point in the program goes through here, so moving to
;  a different cycle source later is a one-routine change.
; ---------------------------------------------------------------
read_cycles PROC
        IF      USE_DWT
        LDR     R0, =DWT_CYCCNT
        LDR     R0, [R0]
        ELSE
        MOVS    R0, #0
        ENDIF
        BX      LR
        ENDP


; ---------------------------------------------------------------
;  init_state  -  clear the result region, load CONFIG, set cursors
; ---------------------------------------------------------------
init_state PROC
        PUSH    {R4, LR}

        LDR     R0, =SRAM_BASE          ; zero 0x20000000 .. 0x200008FF
        LDR     R1, =0x900
        MOVS    R2, #0
is_zero
        STR     R2, [R0], #4            ; post-indexed: store, then advance R0 by 4
        SUBS    R1, R1, #4
        BNE     is_zero

        LDR     R0, =CFG_SRC            ; copy the 20-byte config block
        LDR     R1, =CONFIG_ADDR
        MOVS    R3, #20
is_cfg
        LDR     R2, [R0], #4
        STR     R2, [R1], #4
        SUBS    R3, R3, #4
        BNE     is_cfg

        LDR     R0, =ROUTE_SRC          ; copy the 16-byte route identity
        LDR     R1, =ROUTE_ADDR
        MOVS    R3, #16
is_rt
        LDR     R2, [R0], #4
        STR     R2, [R1], #4
        SUBS    R3, R3, #4
        BNE     is_rt

        LDR     R0, =SCRATCH_ADDR
        LDR     R1, =GPS_LOG
        STR     R1, [R0, #SC_LINEPTR]
        LDR     R1, =TRACE_ADDR
        STR     R1, [R0, #SC_RECPTR]
        MOVS    R1, #0
        STR     R1, [R0, #SC_LINEIDX]
        BL      read_cycles
        LDR     R1, =SCRATCH_ADDR
        STR     R0, [R1, #SC_CYC0]

        POP     {R4, PC}
        ENDP


; ---------------------------------------------------------------
;  init_systick  -  one interrupt per simulated GPS sentence
;  The reload value only sets how fast the simulation plays; it has
;  no effect on the computed results.
; ---------------------------------------------------------------
init_systick PROC
        LDR     R0, =SYST_RVR
        LDR     R1, =0x00000FFF
        STR     R1, [R0]
        LDR     R0, =SYST_CVR
        MOVS    R1, #0
        STR     R1, [R0]
        LDR     R0, =SYST_CSR
        MOVS    R1, #0x07               ; CLKSOURCE | TICKINT | ENABLE
        STR     R1, [R0]
        BX      LR
        ENDP


; ---------------------------------------------------------------
;  SysTick_Handler  -  process exactly one NMEA sentence
;
;  Register use inside the handler:
;    R4  line pointer        R8   cycles at handler entry
;    R5  line length         R9   cycles at stage entry
;    R6  block base          R10  cycles spent in validation
;    R7  status word so far  R11  1-based sentence index
;                            R12  cycles spent in parsing
; ---------------------------------------------------------------
SysTick_Handler PROC
        EXPORT  SysTick_Handler
        PUSH    {R4-R12, LR}

        LDR     R0, =F_COMPLETE
        LDR     R0, [R0]
        CMP     R0, #0
        BNE     st_exit

        BL      read_cycles
        MOV     R8, R0

        ; ---- fetch the next sentence; none left means the run is over ----
        BL      next_line               ; R0=ptr  R1=len  R2=found
        CMP     R2, #0
        BEQ     st_end_of_log
        MOV     R4, R0
        MOV     R5, R1

        LDR     R6, =SCRATCH_ADDR
        LDR     R11, [R6, #SC_LINEIDX]
        ADDS    R11, R11, #1
        STR     R11, [R6, #SC_LINEIDX]

        MOVS    R12, #0                 ; parse cycles, if the stage runs
        MOVS    R3, #0                  ; geometry cycles, likewise

        ; ---- stage 1: checksum validation --------------------
        BL      read_cycles
        MOV     R9, R0
        MOV     R0, R4
        MOV     R1, R5
        BL      checksum_validate
        MOVS    R7, #0                  ; R7 is the record status word
        CMP     R0, #0
        IT      NE
        MOVNE   R7, #ST_VALID        ; checksum passed
        BL      read_cycles
        SUBS    R10, R0, R9             ; cycles spent inside stage 1

        ; ---- running counters --------------------------------
        LDR     R6, =TRIP_ADDR
        LDR     R0, [R6, #TS_LINES]
        ADDS    R0, R0, #1
        STR     R0, [R6, #TS_LINES]

        CMP     R7, #0
        BEQ     st_invalid
        LDR     R0, [R6, #TS_VALID]
        ADDS    R0, R0, #1
        STR     R0, [R6, #TS_VALID]

        ; ---- stage 2: field extraction -----------------------
        BL      read_cycles
        MOV     R9, R0
        MOV     R0, R4
        MOV     R1, R5
        BL      parse_rmc               ; S0 lat, S1 lon, S2 km/h
        MOV     R2, R0
        BL      read_cycles
        SUBS    R12, R0, R9

        CMP     R2, #0
        BEQ     st_record               ; checksum passed, fields did not
        ORR     R7, R7, #ST_PARSED

        LDR     R0, =CUR_ADDR           ; publish the fix
        VSTR    S0, [R0, #CF_LAT]
        VSTR    S1, [R0, #CF_LON]
        VSTR    S2, [R0, #CF_SPEED]

        ; ---- stage 3: distance, geofence, speed --------------
        BL      read_cycles
        MOV     R9, R0
        LDR     R6, =SCRATCH_ADDR
        LDR     R0, [R6, #SC_RECPTR]
        LDR     R1, =TRACE_END
        CMP     R0, R1
        IT      HS
        MOVHS   R0, #0                  ; buffer full: compute, do not store
        MOV     R1, R11
        BL      process_fix             ; R0 = extra status bits
        ORR     R7, R7, R0
        BL      read_cycles
        SUBS    R3, R0, R9
        B       st_record

st_invalid
        LDR     R0, [R6, #TS_BAD]
        ADDS    R0, R0, #1
        STR     R0, [R6, #TS_BAD]
        LDR     R0, =F_CSUM_FAIL        ; bit-band: set one bit, one store
        MOVS    R1, #1
        STR     R1, [R0]

st_record
        LDR     R6, =SCRATCH_ADDR
        LDR     R0, [R6, #SC_RECPTR]
        LDR     R1, =TRACE_END          ; refuse to run off the buffer
        CMP     R0, R1
        BHS     st_exit

        ; ---- write this sentence's 32-byte trace record ----
        STRH    R11, [R0, #R_INDEX]
        STRH    R7,  [R0, #R_STATUS]
        STRH    R10, [R0, #R_CYC_VAL]
        STRH    R12, [R0, #R_CYC_PARSE]
        STRH    R3,  [R0, #R_CYC_HAV]

        MOV     R2, R0                  ; hold the record pointer
        BL      read_cycles
        SUBS    R1, R0, R8
        STRH    R1, [R2, #R_CYC_TOT]
        MOV     R0, R2

        ADDS    R0, R0, #REC_SIZE       ; move the cursor to the next record slot
        STR     R0, [R6, #SC_RECPTR]

st_exit
        POP     {R4-R12, PC}

st_end_of_log
        LDR     R0, =SYST_CSR           ; stop the tick
        MOVS    R1, #0
        STR     R1, [R0]

        BL      read_cycles             ; whole-run cycle count
        LDR     R1, =SCRATCH_ADDR
        LDR     R1, [R1, #SC_CYC0]
        SUBS    R0, R0, R1
        LDR     R1, =TRIP_ADDR
        STR     R0, [R1, #TS_CYCLES]

        LDR     R0, =F_COMPLETE
        MOVS    R1, #1
        STR     R1, [R0]
        POP     {R4-R12, PC}
        ENDP


; ---------------------------------------------------------------
;  finalise  -  compare the trip report with the expected values
;  that the generator embedded in gps_log.s, and leave an ASCII
;  verdict at SELFTEST_ADDR that reads as PASS or FAIL directly
;  in the memory window
; ---------------------------------------------------------------
finalise PROC
        PUSH    {R4-R6, LR}
        LDR     R4, =EXPECT_SRC
        LDR     R5, =TRIP_ADDR
        MOVS    R6, #0                  ; one bit per field that disagrees

        VLDR    S0, [R5, #TS_DIST]      ; |measured - expected| > tolerance ?
        VLDR    S1, [R4, #EX_DIST]
        VSUB.F32        S0, S0, S1
        VABS.F32        S0, S0
        VLDR    S1, [R4, #EX_DTOL]
        VCMP.F32        S0, S1
        VMRS            APSR_nzcv, FPSCR
        IT      GT
        ORRGT   R6, R6, #FM_DIST        ; distance differs by more than the tolerance

        VLDR    S0, [R5, #TS_MAXSPD]
        VLDR    S1, [R4, #EX_MAXSPD]
        VSUB.F32        S0, S0, S1
        VABS.F32        S0, S0
        VLDR    S1, [R4, #EX_STOL]
        VCMP.F32        S0, S1
        VMRS            APSR_nzcv, FPSCR
        IT      GT
        ORRGT   R6, R6, #FM_MAXSPD

        LDR     R0, [R5, #TS_VALID]     ; counts must match exactly
        LDR     R1, [R4, #EX_VALID]
        CMP     R0, R1
        IT      NE
        ORRNE   R6, R6, #FM_VALID

        LDR     R0, [R5, #TS_BAD]
        LDR     R1, [R4, #EX_BAD]
        CMP     R0, R1
        IT      NE
        ORRNE   R6, R6, #FM_BAD

        LDR     R0, [R5, #TS_LINES]
        LDR     R1, [R4, #EX_LINES]
        CMP     R0, R1
        IT      NE
        ORRNE   R6, R6, #FM_LINES

        LDR     R0, [R5, #TS_FENCELINE]
        LDR     R1, [R4, #EX_FENCE]
        CMP     R0, R1
        IT      NE
        ORRNE   R6, R6, #FM_FENCE

        LDR     R0, [R5, #TS_SPDLINE]
        LDR     R1, [R4, #EX_SPDLINE]
        CMP     R0, R1
        IT      NE
        ORRNE   R6, R6, #FM_SPDLINE

        ; a mask of 0 means every field matched, so the verdict word reads 'PASS'
        LDR     R0, =SELFTEST_ADDR
        STR     R6, [R0, #ST_FAILMASK]
        CMP     R6, #0
        BNE     fn_fail
        LDR     R1, =TXT_PASS
        B       fn_store
fn_fail
        LDR     R1, =TXT_FAIL
fn_store
        STR     R1, [R0, #ST_VERDICT]

        POP     {R4-R6, PC}
        ENDP


Default_Handler PROC
        EXPORT  Default_Handler
        B       .
        ENDP

        ALIGN
        END
