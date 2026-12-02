# Demo runbook — GPS Trip Computer

Target length: 10–12 minutes of demonstration, leaving room for questions.
Everything below runs on one laptop with no board, no GPS and no network.

---

## 1. Before you walk in

Do all of this the night before, not on the day.

| Check | How |
|-------|-----|
| Project builds clean | F7 → 0 errors, 0 warnings except `L6314W` |
| Simulator init file is set | Options for Target → Debug → Initialization File = `gps_sim.ini` |
| Run halts at the `BKPT` | Ctrl+F5, F5, confirm it stops in `Reset_Handler` |
| Self test reads PASS | Memory window at `0x20000060` shows `50 41 53 53` |
| Converter runs | `python tools\trace2json.py out\trace.hex -o out\results.json` |
| Dashboard opens | double-click `dashboard\dashboard.html`, load `results.json` |
| All three routes build | run the generator for each, rebuild, confirm PASS |

**Make a safety net.** Generate and convert all three routes in advance and keep the
results as `out\results_city.json`, `out\results_highway.json`, `out\results_clean.json`.
If Keil misbehaves on the day, you can still load real assembly output into the dashboard
and keep talking. Say so plainly if you fall back to it — a pre-recorded run honestly
labelled is fine; a pre-recorded run passed off as live is not.

Have the Memory window already open and docked, with address `0x20000000` typed in.
Have a terminal already sitting in the `gps_project` folder.

---

## 1a. The one loop you have to get right

Switching routes touches both the assembly and the host side, and they must move together.
Four steps, always in this order:

```
1.  python tools\gps_gen.py --route clean      rewrites asm/gps_log.s + reference.json
2.  Keil: F7, then Ctrl+F5, then F5            REBUILD, or the target still has the old log
3.  Keil: SAVE ..\out\trace.hex 0x20000000, 0x20000900
4.  python tools\trace2json.py out\trace.hex -o out\results.json
```

Step 2 is the one that gets skipped. The generator rewrites `gps_log.s` instantly, but the
target keeps running the previously built log until you press F7 — so the on-target self test
passes (it compares against values baked into the same binary) while the host test fails on
everything.

You cannot get this wrong silently any more. The generated log carries a fingerprint that the
target copies into memory, and the converter refuses a dump whose fingerprint does not match
`reference.json`:

```
Stale dump.
  the dump was produced from route 'highway' (fingerprint 0x...)
  reference.json describes route 'clean' (fingerprint 0x...)
```

If you see that, you skipped step 2. Rebuild and dump again.

---

## 2. The sequence

### Act 1 — what the program is (1 min, no demo yet)

Say it in one sentence before touching anything: *a GPS log arrives as text, the program
validates each sentence, extracts position and speed, computes distance travelled, and
raises an alert when the vehicle leaves a permitted zone or exceeds a speed limit — all in
Cortex-M4 assembly, with the FPU doing the trigonometry.*

Then show `gps_log.s` scrolled to the `DCB` block so they can see the raw NMEA sentences
sitting in ROM. Point at one corrupted line.

### Act 2 — run it (2 min)

1. Ctrl+F5, F5. It halts at the `BKPT` in under a second.
2. Memory window, `0x20000000`. Walk the three blocks in order:

```
0x20000000   1F 00 00 00        FLAGS: first fix, geofence exit, overspeed,
                                checksum fail, complete — five bits, bit-banded
0x20000018   ...                TRIP_STATE: distance, max speed, then
                                valid / corrupted / lines / exit line / violation line
0x20000060   50 41 53 53        "PASS" — the target checked itself
```

The ASCII column showing `PASS` is the moment to pause on. The program compared its own
results against expected values embedded in ROM by the Python model, with no host involved.

3. In the Command window: `SAVE ..\out\trace.hex 0x20000000, 0x20000900`

### Act 3 — the dashboard (3 min)

In the terminal: `python tools\trace2json.py out\trace.hex -o out\results.json`

Read the output aloud — it prints both verdicts, `self test (host)` and `self test (chip)`,
and they agree.

Open the dashboard, click **Load results.json**. The badge flips from amber DEMO to green
ASSEMBLY. Say why that badge exists: the page renders numbers, it never computes them, and
it refuses to mix synthetic data with real output.

Press **Play**. While it runs, narrate:

- the route turns from green to red at the geofence boundary, and the exit sentence is ringed
- the speed profile shows the limit line and reddens the violations
- the alert panel names the exact sentence index for each event
- scroll the sentence analyzer to a corrupted line and point at **why** it failed —
  sentence 38 on the city route ends `*5Z`, and `Z` is not a hexadecimal digit

### Act 4 — inside the assembly (4 min)

This is the part that is actually being graded. Restart debugging and use breakpoints.

**Checksum, for the instruction set.** Breakpoint on `checksum_validate`. Show R0 and R1
carrying the pointer and length in. Step the `EOR` loop a few times and watch R2 accumulate
the running XOR. Point out `IT`/`ITE` blocks avoiding branches.

**Parsing, for the FPU.** Breakpoint on `ascii_to_f32`. Show digits accumulating in an
*integer* register with `MLA` — then a single `VCVT.F32.U32` and a single `VDIV`. Explain
why: one conversion for the whole field instead of a floating-point operation per digit.
Watch S0 appear in the register window.

**Haversine, for the stack.** Breakpoint on `haversine`. Show S0–S3 holding four arguments.
Step over the `PUSH {R4, LR}` and `VPUSH {S16-S21}` and watch SP drop. Step into the `BL
sin_taylor` and show the call stack two deep. This is the nested-subroutine evidence.

**Bit-banding.** Put `0x20000000` and `0x22000004` both in the Memory window. Break just
before the `STR` that raises the geofence flag. Execute it. One store to the alias address,
one bit changes in the real word — no read-modify-write, no mask.

**Interrupt structure.** Break at the top of `SysTick_Handler` and look at LR. It is not a
return address — it is an `EXC_RETURN` value, and one of its bits records whether
floating-point context was stacked on exception entry.

### Act 5 — prove it is not hardcoded (2 min)

This is the strongest single moment available, so keep it for last.

```
python tools\gps_gen.py --route clean
```

Rebuild, run, dump, convert. Completely different trip — 40 sentences, no corrupted lines,
a wider zone, nothing exceeding the limit — and the dashboard reports **no alerts**, the
self test still passes, and no source file other than the generated log was touched.

Then `--route highway` if there is time: 60 sentences, five corrupted, an early exit.

---

## 3. Questions to expect

**"Is the website doing the work?"**
No. The dashboard reads a JSON file decoded from a memory dump. Every number in it was
computed by the assembly. The mode badge exists precisely so this cannot be fudged, and the
sentence table shows the raw NMEA beside the extracted values so the parsing is visible.

**"Why Taylor series rather than a lookup table?"**
A table costs memory and gives you interpolation error; the series costs six multiply-add
pairs evaluated by Horner's method and no range reduction, because latitude in radians never
exceeds π/2. It matches the true sine to single-precision exactness — `sin(0.5)` comes out
`0.47942555` against a true `0.47942554`.

**"Where is the `asin` in your haversine?"**
Deliberately absent. For consecutive fixes `√a` is around 1e-5, where `asin(x)` differs from
`x` by `x³/6` — a relative error near 1e-11, far below float32 resolution. The formula
reduces to `2R√a`, one `VSQRT`. The approximation is stated with its bound rather than hidden.

**"How accurate is it?"**
Total distance agrees with an independent float64 model to within 0.4 m over 7 km. The limit
is not the algorithm but float32: subtracting two latitudes of ~0.23 radians to get a
difference of ~1e-5 loses most of the significant digits. The log is spaced at 10 s rather
than 1 s so each step is ~140 m, which keeps that error sub-metre. Parsing into integer
micro-degrees and differencing in `int32` would remove it entirely.

**"How expensive is this per sentence?"** (cycle counts are not on the dashboard)
The program was written to read its own DWT cycle counter, and the code is still there behind
an assembly-time switch. The Keil generic Cortex-M4 model implements the System Control Space
but not the DWT block — a store to `CYCCNT` raises an access violation, and the region cannot
be opened with the debugger's `MAP` command. So the figures have to come from the simulator's
`states` variable at breakpoints instead, which you can demonstrate live in the Command
window if asked. Nothing is shown on the dashboard, because a chart of zeros would be worse
than no chart.

**"What happens if a sentence is valid but unparseable?"**
It is recorded honestly: checksum bit set, parsed bit clear, position fields zero. The two
conditions are independent in the status word rather than collapsed into one flag.

**"Could this run on real hardware?"**
The processing is hardware-independent. What would change is the input: a UART interrupt
handler replacing the SysTick one, feeding sentences from a real receiver into the same
pipeline. The `USE_DWT` switch would flip to TRUE and the cycle counts would become real.

---

## 4. If something goes wrong

| Problem | Do this |
|---------|---------|
| Build fails after switching routes | Check all five `.s` files are still in Source Group 1 |
| Access violation at `0xE0001004` | `USE_DWT` in `gps_defs.inc` got set back to `{TRUE}` |
| Program does not halt | Breakpoint on `SysTick_Handler`; if it never fires, replace `WFI` with `NOP` |
| Converter says "Stale dump" | You skipped the Keil rebuild. F7, run, SAVE again |
| Anything at all in Keil | Fall back to a pre-generated `results_*.json` in the dashboard, and say that is what you are doing |

Do not debug live in front of the examiner for more than about thirty seconds. Fall back,
finish the demonstration, and offer to show the fix afterwards.
