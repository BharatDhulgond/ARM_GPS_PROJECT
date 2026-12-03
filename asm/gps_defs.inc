
;what this codefile is about (gps_defs.inc)? :  
;gps_defs.inc – Common Definitions and Memory Layout
;Purpose: Acts as the central definition file for the entire project.
; 1. Defines SRAM addresses, memory structures and field offsets.
; 2. Stores status flags, bit-band aliases and ASCII constants.
; 3. Defines the memory layout shared by all assembly modules and the Python converter.
; 4. Controls optional DWT cycle-counter support through USE_DWT.

; Memory map at a glance - everything lives in SRAM, so one Keil memory
; dump captures the whole result of a run:
;   0x20000000 FLAGS      0x20000004 CONFIG     0x20000018 TRIP_STATE
;   0x20000038 PREV_FIX   0x20000040 SCRATCH    0x20000050 CUR_FIX
;   0x20000060 SELFTEST   0x20000070 ROUTE      0x20000100 TRACE_BUF (64 x 32 B)

SRAM_BASE       EQU     0x20000000
STACK_TOP       EQU     0x20010000

;  FLAGS word (bit-band region) at 0x20000000   
FLAGS_ADDR      EQU     0x20000000
; bit-band alias = 0x22000000 + (byte_offset * 32) + (bit * 4)
; Storing 1 to an alias word sets that one bit atomically - no read-modify-write.
; Example: bit 2 of 0x20000000 -> 0x22000000 + (0 * 32) + (2 * 4) = 0x22000008
F_FIRSTFIX      EQU     0x22000000      ; bit 0
F_FENCE_EXIT    EQU     0x22000004      ; bit 1
F_OVERSPEED     EQU     0x22000008      ; bit 2
F_CSUM_FAIL     EQU     0x2200000C      ; bit 3
F_COMPLETE      EQU     0x22000010      ; bit 4

;  CONFIG, 20 bytes     
CONFIG_ADDR     EQU     0x20000004
CFG_LAT         EQU     0x00            ; f32  fence centre latitude
CFG_LON         EQU     0x04            ; f32  fence centre longitude
CFG_RADIUS      EQU     0x08            ; f32  fence radius, km
CFG_SPDLIM      EQU     0x0C            ; f32  speed limit, km/h
CFG_CAP         EQU     0x10            ; u32  trace record capacity

; TRIP_STATE, 32 bytes  
TRIP_ADDR       EQU     0x20000018
TS_DIST         EQU     0x00            ; f32  total distance, km
TS_MAXSPD       EQU     0x04            ; f32  max speed, km/h
TS_VALID        EQU     0x08            ; u32
TS_BAD          EQU     0x0C            ; u32
TS_LINES        EQU     0x10            ; u32
TS_FENCELINE    EQU     0x14            ; u32  0 = no exit
TS_SPDLINE      EQU     0x18            ; u32  0 = no violation
TS_CYCLES       EQU     0x1C            ; u32

; PREV_FIX, 8 bytes (internal)   
PREV_ADDR       EQU     0x20000038
PV_LAT          EQU     0x00
PV_LON          EQU     0x04

; ROUTE identity, 16 bytes  
;  Copied from ROUTE_SRC in the generated log at start-up, so a memory
;  dump always carries proof of which log produced it.
ROUTE_ADDR      EQU     0x20000070
RT_FP           EQU     0x00            ; u32 FNV-1a of the NMEA log
RT_NAME         EQU     0x04            ; 12 bytes ASCII, NUL padded

;  SELFTEST, 8 bytes  
;  +0x00 reads as the ASCII text "PASS" or "FAIL" in the memory window
;  +0x04 is a bit per field that failed
SELFTEST_ADDR   EQU     0x20000060
ST_VERDICT      EQU     0x00
ST_FAILMASK     EQU     0x04
TXT_PASS        EQU     0x53534150      ; 'P','A','S','S' little-endian
TXT_FAIL        EQU     0x4C494146      ; 'F','A','I','L'

; One bit per self-test field that disagreed; 0 overall means PASS
FM_DIST         EQU     0x01
FM_MAXSPD       EQU     0x02
FM_VALID        EQU     0x04
FM_BAD          EQU     0x08
FM_LINES        EQU     0x10
FM_FENCE        EQU     0x20
FM_SPDLINE      EQU     0x40

;  EXPECT block, emitted by the generator into gps_log.s 
EX_DIST         EQU     0x00
EX_MAXSPD       EQU     0x04
EX_VALID        EQU     0x08
EX_BAD          EQU     0x0C
EX_LINES        EQU     0x10
EX_FENCE        EQU     0x14
EX_SPDLINE      EQU     0x18
EX_DTOL         EQU     0x1C
EX_STOL         EQU     0x20

;  CUR_FIX, 12 bytes (internal)   
CUR_ADDR        EQU     0x20000050
CF_LAT          EQU     0x00
CF_LON          EQU     0x04
CF_SPEED        EQU     0x08

;  SCRATCH, 16 bytes (internal)   
SCRATCH_ADDR    EQU     0x20000040
SC_LINEPTR      EQU     0x00            ; cursor into GPS_LOG
SC_RECPTR       EQU     0x04            ; cursor into TRACE_BUF
SC_LINEIDX      EQU     0x08            ; sentences consumed so far
SC_CYC0         EQU     0x0C            ; DWT CYCCNT at start of run

;  TRACE_BUF, 32 bytes per record   
TRACE_ADDR      EQU     0x20000100
REC_SIZE        EQU     32              ; power of two: index with LSL #5
REC_CAP         EQU     64
TRACE_END       EQU     0x20000900

R_INDEX         EQU     0x00            ; u16
R_STATUS        EQU     0x02            ; u16
R_LAT           EQU     0x04            ; f32
R_LON           EQU     0x08            ; f32
R_SPEED         EQU     0x0C            ; f32  km/h
R_SEGDIST       EQU     0x10            ; f32  km
R_CUMDIST       EQU     0x14            ; f32  km
R_CYC_VAL       EQU     0x18            ; u16
R_CYC_PARSE     EQU     0x1A            ; u16
R_CYC_HAV       EQU     0x1C            ; u16
R_CYC_TOT       EQU     0x1E            ; u16

; Per-sentence status bits, OR-ed together into R_STATUS of the trace record
ST_VALID        EQU     0x0001
ST_INFENCE      EQU     0x0002
ST_SPDVIOL      EQU     0x0004
ST_FIRSTFIX     EQU     0x0008
ST_PARSED       EQU     0x0010

;  ASCII    
CH_DOLLAR       EQU     0x24
CH_STAR         EQU     0x2A
CH_COMMA        EQU     0x2C
CH_CR           EQU     0x0D
CH_LF           EQU     0x0A

; Cortex-M4 core peripherals  
CPACR           EQU     0xE000ED88      ; coprocessor access, FPU enable
DEMCR           EQU     0xE000EDFC      ; bit 24 TRCENA
DWT_CTRL        EQU     0xE0001000      ; bit 0  CYCCNTENA
DWT_CYCCNT      EQU     0xE0001004
SYST_CSR        EQU     0xE000E010
SYST_RVR        EQU     0xE000E014
SYST_CVR        EQU     0xE000E018

; build switches    
;  The Keil generic Cortex-M4 simulator models the System Control Space
;  but not the Data Watchpoint and Trace block, so DWT_CYCCNT is not
;  writable there. Set this TRUE only on a target that really has DWT.
        GBLL    USE_DWT
USE_DWT SETL    {FALSE}

;  armasm returns to the parent file when it reaches END in a GET-included
;  file, so this END is correct and silences warning A1313W.
        END
