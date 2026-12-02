# GPS Trip Computer — Interface Contract

Fixed before implementation. The assembly, the Python reference model, the memory-to-JSON
converter and the dashboard all build against this document. Changing it means changing all four,
so change it deliberately.

**Source-of-truth rule:** every numeric value shown in the dashboard is produced by the ARM
assembly program. The dashboard renders and animates; it never recomputes a distance, a checksum,
a speed or an alert. The Python model computes the same values independently, but only ever for
comparison — never for display.

---

## 1. Memory map (SRAM, Keil simulator)

All addresses absolute, so the debugger, the `SAVE` dump and the converter agree.

### 1.1 `FLAGS` — `0x2000_0000`, one word

Placed in the bit-band region so individual bits are set with a single `STR` through the alias at
`0x2200_0000 + (byte_offset × 32) + (bit × 4)`.

| Bit | Alias address | Meaning |
|-----|---------------|---------|
| 0 | `0x2200_0000` | first fix acquired |
| 1 | `0x2200_0004` | geofence exit occurred |
| 2 | `0x2200_0008` | speed limit exceeded |
| 3 | `0x2200_000C` | at least one checksum failure |
| 4 | `0x2200_0010` | run complete |

### 1.2 `CONFIG` — `0x2000_0004`, 20 bytes

Written by the generator into the source as literals; read-only at run time.

| Offset | Type | Field |
|--------|------|-------|
| +0x00 | f32 | `fence_centre_lat` (decimal degrees) |
| +0x04 | f32 | `fence_centre_lon` (decimal degrees) |
| +0x08 | f32 | `fence_radius_km` |
| +0x0C | f32 | `speed_limit_kmh` |
| +0x10 | u32 | `record_capacity` |

### 1.3 `TRIP_STATE` — `0x2000_0018`, 32 bytes

| Offset | Type | Field |
|--------|------|-------|
| +0x00 | f32 | `total_distance_km` |
| +0x04 | f32 | `max_speed_kmh` |
| +0x08 | u32 | `valid_count` |
| +0x0C | u32 | `corrupted_count` |
| +0x10 | u32 | `lines_processed` |
| +0x14 | u32 | `geofence_exit_line` (0 = none) |
| +0x18 | u32 | `speed_violation_line` (0 = none) |
| +0x1C | u32 | `total_cycles` |

### 1.4 `PREV_FIX` — `0x2000_0038`, 8 bytes

Internal scratch: previous `lat`, `lon` as f32. Not exported.

### 1.4a `SCRATCH` — `0x2000_0040`, 16 bytes

Internal: `+0x00` log cursor, `+0x04` trace cursor, `+0x08` sentences consumed,
`+0x0C` cycle count at start of run. Not exported.

### 1.4c `SELFTEST` — `0x2000_0060`, 8 bytes

Written by `finalise` once the log is exhausted.

| Offset | Type | Field |
|--------|------|-------|
| +0x00 | u32 | ASCII verdict: `0x5353_4150` reads as "PASS", `0x4C49_4146` as "FAIL" |
| +0x04 | u32 | one bit per field that disagreed, in the order distance, max speed, valid count, corrupted count, lines, geofence line, speed line |

Stored as ASCII so the verdict is legible in Keil's memory window without any host tooling.
The expected values it compares against are emitted by the generator as an `EXPECT_SRC` block
in `gps_log.s`, so the on-target test and the host test use the same golden numbers.

### 1.5 `TRACE_BUF` — `0x2000_0100`, 32 bytes per record

32 bytes is deliberate: record address is `ADD Rd, Rbase, Ridx, LSL #5`.

| Offset | Type | Field |
|--------|------|-------|
| +0x00 | u16 | `index` (1-based sentence number) |
| +0x02 | u16 | `status` bitfield |
| +0x04 | f32 | `lat` (decimal degrees, signed) |
| +0x08 | f32 | `lon` (decimal degrees, signed) |
| +0x0C | f32 | `speed_kmh` |
| +0x10 | f32 | `segment_distance_km` |
| +0x14 | f32 | `cumulative_distance_km` |
| +0x18 | u16 | `cycles_validate` |
| +0x1A | u16 | `cycles_parse` |
| +0x1C | u16 | `cycles_haversine` |
| +0x1E | u16 | `cycles_record_total` |

`status` bitfield: bit 0 `valid` (checksum passed), bit 1 `inside_geofence`,
bit 2 `speed_violation`, bit 3 `first_fix`, bit 4 `parsed` (every RMC field extracted),
bits 5–15 reserved (zero).

Bits 0 and 4 are independent: a sentence whose checksum passes but whose fields are malformed,
or whose fix status field is `V`, is recorded as `valid` but not `parsed`, with its position
fields zero. For a sentence that fails the checksum only `index` and `status` are meaningful.

Capacity 64 records → `0x2000_0100` to `0x2000_08FF`.

### 1.6 Cycle measurement

Read through one routine, `read_cycles`, which returns a free-running cycle count in R0.
Every timing point in the program calls it, so the cycle source can be changed in one place.

Guarded by the assembly-time switch `USE_DWT` in `gps_defs.inc`:

* `{TRUE}` — reads DWT `CYCCNT` at `0xE000_1004`, after setting `TRCENA` (bit 24) in DEMCR at
  `0xE000_EDFC` and `CYCCNTENA` in DWT_CTRL. Correct on real Cortex-M4 silicon.
* `{FALSE}` — returns 0. **This is the setting for the Keil generic Cortex-M4 simulator**,
  which models the System Control Space but not the DWT block: a store to `CYCCNT` there raises
  `error 65: access violation ... no 'write' permission`, and the region cannot be opened with
  the debugger's `MAP` command either (verified 2026-11-28 — `MAP` accepts `0xE000_0000` for
  ITM but not `0xE000_1000`).

Consequence while the switch is false: every `cycles_*` field and `total_cycles` reads zero.
The performance panel therefore needs a different source. Options, to settle before that panel
is built: measure with the debugger's `states` variable at breakpoints and merge a small CSV in
the converter; inject `states` into a mapped `CYCCNT` from a debug function in the `.ini`; or
report only a whole-run figure. The record layout accommodates all three and does not change.

---

## 2. Units

Fixed everywhere — assembly, JSON, dashboard, Python model.

| Quantity | Unit | Note |
|----------|------|------|
| Latitude, longitude | decimal degrees, signed | N and E positive; conversion from `ddmm.mmmm` happens in the parse routine |
| Speed | km/h | RMC supplies knots; the `×1.852` is done in the **assembly**, not the converter |
| Distance | kilometres | |
| Cycles | processor cycles | |

Earth radius constant: `6371.0` km.

### 2.1 Precision note

An NMEA sentence quantises what it carries: minutes to four decimal places (~0.19 m) and speed
to one decimal of a knot (~0.19 km/h). The reference model therefore decodes its own generated
sentences rather than using the unrounded values the route generator produced, so that reference
and assembly are comparing the same thing. A mismatch of exactly half a quantisation step is a
reference bug, not a parser bug.

Latitudes are ~0.23 radians while the difference between consecutive fixes is ~1e-6 radians.
In float32 that subtraction loses most of its significant digits. The generated log therefore
spaces sentences 10 s apart rather than 1 s, which puts each step at ~140 m and holds the error
near 1 m over the whole trip. Tolerances are set accordingly: 0.01 km on distance, 0.05 km/h on
speed. The exact fix, if wanted later, is to parse `ddmm.mmmm` into integer micro-degrees and
difference in `int32` before converting to float.

---

## 3. Export path

```
GPS log (DCB in .s)
  → Keil simulator runs the assembly
  → result blocks in SRAM
  → Keil command window:  SAVE ..\out\trace.hex 0x20000000, 0x20000900
  → trace2json.py  (parses Intel hex, applies this layout, splices raw NMEA text
                    from the same log the generator produced)
  → results.json
  → dashboard upload
```

`gps_log.s` also carries a 16-byte `ROUTE_SRC` block: an FNV-1a fingerprint of the NMEA log
and the route name. `init_state` copies it to `ROUTE_ADDR` (`0x2000_0070`), so every memory
dump proves which log produced it. `trace2json.py` compares that fingerprint against the one
in `reference.json` and refuses to report anything if they differ, naming both routes and the
two ways to resolve it. Without this check a dump taken before the last rebuild silently
produces a wall of mismatched fields.

The raw NMEA string for each record is **not** stored in the trace buffer — the converter
recovers it by index from the log file, which keeps the record at 32 bytes.

---

## 4. JSON schema

```json
{
  "mode": "assembly",
  "meta": {
    "generated_utc": "2026-11-28T09:00:00Z",
    "source_log": "route_01.nmea",
    "source_dump": "trace.hex",
    "speed_limit_kmh": 80.0,
    "geofence": { "center_lat": 12.9716, "center_lon": 77.5946, "radius_km": 1.2 }
  },
  "summary": {
    "total_distance_km": 7.1587,
    "max_speed_kmh": 98.94,
    "valid_count": 47,
    "corrupted_count": 3,
    "lines_processed": 50,
    "geofence_exit_line": 32,
    "speed_violation_line": 41,
    "flags": { "first_fix": true, "geofence_exit": true,
               "overspeed": true, "checksum_fail": true, "complete": true }
  },
  "records": [
    {
      "index": 1,
      "raw": "$GPRMC,...",
      "valid": true,
      "parsed": true,
      "lat": 12.9716, "lon": 77.5946,
      "speed_kmh": 45.0,
      "segment_distance_km": 0.0,
      "cumulative_distance_km": 0.0,
      "inside_geofence": true,
      "speed_violation": false,
      "cycles": { "validate": 0, "parse": 0, "haversine": 0, "total": 0 }
    }
  ],
  "verification": {
    "self_test": "PASS",
    "mismatched_fields": [],
    "total_cycles": 0,
    "reference": { "...": "filled by the Python model" },
    "tolerances": { "distance_km": 0.01, "speed_kmh": 0.05 }
  }
}
```

`mode` is `"assembly"` or `"demo"`. The dashboard displays a persistent banner for `"demo"` and
refuses to merge the two in one session.

`verification.reference` is filled by the Python model, not the assembly. `self_test` is the
comparison outcome under `tolerances`, and `mismatched_fields` names what differed.

---

## 5. Dashboard panels

| Panel | Shows | Source |
|-------|-------|--------|
| Map | route polyline, geofence circle, start/end markers, exit point, animated vehicle | `records` |
| Statistics | distance, max speed, counts, geofence status | `summary` |
| Sentence analyzer | raw NMEA, checksum verdict, extracted lat/lon/speed per sentence | `records` |
| Alerts | geofence exit and speed violations with sentence index | `summary`, `records` |
| Sentence decoder | the raw NMEA with its fields colour-coded, and the values `parse_rmc` extracted from them | `records` |
| Distance | cumulative great-circle distance over the trip | `records` |
| Playback | play, pause, restart, 1x/2x/5x, scrubbing timeline, keyboard | client-side only |
| Verification | host and on-target PASS/FAIL, assembly vs reference table | `verification` |

There is no execution-cycle panel. The JSON still carries `cycles` fields and a
`cycles_source` tag, and `trace2json.py --cycles` still merges a measured CSV, but nothing
displays them: on the Keil generic model the figures would be zero, and a chart of zeros is
worse than no chart.

Map tiles are a bonus layer. Route, geofence and markers render on a canvas overlay that works
with no network, so the demo does not depend on the room's wifi.

---

## 6. Routes

`tools/gps_gen.py --route <name>` rebuilds the log, `gps_log.s` and `reference.json` for one
of three profiles. Only one is active at a time; `reference.json` names its own `source_log`,
and every other tool follows that rather than a hard-coded filename.

| Route | Sentences | Corrupted | Geofence | Limit | What it demonstrates |
|-------|-----------|-----------|----------|-------|----------------------|
| `city` | 50 | 3 | 1.29 km | 80 km/h | loop inside the zone, then an exit; one speed violation |
| `highway` | 60 | 5 | 0.83 km | 100 km/h | early departure from a depot zone, sustained overspeed |
| `clean` | 40 | 0 | 2.50 km | 90 km/h | a compliant trip: no alerts of any kind |

Each route is integrated from a speed profile rather than having position and speed invented
separately, so the distance between consecutive fixes genuinely matches the speed the sentence
reports — worst disagreement under a metre per interval.

The generator also refuses to emit an ill-conditioned threshold. If any fix lands within 10 m
of the geofence boundary, or any speed within 0.05 km/h of the limit, it moves the threshold to
the midpoint of the straddling pair and says so. This matters: the first `city` route placed a
fix 3 cm inside the boundary, where float32 on the target and float64 in the reference model
legitimately disagreed about which side it fell on. A demo must not hinge on that.

---

## 7. Build status

| Stage | State | Verified |
|-------|-------|----------|
| Framing + XOR checksum | done | 50 / 47 / 3, rejects 7, 19, 38 — matches reference |
| Export path (SAVE → hex → JSON) | done | real Keil dump round-trips, 50 records |
| `parse_rmc` (lat, lon, speed) | done | 47/47 parse; worst position error 0.42 m, speed exact |
| Haversine + Taylor trig | done | total 7.1592 km vs reference 7.1588 km |
| Geofence + speed alerts | done | exit at 32, violation at 41, both exact |
| On-target self test | done | ASCII verdict at `0x2000_0060` |
| Dashboard | done | self-contained HTML, no network, two-mode |
| Route variants | done | three profiles, all three pass every check |

The engine is complete and `self_test` reports PASS. The JSON now carries two verdicts:
`self_test` from the host comparison in the converter, and `on_target_self_test` read out of
the `SELFTEST` block, which the program computed itself. They should always agree.
