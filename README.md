# GPS Trip Computer and Geofencing Engine

A vehicle trip computer written entirely in **ARM Cortex-M4 assembly**. It takes the raw
text a GPS receiver emits, rejects corrupted lines, extracts position and speed, computes
distance travelled on the surface of a sphere, and raises alerts when the vehicle leaves a
permitted zone or exceeds a speed limit — with no C, no standard library, and no operating
system.

Runs on the Keil µVision 5 simulator. Verified against an independent reference model, and
against itself: the program checks its own results on the target and leaves a verdict in
memory.

![The dashboard replaying a trip](dashboard/dashboard.png)

---

## Contents

- [What it does](#what-it-does)
- [How it is put together](#how-it-is-put-together)
- [Repository layout](#repository-layout)
- [Getting started](#getting-started)
- [Running a trip](#running-a-trip)
- [Trip profiles](#trip-profiles)
- [Verification](#verification)
- [Results](#results)
- [Engineering notes](#engineering-notes)
- [Memory map](#memory-map)
- [Limitations](#limitations)
- [Possible extensions](#possible-extensions)

---

## What it does

A GPS receiver emits lines of ASCII text, ten or so a minute, looking like this:

```
$GPRMC,060000.00,A,1258.5924,N,07735.6760,E,020.4,038.0,281126,,,A*5E
```

Everything useful is buried in it, and nothing in it is a number a processor can use
directly. The program, per line:

1. **Validates** — folds every byte of the payload with exclusive-OR and compares the
   result against the two hexadecimal digits the sender attached. Corrupted lines are
   counted and discarded.
2. **Parses** — walks the commas to locate each field, then converts latitude, longitude
   and speed from text into single-precision floats. `1258.5924` means 12°58.5924′, so the
   degrees and minutes have to be separated and recombined.
3. **Measures** — computes the great-circle distance from the previous fix using the
   haversine formula, with sine and cosine built from their Maclaurin series on the FPU.
4. **Judges** — tests distance from the geofence centre against its radius, and speed
   against the limit. First breach of each is recorded with its line number; alert bits are
   set through the bit-band alias, one store per bit.
5. **Records** — writes a 32-byte trace record per line and updates the running trip totals.

![One sentence, its fields colour-coded, and the values the assembly extracted](dashboard/sentence-decoder.png)

*The dashboard's decoder panel: each field is tinted where `find_field` walked to locate it,
and the values beneath are the ones `parse_rmc` produced and stored in the trace buffer.*

Sentences are delivered one per SysTick interrupt rather than in a tight loop, so the
program has the same shape it would have with a real receiver on a serial port.

---

## How it is put together

```
                 ON THE TARGET (Keil simulator)
  ┌──────────────────────────────────────────────────────────────────┐
  │  GPS log in ROM                                                  │
  │        │                                                         │
  │        ▼         ┌──────────┐   ┌───────┐   ┌─────────┐          │
  │  SysTick ISR ──▶ │ checksum │──▶│ parse │──▶│ distance│──┐       │
  │   (1 line/tick)  └──────────┘   └───────┘   │ geofence│  │       │
  │                                              └─────────┘  │       │
  │                                                           ▼       │
  │                            TRIP_STATE · TRACE_BUF · FLAGS · PASS  │
  └──────────────────────────────────────────────────────────────────┘
                                    │  SAVE (Intel hex)
                                    ▼
                 ON THE HOST (presentation only)
       trace2json.py  ──▶  results.json  ──▶  dashboard.html

       gps_gen.py ──▶ the log, the expected values, and reference.json
                      (independent float64 model — never displayed,
                       only ever compared against)
```

**The source-of-truth rule.** Every number the dashboard shows was computed by the
assembly. The dashboard renders and animates; it never recomputes a distance, a checksum, a
speed or an alert. It carries a mode badge — amber for sample data, green for figures read
out of the chip — and refuses to mix the two in one session.

---

## Repository layout

```
asm/
  gps_defs.inc      fixed addresses, record offsets, flag bits, core peripherals,
                    and the USE_DWT build switch
  gps_main.s        vector table, FPU/DWT/SysTick init, the SysTick pipeline,
                    and the on-target self test
  gps_nmea.s        next_line, checksum_validate, hex2nib
  gps_parse.s       find_field, ascii_to_f32, ddmm_to_deg, parse_rmc
  gps_geo.s         sin_taylor, cos_taylor, haversine, process_fix
  gps_log.s         GENERATED — the NMEA log, run-time config, expected values,
                    and a fingerprint of the log

keil/
  gps_sim.ini       simulator memory map adjustments

tools/
  gps_gen.py        route synthesis, NMEA log, gps_log.s, golden reference
  trace2json.py     Keil memory dump → dashboard JSON
  check_logic.py    PC-side transliteration of the framing and checksum routines
  check_parse.py    PC-side transliteration of the parser, in float32
  check_geo.py      PC-side transliteration of the trigonometry, in float32
  make_demo_hex.py  synthetic memory image — tests the converter, feeds demo mode
  build_dashboard.py  inlines a demo dataset into the dashboard

dashboard/
  template.html     the dashboard source
  dashboard.html    GENERATED — self-contained, no CDN, works offline

out/                generated logs and the reference model's output
docs/               screenshots
```

Roughly 1,400 lines of hand-written assembly, 1,350 lines of Python tooling, and a
600-line dashboard with no dependencies.

---

## Getting started

**Requires:** Keil µVision 5 (the free evaluation edition is sufficient — the program is
well under the 32 KB limit) and Python 3.8+. No board, no GPS receiver, no network.

1. **New project** → device **ARM → ARM Cortex M4 → ARMCM4**.
   The old `ARMCM4_FP` no longer exists; CMSIS 6 moved the processor-only devices into the
   `ARM::Cortex_DFP` pack and merged the two Cortex-M4 variants into one entry that already
   has the single-precision FPU. If the Target tab's *Floating Point Hardware* dropdown is
   stuck on *Not Used*, install `ARM::Cortex_DFP` from Pack Installer and reselect.
2. **Dismiss the Run-Time Environment dialog** with everything unticked. Ticking
   *Device → Startup* adds a startup file that defines `__Vectors` and `Reset_Handler`,
   which this project supplies itself — you would get duplicate symbols at link time.
3. **Add** `gps_main.s`, `gps_nmea.s`, `gps_parse.s`, `gps_geo.s` and `gps_log.s` to the
   source group as *Asm Source file*. Do **not** add `gps_defs.inc`; it is pulled in by the
   `GET` directive.
4. **Options for Target:**
   - *Asm* tab → Include Paths → add `asm/`, so `GET gps_defs.inc` resolves.
   - *Target* tab → Floating Point Hardware: **Single Precision**;
     IROM1 `0x00000000` size `0x40000`; IRAM1 `0x20000000` size `0x20000`.
   - *Linker* tab → tick **Use Memory Layout from Target Dialog**.
     If the build complains about a missing entry point, also tick
     *Don't Search Standard Libraries* — there is no C code to link.
   - *Debug* tab → **Use Simulator**, and set *Initialization File* to `keil/gps_sim.ini`.

Build with F7. Expect zero errors and one harmless `L6314W` from the auto-generated scatter
file looking for a C-library root section.

---

## Running a trip

```bash
python tools/gps_gen.py --route city      # rewrites asm/gps_log.s and out/reference.json
```

Then in Keil: **F7**, **Ctrl+F5**, **F5**. The program halts at the `BKPT` in
`Reset_Handler` once the log is exhausted. In the Command window:

```
SAVE ..\out\trace.hex 0x20000000, 0x20000900
```

Back on the host:

```bash
python tools/trace2json.py out/trace.hex -o out/results.json
```

Open `dashboard/dashboard.html` in any browser and load `out/results.json`.

> **The rebuild in step 2 is not optional.** The generator rewrites `gps_log.s` instantly,
> but the target keeps executing the previously built binary until you press F7. Skip it and
> the on-target self test passes — it compares against values baked into the same binary it
> is running — while the host test fails on everything.
>
> This cannot happen silently. `gps_log.s` carries an FNV-1a fingerprint of the log, the
> target copies it to `0x20000070`, and the converter refuses a dump whose fingerprint does
> not match `reference.json`, naming both routes and both ways to resolve it.

---

## Trip profiles

One profile is active at a time. `reference.json` names its own `source_log` and every other
tool follows that, so there are no filenames to keep in step by hand.

| `--route` | Lines | Corrupted | Geofence | Limit | What it exercises |
|-----------|-------|-----------|----------|-------|-------------------|
| `city`    | 50 | 3 | 1.29 km | 80 km/h | a loop inside the zone, then an exit; one speed violation |
| `highway` | 60 | 5 | 0.83 km | 100 km/h | early departure from a depot zone, sustained overspeed |
| `clean`   | 40 | 0 | 2.50 km | 90 km/h | a compliant trip — no alerts of any kind |

The three corrupted lines in `city` fail in three different ways on purpose: a payload byte
altered after the checksum was computed, wrong checksum digits, and a non-hexadecimal
character in the checksum field.

Each route is **integrated from a speed profile** rather than having position and speed
generated independently, so the distance between consecutive fixes genuinely matches the
speed each line reports — worst disagreement under a metre per interval.

---

## Verification

Three independent layers, all of which must agree.

**1 — Host-side transliteration.** `check_logic.py`, `check_parse.py` and `check_geo.py`
are line-for-line ports of the assembly routines into Python, with every floating-point
operation forced through `float32` so the arithmetic matches what the FPU will do. They run
in a second and catch control-flow and boundary bugs before the code ever reaches Keil.

```bash
python tools/check_logic.py && python tools/check_parse.py && python tools/check_geo.py
```

**2 — On-target self test.** `gps_gen.py` embeds the expected results into `gps_log.s` as
an `EXPECT_SRC` block. When the log is exhausted, `finalise` compares the trip report
against them — `VSUB`/`VABS` against an embedded tolerance for the floats, `CMP` for the
counts — and writes the verdict at `0x20000060` as **ASCII**, so the memory window reads
`PASS` or `FAIL` directly in the character column with no host tooling in the loop.

**3 — Host-side comparison.** `trace2json.py` independently compares the decoded dump
against `reference.json` and reports both verdicts side by side. They should always agree:

```
self test (host) : PASS
self test (chip) : PASS
```

Tolerances are 0.01 km on distance and 0.05 km/h on speed; counts and line numbers must
match exactly.

---

## Results

City route, 50 sentences:

| | Assembly | Reference model |
|---|---|---|
| Lines processed | 50 | 50 |
| Valid | 47 | 47 |
| Rejected (checksum) | 3 — lines 7, 19, 38 | 3 — lines 7, 19, 38 |
| Total distance | 7.2900 km | 7.2900 km |
| Maximum speed | 96.86 km/h | 96.86 km/h |
| Geofence exit | line 37 | line 37 |
| Speed violation | line 41 | line 41 |
| Self test | **PASS** | — |

Distance agrees to well under a metre over 7.29 km. Worst single-field errors measured
against the float64 model: 0.42 m on position, exact on speed.

---

## Engineering notes

The parts of this project that were actually difficult, and what they taught.

### Float32 cancellation destroys short baselines

Latitude in radians is around 0.23. The difference between consecutive fixes at 1 Hz and
city speeds is around 1.5 × 10⁻⁶. Subtracting the first to get the second leaves two or
three significant digits out of float32's seven — roughly **1% error per segment**.

The mitigation here is to space sentences 10 seconds apart rather than 1, putting each step
at ~140 m and holding the error near a metre over the whole trip. The real fix, noted but
not implemented, is to parse `ddmm.mmmm` into integer micro-degrees and difference in
`int32` before converting — exact subtraction, then one `VCVT`.

### `asin` is not computed, deliberately

Full haversine is `d = 2R·asin(√a)`. For consecutive fixes `√a ≈ 10⁻⁵`, where `asin(x)`
differs from `x` by `x³/6` — a relative error near 10⁻¹¹, far below float32 resolution. The
formula collapses to `d = 2R·√a`: one `VSQRT` and nothing else. A stated approximation with
a known bound beats an `asin` routine nobody can justify.

### Taylor series need no range reduction here

`|x| ≤ π/2` throughout — latitude in radians never exceeds 1.571, and the half-deltas are
tiny — so the Maclaurin series converge without argument reduction. Evaluated by Horner's
method, eleven powers become five multiply-add pairs. Verified against the true values:
`sin(0.5)` → `0.47942555` against `0.47942554`; `cos(0.5)` → `0.87758255` against
`0.87758256`. Single-precision exact.

### An ill-conditioned test case is a broken test case

The first `city` route placed a fix **three centimetres** inside the geofence boundary.
Float64 said inside, float32 said outside, and the pipeline failed on a one-sentence
discrepancy with nothing actually wrong. The generator now refuses to emit that: if any fix
lands within 10 m of the boundary, or any speed within 0.05 km/h of the limit, it moves the
threshold to the midpoint of the straddling pair and says so. Margins are sized to the
arithmetic, so round limits like 80 and 100 km/h survive untouched.

### Integer accumulation beats per-digit floating point

`ascii_to_f32` accumulates digits in an integer register with `MLA`, counts the digits after
the decimal point, then performs exactly one `VCVT.F32.U32` and one `VDIV` against a table
of powers of ten. `1258.5924` becomes `12585924 / 10000` — one conversion and one divide for
the whole field, rather than a floating-point multiply-add per digit.

### The simulator has no DWT block

The program was written to read its own cycle counter at `0xE0001004`. The Keil generic
Cortex-M4 model implements the System Control Space but not the Data Watchpoint and Trace
block: a store to `CYCCNT` raises `error 65: access violation ... no 'write' permission`,
and the region cannot be opened with the debugger's `MAP` command either — `MAP` accepts
`0xE0000000` for ITM but not `0xE0001000`.

The hardware path is kept behind the assembly-time switch `USE_DWT` in `gps_defs.inc`, and
every timing point in the program goes through one routine, `read_cycles`, so the cycle
source is a one-routine change. On the simulator the switch is `{FALSE}` and cycle counts
read zero; measure with the debugger's `states` variable at breakpoints instead. The
dashboard deliberately shows no performance panel rather than a chart of zeros.

### Checksum-valid and parseable are independent facts

A sentence whose checksum passes but whose fields are malformed — or whose fix-status field
is `V`, meaning the receiver had no lock — is recorded honestly: `valid` bit set, `parsed`
bit clear, position fields zero. Collapsing the two into one flag would have been a lie.

---

## Memory map

Every address is fixed, so the debugger, the `SAVE` command and the converter all agree.
Definitions live in `asm/gps_defs.inc`.

| Address | Size | Block |
|---------|------|-------|
| `0x20000000` | 4 B | `FLAGS` — bit-banded alert bits |
| `0x20000004` | 20 B | `CONFIG` — geofence centre and radius, speed limit, capacity |
| `0x20000018` | 32 B | `TRIP_STATE` — distance, max speed, counts, breach line numbers |
| `0x20000038` | 8 B | `PREV_FIX` (internal) |
| `0x20000040` | 16 B | `SCRATCH` (internal) |
| `0x20000050` | 12 B | `CUR_FIX` (internal) |
| `0x20000060` | 8 B | `SELFTEST` — ASCII verdict and a failure bitmask |
| `0x20000070` | 16 B | `ROUTE` — log fingerprint and route name |
| `0x20000100` | 32 B × 64 | `TRACE_BUF` — one record per sentence |

`FLAGS` sits in the bit-band region, so each alert bit is raised with a single `STR` through
its alias at `0x22000000 + (byte_offset × 32) + (bit × 4)` — no read-modify-write, nothing
to interleave.

Trace records are 32 bytes so the address is `ADD Rd, Rbase, Ridx, LSL #5`.

The raw NMEA text is **not** stored in the trace buffer; the converter splices it back in by
index from the log file, which keeps the record at 32 bytes.

---

## Limitations

- No physical hardware and no real receiver. Logs are recorded and replayed.
- **No performance claim is made.** The simulator gives the program no cycle counter, so any
  figure here would be fabricated.
- Positions hold about seven significant digits — good to roughly a metre at these
  distances, and no better.
- One vehicle, one geofence, one speed limit.
- RMC sentences only; other NMEA types are not parsed.

---

## Possible extensions

- **Replace SysTick with a UART interrupt.** The timer that currently delivers one line per
  tick becomes a real receiver doing the same thing, and nothing downstream changes — which
  is the point of having built it interrupt-driven.
- Deploy on real Cortex-M4 silicon and flip `USE_DWT` to `{TRUE}` for genuine cycle counts.
- Parse coordinates into integer micro-degrees to remove the float32 precision ceiling.
- Multiple geofences, polygon zones, multiple vehicles.

---

## Context

Course project for [course code and title], [department], IIIT Bangalore.
Written by [your name] under the guidance of [guide's name].

## License

[Choose one — MIT is a reasonable default for coursework you want to show people.]
